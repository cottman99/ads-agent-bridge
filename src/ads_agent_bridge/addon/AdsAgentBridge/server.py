"""Small authenticated localhost bridge running inside ADS embedded Python."""

from __future__ import annotations

import base64
import contextlib
import copy
import gc
import hashlib
import json
import os
import queue
import re
import secrets
import socket
import sys
import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

# The installer copies these exact stdlib-only Runtime sources into the addon.
# Source-tree tests import the same implementation from the installed Runtime.
try:
    from .execution_kernel.admission import assert_admission
    from .execution_kernel.errors import ExecutionError, error_facts
    from .execution_kernel.native_program import validate_native_program
    from .execution_kernel.python_execution import BoundedTextIO, execute_python
except ImportError:
    from eda_bridge_runtime.admission import assert_admission
    from eda_bridge_runtime.errors import ExecutionError, error_facts
    from eda_bridge_runtime.native_program import validate_native_program
    from eda_bridge_runtime.python_execution import BoundedTextIO, execute_python

try:
    from .context import (
        ContextRegistry,
        RemoteStagingQueue,
        compute_cellview_fingerprint,
    )
except ImportError:
    from context import (
        ContextRegistry,
        RemoteStagingQueue,
        compute_cellview_fingerprint,
    )

try:
    from .contracts import (
        CAPABILITY_DESCRIPTOR_SCHEMA_VERSION,
        RUNTIME_SNAPSHOT_SCHEMA_VERSION,
        capability_specs,
        commands_by_safety,
    )
except ImportError:
    from contracts import (
        CAPABILITY_DESCRIPTOR_SCHEMA_VERSION,
        RUNTIME_SNAPSHOT_SCHEMA_VERSION,
        capability_specs,
        commands_by_safety,
    )

try:
    from PySide6 import QtCore, QtWidgets
except ImportError:
    try:
        from PySide2 import QtCore, QtWidgets
    except ImportError:
        from qtpy import QtCore, QtWidgets


HOST = "127.0.0.1"
BASE_PORTS = {"de": 8875, "dds": 8876}
MAX_REQUEST_BYTES = 1024 * 1024


def detect_profile(addon: Any) -> str:
    module = type(addon).__module__.lower()
    if ".dds." in module:
        return "dds"
    if ".de." in module:
        return "de"
    try:
        from keysight.ads import dds

        if dds.is_dds_app():
            return "dds"
    except Exception:
        pass
    return "de"


def _normalized_slot() -> str:
    value = os.environ.get("ADS_AGENT_SLOT") or os.environ.get("ADS_DEBUG_BRIDGE_SLOT")
    if not value:
        value = Path(os.environ.get("HPEESOF_DIR", "ads")).name
    return re.sub(r"[^A-Za-z0-9]+", "_", value).strip("_").lower() or "default"


def _state_root() -> Path:
    override = os.environ.get("ADS_AGENT_HOME")
    if override:
        return Path(override).expanduser().resolve()
    return Path.home() / ".ads-agent"


def _session_path(slot: str, profile: str) -> Path:
    return _state_root() / "runtime" / f"session-{slot}-{profile}.json"


def _jsonable(value: Any, depth: int = 0, max_depth: int = 3) -> Any:
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, Path):
        return str(value)
    if depth >= max_depth:
        return {"type": type(value).__name__, "repr": _safe_repr(value)}
    if isinstance(value, dict):
        return {str(key): _jsonable(item, depth + 1, max_depth) for key, item in value.items()}
    if isinstance(value, list | tuple | set):
        return [_jsonable(item, depth + 1, max_depth) for item in value]
    return {
        "type": type(value).__name__,
        "module": type(value).__module__,
        "repr": _safe_repr(value),
    }


def _safe_repr(value: Any) -> str:
    try:
        return repr(value)
    except Exception:
        return f"<{type(value).__name__}>"


@dataclass
class _Task:
    callback: Callable[[], dict[str, Any]]
    completed: threading.Event
    result: dict[str, Any] | None = None
    deadline: float = 0


class _Dispatcher(QtCore.QObject):
    def __init__(self) -> None:
        super().__init__()
        self._tasks: queue.Queue[_Task] = queue.Queue()
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._drain)

    def start(self) -> None:
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def call(self, callback: Callable[[], dict[str, Any]], timeout: float = 60) -> dict[str, Any]:
        if QtCore.QThread.currentThread() == self.thread():
            return callback()
        task = _Task(callback, threading.Event(), deadline=time.monotonic() + timeout)
        self._tasks.put(task)
        if not task.completed.wait(timeout=timeout):
            raise TimeoutError("ADS main-thread dispatch timed out")
        assert task.result is not None
        return task.result

    def _drain(self) -> None:
        while True:
            try:
                task = self._tasks.get_nowait()
            except queue.Empty:
                return
            try:
                if time.monotonic() >= task.deadline:
                    raise TimeoutError("ADS task expired before main-thread execution")
                task.result = task.callback()
            except Exception as exc:
                task.result = _error(exc)
            finally:
                task.completed.set()


def _error(exc: BaseException | str) -> dict[str, Any]:
    facts = (
        error_facts(exc)
        if isinstance(exc, BaseException)
        else {"code": "execution_failed", "message": str(exc)}
    )
    return {
        "ok": False,
        "result": None,
        "stdout": "",
        "stderr": "",
        "error": str(exc) or f"{type(exc).__name__}: {exc!r}",
        "failure": facts,
    }


class _Runtime:
    def __init__(self, profile: str, slot: str) -> None:
        self.profile = profile
        self.slot = slot
        self.contexts = ContextRegistry(profile, slot=slot)
        self.staging = RemoteStagingQueue(eda="ads")
        self._live_patch_journal: dict[str, dict[str, Any]] = {}
        self._vnext_patch_journal: dict[str, dict[str, Any]] = {}
        self._shutdown_state: dict[str, Any] = {"state": "idle"}
        self._dialog_action_state: dict[str, Any] = {"state": "idle"}
        self.namespace: dict[str, Any] = {"__builtins__": __builtins__, "Path": Path}
        try:
            from keysight.ads import ael

            self.namespace["ael"] = ael
        except Exception:
            pass
        try:
            from keysight.ads import de

            self.namespace["de"] = de
            try:
                from keysight.ads.de import app as de_app

                self.namespace["de_app"] = de_app
            except Exception:
                pass
        except Exception:
            pass
        try:
            from keysight.ads import dds

            self.namespace["dds"] = dds
        except Exception:
            pass

    def execute(self, command: str, args: dict[str, Any]) -> dict[str, Any]:
        limit = int((args.get("plan") or {}).get("limits", {}).get("max_output_bytes", 1048576))
        out, err = BoundedTextIO(limit), BoundedTextIO(limit)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                result = self._dispatch(command, args)
            max_depth = (
                10
                if command.startswith(("context_", "vnext_"))
                or command in {"capabilities", "runtime_snapshot"}
                else 3
            )
            return {
                "ok": True,
                "result": result
                if command == "native.execute"
                else _jsonable(result, max_depth=max_depth),
                "stdout": out.getvalue(),
                "stderr": err.getvalue(),
                "error": None,
            }
        except Exception as exc:
            return {
                **_error(exc),
                "stdout": out.getvalue(),
                "stderr": err.getvalue(),
                "traceback": traceback.format_exc(),
            }

    def _dispatch(self, command: str, args: dict[str, Any]) -> Any:
        if command in commands_by_safety("bounded") or command == "native.execute":
            assert_admission(args.get("admission") or {})
            _required_text(args, "purpose")
        if command == "ping":
            return {
                "status": "ok",
                "profile": self.profile,
                "slot": self.slot,
                "pid": os.getpid(),
            }
        if command == "capabilities":
            return self._capabilities()
        if command == "status":
            return self._status()
        if command == "runtime_snapshot":
            return self._runtime_snapshot(args)
        if command == "context_capabilities":
            return self.contexts.capabilities()
        if command == "context_list":
            return self.contexts.list()
        if command == "context_get":
            return self.contexts.get(_required_text(args, "context"))
        if command == "context_capture_active_design":
            return self._context_capture_active_design()
        if command == "context_capture_workspace":
            de = self.namespace.get("de")
            if self.profile != "de" or de is None or not de.workspace_is_open():
                raise ExecutionError(
                    "session_unavailable",
                    "The selected DE session has no open workspace",
                )
            return self.contexts.capture_workspace(de.active_workspace().path)
        if command == "context_refresh":
            return self.contexts.refresh(_required_text(args, "context"))
        if command == "context_capture_dds_file":
            from .context import _dds_path

            path = _required_text(args, "path")
            dds = self.namespace.get("dds")
            if self.profile != "dds" or dds is None:
                raise ExecutionError("session_unavailable", "Select a live DDS session")
            matches = [item for item in dds.get_dds_files() if _same_path(_dds_path(item), path)]
            if len(matches) != 1:
                raise ExecutionError(
                    "target_changed", "The exact DDS file is not open in this session"
                )
            return self.contexts.capture_dds(matches[0])
        if command == "context_drop":
            context = _required_text(args, "context")
            return {"context": context, "dropped": self.contexts.drop(context)}
        if command == "dialog_snapshot":
            return self._dialog_snapshot(bool(args.get("include_image")))
        if command == "dialog_action":
            return self._dialog_action(args)
        if command == "dds_readback":
            return self._dds_readback(args)
        if command == "ael_workspace_path":
            return self._ael_workspace_path()
        if command == "open_workspace":
            return self._open_workspace(args)
        if command == "design.live_patch":
            return self._design_live_patch(args)
        if command == "design.live_finalize":
            return self._design_live_finalize(args)
        if command == "safe_shutdown":
            return self._safe_shutdown()
        if command == "native.execute":
            return self._native_execute(args)
        if command == "vnext_context":
            return self._vnext_context(args)
        if command == "vnext_staging_snapshot":
            return self.staging.snapshot()
        if command == "vnext_staging_upsert":
            return self.staging.upsert_group(args)
        if command == "vnext_staging_dispatch":
            return self.staging.dispatch(global_note=args.get("global_note"))
        if command == "vnext_staging_clear":
            return self.staging.clear()
        if command == "vnext_live_run":
            return self._vnext_live_run(args)
        if command == "vnext_live_rollback":
            return self._vnext_live_rollback(args)
        raise ValueError(f"Unsupported command: {command}")

    def _vnext_active_design_info(self) -> tuple[Any | None, str | None, str | None]:
        de = self.namespace.get("de")
        de_app = self.namespace.get("de_app")
        workspace = None
        if de is not None:
            try:
                if de.workspace_is_open():
                    workspace = str(Path(de.active_workspace().path).resolve())
            except Exception:
                workspace = None
        design = None
        cellview = None
        if de_app is not None:
            try:
                window = de_app.current_window()
                if window is not None:
                    design = de_app.get_design_in_uu_from_window(window)
            except Exception:
                design = None
        if design is not None:
            cellview = ":".join(
                str(getattr(design, name, "") or "")
                for name in ("lib_name", "cell_name", "view_name")
            )
        return design, workspace, cellview

    def _vnext_open_designs_map(self, extra_cellviews: list[str] | None = None) -> dict[str, Any]:
        """Collect {cellview: design} across open GUI windows and read-only cellviews without switching focus."""
        designs: dict[str, Any] = {}
        active_design, _, active_cv = self._vnext_active_design_info()
        if active_design is not None and active_cv:
            designs[active_cv] = active_design
        de_app = self.namespace.get("de_app")
        if de_app is not None:
            find_by_type = getattr(de_app, "find_windows_by_type", None)
            design_from_win = getattr(de_app, "get_design_in_uu_from_window", None)
            window_types = getattr(de_app, "WindowType", None)
            if callable(find_by_type) and callable(design_from_win) and window_types is not None:
                for attr in ("LAYOUT_WINDOW", "SCHEMATIC_WINDOW", "SYMBOL_WINDOW"):
                    wt = getattr(window_types, attr, None)
                    if wt is None:
                        continue
                    try:
                        for win in find_by_type(wt) or ():
                            d = design_from_win(win)
                            if d is not None:
                                cv = ":".join(
                                    str(getattr(d, k, "") or "")
                                    for k in ("lib_name", "cell_name", "view_name")
                                )
                                if cv and cv not in designs:
                                    designs[cv] = d
                    except Exception:
                        continue
        want = [str(cv).strip() for cv in (extra_cellviews or ()) if str(cv).strip()]
        if want:
            db_uu = None
            try:
                from keysight.ads.de import db_uu as _db_uu

                db_uu = _db_uu
            except Exception:
                db_uu = None
            if db_uu is not None and hasattr(db_uu, "open_design") and hasattr(db_uu, "DesignMode"):
                for cv in want:
                    if cv in designs:
                        continue
                    try:
                        designs[cv] = db_uu.open_design(cv, db_uu.DesignMode.READ_ONLY)
                    except Exception:
                        continue
        return designs

    def _vnext_context(self, args: dict[str, Any] | None = None) -> dict[str, Any]:
        dismissed = (args or {}).get("dismissed_origin_ids") or []
        if isinstance(dismissed, list) and dismissed:
            if hasattr(self.staging, "delete_groups"):
                self.staging.delete_groups([str(gid) for gid in dismissed if gid])
            else:
                for gid in dismissed:
                    if gid:
                        self.staging.delete_group(str(gid))
        design, workspace, cellview = self._vnext_active_design_info()
        snap = self.staging.snapshot()
        staged_cvs = [
            str(g.get("cellview") or "").strip()
            for g in (snap.get("groups") or [])
            if (g.get("eda") or "ads") == "ads" and g.get("cellview")
        ]
        designs_map = self._vnext_open_designs_map(staged_cvs)
        fingerprints: dict[str, str] = {}
        active_session: dict[str, Any] = {
            "profile": self.profile,
            "slot": self.slot,
            "pid": os.getpid(),
            "display": os.environ.get("DISPLAY"),
            "workspace": workspace,
            "cellview": cellview,
            "open_cellviews": sorted(designs_map.keys()),
        }
        for cv, d in designs_map.items():
            try:
                fp = compute_cellview_fingerprint(d)
                fingerprints[f"{workspace or ''}|{cv}"] = fp
                if cv == cellview:
                    active_session["cellview_fingerprint"] = fp
            except Exception:
                continue
        if design is not None and cellview and f"{workspace or ''}|{cellview}" not in fingerprints:
            fp = compute_cellview_fingerprint(design)
            fingerprints[f"{workspace or ''}|{cellview}"] = fp
            active_session["cellview_fingerprint"] = fp
        return {
            "version": os.environ.get("HPEESOF_DIR", ""),
            "active_session": active_session,
            "fingerprints": fingerprints,
            "staged_batch": snap,
        }

    def _vnext_live_run(self, args: dict[str, Any]) -> dict[str, Any]:
        mode = str(args.get("mode") or "live_patch").strip() or "live_patch"
        if mode not in {"inspect", "live_patch"}:
            raise ValueError(f"Unsupported ADS vnext_live_run mode: {mode!r}")
        is_inspect = mode == "inspect"
        code = _required_text(args, "code")
        summary = str(
            args.get("summary") or ("vNext inspect" if is_inspect else "vNext live patch")
        )[:240]
        patch_id = str(args.get("patch_id") or f"vnext-{int(time.time() * 1000)}")[:80]
        validate_code = args.get("validate_code")
        expected_cellview = str(args.get("cellview") or "").strip() or None
        expected_workspace = str(args.get("workspace") or "").strip() or None
        branch_name = str(args.get("branch_name") or "").strip() or None
        extra_cellviews = list(args.get("cellviews") or [])

        design, workspace, cellview = self._vnext_active_design_info()
        if self.profile == "de":
            if expected_workspace and workspace and not _same_path(expected_workspace, workspace):
                raise ExecutionError(
                    "target_changed",
                    f"Active workspace mismatch: expected {expected_workspace}, got {workspace}",
                )
            if expected_cellview and not is_inspect:
                design, cellview = self._resolve_live_design(expected_cellview, activate=True)

        staged_batch = args.get("staged_batch") or self.staging.snapshot()
        group_cvs = [
            str(g.get("cellview") or "").strip()
            for g in ((staged_batch or {}).get("groups") or [])
            if (g.get("eda") or "ads") == "ads" and g.get("cellview")
        ]
        designs_map = self._vnext_open_designs_map([*extra_cellviews, *group_cvs])
        if is_inspect and expected_cellview and expected_cellview in designs_map:
            design = designs_map[expected_cellview]
            cellview = expected_cellview
        elif not is_inspect and design is not None and cellview:
            designs_map[cellview] = design

        source_cellview = cellview
        branched_cell = None
        de = self.namespace.get("de")
        db_uu_mod = None
        tx_type = None
        if de is not None and self.profile == "de":
            try:
                from keysight.ads.de import db_uu as _db_uu

                db_uu_mod = _db_uu
                if not is_inspect:
                    tx_type = getattr(_db_uu, "Transaction", None)
            except Exception:
                if not is_inspect:
                    tx_type = getattr(getattr(de, "db", None), "Transaction", None)

        if not is_inspect and branch_name and design is not None and db_uu_mod is not None:
            lib_name = str(getattr(design, "lib_name", "") or "").strip()
            view_name = str(getattr(design, "view_name", "layout") or "layout").strip()
            target_cv = f"{lib_name}:{branch_name}:{view_name}" if lib_name else branch_name
            lib_obj = getattr(design, "library", None)
            branch_exists = False
            if lib_obj is not None:
                if callable(getattr(lib_obj, "cell_exists", None)):
                    with contextlib.suppress(Exception):
                        branch_exists = bool(lib_obj.cell_exists(branch_name))
                elif getattr(lib_obj, "cells", None) is not None:
                    with contextlib.suppress(Exception):
                        branch_exists = any(
                            getattr(c, "name", None) == branch_name for c in lib_obj.cells
                        )
            branch_design = None
            if branch_exists:
                with contextlib.suppress(Exception):
                    branch_design, _ = self._resolve_live_design(target_cv, activate=False)
                if branch_design is None and callable(getattr(db_uu_mod, "open_design", None)):
                    with contextlib.suppress(Exception):
                        append_mode = getattr(
                            getattr(db_uu_mod, "DesignMode", None),
                            "APPEND",
                            getattr(getattr(db_uu_mod, "DesignMode", None), "WRITE", None),
                        )
                        branch_design = db_uu_mod.open_design(target_cv, append_mode)
            if branch_design is None:
                creator = (
                    getattr(db_uu_mod, "create_schematic", None)
                    if view_name == "schematic"
                    else getattr(db_uu_mod, "create_layout", None)
                )
                if not callable(creator) or not callable(getattr(db_uu_mod, "copy_design", None)):
                    raise RuntimeError(
                        "ADS db_uu create/copy_design API unavailable for branch_design"
                    )
                branch_design = creator(target_cv)
                db_uu_mod.copy_design(design, branch_design)
            design = branch_design
            cellview = target_cv
            designs_map[target_cv] = branch_design
            branched_cell = branch_name

        pre_modified = False
        if not is_inspect and not branched_cell and design is not None and cellview:
            ael_mod = self.namespace.get("ael")
            if ael_mod is not None:
                with contextlib.suppress(Exception):
                    dc = ael_mod.call.de_get_design_context_from_name(cellview)
                    pre_modified = bool(ael_mod.call.db_design_is_modified(dc))

        pre_fp = (
            compute_cellview_fingerprint(design)
            if (not is_inspect and design is not None)
            else None
        )
        api = SimpleNamespace(
            **{
                key: value
                for key, value in self.namespace.items()
                if key in {"de", "dds", "ael", "de_app"}
            }
        )
        if db_uu_mod is not None:
            api.db = db_uu_mod

        context = {
            "workspace": workspace,
            "cellview": cellview,
            "design": design,
            "designs": designs_map,
            "staged_batch": staged_batch,
            "groups": list((staged_batch or {}).get("groups") or []),
            "mode": mode,
            "summary": summary,
            "patch_id": patch_id,
        }

        program = {"language": "python", "source": code}
        max_out = int(args.get("max_output_bytes") or 1048576)
        started = time.monotonic()

        if not is_inspect and design is not None and tx_type is not None:
            with tx_type(design, f"EDA vNext {patch_id}") as tx:
                program_result = execute_python(program, api, context, max_output_bytes=max_out)
                tx.commit()
            if branched_cell is not None and callable(getattr(design, "save_design", None)):
                # Persist the newly branched cellview only (never the original user cell)
                # so subsequent read-only inspect sees real branch data and window close won't prompt.
                with contextlib.suppress(Exception):
                    design.save_design()
        else:
            program_result = execute_python(program, api, context, max_output_bytes=max_out)

        post_fp = (
            compute_cellview_fingerprint(design)
            if (not is_inspect and design is not None)
            else None
        )
        can_revert = bool(
            not is_inspect
            and design is not None
            and callable(getattr(design, "revert_design", None))
        )
        if is_inspect or design is None:
            rollback_mode = "none"
        elif branched_cell is not None:
            rollback_mode = "delete_branch"
        elif can_revert:
            rollback_mode = "revert_unsaved"
        else:
            rollback_mode = "none"

        if rollback_mode == "none":
            rollback_scope = "none"
        elif rollback_mode == "delete_branch":
            rollback_scope = "atomic_branch"
        elif rollback_mode == "revert_unsaved" and pre_modified:
            rollback_scope = "to_last_disk_save"
        else:
            rollback_scope = "patch_only"

        rollback_warning = (
            "Design already had unsaved edits before this patch; Revert reloads from the last disk save and will discard prior unsaved edits too."
            if rollback_scope == "to_last_disk_save"
            else None
        )

        def _cleanup_on_failure() -> tuple[bool, str | None]:
            nonlocal design
            if rollback_mode == "transaction":
                with contextlib.suppress(Exception):
                    design.undo()
                    return True, None
            elif rollback_mode == "revert_unsaved":
                if pre_modified:
                    return False, "design_had_prior_unsaved_edits"
                with contextlib.suppress(Exception):
                    design.revert_design()
                    return True, None
            elif rollback_mode == "delete_branch" and branched_cell is not None:
                lib_to_del = str(getattr(design, "lib_name", "") or "")
                designs_map.clear()
                context.clear()
                design = None
                if self._delete_ads_branch_cell(lib_to_del, branched_cell):
                    return True, None
            return False, None

        validation_result = None
        if isinstance(validate_code, str) and validate_code.strip():
            val_program = {"language": "python", "source": validate_code}
            validation_result = execute_python(
                val_program, api, context, entrypoint="validate", max_output_bytes=max_out
            )
            if validation_result.get("status") != "passed":
                auto_reverted, skip_reason = _cleanup_on_failure()
                evidence: dict[str, Any] = {
                    "program_result": program_result,
                    "validation_result": validation_result,
                    "auto_reverted": auto_reverted,
                }
                if skip_reason:
                    evidence["cleanup_skipped_reason"] = skip_reason
                raise ExecutionError(
                    "validation_failed",
                    "ADS vNext live validation did not pass",
                    phase="validation",
                    evidence=evidence,
                )

        if not is_inspect and design is not None and rollback_mode != "none":
            self._vnext_patch_journal[patch_id] = {
                "workspace": workspace,
                "cellview": cellview,
                "source_cellview": source_cellview,
                "branch_cell": branched_cell,
                "lib_name": getattr(design, "lib_name", None),
                "pre_fingerprint": pre_fp,
                "post_fingerprint": post_fp,
                "pre_modified": pre_modified,
                "rollback_mode": rollback_mode,
                "rollback_scope": rollback_scope,
                "rollback_warning": rollback_warning,
            }

        if not is_inspect and branched_cell is not None and design is not None:
            # Release non-windowed Python design handle so delete_branch rollback isn't blocked.
            if not self._find_open_windows_for_cell(
                str(getattr(design, "lib_name", "") or ""), branched_cell
            ):
                with contextlib.suppress(Exception):
                    if callable(getattr(design, "close_design", None)):
                        design.close_design()
            designs_map.clear()
            context.clear()

        elapsed_ms = round((time.monotonic() - started) * 1000, 3)
        return {
            "state": "passed",
            "mode": mode,
            "patch_id": patch_id,
            "workspace": workspace,
            "cellview": cellview,
            "pre_fingerprint": pre_fp,
            "post_fingerprint": post_fp,
            "fingerprint_changed": False if is_inspect else (pre_fp != post_fp),
            "pre_modified": pre_modified,
            "diff_summary": summary,
            "rollback_mode": rollback_mode,
            "rollback_scope": rollback_scope,
            **({"rollback_warning": rollback_warning} if rollback_warning else {}),
            "rollback_ready": rollback_mode != "none",
            "program_result": program_result,
            "validation_result": validation_result,
            "elapsed_ms": elapsed_ms,
        }

    def _find_open_windows_for_cell(self, lib_name: str, cell_name: str) -> list[tuple[Any, Any]]:
        de_app = self.namespace.get("de_app")
        if de_app is None or not cell_name:
            return []
        find_by_type = getattr(de_app, "find_windows_by_type", None)
        window_types = getattr(de_app, "WindowType", None)
        design_from_window = getattr(de_app, "get_design_in_uu_from_window", None)
        if not callable(find_by_type) or window_types is None or not callable(design_from_window):
            return []
        matches: list[tuple[Any, Any]] = []
        for attr in ("LAYOUT_WINDOW", "SCHEMATIC_WINDOW", "SYMBOL_WINDOW"):
            wt = getattr(window_types, attr, None)
            if wt is None:
                continue
            with contextlib.suppress(Exception):
                for win in find_by_type(wt) or ():
                    cand = design_from_window(win)
                    if cand is None:
                        continue
                    c_lib = str(getattr(cand, "lib_name", "") or "")
                    c_cell = str(getattr(cand, "cell_name", "") or "")
                    if c_cell == cell_name and (not lib_name or c_lib == lib_name):
                        matches.append((win, cand))
        return matches

    def _verify_open_branch_fingerprint(
        self, lib_name: str, branch_cell: str, expected_fp: str | None
    ) -> None:
        if not expected_fp:
            return
        for _win, cand in self._find_open_windows_for_cell(lib_name, branch_cell):
            if compute_cellview_fingerprint(cand) != expected_fp:
                raise RuntimeError(
                    "ADS live rollback refused because the branch design changed after the patch"
                )

    def _close_open_windows_for_cell(self, lib_name: str, branch_cell: str) -> None:
        ael_mod = self.namespace.get("ael")
        for win, cand in self._find_open_windows_for_cell(lib_name, branch_cell):
            with contextlib.suppress(Exception):
                if callable(getattr(cand, "revert_design", None)):
                    cand.revert_design()
            qw = getattr(win, "qwidget", None)
            if qw is not None and callable(getattr(qw, "close", None)):
                with contextlib.suppress(Exception):
                    qw.close()
            elif ael_mod is not None:
                with contextlib.suppress(Exception):
                    ael_mod.call.de_close_window(win)

    def _delete_ads_branch_cell(self, lib_name: str, branch_cell: str) -> bool:
        if not branch_cell:
            return False
        de = self.namespace.get("de")
        de_app = self.namespace.get("de_app")
        ael_mod = self.namespace.get("ael")

        self._close_open_windows_for_cell(lib_name, branch_cell)
        app = None
        with contextlib.suppress(Exception):
            app = QtWidgets.QApplication.instance()
        if app is not None:
            with contextlib.suppress(Exception):
                app.processEvents()
            time.sleep(0.05)
            with contextlib.suppress(Exception):
                app.processEvents()
        gc.collect()

        lib_obj = None
        if de is not None and callable(getattr(de, "active_workspace", None)):
            with contextlib.suppress(Exception):
                ws = de.active_workspace()
                if ws is not None and lib_name and callable(getattr(ws, "open_library", None)):
                    lib_obj = ws.open_library(lib_name)

        # Release any OA in-memory design handles retained by ADS after window close.
        db_uu_mod = None
        with contextlib.suppress(Exception):
            from keysight.ads.de import db_uu as _db_uu

            db_uu_mod = _db_uu
        if (
            lib_obj is not None
            and db_uu_mod is not None
            and callable(getattr(db_uu_mod, "open_design", None))
        ):
            view_names: list[str] = []
            with contextlib.suppress(Exception):
                cells_attr = getattr(lib_obj, "cells", None)
                cell_obj = cells_attr[branch_cell] if cells_attr is not None else None
                if cell_obj is not None:
                    view_names = [
                        str(getattr(v, "name", "") or "")
                        for v in getattr(cell_obj, "views", ())
                        if getattr(v, "is_design_view", True)
                    ]
            if not view_names:
                view_names = ["layout", "schematic", "symbol"]
            ro_mode = getattr(getattr(db_uu_mod, "DesignMode", None), "READ_ONLY", None)
            for vname in [v for v in view_names if v]:
                d_handle = None
                with contextlib.suppress(Exception):
                    target_cv = (
                        f"{lib_name}:{branch_cell}:{vname}"
                        if lib_name
                        else f"{branch_cell}:{vname}"
                    )
                    d_handle = (
                        db_uu_mod.open_design(target_cv, ro_mode)
                        if ro_mode is not None
                        else db_uu_mod.open_design(target_cv)
                    )
                    if callable(getattr(d_handle, "close_design", None)):
                        d_handle.close_design()
                d_handle = None
            gc.collect()

        if lib_obj is not None and callable(getattr(lib_obj, "delete_cell", None)):
            lib_obj.delete_cell(str(branch_cell))
            return True
        if ael_mod is not None and lib_name:
            ael_mod.call.de_delete_cell(lib_name, str(branch_cell))
            return True
        if de_app is not None:
            raise RuntimeError(
                f"ADS library handle unavailable to delete branch cell {branch_cell!r}"
            )
        return False

    def _vnext_live_rollback(self, args: dict[str, Any]) -> dict[str, Any]:
        if self.profile != "de":
            raise RuntimeError("vnext_live_rollback requires the ADS DE profile")
        patch_id = _required_text(args, "patch_id")
        record = self._vnext_patch_journal.get(patch_id)
        if record is None:
            raise RuntimeError(f"ADS vNext live patch {patch_id!r} is not available for rollback")
        expected_cv = record.get("cellview")
        mode = record["rollback_mode"]
        started = time.monotonic()
        after_fp = None
        restored = False

        if mode == "delete_branch":
            branch_cell = str(record.get("branch_cell") or "").strip()
            lib_name = str(record.get("lib_name") or "").strip()
            if not lib_name and expected_cv and ":" in str(expected_cv):
                lib_name = str(expected_cv).split(":", 1)[0].strip()
            self._verify_open_branch_fingerprint(
                lib_name, branch_cell, record.get("post_fingerprint")
            )
            gc.collect()
            restored = self._delete_ads_branch_cell(lib_name, branch_cell)
        else:
            if expected_cv:
                design, _ = self._resolve_live_design(expected_cv, activate=True)
            else:
                design, _, _ = self._vnext_active_design_info()
                if design is None:
                    raise RuntimeError("No active ADS design available for rollback")

            current_fp = compute_cellview_fingerprint(design)
            if record.get("post_fingerprint") and current_fp != record["post_fingerprint"]:
                raise RuntimeError(
                    "ADS live rollback refused because the design changed after the patch"
                )

            if mode == "transaction":
                design.undo()
                after_fp = compute_cellview_fingerprint(design)
                restored = bool(
                    record.get("pre_fingerprint") and after_fp == record["pre_fingerprint"]
                )
            elif mode == "revert_unsaved":
                design.revert_design()
                after_fp = compute_cellview_fingerprint(design)
                restored = bool(
                    record.get("pre_fingerprint") and after_fp == record["pre_fingerprint"]
                )
            else:
                raise RuntimeError(f"Unsupported rollback mode: {mode}")
        elapsed_ms = round((time.monotonic() - started) * 1000, 3)

        del self._vnext_patch_journal[patch_id]
        return {
            "rolled_back": True,
            "patch_id": patch_id,
            "rollback_mode": mode,
            "elapsed_ms": elapsed_ms,
            "fingerprint_restored": restored,
            "pre_fingerprint": record.get("pre_fingerprint"),
            "after_fingerprint": after_fp,
        }

    def _native_execute(self, args: dict[str, Any]) -> dict[str, Any]:
        plan = validate_native_program(args.get("plan"))
        scope = plan["scope"]
        selectors = scope["selectors"]
        if plan["mode"] != "live" or plan["runtime"] != f"ads.python.{self.profile}":
            raise ExecutionError(
                "runtime_unsupported",
                "The selected ADS session does not implement this runtime and mode",
            )
        if scope["resource_kind"] != "ads-workspace" or len(scope["read_paths"]) != 1:
            raise ValueError("Live ADS execution requires one exact workspace")
        if plan["transaction"]["strategy"] != "none":
            raise ExecutionError(
                "runtime_unsupported",
                "General live ADS programs use explicit validation and native save semantics",
            )
        captured = self.contexts.get(_required_text(args, "context"))
        if int(captured.get("freshness", {}).get("generation", 0)) != int(
            args.get("generation", 0)
        ):
            raise ExecutionError(
                "target_changed",
                "The captured ADS context has changed; capture it again",
            )
        identity = captured.get("target", {}).get("identity", {})
        source = str(Path(scope["read_paths"][0]).expanduser().resolve())
        workspace = identity.get("workspace_path") or identity.get("workspace")
        if self.profile == "dds":
            from .context import _dds_path

            dds_path = identity.get("path")
            opened = self.namespace["dds"].get_dds_files()
            if not dds_path or not any(_same_path(_dds_path(item), dds_path) for item in opened):
                raise ExecutionError("target_changed", "The captured DDS file is no longer open")
            try:
                Path(dds_path).resolve().relative_to(Path(source))
                workspace = source
            except ValueError:
                raise ExecutionError(
                    "target_changed",
                    "Captured DDS file is outside the selected workspace",
                ) from None
        if not workspace or not _same_path(workspace, source):
            raise ExecutionError(
                "target_changed", "Program workspace differs from the captured target"
            )
        if not _same_path(_required_text(args, "install_root"), os.environ.get("HPEESOF_DIR", "")):
            raise ExecutionError(
                "version_mismatch", "Captured session uses a different ADS installation"
            )
        de = self.namespace.get("de")
        if self.profile == "de":
            if (
                de is None
                or not de.workspace_is_open()
                or not _same_path(de.active_workspace().path, source)
            ):
                raise ExecutionError("target_changed", "The selected workspace is no longer open")
            parts = [identity.get(name) for name in ("library", "cell", "view")]
            if all(parts):
                self._resolve_live_design(":".join(parts), activate=False)
        if selectors.get("profile") != self.profile:
            raise ValueError("The selected profile does not match this session")
        if plan["effect"] == "mutate" and (
            len(scope["write_paths"]) != 1 or not _same_path(scope["write_paths"][0], source)
        ):
            raise ValueError("Live write scope must be exactly the captured workspace")
        if scope["artifacts"]:
            raise ValueError("Live artifacts must be written through an explicit artifact workflow")
        api = SimpleNamespace(
            **{
                key: value
                for key, value in self.namespace.items()
                if key in {"de", "dds", "ael", "de_app"}
            }
        )
        if de is not None and self.profile == "de":
            from keysight.ads.de import db_uu

            api.db = db_uu
        context = {
            **selectors,
            "workspace": source,
            "dds_path": identity.get("path"),
            "target": captured["target"],
            "mode": "live",
            "effect": plan["effect"],
        }
        assert_admission(args["admission"])
        result = execute_python(
            plan["program"],
            api,
            context,
            max_output_bytes=plan["limits"]["max_output_bytes"],
        )
        validation = None
        if plan["validation"]["program"] is not None:
            validation = execute_python(
                plan["validation"]["program"],
                api,
                context,
                entrypoint="validate",
                max_output_bytes=plan["limits"]["max_output_bytes"],
            )
            if validation.get("status") != "passed":
                raise ExecutionError(
                    "validation_failed",
                    "Live ADS readback failed",
                    phase="validation",
                    evidence={"program_result": result, "validation": validation},
                )
        return {
            "status": "passed",
            "program_id": plan["program_id"],
            "runtime": plan["runtime"],
            "mode": "live",
            "effect": plan["effect"],
            "execution": "completed",
            "validation": "passed" if validation else "not_requested",
            "program_result": result,
            "validation_result": validation,
            "fresh_reopen": False,
        }

    def _capabilities(self, status: dict[str, Any] | None = None) -> dict[str, Any]:
        runtime_status = status if status is not None else {"ui": self._modal_state()}
        descriptors = [
            self._capability_descriptor(spec, runtime_status) for spec in capability_specs()
        ]
        return {
            "descriptor_schema_version": CAPABILITY_DESCRIPTOR_SCHEMA_VERSION,
            "runtime_snapshot_schema_version": RUNTIME_SNAPSHOT_SCHEMA_VERSION,
            "safe_commands": commands_by_safety("safe"),
            "bounded_commands": commands_by_safety("bounded"),
            "native_commands": commands_by_safety("native"),
            "localhost_only": True,
            "token_required": True,
            "descriptors": descriptors,
        }

    def _capability_descriptor(
        self, spec: dict[str, Any], status: dict[str, Any]
    ) -> dict[str, Any]:
        capability_id = spec["id"]
        profile_compatible = self.profile in spec["profiles"]
        namespace = getattr(self, "namespace", {})
        namespaces = {
            "de-python": "de" in namespace,
            "dds-python": "dds" in namespace,
            "ael-python": "ael" in namespace,
            "de-app": "de_app" in namespace,
            "context-registry": getattr(self, "contexts", None) is not None,
        }
        missing_runtime = [
            requirement
            for requirement in spec["requirements"]
            if requirement in namespaces and not namespaces[requirement]
        ]
        compatible = profile_compatible and not missing_runtime
        modal_blocking = bool((status.get("ui") or {}).get("modal_blocking"))
        available = compatible
        reason: str | None = None
        if not profile_compatible:
            reason = "profile_not_supported"
        elif missing_runtime:
            reason = "runtime_feature_unavailable:" + ",".join(missing_runtime)
        elif capability_id == "dialog_action" and not modal_blocking:
            available = False
            reason = "no_active_modal"
        elif capability_id == "safe_shutdown":
            de_app = namespace.get("de_app")
            if not callable(
                getattr(de_app, "prompt_and_save_modified_workspace", None)
            ) or not callable(getattr(de_app, "exit_application", None)):
                available = False
                reason = "native_safe_shutdown_unavailable"

        healthy = compatible and not (
            modal_blocking and spec["mutates"] and capability_id != "dialog_action"
        )
        if compatible and not healthy and reason is None:
            reason = "blocked_by_dialog"

        safe_next_actions: list[str] = []
        if reason == "no_active_modal" or reason == "blocked_by_dialog":
            safe_next_actions = ["dialog_snapshot"]
        elif reason == "profile_not_supported":
            safe_next_actions = ["status"]

        return {
            "schema_version": CAPABILITY_DESCRIPTOR_SCHEMA_VERSION,
            "id": capability_id,
            "category": spec["category"],
            "safety": spec["safety"],
            "profiles": list(spec["profiles"]),
            "mutates": bool(spec["mutates"]),
            "latency_class": spec["latency_class"],
            "requirements": list(spec["requirements"]),
            "state": {
                "declared": True,
                "compatible": compatible,
                "available": available,
                "healthy": healthy,
                "authorization": "checked_at_execution",
                "reason": reason,
                "safe_next_actions": safe_next_actions,
            },
            **(
                {"input_schema": copy.deepcopy(spec["input_schema"])}
                if spec.get("input_schema")
                else {}
            ),
        }

    def _resolve_live_design(self, expected_design: str, *, activate: bool) -> tuple[Any, str]:
        de_app = self.namespace.get("de_app")
        if de_app is None:
            raise RuntimeError("ADS DE application API is required")
        current_window = getattr(de_app, "current_window", None)
        design_from_window = getattr(de_app, "get_design_in_uu_from_window", None)
        if not callable(current_window) or not callable(design_from_window):
            raise RuntimeError("ADS current-design window APIs are unavailable")

        def _cv_name(d: Any) -> str:
            return ":".join(
                str(getattr(d, name, "") or "") for name in ("lib_name", "cell_name", "view_name")
            )

        def _find_in_open_windows() -> Any | None:
            find_by_type = getattr(de_app, "find_windows_by_type", None)
            window_types = getattr(de_app, "WindowType", None)
            if not callable(find_by_type) or window_types is None:
                return None
            for attr in ("LAYOUT_WINDOW", "SCHEMATIC_WINDOW", "SYMBOL_WINDOW"):
                wt = getattr(window_types, attr, None)
                if wt is None:
                    continue
                with contextlib.suppress(Exception):
                    for win in find_by_type(wt) or ():
                        cand = design_from_window(win)
                        if cand is not None and _cv_name(cand) == expected_design:
                            return cand
            return None

        window = current_window()
        try:
            design = design_from_window(window) if window is not None else None
        except Exception:
            design = None
        if (design is None or _cv_name(design) != expected_design) and activate:
            matched = _find_in_open_windows()
            if matched is not None:
                design = matched
            else:
                ael = self.namespace.get("ael")
                if ael is None:
                    raise RuntimeError("ADS AEL is required to activate the requested design")
                design_context = ael.call.de_get_design_context_from_name(expected_design)
                ael.call.de_bring_context_to_top_or_open_new_window(design_context)
                matched = _find_in_open_windows()
                if matched is not None:
                    design = matched
                else:
                    window = current_window()
                    with contextlib.suppress(Exception):
                        design = design_from_window(window) if window is not None else None
        if design is None:
            raise RuntimeError("Activate one ADS design window before a live design operation")

        actual_design = _cv_name(design)
        if actual_design != expected_design:
            raise RuntimeError(
                f"Active ADS design mismatch: expected {expected_design}, got {actual_design or 'unknown'}"
            )
        return design, actual_design

    def _design_live_patch(self, args: dict[str, Any]) -> dict[str, Any]:
        """Apply one bounded patch to the design in the current GUI window."""

        if self.profile != "de":
            raise RuntimeError("design.live_patch requires the ADS DE profile")
        de = self.namespace.get("de")
        if de is None:
            raise RuntimeError("ADS DE Python API is required")
        expected_design = _required_text(args, "design")
        design, actual_design = self._resolve_live_design(
            expected_design,
            activate=bool(args.get("activate", False)),
        )
        operations = args.get("operations")
        if not isinstance(operations, list) or not operations or len(operations) > 32:
            raise ValueError("design.live_patch requires 1..32 typed operations")

        normalized: list[dict[str, Any]] = []
        for index, operation in enumerate(operations):
            if not isinstance(operation, dict):
                raise TypeError(f"design.live_patch operation {index} must be an object")
            kind = _required_text(operation, "op")
            if kind == "set_instance_parameter":
                normalized.append(
                    {
                        "op": kind,
                        "instance": _required_text(operation, "instance"),
                        "parameter": _required_text(operation, "parameter"),
                        "expected_before": _required_text(operation, "expected_before"),
                        "value": _required_text(operation, "value"),
                    }
                )
                continue
            if kind == "add_instance":
                item = operation.get("item")
                at = operation.get("at")
                parameters = operation.get("parameters") or {}
                if (
                    not isinstance(item, list)
                    or len(item) != 3
                    or not all(isinstance(value, str) and value for value in item)
                ):
                    raise ValueError(f"design.live_patch operation {index} item is invalid")
                if (
                    not isinstance(at, list)
                    or len(at) != 2
                    or not all(
                        isinstance(value, int | float) and not isinstance(value, bool)
                        for value in at
                    )
                ):
                    raise ValueError(f"design.live_patch operation {index} at is invalid")
                if not isinstance(parameters, dict) or any(
                    not isinstance(name, str) or not name or not isinstance(value, str)
                    for name, value in parameters.items()
                ):
                    raise ValueError(f"design.live_patch operation {index} parameters are invalid")
                entry = {
                    "op": kind,
                    "name": _required_text(operation, "name"),
                    "item": list(item),
                    "at": list(at),
                    "parameters": dict(parameters),
                }
                if "angle" in operation:
                    angle = operation["angle"]
                    if not isinstance(angle, int | float) or isinstance(angle, bool):
                        raise ValueError(f"design.live_patch operation {index} angle is invalid")
                    entry["angle"] = angle
                normalized.append(entry)
                continue
            if kind == "add_wire":
                points = operation.get("points")
                if (
                    not isinstance(points, list)
                    or len(points) < 2
                    or any(
                        not isinstance(point, list)
                        or len(point) != 2
                        or any(
                            not isinstance(value, int | float) or isinstance(value, bool)
                            for value in point
                        )
                        for point in points
                    )
                ):
                    raise ValueError(f"design.live_patch operation {index} points are invalid")
                entry = {"op": kind, "points": [list(point) for point in points]}
                if operation.get("label") is not None:
                    entry["label"] = _required_text(operation, "label")
                normalized.append(entry)
                continue
            raise ValueError(f"unsupported ADS live design operation: {kind}")

        patch_id = str(args.get("patch_id") or "live-patch")[:80]
        prior_patch = self._live_patch_journal.get(patch_id)
        if prior_patch is not None:
            if prior_patch["design"] != actual_design:
                raise RuntimeError("ADS live patch id belongs to another design")
            return {**prior_patch["result"], "status": "preserved"}

        resolved: list[tuple[dict[str, Any], Any | None]] = []
        for operation in normalized:
            if operation["op"] == "add_instance":
                try:
                    design.instances[operation["name"]]
                except Exception:
                    resolved.append((operation, None))
                    continue
                raise RuntimeError(
                    f"ADS live patch precondition failed: instance {operation['name']} already exists"
                )
            if operation["op"] == "add_wire":
                resolved.append((operation, None))
                continue
            try:
                instance = design.instances[operation["instance"]]
                parameter = instance.parameters[operation["parameter"]]
            except Exception as exc:
                raise RuntimeError(
                    f"ADS object not found: {operation['instance']}.{operation['parameter']}"
                ) from exc
            before = str(parameter.value)
            if before != operation["expected_before"]:
                raise RuntimeError(
                    "ADS live patch precondition failed for "
                    f"{operation['instance']}.{operation['parameter']}: "
                    f"expected {operation['expected_before']}, got {before}"
                )
            resolved.append((operation, parameter))

        transaction_type = getattr(getattr(de, "db", None), "Transaction", None)
        if transaction_type is None:
            raise RuntimeError("ADS design transaction API is unavailable")
        inverse: list[dict[str, Any]] = []
        readback: list[dict[str, Any]] = []
        with transaction_type(design, f"EDA Bridge {patch_id}") as transaction:
            for operation, target in resolved:
                if operation["op"] == "set_instance_parameter":
                    target.value = operation["value"]
                    inverse.append(
                        {
                            "op": "restore_parameter",
                            "target": target,
                            "instance": operation["instance"],
                            "parameter": operation["parameter"],
                            "expected_current": operation["value"],
                            "value": operation["expected_before"],
                        }
                    )
                    continue
                if operation["op"] == "add_instance":
                    kwargs = {"name": operation["name"]}
                    if "angle" in operation:
                        kwargs["angle"] = operation["angle"]
                    instance = design.add_instance(
                        tuple(operation["item"]), tuple(operation["at"]), **kwargs
                    )
                    for name, value in operation["parameters"].items():
                        instance.parameters[name].value = value
                    inverse.append(
                        {
                            "op": "delete_created_object",
                            "target": instance,
                            "kind": "instance",
                            "name": operation["name"],
                        }
                    )
                    continue
                wire = design.add_wire([tuple(point) for point in operation["points"]])
                if operation.get("label"):
                    wire.add_wire_label(operation["label"])
                inverse.append(
                    {
                        "op": "delete_created_object",
                        "target": wire,
                        "kind": "wire",
                        "name": operation.get("label") or f"wire-{len(inverse) + 1}",
                    }
                )
            transaction.commit()

        try:
            for operation, target in resolved:
                if operation["op"] == "set_instance_parameter":
                    actual = str(target.value)
                    if actual != operation["value"]:
                        raise RuntimeError(
                            "ADS live patch readback failed for "
                            f"{operation['instance']}.{operation['parameter']}"
                        )
                    readback.append(
                        {
                            "instance": operation["instance"],
                            "parameter": operation["parameter"],
                            "before": operation["expected_before"],
                            "actual": actual,
                        }
                    )
                elif operation["op"] == "add_instance":
                    created = design.instances[operation["name"]]
                    actual_parameters = {
                        name: str(created.parameters[name].value)
                        for name in operation["parameters"]
                    }
                    if actual_parameters != operation["parameters"]:
                        raise RuntimeError(
                            f"ADS live patch readback failed for instance {operation['name']}"
                        )
                    readback.append(
                        {
                            "op": operation["op"],
                            "name": operation["name"],
                            "parameters": actual_parameters,
                        }
                    )
                else:
                    readback.append(
                        {
                            "op": operation["op"],
                            "point_count": len(operation["points"]),
                            "label": operation.get("label"),
                        }
                    )
        except Exception:
            self._rollback_live_inverse(
                design,
                inverse,
                transaction_type,
                f"EDA Bridge failed readback {patch_id}",
            )
            raise
        result = {
            "status": "passed",
            "design": actual_design,
            "patch_id": patch_id,
            "readback": readback,
            "reversible": True,
        }
        self._live_patch_journal[patch_id] = {
            "design": actual_design,
            "inverse": inverse,
            "result": result,
        }
        return result

    @staticmethod
    def _rollback_live_inverse(
        design: Any,
        inverse: list[dict[str, Any]],
        transaction_type: Any,
        title: str,
    ) -> None:
        with transaction_type(design, title) as transaction:
            for item in reversed(inverse):
                if item["op"] == "restore_parameter":
                    actual = str(item["target"].value)
                    if actual != item["expected_current"]:
                        raise RuntimeError(
                            "ADS live rollback refused because an edited parameter changed"
                        )
                    item["target"].value = item["value"]
                    continue
                delete_object = getattr(item["target"], "delete_object", None)
                if not callable(delete_object):
                    raise RuntimeError(f"ADS live rollback cannot delete created {item['kind']}")
                delete_object()
            transaction.commit()

    def _design_live_finalize(self, args: dict[str, Any]) -> dict[str, Any]:
        if self.profile != "de":
            raise RuntimeError("design.live_finalize requires the ADS DE profile")
        expected_design = _required_text(args, "design")
        action = _required_text(args, "action")
        if action not in {"keep_unsaved", "save", "discard_unsaved", "rollback_patch"}:
            raise ValueError("Unsupported ADS live finalize action")
        design, actual_design = self._resolve_live_design(
            expected_design,
            activate=bool(args.get("activate", False)),
        )
        if action == "keep_unsaved":
            return {"status": "passed", "design": actual_design, "action": action}
        if action == "rollback_patch":
            patch_id = _required_text(args, "patch_id")
            record = self._live_patch_journal.get(patch_id)
            if record is None or record["design"] != actual_design:
                raise RuntimeError("ADS live patch is not available for rollback")
            de = self.namespace.get("de")
            transaction_type = getattr(getattr(de, "db", None), "Transaction", None)
            if transaction_type is None:
                raise RuntimeError("ADS design transaction API is unavailable")
            self._rollback_live_inverse(
                design,
                record["inverse"],
                transaction_type,
                f"EDA Bridge rollback {patch_id}",
            )
            del self._live_patch_journal[patch_id]
            return {
                "status": "passed",
                "design": actual_design,
                "action": action,
                "patch_id": patch_id,
            }

        decision = args.get("decision")
        if not isinstance(decision, dict):
            raise ValueError("save and discard_unsaved require a decision object")
        authorization = _required_text(decision, "authorization")
        reason = _required_text(decision, "reason")
        if authorization not in {"user-confirmed", "agent-owned-session"}:
            raise ValueError("decision.authorization must be user-confirmed or agent-owned-session")
        if (
            action == "discard_unsaved"
            and authorization == "agent-owned-session"
            and not os.environ.get("ADS_AGENT_MANAGED_SESSION_ID")
        ):
            raise PermissionError(
                "discard_unsaved agent-owned-session policy requires a managed ADS session"
            )
        if action == "save":
            design.save_design()
        else:
            design.revert_design()
        self._live_patch_journal.clear()
        return {
            "status": "passed",
            "design": actual_design,
            "action": action,
            "decision": {"authorization": authorization, "reason": reason},
        }

    def _context_capture_active_design(self) -> dict[str, Any]:
        if self.profile != "de":
            raise RuntimeError("context_capture_active_design requires the ADS DE profile")
        de_app = self.namespace.get("de_app")
        current_window = getattr(de_app, "current_window", None) if de_app is not None else None
        design_from_window = (
            getattr(de_app, "get_design_in_uu_from_window", None) if de_app is not None else None
        )
        if not callable(current_window) or not callable(design_from_window):
            raise RuntimeError("ADS current-design window APIs are unavailable")
        window = current_window()
        try:
            design = design_from_window(window) if window is not None else None
        except Exception:
            design = None
        if design is None:
            raise RuntimeError("Activate one ADS design window before capturing Context")
        return self.contexts.capture_design(design, window, "agent-active-design")

    def _runtime_snapshot(self, args: dict[str, Any]) -> dict[str, Any]:
        detail = str(args.get("detail") or "compact")
        if detail not in {"compact", "full"}:
            raise ValueError("runtime_snapshot detail must be 'compact' or 'full'")
        since_revision = args.get("since_revision")
        if since_revision is not None and not isinstance(since_revision, str):
            raise ValueError("runtime_snapshot since_revision must be a string")

        status = self._status(detail=detail)
        capabilities = self._capabilities(status)
        context_summary = (
            self.contexts.summary()
            if getattr(self, "contexts", None) is not None
            else {"count": 0, "max_contexts": 0, "latest": None}
        )
        latest_context = (
            self._compact_context(context_summary["latest"]) if context_summary["latest"] else None
        )
        ui = dict(status.get("ui") or {})
        if detail == "compact":
            ui = {
                key: ui.get(key)
                for key in (
                    "application_ready",
                    "modal_blocking",
                    "visible_window_count",
                    "active_window",
                )
                if key in ui
            }

        state = {
            "workspace": {
                "is_open": status.get("workspace_is_open") is True,
                "path": status.get("workspace")
                if isinstance(status.get("workspace"), str)
                else None,
            },
            "ui": ui,
            "contexts": {
                "count": context_summary["count"],
                "max_contexts": context_summary["max_contexts"],
                "latest": latest_context,
            },
            "shutdown": status.get("shutdown") or {"state": "idle"},
            "dds": self._dds_state(detail),
        }
        capability_states = {
            descriptor["id"]: descriptor["state"] for descriptor in capabilities["descriptors"]
        }
        stable_payload = {
            "identity": {
                "slot": self.slot,
                "profile": self.profile,
                "pid": os.getpid(),
                "hpeesof_dir": status.get("hpeesof_dir"),
                "display": status.get("display"),
            },
            "state": state,
            "capability_states": capability_states,
        }
        encoded = json.dumps(
            stable_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        revision = hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:20]
        captured_at = datetime.now(timezone.utc).isoformat()
        if since_revision == revision:
            return {
                "schema_version": RUNTIME_SNAPSHOT_SCHEMA_VERSION,
                "captured_at": captured_at,
                "state_revision": revision,
                "changed": False,
                "identity": stable_payload["identity"],
            }
        return {
            "schema_version": RUNTIME_SNAPSHOT_SCHEMA_VERSION,
            "captured_at": captured_at,
            "state_revision": revision,
            "changed": True,
            "detail": detail,
            **stable_payload,
            "recommended_safe_actions": self._recommended_safe_actions(stable_payload),
        }

    @staticmethod
    def _compact_context(context: dict[str, Any]) -> dict[str, Any]:
        freshness = context.get("freshness") or {}
        return {
            "context_id": context.get("context_id"),
            "target": context.get("target"),
            "selection": {
                "count": (context.get("selection") or {}).get("count"),
                "truncated": (context.get("selection") or {}).get("truncated"),
            },
            "freshness": {
                "state": freshness.get("state"),
                "generation": freshness.get("generation"),
                "last_refreshed_at": freshness.get("last_refreshed_at"),
            },
            "context_ref": context.get("context_ref"),
        }

    def _dds_state(self, detail: str) -> dict[str, Any]:
        if self.profile != "dds":
            return {"available": False, "reason": "profile_not_dds"}
        dds = getattr(self, "namespace", {}).get("dds")
        if dds is None:
            return {"available": False, "reason": "dds_python_unavailable"}
        try:
            files = list(dds.get_dds_files())
        except Exception as exc:
            return {
                "available": False,
                "reason": "dds_inventory_failed",
                "error": str(exc) or f"{type(exc).__name__}: {exc!r}",
            }
        result: dict[str, Any] = {"available": True, "open_file_count": len(files)}
        if detail == "full":
            result["open_files"] = [
                {
                    "name": _bounded_text(getattr(item, "name", ""), 300),
                    "path": _bounded_text(getattr(item, "path", ""), 1024),
                }
                for item in files[:20]
            ]
            result["truncated"] = len(files) > 20
        return result

    @staticmethod
    def _recommended_safe_actions(snapshot: dict[str, Any]) -> list[str]:
        state = snapshot["state"]
        if (state.get("ui") or {}).get("modal_blocking"):
            return ["dialog_snapshot"]
        if snapshot["identity"].get("profile") == "de" and not (state.get("workspace") or {}).get(
            "is_open"
        ):
            return ["open_workspace"]
        if (state.get("contexts") or {}).get("count", 0) == 0:
            return ["context_capabilities"]
        return ["context_list"]

    def _ael_workspace_path(self) -> dict[str, Any]:
        if self.profile != "de":
            raise RuntimeError("ael_workspace_path requires the DE bridge profile")
        ael = self.namespace.get("ael")
        if ael is None:
            raise RuntimeError("keysight.ads.ael is unavailable")
        workspace_path = ael.call.de_get_open_workspace_pathname()
        return {
            "function": "de_get_open_workspace_pathname",
            "workspace_path": str(workspace_path or ""),
            "bounded": True,
        }

    def _open_workspace(self, args: dict[str, Any]) -> dict[str, Any]:
        if self.profile != "de":
            raise RuntimeError("open_workspace requires the DE bridge profile")
        de = self.namespace.get("de")
        if de is None:
            raise RuntimeError("keysight.ads.de is unavailable")
        workspace = Path(_required_text(args, "workspace")).expanduser().resolve()
        if not workspace.is_dir() or not (
            (workspace / "workspace.ads").is_file()
            or ((workspace / "lib.defs").is_file() and (workspace / "cds.lib").is_file())
        ):
            raise ValueError(f"Path does not look like an ADS workspace: {workspace}")
        before = str(de.active_workspace().path) if de.workspace_is_open() else None
        if before is not None and not _same_path(before, workspace):
            raise RuntimeError(
                f"A different workspace is already open: {before}. "
                "The bounded command never closes or force-switches workspaces."
            )
        opened = False
        if before is None:
            de.open_workspace(str(workspace))
            opened = True
        actual = str(de.active_workspace().path) if de.workspace_is_open() else None
        if not _same_path(actual, workspace):
            raise RuntimeError(f"ADS did not bind the requested workspace: {actual}")
        return {
            "workspace": actual,
            "opened": opened,
            "verified": True,
            "bounded": True,
        }

    def _safe_shutdown(self) -> dict[str, Any]:
        if self.profile != "de":
            raise RuntimeError("safe_shutdown requires the DE bridge profile")
        modal = self._modal_state()
        if modal.get("modal_blocking"):
            return {
                "accepted": False,
                "reason": "modal_dialog_active",
                "modal": modal,
                "bounded": True,
            }
        de_app = self.namespace.get("de_app")
        prompt = (
            getattr(de_app, "prompt_and_save_modified_workspace", None)
            if de_app is not None
            else None
        )
        exit_application = getattr(de_app, "exit_application", None) if de_app is not None else None
        if not callable(prompt) or not callable(exit_application):
            raise RuntimeError(
                "This ADS runtime does not expose de.app.prompt_and_save_modified_workspace() "
                "and de.app.exit_application(); no fallback will discard unsaved work."
            )
        current = self._shutdown_status()
        if current.get("state") in {"scheduled", "prompting", "exiting"}:
            return {"accepted": True, "shutdown": current, "bounded": True}

        # Run prompting on the Qt event loop after the authenticated response is returned.
        self._set_shutdown_state("scheduled")
        QtCore.QTimer.singleShot(100, self._prompt_then_exit)
        return {
            "accepted": True,
            "state": "scheduled",
            "method": "prompt_and_save_modified_workspace_then_exit_application",
            "bounded": True,
        }

    def _prompt_then_exit(self) -> None:
        de_app = self.namespace.get("de_app")
        prompt = (
            getattr(de_app, "prompt_and_save_modified_workspace", None)
            if de_app is not None
            else None
        )
        exit_application = getattr(de_app, "exit_application", None) if de_app is not None else None
        try:
            self._set_shutdown_state("prompting")
            if not bool(prompt()):
                self._set_shutdown_state("cancelled", reason="user_cancelled")
                return
            self._set_shutdown_state("exiting")
            exit_application(0)
        except Exception as exc:
            self._set_shutdown_state("failed", error=str(exc))

    def _set_shutdown_state(self, state: str, **details: Any) -> None:
        self._shutdown_state = {"state": state, **details}

    def _shutdown_status(self) -> dict[str, Any]:
        current = getattr(self, "_shutdown_state", None)
        return dict(current) if isinstance(current, dict) else {"state": "idle"}

    def _dialog_snapshot(self, include_image: bool = False) -> dict[str, Any]:
        return self._dialog_snapshot_data(include_image)

    def _dialog_snapshot_data(self, include_image: bool = False) -> dict[str, Any]:
        application = QtWidgets.QApplication.instance()
        widget = application.activeModalWidget() if application is not None else None
        if widget is None:
            return {"present": False, "bounded": True}

        labels: list[str] = []
        label_type = getattr(QtWidgets, "QLabel", None)
        if label_type is not None:
            try:
                label_widgets = list(widget.findChildren(label_type))
            except Exception:
                label_widgets = []
            for label in label_widgets[:80]:
                text = self._widget_text(label, "text", 500)
                if text and text not in labels:
                    labels.append(text)

        buttons: list[dict[str, Any]] = []
        button_type = getattr(QtWidgets, "QAbstractButton", None)
        if button_type is not None:
            try:
                button_widgets = list(widget.findChildren(button_type))
            except Exception:
                button_widgets = []
            for index, button in enumerate(button_widgets[:80]):
                item = self._button_summary(widget, button, index)
                buttons.append(item)

        identity = {
            "pid": os.getpid(),
            "class_name": type(widget).__name__,
            "object_name": self._widget_text(widget, "objectName", 160),
            "title": self._widget_text(widget, "windowTitle", 300),
            "labels": labels,
            "buttons": buttons,
        }
        encoded = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        snapshot: dict[str, Any] = {
            "present": True,
            **identity,
            "dialog_fingerprint": hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
            "geometry": self._widget_geometry(widget),
            "bounded": True,
        }
        if include_image:
            snapshot["image_png_base64"] = self._widget_png_base64(widget)
        return snapshot

    def _dialog_action(self, args: dict[str, Any]) -> dict[str, Any]:
        expected_fingerprint = _required_text(args, "dialog_fingerprint")
        button_id = _required_text(args, "button_id")
        decision = args.get("decision")
        if not isinstance(decision, dict):
            raise ValueError("decision must be an object")
        risk = _required_text(decision, "risk")
        authorization = _required_text(decision, "authorization")
        reason = _required_text(decision, "reason")
        if risk not in {"low", "medium", "high"}:
            raise ValueError("decision.risk must be low, medium, or high")
        if authorization not in {"automatic", "workflow-policy", "user-confirmed"}:
            raise ValueError(
                "decision.authorization must be automatic, workflow-policy, or user-confirmed"
            )

        snapshot = self._dialog_snapshot_data(False)
        if not snapshot.get("present"):
            raise RuntimeError("No active modal dialog is available for the requested action")
        if snapshot.get("dialog_fingerprint") != expected_fingerprint:
            raise RuntimeError("The active dialog changed after observation; take a fresh snapshot")
        button = next(
            (item for item in snapshot.get("buttons", []) if item.get("button_id") == button_id),
            None,
        )
        if not isinstance(button, dict):
            raise ValueError("button_id is not present in the current dialog")
        if not button.get("visible") or not button.get("enabled"):
            raise RuntimeError("The selected dialog button is not visible and enabled")

        declared_rank = {"low": 0, "medium": 1, "high": 2}[risk]
        floor = str(button.get("risk_floor") or "low")
        floor_rank = {"low": 0, "medium": 1, "high": 2}[floor]
        if declared_rank < floor_rank:
            raise PermissionError(f"The selected Qt button requires at least {floor!r} risk")
        if risk == "medium" and authorization == "automatic":
            raise PermissionError(
                "Medium-risk dialog actions require workflow-policy or user-confirmed authorization"
            )
        if risk == "high" and authorization != "user-confirmed":
            raise PermissionError("High-risk dialog actions require user-confirmed authorization")

        self._set_dialog_action_state(
            "scheduled",
            dialog_fingerprint=expected_fingerprint,
            button_id=button_id,
        )
        QtCore.QTimer.singleShot(
            0,
            lambda: self._actuate_dialog_button(expected_fingerprint, button_id),
        )
        return {
            "accepted": True,
            "state": "scheduled",
            "dialog_fingerprint": expected_fingerprint,
            "button": button,
            "decision": {
                "risk": risk,
                "authorization": authorization,
                "reason": reason,
            },
            "bounded": True,
        }

    def _actuate_dialog_button(self, expected_fingerprint: str, button_id: str) -> None:
        """Rebind a scheduled action to the still-active modal before clicking it."""
        try:
            snapshot = self._dialog_snapshot_data(False)
            if not snapshot.get("present"):
                self._set_dialog_action_state(
                    "rejected",
                    reason="dialog_absent_before_actuation",
                    dialog_fingerprint=expected_fingerprint,
                    button_id=button_id,
                )
                return
            if snapshot.get("dialog_fingerprint") != expected_fingerprint:
                self._set_dialog_action_state(
                    "rejected",
                    reason="dialog_changed_before_actuation",
                    dialog_fingerprint=expected_fingerprint,
                    observed_fingerprint=snapshot.get("dialog_fingerprint"),
                    button_id=button_id,
                )
                return
            button = next(
                (
                    item
                    for item in snapshot.get("buttons", [])
                    if item.get("button_id") == button_id
                ),
                None,
            )
            if not isinstance(button, dict):
                self._set_dialog_action_state(
                    "rejected",
                    reason="button_absent_before_actuation",
                    dialog_fingerprint=expected_fingerprint,
                    button_id=button_id,
                )
                return
            if not self._click_fresh_dialog_button(button):
                self._set_dialog_action_state(
                    "rejected",
                    reason="button_changed_before_actuation",
                    dialog_fingerprint=expected_fingerprint,
                    button_id=button_id,
                )
                return
            if not button.get("visible") or not button.get("enabled"):
                self._set_dialog_action_state(
                    "rejected",
                    reason="button_unavailable_before_actuation",
                    dialog_fingerprint=expected_fingerprint,
                    button_id=button_id,
                )
                return
            self._set_dialog_action_state(
                "actuated",
                dialog_fingerprint=expected_fingerprint,
                button_id=button_id,
            )
        except Exception as exc:
            self._set_dialog_action_state(
                "failed",
                error=str(exc),
                dialog_fingerprint=expected_fingerprint,
                button_id=button_id,
            )

    def _click_fresh_dialog_button(self, expected: dict[str, Any]) -> bool:
        """Reacquire a Qt button after semantic inspection may replace wrappers.

        Some native ADS dialogs rebuild their QDialogButtonBox controls while
        standard-button roles are queried. The wrappers collected for the
        fingerprint can therefore already be invalid even though the dialog is
        unchanged. Reacquire by the fingerprinted index, then compare raw stable
        fields without another role query before clicking.
        """
        application = QtWidgets.QApplication.instance()
        dialog = application.activeModalWidget() if application is not None else None
        button_type = getattr(QtWidgets, "QAbstractButton", None)
        if dialog is None or button_type is None:
            return False
        try:
            buttons = list(dialog.findChildren(button_type))
            index = int(expected.get("index"))
            target = buttons[index]
        except (IndexError, TypeError, ValueError):
            return False
        if type(target).__name__ != expected.get("class_name"):
            return False
        if self._widget_text(target, "objectName", 160) != expected.get("object_name"):
            return False
        if self._widget_text(target, "text", 300) != expected.get("text"):
            return False
        if not self._widget_bool(target, "isVisible") or not self._widget_bool(target, "isEnabled"):
            return False
        # Keep the dialog and the full fresh wrapper list alive until click()
        # returns. Native ADS dialogs can invalidate a child wrapper when those
        # owning Python references leave scope, even while the C++ dialog remains.
        target.click()
        return True

    def _set_dialog_action_state(self, state: str, **details: Any) -> None:
        self._dialog_action_state = {"state": state, **details}

    def _dialog_action_status(self) -> dict[str, Any]:
        current = getattr(self, "_dialog_action_state", None)
        return dict(current) if isinstance(current, dict) else {"state": "idle"}

    def _button_summary(self, dialog: Any, button: Any, index: int) -> dict[str, Any]:
        standard_value: int | None = None
        standard_name = ""
        role_value: int | None = None
        role_name = ""
        box_type = getattr(QtWidgets, "QDialogButtonBox", None)
        if box_type is not None:
            try:
                boxes = list(dialog.findChildren(box_type))
            except Exception:
                boxes = []
            for box in boxes:
                try:
                    standard = box.standardButton(button)
                    candidate = self._enum_int(standard)
                    if candidate:
                        standard_value = candidate
                        standard_name = str(standard)
                    role = box.buttonRole(button)
                    candidate_role = self._enum_int(role)
                    if candidate or candidate_role not in {None, -1}:
                        role_value = candidate_role
                        role_name = str(role)
                        break
                except Exception:
                    continue
        seed = {
            "index": index,
            "class_name": type(button).__name__,
            "object_name": self._widget_text(button, "objectName", 160),
            "text": self._widget_text(button, "text", 300),
            "standard_button": standard_value,
            "button_role": role_value,
        }
        encoded = json.dumps(seed, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        medium_standard_buttons = {
            0x00000800,  # Save
            0x00001000,  # SaveAll
            0x00002000,  # Open
            0x00004000,  # Yes
            0x00008000,  # YesToAll
            0x00010000,  # No
            0x00020000,  # NoToAll
            0x02000000,  # Apply
            0x08000000,  # RestoreDefaults
        }
        risk_floor = (
            "high"
            if role_value == 2 or standard_value == 0x00800000
            else "medium"
            if role_value in {5, 6, 8} or standard_value in medium_standard_buttons
            else "low"
        )
        return {
            "button_id": hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:20],
            **seed,
            "standard_button_name": standard_name,
            "button_role_name": role_name,
            "accessible_name": self._widget_text(button, "accessibleName", 300),
            "tool_tip": self._widget_text(button, "toolTip", 300),
            "visible": self._widget_bool(button, "isVisible"),
            "enabled": self._widget_bool(button, "isEnabled"),
            "risk_floor": risk_floor,
        }

    @staticmethod
    def _enum_int(value: Any) -> int | None:
        try:
            return int(value.value)
        except (AttributeError, TypeError, ValueError):
            try:
                return int(value)
            except (TypeError, ValueError):
                return None

    @staticmethod
    def _widget_text(widget: Any, method: str, limit: int) -> str:
        try:
            return str(getattr(widget, method)() or "")[:limit]
        except Exception:
            return ""

    @staticmethod
    def _widget_bool(widget: Any, method: str) -> bool:
        try:
            return bool(getattr(widget, method)())
        except Exception:
            return False

    @staticmethod
    def _widget_geometry(widget: Any) -> dict[str, int] | None:
        try:
            geometry = widget.frameGeometry()
            return {
                "x": int(geometry.x()),
                "y": int(geometry.y()),
                "width": int(geometry.width()),
                "height": int(geometry.height()),
            }
        except Exception:
            return None

    @staticmethod
    def _widget_png_base64(widget: Any) -> str:
        try:
            byte_array = QtCore.QByteArray()
            buffer = QtCore.QBuffer(byte_array)
            write_only = getattr(QtCore.QIODevice, "WriteOnly", None)
            if write_only is None:
                write_only = QtCore.QIODevice.OpenModeFlag.WriteOnly
            if not buffer.open(write_only) or not widget.grab().save(buffer, "PNG"):
                raise RuntimeError("Qt could not capture the active dialog")
            return base64.b64encode(bytes(byte_array)).decode("ascii")
        except Exception as exc:
            raise RuntimeError(f"Could not capture the active dialog image: {exc}") from exc

    def _dds_readback(self, args: dict[str, Any]) -> dict[str, Any]:
        if self.profile != "dds":
            raise RuntimeError("dds_readback requires the DDS bridge profile")
        dds = self.namespace.get("dds")
        if dds is None:
            raise RuntimeError("keysight.ads.dds is unavailable")
        workspace = Path(_required_text(args, "workspace")).expanduser().resolve()
        dataset_path = Path(_required_text(args, "dataset")).expanduser().resolve()
        if not workspace.is_dir():
            raise FileNotFoundError(f"Workspace directory not found: {workspace}")
        if not dataset_path.is_file():
            raise FileNotFoundError(f"Dataset not found: {dataset_path}")
        output_name = "ads_agent_dds_readback.dds"
        output_path = workspace / output_name
        if output_path.exists():
            raise FileExistsError(f"Refusing to overwrite existing DDS file: {output_path}")
        dds.init_dds_path(workspace)
        dds_file = dds.new_dds_file(dataset_path, workspace)
        dds_file.add_dataset_alias("agent_dataset", str(dataset_path))
        page = dds_file.pages[0]
        page.name = "ADS Agent dataset readback"
        expression = "R1_v"
        equation = page.add_equation("agent_readback", expression)
        values = equation.variable.to_dataframe().values.tolist()
        dds_file.save(output_name, workspace)
        return {
            "ok": equation.status == "Valid" and bool(values) and output_path.is_file(),
            "workspace": str(workspace),
            "dataset_path": str(dataset_path),
            "dds_path": str(output_path),
            "equation": equation.expression,
            "equation_status": equation.status,
            "row_count": len(values),
            "dataset_aliases": dict(dds_file.dataset_aliases),
            "bounded": True,
        }

    def _status(self, detail: str = "full") -> dict[str, Any]:
        result: dict[str, Any] = {
            "profile": self.profile,
            "slot": self.slot,
            "pid": os.getpid(),
            "display": os.environ.get("DISPLAY"),
            "home": os.environ.get("HOME") or os.environ.get("USERPROFILE"),
            "hpeesof_dir": os.environ.get("HPEESOF_DIR"),
            "python_executable": sys.executable,
            "ui": self._ui_state(include_windows=detail == "full"),
            "shutdown": self._shutdown_status(),
            "dialog_action": self._dialog_action_status(),
        }
        contexts = getattr(self, "contexts", None)
        if contexts is not None:
            result["contexts"] = contexts.capabilities()
        de = getattr(self, "namespace", {}).get("de")
        if de is not None:
            for name in ("is_pde_app", "running_automation", "workspace_is_open"):
                try:
                    result[name] = bool(getattr(de, name)())
                except Exception as exc:
                    result[name] = {"error": str(exc)}
            if result.get("workspace_is_open") is True:
                try:
                    result["workspace"] = str(de.active_workspace().path)
                except Exception as exc:
                    result["workspace"] = {"error": str(exc)}
        return result

    def _modal_state(self) -> dict[str, Any]:
        snapshot = self._dialog_snapshot(False)
        if not snapshot.get("present"):
            return {"modal_blocking": False}
        return {
            "modal_blocking": True,
            "title": snapshot.get("title"),
            "class_name": snapshot.get("class_name"),
            "visible": True,
            "dialog": snapshot,
        }

    def _ui_state(self, include_windows: bool = True) -> dict[str, Any]:
        result = self._modal_state()
        application = QtWidgets.QApplication.instance()
        if application is None:
            return {
                **result,
                "application_ready": False,
                "visible_window_count": 0,
                "windows": [],
            }
        windows: list[dict[str, Any]] = []
        try:
            top_level = list(application.topLevelWidgets())
        except Exception:
            top_level = []
        visible_count = 0
        for widget in top_level:
            try:
                if widget.isVisible():
                    visible_count += 1
                    if include_windows and len(windows) < 20:
                        windows.append(self._widget_summary(widget))
            except Exception:
                continue
        try:
            active = application.activeWindow()
        except Exception:
            active = None
        result = {
            **result,
            "application_ready": True,
            "visible_window_count": visible_count,
            "active_window": self._widget_summary(active) if active is not None else None,
        }
        if include_windows:
            result.update({"windows_truncated": visible_count > len(windows), "windows": windows})
        return result

    @staticmethod
    def _widget_summary(widget: Any) -> dict[str, Any]:
        try:
            title = str(widget.windowTitle() or "")[:160]
        except Exception:
            title = ""
        try:
            visible = bool(widget.isVisible())
        except Exception:
            visible = False
        return {"title": title, "class_name": type(widget).__name__, "visible": visible}


def _required_text(payload: dict[str, Any], name: str) -> str:
    value = payload.get(name)
    if not isinstance(value, str) or not value:
        raise ValueError(f"{name} must be a non-empty string")
    return value


def _bounded_text(value: Any, limit: int) -> str:
    try:
        return str(value or "")[:limit]
    except Exception:
        return ""


def _same_path(left: str | Path | None, right: str | Path | None) -> bool:
    if left is None or right is None:
        return False
    left_path = Path(left).expanduser().resolve()
    right_path = Path(right).expanduser().resolve()
    try:
        return left_path.samefile(right_path)
    except OSError:
        return os.path.normcase(str(left_path)) == os.path.normcase(str(right_path))


class BridgeServer:
    def __init__(self, profile: str) -> None:
        self.profile = profile
        self.slot = _normalized_slot()
        self._token = os.environ.get("ADS_AGENT_BRIDGE_TOKEN") or secrets.token_hex(24)
        self._dispatcher = _Dispatcher()
        self._runtime = _Runtime(profile, self.slot)
        self._socket: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._port: int | None = None
        self._started_at: str | None = None

    @property
    def contexts(self) -> ContextRegistry:
        return self._runtime.contexts

    @property
    def staging(self) -> RemoteStagingQueue:
        return self._runtime.staging

    def start(self) -> None:
        self._dispatcher.start()
        self._socket, self._port = self._bind()
        self._started_at = datetime.now(timezone.utc).isoformat()
        self._write_session()
        self._thread = threading.Thread(target=self._serve, name="ads-agent-bridge", daemon=True)
        self._thread.start()
        print(f"ADS Agent Bridge [{self.slot}/{self.profile}] listening on {HOST}:{self._port}")

    def stop(self) -> None:
        self._stop.set()
        self._runtime.contexts.stop()
        self._dispatcher.stop()
        sock, self._socket = self._socket, None
        if sock is not None:
            with contextlib.suppress(OSError):
                sock.close()
        self._remove_owned_session()

    def _bind(self) -> tuple[socket.socket, int]:
        key = f"ADS_AGENT_BRIDGE_PORT_{self.profile.upper()}"
        base = int(os.environ.get(key, BASE_PORTS[self.profile]))
        last_error: OSError | None = None
        for port in range(base, base + 25):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                sock.bind((HOST, port))
                sock.listen()
                sock.settimeout(0.5)
                return sock, port
            except OSError as exc:
                last_error = exc
                sock.close()
        raise RuntimeError(f"No free localhost bridge port near {base}: {last_error}")

    def _serve(self) -> None:
        assert self._socket is not None
        while not self._stop.is_set():
            try:
                conn, _ = self._socket.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn: socket.socket) -> None:
        with conn:
            try:
                raw = b""
                while len(raw) <= MAX_REQUEST_BYTES:
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    raw += chunk
                if len(raw) > MAX_REQUEST_BYTES:
                    raise ValueError("Request too large")
                request = json.loads(raw.decode("utf-8"))
                if not isinstance(request, dict) or request.get("token") != self._token:
                    response = _error("Unauthorized")
                else:
                    command = _required_text(request, "command")
                    args = request.get("args", {})
                    if not isinstance(args, dict):
                        raise ValueError("args must be an object")
                    timeout = float(
                        (args.get("plan") or {}).get("limits", {}).get("timeout_seconds", 60)
                    )
                    response = self._dispatcher.call(
                        lambda: self._runtime.execute(command, args), timeout=timeout
                    )
            except Exception as exc:
                response = _error(exc)
            conn.sendall((json.dumps(response, ensure_ascii=False) + "\n").encode("utf-8"))

    def _write_session(self) -> None:
        path = _session_path(self.slot, self.profile)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
        payload = {
            "schema_version": 1,
            "pid": os.getpid(),
            "host": HOST,
            "port": self._port,
            "token": self._token,
            "slot": self.slot,
            "profile": self.profile,
            "display": os.environ.get("DISPLAY"),
            "started_at": self._started_at,
            "ads_version": os.environ.get("HPEESOF_DIR", ""),
            "managed_session_id": os.environ.get("ADS_AGENT_MANAGED_SESSION_ID"),
        }
        temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        with contextlib.suppress(OSError):
            temporary.chmod(0o600)
        os.replace(temporary, path)

    def _remove_owned_session(self) -> None:
        path = _session_path(self.slot, self.profile)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            if payload.get("pid") == os.getpid() and payload.get("token") == self._token:
                path.unlink()
        except (OSError, ValueError):
            pass
