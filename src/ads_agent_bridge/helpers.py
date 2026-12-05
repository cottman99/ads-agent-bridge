"""Thin official-SDK and Momentum EM helpers injected into isolated ADS copy_solve programs."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import signal
import subprocess
import time
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any

_MOMENTUM_PROJECT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
_CITI_PORTS_RE = re.compile(r"^CONSTANT\s+NBR_OF_PORTS\s+(\d+)\s*$")
_CITI_FREQUENCIES_RE = re.compile(r"^VAR\s+freq\s+MAG\s+(\d+)\s*$", re.IGNORECASE)
_CITI_DATA_RE = re.compile(r"^DATA\s+(\S+)\s+RI\s*$", re.IGNORECASE)


def _to_json_scalar(value: Any) -> Any:
    if isinstance(value, complex):
        mag = math.hypot(value.real, value.imag)
        return {
            "real": round(float(value.real), 6),
            "imag": round(float(value.imag), 6),
            "mag": round(mag, 6),
            "mag_db": round(20.0 * math.log10(max(mag, 1e-15)), 4),
            "phase_deg": round(math.degrees(math.atan2(value.imag, value.real)), 4),
        }
    if hasattr(value, "item"):
        with suppress(Exception):
            value = value.item()
        if isinstance(value, complex):
            return _to_json_scalar(value)
    if isinstance(value, int | float):
        v = float(value)
        return v if math.isfinite(v) else None
    if isinstance(value, str | bool) or value is None:
        return value
    return str(value)


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_ads_mom_wrapper(install_root: str | Path | None = None) -> list[str]:
    """Locate the installed Keysight ADS ``adsMomWrapper`` command vector."""
    root = str(
        install_root or os.environ.get("HPEESOF_DIR") or os.environ.get("ADS_ROOT") or ""
    ).strip()
    if not root:
        raise FileNotFoundError(
            "ADS installation root (install_root or HPEESOF_DIR) is required for adsMomWrapper"
        )
    binary_root = Path(root) / "bin"
    candidates = [
        binary_root / "adsMomWrapper",
        binary_root / "adsMomWrapper.exe",
        binary_root / "adsMomWrapper.bat",
        binary_root / "adsMomWrapper.cmd",
    ]
    selected = next((candidate for candidate in candidates if candidate.is_file()), None)
    if selected is None:
        raise FileNotFoundError(f"ADS Momentum adsMomWrapper was not found under {binary_root}")
    if selected.suffix.casefold() in {".bat", ".cmd"}:
        command_processor = os.environ.get("COMSPEC") or shutil.which("cmd.exe")
        if not command_processor:
            raise RuntimeError("Windows command processor was not found for ADS Momentum")
        return [command_processor, "/d", "/s", "/c", str(selected)]
    return [str(selected)]


def _float_pair(value: str) -> complex:
    parts = [item.strip() for item in value.split(",")]
    if len(parts) != 2:
        raise ValueError("Momentum CITI RI data must contain exactly two values")
    real, imaginary = (float(item) for item in parts)
    if not math.isfinite(real) or not math.isfinite(imaginary):
        raise ValueError("Momentum CITI contains a non-finite S-parameter value")
    return complex(real, imaginary)


def _terminate_process_tree(process: subprocess.Popen[str]) -> None:
    """Stop adsMomWrapper and every Momentum solver process it spawned."""
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
            check=False,
        )
        return
    with suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=5)


def _run_momentum_command(
    command: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    timeout: float,
) -> subprocess.CompletedProcess[str]:
    popen_options: dict[str, Any] = {}
    if os.name == "nt":
        popen_options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        popen_options["start_new_session"] = True
    process = subprocess.Popen(
        command,
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        **popen_options,
    )
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        _terminate_process_tree(process)
        stdout, stderr = process.communicate()
        raise RuntimeError(
            f"ADS Momentum timed out after {timeout:g} seconds; solver process tree stopped"
        ) from exc
    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


def _momentum_environment(install_root: str | Path | None) -> dict[str, str]:
    root = str(install_root or os.environ.get("HPEESOF_DIR") or "").strip()
    if root:
        try:
            from .runtime_environment import ads_runtime_environment

            return ads_runtime_environment(root)
        except ImportError:
            pass
    return os.environ.copy()


def inspect_citi(path: str | Path) -> dict[str, Any]:
    """Parse a Momentum ``.cti`` CITIFILE and return finite S-parameter summary facts."""
    source = Path(path)
    lines = [line.strip() for line in source.read_text(encoding="utf-8").splitlines()]
    if not lines or not lines[0].startswith("CITIFILE"):
        raise ValueError("Momentum result is not a CITI file")
    port_match = next(
        (_CITI_PORTS_RE.match(line) for line in lines if _CITI_PORTS_RE.match(line)), None
    )
    frequency_match = next(
        (_CITI_FREQUENCIES_RE.match(line) for line in lines if _CITI_FREQUENCIES_RE.match(line)),
        None,
    )
    if port_match is None or frequency_match is None:
        raise ValueError("Momentum CITI is missing port or frequency metadata")
    port_count = int(port_match.group(1))
    frequency_count = int(frequency_match.group(1))
    if port_count < 1 or frequency_count < 1:
        raise ValueError("Momentum CITI declares an empty result")

    data_names = [match.group(1) for line in lines if (match := _CITI_DATA_RE.match(line))]
    try:
        list_start = lines.index("VAR_LIST_BEGIN") + 1
        list_end = lines.index("VAR_LIST_END", list_start)
    except ValueError as exc:
        raise ValueError("Momentum CITI is missing its frequency list") from exc
    frequencies = [float(value) for value in lines[list_start:list_end] if value]
    if len(frequencies) != frequency_count or not all(
        math.isfinite(value) for value in frequencies
    ):
        raise ValueError("Momentum CITI frequency list does not match its declaration")

    blocks: list[list[complex]] = []
    cursor = list_end + 1
    while cursor < len(lines):
        if lines[cursor] != "BEGIN":
            cursor += 1
            continue
        cursor += 1
        values: list[complex] = []
        while cursor < len(lines) and lines[cursor] != "END":
            if lines[cursor]:
                values.append(_float_pair(lines[cursor]))
            cursor += 1
        if cursor >= len(lines):
            raise ValueError("Momentum CITI contains an unterminated data block")
        blocks.append(values)
        cursor += 1
    if len(blocks) < len(data_names):
        raise ValueError("Momentum CITI has fewer data blocks than declarations")
    data = dict(zip(data_names, blocks, strict=False))
    required = [
        f"S[{row},{column}]"
        for row in range(1, port_count + 1)
        for column in range(1, port_count + 1)
    ]
    missing = [name for name in required if name not in data]
    if missing:
        raise ValueError("Momentum CITI is missing S-parameters: " + ", ".join(missing))
    if any(len(data[name]) != frequency_count for name in required):
        raise ValueError("Momentum CITI S-parameter length does not match its frequency list")

    indices = sorted({0, frequency_count // 2, frequency_count - 1})
    samples: dict[str, list[dict[str, float]]] = {}
    for name in required:
        samples[name] = [
            {
                "frequency_hz": frequencies[index],
                "real": data[name][index].real,
                "imag": data[name][index].imag,
                "magnitude": abs(data[name][index]),
            }
            for index in indices
        ]
    return {
        "port_count": port_count,
        "frequency_count": frequency_count,
        "frequency_hz": {"start": min(frequencies), "stop": max(frequencies)},
        "s_parameters": samples,
    }


def run_momentum(
    work_dir: str | Path,
    project: str,
    *,
    install_root: str | Path | None = None,
    flags: Sequence[str] = ("-O", "-3D"),
    timeout: float = 600.0,
    clean_stale_outputs: bool = True,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Execute ``adsMomWrapper`` on a Momentum input directory and validate its CITI S-parameters."""
    if not _MOMENTUM_PROJECT_RE.fullmatch(project):
        raise ValueError("Momentum project basename must be a simple identifier")
    if not 1 <= timeout <= 3600:
        raise ValueError("Momentum timeout must be between 1 and 3600 seconds")

    workdir = Path(work_dir).expanduser().resolve()
    if not workdir.is_dir() or not (workdir / project).is_file():
        raise FileNotFoundError(
            f"Momentum working directory is missing generated project input: {workdir / project}"
        )

    if clean_stale_outputs:
        for suffix in ("cti", "afs", "sta"):
            (workdir / f"{project}.{suffix}").unlink(missing_ok=True)

    wrapper = find_ads_mom_wrapper(install_root)
    run_env = dict(env) if env is not None else _momentum_environment(install_root)
    completed = _run_momentum_command(
        [*wrapper, *flags, project, project],
        cwd=workdir,
        env=run_env,
        timeout=timeout,
    )
    log = "\n".join(part for part in (completed.stdout, completed.stderr) if part)
    (workdir / "momentum-runtime.log").write_text(log, encoding="utf-8")
    if completed.returncode != 0 or "S-parameter simulation finished" not in log:
        raise RuntimeError("ADS Momentum did not complete S-parameter generation: " + log[-1000:])

    artifacts: dict[str, dict[str, Any]] = {}
    for suffix in ("cti", "afs", "sta"):
        artifact = workdir / f"{project}.{suffix}"
        if not artifact.is_file() or artifact.stat().st_size == 0:
            raise RuntimeError(f"ADS Momentum did not create {artifact.name}")
        artifacts[artifact.name] = {
            "path": str(artifact),
            "bytes": artifact.stat().st_size,
            "sha256": _file_sha256(artifact),
        }

    citi = inspect_citi(workdir / f"{project}.cti")
    return {
        "status": "passed",
        "project": project,
        "work_dir": str(workdir),
        "artifacts": artifacts,
        "result": citi,
        "warnings": {
            "log_error_markers": log.count("--- ERROR"),
            "dataset_export_failed": "Could not create dataset" in log,
        },
    }


def adsMomWrapper(  # noqa: N802
    work_dir: str | Path,
    project: str,
    *,
    install_root: str | Path | None = None,
    flags: Sequence[str] = ("-O", "-3D"),
    timeout: float = 600.0,
    clean_stale_outputs: bool = True,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Alias for :func:`run_momentum` matching Keysight's ``adsMomWrapper`` executable name."""
    return run_momentum(
        work_dir,
        project,
        install_root=install_root,
        flags=flags,
        timeout=timeout,
        clean_stale_outputs=clean_stale_outputs,
        env=env,
    )


def summarize_dataset_blocks(
    dataset_path: str | Path, *, max_preview_rows: int = 50
) -> dict[str, Any]:
    """Read an ADS .ds dataset into structured JSON blocks with reset_index() independent axes."""
    from keysight.ads import dataset

    path = Path(dataset_path)
    blocks: dict[str, Any] = {}
    with dataset.open(path) as data:
        for varblock in list(getattr(data, "varblock_names", ())):
            frame = data[varblock].to_dataframe().reset_index()
            columns = [str(col) for col in frame.columns]
            rows_n = len(frame)
            block_summary: dict[str, Any] = {
                "rows": rows_n,
                "columns": columns,
                "preview": [],
            }
            step = max(1, rows_n // max_preview_rows) if rows_n > max_preview_rows else 1
            for idx in range(0, rows_n, step):
                row_obj = {str(col): _to_json_scalar(frame.iloc[idx][col]) for col in frame.columns}
                block_summary["preview"].append(row_obj)
            # Include last row if strided preview stopped before it
            if rows_n > 0 and (rows_n - 1) % step != 0:
                last_obj = {str(col): _to_json_scalar(frame.iloc[-1][col]) for col in frame.columns}
                block_summary["preview"].append(last_obj)
            blocks[str(varblock)] = block_summary
    return {"dataset_path": str(path), "varblocks": list(blocks.keys()), "blocks": blocks}


class AdsCopySolveHelpers:
    """Ergonomic thin wrappers around official Keysight ADS Python, edatoolbox, and Momentum APIs."""

    def __init__(
        self,
        api: Any,
        context: dict[str, Any],
        *,
        progress_file: str | Path | None = None,
    ) -> None:
        self._api = api
        self._context = context
        self._progress_path = Path(progress_file) if progress_file else None

    def emit_progress(self, phase: str, detail: str, **extra: Any) -> None:
        """Publish structured real-time simulation telemetry to the parent worker supervisor."""
        if self._progress_path is None:
            return
        payload = {"phase": str(phase), "detail": str(detail), "ts": round(time.time(), 3), **extra}
        with suppress(Exception):
            self._progress_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._progress_path.with_name(f".{self._progress_path.name}.tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self._progress_path)

    def inspect_citi(self, path: str | Path) -> dict[str, Any]:
        """Parse a Momentum ``.cti`` CITIFILE into finite S-parameter summary facts."""
        return inspect_citi(path)

    def run_momentum(
        self,
        work_dir: str | Path,
        project: str,
        *,
        install_root: str | Path | None = None,
        flags: Sequence[str] = ("-O", "-3D"),
        timeout: float = 600.0,
        clean_stale_outputs: bool = True,
    ) -> dict[str, Any]:
        """Run ``adsMomWrapper`` inside an isolated copy_solve workspace and archive summary artifacts."""
        self.emit_progress(
            "simulating", f"Running adsMomWrapper on Momentum project {project}", project=project
        )
        summary = run_momentum(
            work_dir,
            project,
            install_root=install_root,
            flags=flags,
            timeout=timeout,
            clean_stale_outputs=clean_stale_outputs,
        )
        self.emit_progress("postprocess", f"Parsed Momentum CITI for {project}", project=project)
        art_root_raw = self._context.get("artifact_root")
        if art_root_raw:
            art_root = Path(str(art_root_raw))
            art_root.mkdir(parents=True, exist_ok=True)
            cti_src = Path(summary["work_dir"]) / f"{project}.cti"
            if cti_src.is_file():
                cti_dst = art_root / cti_src.name
                if cti_dst.resolve() != cti_src.resolve():
                    shutil.copy2(cti_src, cti_dst)
                summary["artifact_citi_path"] = str(cti_dst)
            mom_summary_path = art_root / "momentum_summary.json"
            summary["momentum_summary_path"] = str(mom_summary_path)
            mom_summary_path.write_text(
                json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        return summary

    def run_schematic_sim(
        self,
        cellview: str | None = None,
        *,
        output_subdir: str = "data",
        save_summary_csv: bool = True,
    ) -> dict[str, Any]:
        """Generate netlist from isolated workspace schematic, run CircuitSimulator, and export JSON/CSV."""
        from keysight.ads import dataset
        from keysight.edatoolbox import ads

        ws_path = Path(str(self._context["workspace"])).expanduser().resolve()
        de = self._api.de
        db = self._api.db
        if not de.workspace_is_open():
            de.open_workspace(ws_path)
        target_cv = str(cellview or self._context.get("cellview") or "").strip()
        if not target_cv:
            raise ValueError("cellview ('lib:cell:schematic') is required for run_schematic_sim")

        read_only = getattr(getattr(de, "db", db), "DesignMode", db.DesignMode).READ_ONLY
        design = db.open_design(target_cv, read_only)
        netlist = design.generate_netlist()

        sim_dir = ws_path / output_subdir
        sim_dir.mkdir(parents=True, exist_ok=True)
        (sim_dir / "simulation.net").write_text(netlist, encoding="utf-8")

        self.emit_progress("simulating", f"Running hpeesofsim on {target_cv}", cellview=target_cv)
        run_res = ads.CircuitSimulator().run_netlist(netlist, output_dir=str(sim_dir))

        datasets = sorted(sim_dir.glob("*.ds"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not datasets:
            raise RuntimeError(
                f"hpeesofsim finished on {target_cv} without producing a .ds dataset"
            )
        ds_path = datasets[0]

        self.emit_progress(
            "postprocess", f"Extracting dataset {ds_path.name}", dataset=str(ds_path)
        )
        art_root = Path(self._context["artifact_root"])
        art_root.mkdir(parents=True, exist_ok=True)

        summary = summarize_dataset_blocks(ds_path)
        summary["cellview"] = target_cv
        summary["run_result"] = repr(run_res)

        if save_summary_csv:
            with dataset.open(ds_path) as data:
                names = list(getattr(data, "varblock_names", ()))
                if names:
                    frames = [
                        (str(name), data[name].to_dataframe().reset_index()) for name in names
                    ]
                    _, primary = max(frames, key=lambda item: len(item[1]))
                    csv_path = art_root / f"{ds_path.stem}.csv"
                    primary.to_csv(csv_path, index=False)
                    summary["csv_path"] = str(csv_path)

        copied_ds = art_root / ds_path.name
        if copied_ds.resolve() != ds_path.resolve():
            shutil.copy2(ds_path, copied_ds)
        summary["artifact_dataset_path"] = str(copied_ds)

        sim_summary_path = art_root / "sim_summary.json"
        summary["sim_summary_path"] = str(sim_summary_path)
        sim_summary_path.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return summary
