"""Anti-regression tests for Momentum ``adsMomWrapper`` & ``inspect_citi`` in ``helpers.py``."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from ads_agent_bridge import helpers, sdk_docs


def _citi_text(*, invalid: bool = False) -> str:
    value = "nan,0" if invalid else "0.1,0.2"
    blocks = "\n".join(f"BEGIN\n{value}\n0.3,0.4\nEND" for _ in range(4))
    return f"""CITIFILE A.01.01
NAME Momentum.SP
CONSTANT NBR_OF_PORTS 2
CONSTANT NORMALIZATION 1.000183932
VAR freq MAG 2
DATA S[1,1] RI
DATA S[1,2] RI
DATA S[2,1] RI
DATA S[2,2] RI
VAR_LIST_BEGIN
1000000000
2000000000
VAR_LIST_END
{blocks}
"""


def test_inspect_citi_parses_finite_two_port_data_and_rejects_nan(tmp_path: Path) -> None:
    good = tmp_path / "proj.cti"
    good.write_text(_citi_text(), encoding="utf-8")

    result = helpers.inspect_citi(good)
    assert result["port_count"] == 2
    assert result["frequency_count"] == 2
    assert result["frequency_hz"] == {"start": 1e9, "stop": 2e9}
    assert set(result["s_parameters"]) == {"S[1,1]", "S[1,2]", "S[2,1]", "S[2,2]"}
    assert result["s_parameters"]["S[2,1]"][0]["magnitude"] == pytest.approx(abs(complex(0.1, 0.2)))

    bad = tmp_path / "bad.cti"
    bad.write_text(_citi_text(invalid=True), encoding="utf-8")
    with pytest.raises(ValueError, match="non-finite"):
        helpers.inspect_citi(bad)


def test_find_ads_mom_wrapper_locates_binary(tmp_path: Path) -> None:
    bin_dir = tmp_path / "ads" / "bin"
    bin_dir.mkdir(parents=True)
    exe = bin_dir / "adsMomWrapper"
    exe.write_text("#!/bin/sh\n", encoding="utf-8")

    cmd = helpers.find_ads_mom_wrapper(tmp_path / "ads")
    assert cmd == [str(exe)]


def test_ads_mom_wrapper_and_copy_solve_helper_run_momentum(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work_dir = tmp_path / "mom_work"
    art_dir = tmp_path / "artifacts"
    work_dir.mkdir()
    (work_dir / "proj").write_text("generated input", encoding="utf-8")
    (work_dir / "proj.cti").write_text("stale", encoding="utf-8")

    monkeypatch.setattr(helpers, "find_ads_mom_wrapper", lambda _root=None: ["adsMomWrapper"])
    monkeypatch.setattr(helpers, "_momentum_environment", lambda _root=None: {})

    def fake_run(command, **kwargs):
        assert command == ["adsMomWrapper", "-O", "-3D", "proj", "proj"]
        cwd = Path(kwargs["cwd"])
        assert not (cwd / "proj.cti").exists()
        (cwd / "proj.cti").write_text(_citi_text(), encoding="utf-8")
        (cwd / "proj.afs").write_text("interpolated", encoding="utf-8")
        (cwd / "proj.sta").write_text("statistics", encoding="utf-8")
        return SimpleNamespace(
            returncode=0,
            stdout="S-parameter simulation finished\nCould not create dataset",
            stderr="",
        )

    monkeypatch.setattr(helpers, "_run_momentum_command", fake_run)

    direct = helpers.adsMomWrapper(work_dir, "proj", timeout=30)
    assert direct["status"] == "passed"
    assert direct["result"]["port_count"] == 2
    assert direct["warnings"]["dataset_export_failed"] is True

    prog_file = tmp_path / "progress.json"
    ctx_helpers = helpers.AdsCopySolveHelpers(
        SimpleNamespace(),
        {"workspace": str(tmp_path), "artifact_root": str(art_dir)},
        progress_file=prog_file,
    )
    via_ctx = ctx_helpers.run_momentum(work_dir, "proj", timeout=30)
    assert via_ctx["status"] == "passed"
    assert (art_dir / "proj.cti").is_file()
    assert (
        json.loads((art_dir / "momentum_summary.json").read_text(encoding="utf-8"))["project"]
        == "proj"
    )


def test_momentum_command_timeout_terminates_process_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _FakeProcess:
        pid = 1234
        returncode = None

        def communicate(self, timeout=None):
            if timeout is not None:
                raise helpers.subprocess.TimeoutExpired("adsMomWrapper", timeout)
            return "partial", "err"

    proc = _FakeProcess()
    stopped: list[object] = []
    monkeypatch.setattr(helpers.subprocess, "Popen", lambda *_a, **_kw: proc)
    monkeypatch.setattr(helpers, "_terminate_process_tree", stopped.append)

    with pytest.raises(RuntimeError, match="process tree stopped"):
        helpers._run_momentum_command(["adsMomWrapper"], cwd=tmp_path, env={}, timeout=1)
    assert stopped == [proc]


def test_sdk_docs_indexes_momentum_helpers(tmp_path: Path) -> None:
    inst = SimpleNamespace(install_root=str(tmp_path), product_version="ADS 2027")
    for symbol in ("inspect_citi", "adsMomWrapper", "run_momentum"):
        res = sdk_docs.describe(inst, symbol, limit=5)
        assert any(r["name"] == symbol for r in res["results"]), f"{symbol} missing from sdk_docs"
