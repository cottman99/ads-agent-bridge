"""Anti-regression tests ensuring ``install_addon`` prunes stale legacy files on upgrade."""

from __future__ import annotations

from pathlib import Path

from ads_agent_bridge.addon_installer import (
    ADDON_NAME,
    VENDORED_KERNEL_FILES,
    install_addon,
)
from ads_agent_bridge.paths import data_dir


def test_addon_upgrade_prunes_stale_popover_and_kernel_files(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ADS_AGENT_HOME", str(tmp_path / "state"))
    addon_dir = data_dir() / "addons" / ADDON_NAME
    kernel_dir = addon_dir / "execution_kernel"
    addon_dir.mkdir(parents=True, exist_ok=True)
    kernel_dir.mkdir(parents=True, exist_ok=True)

    # Simulate an older v0.3 installation left on disk.
    stale_files = [
        addon_dir / "popover.py",
        addon_dir / "linux_gtk_popover.py",
        addon_dir / "obsolete_helper.py",
        kernel_dir / "stale_kernel_module.py",
    ]
    for path in stale_files:
        path.write_text("# legacy stale file\n", encoding="utf-8")

    result = install_addon(tmp_path / "hpeesof" / "config", ("de", "dds"))

    assert result["status"] == "installed"
    for path in stale_files:
        assert not path.exists(), f"stale file was not pruned: {path}"
        assert str(path) in result["pruned"]

    installed_kernel_py = sorted(p.name for p in kernel_dir.glob("*.py"))
    assert installed_kernel_py == sorted(["__init__.py", *VENDORED_KERNEL_FILES])
    assert (addon_dir / "context.py").is_file()
    assert (addon_dir / "context_ui.py").is_file()
    assert (addon_dir / "server.py").is_file()
