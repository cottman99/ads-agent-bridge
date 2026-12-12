"""Protocol v2 adapter between eda-bridge-runtime and Keysight ADS."""

from __future__ import annotations

import ast
import os
import re
import shutil
import socket
import sys
import textwrap
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from eda_bridge_runtime.adapter import Adapter, AdapterContext, AdapterResult
from eda_bridge_runtime.errors import ExecutionError
from eda_bridge_runtime.jobs import JobStore
from eda_bridge_runtime.ledger import ExecutionLedger
from eda_bridge_runtime.protocol import (
    ALL_BRIDGE_OPS,
    FAST_OPS_LIST,
    RequestEnvelope,
    ResponseEnvelope,
)
from eda_bridge_runtime.runtime import Runtime
from eda_bridge_runtime.service import DurableService
from eda_bridge_runtime.supervisor import run_job_worker
from eda_bridge_runtime.transport import serve_json_lines

from . import __version__
from .addon.AdsAgentBridge.context import get_context_refs, list_context_refs
from .bridge_client import list_sessions, normalize_slot, runtime_dir
from .bridge_client import request as bridge_request
from .config import configured_instances, select_instance
from .discovery import discover
from .docs_kb import get_document
from .docs_kb import query as query_docs
from .docs_kb import status as docs_status
from .native_program import execute_native_program


def _prune_oldest_dirs(root: Path, *, keep: int = 2) -> None:
    """Keep at most `keep` newest subdirectories under `root`, removing older ones."""
    try:
        dirs = [p for p in root.iterdir() if p.is_dir()]
    except OSError:
        return
    if len(dirs) <= keep:
        return
    dirs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    for stale in dirs[keep:]:
        shutil.rmtree(stale, ignore_errors=True)


_OPERATIONS: dict[str, dict[str, Any]] = {
    "bridge.info": {"handler": "_execute_bridge_info", "mutates": False},
    "context.list": {"handler": "_execute_context_list", "mutates": False},
    "context.get": {"handler": "_execute_context_get", "mutates": False},
    "docs.status": {"handler": "_execute_docs_status", "mutates": False},
    "docs.query": {"handler": "_execute_docs_query", "mutates": False},
    "docs.get": {"handler": "_execute_docs_get", "mutates": False},
    "docs.symbol": {"handler": "_execute_docs_symbol", "mutates": False},
    "job.status": {"handler": "_execute_job_status", "mutates": False},
    "job.cancel": {"handler": "_execute_job_cancel", "mutates": False},
    "eda.inspect": {"handler": "_execute_eda_inspect", "mutates": False},
    "eda.live_patch": {"handler": "_execute_eda_live_patch", "mutates": True},
    "eda.copy_solve": {"handler": "_execute_eda_copy_solve", "mutates": True},
    "eda.rollback": {"handler": "_execute_eda_rollback", "mutates": True},
}

_PROMPT_HINT = (
    "Keysight ADS bridge (Protocol v2). Resolve [ADS · ...](eda://c/<id>) refs via context.get; "
    "use eda.inspect for read-only live queries, eda.run(mode='live') (alias live_patch) as the "
    "default way to operate directly on the open workspace (open workspace/design in GUI via "
    "de.open_workspace + de.open_design + ael.call.de_bring_context_to_top_or_open_new_window, "
    "single-Ctrl+Z live edits, optional same-workspace branch_name), eda.run(mode='background') "
    "for detached in-place circuit/Momentum solves without cloning the workspace, and "
    "eda.run(mode='copy_solve') only when an isolated sandbox copy is explicitly needed. "
    "In-place programmatic rollback is retired; use native Ctrl+Z in ADS. "
    "save_policy defaults to user_approval; user_approval and agent_decided do not auto-save "
    "except new branches. auto_save saves the DE target after successful validation; DDS is unsupported."
)


def default_ledger_path() -> Path:
    return runtime_dir() / "execution-ledger.sqlite3"


def _normalize_program_source(code: str, *, entrypoint: str = "run") -> str:
    """Allow either ``def run(api, context): ...`` or a concise snippet setting ``result``."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return code
    has_entry = any(
        isinstance(node, ast.FunctionDef) and node.name == entrypoint for node in tree.body
    )
    if has_entry:
        return code
    indented = textwrap.indent(code, "    ")
    return (
        f"def {entrypoint}(api, context):\n"
        f"    ctx = context\n"
        f"    result = None\n"
        f"{indented}\n"
        f"    if isinstance(result, dict):\n"
        f"        return result\n"
        f"    return {{'value': result}}\n"
    )


def _select_instance_for_request(payload: dict[str, Any], target: dict[str, Any]):
    explicit_id = payload.get("instance") or target.get("instance")
    if explicit_id:
        return select_instance(str(explicit_id))
    wanted_ver = str(payload.get("eda_version") or target.get("eda_version") or "").strip()
    if wanted_ver:
        needle = wanted_ver.lower()
        candidates = configured_instances() or discover()
        for inst in candidates:
            haystack = {
                str(inst.product_version or "").strip().lower(),
                str(inst.year or "").strip().lower(),
                str(inst.instance_id or "").strip().lower(),
            }
            if needle in haystack or (inst.year and needle.startswith(f"{inst.year}.")):
                return inst
    return select_instance(None)


def _profile_from_target(target: dict[str, Any], payload: dict[str, Any]) -> str:
    explicit = str(payload.get("profile") or target.get("profile") or "").strip().lower()
    if explicit in {"de", "dds"}:
        return explicit
    editor = str(target.get("editor") or "").strip().lower()
    scope = str(target.get("scope") or "").strip().lower()
    if editor == "dds" or scope == "dds":
        return "dds"
    return "de"


def _workspace_from_request(payload: dict[str, Any], target: dict[str, Any]) -> str | None:
    for raw in (
        payload.get("workspace"),
        payload.get("workspace_or_project"),
        target.get("workspace_or_project"),
        target.get("workspace"),
        target.get("project"),
    ):
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return None


def _optional_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _cellview_from_request(payload: dict[str, Any], target: dict[str, Any]) -> str | None:
    for raw in (
        payload.get("cellview"),
        payload.get("design_or_cellview"),
        target.get("design_or_cellview"),
        target.get("cellview"),
        target.get("design"),
    ):
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return None


class AdsAdapter(Adapter):
    """Protocol v2 adapter implementing the 13 canonical bridge operations for Keysight ADS."""

    name = "ads-agent-bridge"
    version = __version__

    def capabilities(self, target: dict[str, Any] | None = None) -> dict[str, Any]:
        del target
        return {
            "bridge": "ads",
            "bridge_version": __version__,
            "eda": "ads",
            "operations": sorted(_OPERATIONS),
            "fast_ops": list(FAST_OPS_LIST),
        }

    @staticmethod
    def requires_admission(request: RequestEnvelope) -> bool:
        definition = _OPERATIONS.get(request.operation)
        return bool(definition["mutates"]) if definition is not None else False

    @staticmethod
    def resource_keys(request: RequestEnvelope) -> tuple[str, ...]:
        target = dict(request.target or {})
        payload = dict(request.payload or {})
        if request.operation == "eda.copy_solve":
            source = _workspace_from_request(payload, target) or "unresolved"
            canonical = (
                os.path.normcase(str(Path(source).expanduser().resolve()))
                if source != "unresolved"
                else "unresolved"
            )
            patch_id = str(payload.get("patch_id") or request.request_id)
            return (f"ads:copy_solve:{canonical}:{patch_id}",)
        keys: list[str] = []
        session = target.get("session") if isinstance(target.get("session"), dict) else {}
        slot = target.get("slot") or payload.get("slot") or session.get("session_id")
        if slot:
            keys.append(f"ads:session:{slot}")
        workspace = _workspace_from_request(payload, target)
        if workspace:
            keys.append(
                f"ads:workspace:{os.path.normcase(str(Path(workspace).expanduser().resolve()))}"
            )
        if not keys:
            keys.append(f"ads:op:{request.operation}")
        return tuple(keys)

    def execute(self, request: RequestEnvelope, context: AdapterContext) -> AdapterResult:
        definition = _OPERATIONS.get(request.operation)
        if definition is None:
            raise ValueError(f"Unsupported ADS operation: {request.operation}")
        handler = getattr(self, definition["handler"])
        return handler(request, context)

    # ------------------------------------------------------------------
    # Live session discovery & workspace manifest scanning
    # ------------------------------------------------------------------

    def _probe_live_sessions(self, profile: str | None = None) -> list[dict[str, Any]]:
        discovered: list[dict[str, Any]] = []
        for sess in list_sessions(profile):
            s_slot = str(sess.get("slot") or "").strip()
            s_profile = str(sess.get("profile") or profile or "de").strip()
            s_pid = _optional_int(sess.get("pid"))
            if not s_slot:
                continue
            entry: dict[str, Any] = {
                "slot": s_slot,
                "profile": s_profile,
                "pid": s_pid,
                "port": sess.get("port"),
                "display": sess.get("display"),
                "started_at": sess.get("started_at"),
                "eda_version": sess.get("ads_version") or "",
                "reachable": False,
                "workspace": None,
                "cellview": None,
                "open_cellviews": [],
            }
            try:
                resp = bridge_request("session_info", {}, s_slot, s_profile, timeout=2.0, pid=s_pid)
                if resp.get("ok") and isinstance(resp.get("result"), dict):
                    info = resp["result"]
                    entry.update(
                        {
                            "reachable": True,
                            "display": info.get("display") or entry["display"],
                            "eda_version": info.get("eda_version") or entry["eda_version"],
                            "workspace": info.get("workspace"),
                            "cellview": info.get("cellview"),
                            "open_cellviews": list(info.get("open_cellviews") or []),
                            "session_id": info.get("session_id"),
                        }
                    )
            except Exception:
                pass
            discovered.append(entry)
        return discovered

    @staticmethod
    def _pick_live_session_entry(
        sessions: list[dict[str, Any]],
        target: dict[str, Any],
        payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        reachable = [s for s in sessions if s.get("reachable")]
        if not reachable:
            return sessions[0] if len(sessions) == 1 else None

        session_hint = target.get("session") if isinstance(target.get("session"), dict) else {}
        hint_pid = _optional_int(session_hint.get("pid"))
        if hint_pid is None:
            hint_pid = _optional_int(target.get("pid"))
        if hint_pid is None:
            hint_pid = _optional_int(payload.get("pid"))
        hint_port = session_hint.get("port")
        if hint_pid is not None:
            exact_pid = [s for s in reachable if _optional_int(s.get("pid")) == hint_pid]
            if exact_pid:
                return exact_pid[0]
        if hint_port is not None:
            exact_port = [s for s in reachable if s.get("port") == hint_port]
            if exact_port:
                return exact_port[0]

        workspace = _workspace_from_request(payload, target)
        if workspace:
            norm_ws = str(workspace).replace("\\", "/").rstrip("/").casefold()
            exact_ws = [
                s
                for s in reachable
                if s.get("workspace")
                and str(s["workspace"]).replace("\\", "/").rstrip("/").casefold() == norm_ws
            ]
            if exact_ws:
                reachable = exact_ws

        cellview = _cellview_from_request(payload, target)
        if cellview:
            exact_cv = [
                s
                for s in reachable
                if s.get("cellview") == cellview or cellview in (s.get("open_cellviews") or [])
            ]
            if exact_cv:
                reachable = exact_cv

        if len(reachable) == 1:
            return reachable[0]
        with_ws = [s for s in reachable if s.get("workspace")]
        pool = with_ws or reachable
        pool.sort(key=lambda s: str(s.get("started_at") or ""), reverse=True)
        return pool[0]

    def _select_live_session(
        self,
        target: dict[str, Any],
        payload: dict[str, Any],
        profile: str,
        *,
        probed: list[dict[str, Any]] | None = None,
    ) -> tuple[str | None, int | None]:
        session_hint = target.get("session") if isinstance(target.get("session"), dict) else {}
        hint_pid = _optional_int(session_hint.get("pid"))
        if hint_pid is None:
            hint_pid = _optional_int(target.get("pid"))
        if hint_pid is None:
            hint_pid = _optional_int(payload.get("pid"))

        explicit = target.get("slot") or payload.get("slot")
        # A pasted capture pins the original process. Never fall through to
        # workspace, newest process, or the sole remaining session.
        if session_hint and any(session_hint.get(k) for k in ("pid", "port", "session_id")):
            sessions = probed if probed is not None else self._probe_live_sessions(profile)
            matches = [
                s
                for s in sessions
                if s.get("reachable")
                and (not explicit or normalize_slot(s["slot"]) == normalize_slot(str(explicit)))
                and all(
                    str(s.get(k)) == str(session_hint[k])
                    for k in ("pid", "port", "session_id")
                    if session_hint.get(k) is not None
                )
            ]
            if len(matches) != 1:
                raise ExecutionError(
                    "target_changed", "Captured ADS session is no longer available"
                )
            return str(matches[0]["slot"]), _optional_int(matches[0].get("pid"))
        if explicit:
            explicit_slot = str(explicit)
            if hint_pid is not None:
                return explicit_slot, hint_pid
            norm_explicit = normalize_slot(explicit_slot)
            if probed is not None:
                slot_sessions = [
                    s for s in probed if normalize_slot(str(s.get("slot") or "")) == norm_explicit
                ]
            else:
                same_slot = [
                    s
                    for s in list_sessions(profile)
                    if normalize_slot(str(s.get("slot") or "")) == norm_explicit
                ]
                if len(same_slot) == 1:
                    return explicit_slot, _optional_int(same_slot[0].get("pid"))
                slot_sessions = (
                    [
                        s
                        for s in self._probe_live_sessions(profile)
                        if normalize_slot(str(s.get("slot") or "")) == norm_explicit
                    ]
                    if len(same_slot) > 1
                    else []
                )
            if len(slot_sessions) == 1:
                return explicit_slot, _optional_int(slot_sessions[0].get("pid"))
            if len(slot_sessions) > 1:
                chosen = self._pick_live_session_entry(slot_sessions, target, payload)
                if chosen is not None:
                    return explicit_slot, _optional_int(chosen.get("pid"))
            return explicit_slot, None

        sessions = probed if probed is not None else self._probe_live_sessions(profile)
        chosen = self._pick_live_session_entry(sessions, target, payload)
        if chosen is None:
            return None, None
        return str(chosen["slot"]), _optional_int(chosen.get("pid"))

    def _select_live_slot(
        self,
        target: dict[str, Any],
        payload: dict[str, Any],
        profile: str,
        *,
        probed: list[dict[str, Any]] | None = None,
    ) -> str | None:
        slot, _pid = self._select_live_session(target, payload, profile, probed=probed)
        return slot

    @staticmethod
    def _scan_ads_workspace_manifest(
        workspace_path: str,
        *,
        open_cellviews: list[str] | None = None,
        limit: int = 40,
    ) -> dict[str, Any]:
        ws = Path(workspace_path)
        manifest: dict[str, Any] = {
            "workspace": str(ws),
            "libraries": [],
            "cellviews": [],
            "truncated": False,
        }
        if isinstance(open_cellviews, list):
            manifest["open_cellviews"] = [str(cv) for cv in open_cellviews if cv]
        if not ws.is_dir():
            return manifest

        ws_resolved = ws.resolve()
        lib_dirs: list[tuple[str, Path]] = []
        seen_libs: set[str] = set()
        lib_defs = ws / "lib.defs"
        if lib_defs.is_file():
            try:
                for raw_line in lib_defs.read_text(encoding="utf-8", errors="replace").splitlines():
                    line = raw_line.strip()
                    if not line or line.startswith("#") or line.startswith("--"):
                        continue
                    parts = line.split(None, 2)
                    if len(parts) < 3 or parts[0].upper() not in {"DEFINE", "SOFTDEFINE"}:
                        continue
                    lib_name = parts[1].strip()
                    raw_path = parts[2].strip().strip('"').strip("'")
                    if not raw_path or raw_path.startswith("$"):
                        continue
                    cand = Path(raw_path)
                    cand = (ws / cand).resolve() if not cand.is_absolute() else cand.resolve()
                    try:
                        cand.relative_to(ws_resolved)
                    except ValueError:
                        continue
                    if cand.is_dir() and lib_name not in seen_libs:
                        seen_libs.add(lib_name)
                        lib_dirs.append((lib_name, cand))
            except OSError:
                pass

        if not lib_dirs:
            try:
                for child in sorted(ws.iterdir(), key=lambda p: p.name.casefold()):
                    if (
                        child.is_dir()
                        and child.name.endswith("_lib")
                        and child.name not in seen_libs
                    ):
                        seen_libs.add(child.name)
                        lib_dirs.append((child.name, child))
            except OSError:
                pass

        def _decode_oa_name(raw_name: str) -> str:
            return re.sub(r"%([A-Z%])", r"\1", raw_name)

        manifest["libraries"] = [name for name, _ in lib_dirs[:limit]]
        cellviews: list[str] = []
        view_markers = ("schematic.oa", "layout.oa", "symbol.oa", "master.tag")
        for lib_name, lib_dir in lib_dirs:
            try:
                cells = sorted(
                    (p for p in lib_dir.iterdir() if p.is_dir() and not p.name.startswith(".")),
                    key=lambda p: p.name.casefold(),
                )
            except OSError:
                continue
            for cell_dir in cells:
                cell_name = _decode_oa_name(cell_dir.name)
                try:
                    views = sorted(
                        (
                            p
                            for p in cell_dir.iterdir()
                            if p.is_dir() and not p.name.startswith(".")
                        ),
                        key=lambda p: p.name.casefold(),
                    )
                except OSError:
                    continue
                for view_dir in views:
                    if not any((view_dir / marker).exists() for marker in view_markers):
                        continue
                    view_name = _decode_oa_name(view_dir.name)
                    cellviews.append(f"{lib_name}:{cell_name}:{view_name}")
                    if len(cellviews) >= limit:
                        manifest["truncated"] = True
                        manifest["cellviews"] = cellviews
                        return manifest
        manifest["cellviews"] = cellviews
        return manifest

    # ------------------------------------------------------------------
    # Fast Operations
    # ------------------------------------------------------------------

    def _execute_bridge_info(
        self, request: RequestEnvelope, context: AdapterContext
    ) -> AdapterResult:
        del context
        payload = request.payload or {}
        include_manifest = bool(payload.get("include_manifest"))
        instances = configured_instances()
        if not instances:
            try:
                instances = discover()
            except Exception:
                instances = []
        eda_versions = [
            str(inst.product_version or inst.year)
            for inst in instances
            if inst.product_version or inst.year
        ]
        sessions = self._probe_live_sessions()
        data: dict[str, Any] = {
            "bridge": "ads",
            "bridge_version": __version__,
            "eda": "ads",
            "eda_versions": eda_versions,
            "hostname": socket.gethostname(),
            "sessions": sessions,
            "capabilities": sorted(ALL_BRIDGE_OPS),
            "prompt_hint": _PROMPT_HINT,
        }
        if include_manifest:
            ws = _workspace_from_request(payload, request.target)
            open_cvs: list[str] | None = None
            if not ws:
                for sess in sessions:
                    if sess.get("reachable") and sess.get("workspace"):
                        ws = str(sess["workspace"])
                        open_cvs = list(sess.get("open_cellviews") or [])
                        break
            if ws:
                data["manifest"] = self._scan_ads_workspace_manifest(ws, open_cellviews=open_cvs)
            else:
                data["manifest"] = None
        return AdapterResult(status="completed", result=data)

    def _execute_context_list(
        self, request: RequestEnvelope, context: AdapterContext
    ) -> AdapterResult:
        del context
        limit = int((request.payload or {}).get("limit") or 20)
        return AdapterResult(status="completed", result=list_context_refs(limit=limit))

    def _execute_context_get(
        self, request: RequestEnvelope, context: AdapterContext
    ) -> AdapterResult:
        del context
        payload = request.payload or {}
        raw_ids = payload.get("ids")
        if raw_ids is None and payload.get("id"):
            raw_ids = [payload["id"]]
        if not isinstance(raw_ids, list):
            raise ValueError("context.get requires payload.ids as a list of context ids")
        ids = [str(item) for item in raw_ids if str(item).strip()]
        return AdapterResult(status="completed", result=get_context_refs(ids))

    def _execute_docs_status(
        self, request: RequestEnvelope, context: AdapterContext
    ) -> AdapterResult:
        del context
        instance = _select_instance_for_request(request.payload, request.target)
        raw = docs_status(instance)
        first_root = next(
            (root for roots in instance.docs_roots.values() for root in roots if root),
            None,
        )
        bg = raw.get("background_build")
        bg = bg if isinstance(bg, dict) else {}
        return AdapterResult(
            status="completed",
            result={
                "ready": raw.get("status") == "ready",
                "eda_version": instance.product_version,
                "doc_count": int(raw.get("source_file_count") or 0),
                "docs_root": first_root,
                "building": bool(
                    bg.get("status") == "running" or raw.get("enrichment_status") == "running"
                ),
            },
        )

    def _execute_docs_query(
        self, request: RequestEnvelope, context: AdapterContext
    ) -> AdapterResult:
        del context
        payload = request.payload or {}
        query_text = str(payload.get("query") or "").strip()
        if not query_text:
            raise ValueError("docs.query requires payload.query")
        limit = max(1, min(20, int(payload.get("limit") or 10)))
        domains = list(payload.get("domains") or [])
        instance = _select_instance_for_request(payload, request.target)
        raw = query_docs(instance, query_text, limit, domains=domains)
        hits = [
            {
                "path": item.get("source_ref"),
                "source_ref": item.get("source_ref"),
                "title": item.get("title"),
                "domain": item.get("domain"),
                "relative_path": item.get("relative_path"),
                "snippet": item.get("snippet"),
                "source_kind": item.get("source_kind"),
            }
            for item in (raw.get("results") or [])
        ]
        return AdapterResult(status="completed", result={"hits": hits})

    def _execute_docs_get(self, request: RequestEnvelope, context: AdapterContext) -> AdapterResult:
        del context
        payload = request.payload or {}
        source_ref = str(payload.get("path") or payload.get("source_ref") or "").strip()
        if not source_ref:
            raise ValueError("docs.get requires payload.path")
        focus = payload.get("focus")
        max_chars = max(200, min(12000, int(payload.get("max_chars") or 4000)))
        instance = _select_instance_for_request(payload, request.target)
        raw = get_document(instance, source_ref, focus=focus, max_chars=max_chars)
        if raw.get("excerpt") is not None:
            content = str(raw["excerpt"])
        else:
            sections = raw.get("sections") or []
            content = "\n\n---\n\n".join(
                f"## {sec.get('query_term', '')}\n{sec.get('excerpt', '')}"
                for sec in sections
                if isinstance(sec, dict)
            )
        truncated = bool(content.endswith("…") or len(content) >= max_chars)
        return AdapterResult(
            status="completed",
            result={
                "path": source_ref,
                "content": content,
                "truncated": truncated,
                "title": raw.get("title"),
                "domain": raw.get("domain"),
            },
        )

    def _execute_docs_symbol(
        self, request: RequestEnvelope, context: AdapterContext
    ) -> AdapterResult:
        del context
        from .sdk_docs import describe

        payload = request.payload or {}
        query_text = str(payload.get("query") or "").strip()
        if not query_text:
            raise ValueError("docs.symbol requires payload.query")
        limit = max(1, min(20, int(payload.get("limit") or 6)))
        instance = _select_instance_for_request(payload, request.target)
        raw = describe(instance, query_text, limit)
        return AdapterResult(
            status="completed",
            result={
                "symbols": list(raw.get("results") or []),
                "eda_version": instance.product_version,
            },
        )

    def _execute_job_status(
        self, request: RequestEnvelope, context: AdapterContext
    ) -> AdapterResult:
        del context
        jobs_path = default_ledger_path().parent / "jobs.sqlite3"
        store = JobStore(jobs_path)
        store.recover_orphans()
        job_id = str((request.payload or {})["job_id"])
        job = store.get(job_id)
        events = store.events(job_id)
        progress = next(
            (
                ev["detail"].get("progress")
                for ev in reversed(events)
                if ev["detail"].get("event") == "job.progress"
            ),
            None,
        )
        elapsed_seconds = None
        try:
            started_dt = datetime.fromisoformat(str(job["created_at"]).replace("Z", "+00:00"))
            terminal = {"completed", "passed", "failed", "cancelled", "uncertain", "orphaned"}
            end_dt = (
                datetime.fromisoformat(str(job["updated_at"]).replace("Z", "+00:00"))
                if job["state"] in terminal
                else datetime.now(timezone.utc)
            )
            elapsed_seconds = round(max(0.0, (end_dt - started_dt).total_seconds()), 1)
        except Exception:
            elapsed_seconds = None
        result_env = job.get("result") or {}
        inner_data = result_env.get("data") if isinstance(result_env.get("data"), dict) else {}
        return AdapterResult(
            status="completed",
            result={
                "job_id": job["job_id"],
                "status": DurableService._public_status(str(job["state"])),
                "progress": progress,
                "percent": progress.get("percent") if isinstance(progress, dict) else None,
                "stage": (
                    progress.get("stage") or progress.get("phase")
                    if isinstance(progress, dict)
                    else job["state"]
                ),
                "elapsed_seconds": elapsed_seconds,
                "result": inner_data or None,
                "error": result_env.get("error"),
                "artifacts": inner_data.get("artifacts"),
            },
        )

    def _execute_job_cancel(
        self, request: RequestEnvelope, context: AdapterContext
    ) -> AdapterResult:
        del context
        jobs_path = default_ledger_path().parent / "jobs.sqlite3"
        store = JobStore(jobs_path)
        job_id = str((request.payload or {})["job_id"])
        reason = str((request.payload or {}).get("reason") or "Cancelled by client")
        job = store.cancel(job_id, reason)
        return AdapterResult(
            status="completed",
            result={
                "job_id": job_id,
                "status": str(job["state"]),
                "cancelled": True,
            },
        )

    # ------------------------------------------------------------------
    # Execution Operations
    # ------------------------------------------------------------------

    def _execute_eda_inspect(
        self, request: RequestEnvelope, context: AdapterContext
    ) -> AdapterResult:
        del context
        payload = request.payload or {}
        code = str(payload.get("code") or "")
        if not code.strip():
            raise ValueError("eda.inspect requires payload.code")
        profile = _profile_from_target(request.target, payload)
        selected_slot, selected_pid = self._select_live_session(request.target, payload, profile)
        if not selected_slot:
            raise ExecutionError(
                "session_unavailable",
                f"No live ADS {profile.upper()} session is available for eda.inspect",
            )
        timeout = float(payload.get("timeout_seconds") or request.timeout_seconds or 60)
        args = {
            "code": code,
            "workspace": _workspace_from_request(payload, request.target),
            "cellview": _cellview_from_request(payload, request.target),
            "cellviews": payload.get("cellviews"),
            "timeout_seconds": timeout,
        }
        if profile == "dds" and request.target.get("context_id"):
            args["expected_selection"] = request.target.get("selection")
        resp = bridge_request(
            "eda.inspect",
            args,
            selected_slot,
            profile,
            timeout=timeout + 5.0,
            pid=selected_pid,
        )
        if not resp.get("ok"):
            failure = resp.get("failure") or {}
            raise ExecutionError(
                failure.get("code", "execution_failed"),
                str(resp.get("error") or "ADS eda.inspect failed"),
                phase=failure.get("phase", "execution"),
                evidence=failure.get("evidence"),
            )
        inner = resp.get("result") if isinstance(resp.get("result"), dict) else {}
        return AdapterResult(
            status="completed",
            result={
                "stdout": str(resp.get("stdout") or ""),
                "stderr": str(resp.get("stderr") or ""),
                "result": inner.get("result"),
                "workspace": inner.get("workspace"),
                "cellview": inner.get("cellview"),
                "elapsed_ms": inner.get("elapsed_ms"),
            },
        )

    def _execute_eda_live_patch(
        self, request: RequestEnvelope, context: AdapterContext
    ) -> AdapterResult:
        payload = request.payload or {}
        code = str(payload.get("code") or "")
        if not code.strip():
            raise ValueError("eda.live_patch requires payload.code")
        profile = _profile_from_target(request.target, payload)
        selected_slot, selected_pid = self._select_live_session(request.target, payload, profile)
        if not selected_slot:
            raise ExecutionError(
                "session_unavailable",
                f"No live ADS {profile.upper()} session is available for eda.live_patch",
            )
        timeout = float(payload.get("timeout_seconds") or request.timeout_seconds or 120)
        patch_id = str(payload.get("patch_id") or f"patch_{request.request_id[-8:]}")
        args = {
            "code": code,
            "validate_code": payload.get("validate_code"),
            "save_policy": payload.get("save_policy", "user_approval"),
            "branch_name": payload.get("branch_name"),
            "patch_id": patch_id,
            "workspace": _workspace_from_request(payload, request.target),
            "cellview": _cellview_from_request(payload, request.target),
            "cellviews": payload.get("cellviews"),
            "timeout_seconds": timeout,
            "admission": context.admission,
        }
        if profile == "dds" and request.target.get("context_id"):
            args["expected_selection"] = request.target.get("selection")
        resp = bridge_request(
            "eda.live_patch",
            args,
            selected_slot,
            profile,
            timeout=timeout + 5.0,
            pid=selected_pid,
        )
        if not resp.get("ok"):
            failure = resp.get("failure") or {}
            raise ExecutionError(
                failure.get("code", "execution_failed"),
                str(resp.get("error") or "ADS eda.live_patch failed"),
                phase=failure.get("phase", "execution"),
                evidence=failure.get("evidence"),
            )
        inner = dict(resp.get("result") or {})
        data: dict[str, Any] = {
            "patch_id": inner.get("patch_id") or patch_id,
            "rollback_mode": inner.get("rollback_mode", "none"),
            "rollback_scope": inner.get("rollback_scope", "none"),
            "stdout": str(resp.get("stdout") or ""),
            "stderr": str(resp.get("stderr") or ""),
            "result": inner.get("result"),
            "workspace": inner.get("workspace"),
            "cellview": inner.get("cellview"),
            "pre_fingerprint": inner.get("pre_fingerprint"),
            "post_fingerprint": inner.get("post_fingerprint"),
            "fingerprint_changed": inner.get("fingerprint_changed"),
            "pre_modified": inner.get("pre_modified"),
            "validation_result": inner.get("validation_result"),
            "elapsed_ms": inner.get("elapsed_ms"),
        }
        for key in (
            "save_policy",
            "source_disk_state",
            "target_dirty",
            "save_result",
            "save_warning",
        ):
            if key in inner:
                data[key] = inner[key]
        if inner.get("rollback_warning"):
            data["rollback_warning"] = inner["rollback_warning"]
        if inner.get("branch_name"):
            data["branch_name"] = inner["branch_name"]
        return AdapterResult(status="completed", result=data)

    def _execute_eda_copy_solve(
        self, request: RequestEnvelope, context: AdapterContext
    ) -> AdapterResult:
        payload = request.payload or {}
        code = str(payload.get("code") or "")
        if not code.strip():
            raise ValueError("eda.copy_solve requires payload.code")
        profile = _profile_from_target(request.target, payload)
        workspace = _workspace_from_request(payload, request.target)
        if not workspace:
            probed = self._probe_live_sessions(profile)
            open_workspaces = sorted(
                {
                    str(item["workspace"]).strip()
                    for item in probed
                    if item.get("reachable") and item.get("workspace")
                }
            )
            if len(open_workspaces) == 1:
                workspace = open_workspaces[0]
            elif len(open_workspaces) > 1:
                raise ValueError(
                    f"Multiple live ADS workspaces are open ({open_workspaces}); "
                    "pass target.workspace_or_project explicitly for eda.copy_solve."
                )
            else:
                raise ValueError("ADS eda.copy_solve requires a workspace path")

        source = Path(workspace).expanduser().resolve()
        instance = _select_instance_for_request(payload, request.target)
        version = str(instance.product_version or instance.year)
        patch_id = str(payload.get("patch_id") or f"patch_{request.request_id[-8:]}")
        isolate_copy = bool(payload.get("isolate_copy", True))
        stage_dir_override = payload.get("stage_dir")
        runs_base = runtime_dir().parent
        normalized_code = _normalize_program_source(code, entrypoint="run")
        validate_code = payload.get("validate_code")
        val_program = (
            {
                "language": "python",
                "source": _normalize_program_source(str(validate_code), entrypoint="validate"),
            }
            if isinstance(validate_code, str) and validate_code.strip()
            else None
        )
        limits = {
            "timeout_seconds": max(
                30,
                min(86400, int(payload.get("max_runtime_seconds") or 1800)),
            ),
            "stall_timeout_seconds": (
                900
                if payload.get("stall_timeout_seconds") is None
                else max(0, min(86400, int(payload["stall_timeout_seconds"])))
            ),
            "max_output_bytes": 1048576,
        }

        if not isolate_copy:
            artifact_output = (
                Path(str(stage_dir_override)).expanduser().resolve()
                if stage_dir_override
                else runs_base / "runs" / patch_id / "artifacts"
            )
            plan = {
                "schema_version": "eda.native-program/v1",
                "runtime": f"ads.python.{profile}",
                "mode": "background",
                "effect": "mutate",
                "program": {"language": "python", "source": normalized_code},
                "scope": {
                    "resource_kind": "ads-workspace",
                    "selectors": {
                        "instance": instance.instance_id,
                        "version": version,
                        "profile": profile,
                    },
                    "read_paths": [str(source)],
                    "write_paths": [str(artifact_output)],
                    "artifacts": ["summary.json"],
                },
                "transaction": {
                    "strategy": "in_place",
                    "source_fingerprints": {},
                    "fresh_reopen": False,
                    "promotion": "none",
                },
                "validation": {
                    "program": val_program,
                    "required_artifacts": ["summary.json"],
                },
                "limits": limits,
            }
            result = execute_native_program(
                plan,
                redact_paths=False,
                admission=context.admission,
            )
            promoted_art = str(result.get("artifact_root") or artifact_output)
            return AdapterResult(
                status="completed",
                result={
                    "patch_id": patch_id,
                    "in_place": True,
                    "stage_dir": str(artifact_output.parent),
                    "workspace": str(source),
                    "output_workspace": str(source),
                    "artifact_root": promoted_art,
                    "result": result.get("program_result"),
                    "validation_result": result.get("validation_result"),
                    "artifacts": [promoted_art],
                },
            )

        # Explicit opt-in isolated copy: keep copies in bounded managed scratch dir (max 3),
        # never littering *_patch_* copies beside the user's workspace unless stage_dir is set.
        if stage_dir_override:
            output_dir = Path(str(stage_dir_override)).expanduser().resolve()
            artifact_output = output_dir.parent / f"{output_dir.name}_artifacts"
        else:
            iso_root = runs_base / "isolated_runs"
            iso_root.mkdir(parents=True, exist_ok=True)
            _prune_oldest_dirs(iso_root, keep=2)
            run_bucket = iso_root / patch_id
            run_bucket.mkdir(parents=True, exist_ok=True)
            output_dir = run_bucket / source.name
            artifact_output = run_bucket / "artifacts"
        plan = {
            "schema_version": "eda.native-program/v1",
            "runtime": f"ads.python.{profile}",
            "mode": "background",
            "effect": "mutate",
            "program": {"language": "python", "source": normalized_code},
            "scope": {
                "resource_kind": "ads-workspace",
                "selectors": {
                    "instance": instance.instance_id,
                    "version": version,
                    "profile": profile,
                },
                "read_paths": [str(source)],
                "write_paths": [str(output_dir), str(artifact_output)],
                "artifacts": ["summary.json"],
            },
            "transaction": {
                "strategy": "adapter_staging",
                "source_fingerprints": {},
                "fresh_reopen": bool(val_program is not None),
                "promotion": "direct",
            },
            "validation": {
                "program": val_program,
                "required_artifacts": ["summary.json"],
            },
            "limits": limits,
        }
        result = execute_native_program(
            plan,
            redact_paths=False,
            admission=context.admission,
        )
        promoted_art = str(result.get("artifact_root") or artifact_output)
        return AdapterResult(
            status="completed",
            result={
                "patch_id": patch_id,
                "in_place": False,
                "stage_dir": str(output_dir),
                "workspace": str(output_dir),
                "output_workspace": str(output_dir),
                "artifact_root": promoted_art,
                "result": result.get("program_result"),
                "validation_result": result.get("validation_result"),
                "artifacts": [str(output_dir), promoted_art],
            },
        )

    def _execute_eda_rollback(
        self, request: RequestEnvelope, context: AdapterContext
    ) -> AdapterResult:
        raise ExecutionError(
            "unsupported_operation",
            "In-place programmatic rollback has been retired; use native Ctrl+Z in ADS "
            "or explicit branch_name / copy_solve isolation.",
        )


# Preserve backwards-friendly internal alias for unit tests referencing the adapter class.
_AdsAdapterBase = AdsAdapter


def build_runtime(ledger_path: str | Path) -> Runtime:
    runtime = Runtime(ExecutionLedger(ledger_path))
    adapter = AdsAdapter()
    runtime.register("ads", adapter)
    runtime.register("keysight-ads", adapter)
    runtime.register("", adapter)
    return runtime


class AdsDurableService(DurableService):
    """Protocol v2 durable service: only ``eda.copy_solve`` detaches to a background worker."""

    def prepare_request(self, request: RequestEnvelope) -> RequestEnvelope:
        target = dict(request.target or {})
        if not target.get("eda") and not target.get("bridge"):
            target["eda"] = "ads"
        payload = dict(request.payload or {})
        if request.operation == "eda.copy_solve":
            patch_id = str(payload.get("patch_id") or f"patch_{request.request_id[-8:]}")
            payload["patch_id"] = patch_id
        return RequestEnvelope(
            protocol=request.protocol,
            request_id=request.request_id,
            operation=request.operation,
            target=target,
            payload=payload,
            timeout_seconds=request.timeout_seconds,
            idempotency_key=request.idempotency_key,
            created_at=request.created_at,
        )

    def should_detach(self, request: RequestEnvelope) -> bool:
        return request.operation == "eda.copy_solve"

    def handle(self, request: RequestEnvelope) -> ResponseEnvelope:
        prepared = self.prepare_request(request)
        response = super().handle(prepared)
        if prepared.operation == "eda.copy_solve" and response.status == "accepted":
            patch_id = str(prepared.payload.get("patch_id") or f"patch_{prepared.request_id[-8:]}")
            isolate_copy = bool(prepared.payload.get("isolate_copy", True))
            runs_base = runtime_dir().parent
            if prepared.payload.get("stage_dir"):
                stage_dir = str(Path(str(prepared.payload["stage_dir"])).expanduser().resolve())
            elif not isolate_copy:
                stage_dir = str(runs_base / "runs" / patch_id)
            else:
                ws = _workspace_from_request(prepared.payload, prepared.target)
                ws_name = Path(ws).expanduser().resolve().name if ws else "workspace"
                stage_dir = str(runs_base / "isolated_runs" / patch_id / ws_name)
            data = {
                "patch_id": patch_id,
                "job_id": response.job_id,
                "in_place": not isolate_copy,
                "stage_dir": stage_dir,
            }
            return ResponseEnvelope(
                request_id=response.request_id,
                status="accepted",
                job_id=response.job_id,
                data=data,
                error=None,
                duration_ms=response.duration_ms,
            )
        return response


def serve(ledger_path: str | Path, input_stream: Any, output_stream: Any) -> None:
    jobs_path = Path(ledger_path).parent / "jobs.sqlite3"

    def command(request: RequestEnvelope, job_id: str) -> list[str]:
        del request
        return [
            sys.executable,
            "-m",
            "ads_agent_bridge",
            "runtime",
            "worker",
            "--jobs",
            str(jobs_path),
            "--ledger",
            str(ledger_path),
            "--job-id",
            job_id,
        ]

    service = AdsDurableService(
        jobs_path, ledger_path, runtime_factory=build_runtime, worker_command=command
    )
    serve_json_lines(
        input_stream,
        output_stream,
        service.handle,
        bridge="ads",
        bridge_version=__version__,
        fast_ops=FAST_OPS_LIST,
    )


def run_worker(jobs_path: str | Path, ledger_path: str | Path, job_id: str) -> ResponseEnvelope:
    return run_job_worker(JobStore(jobs_path), job_id, build_runtime(ledger_path).execute)
