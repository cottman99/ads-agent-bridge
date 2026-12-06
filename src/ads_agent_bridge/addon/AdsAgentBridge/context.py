"""Persisted ``eda.context-ref/v1`` capture and fast host-side context store for ADS.

This module intentionally depends only on the Python standard library so it can
run inside every supported ADS embedded Python environment as well as the
host-side bridge worker.
"""

from __future__ import annotations

import copy
import datetime as _datetime
import hashlib
import html as _html
import json
import os
import re
import secrets
import socket
import threading
import time
import urllib.parse
from collections import OrderedDict
from contextlib import suppress
from itertools import islice
from pathlib import Path
from typing import Any

CONTEXT_REF_SCHEMA = "eda.context-ref/v1"
CONTEXT_URI_PREFIX = "eda://c/"
DEFAULT_MCP_SERVER_NAME = "eda-bridge-runtime"
DEFAULT_COPY_LINK_FORMAT = "mcp-resource"
VALID_COPY_LINK_FORMATS: tuple[str, ...] = ("mcp-resource", "eda", "at")

MARKDOWN_LINK_RE = re.compile(r"\[([^\]\n]+)\]\((eda://c/([a-z0-9]{6,16}))\)")
MCP_RESOURCE_LINK_RE = re.compile(
    r"^\[([^\]\n]+)\]\((mcp-resource://([^/\s)]+)/([^\s)?]+)(?:\?[^\s)]*)?)\)$"
)
MCP_RESOURCE_URI_RE = re.compile(r"\bmcp-resource://([^/\s)]+)/([^\s)?]+)(?:\?[^\s)]*)?")
AT_MENTION_URI_RE = re.compile(r"@[^\s:]+:(eda://c/([a-z0-9]{6,16}))\b")
BARE_URI_RE = re.compile(r"\beda://c/([a-z0-9]{6,16})\b")
CONTEXT_ID_RE = re.compile(r"^[a-z0-9]{6,16}$")
_FALSE_ENV_VALUES = frozenset({"0", "false", "no", "off"})

MAX_MEMORY_CONTEXTS = 64
MAX_SELECTION_ITEMS = 50
RING_KEEP = 200
RING_PRUNE_THRESHOLD = 220

_VERSION_YEAR_UPDATE_RE = re.compile(
    r"(?:ADS[\s_-]*)?(20\d{2})(?:[\s_.-]*(?:Update|U)[\s_.-]*(\d+(?:[._]\d+)*))?",
    re.IGNORECASE,
)
_DOTTED_VERSION_RE = re.compile(r"\b(20\d{2}\.\d+(?:\.\d+)*)\b")


def _utc_now_z() -> str:
    return _datetime.datetime.now(_datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _safe_attr(value: Any, name: str, default: Any = None) -> Any:
    try:
        result = getattr(value, name, default)
        return result() if callable(result) else result
    except Exception:
        return default


def _bounded_text(value: Any, limit: int = 240) -> str:
    if value is None:
        return ""
    try:
        text = str(value)
    except Exception:
        return ""
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def _enum_name(value: Any) -> str:
    name = _safe_attr(value, "name")
    return _bounded_text(name or value)


def contexts_dir(*, ensure: bool = True) -> Path:
    """Return ``<ads_data_dir>/contexts`` honoring ``ADS_AGENT_DATA_DIR`` / ``ADS_AGENT_HOME``."""
    explicit_data = os.environ.get("ADS_AGENT_DATA_DIR", "").strip()
    if explicit_data:
        root = Path(explicit_data).expanduser().resolve()
    else:
        explicit_home = os.environ.get("ADS_AGENT_HOME", "").strip()
        root = (
            Path(explicit_home).expanduser().resolve()
            if explicit_home
            else (Path.home() / ".ads-agent")
        )
    path = root / "contexts"
    if ensure:
        path.mkdir(parents=True, exist_ok=True)
    return path


def mint_context_id() -> str:
    """Mint a 6-character lowercase hex context reference id."""
    return secrets.token_hex(3)


def format_copy_link(
    context_id: str,
    label: str,
    *,
    fmt: str | None = None,
    server_name: str | None = None,
) -> str:
    """Format a captured context link for clipboard copy across native Agent clients.

    - ``mcp-resource`` (default): ``[label](mcp-resource://<server>/eda%3A%2F%2Fc%2F<id>)``
    - ``eda``: ``[label](eda://c/<id>)``
    - ``at``: ``@<server>:eda://c/<id>``
    """
    cid = str(context_id or "").strip().lower()
    if not CONTEXT_ID_RE.fullmatch(cid):
        raise ValueError(f"invalid context id: {context_id!r}")
    clean_label = (
        str(label or "ADS").replace("]", ")").replace("\r", " ").replace("\n", " ").strip()
    )
    eff_fmt = (
        (fmt or os.environ.get("EDA_COPY_LINK_FORMAT") or DEFAULT_COPY_LINK_FORMAT).strip().lower()
    )
    if eff_fmt not in VALID_COPY_LINK_FORMATS:
        eff_fmt = DEFAULT_COPY_LINK_FORMAT
    eff_server = (
        server_name or os.environ.get("EDA_MCP_SERVER_NAME") or DEFAULT_MCP_SERVER_NAME
    ).strip() or DEFAULT_MCP_SERVER_NAME
    uri = f"{CONTEXT_URI_PREFIX}{cid}"
    if eff_fmt == "eda":
        return f"[{clean_label}]({uri})"
    if eff_fmt == "at":
        return f"@{eff_server}:{uri}"
    encoded_server = urllib.parse.quote(eff_server, safe="")
    encoded_uri = urllib.parse.quote(uri, safe="")
    return f"[{clean_label}](mcp-resource://{encoded_server}/{encoded_uri})"


def copy_html_enabled() -> bool:
    """Return True unless ``EDA_COPY_HTML`` explicitly opts out of companion HTML."""
    return os.environ.get("EDA_COPY_HTML", "").strip().lower() not in _FALSE_ENV_VALUES


def build_copy_html(copy_text: str, *, server_name: str | None = None) -> str | None:
    """Build a fallback-preserving Codex ``resourceMention`` HTML span for a copied link."""
    if not copy_html_enabled():
        return None
    raw = str(copy_text or "").strip()
    if not raw:
        return None
    eff_server = (
        server_name or os.environ.get("EDA_MCP_SERVER_NAME") or DEFAULT_MCP_SERVER_NAME
    ).strip() or DEFAULT_MCP_SERVER_NAME
    title = ""
    server = eff_server
    resource_uri = ""
    mcp_match = MCP_RESOURCE_LINK_RE.fullmatch(raw)
    if mcp_match is not None:
        title = mcp_match.group(1).strip()
        server = urllib.parse.unquote(mcp_match.group(3)).strip() or eff_server
        resource_uri = urllib.parse.unquote(mcp_match.group(4)).strip()
    else:
        eda_match = MARKDOWN_LINK_RE.fullmatch(raw)
        if eda_match is None:
            return None
        title = eda_match.group(1).strip()
        resource_uri = eda_match.group(2).strip()
    if not (title and server and resource_uri.startswith("eda://")):
        return None
    return (
        "<span"
        f' resource-mention-resource-uri="{_html.escape(resource_uri, quote=True)}"'
        f' resource-mention-server="{_html.escape(server, quote=True)}"'
        f' resource-mention-title="{_html.escape(title, quote=True)}"'
        ">"
        f"{_html.escape(raw, quote=False)}"
        "</span>"
    )


def extract_context_id(value: str) -> str:
    """Extract a validated context id from a raw id, URI, @mention, or Markdown link."""
    text = str(value or "").strip()
    if not text:
        raise ValueError("context reference id is required")
    mcp_match = MCP_RESOURCE_URI_RE.search(text)
    if mcp_match is not None:
        inner = urllib.parse.unquote(mcp_match.group(2)).strip()
        if inner.startswith(CONTEXT_URI_PREFIX):
            cid = inner[len(CONTEXT_URI_PREFIX) :].strip().lower()
            if CONTEXT_ID_RE.fullmatch(cid):
                return cid
    at_match = AT_MENTION_URI_RE.search(text)
    if at_match is not None:
        return at_match.group(2)
    md_match = MARKDOWN_LINK_RE.search(text)
    if md_match is not None:
        return md_match.group(3)
    uri_match = BARE_URI_RE.search(text)
    if uri_match is not None:
        return uri_match.group(1)
    if CONTEXT_ID_RE.fullmatch(text):
        return text
    raise ValueError(f"invalid context reference: {text!r}")


def parse_ads_version(raw: str | None = None) -> str:
    """Extract a concise ADS version string (e.g. ``2026.20`` or ``2027``) from an env/path string."""
    candidates = [
        raw,
        os.environ.get("ADS_AGENT_VERSION"),
        os.environ.get("HPEESOF_DIR"),
        os.environ.get("ADS_ROOT"),
    ]
    for candidate in candidates:
        text = str(candidate or "").strip()
        if not text:
            continue
        dotted = _DOTTED_VERSION_RE.search(text)
        if dotted is not None:
            return dotted.group(1)
        tail = Path(text).name if ("/" in text or "\\" in text) else text
        match = _VERSION_YEAR_UPDATE_RE.search(tail)
        if match is not None:
            year = match.group(1)
            update = match.group(2)
            if update:
                return f"{year}.{update.replace('_', '.')}"
            return year
    return ""


def _bounded_collection(
    values: Any, limit: int = MAX_SELECTION_ITEMS
) -> tuple[list[Any], int, bool, bool]:
    """Return ``(limited_items, observed_count, truncated, count_is_exact)``."""
    if values is None:
        return [], 0, False, True
    try:
        total = len(values)
    except Exception:
        try:
            observed = list(islice(iter(values), limit + 1))
        except Exception:
            return [], 0, False, True
        truncated = len(observed) > limit
        return observed[:limit], len(observed), truncated, not truncated
    try:
        limited = list(values[:limit])
    except Exception:
        try:
            limited = list(islice(iter(values), limit))
        except Exception:
            limited = []
    return limited, total, total > limit, True


def _extract_bbox_uu(value: Any) -> list[float] | None:
    bbox = _safe_attr(value, "bbox")
    if bbox is None:
        return None
    try:
        ll = getattr(bbox, "lower_left", None)
        ur = getattr(bbox, "upper_right", None)
        if ll is not None and ur is not None:
            return [float(ll.x), float(ll.y), float(ur.x), float(ur.y)]
        x1 = _safe_attr(bbox, "x1")
        y1 = _safe_attr(bbox, "y1")
        x2 = _safe_attr(bbox, "x2")
        y2 = _safe_attr(bbox, "y2")
        if None not in (x1, y1, x2, y2):
            return [float(x1), float(y1), float(x2), float(y2)]
    except Exception:
        return None
    return None


def _extract_layer_name(value: Any) -> str | None:
    layer_id = _safe_attr(value, "layer_id")
    if layer_id is not None:
        for attr in ("layer_name", "name"):
            found = _safe_attr(layer_id, attr)
            if found not in (None, ""):
                return _bounded_text(found, 120)
    for attr in ("layer_name", "layer"):
        found = _safe_attr(value, attr)
        if found not in (None, ""):
            return _bounded_text(found, 120)
    if layer_id is not None:
        return _bounded_text(layer_id, 120)
    return None


def _extract_net_name(value: Any) -> str | None:
    net = _safe_attr(value, "net")
    if net is not None:
        net_name = _safe_attr(net, "name")
        if net_name not in (None, ""):
            return _bounded_text(net_name, 160)
    found = _safe_attr(value, "net_name")
    if found not in (None, ""):
        return _bounded_text(found, 160)
    return None


def _selection_item(value: Any, index: int = 0) -> dict[str, Any]:
    raw_name = (
        _safe_attr(value, "name")
        or _safe_attr(value, "title")
        or _safe_attr(value, "expression")
        or _safe_attr(value, "text")
        or _safe_attr(value, "unique_id")
        or _safe_attr(value, "id")
        or f"obj_{index + 1}"
    )
    name = _bounded_text(raw_name, 160)
    component = _bounded_text(_safe_attr(value, "master_lcv_name"), 160)
    type_name = type(value).__name__
    if component or "instance" in type_name.lower():
        kind = "instance"
    elif type_name == "SimpleNamespace":
        kind = "object"
    else:
        kind = type_name.lower()

    item: dict[str, Any] = {"name": name, "kind": kind}
    if component:
        item["component"] = component
    layer = _extract_layer_name(value)
    if layer:
        item["layer"] = layer
    net = _extract_net_name(value)
    if net:
        item["net"] = net
    bbox = _extract_bbox_uu(value)
    if bbox is not None:
        item["bbox_uu"] = bbox
    return item


def _union_bbox(items: list[dict[str, Any]]) -> list[float] | None:
    boxes = [
        item.get("bbox_uu")
        for item in items
        if isinstance(item.get("bbox_uu"), list) and len(item["bbox_uu"]) == 4
    ]
    if not boxes:
        return None
    return [
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    ]


def _selection_summary(values: Any) -> dict[str, Any]:
    limited, count, truncated, count_is_exact = _bounded_collection(values)
    items = [_selection_item(item, index=idx) for idx, item in enumerate(limited)]
    return {
        "count": count,
        "count_is_exact": count_is_exact,
        "items": items,
        "bbox_uu": _union_bbox(items),
        "truncated": truncated,
    }


def format_selection_summary(
    selection: list[dict[str, Any]], *, total_count: int | None = None
) -> str:
    """Format up to 3 comma-separated names, or ``<first>,<second> +<N-2>`` for >3 objects."""
    count = total_count if total_count is not None else len(selection)
    if count <= 0 or not selection:
        return ""
    names = [
        str(item.get("name") or item.get("id") or item.get("kind") or "").strip()
        for item in selection[:3]
    ]
    names = [n for n in names if n]
    if not names:
        return f"{count} items"
    if count <= 3:
        return ",".join(names[:count])
    if len(names) >= 2:
        return f"{names[0]},{names[1]} +{count - 2}"
    return f"{count} items"


def format_context_label_and_markdown(
    *,
    eda_prefix: str,
    design_or_cell: str,
    ref_id: str,
    selection_summary: str = "",
    host_tag: str | None = None,
) -> tuple[str, str]:
    """Return ``(label, markdown)`` matching the frozen ``eda.context-ref/v1`` wire contract."""
    host = (
        host_tag.strip()
        if isinstance(host_tag, str)
        else os.environ.get("ADS_AGENT_HOST_TAG", "").strip()
    )
    prefix = f"{eda_prefix}@{host}" if host else eda_prefix
    parts = [prefix, design_or_cell or "workspace"]
    if selection_summary:
        parts.append(selection_summary)
    label = " · ".join(parts)
    markdown = f"[{label}]({CONTEXT_URI_PREFIX}{ref_id})"
    return label, markdown


def compute_cellview_fingerprint(design: Any) -> str:
    """Compute a deterministic content SHA-256 fingerprint for a live ADS design."""
    identity, _ = _design_identity(design)
    inst_records = []
    try:
        instances = _safe_attr(design, "instances")
        if instances is not None:
            values = instances.values() if hasattr(instances, "values") else instances
            for inst in islice(iter(values), 500):
                params = {}
                try:
                    raw_params = getattr(inst, "parameters", None)
                    if raw_params is not None:
                        pitems = raw_params.items() if hasattr(raw_params, "items") else []
                        for k, v in islice(iter(pitems), 40):
                            params[str(k)] = _bounded_text(_safe_attr(v, "value"), 120)
                except Exception:
                    pass
                inst_records.append(
                    {
                        "name": _bounded_text(_safe_attr(inst, "name"), 120),
                        "master": _bounded_text(_safe_attr(inst, "master_lcv_name"), 160),
                        "bbox": _extract_bbox_uu(inst),
                        "params": params,
                    }
                )
    except Exception:
        pass
    inst_records.sort(key=lambda r: (r["name"], r["master"]))

    shape_records = []
    try:
        shapes = _safe_attr(design, "shapes")
        if shapes is not None:
            for shape in islice(iter(shapes), 1000):
                shape_records.append(
                    {
                        "type": type(shape).__name__,
                        "layer": _extract_layer_name(shape),
                        "net": _extract_net_name(shape),
                        "bbox": _extract_bbox_uu(shape),
                    }
                )
    except Exception:
        pass
    shape_records.sort(key=lambda r: (str(r["type"]), str(r["layer"]), str(r["bbox"])))

    net_names = []
    try:
        nets = _safe_attr(design, "nets")
        if nets is not None:
            values = nets.values() if hasattr(nets, "values") else nets
            for net in islice(iter(values), 500):
                net_names.append(_bounded_text(_safe_attr(net, "name"), 120))
    except Exception:
        pass
    net_names.sort()

    material = {
        "identity": identity,
        "instances": inst_records,
        "shapes": shape_records,
        "nets": net_names,
    }
    encoded = json.dumps(material, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _design_identity(design: Any) -> tuple[dict[str, str], str]:
    lib_name = _bounded_text(_safe_attr(design, "lib_name"))
    cell_name = _bounded_text(_safe_attr(design, "cell_name"))
    view_name = _bounded_text(_safe_attr(design, "view_name"))
    if not all((lib_name, cell_name, view_name)):
        lcv = _safe_attr(design, "lcv_name")
        lib_name = lib_name or _bounded_text(_safe_attr(lcv, "lib_name"))
        cell_name = cell_name or _bounded_text(_safe_attr(lcv, "cell_name"))
        view_name = view_name or _bounded_text(_safe_attr(lcv, "view_name"))
    identity: dict[str, str] = {
        "library": lib_name,
        "cell": cell_name,
        "view": view_name,
    }
    try:
        from keysight.ads import de

        if de.workspace_is_open():
            identity["workspace_path"] = str(Path(de.active_workspace().path).resolve())
    except (ImportError, AttributeError):
        pass
    display_name = ":".join(part for part in (lib_name, cell_name, view_name) if part)
    if not display_name:
        display_name = _bounded_text(_safe_attr(design, "name") or "design")
    return identity, display_name


def _short_design_label(identity: dict[str, str], display_name: str) -> str:
    cell = identity.get("cell", "").strip()
    view = identity.get("view", "").strip()
    if cell:
        if view and view.lower() != "schematic":
            return f"{cell}:{view}"
        return cell
    return display_name or "design"


def _editor_from_view(view_name: str) -> str:
    lower = (view_name or "").strip().lower()
    if lower in {"schematic", "layout", "symbol"}:
        return lower
    if "layout" in lower:
        return "layout"
    if "symbol" in lower:
        return "symbol"
    return "schematic"


def _workspace_item_record(item: Any) -> dict[str, Any]:
    flags = {
        name: bool(_safe_attr(item, name, False))
        for name in ("is_workspace", "is_folder", "is_library", "is_cell", "is_view")
    }
    item_type = _enum_name(_safe_attr(item, "item_type"))
    lib_name = _bounded_text(_safe_attr(item, "lib_name"))
    cell_name = _bounded_text(_safe_attr(item, "cell_name"))
    view_name = _bounded_text(_safe_attr(item, "view_name"))
    full_path = _bounded_text(
        _safe_attr(item, "full_path_name")
        or _safe_attr(item, "path")
        or _safe_attr(item, "file_name"),
        1024,
    )
    name = _bounded_text(_safe_attr(item, "name"))

    if flags["is_workspace"]:
        kind = "workspace"
    elif flags["is_folder"]:
        kind = "folder"
    elif flags["is_library"]:
        kind = "library"
    elif flags["is_cell"]:
        kind = "cell"
    elif flags["is_view"]:
        kind = "cellview"
    elif item_type.upper() == "DDS" or full_path.lower().endswith(".dds"):
        kind = "dds-file-ref"
    elif item_type.upper() in ("DS", "DATASET") or full_path.lower().endswith(".ds"):
        kind = "dataset-ref"
    else:
        kind = "file-ref"

    display_name = ":".join(part for part in (lib_name, cell_name, view_name) if part)
    short_name = (
        cell_name
        if (cell_name and (not view_name or view_name.lower() == "schematic"))
        else (f"{cell_name}:{view_name}" if cell_name and view_name else "")
    )
    if not short_name:
        short_name = name or (Path(full_path).name if full_path else display_name or kind)

    record: dict[str, Any] = {"name": short_name, "kind": kind}
    if display_name:
        record["cellview"] = display_name
    if lib_name:
        record["library"] = lib_name
    if cell_name:
        record["cell"] = cell_name
    if view_name:
        record["view"] = view_name
    if full_path:
        record["path"] = full_path
    if item_type:
        record["item_type"] = item_type
    return record


def _dds_path(dds_file: Any) -> str:
    data_path = _safe_attr(dds_file, "data_path")
    name = _bounded_text(_safe_attr(dds_file, "name"))
    if data_path:
        try:
            path = Path(str(data_path))
            if path.suffix.lower() == ".dds":
                return str(path)
            file_name = name if name.lower().endswith(".dds") else name + ".dds"
            return str(path.parent / file_name) if file_name else str(path)
        except Exception:
            return _bounded_text(data_path, 1024)
    return name


def _dds_page(window: Any) -> str:
    page = _safe_attr(window, "current_page")
    if page is None:
        return ""
    return _bounded_text(_safe_attr(page, "name") or _safe_attr(page, "title") or page)


def _stat_info(target_path: str | Path | None) -> tuple[int, int]:
    if target_path:
        with suppress(OSError, ValueError):
            st = Path(str(target_path)).stat()
            return int(st.st_mtime_ns), int(st.st_size)
    return time.time_ns(), 0


def _stat_revision(target_path: str | Path | None) -> dict[str, Any]:
    mtime_ns, size = _stat_info(target_path)
    return {
        "kind": "stat_revision",
        "value": f"mtime:{mtime_ns}:size:{size}",
        "stat_mtime_ns": mtime_ns,
    }


def persist_context_ref(record: dict[str, Any], directory: Path | None = None) -> Path:
    """Atomically persist one ``eda.context-ref/v1`` JSON file with lazy 200-entry ring retention."""
    ref_id = str(record.get("id") or "").strip()
    if not CONTEXT_ID_RE.fullmatch(ref_id):
        raise ValueError(f"invalid context ref id: {ref_id!r}")
    root = Path(directory) if directory is not None else contexts_dir(ensure=True)
    root.mkdir(parents=True, exist_ok=True)
    final_path = root / f"{ref_id}.json"
    tmp_path = root / f"{ref_id}.json.tmp.{os.getpid()}"
    payload = json.dumps(record, ensure_ascii=False, indent=2) + "\n"
    try:
        with tmp_path.open("w", encoding="utf-8", newline="\n") as stream:
            stream.write(payload)
        if os.name != "nt":
            with suppress(OSError):
                os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, final_path)
    finally:
        if tmp_path.exists():
            with suppress(OSError):
                tmp_path.unlink()
    _lazy_prune_contexts(root)
    return final_path


def _lazy_prune_contexts(root: Path) -> None:
    files = list(root.glob("*.json"))
    if len(files) <= RING_PRUNE_THRESHOLD:
        return
    scored: list[tuple[int, str, Path]] = []
    for path in files:
        try:
            mtime_ns = path.stat().st_mtime_ns
        except OSError:
            continue
        scored.append((mtime_ns, path.name, path))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    for _, _, stale in scored[RING_KEEP:]:
        with suppress(OSError):
            stale.unlink()


def read_context_ref(ref_id: str, directory: Path | None = None) -> dict[str, Any] | None:
    """Read one persisted ``eda.context-ref/v1`` JSON file directly from disk."""
    try:
        clean_id = extract_context_id(ref_id)
    except ValueError:
        return None
    root = Path(directory) if directory is not None else contexts_dir(ensure=False)
    path = root / f"{clean_id}.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _context_summary(record: dict[str, Any]) -> dict[str, Any]:
    selection = record.get("selection")
    return {
        "id": record.get("id"),
        "uri": record.get("uri"),
        "label": record.get("label"),
        "markdown": record.get("markdown"),
        "eda": record.get("eda"),
        "eda_version": record.get("eda_version"),
        "hostname": record.get("hostname"),
        "captured_at": record.get("captured_at"),
        "scope": record.get("scope"),
        "workspace_or_project": record.get("workspace_or_project"),
        "design_or_cellview": record.get("design_or_cellview"),
        "editor": record.get("editor"),
        "selection_count": len(selection) if isinstance(selection, list) else 0,
        "session": record.get("session"),
    }


def list_context_refs(*, limit: int = 20, directory: Path | None = None) -> dict[str, Any]:
    """List persisted ``eda.context-ref/v1`` summaries newest-first without touching live ADS."""
    bounded_limit = max(1, min(RING_KEEP, int(limit)))
    root = Path(directory) if directory is not None else contexts_dir(ensure=False)
    if not root.is_dir():
        return {"contexts": [], "latest_id": None}
    records: list[tuple[str, int, dict[str, Any]]] = []
    for path in root.glob("*.json"):
        try:
            mtime_ns = path.stat().st_mtime_ns
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or data.get("schema") != CONTEXT_REF_SCHEMA:
            continue
        records.append((str(data.get("captured_at") or ""), mtime_ns, data))
    records.sort(key=lambda item: (item[0], item[1]), reverse=True)
    summaries = [_context_summary(item[2]) for item in records[:bounded_limit]]
    latest_id = str(summaries[0]["id"]) if summaries and summaries[0].get("id") else None
    return {"contexts": summaries, "latest_id": latest_id}


def get_context_refs(ids: list[str], directory: Path | None = None) -> dict[str, Any]:
    """Resolve one or more persisted ``eda.context-ref/v1`` records directly from disk."""
    found: dict[str, dict[str, Any]] = {}
    missing: list[str] = []
    for raw in ids:
        try:
            ref_id = extract_context_id(str(raw))
        except ValueError:
            missing.append(str(raw))
            continue
        record = read_context_ref(ref_id, directory=directory)
        if record is None:
            if ref_id not in missing:
                missing.append(ref_id)
        else:
            found[ref_id] = record
    return {"contexts": found, "missing": missing}


class ContextRegistry:
    """Captures live ADS DE/DDS state into persisted ``eda.context-ref/v1`` records."""

    def __init__(
        self,
        profile: str,
        slot: str = "",
        instance_id: str = "",
        limit: int = MAX_MEMORY_CONTEXTS,
        *,
        port: int | None = None,
        eda_version: str | None = None,
        hostname: str | None = None,
        host_tag: str | None = None,
        contexts_directory: Path | None = None,
    ) -> None:
        self.profile = _bounded_text(profile) or "de"
        self.slot = _bounded_text(slot or os.environ.get("ADS_AGENT_SLOT") or "default")
        self.instance_id = _bounded_text(
            instance_id
            or os.environ.get("ADS_AGENT_INSTANCE_ID")
            or os.environ.get("HPEESOF_DIR")
            or os.environ.get("ADS_ROOT", ""),
            1024,
        )
        self.port: int | None = port
        self.eda_version = parse_ads_version(eda_version)
        self.hostname = hostname or socket.gethostname()
        self.host_tag = host_tag
        self.contexts_directory = Path(contexts_directory) if contexts_directory else None
        self.session_id = os.environ.get("ADS_AGENT_MANAGED_SESSION_ID") or f"ads-{os.getpid()}"
        self.limit = max(1, int(limit))
        self._records: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._lock = threading.RLock()
        self._ui_status: dict[str, Any] = {"state": "not-configured", "profile": self.profile}

    def set_port(self, port: int | None) -> None:
        with self._lock:
            self.port = port

    def set_ui_status(self, status: dict[str, Any]) -> None:
        with self._lock:
            self._ui_status = copy.deepcopy(status or {})
            self._ui_status.setdefault("profile", self.profile)

    def capabilities(self) -> dict[str, Any]:
        with self._lock:
            return {
                "schema": CONTEXT_REF_SCHEMA,
                "profile": self.profile,
                "slot": self.slot,
                "max_contexts": RING_KEEP,
                "max_selection_items": MAX_SELECTION_ITEMS,
                "context_count": len(self._records),
                "ui": copy.deepcopy(self._ui_status),
            }

    def _session_dict(self) -> dict[str, Any]:
        return {
            "pid": os.getpid(),
            "port": self.port,
            "display": os.environ.get("DISPLAY") or None,
            "session_id": self.session_id,
        }

    def _mint_unique_id(self, root: Path) -> str:
        for _ in range(16):
            candidate = mint_context_id()
            if candidate not in self._records and not (root / f"{candidate}.json").exists():
                return candidate
        return secrets.token_hex(4)

    def _persist_and_store(
        self,
        *,
        eda_prefix: str,
        design_label: str,
        scope: str,
        workspace_or_project: str,
        design_or_cellview: str,
        editor: str,
        selection: list[dict[str, Any]],
        selection_total: int | None,
        bbox_uu: list[float] | None,
        revision: dict[str, Any],
        branch_items: list[str] | None = None,
    ) -> dict[str, Any]:
        root = (
            self.contexts_directory
            if self.contexts_directory is not None
            else contexts_dir(ensure=True)
        )
        with self._lock:
            ref_id = self._mint_unique_id(root)
            sel_summary = format_selection_summary(selection, total_count=selection_total)
            label, markdown = format_context_label_and_markdown(
                eda_prefix=eda_prefix,
                design_or_cell=design_label,
                ref_id=ref_id,
                selection_summary=sel_summary,
                host_tag=self.host_tag,
            )
            record: dict[str, Any] = {
                "schema": CONTEXT_REF_SCHEMA,
                "id": ref_id,
                "uri": f"{CONTEXT_URI_PREFIX}{ref_id}",
                "label": label,
                "markdown": markdown,
                "eda": "ads",
                "eda_version": self.eda_version or parse_ads_version(),
                "hostname": self.hostname,
                "captured_at": _utc_now_z(),
                "scope": scope,
                "workspace_or_project": workspace_or_project,
                "design_or_cellview": design_or_cellview,
                "editor": editor,
                "session": self._session_dict(),
                "selection": copy.deepcopy(selection),
                "branch_items": list(branch_items or []),
                "bbox_uu": copy.deepcopy(bbox_uu),
                "revision": copy.deepcopy(revision),
            }
            persist_context_ref(record, directory=root)
            self._records[ref_id] = copy.deepcopy(record)
            self._records.move_to_end(ref_id)
            while len(self._records) > self.limit:
                self._records.popitem(last=False)
            return copy.deepcopy(record)

    def capture_workspace(self, workspace: str | Path) -> dict[str, Any]:
        path = str(Path(workspace).expanduser().resolve())
        ws_name = Path(path).name or path
        return self._persist_and_store(
            eda_prefix="ADS",
            design_label=ws_name,
            scope="workspace",
            workspace_or_project=path,
            design_or_cellview=ws_name,
            editor="workspace",
            selection=[],
            selection_total=0,
            bbox_uu=None,
            revision=_stat_revision(path),
        )

    def capture_design(
        self, design: Any, window: Any = None, surface: str = "design-window"
    ) -> dict[str, Any]:
        del window, surface
        if design is None:
            raise ValueError("a live design is required")
        identity, display_name = _design_identity(design)
        workspace_path = identity.get("workspace_path", "")
        sel_summary = _selection_summary(_safe_attr(design, "selected_objects", ()))
        items = sel_summary["items"]
        total = int(sel_summary["count"])
        scope = "selection" if total > 0 else "design"
        editor = _editor_from_view(identity.get("view", ""))
        fingerprint = compute_cellview_fingerprint(design)
        mtime_ns, _ = _stat_info(workspace_path or None)
        revision = {
            "kind": "cellview_fingerprint",
            "value": fingerprint,
            "stat_mtime_ns": mtime_ns,
        }
        return self._persist_and_store(
            eda_prefix="ADS",
            design_label=_short_design_label(identity, display_name),
            scope=scope,
            workspace_or_project=workspace_path,
            design_or_cellview=display_name,
            editor=editor,
            selection=items,
            selection_total=total,
            bbox_uu=sel_summary["bbox_uu"],
            revision=revision,
        )

    def capture_workspace_items(self, items: Any, workspace_path: str = "") -> dict[str, Any]:
        limited_items, total, _truncated, _exact = _bounded_collection(items)
        if not limited_items:
            raise ValueError("at least one selected workspace item is required")
        records = [_workspace_item_record(item) for item in limited_items]
        ws_text = _bounded_text(workspace_path, 1024)
        ws_name = Path(ws_text).name if ws_text else "workspace"
        if total == 1:
            first = records[0]
            design_or_cv = first.get("cellview") or first.get("path") or first["name"]
            design_label = first["name"] if first["kind"] == "cellview" else ws_name
            stat_target = first.get("path") or ws_text or None
        else:
            design_or_cv = ws_name
            design_label = ws_name
            stat_target = ws_text or None
        return self._persist_and_store(
            eda_prefix="ADS",
            design_label=design_label,
            scope="selection",
            workspace_or_project=ws_text,
            design_or_cellview=design_or_cv,
            editor="workspace",
            selection=records,
            selection_total=total,
            bbox_uu=None,
            revision=_stat_revision(stat_target),
        )

    def capture_dds(self, dds_file: Any, window: Any = None) -> dict[str, Any]:
        if dds_file is None:
            raise ValueError("a live DDS file is required")
        path = _dds_path(dds_file)
        page = _dds_page(window)
        file_name = (
            Path(path).name if path else _bounded_text(_safe_attr(dds_file, "name") or "DDS")
        )
        design_label = f"{file_name}#{page}" if page else file_name
        design_or_cv = f"{path}#{page}" if (path and page) else (path or design_label)
        workspace_or_project = str(Path(path).parent) if path else ""
        sel_summary = _selection_summary(_safe_attr(dds_file, "selected_objects", ()))
        return self._persist_and_store(
            eda_prefix="DDS",
            design_label=design_label,
            scope="dds",
            workspace_or_project=workspace_or_project,
            design_or_cellview=design_or_cv,
            editor="dds",
            selection=sel_summary["items"],
            selection_total=int(sel_summary["count"]),
            bbox_uu=sel_summary["bbox_uu"],
            revision=_stat_revision(path or None),
        )

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            return [copy.deepcopy(record) for record in reversed(self._records.values())]

    def summary(self) -> dict[str, Any]:
        with self._lock:
            latest = next(reversed(self._records.values()), None) if self._records else None
            return {
                "count": len(self._records),
                "max_contexts": self.limit,
                "latest": copy.deepcopy(latest) if latest is not None else None,
            }

    def get(self, value: str) -> dict[str, Any]:
        ref_id = extract_context_id(value)
        with self._lock:
            record = self._records.get(ref_id)
            if record is not None:
                self._records.move_to_end(ref_id)
                return copy.deepcopy(record)
        disk = read_context_ref(ref_id, directory=self.contexts_directory)
        if disk is None:
            raise KeyError(f"unknown context: {ref_id}")
        return disk

    def stop(self) -> None:
        with self._lock:
            self._records.clear()
            self._ui_status = {"state": "stopped", "profile": self.profile}
