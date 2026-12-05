"""Thin official-SDK helpers injected into isolated ADS copy_solve programs."""

from __future__ import annotations

import json
import math
import shutil
import time
from contextlib import suppress
from pathlib import Path
from typing import Any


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
    """Ergonomic thin wrappers around official Keysight ADS Python & edatoolbox APIs."""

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
