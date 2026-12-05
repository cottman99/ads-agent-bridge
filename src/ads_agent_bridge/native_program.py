"""Governed official ADS Python execution inside an owned workspace transaction."""

from __future__ import annotations

import json
import os
import re
import shutil
import time
import uuid
from collections.abc import Sequence
from contextlib import suppress
from importlib.resources import files
from pathlib import Path
from typing import Any

from eda_bridge_runtime import validate_native_program
from eda_bridge_runtime.admission import assert_admission
from eda_bridge_runtime.cancellation import emit_progress
from eda_bridge_runtime.errors import ExecutionError, error_facts
from eda_bridge_runtime.process_execution import run_owned_process
from eda_bridge_runtime.promotion import promote_paths
from eda_bridge_runtime.retention import retain_stage

from .config import select_instance
from .workspace_utils import _environment, _result, workspace_fingerprint

_RUNTIMES = {"de": "ads.python.de", "dds": "ads.python.dds"}


def _rewrite_stage_paths(obj: Any, replacements: Sequence[tuple[str, str]]) -> Any:
    """Recursively replace temporary staging paths with promoted final paths in JSON values."""
    if not replacements:
        return obj
    if isinstance(obj, str):
        updated = obj
        for src, dst in replacements:
            if src and dst and src in updated:
                updated = updated.replace(src, dst)
        return updated
    if isinstance(obj, list):
        return [_rewrite_stage_paths(item, replacements) for item in obj]
    if isinstance(obj, dict):
        return {k: _rewrite_stage_paths(v, replacements) for k, v in obj.items()}
    return obj


def _parse_ads_progress(stdout_tail: str, stderr_tail: str, entrypoint: str) -> dict[str, Any]:
    """Extract coarse ADS hpeesofsim / Momentum / validation stage from worker tails."""
    text = f"{stdout_tail}\n{stderr_tail}"
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    phase = "validating" if entrypoint == "validate" else "running"
    detail = (
        "Validating isolated ADS output"
        if entrypoint == "validate"
        else "Executing isolated ADS Python"
    )
    for line in reversed(lines):
        m_pct = re.search(r"(\d+(?:\.\d+)?)\s*%", line)
        m_ana = re.search(r"\b(SP\d+|HB\d+|Tran\d+|Momentum|AC\d+|DC\d+)\b", line)
        if m_pct and m_ana:
            phase = "simulating"
            detail = f"{m_ana.group(1)} ({m_pct.group(1)}%)"
            break
        if m_ana:
            phase = "simulating"
            detail = f"Simulating {m_ana.group(1)}: {line[:90]}"
            break
        m_freq = re.search(r"\bfreq\s*=\s*([0-9.]+\s*[GMk]?Hz)", line, re.I)
        if m_freq:
            phase = "simulating"
            detail = f"Sweeping {m_freq.group(1)}"
            break
        if "hpeesofsim" in line.lower() or "running" in line.lower():
            phase = "simulating"
            detail = line[:120]
            break
    return {"phase": phase, "detail": detail}


def _tail_ads_solver_progress(
    stage_root: Path | None, progress_file: Path | None, entrypoint: str
) -> dict[str, Any] | None:
    """Read structured preflight/progress JSON and newest ADS simulator log tail under stage_root."""
    prog_data: dict[str, Any] = {}
    if progress_file is not None and progress_file.is_file():
        with suppress(Exception):
            loaded = json.loads(progress_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                prog_data = loaded

    log_parsed: dict[str, Any] = {}
    if stage_root is not None and stage_root.is_dir():
        newest_mtime = -1.0
        newest_log: Path | None = None
        with suppress(Exception):
            for cand in stage_root.rglob("*.log"):
                if not cand.is_file() or cand.name == "invocation.log":
                    continue
                st = cand.stat()
                if st.st_mtime > newest_mtime:
                    newest_mtime = st.st_mtime
                    newest_log = cand
        if newest_log is not None:
            with suppress(Exception):
                with newest_log.open("rb") as fh:
                    fh.seek(0, 2)
                    size = fh.tell()
                    fh.seek(max(0, size - 4096))
                    tail = fh.read(4096).decode("utf-8", errors="replace")
                log_parsed = _parse_ads_progress(tail, "", entrypoint)

    explicit_detail = str(prog_data.get("detail") or "").strip()
    log_detail = str(log_parsed.get("detail") or "").strip()
    phase = str(prog_data.get("phase") or log_parsed.get("phase") or "").strip()
    if log_parsed.get("phase") == "simulating" and "%" in log_detail and explicit_detail:
        detail = f"{explicit_detail} | {log_detail}"[:140]
        phase = "simulating"
    else:
        detail = (
            log_detail
            if (
                not explicit_detail
                or (log_parsed.get("phase") == "simulating" and "%" in log_detail)
            )
            else explicit_detail
        )[:140]
    if not phase and not detail:
        return None
    out: dict[str, Any] = {"phase": phase or "running"}
    if detail:
        out["detail"] = detail
    return out


def _instance_version_selectors(instance: Any) -> set[str]:
    """Return stable version spellings that identify one selected installation."""
    values = {str(instance.year)} if instance.year else set()
    product_version = str(instance.product_version or "").strip()
    if product_version:
        values.add(product_version)
        if product_version.lower().startswith("ads "):
            values.add(product_version[4:].strip())
    return values


def _validate_ads_plan(value: Any) -> dict[str, Any]:
    plan = validate_native_program(value)
    if plan["mode"] != "background":
        raise ExecutionError(
            "runtime_unsupported",
            "Use a captured ADS context for live programs; ADS has no offline backend",
        )
    if plan["program"]["language"] != "python":
        raise ValueError("ADS native program currently requires official Python")
    scope = plan["scope"]
    if scope["resource_kind"] != "ads-workspace" or len(scope["read_paths"]) != 1:
        raise ValueError("ADS native program requires one ads-workspace read path")
    selectors = scope["selectors"]
    unknown = sorted(set(selectors) - {"instance", "version", "profile"})
    if unknown:
        raise ValueError("ADS native program selectors are unsupported: " + ", ".join(unknown))
    profile = str(selectors.get("profile") or "")
    if profile not in _RUNTIMES or plan["runtime"] != _RUNTIMES[profile]:
        raise ValueError("ADS native program runtime and profile do not match")
    if not selectors.get("version"):
        raise ValueError("ADS native program requires an exact version selector")
    tx = plan["transaction"]
    in_place = plan["effect"] == "mutate" and tx.get("strategy") == "in_place"
    if in_place:
        expected_writes = 1 if scope["artifacts"] else 0
    else:
        expected_writes = 0 if plan["effect"] == "observe" else 1 + bool(scope["artifacts"])
    if len(scope["write_paths"]) != expected_writes:
        raise ValueError("ADS native program write scope does not match effect and artifacts")
    source = str(Path(scope["read_paths"][0]).expanduser().resolve())
    if (
        plan["effect"] == "mutate"
        and not in_place
        and tx.get("promotion") == "on_validation"
        and source not in tx["source_fingerprints"]
    ):
        raise ValueError("ADS staged mutation requires the workspace fingerprint")
    return plan


def _run_program(
    *,
    instance,
    program: dict[str, str],
    entrypoint: str,
    context: dict[str, Any],
    invocation_path: Path,
    deadline: float,
    max_output_bytes: int,
    admission: dict,
    stall_timeout: float | None = None,
    stage_root: Path | None = None,
) -> dict[str, Any]:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("ADS native program exceeded its total timeout")
    invocation_path.write_text(
        json.dumps(
            {
                "program": program,
                "entrypoint": entrypoint,
                "context": context,
                "max_output_bytes": max_output_bytes,
                "admission": admission,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    worker = files("ads_agent_bridge").joinpath("native_program_worker.py")
    environment = _environment(instance.install_root)
    # ADS and Runtime can use different Python ABIs. Keep ADS's compiled
    # packages ahead of Runtime's site-packages (in particular NumPy).
    python_root = Path(instance.python_executable).parent
    vendor_sites = [python_root / "Lib" / "site-packages"]
    vendor_sites.extend(sorted((python_root / "lib").glob("python*/site-packages")))
    environment["PYTHONPATH"] = (
        os.pathsep.join(str(path) for path in vendor_sites if path.is_dir())
        + os.pathsep
        + str(Path(str(files("eda_bridge_runtime"))).parent)
        + os.pathsep
        + environment.get("PYTHONPATH", "")
    )
    emit_progress(
        {
            "phase": "validating" if entrypoint == "validate" else "running",
            "detail": (
                "Running isolated ADS validation"
                if entrypoint == "validate"
                else "Running isolated ADS solver"
            ),
            "elapsed_seconds": 0.0,
        }
    )

    progress_file = Path(str(context["progress_file"])) if context.get("progress_file") else None

    def _on_progress(raw: dict[str, Any]) -> None:
        solver_prog = _tail_ads_solver_progress(stage_root, progress_file, entrypoint)
        parsed = _parse_ads_progress(
            raw.get("stdout_tail", ""), raw.get("stderr_tail", ""), entrypoint
        )
        merged = dict(parsed)
        if solver_prog is not None:
            merged.update({k: v for k, v in solver_prog.items() if v})
        emit_progress(
            {
                **merged,
                "elapsed_seconds": raw.get("elapsed_seconds", 0.0),
                "idle_seconds": raw.get("idle_seconds", 0.0),
            }
        )

    watch_dirs = [invocation_path.parent]
    if stage_root is not None and stage_root != invocation_path.parent:
        watch_dirs.append(stage_root)
    completed = run_owned_process(
        [
            instance.python_executable,
            str(worker),
            "--invocation",
            str(invocation_path),
        ],
        timeout=remaining,
        stall_timeout=stall_timeout,
        isolated_copy=True,
        progress_callback=_on_progress,
        progress_interval_seconds=3.0,
        watch_paths=watch_dirs,
        env=environment,
        cwd=str(invocation_path.parent),
        max_output_bytes=max_output_bytes + 1048576,
        log_path=str(invocation_path.with_suffix(".log")),
    )
    record = _result(completed.stdout or "")
    if completed.returncode or not record or not record.get("ok"):
        detail = (record or {}).get("error") or (completed.stderr or "")[-1000:]
        raise ExecutionError(
            (record or {}).get("code", "execution_uncertain" if not record else "execution_failed"),
            f"ADS native program failed: {detail}",
            phase=(record or {}).get("phase", "execution"),
            uncertain=not record or bool(record.get("execution_uncertain")),
            evidence={
                **(record or {}).get("evidence", {}),
                "invocation": str(invocation_path),
            },
        )
    result = record.get("result")
    if not isinstance(result, dict):
        raise RuntimeError("ADS governed native program returned no structured result")
    return result


def _validation_failed(val: Any) -> bool:
    if val is False:
        return True
    if isinstance(val, dict):
        if val.get("ok") is False:
            return True
        status = str(val.get("status") or "").strip().lower()
        if status in {"failed", "error", "invalid"}:
            return True
    return False


def execute_native_program(
    value: Any,
    *,
    redact_paths: bool = True,
    expected_source_fingerprint: str | None = None,
    admission: dict | None = None,
) -> dict[str, Any]:
    native_started = time.monotonic()
    plan = _validate_ads_plan(value)
    if isinstance(admission, dict) and admission.get("leases"):
        assert_admission(admission)
    scope = plan["scope"]
    selectors = scope["selectors"]
    source = Path(scope["read_paths"][0]).expanduser().resolve()
    if not source.is_dir():
        raise FileNotFoundError("ADS native program source workspace does not exist")
    effect = plan["effect"]
    tx = plan["transaction"]
    strategy = str(tx.get("strategy") or "adapter_staging")
    in_place = effect == "mutate" and strategy == "in_place"

    if in_place:
        output: Path | None = None
        final_artifacts = (
            Path(scope["write_paths"][0]).expanduser().resolve() if scope["write_paths"] else None
        )
    else:
        output = (
            Path(scope["write_paths"][0]).expanduser().resolve() if effect == "mutate" else None
        )
        if output is not None and output == source:
            raise ValueError("ADS native program isolated output must differ from source workspace")
        final_artifacts = (
            Path(scope["write_paths"][1]).expanduser().resolve()
            if (scope["artifacts"] and len(scope["write_paths"]) >= 2)
            else None
        )
        for target in (output, final_artifacts):
            if target is not None and target.exists():
                raise FileExistsError("ADS native program refuses to overwrite output or artifacts")

    instance = select_instance(selectors.get("instance"))
    if not instance.python_executable:
        raise RuntimeError("ADS Python was not discovered for the selected instance")
    selected_version = str(instance.product_version or instance.year)
    if str(selectors["version"]).strip() not in _instance_version_selectors(instance):
        raise ValueError("ADS native program version selector does not match the installation")

    expected = tx["source_fingerprints"].get(str(source))
    need_fingerprint = bool(expected_source_fingerprint or expected)
    source_before = workspace_fingerprint(source) if need_fingerprint else None
    if expected_source_fingerprint and expected_source_fingerprint != source_before:
        raise ValueError("ADS native program continuation content state does not match")
    if expected and expected != source_before:
        raise ValueError("ADS native program source fingerprint does not match")

    deadline = time.monotonic() + plan["limits"]["timeout_seconds"]
    stall_timeout = plan["limits"].get("stall_timeout_seconds")

    if in_place:
        art_dir = final_artifacts or (source.parent / f".ads-run-{uuid.uuid4().hex}" / "artifacts")
        art_dir.mkdir(parents=True, exist_ok=True)
        run_meta_dir = art_dir.parent
        invocation = run_meta_dir / "invocation.json"
        context = {
            "workspace": str(source),
            "profile": str(selectors["profile"]),
            "version": selected_version,
            "artifact_root": str(art_dir),
            "progress_file": str(run_meta_dir / "progress.json"),
            "effect": effect,
            "mode": "background",
            "in_place": True,
        }
        emit_progress(
            {
                "phase": "starting",
                "detail": "Running ADS in-place on current workspace",
                "elapsed_seconds": 0.0,
            }
        )
        program_started = time.monotonic()
        program_result = _run_program(
            instance=instance,
            program=plan["program"],
            entrypoint="run",
            context=context,
            invocation_path=invocation,
            deadline=deadline,
            max_output_bytes=plan["limits"]["max_output_bytes"],
            admission=admission,
            stall_timeout=stall_timeout,
            stage_root=art_dir,
        )
        program_ms = round((time.monotonic() - program_started) * 1000, 3)
        validation_result = None
        validation_ms = 0.0
        if plan["validation"]["program"] is not None:
            validation_started = time.monotonic()
            validation_result = _run_program(
                instance=instance,
                program=plan["validation"]["program"],
                entrypoint="validate",
                context=context,
                invocation_path=invocation,
                deadline=deadline,
                max_output_bytes=plan["limits"]["max_output_bytes"],
                admission=admission,
                stall_timeout=stall_timeout,
                stage_root=art_dir,
            )
            validation_ms = round((time.monotonic() - validation_started) * 1000, 3)
            if _validation_failed(validation_result):
                raise ExecutionError(
                    "validation_failed",
                    "ADS in-place validation did not pass",
                    phase="validation",
                    evidence={
                        "program_result": program_result,
                        "validation": validation_result,
                    },
                )
        artifact_files = sorted(
            f.name for f in art_dir.iterdir() if f.is_file() and f.name != "summary.json"
        )
        summary_payload = {
            "program_id": plan["program_id"],
            "runtime": plan["runtime"],
            "in_place": True,
            "output_workspace": str(source),
            "artifact_root": str(art_dir),
            "files": [*artifact_files, "summary.json"],
            "program_result": program_result,
            "validation_result": validation_result,
        }
        (art_dir / "summary.json").write_text(
            json.dumps(summary_payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        with suppress(OSError):
            invocation.unlink(missing_ok=True)
        return {
            "status": "passed",
            "program_id": plan["program_id"],
            "effect": effect,
            "runtime": plan["runtime"],
            "mode": "background",
            "in_place": True,
            "execution": "completed",
            "validation": "passed" if validation_result is not None else "not_requested",
            "source_preserved": False,
            "output_workspace": source.name if redact_paths else str(source),
            "artifact_root": art_dir.name if redact_paths else str(art_dir),
            "program_result": program_result,
            "validation_result": validation_result,
            "fresh_process": False,
            "artifacts": scope["artifacts"],
            "timing": {
                "staging_ms": 0.0,
                "program_ms": program_ms,
                "validation_ms": validation_ms,
                "promotion_ms": 0.0,
                "native_total_ms": round((time.monotonic() - native_started) * 1000, 3),
            },
        }

    parent = output.parent if output is not None else source.parent
    parent.mkdir(parents=True, exist_ok=True)
    stage_root = parent / f".ads-native-stage-{uuid.uuid4().hex}"
    staged_workspace = stage_root / (output.name if output is not None else source.name)
    staged_artifacts = stage_root / "artifacts"
    invocation = stage_root / "invocation.json"
    succeeded = False
    try:
        staging_started = time.monotonic()
        emit_progress(
            {"phase": "staging", "detail": "Copying isolated ADS workspace", "elapsed_seconds": 0.0}
        )
        shutil.copytree(source, staged_workspace)
        staged_artifacts.mkdir(parents=True, exist_ok=True)
        staging_ms = round((time.monotonic() - staging_started) * 1000, 3)
        context = {
            "workspace": str(staged_workspace),
            "profile": str(selectors["profile"]),
            "version": selected_version,
            "artifact_root": str(staged_artifacts),
            "progress_file": str(stage_root / "progress.json"),
            "effect": effect,
            "mode": "background",
        }
        program_started = time.monotonic()
        program_result = _run_program(
            instance=instance,
            program=plan["program"],
            entrypoint="run",
            context=context,
            invocation_path=invocation,
            deadline=deadline,
            max_output_bytes=plan["limits"]["max_output_bytes"],
            admission=admission,
            stall_timeout=stall_timeout,
            stage_root=stage_root,
        )
        program_ms = round((time.monotonic() - program_started) * 1000, 3)
        if need_fingerprint and workspace_fingerprint(source) != source_before:
            raise RuntimeError("ADS native program changed the source workspace")
        if effect == "observe":
            succeeded = True
            return {
                "status": "passed",
                "program_id": plan["program_id"],
                "effect": effect,
                "runtime": plan["runtime"],
                "mode": "background",
                "execution": "completed",
                "validation": "not_requested",
                "source_preserved": True,
                "source_fingerprint": source_before,
                "program_result": program_result,
                "fresh_process": True,
                "timing": {
                    "staging_ms": staging_ms,
                    "program_ms": program_ms,
                    "native_total_ms": round((time.monotonic() - native_started) * 1000, 3),
                },
            }

        validation_result = None
        validation_ms = 0.0
        if plan["validation"]["program"] is not None:
            validation_started = time.monotonic()
            validation_result = _run_program(
                instance=instance,
                program=plan["validation"]["program"],
                entrypoint="validate",
                context=context,
                invocation_path=invocation,
                deadline=deadline,
                max_output_bytes=plan["limits"]["max_output_bytes"],
                admission=admission,
                stall_timeout=stall_timeout,
                stage_root=stage_root,
            )
            validation_ms = round((time.monotonic() - validation_started) * 1000, 3)
            if _validation_failed(validation_result):
                raise ExecutionError(
                    "validation_failed",
                    "ADS fresh-process validation did not pass",
                    phase="validation",
                    evidence={
                        "program_result": program_result,
                        "validation": validation_result,
                    },
                )
        replacements: list[tuple[str, str]] = []
        if output is not None:
            replacements.append((str(staged_workspace), str(output)))
            if final_artifacts is not None:
                replacements.append((str(staged_artifacts), str(final_artifacts)))
            replacements.append((str(stage_root), str(output.parent)))
        program_result = _rewrite_stage_paths(program_result, replacements)
        validation_result = _rewrite_stage_paths(validation_result, replacements)

        if replacements:
            for item in staged_artifacts.iterdir():
                if (
                    item.is_file()
                    and item.suffix.lower() == ".json"
                    and item.stat().st_size < 2_097_152
                ):
                    with suppress(Exception):
                        text = item.read_text(encoding="utf-8")
                        rewritten = text
                        for src_p, dst_p in replacements:
                            if src_p and dst_p:
                                rewritten = rewritten.replace(src_p, dst_p)
                        if rewritten != text:
                            item.write_text(rewritten, encoding="utf-8")

        promoted_art_str = str(final_artifacts or staged_artifacts)
        artifact_files = sorted(
            f.name for f in staged_artifacts.iterdir() if f.is_file() and f.name != "summary.json"
        )
        summary_payload = {
            "program_id": plan["program_id"],
            "runtime": plan["runtime"],
            "output_workspace": str(output) if output else str(source),
            "artifact_root": promoted_art_str,
            "files": [*artifact_files, "summary.json"],
            "program_result": program_result,
            "validation_result": validation_result,
        }
        (staged_artifacts / "summary.json").write_text(
            json.dumps(summary_payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        for relative in plan["validation"]["required_artifacts"]:
            if not (staged_artifacts / relative).is_file():
                raise RuntimeError(f"ADS native program required artifact is missing: {relative}")
        promotion_started = time.monotonic()
        if isinstance(admission, dict) and admission.get("leases"):
            assert_admission(admission)
        if need_fingerprint and workspace_fingerprint(source) != source_before:
            raise ExecutionError("target_changed", "Source changed before promotion")
        output_fingerprint = workspace_fingerprint(staged_workspace) if need_fingerprint else None
        promote_paths(
            [(staged_workspace, output)]
            + ([(staged_artifacts, final_artifacts)] if final_artifacts is not None else [])
        )
        promotion_ms = round((time.monotonic() - promotion_started) * 1000, 3)
        succeeded = True
        return {
            "status": "passed",
            "program_id": plan["program_id"],
            "effect": effect,
            "runtime": plan["runtime"],
            "mode": "background",
            "execution": "completed",
            "validation": "passed" if validation_result is not None else "not_requested",
            "source_preserved": True,
            "source_fingerprint": source_before,
            "output_fingerprint": output_fingerprint,
            "output_workspace": output.name if redact_paths else str(output),
            "artifact_root": (
                (final_artifacts.name if redact_paths else str(final_artifacts))
                if final_artifacts
                else (staged_artifacts.name if redact_paths else str(staged_artifacts))
            ),
            "program_result": program_result,
            "validation_result": validation_result,
            "fresh_process": bool(validation_result is not None),
            "artifacts": scope["artifacts"],
            "timing": {
                "staging_ms": staging_ms,
                "program_ms": program_ms,
                "validation_ms": validation_ms,
                "promotion_ms": promotion_ms,
                "native_total_ms": round((time.monotonic() - native_started) * 1000, 3),
            },
        }
    except Exception as exc:
        retain_stage(stage_root, uncertain=bool(error_facts(exc).get("execution_uncertain")))
        if isinstance(exc, ExecutionError):
            exc.evidence["retained_stage"] = str(stage_root)
            raise
        facts = error_facts(exc)
        raise ExecutionError(
            facts["code"],
            facts["message"],
            phase=facts.get("phase", "execution"),
            uncertain=bool(facts.get("execution_uncertain")),
            evidence={"retained_stage": str(stage_root)},
        ) from exc
    finally:
        if succeeded and stage_root.exists():
            shutil.rmtree(stage_root, ignore_errors=True)
