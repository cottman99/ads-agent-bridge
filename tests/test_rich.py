"""Optional dependencies used by ADS documentation and pre-bridge capture."""

import os
import struct
import sys
import zlib
from importlib.metadata import version

import pytest

from ads_agent_bridge import docs_kb, host_ui

pytest.importorskip("html2text")


def test_rich_markdown_uses_visible_content(tmp_path, monkeypatch):
    def no_fallback(*args, **kwargs):
        pytest.fail("rich conversion silently used the fallback")

    monkeypatch.setattr(docs_kb, "html_to_markdown", no_fallback)
    page = tmp_path / "trace.html"
    page.write_text(
        "<html><head><title>Unrelated</title></head><body><nav>Ignore me</nav>"
        '<main role="main"><h1>Trace</h1><p>Read <strong>S21</strong> '
        '<a href="trace.html">details</a></p></main></body></html>',
        encoding="utf-8",
    )
    title, text = docs_kb._markdown_record("python", tmp_path, page)
    assert title == "Trace"
    assert text.count("# Trace") == 1
    assert "Ignore me" not in text
    assert "**S21**" in text
    assert "[details](trace.html)" in text


@pytest.mark.parametrize("raw", [b"\x07\x61\xf1", b"\x07\x61\xf1\xee"])
def test_rich_png_preserves_rgb_channels(tmp_path, raw):
    if sys.version_info >= (3, 11):
        assert int(version("pillow").split(".")[0]) >= 13
    else:
        assert version("mss")
    out = tmp_path / "pixel.png"
    host_ui._save_x11_png(raw, 1, 1, out)
    data = out.read_bytes()
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    assert struct.unpack_from(">IIBB", data, 16) == (1, 1, 8, 2)
    assert _png_scanlines(data)[1:] == b"\xf1\x61\x07"


def _png_scanlines(data):
    # Check the first filter byte and pixel independently of the PNG encoder.
    pos = 8
    compressed = bytearray()
    while pos < len(data):
        size, kind = struct.unpack_from(">I4s", data, pos)
        if kind == b"IDAT":
            compressed.extend(data[pos + 8 : pos + 8 + size])
        pos += size + 12
    return zlib.decompress(compressed)


def test_rich_rejects_invalid_size(tmp_path):
    out = tmp_path / "invalid.png"
    with pytest.raises(host_ui.HostUiError, match="buffer size"):
        host_ui._save_x11_png(b"xx", 3, 2, out)
    assert not out.exists()


@pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("ADS_TEST_RUNNER") != "github-hosted",
    reason="Use only a disposable hosted Windows desktop for live capture",
)
def test_rich_windows_capture(tmp_path):
    import ctypes

    host_ui._windows_enable_dpi_awareness()
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.CreateWindowExW.restype = ctypes.c_void_p
    # A borderless, solid white STATIC window (WS_POPUP | WS_VISIBLE | SS_WHITERECT).
    hwnd = ctypes.c_void_p(
        user.CreateWindowExW(
            0, "STATIC", "RichLab", 0x90000006, 16, 16, 260, 130, None, None, None, None
        )
    )
    assert hwnd.value
    try:
        user.UpdateWindow(hwnd)
        (target,) = [
            w
            for w in host_ui._windows_candidate_windows({os.getpid()})
            if int(w["window_id"], 16) == hwnd.value
        ]
        path = tmp_path / "target.png"
        host_ui._windows_capture(target, path)
        data = path.read_bytes()
        assert struct.unpack_from(">IIBB", data, 16) == (260, 130, 8, 2)
        # The first RGB pixel must be white even for a filtered PNG row.
        assert _png_scanlines(data)[1:4] == b"\xff\xff\xff"
    finally:
        user.DestroyWindow(hwnd)
