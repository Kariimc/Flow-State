"""Tune the app's layout against the app, not against a picture of it.

The HTML workbench this replaces drew its own Hub: Unicode glyphs where the
nav icons go, web-font text where the brand mark goes, CSS approximations of
the palette. Its numbers were real and they transferred correctly - and the
app still did not look like what had been tuned, because the same numbers
driving a different renderer do not produce the same picture. Worse, it ran
on fonts that were not the app's, which is the exact difference that let a
clipped wordmark ship.

So this one has no mock-up in it. The panel on the left drives the real
`flow_hub.Hub` and the real `flow.Overlay`, rebuilt in place on every change,
in the fonts and widgets the machine actually has. What you tune is what you
get, and "Apply to source" writes the values into flow.py / flow_hub.py /
flow_pill.py so nothing has to be copied by hand.

    .venv/Scripts/python.exe tools/workbench/workbench.py

The venv's Python: this imports `flow`, which imports `keyboard` and
`sounddevice`, and those live in `.venv` rather than the system Python.
Needs a desktop session. On a headless box run it under Xvfb.
"""
import ast
import os
import re
import sys
import tkinter as tk
from tkinter import messagebox

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
if os.environ.get("FLOW_STUBS"):                      # off Windows
    sys.path.insert(0, os.environ["FLOW_STUBS"])

try:
    import flow                                                   # noqa: E402
    import flow_hub                                               # noqa: E402
    import flow_pill                                              # noqa: E402
except ImportError as exc:
    # The bare ImportError names `keyboard` and leaves you guessing. The
    # cause is almost always the system Python rather than the venv's, and
    # saying which beats saying what.
    raise SystemExit(
        "%s\n\n"
        "This drives the real app, so it needs the app's dependencies.\n"
        "Run it with the venv's Python:\n\n"
        "    .venv%sScripts%spython.exe tools%sworkbench%sworkbench.py\n\n"
        "Off Windows, point FLOW_STUBS at a directory of stand-ins for the\n"
        "platform modules (winsound, keyboard, pyperclip, pystray,\n"
        "sounddevice, winreg)."
        % (exc, os.sep, os.sep, os.sep, os.sep)) from exc


# Every knob, as (target, attribute, label, kind, low, high, step).
# `target` is the module the value lives in; the panel reads and writes it
# there, and `apply_to_source` rewrites the same name in that module's file.
KNOBS = [
    ("Hub", [
        (flow_hub, "SIDEBAR_W",      "Sidebar width",    int,   96, 320, 1),
        (flow_hub, "PAGE_PAD",       "Page padding",     float, 0.30, 1.60, 0.01),
        (flow_hub, "SECTION_GAP",    "Section gap",      float, 0.20, 1.60, 0.01),
        (flow_hub, "ROW_PAD",        "Row padding",      float, 0.20, 1.60, 0.01),
        (flow_hub, "TYPE_SCALE",     "Type scale",       float, 0.60, 1.40, 0.01),
        (flow_hub, "SECTION_RADIUS", "Card radius",      int,   0, 24, 1),
        (flow_hub, "GRID_STEP",      "Graph paper",      int,   6, 40, 1),
        (flow_hub, "BRAND_MARK",     "Badge size",       int,   16, 64, 1),
        (flow_hub, "NAV_ACCENT",     "Selected rule",    int,   0, 8, 1),
        (flow_pill, "BADGE_SHARPEN", "Badge sharpen %",  int,   0, 250, 5),
    ]),
    ("Pill", [
        (flow.Overlay, "W",          "Pill width",       int,   80, 320, 1),
        (flow.Overlay, "H",          "Pill height",      int,   12, 48, 1),
        (flow, "IDLE_FADE",          "Idle seconds",     int,   1, 120, 1),
        (flow, "REST_SCALE",         "Rest scale",       float, 0.40, 1.00, 0.01),
        (flow_pill, "WAVE_PAD",      "Wave padding",     float, 0.00, 0.30, 0.005),
        (flow_pill, "SPLIT_LEFT",    "Left slice",       float, 0.20, 0.45, 0.001),
        (flow_pill, "SPLIT_RIGHT",   "Right slice",      float, 0.60, 0.95, 0.001),
        (flow_pill, "CLEAN_COLUMN",  "Stretch column",   float, 0.35, 0.80, 0.001),
    ]),
]

# WAVE_BAND is a tuple, so it gets its own two rows rather than a generic one.
BAND = [("Wave band top", 0, 0.00, 0.50), ("Wave band bottom", 1, 0.50, 1.00)]

CHOICES = [
    (flow, "THEME", "Theme", ["light", "dark"]),
    (flow, "WAVE_STYLE", "Waveform", list(flow_pill.STYLE_KEYS)),
    (flow, "IDLE_REST", "When idle", ["minimize", "fade"]),
]

# View-only controls. These pick what the pill is *showing* so it can be
# tuned in every state it actually appears in; they are not written to the
# source, because they are not settings.
STATES = ["recording", "continuous", "paused", "transcribing", "loading",
          "idle"]

# Where each name lives on disk, for "Apply to source".
FILES = {flow: "flow.py", flow.Overlay: "flow.py",
         flow_hub: "flow_hub.py", flow_pill: "flow_pill.py"}


def fmt(value, kind):
    return str(int(value)) if kind is int else ("%g" % round(value, 4))


class Workbench:
    def __init__(self, root):
        self.root = root
        self.root.title("Flow State - layout workbench")
        self.vars = {}
        self.hub = None
        self.overlay = None
        self._pill_at = (340, 560)
        self._pending = None
        self._build_panel()
        self.rebuild()

    # ---------------------------------------------------------------- panel
    def _build_panel(self):
        pad = {"padx": 10, "pady": 2}
        head = tk.Label(self.root, text="Flow State workbench",
                        font=("Segoe UI Semibold", 12))
        head.pack(anchor="w", padx=10, pady=(10, 0))
        tk.Label(self.root, justify="left", fg="#555", wraplength=300,
                 text="The windows beside this are the real Hub and the real "
                      "pill - the same classes the app runs - rebuilt as you "
                      "move things. No mock-up.",
                 ).pack(anchor="w", padx=10, pady=(0, 8))

        # Scrolling, and the buttons pinned below it. The panel is taller
        # than a laptop screen once the display is scaled, and pack hands out
        # space in order - so an unscrolled body pushed the pill controls and
        # the Apply button off the bottom edge with nothing to say so.
        bar = tk.Frame(self.root)
        bar.pack(side="bottom", fill="x", pady=8)
        self.note = tk.Label(self.root, text="", fg="#287a53", wraplength=310,
                             justify="left")
        self.note.pack(side="bottom", anchor="w", padx=10, pady=(0, 6))
        # What the badge actually came out as. "Still pixelated" is not
        # something anyone can act on; a display scale and a pixel count are.
        self.readout = tk.Label(self.root, text="", fg="#716e76", anchor="w",
                                font=("Segoe UI", 8))
        self.readout.pack(side="bottom", anchor="w", padx=10, pady=(2, 0))

        shell = tk.Frame(self.root)
        shell.pack(fill="both", expand=True)
        canvas = tk.Canvas(shell, highlightthickness=0, width=306)
        scroll = tk.Scrollbar(shell, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        body = tk.Frame(canvas)
        window = canvas.create_window((0, 0), window=body, anchor="nw")
        body.bind("<Configure>",
                  lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>",
                    lambda e: canvas.itemconfigure(window, width=e.width))
        for widget in (canvas, body):
            widget.bind("<MouseWheel>", lambda e: canvas.yview_scroll(
                -1 if e.delta > 0 else 1, "units"))
            widget.bind("<Button-4>", lambda _e: canvas.yview_scroll(-1, "units"))
            widget.bind("<Button-5>", lambda _e: canvas.yview_scroll(1, "units"))

        for group, knobs in KNOBS:
            tk.Label(body, text=group.upper(), font=("Segoe UI Semibold", 8),
                     fg="#777").pack(anchor="w", padx=10, pady=(10, 2))
            for target, name, label, kind, low, high, step in knobs:
                self._knob(body, target, name, label, kind, low, high, step)
            if group == "Pill":
                for label, index, low, high in BAND:
                    self._band(body, label, index, low, high)

        tk.Label(body, text="CHOICES", font=("Segoe UI Semibold", 8),
                 fg="#777").pack(anchor="w", padx=10, pady=(10, 2))
        for target, name, label, options in CHOICES:
            self._choice(body, target, name, label, options)

        tk.Label(body, text="PILL STATE (not saved)",
                 font=("Segoe UI Semibold", 8),
                 fg="#777").pack(anchor="w", padx=10, pady=(10, 2))
        row = tk.Frame(body)
        row.pack(fill="x", padx=10, pady=1)
        tk.Label(row, text="Showing", width=15, anchor="w").pack(side="left")
        self.state_var = tk.StringVar(value="recording")
        self.state_var.trace_add("write", lambda *_a: self.restyle_pill())
        tk.OptionMenu(row, self.state_var, *STATES).pack(
            side="right", fill="x", expand=True)

        row = tk.Frame(body)
        row.pack(fill="x", padx=10, pady=1)
        tk.Label(row, text="Size", width=15, anchor="w").pack(side="left")
        self.rest_var = tk.StringVar(value="full bar")
        self.rest_var.trace_add("write", lambda *_a: self.restyle_pill())
        tk.OptionMenu(row, self.rest_var, "full bar",
                      "rested (the F)").pack(side="right", fill="x",
                                             expand=True)

        tk.Button(bar, text="Apply to source", command=self.apply_to_source,
                  ).pack(side="right", **pad)
        tk.Button(bar, text="Copy values", command=self.copy_values,
                  ).pack(side="right", **pad)


    def _knob(self, body, target, name, label, kind, low, high, step):
        row = tk.Frame(body)
        row.pack(fill="x", padx=10)
        tk.Label(row, text=label, width=15, anchor="w").pack(side="left")
        var = tk.DoubleVar(value=float(getattr(target, name)))
        self.vars[(id(target), name)] = (target, name, kind, var)
        value = tk.Label(row, width=6, anchor="e",
                         text=fmt(var.get(), kind))
        value.pack(side="right")

        def changed(_v=None):
            raw = var.get()
            snapped = round(raw / step) * step
            setattr(target, name, int(snapped) if kind is int else snapped)
            value.configure(text=fmt(snapped, kind))
            self.schedule()

        tk.Scale(row, from_=low, to=high, resolution=step, variable=var,
                 orient="horizontal", showvalue=False, command=changed,
                 length=150).pack(side="right", fill="x", expand=True)

    def _band(self, body, label, index, low, high):
        row = tk.Frame(body)
        row.pack(fill="x", padx=10)
        tk.Label(row, text=label, width=15, anchor="w").pack(side="left")
        var = tk.DoubleVar(value=flow_pill.WAVE_BAND[index])
        self.vars[("band", index)] = (flow_pill, "WAVE_BAND", float, var)
        value = tk.Label(row, width=6, anchor="e", text="%g" % var.get())
        value.pack(side="right")

        def changed(_v=None):
            band = list(flow_pill.WAVE_BAND)
            band[index] = round(var.get(), 4)
            flow_pill.WAVE_BAND = tuple(band)
            value.configure(text="%g" % band[index])
            self.schedule()

        tk.Scale(row, from_=low, to=high, resolution=0.001, variable=var,
                 orient="horizontal", showvalue=False, command=changed,
                 length=150).pack(side="right", fill="x", expand=True)

    def _choice(self, body, target, name, label, options):
        row = tk.Frame(body)
        row.pack(fill="x", padx=10, pady=1)
        tk.Label(row, text=label, width=15, anchor="w").pack(side="left")
        var = tk.StringVar(value=str(getattr(target, name)))
        self.vars[(id(target), name)] = (target, name, str, var)

        def changed(*_a):
            setattr(target, name, var.get())
            self.schedule()

        var.trace_add("write", changed)
        tk.OptionMenu(row, var, *options).pack(side="right", fill="x",
                                               expand=True)

    # -------------------------------------------------------------- preview
    def schedule(self):
        """Coalesce a drag's worth of events into one rebuild.

        A Tk scale fires per pixel and a Hub rebuild is not free, so dragging
        a slider would otherwise queue dozens of rebuilds and lag behind the
        cursor."""
        if self._pending is not None:
            self.root.after_cancel(self._pending)
        self._pending = self.root.after(90, self.rebuild)

    def rebuild(self):
        self._pending = None
        flow_pill._IMAGE_CACHE.clear()      # geometry changed under the cache
        for window in (self.hub, self.overlay):
            if window is None:
                continue
            try:
                (window.top if hasattr(window, "top") else window.root).destroy()
            except tk.TclError:
                pass
        self.overlay = None
        page = getattr(self.hub, "current_page", "general") if self.hub \
            else "general"
        self.hub = flow_hub.Hub(self.root, flow)
        self.hub.show_page(page)
        self.hub.top.geometry("+340+40")
        self.hub.show()

        scale = self.hub._pixel_scale()
        self.readout.configure(text="display %d%% · badge %d px · sidebar %d" % (
            round(scale * 100),
            self.hub._brand_mark.width() if self.hub._brand_mark else 0,
            self.hub.sidebar_w))

        self.overlay = flow.Overlay(master=self.root)
        self.overlay.root.deiconify()
        self.restyle_pill(place=self._pill_at)

    def restyle_pill(self, place=None):
        """Put the real pill into the state being tuned.

        Rest is the one that needed this: `REST_SCALE` and `rest_size()`
        decide how big the pill shrinks to when it minimises to the F, and
        there was no way to see that - the workbench only ever showed the
        full bar, so the one geometry you could not check was the one with
        its own constant."""
        pill = self.overlay
        if pill is None:
            return
        pill.state = self.state_var.get()
        pill.idle_since = None
        pill.rest_w, pill.rest_h = flow_pill.rest_size(
            pill.H * flow.REST_SCALE, pill.theme, flow.ASSETS_DIR)
        if self.rest_var.get().startswith("rested"):
            pill.resting = False       # so _enter_rest does not early-return
            pill._enter_rest()
        else:
            pill.resting = True
            pill._leave_rest()
        pill._draw_pill()
        if place is not None:
            pill.root.geometry("+%d+%d" % place)
        pill.root.lift()
        # remember where it ended up, so a rebuild does not yank a pill you
        # have dragged somewhere useful back to its starting corner
        self.root.after_idle(self._remember_pill)

    def _remember_pill(self):
        if self.overlay is not None:
            try:
                self._pill_at = (self.overlay.root.winfo_x(),
                                 self.overlay.root.winfo_y())
            except tk.TclError:
                pass

    # --------------------------------------------------------------- export
    def values(self):
        """What is about to be written - read back off the modules.

        Off the modules and not off the sliders, because the modules are what
        drew the preview. Two sources of truth would let the export and the
        thing you were looking at disagree, which is the whole failure this
        tool exists to stop."""
        out = []
        for target, name, kind, _var in self.vars.values():
            if name == "WAVE_BAND":
                continue
            live = getattr(target, name)
            out.append((FILES[target], name,
                        live if kind is str else fmt(live, kind)))
        out.append((FILES[flow_pill], "WAVE_BAND",
                    "(%s, %s)" % tuple(fmt(v, float)
                                       for v in flow_pill.WAVE_BAND)))
        return sorted(set(out))

    def copy_values(self):
        text = "\n".join("%s · %s = %s" % row for row in self.values())
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.note.configure(text="Copied %d values." % len(self.values()),
                            fg="#287a53")

    def apply_to_source(self):
        """Write the values into the source, so nothing is retyped by hand.

        A name is only rewritten when its value actually differs from what is
        already there, compared as a number rather than as text: `0.60` and
        `0.6` are the same setting, and a formatter that reflowed one into the
        other would put a diff on every file every time you pressed this. Each
        line keeps its trailing comment, at the column it was already at - the
        comments are why these constants are readable, and re-flowing them to
        save a copy-paste would be a bad trade."""
        edits, missed, wrote = {}, [], []
        for filename, name, value in self.values():
            edits.setdefault(filename, []).append((name, value))
        for filename, pairs in edits.items():
            path = os.path.join(ROOT, filename)
            text = original = open(path, encoding="utf-8").read()
            for name, value in pairs:
                if name in ("W", "H"):
                    continue                      # rewritten as the pair below
                text, done = _set_constant(text, "%s = " % name, value)
                if done is None:
                    missed.append("%s in %s" % (name, filename))
                elif done:
                    wrote.append(name)
            if filename == "flow.py":
                pair = "%d, %d" % (int(flow.Overlay.W), int(flow.Overlay.H))
                text, done = _set_constant(text, "    W, H = ", pair)
                if done is None:
                    missed.append("Overlay W, H in flow.py")
                elif done:
                    wrote.append("Overlay W, H")
            if text != original:
                open(path, "w", encoding="utf-8").write(text)
        if missed:
            messagebox.showwarning(
                "Not all values landed",
                "These could not be found in the source and were left alone:"
                "\n\n" + "\n".join(missed))
        if not wrote and not missed:
            self.note.configure(text="Nothing to write - the source already "
                                     "has these values.", fg="#716e76")
            return
        self.note.configure(
            text="Wrote %d value(s): %s.\nRestart Flow State to see them "
                 "in the app, then run the tests and commit."
                 % (len(wrote), ", ".join(wrote)),
            fg="#287a53" if not missed else "#b72f28")


def _same(current, wanted):
    """Is the source already set to this? Compared as values, so 0.60 and 0.6
    do not read as a change and put a diff on the file for nothing."""
    try:
        have = ast.literal_eval(current.strip())
        want = ast.literal_eval(wanted.strip())
    except (ValueError, SyntaxError):
        return current.strip() == wanted.strip()
    if isinstance(have, tuple) and isinstance(want, tuple):
        return (len(have) == len(want)
                and all(_close(a, b) for a, b in zip(have, want)))
    return _close(have, want)


def _close(a, b):
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) < 1e-9
    return a == b


def _set_constant(text, prefix, value):
    """Rewrite `prefix<literal>` in place, keeping its trailing comment where
    it was. Returns (text, changed) - changed is None when the name is not in
    the file at all, which is a real problem and is reported rather than
    silently skipped."""
    pattern = re.compile(
        r"^(%s)([^#\n]*?)([ \t]*)(#.*)?$" % re.escape(prefix), re.M)
    match = pattern.search(text)
    if match is None:
        return text, None
    literal = _quote(value)
    if _same(match.group(2), literal):
        return text, False
    gap = match.group(3) or ""
    if match.group(4):
        # hold the comment's column: give back what the literal's width took
        column = len(match.group(1)) + len(match.group(2)) + len(gap)
        gap = " " * max(1, column - len(match.group(1)) - len(literal))
    replacement = match.group(1) + literal + gap + (match.group(4) or "")
    return text[:match.start()] + replacement + text[match.end():], True


def _quote(value):
    return '"%s"' % value if re.match(r"^[A-Za-z]", value) else value


def fit_height(screen, top=30, chrome=90, tallest=940, shortest=380):
    """How tall the panel may open on a screen this tall.

    The panel used to open at a hardcoded 900px. On a laptop - and on any
    scaled display, where the same pixels buy less screen - that put the
    bottom of the window below the bottom of the monitor, taking the pill
    controls and the Apply button with it. Nothing looked broken; those
    controls simply were not there, which reads as the tool not having
    them."""
    return max(shortest, min(tallest, screen - top - chrome))


def main():
    root = tk.Tk()
    root.geometry("340x%d+10+%d" % (fit_height(root.winfo_screenheight()), 30))
    Workbench(root)
    root.mainloop()


if __name__ == "__main__":
    main()
