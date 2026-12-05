"""Zero-popover, zero-staging, zero-legacy-token anti-regression guard."""

from __future__ import annotations

import ast
from pathlib import Path

SRC_ROOT = Path(__file__).resolve().parents[1] / "src" / "ads_agent_bridge"
FORBIDDEN_LITERALS = (
    "popover",
    "RemoteStagingQueue",
    "EDA_CONTEXT",
    "[@eda:S",
)


def test_zero_popover_and_legacy_staging_files_absent() -> None:
    addon_dir = SRC_ROOT / "addon" / "AdsAgentBridge"
    assert not (addon_dir / "popover.py").exists()
    assert not (addon_dir / "linux_gtk_popover.py").exists()
    assert not (SRC_ROOT / "experience_assets").exists()
    for deleted in (
        "design_plan.py",
        "structured_design_apply.py",
        "circuit_simulation.py",
        "circuit_simulation_worker.py",
        "dds_report.py",
        "dds_report_worker.py",
        "continuation_context.py",
        "experience_shortcuts.py",
        "momentum.py",
    ):
        assert not (SRC_ROOT / deleted).exists(), f"legacy module still exists: {deleted}"


def test_zero_forbidden_symbols_or_text_in_source_tree() -> None:
    violations: list[str] = []
    for path in sorted(SRC_ROOT.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(SRC_ROOT).as_posix()
        for token in FORBIDDEN_LITERALS:
            if token == "popover":
                if token in text.lower():
                    violations.append(f"{rel}: contains forbidden text {token!r}")
            elif token in text:
                violations.append(f"{rel}: contains forbidden text {token!r}")
        if path.suffix == ".py":
            tree = ast.parse(text, filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
                    if "popover" in node.name.lower() or node.name == "RemoteStagingQueue":
                        violations.append(f"{rel}: forbidden definition {node.name!r}")
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    if "popover" in mod.lower():
                        violations.append(f"{rel}: forbidden import from {mod!r}")
    assert violations == [], "Forbidden legacy references found:\n" + "\n".join(violations)
