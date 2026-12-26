"""Modern Tkinter Hub for Flow State.

The Hub receives the running ``flow`` module as ``app`` so it can control the
existing single-process microphone and settings state without circular imports.
"""

from __future__ import annotations

import math
import os
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, font as tkfont, messagebox, ttk

import numpy as np
import pyperclip
from PIL import Image, ImageTk

import flow_pill
from flow_platform import PLATFORM


LIGHT = {
    "bg": "#e8e5df",
    "paper": "#faf8f3",
    "paper2": "#f0ede6",
    "text": "#27262c",
    "muted": "#716e76",
    "border": "#d7d2ca",
    "grid": "#e5e1da",
    "major": "#d9d6e8",
    "brand": "#4a4a73",
    "success": "#287a53",
    "danger": "#b72f28",
    "track": "#aaa397",
}

DARK = {
    "bg": "#121315",
    "paper": "#1a1b1f",
    "paper2": "#222329",
    "text": "#f2efe8",
    "muted": "#b7b3bd",
    "border": "#3d3d47",
    "grid": "#292a31",
    "major": "#3c3952",
    "brand": "#aaa7d4",
    "success": "#62c899",
    "danger": "#ff7669",
    "track": "#4a5149",
}


# ---------------------------------------------------------------- layout
# Tuned in the layout workbench. Kept together and applied through `_f()` and
# the `_pad` helpers so the next round is one edit per number rather than a
# hunt through sixty font tuples.
SIDEBAR_W = 170        # px - a floor; the real width is measured, see below
PAGE_PAD = 0.60        # scales the page's outer padding
SECTION_GAP = 0.70     # scales the gap between section cards
ROW_PAD = 0.70         # scales a row's vertical padding
TYPE_SCALE = 0.82      # scales every font size
GRID_STEP = 13         # graph-paper spacing, px
GRID_MAJOR = GRID_STEP * 5   # every fifth line is drawn in the major colour
SECTION_RADIUS = 8     # section card corner, px (0 for square)
SECTION_INSET = 2      # gap between the card's edge and its content
BRAND_MARK = 34        # the sidebar's F badge, px square
BRAND_GAP = 8          # between the mark and the wordmark, px
NAV_ROW_PAD = 9        # a nav row's inset from the sidebar's edge, px
NAV_ACCENT = 3         # the selected row's brand rule, px wide
NAV_ICON_BOX = (18, 8, 6)     # the glyph's width, then the gap either side
NAV_BADGE_PAD = 6      # the count's padding inside its own pill, px
NAV_BADGE_H = 15       # and that pill's height, px
NAV_BADGE_GAP = (4, 7)        # and the gap either side of that pill, px


def _round_rect(canvas, x0, y0, x1, y1, r, steps=8, **kw):
    """A rounded rectangle on a Tk canvas, which has no such primitive.

    The corner arcs are generated point by point rather than left to
    `smooth=True`. Tk's smoothing is a B-spline, so it only passes through the
    midpoints between control points: a corner asked for at radius r comes out
    at about r/2, and the straight edges bow outward at every control point.
    Walking the quarter-circles gives the radius that was asked for and leaves
    the edges straight."""
    r = max(0.0, min(r, (x1 - x0) / 2.0, (y1 - y0) / 2.0))
    if r <= 0:
        return canvas.create_polygon([x0, y0, x1, y0, x1, y1, x0, y1], **kw)
    # centre and start angle of each corner, clockwise in screen coordinates
    corners = ((x0 + r, y0 + r, 180.0), (x1 - r, y0 + r, 270.0),
               (x1 - r, y1 - r, 0.0), (x0 + r, y1 - r, 90.0))
    points = []
    for cx, cy, start in corners:
        for step in range(steps + 1):
            angle = math.radians(start + 90.0 * step / steps)
            points += [cx + r * math.cos(angle), cy + r * math.sin(angle)]
    return canvas.create_polygon(points, **kw)


def _f(family, size, *style):
    """A font tuple at the Hub's type scale."""
    return (family, max(6, int(round(size * TYPE_SCALE)))) + style


def _pad(value, scale):
    return max(1, int(round(value * scale)))


CORRECTION_MODE_LABELS = {
    "always_review": "Always review",
    "after_2_matches": "Review after 2 matches",
    "manual_only": "Manual only",
}
CORRECTION_MODE_VALUES = {label: value for value, label in CORRECTION_MODE_LABELS.items()}

class Switch(tk.Canvas):
    def __init__(self, parent, variable, colors, command=None):
        super().__init__(
            parent,
            width=46,
            height=26,
            bg=colors["paper"],
            highlightthickness=0,
            cursor="hand2",
        )
        self.variable = variable
        self.colors = colors
        self.command = command
        self.bind("<Button-1>", self._toggle)
        self.variable.trace_add("write", lambda *_: self.draw())
        self.draw()

    def _toggle(self, _event=None):
        self.variable.set(not self.variable.get())
        if self.command:
            self.command()

    def draw(self):
        self.delete("all")
        on = bool(self.variable.get())
        track = self.colors["track"]
        self.create_oval(2, 3, 22, 23, fill=track, outline=track)
        self.create_oval(24, 3, 44, 23, fill=track, outline=track)
        self.create_rectangle(12, 3, 34, 23, fill=track, outline=track)
        cx = 34 if on else 12
        knob = self.colors["brand"]
        self.create_oval(cx - 9, 4, cx + 9, 22, fill=knob, outline="", width=0)


class PillPreview(tk.Canvas):
    """The floating pill, rendered by `flow_pill` exactly as the overlay does.

    The Hub background is opaque, so the pill is composited onto this
    canvas's own colour rather than the overlay's transparency key - the
    preview would otherwise be ringed in magenta. Levels are canned: the
    preview shows how a style moves, not what the microphone hears."""

    STEP_MS = 45

    def __init__(self, parent, theme_var, style_var, app, colors):
        # The overlay owns the pill's size; the preview follows it rather
        # than carrying its own copy that can drift.
        overlay = getattr(app, "Overlay", None)
        self.W = getattr(overlay, "W", 125)
        self.H = getattr(overlay, "H", 18)
        super().__init__(parent, width=self.W, height=self.H + 2,
                         bg=colors["paper"], highlightthickness=0)
        self.theme_var = theme_var
        self.style_var = style_var
        self.app = app
        self.colors = colors
        self.panel, self.badge = flow_pill.pill_layout(self.W, self.H)
        self.bands = getattr(app, "SPEC_BANDS", 6)
        self.amps = [1.0] * self.bands
        self.phases = [i * 1.7 for i in range(self.bands)]
        self.tick = 0.0
        self.photo = None
        self.wave = None
        # Traces outlive the widget - switching pages destroys this canvas
        # while the Appearance variables live on the Hub - so they are dropped
        # the first time they fire for a canvas that is gone.
        self._traces = [(var, var.trace_add("write", lambda *_: self.rebuild()))
                        for var in (theme_var, style_var)]
        self.rebuild()
        self._schedule()

    def _schedule(self):
        # Scheduled on the window rather than on this canvas so the Hub owns
        # the callback: the canvas is destroyed on every page change, and a
        # timer whose owner has gone leaves a Tcl command behind.
        self.winfo_toplevel().after(self.STEP_MS, self._animate)

    def _release(self):
        for var, name in self._traces:
            try:
                var.trace_remove("write", name)
            except tk.TclError:
                pass
        self._traces = []

    def rebuild(self):
        if not self.winfo_exists():
            self._release()
            return
        self.delete("all")
        theme = flow_pill.theme_name(self.theme_var.get())
        image = flow_pill.build_pill_image(
            self.W, self.H, theme, self.app.ASSETS_DIR,
            key=self.colors["paper"])
        if image is not None:
            # Mastered on the window, not on this canvas: a Tk image whose
            # master is destroyed under it takes its Tcl command down twice.
            self.photo = ImageTk.PhotoImage(image, master=self.winfo_toplevel())
            self.create_image(0, 0, image=self.photo, anchor="nw")
        for gx in flow_pill.grid_lines(self.panel):
            self.create_line(gx, self.panel.y0 + 1, gx, self.panel.y1 - 1,
                             fill=flow_pill.GRID[theme])
        bx, by, br = self.badge
        self.create_oval(bx - br, by - br, bx + br, by + br,
                         outline=self.colors["brand"], width=1.2)
        cls = flow_pill.style_class(
            flow_pill.LABEL_TO_KEY.get(self.style_var.get(),
                                       flow_pill.DEFAULT_STYLE))
        self.wave = cls(self, self.panel, self.bands, theme)

    def _animate(self):
        if not self.winfo_exists():
            self._release()
            return
        self.tick += 0.16
        for i in range(self.bands):
            swell = (1 + math.sin(self.tick * (0.7 + i * 0.19) + i)) / 2
            self.amps[i] = 0.8 + swell * (self.panel.amp - 0.8)
            self.phases[i] += 0.10 if i % 2 == 0 else -0.14
        try:
            self.wave.apply(self.amps, self.phases)
        except tk.TclError:
            return
        self._schedule()


def _one_of(var, allowed, fallback):
    """A variable's value when it is present and known, else the fallback."""
    if var is None:
        return fallback
    value = var.get()
    return value if value in allowed else fallback


class Hub:
    # Ordered by how often a page is actually opened, not by kind. That is
    # why there is no longer a "SETTINGS" divider: settings and content pages
    # are interleaved, so there is no line to draw between them.
    NAV = [
        ("general", "General"),
        ("delivery", "Delivery queue"),
        ("history", "History"),
        ("dictionary", "Dictionary"),
        ("dictation", "Dictation"),
        ("accuracy", "Accuracy"),
        ("audio", "Audio & mic"),
        ("appearance", "Appearance"),
        ("files", "Files & meetings"),
        ("stats", "Statistics"),
        ("recovery", "Recovery"),
        ("privacy", "Privacy"),
    ]

    def __init__(self, root, app):
        self.app = app
        self.top = tk.Toplevel(root)
        self.top.title("Flow State - Hub")
        self.top.geometry("940x680")
        self.top.minsize(800, 560)
        self.top.protocol("WM_DELETE_WINDOW", self.top.withdraw)
        try:
            self.top.iconbitmap(app.ICON_FILE)
        except tk.TclError:
            pass
        self.current_page = "history"
        self.nav_rows = {}
        self._scroll_window = None
        self._grid_after = None
        self.history_records = []
        self.recovery_records = []
        self.recovery_badge = None
        self.delivery_records = []
        self.delivery_badge = None
        self.accuracy_badge = None
        self.dictionary_rules = []
        self.mic_map = {"System default": None}
        self._init_vars()
        self.colors = DARK if self.theme_var.get() == "dark" else LIGHT
        self._scroll_style = self._scrollbar_style(self.colors)
        self._build_shell()
        self.show_page("history")

    def _init_vars(self):
        a = self.app
        self.autostart_var = tk.BooleanVar(value=a.get_autostart())
        self.open_hub_var = tk.BooleanVar(value=False)
        self.verbatim_var = tk.BooleanVar(value=bool(a.VERBATIM))
        self.polish_var = tk.BooleanVar(value=bool(a.POLISH))
        self.sound_var = tk.BooleanVar(value=bool(a.SOUND_CUES))
        self.save_audio_var = tk.BooleanVar(value=bool(a.SAVE_AUDIO))
        self.inject_var = tk.StringVar(value=a.INJECTION)
        self.engine_var = tk.StringVar(value=a.ENGINE)
        self.profile_var = tk.StringVar(value=a.PROFILE)
        self.auto_stop_var = tk.StringVar(value=str(a.AUTO_STOP))
        self.max_record_var = tk.StringVar(value=str(a.MAX_RECORD))
        self.fade_var = tk.StringVar(value=str(a.IDLE_FADE))
        self.retention_var = tk.StringVar(value=str(a.HISTORY_DAYS))
        self.hotkey_var = tk.StringVar(value=a.HOTKEY)
        self.continuous_hotkey_var = tk.StringVar(value=a.CONTINUOUS_HOTKEY)
        self.pause_hotkey_var = tk.StringVar(value=a.PAUSE_HOTKEY)
        self.command_hotkey_var = tk.StringVar(value=a.COMMAND_HOTKEY)
        self.undo_hotkey_var = tk.StringVar(value=a.UNDO_HOTKEY)
        self.redo_hotkey_var = tk.StringVar(value=a.REDO_HOTKEY)
        self.theme_var = tk.StringVar(value=a.THEME)
        self.wave_style_var = tk.StringVar(
            value=flow_pill.KEY_TO_LABEL.get(
                getattr(a, "WAVE_STYLE", flow_pill.DEFAULT_STYLE),
                flow_pill.KEY_TO_LABEL[flow_pill.DEFAULT_STYLE],
            )
        )
        self.pill_size_var = tk.StringVar(
            value=getattr(a, "PILL_SIZE", "medium")
        )
        self.correction_mode_var = tk.StringVar(
            value=CORRECTION_MODE_LABELS.get(a.CORRECTION_MODE, "Always review")
        )
        self.mic_var = tk.StringVar(value="System default")

    def _build_shell(self):
        c = self.colors
        self.top.configure(bg=c["bg"])
        self.shell = tk.Frame(self.top, bg=c["paper"])
        self.shell.pack(fill="both", expand=True, padx=14, pady=14)
        self.sidebar_w = self._sidebar_width()
        self.sidebar = tk.Frame(self.shell, width=self.sidebar_w,
                                bg=c["paper2"])
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)
        # The rule between the sidebar and the page, which the workbench draws
        # as the sidebar's right border. Tk has no per-side border, so it is a
        # 1px frame of its own.
        tk.Frame(self.shell, bg=c["border"], width=1).pack(side="left", fill="y")
        self.content = tk.Frame(self.shell, bg=c["paper"])
        self.content.pack(side="left", fill="both", expand=True)

        self._brand_block()

        for _index, (key, label) in enumerate(self.NAV):
            row = tk.Frame(self.sidebar, bg=c["paper2"], cursor="hand2")
            row.pack(fill="x", padx=NAV_ROW_PAD, pady=1)
            # The selected row is marked by a brand rule down its left edge,
            # the way the workbench draws it. A frame, because Tk has no
            # per-side border and the alternative was a canvas per row.
            accent = tk.Frame(row, width=NAV_ACCENT, bg=c["paper2"])
            accent.pack(side="left", fill="y")
            icon = self._nav_icon(row, key)
            icon.pack(side="left", padx=NAV_ICON_BOX[1:], pady=7)
            text = tk.Label(
                row, text=label, font=_f("Segoe UI", 10), anchor="w",
                fg=c["text"], bg=c["paper2"], cursor="hand2",
            )
            text.pack(side="left", fill="x", expand=True, pady=7)
            widgets = [row, accent, icon, text]
            if key == "recovery":
                self.recovery_badge = self._count_pill(row)
                widgets.append(self.recovery_badge)
            elif key == "delivery":
                self.delivery_badge = self._count_pill(row)
                widgets.append(self.delivery_badge)
            elif key == "accuracy":
                self.accuracy_badge = self._count_pill(row)
                widgets.append(self.accuracy_badge)
            for widget in widgets:
                widget.bind("<Button-1>", lambda _e, page=key: self.show_page(page))
            self.nav_rows[key] = (row, icon, text, accent)
        self._update_recovery_badge()
        self._update_delivery_badge()
        self._update_accuracy_badge()
        tk.Label(
            self.sidebar, text="Flow State | offline", font=_f("Segoe UI", 8),
            fg=c["muted"], bg=c["paper2"],
        ).pack(side="bottom", anchor="w", padx=18, pady=16)

        self.header = tk.Frame(self.content, bg=c["paper"], height=108)
        self.header.pack(fill="x")
        self.header.pack_propagate(False)
        # No mark here. The brand sits once, top left in the sidebar; a second
        # F beside the page title was the same brand said twice, and the two
        # were not even the same drawing.
        titles = tk.Frame(self.header, bg=c["paper"])
        titles.pack(side="left", padx=28, pady=(17, 13))
        self.eyebrow = tk.Label(
            titles, text="FLOW STATE", font=_f("Segoe UI Semibold", 8),
            fg=c["muted"], bg=c["paper"],
        )
        self.eyebrow.pack(anchor="w")
        self.title = tk.Label(
            titles, text="", font=_f("Georgia", 19, "bold"),
            fg=c["text"], bg=c["paper"],
        )
        self.title.pack(anchor="w", pady=(2, 4))
        status = tk.Frame(self.header, bg=c["paper"])
        status.pack(side="right", padx=_pad(28, PAGE_PAD), pady=(0, 4))
        self.status_dot = tk.Canvas(
            status, width=10, height=10, bg=c["paper"], highlightthickness=0,
        )
        self.status_dot_item = self.status_dot.create_oval(
            2, 2, 8, 8, fill=c["brand"], outline=""
        )
        self.status_dot.pack(side="left")
        self.status = tk.Label(
            status, text="Starting...", fg=c["brand"], bg=c["paper"],
            font=_f("Segoe UI Semibold", 9),
        )
        self.status.pack(side="left", padx=(5, 0))
        self.set_runtime_status()

        tk.Frame(self.content, bg=c["border"], height=1).pack(fill="x")
        self.page_canvas = tk.Canvas(
            self.content, bg=c["paper"], highlightthickness=0,
        )
        # A bare `tk.Scrollbar` keeps the Windows default: a near-white
        # trough. Against the dark paper that is a 240-grey strip down the
        # full height of every page - the loudest thing in the window, and
        # the one part of it nobody had drawn. Windows draws that classic
        # scrollbar itself and ignores `troughcolor`, so the themed one is
        # the only one that takes the palette. `clam` is the only built-in
        # ttk theme that honours every colour here; nothing else in the Hub
        # is a ttk widget, so switching it affects this scrollbar alone.
        self.scrollbar = ttk.Scrollbar(
            self.content, orient="vertical", command=self.page_canvas.yview,
            style=self._scroll_style,
        )
        self.page_canvas.configure(yscrollcommand=self.scrollbar.set)
        self.scrollbar.pack(side="right", fill="y")
        self.page_canvas.pack(fill="both", expand=True)
        self.page_canvas.bind("<Configure>", self._on_canvas_configure)
        self.page_canvas.bind_all("<MouseWheel>", self._on_mousewheel)

        self.footer = tk.Frame(self.content, bg=c["paper"], height=58)
        self.footer.pack(fill="x", side="bottom")
        self.footer.pack_propagate(False)
        tk.Frame(self.footer, bg=c["border"], height=1).pack(fill="x")
        self.save_button = self._button(
            self.footer, "Save changes", self.save_settings, primary=True,
        )
        self.save_button.pack(side="right", padx=(8, 28), pady=11)
        self._button(self.footer, "Reset page", self.show_current).pack(
            side="right", pady=11
        )

    def _sidebar_width(self):
        """How wide the sidebar has to be, in the fonts this machine has.

        `SIDEBAR_W` is a floor, not the answer. It was tuned at 170 against
        substituted fonts, and on Windows - where Segoe UI and Georgia are
        real and wider - 170 does not hold the content: the wordmark left so
        little room that the badge was shrunk under its own floor and dropped
        entirely, and "Delivery queue" was cut to "Delivery qu" with its count
        sliced in half.

        Neither is an acceptable way to lose. Shaving type overrides a tuned
        decision, and quietly deleting the brand mark is worse. So the width
        is measured from what actually has to fit and the floor is only a
        floor. Everything inside can then be drawn at its intended size."""
        pad = _pad(18, PAGE_PAD)
        title = tkfont.Font(root=self.top, font=_f("Georgia", 13, "bold"))
        sub = tkfont.Font(root=self.top, font=_f("Segoe UI Semibold", 8))
        brand = (2 * pad + BRAND_MARK + BRAND_GAP
                 + max(title.measure("Flow State"),
                       sub.measure("LOCAL DICTATION")))

        label = tkfont.Font(root=self.top, font=_f("Segoe UI Semibold", 10))
        count = tkfont.Font(root=self.top, font=_f("Segoe UI Semibold", 8))
        nav = (2 * NAV_ROW_PAD + sum(NAV_ICON_BOX) + sum(NAV_BADGE_GAP)
               + 2 * NAV_BADGE_PAD + count.measure("99")
               + max(label.measure(text) for _key, text in self.NAV))

        footer = tkfont.Font(root=self.top, font=_f("Segoe UI", 8))
        foot = 2 * 18 + footer.measure("Flow State | offline")
        return max(SIDEBAR_W, brand, nav, foot)

    def _brand_block(self):
        """The stylized F, then the wordmark beside it.

        The mark is the pill's badge - the holofoil F on its obsidian crystal -
        cut from the same art the overlay draws, so the two cannot drift
        apart. It replaces a Bodoni "F" set in type, which was never the same
        mark and which clipped on Windows besides.

        The type is not resized to make things fit. The mark is an image, so
        its width is whatever this asks for: when the sidebar is tight the
        mark gives up pixels and the words keep theirs. That is the right way
        round - the wordmark is the thing you read."""
        c = self.colors
        pad = _pad(18, PAGE_PAD)
        title = tkfont.Font(root=self.top, font=_f("Georgia", 13, "bold"))
        sub = tkfont.Font(root=self.top, font=_f("Segoe UI Semibold", 8))

        brand = tk.Frame(self.sidebar, bg=c["paper2"])
        brand.pack(fill="x", padx=pad, pady=(18, 24))
        self._brand_mark = self._badge_photo(BRAND_MARK)
        if self._brand_mark is not None:
            tk.Label(
                brand, image=self._brand_mark, bd=0, bg=c["paper2"],
            ).pack(side="left")
        name = tk.Frame(brand, bg=c["paper2"])
        name.pack(side="left", padx=(BRAND_GAP, 0), pady=(2, 0))
        tk.Label(
            name, text="Flow State", font=title, anchor="w",
            fg=c["text"], bg=c["paper2"],
        ).pack(anchor="w", fill="x", pady=(0, 2))
        tk.Label(
            name, text="LOCAL DICTATION", font=sub, anchor="w",
            fg=c["muted"], bg=c["paper2"],
        ).pack(anchor="w", fill="x")

    def _pixel_scale(self):
        """Device pixels per logical pixel: 1.0 at 96 DPI, 1.5 at 144.

        The platform layer is asked directly, because Tk's own `scaling`
        reports 1.333 on most Windows setups no matter what the display is
        actually set to. Trusting it means never detecting a scaled display at
        all, which is why the first attempt at this changed nothing on a 150%
        screen."""
        try:
            # sanity-checked rather than trusted: a platform that cannot
            # answer returns None, and a bad answer here would silently
            # resize the mark
            dpi = PLATFORM.window_dpi(self.top.winfo_id())
            if dpi is not None:
                dpi = int(dpi)
                if 48 <= dpi <= 480:
                    return min(4.0, max(1.0, dpi / 96.0))
        except (AttributeError, OSError, TypeError, ValueError, tk.TclError):
            pass                             # platform cannot say
        try:
            points = float(self.top.tk.call("tk", "scaling"))
        except (tk.TclError, ValueError):
            return 1.0
        return min(4.0, max(1.0, points / (96.0 / 72.0)))

    def _badge_photo(self, size):
        """The pill's badge as a Tk image, flattened onto the sidebar's paper.

        Flattened rather than kept transparent because a Tk label cannot show
        what sits behind a partly transparent pixel, and the badge's rim is
        soft. Returns None without Pillow or without the art, which leaves the
        wordmark to stand on its own.

        Asked for in device pixels, not logical ones. Tk scales type by the
        display's DPI and never scales a PhotoImage, so on a 150% display a
        34px badge is drawn 34 physical pixels wide next to type that grew by
        half - smaller than intended, and carrying a third less detail than
        the screen could show. Rendering it at the real density fixes both,
        and costs nothing at 100% where the factor is 1."""
        image = flow_pill.build_badge_image(
            round(size * self._pixel_scale()), self.app.THEME,
            self.app.ASSETS_DIR, self.colors["paper2"])
        if image is None:
            return None
        try:
            return ImageTk.PhotoImage(image, master=self.top)
        except (tk.TclError, ValueError):
            return None

    def _nav_icon(self, parent, key):
        """The sidebar's glyph set.

        One stroke weight, one optical box, round caps and joins - drawn as a
        family rather than twelve one-off sketches. Nothing reaches the canvas
        edge, so the icons sit on a common baseline with the labels."""
        c = self.colors
        icon = tk.Canvas(
            parent, width=NAV_ICON_BOX[0], height=18, bg=c["paper2"],
            highlightthickness=0,
        )
        color = c["muted"]
        weight = 1.4

        def line(*points, width=weight):
            icon.create_line(*points, fill=color, width=width,
                             capstyle="round", joinstyle="round")

        def oval(x0, y0, x1, y1, width=weight, fill=""):
            icon.create_oval(x0, y0, x1, y1, outline=color, width=width,
                             fill=fill)

        def shape(*points, width=weight, solid=False):
            icon.create_polygon(
                *points, fill=color if solid else "",
                outline="" if solid else color,
                width=0 if solid else width, joinstyle="round",
            )

        if key == "history":                       # clock
            oval(3, 3, 15, 15)
            line(9, 5.6, 9, 9.2, 11.9, 10.9)
        elif key == "recovery":                    # step back
            icon.create_arc(3.8, 3.8, 14.2, 14.2, start=70, extent=270,
                            style=tk.ARC, outline=color, width=weight)
            shape(10.6, 1.2, 16.0, 4.0, 10.8, 7.0, solid=True)
        elif key == "delivery":                    # paper plane
            shape(2.6, 9.0, 15.6, 3.2, 10.2, 15.2, 8.4, 10.2)
            line(2.6, 9.0, 8.4, 10.2)
        elif key == "dictionary":                  # open book
            line(9, 5.0, 9, 14.6)
            shape(9, 5.0, 3.0, 3.6, 3.0, 13.2, 9, 14.6)
            shape(9, 5.0, 15.0, 3.6, 15.0, 13.2, 9, 14.6)
        elif key == "accuracy":                    # target
            oval(2.8, 2.8, 15.2, 15.2)
            oval(6.4, 6.4, 11.6, 11.6, width=1.2)
            oval(8.2, 8.2, 9.8, 9.8, width=0, fill=color)
        elif key == "general":                     # sliders
            for y, knob in ((5.4, 11.4), (9.0, 6.6), (12.6, 10.2)):
                line(3.0, y, 15.0, y, width=1.2)
                oval(knob - 1.7, y - 1.7, knob + 1.7, y + 1.7,
                     width=0, fill=color)
        elif key == "dictation":                   # microphone
            icon.create_oval(6.8, 2.6, 11.2, 10.0, outline=color,
                             width=weight)
            icon.create_arc(4.4, 5.0, 13.6, 13.4, start=180, extent=180,
                            style=tk.ARC, outline=color, width=weight)
            line(9, 11.6, 9, 14.4)
            line(6.4, 15.2, 11.6, 15.2)
        elif key == "audio":                       # levels
            for x, height in ((3.4, 5), (6.2, 11), (9.0, 15),
                              (11.8, 8), (14.6, 4)):
                line(x, 9 - height / 2, x, 9 + height / 2, width=1.5)
        elif key == "appearance":                  # day and night
            oval(3, 3, 15, 15)
            icon.create_arc(3, 3, 15, 15, start=90, extent=180,
                            style=tk.PIESLICE, fill=color, outline="")
        elif key == "privacy":                     # shield
            shape(9, 2.4, 14.8, 5.2, 13.9, 11.6, 9, 15.6,
                  4.1, 11.6, 3.2, 5.2)
            oval(7.8, 7.0, 10.2, 9.4, width=0, fill=color)
            line(9, 9.0, 9, 11.4, width=1.6)
        elif key == "files":                       # folder
            shape(2.8, 14.4, 2.8, 4.6, 7.4, 4.6, 8.9, 6.8,
                  15.2, 6.8, 15.2, 14.4)
        else:                                      # statistics
            line(3.0, 15.0, 15.0, 15.0, width=1.2)
            for x, top in ((4.6, 10.4), (8.2, 6.2), (11.8, 8.6)):
                icon.create_rectangle(x, top, x + 2.6, 15.0,
                                      outline=color, width=1.2)
        return icon

    def _scrollbar_style(self, c):
        """Name a scrollbar drawn in the Hub's own colours.

        Set before a single widget exists: switching the ttk theme fires
        `ttk::ThemeChanged` and relays the whole window out, so doing it
        later would measure the sidebar under one theme and draw it under
        another."""
        style = ttk.Style(self.top)
        try:
            style.theme_use("clam")
        except tk.TclError:                       # no clam: keep the default
            return "Vertical.TScrollbar"
        name = "Flow.Vertical.TScrollbar"
        style.configure(
            name, background=c["border"], troughcolor=c["paper2"],
            bordercolor=c["paper2"], arrowcolor=c["muted"],
            darkcolor=c["paper2"], lightcolor=c["paper2"],
            gripcount=0, relief="flat", arrowsize=12, width=11,
        )
        style.map(name, background=[("active", c["muted"])])
        return name

    def _on_canvas_configure(self, event):
        if self._scroll_window:
            self.page_canvas.itemconfigure(self._scroll_window, width=event.width)
        self._draw_grid(event.width, max(event.height, 1200))

    def _draw_grid(self, width, height):
        self.page_canvas.delete("grid")
        c = self.colors
        for x in range(GRID_STEP, int(width), GRID_STEP):
            color = c["major"] if x % GRID_MAJOR == 0 else c["grid"]
            self.page_canvas.create_line(x, 0, x, height, fill=color, tags="grid")
        for y in range(GRID_STEP, int(height), GRID_STEP):
            color = c["major"] if y % GRID_MAJOR == 0 else c["grid"]
            self.page_canvas.create_line(0, y, width, y, fill=color, tags="grid")
        self.page_canvas.tag_lower("grid")

    def _on_mousewheel(self, event):
        if self.top.winfo_viewable():
            self.page_canvas.yview_scroll(int(-event.delta / 120), "units")

    def _clear_page(self):
        self.page_canvas.delete("all")
        self.page = tk.Frame(self.page_canvas, bg=self.colors["paper"])
        self._scroll_window = self.page_canvas.create_window(
            0, 0, anchor="nw", window=self.page,
        )
        self.page.bind(
            "<Configure>",
            lambda _e: self.page_canvas.configure(
                scrollregion=self.page_canvas.bbox("all")
            ),
        )
        for x in range(GRID_STEP, 880, GRID_STEP):
            color = (self.colors["major"] if x % GRID_MAJOR == 0
                     else self.colors["grid"])
            tk.Frame(self.page, bg=color, width=1).place(x=x, y=0, relheight=1)
        for y in range(GRID_STEP, 1500, GRID_STEP):
            color = (self.colors["major"] if y % GRID_MAJOR == 0
                     else self.colors["grid"])
            tk.Frame(self.page, bg=color, height=1).place(x=0, y=y, relwidth=1)

    def _card(self, host):
        """Draw a section's rounded card behind its content.

        A `tk.Frame` has square corners and no way to round them, so the card
        is a canvas underneath: paper fill, rounded outline. It can be opaque
        because the page behind it is the same flat paper - the graph rules
        are separate 1px widgets stacked below the sections, so a square
        section was already covering them. Nothing is lost by filling the
        corners; only the border changes shape."""
        c = self.colors
        card = tk.Canvas(host, bg=c["paper"], highlightthickness=0, bd=0)
        card.place(x=0, y=0, relwidth=1, relheight=1)

        def paint(_event=None):
            card.delete("card")
            w, h = host.winfo_width(), host.winfo_height()
            if w < 4 or h < 4:
                return
            _round_rect(card, 0.5, 0.5, w - 1.5, h - 1.5, SECTION_RADIUS,
                        fill=c["paper"], outline=c["border"], width=1,
                        tags="card")

        host.bind("<Configure>", paint, add="+")
        return card

    def _section(self, title, note=""):
        c = self.colors
        holder = tk.Frame(self.page, bg=c["paper"])
        holder.pack(fill="x", padx=_pad(28, PAGE_PAD),
                    pady=(0, _pad(16, SECTION_GAP)))
        self._card(holder)
        section = tk.Frame(holder, bg=c["paper"])
        section.pack(fill="x", padx=SECTION_INSET, pady=SECTION_INSET)
        tk.Label(
            section, text=title, font=_f("Segoe UI Semibold", 11),
            fg=c["text"], bg=c["paper"],
        ).pack(anchor="w", padx=16, pady=(15, 4 if note else 12))
        if note:
            tk.Label(
                section, text=note, font=_f("Segoe UI", 9),
                fg=c["muted"], bg=c["paper"], anchor="w", justify="left",
            ).pack(fill="x", padx=16, pady=(0, 8))
        return section

    def _row(self, section, title, help_text="", control_factory=None):
        """One setting. Rows after the first carry a hairline above them.

        The workbench separates rows with `.hub-row + .hub-row` rather than
        boxing each one, so the rule belongs to the gap and not to the row -
        which is why the first row in a section does not get one."""
        c = self.colors
        if getattr(section, "_has_row", False):
            tk.Frame(section, bg=c["border"], height=1).pack(
                fill="x", padx=_pad(16, PAGE_PAD))
        section._has_row = True
        row = tk.Frame(section, bg=c["paper"])
        row.pack(fill="x", padx=_pad(16, PAGE_PAD), pady=_pad(8, ROW_PAD))
        copy = tk.Frame(row, bg=c["paper"])
        copy.pack(side="left", fill="x", expand=True)
        tk.Label(
            copy, text=title, font=_f("Segoe UI Semibold", 9),
            fg=c["text"], bg=c["paper"], anchor="w",
        ).pack(fill="x")
        if help_text:
            tk.Label(
                copy, text=help_text, font=_f("Segoe UI", 8),
                fg=c["muted"], bg=c["paper"], anchor="w", justify="left",
                wraplength=320,
            ).pack(fill="x", pady=(2, 0))
        if control_factory is not None:
            copy.pack_forget()
            host = tk.Frame(row, bg=c["paper"])
            control = control_factory(host)
            control.pack()
            host.pack(side="right", padx=(16, 0))
            copy.pack(side="left", fill="x", expand=True)
        return row

    def _entry(self, parent, variable, width=22):
        c = self.colors
        return tk.Entry(
            parent, textvariable=variable, width=width, font=_f("Segoe UI", 9),
            bg=c["paper2"], fg=c["text"], insertbackground=c["text"],
            relief="flat", highlightthickness=1,
            highlightbackground=c["border"], highlightcolor=c["brand"],
        )

    def _choice(self, parent, variable, choices, width=16):
        c = self.colors
        menu = tk.OptionMenu(parent, variable, *choices)
        menu.configure(
            width=width, anchor="w", font=_f("Segoe UI", 9), bg=c["paper2"],
            fg=c["text"], activebackground=c["border"], relief="flat",
            highlightthickness=1, highlightbackground=c["border"],
        )
        menu["menu"].configure(bg=c["paper"], fg=c["text"], font=_f("Segoe UI", 9))
        return menu

    def _button(self, parent, text, command, primary=False, danger=False):
        c = self.colors
        fg = c["paper"] if primary else c["danger"] if danger else c["text"]
        bg = c["brand"] if primary else c["paper2"]
        return tk.Button(
            parent, text=text, command=command, font=_f("Segoe UI Semibold", 9),
            fg=fg, bg=bg, activeforeground=fg, activebackground=bg,
            relief="flat", bd=0, padx=13, pady=7, cursor="hand2",
            highlightthickness=1, highlightbackground=c["border"],
        )

    def _intro(self, text):
        tk.Label(
            self.page, text=text, font=_f("Segoe UI", 10), fg=self.colors["muted"],
            bg=self.colors["paper"], anchor="w", justify="left", wraplength=650,
        ).pack(fill="x", padx=_pad(28, PAGE_PAD), pady=(22, 18))

    def show(self):
        self.show_current()
        self.top.deiconify()
        self.top.lift()

    def show_current(self):
        self.show_page(self.current_page)

    def _count_pill(self, row):
        """A nav count drawn as a rounded pill, the shape the workbench shows.

        A canvas rather than a label: Tk labels are rectangles and the count
        was shipping as a hard-edged block. It sizes itself to its text in
        `_show_badge`, since a two-digit count is wider than a one-digit one
        and a fixed width would either clip or float."""
        pill = tk.Canvas(row, height=NAV_BADGE_H, bg=self.colors["paper2"],
                         highlightthickness=0, cursor="hand2")
        pill.bind("<Button-1>", lambda _e: None)
        return pill

    def _show_badge(self, badge, key, count):
        """Draw a nav count, or take it away.

        It is packed `before` the row's label because pack hands out space in
        packing order and the label expands: a badge added afterwards gets
        only what the label leaves, which on a tight row was seven pixels of
        the twenty a two-digit count needs. Ordering it ahead of the label
        means a row that runs out of room truncates its text - visible, and
        the right thing to lose - rather than silently dropping the count."""
        if not (badge and badge.winfo_exists()):
            return
        if not count:
            badge.pack_forget()
            return
        text = str(count)
        font = _f("Segoe UI Semibold", 8)
        width = (tkfont.Font(root=self.top, font=font).measure(text)
                 + 2 * NAV_BADGE_PAD)
        row_bg = self.nav_rows[key][0].cget("bg")
        badge.configure(width=width, bg=row_bg)
        badge.delete("all")
        _round_rect(badge, 0, 0, width - 1, NAV_BADGE_H - 1,
                    (NAV_BADGE_H - 1) // 2, fill=self.colors["brand"],
                    outline="")
        badge.create_text(width / 2.0, NAV_BADGE_H / 2.0, text=text,
                          font=font, fill=self.colors["paper"])
        badge.pack(side="right", padx=NAV_BADGE_GAP, pady=6,
                   before=self.nav_rows[key][2])

    def _recovery_rows(self):
        # Retrying or removing a still-open journal would lose its late words.
        active = getattr(self.app, "recovery_session", None)
        pending = getattr(self.app, "pending_flush", None)
        if pending is not None and pending.is_set():
            active = None
        return [row for row in self.app.RECOVERY.orphans()
                if not active or row.get("id") != active]

    def _update_recovery_badge(self, count=None):
        if count is None:
            try:
                count = len(self._recovery_rows())
            except (OSError, ValueError):
                count = 0
        self._show_badge(self.recovery_badge, "recovery", count)

    def _update_delivery_badge(self, count=None):
        if count is None:
            try:
                count = len(self.app.DELIVERY.read())
            except (OSError, ValueError):
                count = 0
        self._show_badge(self.delivery_badge, "delivery", count)

    def _update_accuracy_badge(self, count=None):
        if count is None:
            try:
                pending = self.app.CORRECTIONS.read("pending")
                if self.app.CORRECTION_MODE == "after_2_matches":
                    pending = [
                        item for item in pending
                        if int(item.get("matches", 0)) >= 2
                    ]
                count = len(pending)
            except (OSError, ValueError):
                count = 0
        self._show_badge(self.accuracy_badge, "accuracy", count)
    def show_page(self, key):
        self.current_page = key
        for page, (row, icon, label, accent) in self.nav_rows.items():
            active = page == key
            bg = self.colors["paper"] if active else self.colors["paper2"]
            fg = self.colors["brand"] if active else self.colors["text"]
            row.configure(bg=bg)
            icon.configure(bg=bg)
            accent.configure(bg=self.colors["brand"] if active else bg)
            label.configure(
                bg=bg, fg=fg,
                font=_f("Segoe UI Semibold" if active else "Segoe UI", 10))
        title = dict(self.NAV)[key]
        if key == "delivery":
            eyebrow = "SAFE INSERTION"
        elif key == "recovery":
            eyebrow = "LOCAL SAFETY"
        elif key == "accuracy":
            eyebrow = "PERSONAL INTELLIGENCE"
        elif key in ("history", "dictionary"):
            eyebrow = "FLOW STATE"
        else:
            eyebrow = "SETTINGS"
        self.eyebrow.configure(text=eyebrow)
        self.title.configure(text=title)
        self.set_runtime_status()
        self._clear_page()
        renderer = getattr(self, "_page_" + key)
        renderer()
        self.page_canvas.yview_moveto(0)

    def _page_accuracy(self):
        self._intro(
            "Review what Flow State learned and compare engines only after your own corrections create a fair baseline."
        )
        try:
            stats = self.app.CORRECTIONS.stats()
            pending = self.app.CORRECTIONS.read("pending")
            mode = CORRECTION_MODE_VALUES.get(
                self.correction_mode_var.get(), "always_review"
            )
            if mode == "after_2_matches":
                pending = [
                    item for item in pending
                    if int(item.get("matches", 0)) >= 2
                ]
            approved = self.app.CORRECTIONS.read("approved")
            history = self.app.HISTORY.read()
        except (OSError, ValueError) as exc:
            section = self._section("Accuracy data could not be opened")
            tk.Label(
                section, text=str(exc), font=_f("Segoe UI", 9),
                fg=self.colors["danger"], bg=self.colors["paper"],
            ).pack(anchor="w", padx=16, pady=(0, 14))
            return

        recordings = [item for item in history if item.get("audio_path")]
        corrected = [
            item for item in recordings
            if str(item.get("corrected", "")).strip()
        ]
        summary = self._section(
            "Correction memory",
            "Nothing changes Flow State's output until a correction is approved.",
        )
        for title, value, note in (
            ("Recordings ready", len(recordings), "Available for a private baseline"),
            ("Needs review", len(pending), "Detected edits waiting for you"),
            ("Corrected labels", len(corrected), "12 needed for a useful comparison"),
        ):
            self._row(
                summary, title, note,
                lambda host, value=value: tk.Label(
                    host, text=str(value), font=_f("Georgia", 14, "bold"),
                    fg=self.colors["brand"], bg=self.colors["paper"],
                ),
            )

        review = self._section(
            "Learned corrections",
            "Approve a pair once, or reject it permanently.",
        )
        if not pending:
            tk.Label(
                review, text="No corrections are waiting for review.",
                font=_f("Segoe UI", 9), fg=self.colors["muted"],
                bg=self.colors["paper"],
            ).pack(anchor="w", padx=16, pady=(2, 14))
        for item in pending:
            card = tk.Frame(
                review, bg=self.colors["paper2"], highlightthickness=1,
                highlightbackground=self.colors["border"],
            )
            card.pack(fill="x", padx=16, pady=(3, 7))
            copy = tk.Frame(card, bg=self.colors["paper2"])
            copy.pack(side="left", fill="x", expand=True, padx=12, pady=10)
            tk.Label(
                copy,
                text=f"{item['spoken']}  ->  {item['replacement']}",
                font=_f("Segoe UI Semibold", 10), fg=self.colors["text"],
                bg=self.colors["paper2"], anchor="w", justify="left",
                wraplength=390,
            ).pack(fill="x")
            tk.Label(
                copy,
                text=f"Seen {int(item.get('matches', 1))} time(s)",
                font=_f("Segoe UI", 8), fg=self.colors["muted"],
                bg=self.colors["paper2"], anchor="w",
            ).pack(fill="x", pady=(3, 0))
            actions = tk.Frame(card, bg=self.colors["paper2"])
            actions.pack(side="right", padx=10)
            self._button(
                actions, "Approve",
                lambda correction_id=item["id"]: self.review_correction(
                    correction_id, "approved"
                ),
                primary=True,
            ).pack(side="left", padx=(0, 5))
            self._button(
                actions, "Reject",
                lambda correction_id=item["id"]: self.review_correction(
                    correction_id, "rejected"
                ),
                danger=True,
            ).pack(side="left")

        if approved:
            learned = self._section("Approved memory")
            for item in approved[:8]:
                self._row(
                    learned,
                    f"{item['spoken']}  ->  {item['replacement']}",
                    f"Confirmed {int(item.get('matches', 1))} time(s)",
                )

        lab = self._section(
            "Personal Accuracy Lab",
            "The same corrected recordings will test every engine with the same cleanup.",
        )
        remaining = max(0, 12 - len(corrected))
        if remaining:
            lab_message = f"Correct {remaining} more saved recording(s) to unlock a trustworthy comparison."
        else:
            lab_message = "Baseline ready. Candidate engines can now be compared without guessing."
        tk.Label(
            lab, text=lab_message, font=_f("Segoe UI Semibold", 9),
            fg=self.colors["brand"], bg=self.colors["paper"],
            anchor="w", justify="left", wraplength=560,
        ).pack(fill="x", padx=16, pady=(4, 10))
        for engine, state in (
            ("Moonshine Base", "Current - installed"),
            ("Parakeet", "Candidate - not downloaded"),
            ("Whisper", "Candidate - benchmark after baseline"),
        ):
            self._row(lab, engine, state)
        self._button(
            lab, "Review history", lambda: self.show_page("history"), primary=True,
        ).pack(anchor="e", padx=16, pady=(4, 14))

        mode = self._section(
            "Approval mode",
            "Automatic watching is read-only, limited to the exact field Flow State just used, and stops after 12 seconds.",
        )
        self._row(
            mode, "When a correction repeats", "Always review is the safest default.",
            lambda host: self._choice(
                host,
                self.correction_mode_var,
                list(CORRECTION_MODE_VALUES),
                18,
            ),
        )
        self._update_accuracy_badge(len(pending))

    def review_correction(self, correction_id, status):
        try:
            changed = self.app.CORRECTIONS.set_status(correction_id, status)
        except (OSError, ValueError) as exc:
            self.flash("Correction review failed: " + str(exc))
            return
        self.flash("Correction approved" if status == "approved" else "Correction rejected")
        if changed:
            self.show_current()
    def _page_general(self):
        self._intro("Control how Flow State starts, listens, and inserts text.")
        section = self._section("Startup", "Keep Flow State ready without opening a full window.")
        self._row(section, "Start at login", "Launch quietly in the system tray.",
                  lambda host: Switch(host, self.autostart_var, self.colors))
        self._row(section, "Open Hub at startup", "Show this window after Flow State launches.",
                  lambda host: Switch(host, self.open_hub_var, self.colors))
        section = self._section("Shortcuts", "Click a field and type a keyboard combination.")
        self._row(section, "Hold or tap to dictate", "Release to finish, or tap for silence detection.",
                  lambda host: self._entry(host, self.hotkey_var))
        self._row(section, "Continuous dictation", "Keeps listening until pressed again.",
                  lambda host: self._entry(host, self.continuous_hotkey_var))
        self._row(section, "Pause or resume", "Keeps the same continuous session open.",
                  lambda host: self._entry(host, self.pause_hotkey_var))
        self._row(section, "Selected-text command", "Select text, press once, speak, then press again.",
                  lambda host: self._entry(host, self.command_hotkey_var))
        self._row(section, "Undo latest insertion", "Only works in the same untouched target window.",
                  lambda host: self._entry(host, self.undo_hotkey_var))
        self._row(section, "Redo latest insertion", "Restores the exact Flow State text without recording again.",
                  lambda host: self._entry(host, self.redo_hotkey_var))
        section = self._section("Text insertion")
        self._row(section, "Insert using", "Paste is fastest; typing works in more apps.",
                  lambda host: self._choice(host, self.inject_var, ["paste", "type"]))

    def _page_dictation(self):
        self._intro("Choose recognition, cleanup, timing, and per-app writing behavior.")
        section = self._section("Processing")
        self._row(section, "Speech engine", "Moonshine is fast English; Whisper supports more languages.",
                  lambda host: self._choice(host, self.engine_var, ["moonshine", "whisper"]))
        self._row(section, "Polish", "Removes false starts, formats lists, and applies profiles.",
                  lambda host: Switch(host, self.polish_var, self.colors))
        self._row(section, "Verbatim", "Keep exact recognized words with no cleanup.",
                  lambda host: Switch(host, self.verbatim_var, self.colors))
        self._row(section, "Writing profile", "Auto follows the foreground app.",
                  lambda host: self._choice(
                      host, self.profile_var,
                      ["auto", "default", "messages", "email", "notes", "coding"],
                  ))
        section = self._section("Timing")
        self._row(section, "Silence before stopping", "Seconds after tap-to-dictate; 0 disables.",
                  lambda host: self._entry(host, self.auto_stop_var, 10))
        self._row(section, "Maximum recording", "Safety limit for hold/tap mode.",
                  lambda host: self._entry(host, self.max_record_var, 10))

    def _page_audio(self):
        self._intro("Choose and test the microphone Flow State listens to.")
        self.mic_map = {"System default": None}
        selected_label = "System default"
        for index, name in self.app.available_microphones():
            label = f"{name} [{index}]"
            self.mic_map[label] = index
            if index == self.app.MICROPHONE:
                selected_label = label
        self.mic_var.set(selected_label)
        section = self._section("Microphone")
        self._row(section, "Input device", "Flow State keeps this device when available.",
                  lambda host: self._choice(host, self.mic_var, list(self.mic_map), 34))

        def audio_controls(host):
            buttons = tk.Frame(host, bg=self.colors["paper"])
            self._button(buttons, "Test microphone", self.test_microphone).pack(side="left")
            self.meter = tk.Canvas(
                buttons, width=150, height=10, bg=self.colors["paper2"],
                highlightthickness=1, highlightbackground=self.colors["border"],
            )
            self.meter.pack(side="left", padx=(10, 0))
            return buttons

        self._row(
            section, "Input level", "A short local test; no audio is saved.",
            audio_controls,
        )
        self._row(section, "Sound cues", "Quiet start and stop chimes.",
                  lambda host: Switch(host, self.sound_var, self.colors))

    def test_microphone(self):
        if not self.engine_ready():
            return
        device = self.mic_map.get(self.mic_var.get())
        self.flash("Listening for 1 second...")

        def work():
            try:
                audio = self.app.sd.rec(
                    int(self.app.SAMPLE_RATE),
                    samplerate=self.app.SAMPLE_RATE,
                    channels=1,
                    dtype="float32",
                    device=device,
                )
                self.app.sd.wait()
                level = min(1.0, float(np.sqrt(np.mean(audio ** 2))) * 12)
                self.post_ui(lambda: self._show_meter(level))
            except Exception as exc:
                self.post_ui(
                    lambda error=str(exc): self.flash(
                        "Microphone test failed: " + error
                    ),
                )

        threading.Thread(target=work, daemon=True).start()

    def _show_meter(self, level):
        if not getattr(self, "meter", None) or not self.meter.winfo_exists():
            return
        self.meter.delete("all")
        color = self.colors["success"] if level > 0.05 else self.colors["danger"]
        self.meter.create_rectangle(0, 0, int(150 * level), 10, fill=color, outline="")
        self.flash("Microphone heard you" if level > 0.05 else "No voice detected")

    def _icon_family_sample(self, host):
        frame = tk.Frame(host, bg=self.colors["paper"])
        self._appearance_images = []
        for path, label in (
            (self.app.ICON_FILE, "Desktop + Hub"),
            (self.app.TRAY_ICON_FILE, "Tray"),
        ):
            item = tk.Frame(frame, bg=self.colors["paper"])
            item.pack(side="left", padx=(0, 16))
            try:
                with Image.open(path) as source:
                    image = source.convert("RGBA").resize(
                        (32, 32),
                        Image.Resampling.LANCZOS,
                    )
                photo = ImageTk.PhotoImage(image, master=self.top)
                self._appearance_images.append(photo)
                tk.Label(
                    item, image=photo, bg=self.colors["paper"],
                    borderwidth=0,
                ).pack(side="left")
            except (OSError, tk.TclError):
                tk.Label(
                    item, text="F", width=2,
                    font=_f("Bodoni MT Black", 16, "bold"),
                    fg=self.colors["brand"], bg=self.colors["paper"],
                ).pack(side="left")
            tk.Label(
                item, text=label, font=_f("Segoe UI Semibold", 8),
                fg=self.colors["muted"], bg=self.colors["paper"],
            ).pack(side="left", padx=(6, 0))
        return frame

    def _pill_sizes(self):
        """The sizes this control may offer.

        Kariim's floor, `flow.PILL_FLOOR`, is applied here and not merely
        assumed from what `PILL_SIZES` happens to contain: his word on
        2026-09-03 was "stop me shrinking the pill below my size", and a
        control that offers a smaller one is the thing that has to be shut,
        whatever a later edit puts in the table. Below the floor the
        waveform's clearance from the F badge rounds to under a pixel.
        """
        sizes = dict(getattr(self.app, "PILL_SIZES", {"medium": (150, 23)}))
        floor = getattr(self.app, "PILL_FLOOR", (150, 23))
        allowed = [name for name, (w, h) in sizes.items()
                   if w >= floor[0] and h >= floor[1]]
        return allowed or ["medium"]

    def _pill_preview(self, host):
        """The real pill, drawn by the same code the overlay uses, animating
        the selected style off a canned level pattern."""
        preview = PillPreview(host, self.theme_var, self.wave_style_var,
                              self.app, self.colors)
        self.pill_preview = preview
        return preview

    def _page_appearance(self):
        self._intro("Keep the paper-and-ink identity while tuning the Hub and floating pill.")
        section = self._section("Hub")
        self._row(
            section, "Theme",
            "Light drafting paper or charcoal night paper. The floating pill "
            "follows the same choice.",
            lambda host: self._choice(host, self.theme_var, ["light", "dark"]),
        )
        section = self._section("Flow pill")
        self._row(section, "Fade when idle", "Seconds before the pill hides.",
                  lambda host: self._entry(host, self.fade_var, 10))
        self._row(
            section, "Waveform style",
            "How your voice is drawn inside the pill. Every style reads the "
            "same six octave bands.",
            lambda host: self._choice(
                host, self.wave_style_var, list(flow_pill.STYLE_LABELS), 18),
        )
        self._row(
            section, "Size",
            "How much desktop the floating pill takes up. Three drawn sizes; "
            "the waveform keeps its clearance from the F badge at every one.",
            lambda host: self._choice(
                host, self.pill_size_var, self._pill_sizes(), 14),
        )
        self._row(section, "Preview",
                  "The pill exactly as it floats, with the selected style running.",
                  self._pill_preview)
        if PLATFORM.name.startswith("linux"):
            def positions(host):
                choices = {"Bottom center": "bottom-center", "Bottom left": "bottom-left",
                           "Bottom right": "bottom-right", "Top center": "top-center"}
                selected = tk.StringVar(host, value="Choose position")
                control = self._choice(host, selected, list(choices), 18)
                selected.trace_add("write", lambda *_: self.app.ui_events.put(
                    ("pill_position", choices[selected.get()])))
                return control
            self._row(section, "Screen position", "Move the pill while keeping clicks on your work.", positions)
        tk.Label(
            section,
            text="The pill is the shipped brand art rebuilt at bar size, so the "
                 "F badge and bezel stay crisp; the ring around the badge carries "
                 "recording state. Saving applies the style and theme to the live "
                 "pill without a restart. Its screen position is unchanged.",
            font=_f("Segoe UI", 8), fg=self.colors["muted"], bg=self.colors["paper"],
            justify="left", wraplength=600,
        ).pack(anchor="w", padx=16, pady=(4, 12))
        section = self._section("Icon family")
        self._row(
            section, "Desktop, Hub, and tray",
            "The foreground F and microphone share one polished visual system.",
            self._icon_family_sample,
        )

    def _page_privacy(self):
        self._intro("Flow State remains offline. These controls govern local files only.")
        section = self._section("Local history")
        self._row(section, "Save recording audio", "Enables playback and retry after a failure.",
                  lambda host: Switch(host, self.save_audio_var, self.colors))
        self._row(section, "Delete history after", "Days to retain local entries; 0 keeps forever.",
                  lambda host: self._entry(host, self.retention_var, 10))
        self._row(
            section, "Clear all history",
            "Permanently removes Flow State JSON history and owned recording WAVs.",
            lambda host: self._button(
                host, "Clear history...", self.clear_history, danger=True,
            ),
        )
        self._row(
            section, "Clear learned corrections",
            "Permanently removes pending, approved, and rejected correction pairs.",
            lambda host: self._button(
                host, "Clear learned corrections...",
                self.clear_corrections,
                danger=True,
            ),
        )
        section = self._section("Network")
        self._row(
            section, "Offline processing",
            "Microphone audio, transcripts, profiles, and history stay on this computer.",
            lambda host: tk.Label(
                host, text="Enabled", fg=self.colors["success"],
                bg=self.colors["paper"], font=_f("Segoe UI Semibold", 9),
            ),
        )

    def clear_history(self):
        if not messagebox.askyesno(
            "Clear Flow State history",
            "Permanently remove all saved transcript history and owned recordings?",
            parent=self.top,
        ):
            return
        try:
            count = self.app.HISTORY.clear()
        except (OSError, ValueError) as exc:
            self.flash("History clear failed: " + str(exc))
            return
        self.flash(f"Removed {count} history item(s)")
        if self.current_page == "history":
            self.show_current()

    def clear_corrections(self):
        if not messagebox.askyesno(
            "Clear learned corrections",
            "Permanently remove every learned correction pair? Saved History is not changed.",
            parent=self.top,
        ):
            return
        try:
            count = self.app.CORRECTIONS.clear()
        except (OSError, ValueError) as exc:
            self.flash("Correction clear failed: " + str(exc))
            return
        self.flash(f"Removed {count} correction(s)")
        self._update_accuracy_badge(0)
        if self.current_page == "accuracy":
            self.show_current()

    def _page_dictionary(self):
        self._intro("Recognition words improve casing; replacements expand exact spoken phrases.")
        section = self._section("Recognition vocabulary")
        vocab_path = Path(self.app.BASE_DIR) / "vocabulary.txt"
        vocabulary = []
        try:
            vocabulary = [
                line.strip() for line in vocab_path.read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.startswith("#")
            ]
        except OSError:
            pass
        vocab_list = tk.Listbox(
            section, height=5, font=_f("Segoe UI", 9), bg=self.colors["paper2"],
            fg=self.colors["text"], relief="flat", highlightthickness=1,
            highlightbackground=self.colors["border"],
        )
        for word in vocabulary:
            vocab_list.insert("end", word)
        vocab_list.pack(fill="x", padx=16, pady=(4, 8))
        vocab_var = tk.StringVar()
        controls = tk.Frame(section, bg=self.colors["paper"])
        self._entry(controls, vocab_var, 26).pack(side="left")

        def save_vocab():
            word = vocab_var.get().strip()
            items = [vocab_list.get(i) for i in range(vocab_list.size())]
            if self.save_vocabulary_word(word, items):
                self.show_current()

        self._button(controls, "Add word", save_vocab, primary=True).pack(side="left", padx=8)
        controls.pack(fill="x", padx=16, pady=(0, 12))

        section = self._section("Replacements and snippets")
        self.dictionary_rules = self.app.read_rules(self.app.DICT.path)
        self.rule_list = tk.Listbox(
            section, height=8, font=_f("Segoe UI", 9), bg=self.colors["paper2"],
            fg=self.colors["text"], relief="flat", highlightthickness=1,
            highlightbackground=self.colors["border"],
        )
        for spoken, typed in self.dictionary_rules:
            self.rule_list.insert("end", f"{spoken}  ->  {typed}")
        self.rule_list.pack(fill="x", padx=16, pady=(4, 8))
        say_var, type_var = tk.StringVar(), tk.StringVar()
        controls = tk.Frame(section, bg=self.colors["paper"])
        self._entry(controls, say_var, 18).pack(side="left")
        tk.Label(controls, text="to", bg=self.colors["paper"], fg=self.colors["muted"]).pack(side="left", padx=6)
        self._entry(controls, type_var, 24).pack(side="left")

        def add_rule():
            spoken, typed = say_var.get().strip(), type_var.get().strip()
            if self.save_dictionary_rule(spoken, typed):
                self.show_current()

        def delete_rule():
            selection = self.rule_list.curselection()
            if not selection:
                self.flash("Select a replacement first")
                return
            victim = self.dictionary_rules[selection[0]]
            if self.delete_dictionary_rule(victim):
                self.show_current()

        self._button(controls, "Add", add_rule, primary=True).pack(side="left", padx=7)
        self._button(controls, "Delete", delete_rule, danger=True).pack(side="left")
        controls.pack(fill="x", padx=16, pady=(0, 12))

    def save_vocabulary_word(self, word, items):
        word = str(word).strip()
        if not word:
            self.flash("Enter a word or phrase first")
            return False
        values = [str(item).strip() for item in items if str(item).strip()]
        if word.casefold() not in {item.casefold() for item in values}:
            values.append(word)
        try:
            (Path(self.app.BASE_DIR) / "vocabulary.txt").write_text(
                "# Recognition vocabulary, one exact word or phrase per line.\n"
                + "\n".join(values) + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            self.flash("Vocabulary save failed: " + str(exc))
            return False
        self.flash("Vocabulary saved")
        return True

    def save_dictionary_rule(self, spoken, typed):
        spoken, typed = str(spoken).strip(), str(typed).strip()
        if not spoken or not typed:
            self.flash("Fill in both replacement fields")
            return False
        try:
            rules = [
                rule for rule in self.app.read_rules(self.app.DICT.path)
                if rule[0].casefold() != spoken.casefold()
            ]
            rules.append((spoken, typed))
            self.app.write_rules(self.app.DICT.path, rules)
        except OSError as exc:
            self.flash("Dictionary save failed: " + str(exc))
            return False
        self.flash("Replacement saved")
        return True

    def delete_dictionary_rule(self, victim):
        try:
            rules = [
                rule for rule in self.app.read_rules(self.app.DICT.path)
                if rule != victim
            ]
            self.app.write_rules(self.app.DICT.path, rules)
        except OSError as exc:
            self.flash("Dictionary save failed: " + str(exc))
            return False
        self.flash("Replacement removed")
        return True

    def _page_delivery(self):
        self._intro(
            "Text is held here when Flow State cannot safely deliver it to the intended app."
        )
        try:
            self.delivery_records = self.app.DELIVERY.read()
        except (OSError, ValueError) as exc:
            self.delivery_records = []
            section = self._section("The queue could not be opened")
            tk.Label(
                section, text="Your queued text was left untouched. " + str(exc),
                font=_f("Segoe UI", 9), fg=self.colors["danger"],
                bg=self.colors["paper"], wraplength=580, justify="left",
            ).pack(anchor="w", padx=16, pady=(0, 14))
            self.status.configure(text="Queue unavailable", fg=self.colors["danger"])
            return

        count = len(self.delivery_records)
        self._update_delivery_badge(count)
        self.status.configure(
            text=f"{count} pending" if count else "Ready",
            fg=self.colors["success"],
        )
        if not self.delivery_records:
            section = self._section("Everything was delivered")
            tk.Label(
                section,
                text="Failed or safely held insertions will appear here automatically.",
                font=_f("Segoe UI", 9), fg=self.colors["muted"],
                bg=self.colors["paper"], wraplength=580, justify="left",
            ).pack(anchor="w", padx=16, pady=(0, 14))
            return

        section = self._section(
            "Pending deliveries",
            "Newest first. Queued text is never discarded automatically.",
        )
        body = tk.Frame(section, bg=self.colors["paper"])
        body.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        self.delivery_list = tk.Listbox(
            body, width=31, height=15, font=_f("Segoe UI", 9),
            bg=self.colors["paper2"], fg=self.colors["text"], relief="flat",
            highlightthickness=1, highlightbackground=self.colors["border"],
            selectbackground=self.colors["major"], selectforeground=self.colors["text"],
            activestyle="none",
        )
        self.delivery_list.pack(side="left", fill="both", expand=True)
        for record in self.delivery_records:
            stamp = record.get("timestamp", "").replace("T", " ")[5:16] or "Unknown time"
            target = record.get("target", {})
            name = target.get("title") or target.get("process") or "Unknown app"
            self.delivery_list.insert("end", f"{stamp}  {name[:30]}")

        right = tk.Frame(body, bg=self.colors["paper"])
        right.pack(side="left", fill="both", expand=True, padx=(12, 0))
        tk.Label(
            right, text="QUEUED TEXT", font=_f("Segoe UI Semibold", 8),
            fg=self.colors["muted"], bg=self.colors["paper"],
        ).pack(anchor="w", pady=(0, 5))
        self.delivery_text = tk.Text(
            right, width=39, height=11, wrap="word", font=_f("Segoe UI", 9),
            bg=self.colors["paper2"], fg=self.colors["text"], relief="flat",
            highlightthickness=1, highlightbackground=self.colors["border"],
            padx=9, pady=9,
        )
        self.delivery_text.pack(fill="both", expand=True)
        self.delivery_text.configure(state="disabled")
        self.delivery_meta = tk.Label(
            right, text="", font=_f("Segoe UI", 8), fg=self.colors["muted"],
            bg=self.colors["paper"], anchor="w", wraplength=360, justify="left",
        )
        self.delivery_meta.pack(fill="x", pady=(7, 0))
        buttons = tk.Frame(right, bg=self.colors["paper"])
        buttons.pack(fill="x", pady=(8, 0))
        self._button(buttons, "Copy text", self.copy_delivery).pack(side="left", padx=(0, 6))
        self.delivery_retry_button = self._button(
            buttons, "Retry delivery", self.retry_delivery, primary=True,
        )
        self.delivery_retry_button.pack(side="left", padx=(0, 6))
        self._button(
            buttons, "Remove...", self.delete_delivery, danger=True,
        ).pack(side="left")
        self.delivery_list.bind("<<ListboxSelect>>", self.select_delivery)
        self.delivery_list.selection_set(0)
        self.select_delivery()

    def _selected_delivery(self):
        selection = self.delivery_list.curselection() if hasattr(self, "delivery_list") else ()
        return self.delivery_records[selection[0]] if selection else None

    def select_delivery(self, _event=None):
        record = self._selected_delivery()
        if not record:
            return
        self.delivery_text.configure(state="normal")
        self.delivery_text.delete("1.0", "end")
        self.delivery_text.insert("1.0", record.get("text", ""))
        self.delivery_text.configure(state="disabled")
        target = record.get("target", {})
        name = target.get("title") or target.get("process") or "Unknown app"
        available = bool(self.app.find_delivery_target(target))
        state = "Target available" if available else "Target app is closed"
        self.delivery_meta.configure(
            text=f"{state}  |  {name}  |  {record.get('reason', 'delivery failed')}"
        )
        self.delivery_retry_button.configure(state="normal" if available else "disabled")

    def copy_delivery(self):
        record = self._selected_delivery()
        if record and record.get("text"):
            self.safe_copy(record["text"], "Queued text copied")

    def retry_delivery(self):
        record = self._selected_delivery()
        if not record:
            return
        target = record.get("target", {})
        name = target.get("title") or target.get("process") or "the intended app"
        if not self.app.find_delivery_target(target):
            self.flash("Target app is not open; queued text kept")
            return
        if not messagebox.askyesno(
            "Retry queued delivery",
            f"Bring {name} forward and send this exact text?",
            parent=self.top,
        ):
            return
        self.top.withdraw()

        def work():
            try:
                delivered = self.app.retry_queued_delivery(record)
                if delivered and self.app.DELIVERY.complete(record["id"]):
                    message = f"Delivered to {name}"
                elif delivered:
                    message = "Delivered; queue cleanup failed"
                else:
                    message = "Target unavailable; queued text kept"
            except Exception as exc:
                message = "Retry failed; queued text kept: " + str(exc)
            self.post_ui(lambda: (self.show(), self.flash(message)))

        self.top.after(180, lambda: threading.Thread(target=work, daemon=True).start())

    def delete_delivery(self):
        record = self._selected_delivery()
        if not record:
            return
        if not messagebox.askyesno(
            "Remove queued delivery",
            "Permanently remove this queued text? This cannot be undone.",
            parent=self.top,
        ):
            return
        try:
            removed = self.app.DELIVERY.complete(record["id"])
        except (OSError, ValueError) as exc:
            self.flash("Queue removal failed: " + str(exc))
            return
        if removed:
            self.flash("Queued delivery removed")
            self.show_current()
        else:
            self.flash("Queued delivery was already unavailable")

    def _page_recovery(self):
        self._intro("Interrupted dictations stay here until you recover or remove them.")
        try:
            self.recovery_records = self._recovery_rows()
        except (OSError, ValueError) as exc:
            self.recovery_records = []
            section = self._section("Recovery could not be opened")
            tk.Label(
                section,
                text="Your files were left untouched. " + str(exc),
                font=_f("Segoe UI", 9), fg=self.colors["danger"],
                bg=self.colors["paper"], wraplength=580, justify="left",
            ).pack(anchor="w", padx=16, pady=(0, 14))
            self.status.configure(text="Recovery unavailable", fg=self.colors["danger"])
            return

        count = len(self.recovery_records)
        self._update_recovery_badge(count)
        self.status.configure(
            text=f"{count} recoverable" if count else "Ready",
            fg=self.colors["success"],
        )
        if not self.recovery_records:
            section = self._section("Nothing needs recovery")
            tk.Label(
                section,
                text="Interrupted dictations will appear here automatically. "
                     "Completed dictations remain in History.",
                font=_f("Segoe UI", 9), fg=self.colors["muted"],
                bg=self.colors["paper"], wraplength=580, justify="left",
            ).pack(anchor="w", padx=16, pady=(0, 14))
            return

        section = self._section(
            "Interrupted dictations",
            "Newest first. Recovery files stay on this PC and are never removed automatically.",
        )
        body = tk.Frame(section, bg=self.colors["paper"])
        body.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        self.recovery_list = tk.Listbox(
            body, width=31, height=15, font=_f("Segoe UI", 9),
            bg=self.colors["paper2"], fg=self.colors["text"], relief="flat",
            highlightthickness=1, highlightbackground=self.colors["border"],
            selectbackground=self.colors["major"], selectforeground=self.colors["text"],
            activestyle="none",
        )
        self.recovery_list.pack(side="left", fill="both", expand=True)
        for record in self.recovery_records:
            stamp = record.get("started", "").replace("T", " ")[5:16] or "Unknown time"
            profile = str(record.get("profile", "default")).replace("_", " ").title()
            segments = record.get("segments", 0)
            self.recovery_list.insert("end", f"{stamp}  {profile}  ({segments} segments)")

        right = tk.Frame(body, bg=self.colors["paper"])
        right.pack(side="left", fill="both", expand=True, padx=(12, 0))
        tk.Label(
            right, text="RECOVERED TEXT", font=_f("Segoe UI Semibold", 8),
            fg=self.colors["muted"], bg=self.colors["paper"],
        ).pack(anchor="w", pady=(0, 5))
        self.recovery_text = tk.Text(
            right, width=39, height=11, wrap="word", font=_f("Segoe UI", 9),
            bg=self.colors["paper2"], fg=self.colors["text"], relief="flat",
            highlightthickness=1, highlightbackground=self.colors["border"],
            padx=9, pady=9,
        )
        self.recovery_text.pack(fill="both", expand=True)
        self.recovery_text.configure(state="disabled")
        self.recovery_meta = tk.Label(
            right, text="", font=_f("Segoe UI", 8), fg=self.colors["muted"],
            bg=self.colors["paper"], anchor="w",
        )
        self.recovery_meta.pack(fill="x", pady=(7, 0))
        buttons = tk.Frame(right, bg=self.colors["paper"])
        buttons.pack(fill="x", pady=(8, 0))
        self._button(buttons, "Copy text", self.copy_recovery).pack(side="left", padx=(0, 6))
        self.recovery_retry_button = self._button(
            buttons, "Retry delivery", self.retry_recovery, primary=True,
        )
        self.recovery_retry_button.pack(side="left", padx=(0, 6))
        self._button(
            buttons, "Remove...", self.delete_recovery, danger=True,
        ).pack(side="left")
        self.recovery_list.bind("<<ListboxSelect>>", self.select_recovery)
        self.recovery_list.selection_set(0)
        self.select_recovery()

    def _selected_recovery(self):
        selection = self.recovery_list.curselection() if hasattr(self, "recovery_list") else ()
        return self.recovery_records[selection[0]] if selection else None

    def select_recovery(self, _event=None):
        record = self._selected_recovery()
        if not record:
            return
        text = record.get("text", "") or "No recognized text was saved."
        self.recovery_text.configure(state="normal")
        self.recovery_text.delete("1.0", "end")
        self.recovery_text.insert("1.0", text)
        self.recovery_text.configure(state="disabled")
        started = record.get("started", "").replace("T", " ") or "Unknown time"
        profile = str(record.get("profile", "default")).replace("_", " ").title()
        has_audio = bool(record.get("audio_path") and os.path.exists(record["audio_path"]))
        self.recovery_meta.configure(
            text=f"{record.get('segments', 0)} saved segments  |  "
                 f"{'Audio saved' if has_audio else 'Text only'}  |  {profile}  |  {started}"
        )
        self.recovery_retry_button.configure(
            text="Retry transcription" if has_audio else "Retry delivery"
        )

    def copy_recovery(self):
        record = self._selected_recovery()
        if record and record.get("text"):
            self.safe_copy(record["text"], "Recovered text copied")

    def retry_recovery(self):
        record = self._selected_recovery()
        if not record:
            return
        audio_path = record.get("audio_path", "")
        has_audio = bool(audio_path and os.path.exists(audio_path))
        if has_audio and not self.engine_ready():
            return
        if not has_audio and not record.get("text"):
            self.flash("No recovered text or audio is available")
            return
        action = "re-transcribe the saved audio" if has_audio else "send this text to the app behind it"
        if not messagebox.askyesno(
            "Retry recovered dictation",
            f"Flow State will hide the Hub and {action}. Continue?",
            parent=self.top,
        ):
            return
        self.top.withdraw()
        self.status.configure(text="Retrying delivery...", fg=self.colors["brand"])

        def work():
            try:
                if has_audio:
                    result = self.app.transcribe_wav_path(audio_path, "recovery")
                else:
                    result = self.app.deliver_text(
                        record["text"], trailing_space=False,
                        original=record["text"], profile=record.get("profile", "default"),
                        source="recovery",
                    )
                if result and result.get("queued"):
                    message = "Text queued for delivery. Recovery copy kept."
                elif result and self.app.RECOVERY.complete(record["id"]):
                    message = "Recovered audio saved to History" if has_audio else "Recovered text delivered"
                elif result:
                    message = "Retry succeeded; recovery copy kept"
                else:
                    message = "Retry incomplete; recovery copy kept"
            except Exception as exc:
                message = "Delivery failed; recovery kept: " + str(exc)
            self.post_ui(lambda: (self.show(), self.flash(message)))

        self.top.after(
            180,
            lambda: threading.Thread(target=work, daemon=True).start(),
        )

    def delete_recovery(self):
        record = self._selected_recovery()
        if not record:
            return
        if not messagebox.askyesno(
            "Remove recovered dictation",
            "Permanently remove this recovered text? This cannot be undone.",
            parent=self.top,
        ):
            return
        try:
            removed = self.app.RECOVERY.complete(record["id"])
        except (OSError, ValueError) as exc:
            self.flash("Recovery removal failed: " + str(exc))
            return
        if removed:
            self.flash("Recovered dictation removed")
            self.show_current()
        else:
            self.flash("Recovery file was already unavailable")

    def _page_history(self):
        self._intro("Search, copy, play, retry, or remove saved dictations.")
        section = self._section("Recent dictations")
        search_var = tk.StringVar()
        search = self._entry(section, search_var, 34)
        search.pack(anchor="w", padx=16, pady=(3, 8))
        body = tk.Frame(section, bg=self.colors["paper"])
        body.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        self.history_list = tk.Listbox(
            body, width=28, height=15, font=_f("Segoe UI", 9),
            bg=self.colors["paper2"], fg=self.colors["text"], relief="flat",
            highlightthickness=1, highlightbackground=self.colors["border"],
            selectbackground=self.colors["border"], selectforeground=self.colors["text"],
        )
        self.history_list.pack(side="left", fill="both", expand=True)
        right = tk.Frame(body, bg=self.colors["paper"])
        right.pack(side="left", fill="both", expand=True, padx=(12, 0))
        self.history_text = tk.Text(
            right, width=28, height=11, wrap="word", font=_f("Segoe UI", 9),
            bg=self.colors["paper2"], fg=self.colors["text"], relief="flat",
            highlightthickness=1, highlightbackground=self.colors["border"],
        )
        self.history_text.pack(fill="both", expand=True)
        tk.Label(
            right, text="CORRECTED LABEL", font=_f("Segoe UI Semibold", 8),
            fg=self.colors["muted"], bg=self.colors["paper"], anchor="w",
        ).pack(fill="x", pady=(8, 3))
        self.history_correction = tk.Text(
            right, width=28, height=4, wrap="word", font=_f("Segoe UI", 9),
            bg=self.colors["paper2"], fg=self.colors["text"], relief="flat",
            highlightthickness=1, highlightbackground=self.colors["border"],
            insertbackground=self.colors["text"],
        )
        self.history_correction.pack(fill="x")
        buttons = tk.Frame(right, bg=self.colors["paper"])
        buttons.pack(fill="x", pady=(8, 0))
        for index, (label, command, danger) in enumerate((
            ("Copy", self.copy_history, False),
            ("Play", self.play_history, False),
            ("Retry", self.retry_history, False),
            ("Reprocess", self.reprocess_history, False),
            ("Save correction", self.save_history_correction, False),
            ("Delete", self.delete_history, True),
        )):
            self._button(buttons, label, command, danger=danger).grid(
                row=index // 3,
                column=index % 3,
                sticky="w",
                padx=(0, 6),
                pady=(0, 5),
            )

        def refresh(*_):
            query = search_var.get().lower()
            self.history_records = [
                r for r in self.app.HISTORY.read()
                if query in r.get("final", "").lower()
                or query in r.get("timestamp", "").lower()
            ]
            self.history_list.delete(0, "end")
            for record in self.history_records:
                stamp = record.get("timestamp", "").replace("T", " ")[5:16]
                text = " ".join(record.get("final", "").split())
                self.history_list.insert("end", f"{stamp}  {text[:55]}")
            self.history_text.delete("1.0", "end")
            self.history_correction.delete("1.0", "end")

        search_var.trace_add("write", refresh)
        self.history_list.bind("<<ListboxSelect>>", self.select_history)
        refresh()

    def _selected_history(self):
        selection = self.history_list.curselection() if hasattr(self, "history_list") else ()
        return self.history_records[selection[0]] if selection else None

    def select_history(self, _event=None):
        record = self._selected_history()
        if not record:
            return
        details = (
            f"{record.get('final', '')}\n\n"
            f"Original: {record.get('original', '')}\n\n"
            f"Profile: {record.get('profile', 'default')}  |  "
            f"Duration: {record.get('duration', 0):.1f}s  |  "
            f"Work: {record.get('latency', 0):.1f}s\n"
            f"Engine: {record.get('engine', '')}\n"
            f"Source: {record.get('source', 'dictation')}"
        )
        self.history_text.delete("1.0", "end")
        self.history_text.insert("1.0", details)
        self.history_correction.delete("1.0", "end")
        self.history_correction.insert(
            "1.0", record.get("corrected", "") or record.get("final", "")
        )

    def save_history_correction(self):
        record = self._selected_history()
        if not record:
            return
        corrected = self.history_correction.get("1.0", "end-1c").strip()
        try:
            saved = self.app.HISTORY.save_correction(record["id"], corrected)
            if saved is None:
                self.flash("History item is no longer available")
                return
            pairs = self.app.extract_correction_pairs(
                record.get("final", ""), corrected
            )
            for spoken, replacement in pairs:
                self.app.CORRECTIONS.observe(
                    spoken,
                    replacement,
                    source_id="history:" + record["id"],
                )
        except (OSError, ValueError) as exc:
            self.flash("Correction save failed: " + str(exc))
            return
        self.flash(
            "Correction saved for review" if pairs else "Corrected label saved"
        )
        self.show_current()

    def copy_history(self):
        record = self._selected_history()
        if record:
            self.safe_copy(record.get("final", ""), "Copied")

    def play_history(self):
        record = self._selected_history()
        path = record.get("audio_path", "") if record else ""
        if not path or not os.path.exists(path):
            self.flash("No saved audio for this item")
            return
        try:
            PLATFORM.play_wav(path)
        except (OSError, RuntimeError) as exc:
            self.flash("Audio playback failed: " + str(exc))

    def retry_history(self):
        if not self.engine_ready():
            return
        record = self._selected_history()
        path = record.get("audio_path", "") if record else ""
        if not path or not os.path.exists(path):
            self.flash("No saved audio to retry")
            return
        self.flash("Retrying transcription...")

        def work():
            try:
                result = self.app.transcribe_wav_path(path, "retry")
                message = "Retry saved" if result else "Retry heard nothing"
            except Exception as exc:
                message = "Retry failed: " + str(exc)
            self.post_ui(lambda: (self.flash(message), self.show_current()))

        threading.Thread(target=work, daemon=True).start()

    def reprocess_history(self):
        record = self._selected_history()
        path = record.get("audio_path", "") if record else ""
        if not path or not os.path.exists(path):
            self.flash("No saved audio to reprocess")
            return
        self.show_reprocess_lab(record)

    def show_reprocess_lab(self, record):
        self.eyebrow.configure(text="HISTORY")
        self.title.configure(text="Reprocess Lab")
        self.status.configure(text="5 previews ready", fg=self.colors["success"])
        self._clear_page()
        c = self.colors

        top = tk.Frame(self.page, bg=c["paper2"], highlightthickness=1,
                       highlightbackground=c["border"])
        top.pack(fill="x", padx=_pad(28, PAGE_PAD), pady=(22, 12))
        name = " ".join(record.get("final", "").split())[:62] or "Saved recording"
        tk.Label(top, text=name, font=_f("Georgia", 12, "bold"), fg=c["text"],
                 bg=c["paper2"], anchor="w", justify="left", wraplength=480).pack(
                     side="left", fill="x", expand=True, padx=14, pady=12
                 )
        self._button(top, "Back to history", self.show_current).pack(
            side="right", padx=12, pady=8
        )

        original = tk.Frame(self.page, bg=c["paper"])
        original.pack(fill="x", padx=_pad(28, PAGE_PAD), pady=(0, 14))
        tk.Frame(original, bg=c["brand"], width=3).pack(side="left", fill="y")
        original_copy = tk.Frame(original, bg=c["paper"])
        original_copy.pack(side="left", fill="x", expand=True, padx=(12, 0))
        tk.Label(original_copy, text="ORIGINAL - NEVER CHANGED",
                 font=_f("Segoe UI Semibold", 8), fg=c["muted"], bg=c["paper"]).pack(
                     anchor="w"
                 )
        tk.Label(
            original_copy,
            text=record.get("original", "") or record.get("final", ""),
            font=_f("Segoe UI", 9), fg=c["text"], bg=c["paper"], anchor="w",
            justify="left", wraplength=600,
        ).pack(fill="x", pady=(5, 0))

        tk.Label(self.page, text="Five local previews from one saved recording",
                 font=_f("Segoe UI", 9), fg=c["muted"], bg=c["paper"], anchor="w").pack(
                     fill="x", padx=_pad(28, PAGE_PAD)
                 )
        grid = tk.Frame(self.page, bg=c["paper"])
        grid.pack(fill="x", padx=_pad(28, PAGE_PAD), pady=(9, 24))
        grid.columnconfigure(0, weight=1, uniform="preview")
        grid.columnconfigure(1, weight=1, uniform="preview")
        raw = record.get("original", "") or record.get("final", "")
        for index, (mode, preview) in enumerate(self.app.reprocess_previews(raw).items()):
            card = tk.Frame(grid, bg=c["paper2"], highlightthickness=1,
                            highlightbackground=c["border"])
            card.grid(row=index // 2, column=index % 2, sticky="nsew",
                      padx=(0, 6) if index % 2 == 0 else (6, 0), pady=6)
            tk.Label(card, text=mode.upper(), font=_f("Segoe UI Semibold", 8),
                     fg=c["muted"], bg=c["paper2"], anchor="w").pack(
                         fill="x", padx=12, pady=(11, 5)
                     )
            tk.Label(card, text=preview or "No text produced", font=_f("Segoe UI", 9),
                     fg=c["text"], bg=c["paper2"], anchor="nw", justify="left",
                     wraplength=270).pack(fill="both", expand=True, padx=12)
            self._button(
                card, "Copy", lambda value=preview: self.copy_reprocess_preview(value)
            ).pack(anchor="e", padx=10, pady=10)
        self.page_canvas.yview_moveto(0)

    def copy_reprocess_preview(self, text):
        self.safe_copy(text, "Preview copied; original history unchanged")

    def delete_history(self):
        record = self._selected_history()
        if not record:
            return
        try:
            removed = self.app.HISTORY.delete(record["id"])
        except (OSError, ValueError) as exc:
            self.flash("History removal failed: " + str(exc))
            return
        if removed:
            self.flash("History item removed")
            self.show_current()
        else:
            self.flash("History item was already unavailable")

    def _page_files(self):
        self._intro("Bring in recordings and see which advanced capture features are available locally.")
        section = self._section("Audio files", "16-bit PCM WAV files are transcribed with the active local engine.")
        self._row(
            section, "Transcribe a WAV file",
            "The transcript and source audio are added to recoverable history.",
            lambda host: self._button(
                host, "Choose WAV...", self.choose_wav, primary=True,
            ),
        )
        section = self._section("Meetings")
        self._row(
            section, "Microphone meetings",
            "Use Continuous dictation with the Notes profile for long local capture.",
            lambda host: tk.Label(
                host, text="Available", fg=self.colors["success"],
                bg=self.colors["paper"], font=_f("Segoe UI Semibold", 9),
            ),
        )
        self._row(
            section, "System audio",
            "Choose Realtek Stereo Mix under Audio & mic to capture computer playback.",
            lambda host: tk.Label(
                host, text="Available via Stereo Mix", fg=self.colors["success"],
                bg=self.colors["paper"], font=_f("Segoe UI Semibold", 9),
            ),
        )
        self._row(
            section, "Speaker separation",
            "Unavailable: no local speaker-identification model is installed.",
            lambda host: tk.Label(
                host, text="Unavailable", fg=self.colors["muted"],
                bg=self.colors["paper"], font=_f("Segoe UI Semibold", 9),
            ),
        )

    def choose_wav(self):
        if not self.engine_ready():
            return
        path = filedialog.askopenfilename(
            parent=self.top,
            title="Transcribe WAV file",
            filetypes=[("WAV audio", "*.wav")],
        )
        if not path:
            return
        self.flash("Transcribing file...")

        def work():
            try:
                result = self.app.transcribe_wav_path(path)
                message = "File transcript saved" if result else "No speech found"
            except Exception as exc:
                message = "File failed: " + str(exc)
            self.post_ui(lambda: self.flash(message))

        threading.Thread(target=work, daemon=True).start()

    def _page_stats(self):
        self._intro("Local delivery health and usage, calculated without analytics or uploads.")
        stats = self.app.HISTORY.stats(self.app.MAX_RECORD)
        try:
            held = len(self.app.DELIVERY.read())
        except (OSError, ValueError):
            held = 0
        section = self._section(
            "Reliability",
            f"Stop-to-insert uses {stats['timed_deliveries']} locally timed deliveries.",
        )
        for title, value in (
            ("Median stop-to-insert", f"{stats['median_delivery_latency']:.3f} seconds"),
            ("P95 stop-to-insert", f"{stats['p95_delivery_latency']:.3f} seconds"),
            ("Held or failed deliveries", held),
            ("Recovered sessions", stats["recovered_sessions"]),
            ("Hard-cap cutoff warnings", stats["cutoff_warnings"]),
        ):
            self._row(
                section, title, "",
                lambda host, value=value: tk.Label(
                    host, text=str(value), fg=self.colors["brand"],
                    bg=self.colors["paper"], font=_f("Georgia", 14, "bold"),
                ),
            )
        section = self._section("Usage")
        for title, value in (
            ("Dictations", stats["dictations"]),
            ("Words", stats["words"]),
            ("Minutes spoken", stats["minutes"]),
            ("Average processing time", f"{stats['average_latency']:.2f} seconds"),
            ("Most-used profile", stats["top_profile"].title()),
        ):
            self._row(
                section, title, "",
                lambda host, value=value: tk.Label(
                    host, text=str(value), fg=self.colors["brand"],
                    bg=self.colors["paper"], font=_f("Georgia", 14, "bold"),
                ),
            )

    def save_settings(self):
        try:
            auto_stop = max(0.0, float(self.auto_stop_var.get()))
            max_record = max(5, int(float(self.max_record_var.get())))
            fade = max(5, int(float(self.fade_var.get())))
            retention = max(0, int(float(self.retention_var.get())))
        except (ValueError, OverflowError):
            self.flash("Use numbers in timing and retention fields")
            return
        data = {
            "HOTKEY": self.hotkey_var.get().strip().lower() or "ctrl+windows",
            "CONTINUOUS_HOTKEY": self.continuous_hotkey_var.get().strip().lower()
            or "ctrl+windows+space",
            "PAUSE_HOTKEY": self.pause_hotkey_var.get().strip().lower()
            or "ctrl+windows+shift+space",
            "COMMAND_HOTKEY": self.command_hotkey_var.get().strip().lower()
            or "ctrl+windows+alt",
            "UNDO_HOTKEY": self.undo_hotkey_var.get().strip().lower()
            or "ctrl+windows+z",
            "REDO_HOTKEY": self.redo_hotkey_var.get().strip().lower()
            or "ctrl+windows+shift+z",
            "ENGINE": self.engine_var.get(),
            "INJECTION": self.inject_var.get(),
            "VERBATIM": bool(self.verbatim_var.get()),
            "POLISH": bool(self.polish_var.get()),
            "PROFILE": self.profile_var.get(),
            "MICROPHONE": self.mic_map.get(self.mic_var.get()),
            "SOUND_CUES": bool(self.sound_var.get()),
            "SAVE_AUDIO": bool(self.save_audio_var.get()),
            "AUTO_STOP": auto_stop,
            "MAX_RECORD": max_record,
            "IDLE_FADE": fade,
            "HISTORY_DAYS": retention,
            "THEME": self.theme_var.get(),
            "WAVE_STYLE": flow_pill.LABEL_TO_KEY.get(
                self.wave_style_var.get(), flow_pill.DEFAULT_STYLE),
            # Guarded like `correction_mode_var` below: a Hub can be built
            # without every control present, and saving must not depend on
            # one existing.
            "PILL_SIZE": _one_of(
                getattr(self, "pill_size_var", None),
                self._pill_sizes(), "medium"),
            "OPEN_HUB": bool(self.open_hub_var.get()),
            "CORRECTION_MODE": CORRECTION_MODE_VALUES.get(
                self.correction_mode_var.get()
                if hasattr(self, "correction_mode_var")
                else "Always review",
                "always_review",
            ),
        }
        try:
            self.app.save_settings(data)
            self.app.set_autostart(bool(self.autostart_var.get()))
            if retention:
                self.app.HISTORY.prune(retention)
        except (OSError, ValueError) as exc:
            self.flash("Settings save failed: " + str(exc))
            return
        self._push_appearance(data)
        theme_changed = self.colors is not (DARK if self.theme_var.get() == "dark" else LIGHT)
        self.flash("Saved; restart applies engine, microphone, and shortcuts")
        if theme_changed:
            self.colors = DARK if self.theme_var.get() == "dark" else LIGHT
            self.top.after(350, self._rebuild_for_theme)

    def _push_appearance(self, data):
        """Ask the overlay to restyle itself in place.

        Appearance is the one settings group that shows up somewhere other
        than the Hub, so it is handed to the overlay's own event queue rather
        than left waiting for a restart."""
        try:
            self.app.ui_events.put((
                "appearance",
                {"wave_style": data["WAVE_STYLE"], "theme": data["THEME"],
                 "pill_size": data["PILL_SIZE"]},
            ))
        except (AttributeError, KeyError):
            pass

    def _rebuild_for_theme(self):
        for child in self.top.winfo_children():
            child.destroy()
        self.nav_rows = {}
        self._build_shell()
        self.show_current()

    def flash(self, message):
        self.status.configure(text=message, fg=self.colors["brand"])
        self.top.after(
            2600,
            lambda: self.set_runtime_status()
            if self.status.winfo_exists() else None,
        )

    def post_ui(self, callback):
        try:
            self.top.after(0, callback)
        except (tk.TclError, RuntimeError):
            return False
        return True

    def safe_copy(self, text, success_message):
        try:
            pyperclip.copy(text)
        except Exception as exc:
            self.flash("Copy failed: " + str(exc))
            return False
        self.flash(success_message)
        return True

    def set_runtime_status(self, message=None, failed=False):
        failed = failed or bool(getattr(self.app, "runtime_error", ""))
        if failed:
            text, color = "Startup failed", self.colors["danger"]
        elif getattr(self.app, "runtime_ready", True):
            text, color = message or "Ready", self.colors["success"]
        else:
            text, color = message or "Starting...", self.colors["brand"]
        self.status.configure(text=text, fg=color)
        self.status_dot.itemconfigure(self.status_dot_item, fill=color)

    def engine_ready(self):
        if getattr(self.app, "runtime_ready", True):
            return True
        message = (
            "Speech engine unavailable"
            if getattr(self.app, "runtime_error", "")
            else "Speech engine is still starting"
        )
        self.flash(message)
        return False
