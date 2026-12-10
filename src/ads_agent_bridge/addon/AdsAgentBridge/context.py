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
_UNSAVED_DDS_NAME_RE = re.compile(r"^untitled(?:\s*\d+)?(?:\.dds)?$", re.IGNORECASE)

FP_MAX_INSTANCES = 250
FP_MAX_PARAMS_PER_INSTANCE = 16
FP_MAX_TOTAL_PARAMS = 1500
FP_MAX_SHAPES = 500
FP_MAX_NETS = 500
FP_MAX_PINS = 200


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


def _format_lcv_name(lcv: Any) -> str:
    if lcv is None:
        return ""
    if isinstance(lcv, str):
        return _bounded_text(lcv, 160)
    design_name = _safe_attr(lcv, "design_name")
    if isinstance(design_name, str) and design_name.strip():
        return _bounded_text(design_name.strip(), 160)
    lib = _safe_attr(lcv, "library_name") or _safe_attr(lcv, "lib_name")
    cell = _safe_attr(lcv, "cell_name")
    view = _safe_attr(lcv, "view_name")
    parts = [str(p).strip() for p in (lib, cell, view) if isinstance(p, str) and p.strip()]
    if parts:
        return _bounded_text(":".join(parts), 160)
    return _bounded_text(lcv, 160)


class _LayerResolver:
    """Resolve ADS ``LayerId`` objects to ``layer:purpose`` names with per-capture caching."""

    def __init__(self, design: Any = None) -> None:
        self._design = design
        self._cache: dict[tuple[int | None, int | None], str | None] = {}
        self._lpp_db: Any = None
        self._lpp_db_loaded = False
        self._tech: Any = None
        self._tech_loaded = False

    def _get_lpp_db(self) -> Any:
        if self._lpp_db_loaded:
            return self._lpp_db
        self._lpp_db_loaded = True
        if self._design is None:
            return None
        direct = _safe_attr(self._design, "lpp_db")
        if direct is not None:
            self._lpp_db = direct
            return self._lpp_db
        library = _safe_attr(self._design, "library")
        if library is None:
            return None
        lib_lpp = _safe_attr(library, "lpp_db")
        if lib_lpp is not None:
            self._lpp_db = lib_lpp
            return self._lpp_db
        lpp_cls = None
        with suppress(Exception):
            from keysight.ads.de.experimental._lpp import LppDb

            lpp_cls = LppDb
        if lpp_cls is None:
            with suppress(Exception):
                from keysight.ads.de import experimental as _de_exp

                lpp_cls = getattr(_de_exp, "LppDb", None)
        if callable(lpp_cls):
            with suppress(Exception):
                self._lpp_db = lpp_cls(library)
        return self._lpp_db

    def _get_tech(self) -> Any:
        if self._tech_loaded:
            return self._tech
        self._tech_loaded = True
        if self._design is None:
            return None
        library = _safe_attr(self._design, "library")
        if library is not None:
            self._tech = _safe_attr(library, "tech")
        return self._tech

    def resolve(self, layer_id: Any) -> str | None:
        if layer_id is None:
            return None
        if isinstance(layer_id, str):
            text = layer_id.strip()
            return _bounded_text(text, 120) if text else None
        for attr in ("layer_purpose", "layer_name", "name"):
            found = _safe_attr(layer_id, attr)
            if isinstance(found, str) and found.strip():
                return _bounded_text(found.strip(), 120)

        raw_layer = _safe_attr(layer_id, "layer")
        if raw_layer is None:
            raw_layer = _safe_attr(layer_id, "layer_number")
        raw_purpose = _safe_attr(layer_id, "purpose")
        if raw_purpose is None:
            raw_purpose = _safe_attr(layer_id, "purpose_number")
        layer_num = (
            raw_layer if isinstance(raw_layer, int) and not isinstance(raw_layer, bool) else None
        )
        purpose_num = (
            raw_purpose
            if isinstance(raw_purpose, int) and not isinstance(raw_purpose, bool)
            else None
        )
        cache_key = (layer_num, purpose_num)
        if layer_num is not None and cache_key in self._cache:
            return self._cache[cache_key]

        resolved: str | None = None
        lpp_db = self._get_lpp_db()
        if lpp_db is not None:
            finder = getattr(lpp_db, "find_item_by_layer_id", None)
            if callable(finder):
                with suppress(Exception):
                    item = finder(layer_id)
                    if item is not None:
                        lp = _safe_attr(item, "layer_purpose")
                        if isinstance(lp, str) and lp.strip():
                            resolved = _bounded_text(lp.strip(), 120)
                        else:
                            ln = _safe_attr(item, "layer_name")
                            pn = _safe_attr(item, "purpose_name")
                            if isinstance(ln, str) and ln.strip():
                                resolved = _bounded_text(
                                    f"{ln.strip()}:{pn.strip()}"
                                    if isinstance(pn, str) and pn.strip()
                                    else ln.strip(),
                                    120,
                                )

        if resolved is None and layer_num is not None:
            tech = self._get_tech()
            if tech is not None:
                ln_text = ""
                pn_text = ""
                find_layer = getattr(tech, "find_layer", None)
                if callable(find_layer):
                    with suppress(Exception):
                        layer_obj = find_layer(layer_num)
                        if layer_obj is not None:
                            ln_val = _safe_attr(layer_obj, "name")
                            if isinstance(ln_val, str) and ln_val.strip():
                                ln_text = ln_val.strip()
                if purpose_num is not None:
                    find_purpose = getattr(tech, "find_purpose", None)
                    if callable(find_purpose):
                        with suppress(Exception):
                            purpose_obj = find_purpose(purpose_num)
                            if purpose_obj is not None:
                                pn_val = _safe_attr(purpose_obj, "name")
                                if isinstance(pn_val, str) and pn_val.strip():
                                    pn_text = pn_val.strip()
                if ln_text:
                    resolved = _bounded_text(f"{ln_text}:{pn_text}" if pn_text else ln_text, 120)

        if resolved is None and layer_num is not None:
            resolved = f"{layer_num}:{purpose_num}" if purpose_num is not None else str(layer_num)

        if layer_num is not None:
            self._cache[cache_key] = resolved
        if resolved is not None:
            return resolved
        text = _bounded_text(layer_id, 120)
        return text or None


def _extract_bbox_uu(value: Any, *, _depth: int = 0) -> list[float] | None:
    bbox = _safe_attr(value, "bbox")
    if bbox is None:
        bbox = _safe_attr(value, "get_pinfig_bbox")
    if bbox is None:
        bbox = _safe_attr(value, "get_pinfig_bbox_with_artifact")
    if bbox is None:
        if _depth == 0:
            master = _safe_attr(value, "master_object")
            if master is not None and master is not value:
                return _extract_bbox_uu(master, _depth=1)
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
        left = _safe_attr(bbox, "left")
        bottom = _safe_attr(bbox, "bottom")
        right = _safe_attr(bbox, "right")
        top = _safe_attr(bbox, "top")
        if None not in (left, bottom, right, top):
            f_left, f_right = float(left), float(right)
            f_bottom, f_top = float(bottom), float(top)
            return [
                min(f_left, f_right),
                min(f_bottom, f_top),
                max(f_left, f_right),
                max(f_bottom, f_top),
            ]
    except Exception:
        return None
    return None


def _extract_layer_name(
    value: Any, layer_resolver: _LayerResolver | None = None, *, _depth: int = 0
) -> str | None:
    resolver = layer_resolver if layer_resolver is not None else _LayerResolver(None)
    layer_id = _safe_attr(value, "layer_id")
    if layer_id is None:
        layer_id = _safe_attr(value, "snap_layer_id")
    if layer_id is None:
        layer_id = _safe_attr(value, "get_snap_layer_id")
    resolved_from_id = resolver.resolve(layer_id) if layer_id is not None else None
    if resolved_from_id and not re.fullmatch(r"-?\d+(?::-?\d+)?", resolved_from_id):
        return resolved_from_id
    for attr in ("layer_name", "layer"):
        found = _safe_attr(value, attr)
        if isinstance(found, str) and found.strip():
            return _bounded_text(found.strip(), 120)
    if resolved_from_id:
        return resolved_from_id
    raw_layer = _safe_attr(value, "layer")
    if raw_layer not in (None, "") and not isinstance(raw_layer, bool):
        return _bounded_text(raw_layer, 120)
    if _depth == 0:
        master = _safe_attr(value, "master_object")
        if master is not None and master is not value:
            return _extract_layer_name(master, resolver, _depth=1)
    return None


def _extract_net_name(value: Any, *, _depth: int = 0) -> str | None:
    net = _safe_attr(value, "net")
    if net is not None:
        net_name = _safe_attr(net, "name")
        if net_name not in (None, ""):
            return _bounded_text(net_name, 160)
    found = _safe_attr(value, "net_name")
    if found not in (None, ""):
        return _bounded_text(found, 160)
    if _depth == 0:
        master = _safe_attr(value, "master_object")
        if master is not None and master is not value:
            return _extract_net_name(master, _depth=1)
    return None


def _selection_item(
    value: Any, index: int = 0, *, layer_resolver: _LayerResolver | None = None
) -> dict[str, Any]:
    type_name = type(value).__name__
    inst_pin_id = _bounded_text(_safe_attr(value, "inst_pin_id"), 160).strip()
    is_inst_pin = type_name == "InstPin" or (
        bool(inst_pin_id) and _safe_attr(value, "instance") is not None
    )
    if is_inst_pin:
        inst = _safe_attr(value, "instance")
        inst_name = _bounded_text(_safe_attr(inst, "name"), 120).strip() if inst is not None else ""
        comp = _format_lcv_name(_safe_attr(inst, "master_lcv_name")) if inst is not None else ""
        pin_name = inst_pin_id or inst_name or f"instpin_{index + 1}"
        item: dict[str, Any] = {"name": pin_name, "kind": "instpin"}
        if inst_name:
            item["instance"] = inst_name
        if comp:
            item["component"] = comp
        layer = _extract_layer_name(value, layer_resolver)
        if layer:
            item["layer"] = layer
        net = _extract_net_name(value)
        if net:
            item["net"] = net
        bbox = _extract_bbox_uu(value)
        if bbox is not None:
            item["bbox_uu"] = bbox
        return item

    term_name = _bounded_text(_safe_attr(value, "term_name"), 160).strip()
    text_val = (
        _bounded_text(_safe_attr(value, "text_string"), 160).strip()
        or _bounded_text(_safe_attr(value, "string"), 160).strip()
        or _bounded_text(_safe_attr(value, "text"), 160).strip()
    )
    uid = _safe_attr(value, "uid")
    uid_label = (
        f"{type_name.lower()}_{uid}"
        if uid is not None and not isinstance(uid, bool) and str(uid).strip()
        else ""
    )
    raw_name = (
        _safe_attr(value, "name")
        or term_name
        or _safe_attr(value, "title")
        or _safe_attr(value, "expression")
        or text_val
        or _safe_attr(value, "unique_id")
        or uid_label
        or _safe_attr(value, "id")
    )
    if not raw_name:
        master = _safe_attr(value, "master_object")
        if master is not None and master is not value:
            raw_name = (
                _safe_attr(master, "name")
                or _safe_attr(master, "text_string")
                or _safe_attr(master, "unique_id")
            )
    name = _bounded_text(raw_name or f"obj_{index + 1}", 160)
    component = _format_lcv_name(_safe_attr(value, "master_lcv_name"))
    if component or "instance" in type_name.lower():
        kind = "instance"
    elif type_name == "SimpleNamespace":
        kind = "object"
    else:
        kind = type_name.lower()

    item = {"name": name, "kind": kind}
    if component:
        item["component"] = component
    if term_name:
        item["term"] = term_name
    if uid is not None and not isinstance(uid, bool) and str(uid).strip():
        item["uid"] = uid
    layer = _extract_layer_name(value, layer_resolver)
    if layer:
        item["layer"] = layer
    net = _extract_net_name(value)
    if net:
        item["net"] = net
    bbox = _extract_bbox_uu(value)
    if bbox is not None:
        item["bbox_uu"] = bbox
    _attach_dds_selection_fields(value, type_name, item)
    return item


def _compact_dds_scalar(value: Any, max_len: int = 120) -> str:
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, int | float):
        return str(value)
    return _bounded_text(value, max_len).strip()


def _attach_dds_selection_fields(value: Any, type_name: str, item: dict[str, Any]) -> None:
    low = type_name.lower()
    # 1. TraceMarker / LineMarker
    indep_val = _safe_attr(value, "indep_value")
    dep_val = _safe_attr(value, "dep_value")
    dep_vals = _safe_attr(value, "dep_values")
    if indep_val is not None or dep_val is not None or dep_vals is not None or "marker" in low:
        iv = _compact_dds_scalar(indep_val)
        if iv:
            item["indep_value"] = iv
        dv = _compact_dds_scalar(dep_val)
        if dv:
            item["dep_value"] = dv
        elif isinstance(dep_vals, list | tuple):
            vals = [_compact_dds_scalar(v, 80) for v in dep_vals[:8]]
            vals = [v for v in vals if v]
            if vals:
                item["dep_values"] = vals
        for attr in ("marker_type", "mode", "index"):
            raw = _safe_attr(value, attr)
            if raw is not None and not isinstance(raw, bool):
                text = _compact_dds_scalar(raw, 60)
                if text:
                    item[attr] = text
        return

    # 2. Plot / RectPlot / SmithChart / PolarPlot / Listing
    traces_raw = _safe_attr(value, "traces")
    title_val = _compact_dds_scalar(_safe_attr(value, "title"), 160)
    if traces_raw is not None or any(
        tok in low for tok in ("plot", "smith", "polar", "listing", "stacked")
    ):
        if title_val:
            item["title"] = title_val
        if isinstance(traces_raw, list | tuple) or (
            traces_raw is not None
            and hasattr(traces_raw, "__iter__")
            and not isinstance(traces_raw, str | bytes)
        ):
            trace_summaries: list[dict[str, Any]] = []
            with suppress(Exception):
                for tr in list(traces_raw)[:12]:
                    tr_entry: dict[str, Any] = {}
                    tr_name = _compact_dds_scalar(_safe_attr(tr, "name"), 80)
                    tr_expr = _compact_dds_scalar(_safe_attr(tr, "expression"), 160)
                    if tr_name:
                        tr_entry["name"] = tr_name
                    if tr_expr:
                        tr_entry["expression"] = tr_expr
                    tr_markers = _safe_attr(tr, "markers")
                    if (
                        tr_markers is not None
                        and hasattr(tr_markers, "__iter__")
                        and not isinstance(tr_markers, str | bytes)
                    ):
                        m_list = []
                        with suppress(Exception):
                            for m in list(tr_markers)[:6]:
                                m_name = _compact_dds_scalar(_safe_attr(m, "name"), 40)
                                m_x = _compact_dds_scalar(_safe_attr(m, "indep_value"), 40)
                                m_y = _compact_dds_scalar(_safe_attr(m, "dep_value"), 40)
                                if m_name or m_x or m_y:
                                    m_list.append(
                                        {
                                            k: v
                                            for k, v in (
                                                ("name", m_name),
                                                ("indep_value", m_x),
                                                ("dep_value", m_y),
                                            )
                                            if v
                                        }
                                    )
                        if m_list:
                            tr_entry["markers"] = m_list
                    if tr_entry:
                        trace_summaries.append(tr_entry)
            if trace_summaries:
                item["traces"] = trace_summaries
        if _safe_attr(value, "is_deactivated") is True:
            item["is_deactivated"] = True
        return

    # 3. Trace / TextTrace
    expr_val = _compact_dds_scalar(_safe_attr(value, "expression"), 200)
    trace_type = _compact_dds_scalar(_safe_attr(value, "trace_type"), 60)
    if "trace" in low or (expr_val and (_safe_attr(value, "markers") is not None or trace_type)):
        if expr_val:
            item["expression"] = expr_val
        if trace_type:
            item["trace_type"] = trace_type
        for axis_attr in ("indep_axis", "dep_axis"):
            ax = _compact_dds_scalar(_safe_attr(value, axis_attr), 80)
            if ax:
                item[axis_attr] = ax
        tr_markers = _safe_attr(value, "markers")
        if (
            tr_markers is not None
            and hasattr(tr_markers, "__iter__")
            and not isinstance(tr_markers, str | bytes)
        ):
            m_list = []
            with suppress(Exception):
                for m in list(tr_markers)[:8]:
                    m_name = _compact_dds_scalar(_safe_attr(m, "name"), 40)
                    m_x = _compact_dds_scalar(_safe_attr(m, "indep_value"), 40)
                    m_y = _compact_dds_scalar(_safe_attr(m, "dep_value"), 40)
                    if m_name or m_x or m_y:
                        m_list.append(
                            {
                                k: v
                                for k, v in (
                                    ("name", m_name),
                                    ("indep_value", m_x),
                                    ("dep_value", m_y),
                                )
                                if v
                            }
                        )
            if m_list:
                item["markers"] = m_list
        return

    # 4. Equation / PyEquation / UserEquation
    if "equation" in low or expr_val:
        if expr_val:
            item["expression"] = expr_val
        status_val = _compact_dds_scalar(_safe_attr(value, "status"), 60)
        if status_val:
            item["status"] = status_val
        if _safe_attr(value, "is_deactivated") is True:
            item["is_deactivated"] = True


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


def _selection_summary(values: Any, *, design: Any = None) -> dict[str, Any]:
    limited, count, truncated, count_is_exact = _bounded_collection(values)
    resolver = _LayerResolver(design) if design is not None else None
    items = [
        _selection_item(item, index=idx, layer_resolver=resolver)
        for idx, item in enumerate(limited)
    ]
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


def _iter_selected_objects(design: Any) -> Any:
    if hasattr(design, "_impl"):
        with suppress(Exception):
            from keysight.ads.de.db_uu import SelectedObjectIter

            return SelectedObjectIter(design)
    return _safe_attr(design, "selected_objects", ())


def _iter_design_instances(design: Any) -> Any:
    if hasattr(design, "_impl"):
        with suppress(Exception):
            from keysight.ads.de.db_uu import InstanceIter

            return InstanceIter(design)
    instances = _safe_attr(design, "instances")
    if instances is None:
        return ()
    return instances.values() if hasattr(instances, "values") else instances


def _iter_design_shapes(design: Any) -> Any:
    shapes = _safe_attr(design, "shapes")
    return () if shapes is None else shapes


def _iter_design_nets(design: Any) -> Any:
    net_iter = getattr(design, "get_net_iter", None)
    if callable(net_iter):
        with suppress(Exception):
            return net_iter()
    if hasattr(design, "_impl"):
        with suppress(Exception):
            from keysight.ads.de.db_uu import NetIter

            return NetIter(design)
    nets = _safe_attr(design, "nets")
    if nets is None:
        return ()
    return nets.values() if hasattr(nets, "values") else nets


def _iter_design_pins(design: Any) -> Any:
    pin_iter = getattr(design, "get_pin_iter", None)
    if callable(pin_iter):
        with suppress(Exception):
            return pin_iter()
    if hasattr(design, "_impl"):
        with suppress(Exception):
            from keysight.ads.de.db_uu import PinIter

            return PinIter(design)
    pins = _safe_attr(design, "pins")
    if pins is None:
        return ()
    return pins.values() if hasattr(pins, "values") else pins


def compute_cellview_fingerprint(design: Any) -> str:
    """Compute a deterministic bounded SHA-256 fingerprint for a live ADS design."""
    identity, _ = _design_identity(design)
    resolver = _LayerResolver(design)
    truncated: dict[str, bool] = {
        "instances": False,
        "params": False,
        "shapes": False,
        "nets": False,
        "pins": False,
    }

    inst_records = []
    total_params = 0
    try:
        inst_iter = iter(_iter_design_instances(design))
        for idx, inst in enumerate(islice(inst_iter, FP_MAX_INSTANCES + 1)):
            if idx >= FP_MAX_INSTANCES:
                truncated["instances"] = True
                break
            params: dict[str, str] = {}
            if total_params < FP_MAX_TOTAL_PARAMS:
                try:
                    raw_params = getattr(inst, "parameters", None)
                    if raw_params is not None:
                        pitems = raw_params.items() if hasattr(raw_params, "items") else []
                        remaining = min(
                            FP_MAX_PARAMS_PER_INSTANCE, FP_MAX_TOTAL_PARAMS - total_params
                        )
                        for p_idx, (k, v) in enumerate(islice(iter(pitems), remaining + 1)):
                            if p_idx >= remaining:
                                truncated["params"] = True
                                break
                            params[str(k)] = _bounded_text(_safe_attr(v, "value"), 120)
                            total_params += 1
                except Exception:
                    pass
            else:
                truncated["params"] = True
            inst_records.append(
                {
                    "name": _bounded_text(_safe_attr(inst, "name"), 120),
                    "master": _format_lcv_name(_safe_attr(inst, "master_lcv_name")),
                    "bbox": _extract_bbox_uu(inst),
                    "params": params,
                }
            )
    except Exception:
        pass
    inst_records.sort(key=lambda r: (r["name"], r["master"]))

    shape_records = []
    try:
        shape_iter = iter(_iter_design_shapes(design))
        for idx, shape in enumerate(islice(shape_iter, FP_MAX_SHAPES + 1)):
            if idx >= FP_MAX_SHAPES:
                truncated["shapes"] = True
                break
            rec: dict[str, Any] = {
                "type": type(shape).__name__,
                "layer": _extract_layer_name(shape, resolver),
                "net": _extract_net_name(shape),
                "bbox": _extract_bbox_uu(shape),
            }
            text_val = _safe_attr(shape, "text_string")
            if isinstance(text_val, str) and text_val:
                rec["text"] = _bounded_text(text_val, 120)
            shape_records.append(rec)
    except Exception:
        pass
    shape_records.sort(
        key=lambda r: (str(r["type"]), str(r["layer"]), str(r["bbox"]), str(r.get("text") or ""))
    )

    net_names = []
    try:
        net_iter = iter(_iter_design_nets(design))
        for idx, net in enumerate(islice(net_iter, FP_MAX_NETS + 1)):
            if idx >= FP_MAX_NETS:
                truncated["nets"] = True
                break
            net_names.append(_bounded_text(_safe_attr(net, "name"), 120))
    except Exception:
        pass
    net_names.sort()

    pin_records = []
    try:
        pin_iter = iter(_iter_design_pins(design))
        for idx, pin in enumerate(islice(pin_iter, FP_MAX_PINS + 1)):
            if idx >= FP_MAX_PINS:
                truncated["pins"] = True
                break
            pin_records.append(
                {
                    "name": _bounded_text(_safe_attr(pin, "name"), 120),
                    "term": _bounded_text(_safe_attr(pin, "term_name"), 120),
                    "net": _extract_net_name(pin),
                    "layer": _extract_layer_name(pin, resolver),
                    "bbox": _extract_bbox_uu(pin),
                }
            )
    except Exception:
        pass
    pin_records.sort(key=lambda r: (r["name"], r["term"], str(r["bbox"])))

    material = {
        "identity": identity,
        "design_bbox": _extract_bbox_uu(design),
        "instances": inst_records,
        "shapes": shape_records,
        "nets": net_names,
        "pins": pin_records,
        "truncated": truncated,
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


def _editor_from_design(design: Any, view_name: str = "") -> str:
    if _safe_attr(design, "is_layout") is True:
        return "layout"
    if _safe_attr(design, "is_symbol") is True:
        return "symbol"
    if _safe_attr(design, "is_schematic") is True:
        return "schematic"
    return _editor_from_view(view_name)


def _design_is_read_only(design: Any) -> bool | None:
    direct = _safe_attr(design, "is_read_only")
    if isinstance(direct, bool):
        return direct
    library = _safe_attr(design, "library")
    if library is not None:
        lib_ro = _safe_attr(library, "is_read_only")
        if isinstance(lib_ro, bool):
            return lib_ro
    mode = _safe_attr(design, "mode")
    if mode is not None and "READ_ONLY" in _enum_name(mode).upper():
        return True
    return None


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


def _is_unsaved_dds_name(name: str) -> bool:
    clean = (name or "").strip()
    return not clean or _UNSAVED_DDS_NAME_RE.fullmatch(clean) is not None


def _dds_window_title_path(window: Any) -> str:
    if window is None:
        return ""
    candidates = [
        _safe_attr(window, "title"),
        _safe_attr(getattr(window, "_impl", None), "title"),
    ]
    for raw in candidates:
        if not isinstance(raw, str):
            continue
        text = raw.strip()
        if not text:
            continue
        # Handle titles like "C:/wrk/report.dds" or "C:/wrk/report.dds - Data Display"
        head = text.split(" - ", 1)[0].strip().strip('"')
        with suppress(OSError, ValueError):
            p = Path(head)
            if p.is_absolute() and p.suffix.lower() == ".dds":
                return str(p)
    return ""


def _dds_path(dds_file: Any, window: Any = None) -> str:
    for attr in ("full_name", "path", "file_path", "file_name"):
        explicit = _safe_attr(dds_file, attr)
        if isinstance(explicit, str | Path):
            text = str(explicit).strip()
            if not text:
                continue
            with suppress(OSError, ValueError):
                candidate = Path(text)
                if candidate.is_absolute() and (
                    candidate.suffix.lower() == ".dds" or candidate.is_file()
                ):
                    return str(candidate)

    name = _bounded_text(_safe_attr(dds_file, "name"), 1024).strip()
    if name:
        with suppress(OSError, ValueError):
            name_path = Path(name)
            if name_path.is_absolute():
                if name_path.suffix.lower() == ".dds":
                    return str(name_path)
                with_ext = name_path.with_suffix(".dds")
                if with_ext.is_file():
                    return str(with_ext)
                return str(name_path)

    win_path = _dds_window_title_path(window)
    if win_path:
        return win_path
    if window is None:
        windows = _safe_attr(dds_file, "windows")
        if isinstance(windows, list | tuple):
            for win in windows:
                win_path = _dds_window_title_path(win)
                if win_path:
                    return win_path

    if _is_unsaved_dds_name(name):
        return ""

    file_name = name if name.lower().endswith(".dds") else f"{name}.dds"
    data_path = _safe_attr(dds_file, "data_path")
    if data_path:
        with suppress(OSError, ValueError):
            dp = Path(str(data_path))
            if dp.suffix.lower() == ".dds":
                return str(dp)

    with suppress(Exception):
        from keysight.ads import dds as _dds_mod

        dds_dir_fn = getattr(_dds_mod, "get_dds_path", None) or getattr(_dds_mod, "dds_path", None)
        if callable(dds_dir_fn):
            dds_dir = str(dds_dir_fn() or "").strip()
            if dds_dir:
                dp_root = Path(dds_dir)
                if dp_root.is_absolute():
                    candidate = dp_root / file_name
                    if candidate.is_file():
                        return str(candidate)

    if data_path:
        with suppress(OSError, ValueError):
            dp = Path(str(data_path))
            if dp.is_absolute():
                for base in (dp, dp.parent):
                    candidate = base / file_name
                    if candidate.is_file():
                        return str(candidate)

    return ""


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
        self._window_designs: list[tuple[Any, Any]] = []
        self._last_design_win: Any = None

    def remember_design_window(self, window: Any, design: Any) -> None:
        if window is None or design is None:
            return
        with self._lock:
            updated: list[tuple[Any, Any]] = []
            for win, dsn in self._window_designs:
                same = False
                with suppress(Exception):
                    same = win is window or win == window
                if not same:
                    updated.append((win, dsn))
            updated.append((window, design))
            self._window_designs = updated[-32:]
            self._last_design_win = window

    def forget_design_window(self, window: Any) -> None:
        if window is None:
            return
        with self._lock:
            remaining: list[tuple[Any, Any]] = []
            for win, dsn in self._window_designs:
                same = False
                with suppress(Exception):
                    same = win is window or win == window
                if not same:
                    remaining.append((win, dsn))
            self._window_designs = remaining
            if self._last_design_win is not None:
                same_last = False
                with suppress(Exception):
                    same_last = self._last_design_win is window or self._last_design_win == window
                if same_last:
                    self._last_design_win = remaining[-1][0] if remaining else None

    def resolve_window_design(self, window: Any) -> Any | None:
        if window is None:
            return None
        with self._lock:
            for win, dsn in reversed(self._window_designs):
                same = False
                with suppress(Exception):
                    same = win is window or win == window
                if same:
                    return dsn
        return None

    def last_design_window(self) -> Any | None:
        with self._lock:
            return self._last_design_win

    def tracked_design_windows(self) -> list[tuple[Any, Any]]:
        with self._lock:
            return list(reversed(self._window_designs))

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
        extra_fields: dict[str, Any] | None = None,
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
            if extra_fields:
                for key, val in extra_fields.items():
                    if key not in record:
                        record[key] = copy.deepcopy(val)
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
        del surface
        if design is None:
            raise ValueError("a live design is required")
        if window is not None:
            self.remember_design_window(window, design)
        identity, display_name = _design_identity(design)
        workspace_path = identity.get("workspace_path", "")
        sel_summary = _selection_summary(_iter_selected_objects(design), design=design)
        items = sel_summary["items"]
        total = int(sel_summary["count"])
        scope = "selection" if total > 0 else "design"
        editor = _editor_from_design(design, identity.get("view", ""))
        fingerprint = compute_cellview_fingerprint(design)
        mtime_ns, _ = _stat_info(workspace_path or None)
        revision = {
            "kind": "cellview_fingerprint",
            "value": fingerprint,
            "stat_mtime_ns": mtime_ns,
        }
        extra_fields: dict[str, Any] = {}
        read_only = _design_is_read_only(design)
        if read_only is not None:
            extra_fields["is_read_only"] = read_only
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
            extra_fields=extra_fields or None,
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
        path = _dds_path(dds_file, window=window)
        page = _dds_page(window)
        raw_name = _bounded_text(_safe_attr(dds_file, "name")).strip()
        if path:
            file_name = Path(path).name
        elif raw_name:
            file_name = (
                raw_name
                if (_is_unsaved_dds_name(raw_name) or raw_name.lower().endswith(".dds"))
                else f"{raw_name}.dds"
            )
        else:
            file_name = "DDS"
        design_label = f"{file_name}#{page}" if page else file_name
        design_or_cv = f"{path}#{page}" if (path and page) else (path or design_label)
        workspace_or_project = ""
        if path:
            with suppress(OSError, ValueError):
                p_obj = Path(path)
                if p_obj.is_absolute():
                    workspace_or_project = str(p_obj.parent)
        selected_source: Any = None
        if window is not None:
            page_obj = _safe_attr(window, "current_page")
            if page_obj is not None and hasattr(page_obj, "selected_objects"):
                selected_source = _safe_attr(page_obj, "selected_objects", ())
        if selected_source is None:
            selected_source = _safe_attr(dds_file, "selected_objects", ())
        sel_summary = _selection_summary(selected_source)
        dds_meta: dict[str, Any] = {}
        if page:
            dds_meta["page"] = page
        default_ds = _compact_dds_scalar(_safe_attr(dds_file, "default_dataset"), 200)
        if default_ds:
            dds_meta["default_dataset"] = default_ds
        data_path = _compact_dds_scalar(_safe_attr(dds_file, "data_path"), 260)
        if data_path:
            dds_meta["data_path"] = data_path
        aliases_raw = _safe_attr(dds_file, "dataset_aliases")
        if isinstance(aliases_raw, dict) and aliases_raw:
            dds_meta["dataset_aliases"] = {
                _bounded_text(k, 80): _bounded_text(v, 200)
                for k, v in list(aliases_raw.items())[:16]
            }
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
            extra_fields={"dds": dds_meta} if dds_meta else None,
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
            self._window_designs.clear()
            self._last_design_win = None
            self._ui_status = {"state": "stopped", "profile": self.profile}
