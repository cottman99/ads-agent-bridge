from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "ads-agent"


def _stdlib_user_path(kind: str, app_name: str, *, ensure: bool = True) -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        path = base / app_name / "Cache" if kind == "cache" else base / app_name
    elif sys.platform == "darwin":
        sub = "Caches" if kind == "cache" else "Application Support"
        path = Path.home() / "Library" / sub / app_name
    else:
        env_var, default_rel = {
            "config": ("XDG_CONFIG_HOME", ".config"),
            "data": ("XDG_DATA_HOME", ".local/share"),
            "cache": ("XDG_CACHE_HOME", ".cache"),
        }[kind]
        configured = os.environ.get(env_var, "").strip()
        base = Path(configured).expanduser() if configured else Path.home() / default_rel
        path = base / app_name
    if ensure:
        path.mkdir(parents=True, exist_ok=True)
    return path


def _override_root(*, ensure: bool = True) -> Path | None:
    value = os.environ.get("ADS_AGENT_HOME")
    if not value:
        return None
    path = Path(value).expanduser().resolve()
    if ensure:
        path.mkdir(parents=True, exist_ok=True)
    return path


def config_dir(*, ensure: bool = True) -> Path:
    override = _override_root(ensure=ensure)
    if override:
        path = override / "config"
        if ensure:
            path.mkdir(parents=True, exist_ok=True)
        return path
    return _stdlib_user_path("config", APP_NAME, ensure=ensure)


def data_dir(*, ensure: bool = True) -> Path:
    override = _override_root(ensure=ensure)
    if override:
        path = override / "data"
        if ensure:
            path.mkdir(parents=True, exist_ok=True)
        return path
    return _stdlib_user_path("data", APP_NAME, ensure=ensure)


def cache_dir(*, ensure: bool = True) -> Path:
    override = _override_root(ensure=ensure)
    if override:
        path = override / "cache"
        if ensure:
            path.mkdir(parents=True, exist_ok=True)
        return path
    return _stdlib_user_path("cache", APP_NAME, ensure=ensure)


def config_file(*, ensure: bool = True) -> Path:
    return config_dir(ensure=ensure) / "config.json"


def docs_cache(instance_id: str, *, ensure: bool = True) -> Path:
    path = cache_dir(ensure=ensure) / "docs" / instance_id
    if ensure:
        path.mkdir(parents=True, exist_ok=True)
    return path


def contexts_dir(*, ensure: bool = True) -> Path:
    """Return the persisted ``eda.context-ref/v1`` directory.

    Honors ``ADS_AGENT_DATA_DIR``, then ``ADS_AGENT_HOME``, defaulting to
    ``~/.ads-agent/contexts`` per the frozen vNext Context Reference contract.
    """
    explicit_data = os.environ.get("ADS_AGENT_DATA_DIR", "").strip()
    if explicit_data:
        root = Path(explicit_data).expanduser().resolve()
    else:
        override = _override_root(ensure=ensure)
        root = override if override is not None else (Path.home() / ".ads-agent")
    path = root / "contexts"
    if ensure:
        path.mkdir(parents=True, exist_ok=True)
    return path
