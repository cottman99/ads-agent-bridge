"""Shared workspace hashing and worker-output utilities."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .runtime_environment import ads_runtime_environment


def workspace_fingerprint(root: Path) -> str:
    """Compute a deterministic SHA-256 content digest across all regular files under *root*."""
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*"), key=lambda item: item.as_posix()):
        if path.is_symlink():
            raise ValueError(f"workspace bundle contains a symbolic link: {path.name}")
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix().encode("utf-8")
        digest.update(len(relative).to_bytes(4, "big"))
        digest.update(relative)
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    return digest.hexdigest()


def parse_worker_result(stdout: str) -> dict[str, Any] | None:
    """Extract the final JSON object carrying an ``ok`` field from worker stdout."""
    for line in reversed(stdout.splitlines()):
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict) and "ok" in value:
            return value
    return None


def _environment(install_root: str) -> dict[str, str]:
    return ads_runtime_environment(install_root)


_result = parse_worker_result
