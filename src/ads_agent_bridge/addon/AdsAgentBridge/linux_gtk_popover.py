#!/usr/bin/env python3
"""Persistent native GTK3 Arknights popover worker for Linux ADS DE/DDS.

Keysight ADS on Linux ships a stripped bundled Qt6 lacking `platforminputcontexts`
(no IBus/Fcitx/Compose plugins), which prevents Chinese IME input inside ADS Qt
widgets. This tiny helper runs under system `/usr/bin/python3` with native GTK3,
inherits the active X11 desktop's IBus/XIM/D-Bus environment, stays pre-warmed
over stdin/stdout JSON lines (<15 ms popup latency), and cleanly exits when ADS
closes stdin.
"""

from __future__ import annotations

import json
import sys
import threading

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

_ARKNIGHTS_CSS = b"""
window#eda-popover {
    background-color: #111315;
}
box#shell {
    background-color: #f3f4f6;
}
box#stripe {
    background-color: #0098dc;
    min-width: 4px;
}
box#staged-panel {
    background-color: #fafafa;
    border-bottom: 1px solid #111315;
}
label#staged-hd {
    background-color: #eceef1;
    color: #4b5058;
    border-bottom: 1px solid #d4d8df;
    font-family: monospace;
    font-size: 10px;
    font-weight: 700;
    padding: 4px 10px;
}
box.staged-row {
    background-color: #ffffff;
    border-bottom: 1px solid #d4d8df;
    padding: 4px 10px;
}
label.staged-badge {
    border: 1px solid #b45309;
    color: #b45309;
    background-color: #ffffff;
    font-family: monospace;
    font-size: 10px;
    font-weight: 700;
    padding: 1px 5px;
}
label.staged-detail {
    color: #111315;
    font-size: 12px;
}
button.staged-del {
    border: 1px solid #d4d8df;
    border-radius: 0px;
    background-image: none;
    background-color: #ffffff;
    color: #7c828c;
    font-family: monospace;
    font-size: 11px;
    font-weight: 700;
    min-width: 20px;
    min-height: 20px;
    padding: 0px 5px;
}
button.staged-del:hover {
    border-color: #b91c1c;
    color: #b91c1c;
    background-color: #fef2f2;
}
box#hdr-bar {
    background-color: #ffffff;
    border-bottom: 1px solid #d4d8df;
    padding: 7px 10px;
}
label#grp-badge {
    background-color: #111315;
    color: #ffffff;
    font-family: monospace;
    font-size: 11px;
    font-weight: 700;
    padding: 2px 7px;
}
label#sel-label {
    color: #111315;
    font-size: 12px;
    font-weight: 700;
}
label#staged-tag {
    color: #0098dc;
    font-family: monospace;
    font-size: 11px;
    font-weight: 700;
}
scrolledwindow#note-scroll {
    border: 1px solid #111315;
    background-color: #ffffff;
}
textview#note-edit, textview#note-edit text {
    background-color: #ffffff;
    color: #111315;
    font-size: 13px;
}
label#hint-lbl {
    color: #6b7280;
    font-size: 10.5px;
}
button.ak-btn {
    border: 1px solid #111315;
    border-radius: 0px;
    background-image: none;
    background-color: #ffffff;
    color: #111315;
    font-family: monospace;
    font-size: 11px;
    font-weight: 700;
    padding: 4px 10px;
    min-height: 24px;
}
button.ak-btn:hover {
    background-color: #eceef1;
}
button#btn-primary {
    background-color: #111315;
    border-color: #111315;
    color: #ffffff;
}
button#btn-primary:hover {
    background-color: #272b30;
}
button#btn-clear {
    border-color: #b91c1c;
    color: #b91c1c;
}
button#btn-clear:hover {
    background-color: #fef2f2;
}
"""


def _format_group_row(group: dict) -> tuple[str, str]:
    label = str(group.get("label") or "#")
    sel = group.get("selection") or []
    names = [
        str(s.get("name") or s.get("id") or s.get("inst_name") or s.get("type") or "")
        for s in sel[:3]
    ]
    sel_str = ", ".join(n for n in names if n) or str(group.get("cellview") or "design")
    note = str(group.get("note") or "").strip()
    detail = f"[{sel_str}]  {note}" if note else f"[{sel_str}]"
    return label, detail


class _GtkPopoverApp:
    def __init__(self) -> None:
        provider = Gtk.CssProvider()
        provider.load_from_data(_ARKNIGHTS_CSS)
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

        self._win = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self._win.set_name("eda-popover")
        self._win.set_title("EDA BRIDGE")
        self._win.set_keep_above(True)
        self._win.set_resizable(False)
        self._win.set_type_hint(Gdk.WindowTypeHint.DIALOG)
        self._win.set_default_size(500, -1)
        self._win.set_border_width(2)
        self._win.connect("delete-event", self._on_delete_event)

        shell = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        shell.set_name("shell")
        self._win.add(shell)

        stripe = Gtk.Box()
        stripe.set_name("stripe")
        stripe.set_size_request(4, -1)
        shell.pack_start(stripe, False, False, 0)

        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        shell.pack_start(col, True, True, 0)

        # Collapsible staged-groups list
        self._staged_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self._staged_panel.set_name("staged-panel")
        self._staged_hd = Gtk.Label(xalign=0.0)
        self._staged_hd.set_name("staged-hd")
        self._staged_panel.pack_start(self._staged_hd, False, False, 0)

        self._staged_scroll = Gtk.ScrolledWindow()
        self._staged_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._staged_scroll.set_max_content_height(144)
        self._staged_scroll.set_propagate_natural_height(True)
        self._rows_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self._staged_scroll.add(self._rows_box)
        self._staged_panel.pack_start(self._staged_scroll, False, False, 0)
        col.pack_start(self._staged_panel, False, False, 0)

        # Header bar
        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        hdr.set_name("hdr-bar")
        self._grp_badge = Gtk.Label()
        self._grp_badge.set_name("grp-badge")
        self._sel_lbl = Gtk.Label(xalign=0.0)
        self._sel_lbl.set_name("sel-label")
        self._sel_lbl.set_line_wrap(True)
        self._sel_lbl.set_max_width_chars(46)
        self._staged_tag = Gtk.Label()
        self._staged_tag.set_name("staged-tag")
        hdr.pack_start(self._grp_badge, False, False, 0)
        hdr.pack_start(self._sel_lbl, True, True, 0)
        hdr.pack_start(self._staged_tag, False, False, 0)
        col.pack_start(hdr, False, False, 0)

        # Body
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        body.set_margin_top(9)
        body.set_margin_bottom(9)
        body.set_margin_start(10)
        body.set_margin_end(10)
        col.pack_start(body, True, True, 0)

        note_scroll = Gtk.ScrolledWindow()
        note_scroll.set_name("note-scroll")
        note_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        note_scroll.set_size_request(476, 66)
        self._note_view = Gtk.TextView()
        self._note_view.set_name("note-edit")
        self._note_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self._note_view.set_left_margin(6)
        self._note_view.set_right_margin(6)
        self._note_view.set_top_margin(5)
        self._note_view.set_bottom_margin(5)
        self._note_view.connect("preedit-changed", self._on_preedit_changed)
        self._note_view.connect("key-press-event", self._on_key_press)
        note_scroll.add(self._note_view)
        body.pack_start(note_scroll, True, True, 0)

        hint = Gtk.Label(
            label="输入批注（支持中文 IME）· Enter 加入队列 / Shift+Enter 换行 / Esc 取消",
            xalign=0.0,
        )
        hint.set_name("hint-lbl")
        body.pack_start(hint, False, False, 0)

        btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._clear_btn = Gtk.Button(label="CLEAR")
        self._clear_btn.set_name("btn-clear")
        self._clear_btn.get_style_context().add_class("ak-btn")
        self._clear_btn.connect("clicked", lambda *_: self._finish("clear"))
        btns.pack_start(self._clear_btn, False, False, 0)

        spacer = Gtk.Box()
        btns.pack_start(spacer, True, True, 0)

        cancel_btn = Gtk.Button(label="ESC 取消")
        cancel_btn.get_style_context().add_class("ak-btn")
        cancel_btn.connect("clicked", lambda *_: self._finish("cancel"))
        btns.pack_start(cancel_btn, False, False, 0)

        stage_btn = Gtk.Button(label="ENTER 加入队列")
        stage_btn.set_name("btn-primary")
        stage_btn.get_style_context().add_class("ak-btn")
        stage_btn.connect("clicked", lambda *_: self._finish("stage"))
        btns.pack_start(stage_btn, False, False, 0)
        body.pack_start(btns, False, False, 0)

        self._active = False
        self._preedit_active = False
        self._groups: list[dict] = []
        self._removed_ids: list[str] = []
        self._can_clear = False

    def _on_preedit_changed(self, _widget, preedit: str) -> None:
        self._preedit_active = bool(preedit)

    def _on_delete_event(self, *_args) -> bool:
        self._finish("cancel")
        return True

    def _on_key_press(self, _widget, event) -> bool:
        keyval = event.keyval
        state = event.state
        if keyval == Gdk.KEY_Escape:
            if self._preedit_active:
                return False
            self._finish("cancel")
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if self._preedit_active:
                return False
            if state & Gdk.ModifierType.SHIFT_MASK:
                return False
            self._finish("stage")
            return True
        return False

    def _rebuild_rows(self, initial_label: str | None = None) -> None:
        for child in list(self._rows_box.get_children()):
            self._rows_box.remove(child)

        for grp in self._groups:
            gid = str(grp.get("group_id") or "")
            g_lbl, g_detail = _format_group_row(grp)
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            row.get_style_context().add_class("staged-row")
            b = Gtk.Label(label=g_lbl)
            b.get_style_context().add_class("staged-badge")
            d = Gtk.Label(label=g_detail, xalign=0.0)
            d.get_style_context().add_class("staged-detail")
            d.set_ellipsize(3)  # PANGO_ELLIPSIZE_END
            d.set_max_width_chars(46)
            row.pack_start(b, False, False, 0)
            row.pack_start(d, True, True, 0)
            if gid:
                xbtn = Gtk.Button(label="×")
                xbtn.get_style_context().add_class("staged-del")
                xbtn.set_can_focus(False)
                xbtn.connect("clicked", lambda _btn, _gid=gid: self._remove_group(_gid))
                row.pack_start(xbtn, False, False, 0)
            self._rows_box.pack_start(row, False, False, 0)

        staged_n = len(self._groups)
        next_label = initial_label or f"#{staged_n + 1}"
        self._grp_badge.set_text(next_label)
        self._win.set_title(f"EDA BRIDGE // {next_label}")
        self._staged_tag.set_text(f"{staged_n:02d} IN QUEUE")
        self._staged_hd.set_text(
            f"QUEUE // 队列已有 {staged_n:02d} 条（直接对 Agent 说话即可读取）"
        )
        self._rows_box.show_all()
        self._staged_panel.set_visible(staged_n > 0)
        self._clear_btn.set_visible(self._can_clear and staged_n > 0)

    def _remove_group(self, gid: str) -> None:
        self._removed_ids.append(gid)
        self._groups = [g for g in self._groups if str(g.get("group_id") or "") != gid]
        for idx, g in enumerate(self._groups, start=1):
            g["label"] = f"#{idx}"
        self._rebuild_rows()

    def _position_near_cursor(self, cursor: list[int] | None) -> None:
        try:
            display = Gdk.Display.get_default()
            if cursor and len(cursor) == 2:
                px, py = int(cursor[0]), int(cursor[1])
            elif display is not None:
                seat = display.get_default_seat()
                pointer = seat.get_pointer() if seat is not None else None
                if pointer is not None:
                    _, px, py = pointer.get_position()
                else:
                    px, py = 300, 200
            else:
                px, py = 300, 200

            x, y = px + 14, py + 14
            if display is not None:
                mon = display.get_monitor_at_point(px, py) or display.get_primary_monitor()
                if mon is not None:
                    geo = mon.get_workarea()
                    w = 508
                    h = 320 if self._groups else 185
                    x = max(geo.x + 8, min(x, geo.x + geo.width - w - 8))
                    y = max(geo.y + 8, min(y, geo.y + geo.height - h - 8))
            self._win.move(x, y)
        except Exception:
            pass

    def show_request(self, req: dict) -> bool:
        self._active = True
        self._preedit_active = False
        self._removed_ids = []
        self._groups = [dict(g) for g in (req.get("staged_groups") or [])]
        self._can_clear = bool(req.get("can_clear", True))
        self._sel_lbl.set_text(str(req.get("summary_text") or ""))
        self._note_view.get_buffer().set_text("")
        self._rebuild_rows(initial_label=str(req.get("group_label") or f"#{len(self._groups) + 1}"))
        self._win.show_all()
        self._staged_panel.set_visible(len(self._groups) > 0)
        self._clear_btn.set_visible(self._can_clear and len(self._groups) > 0)
        self._position_near_cursor(req.get("cursor"))
        self._win.present_with_time(Gdk.CURRENT_TIME)
        self._note_view.grab_focus()
        return False

    def _finish(self, action: str) -> None:
        if not self._active:
            return
        self._active = False
        buf = self._note_view.get_buffer()
        note = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True).strip()
        self._win.hide()
        resp = {
            "action": action,
            "note": note,
            "removed_ids": list(self._removed_ids),
        }
        sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
        sys.stdout.flush()


def main() -> int:
    app = _GtkPopoverApp()
    sys.stdout.write(json.dumps({"ready": True}) + "\n")
    sys.stdout.flush()

    def _reader() -> None:
        for line in sys.stdin:
            text = line.strip()
            if not text:
                continue
            try:
                req = json.loads(text)
            except Exception:
                continue
            if req.get("cmd") == "quit":
                break
            GLib.idle_add(app.show_request, req)
        GLib.idle_add(Gtk.main_quit)

    t = threading.Thread(target=_reader, daemon=True)
    t.start()
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
