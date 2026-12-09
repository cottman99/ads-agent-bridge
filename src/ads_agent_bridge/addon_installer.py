from __future__ import annotations

import os
import re
import shutil
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from importlib.resources import files
from pathlib import Path
from typing import Any

from .paths import data_dir

ADDON_NAME = "AdsAgentBridge"
CONFIG_FILES = {"de": "eesof_addons.xml", "dds": "dds_addons.xml"}
ENTRYPOINT_FILES = {"de": "de_entrypoint.py", "dds": "dds_entrypoint.py"}
VENDORED_KERNEL_FILES: tuple[str, ...] = (
    "admission.py",
    "errors.py",
    "lease.py",
    "native_program.py",
    "python_execution.py",
)


def default_ads_config_dir() -> Path:
    explicit = os.environ.get("ADS_AGENT_ADS_CONFIG_DIR")
    if explicit:
        return Path(explicit).expanduser().resolve()
    if os.name == "nt":
        registry_homes = _windows_registry_homes()
        candidates = [home / "hpeesof" / "config" for home in registry_homes]
        for candidate in candidates:
            if candidate.is_dir():
                return candidate.resolve()
        if candidates:
            return candidates[0].resolve()
        home = Path(os.environ.get("USERPROFILE") or Path.home())
    else:
        home = Path(os.environ.get("HOME") or Path.home())
    return (home / "hpeesof" / "config").resolve()


def _windows_registry_homes() -> list[Path]:
    """Return ADS eeenv HOME values, newest ADS registry generation first."""
    if os.name != "nt":
        return []
    try:
        import winreg
    except ImportError:
        return []
    records: list[tuple[tuple[int, ...], Path]] = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Keysight\ADS") as root:
            index = 0
            while True:
                try:
                    name = winreg.EnumKey(root, index)
                except OSError:
                    break
                index += 1
                if re.fullmatch(r"\d+(?:\.\d+)+", name) is None:
                    continue
                try:
                    with winreg.OpenKey(root, name + r"\eeenv") as eeenv:
                        value, _ = winreg.QueryValueEx(eeenv, "HOME")
                except OSError:
                    continue
                if isinstance(value, str) and value.strip():
                    records.append(
                        (
                            tuple(int(part) for part in name.split(".")),
                            Path(value.strip()),
                        )
                    )
    except OSError:
        return []
    result: list[Path] = []
    seen: set[str] = set()
    for _, home in sorted(records, key=lambda item: item[0], reverse=True):
        key = os.path.normcase(str(home))
        if key not in seen:
            seen.add(key)
            result.append(home)
    return result


def _atomic_write_bytes(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "wb") as output_stream:
            output_stream.write(data)
        os.replace(temporary, target)
    finally:
        if temporary.exists():
            temporary.unlink(missing_ok=True)


def _prune_stale_python_files(directory: Path, expected_names: set[str]) -> list[str]:
    pruned: list[str] = []
    for existing in sorted(directory.glob("*.py")):
        if existing.name not in expected_names:
            existing.unlink(missing_ok=True)
            pruned.append(str(existing))
    pycache = directory / "__pycache__"
    if pycache.is_dir():
        for cached in sorted(pycache.glob("*.pyc")):
            cached.unlink(missing_ok=True)
    return pruned


def install_addon(
    config_directory: Path | None = None, profiles: tuple[str, ...] = ("de", "dds")
) -> dict[str, Any]:
    addon_dir = data_dir() / "addons" / ADDON_NAME
    # Resolve from the inert parent package so installer-side use never imports
    # the embedded Qt runtime outside ADS.
    source = files("ads_agent_bridge.addon").joinpath("AdsAgentBridge")
    addon_dir.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    expected_addon_files: set[str] = set()
    for item in source.iterdir():
        if item.name.endswith(".py"):
            expected_addon_files.add(item.name)
            target = addon_dir / item.name
            _atomic_write_bytes(target, item.read_bytes())
            copied.append(str(target))
    pruned = _prune_stale_python_files(addon_dir, expected_addon_files)
    kernel = addon_dir / "execution_kernel"
    kernel.mkdir(exist_ok=True)
    _atomic_write_bytes(
        kernel / "__init__.py",
        b'"""Generated from the installed eda-bridge-runtime package."""\n',
    )
    runtime_source = files("eda_bridge_runtime")
    for name in VENDORED_KERNEL_FILES:
        target = kernel / name
        _atomic_write_bytes(target, runtime_source.joinpath(name).read_bytes())
        copied.append(str(target))
    pruned.extend(_prune_stale_python_files(kernel, {"__init__.py", *VENDORED_KERNEL_FILES}))
    entrypoints = {
        profile: (addon_dir / ENTRYPOINT_FILES[profile]).resolve() for profile in profiles
    }
    config_dir = (config_directory or default_ads_config_dir()).expanduser().resolve()
    config_dir.mkdir(parents=True, exist_ok=True)
    records = [
        _upsert(config_dir / CONFIG_FILES[profile], entrypoints[profile]) for profile in profiles
    ]
    compatibility_entrypoint = (
        entrypoints[profiles[0]] if profiles else (addon_dir / "de_entrypoint.py").resolve()
    )
    return {
        "status": "installed",
        "addon": ADDON_NAME,
        "entrypoint": str(compatibility_entrypoint),
        "entrypoints": {profile: str(path) for profile, path in entrypoints.items()},
        "copied": copied,
        "pruned": pruned,
        "registrations": records,
    }


def addon_status(config_directory: Path | None = None) -> dict[str, Any]:
    config_dir = (config_directory or default_ads_config_dir()).expanduser().resolve()
    records = []
    for profile, filename in CONFIG_FILES.items():
        path = config_dir / filename
        matches = _matching_nodes(path)
        records.append(
            {
                "profile": profile,
                "config": str(path),
                "exists": path.is_file(),
                "registrations": matches,
            }
        )
    return {"addon": ADDON_NAME, "config_dir": str(config_dir), "profiles": records}


def uninstall_addon(
    config_directory: Path | None = None, profiles: tuple[str, ...] = ("de", "dds")
) -> dict[str, Any]:
    config_dir = (config_directory or default_ads_config_dir()).expanduser().resolve()
    records = [_remove(config_dir / CONFIG_FILES[profile]) for profile in profiles]
    return {"status": "uninstalled", "addon": ADDON_NAME, "registrations": records}


def _root(path: Path) -> ET.Element:
    if not path.is_file():
        return ET.Element("EESof_Addons")
    root = ET.parse(path).getroot()
    if root.tag != "EESof_Addons":
        raise ValueError(f"Unexpected ADS addon root element in {path}: {root.tag}")
    return root


def _upsert(path: Path, entrypoint: Path) -> dict[str, Any]:
    root = _root(path)
    before = [node for node in root.findall("Addon") if node.get("Name") == ADDON_NAME]
    for node in before:
        root.remove(node)
    ET.SubElement(root, "Addon", {"Name": ADDON_NAME, "FilePath": str(entrypoint), "Enabled": "1"})
    backup = _atomic_xml_write(path, root)
    return {
        "config": str(path),
        "replaced": len(before),
        "backup": str(backup) if backup else None,
    }


def _remove(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"config": str(path), "removed": 0, "backup": None}
    root = _root(path)
    nodes = [node for node in root.findall("Addon") if node.get("Name") == ADDON_NAME]
    for node in nodes:
        root.remove(node)
    backup = _atomic_xml_write(path, root) if nodes else None
    return {
        "config": str(path),
        "removed": len(nodes),
        "backup": str(backup) if backup else None,
    }


def _matching_nodes(path: Path) -> list[dict[str, str | None]]:
    if not path.is_file():
        return []
    return [
        dict(node.attrib) for node in _root(path).findall("Addon") if node.get("Name") == ADDON_NAME
    ]


def _atomic_xml_write(path: Path, root: ET.Element) -> Path | None:
    path.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    if path.is_file():
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup = path.with_name(f"{path.name}.bak.{timestamp}")
        shutil.copy2(path, backup)
    tree = ET.ElementTree(root)
    ET.indent(tree, space="    ")
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    os.close(fd)
    temporary = Path(temporary_name)
    try:
        tree.write(temporary, encoding="utf-8", xml_declaration=True)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()
    return backup
