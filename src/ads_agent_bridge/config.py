from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from .models import AdsInstance
from .paths import config_file


def load_config(path: Path | None = None) -> dict[str, Any]:
    target = path or config_file(ensure=False)
    if not target.is_file():
        return {"schema_version": 1, "default_instance_id": None, "instances": []}
    return json.loads(target.read_text(encoding="utf-8"))


def save_config(payload: dict[str, Any], path: Path | None = None) -> Path:
    target = path or config_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return target


def configured_instances(payload: dict[str, Any] | None = None) -> list[AdsInstance]:
    data = payload or load_config()
    return [AdsInstance.from_dict(item) for item in data.get("instances", [])]


def update_instances(instances: list[AdsInstance], default_id: str | None = None) -> dict[str, Any]:
    previous = load_config()
    known_ids = {item.instance_id for item in instances}
    selected = default_id or previous.get("default_instance_id")
    if selected not in known_ids:
        selected = instances[0].instance_id if len(instances) == 1 else None
    payload = {
        "schema_version": 1,
        "default_instance_id": selected,
        "instances": [item.to_dict() for item in instances],
    }
    save_config(payload)
    return payload


def select_instance(instance_id: str | None = None) -> AdsInstance:
    payload = load_config()
    instances = configured_instances(payload)
    if instance_id:
        for instance in instances:
            if instance.instance_id == instance_id:
                return instance
        candidate_path = Path(instance_id).expanduser()
        if candidate_path.is_dir():
            from .discovery import inspect_root

            inspected = inspect_root(candidate_path)
            if inspected is not None:
                return inspected
        raise ValueError(f"Unknown ADS instance: {instance_id}")

    # Explicit HPEESOF_DIR bound on the process/connection takes precedence so
    # multi-version switching and zero-setup fresh hosts work deterministically.
    env_root = os.environ.get("HPEESOF_DIR", "").strip()
    if env_root:
        env_path = Path(env_root).expanduser()
        if env_path.is_dir():
            norm_env = os.path.normcase(str(env_path.resolve()))
            for instance in instances:
                try:
                    if os.path.normcase(str(Path(instance.install_root).resolve())) == norm_env:
                        return instance
                except OSError:
                    continue
            from .discovery import inspect_root

            inspected = inspect_root(env_path)
            if inspected is not None:
                return inspected

    selected = payload.get("default_instance_id")
    if selected:
        for instance in instances:
            if instance.instance_id == selected:
                return instance
        raise ValueError(f"Unknown ADS instance: {selected}")
    if len(instances) == 1:
        return instances[0]
    if not instances:
        from .discovery import discover

        discovered = discover()
        if discovered:
            return discovered[0]
        raise ValueError("No ADS installations are configured. Run `ads-agent setup`.")
    raise ValueError(
        "Multiple ADS installations are configured. Pass --ads or run `ads-agent instances use`."
    )


def set_default(instance_id: str) -> dict[str, Any]:
    payload = load_config()
    if instance_id not in {item.get("instance_id") for item in payload.get("instances", [])}:
        raise ValueError(f"Unknown ADS instance: {instance_id}")
    payload["default_instance_id"] = instance_id
    save_config(payload)
    return payload
