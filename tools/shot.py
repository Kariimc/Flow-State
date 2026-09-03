"""Photograph the real app, in one command.

This exists because "look at it before you say it is fixed" kept losing to
how expensive looking was. Every check meant hand-writing the same twenty
lines - Xvfb, stubs, patch `flow`, build a Hub, grab the screen, crop, zoom -
so under pressure the check got skipped and a claim went out instead. Several
of those claims were wrong, and the person who found out was the user.

So the check is one line now:

    python tools/shot.py badge --sizes 34,48,96
    python tools/shot.py pill --state recording --rest
    python tools/shot.py hub --theme dark --page history

Every shot is the real `flow_hub.Hub`, the real `flow.Overlay`, and the real
`flow_pill` renderer - never a redrawing of them. `badge` needs no display at
all, which makes the most common check the cheapest one.

Off Windows: point FLOW_STUBS at the platform stand-ins and run under Xvfb.
"""
import argparse
import os
import sys
import tempfile

def _become_dpi_aware():
    """Match Tk's coordinates to the screenshot's pixels, before any window.

    `flow.main()` does this for the app, but this tool imports `flow` without
    running it, so it inherited none of it. On a 150% display Tk then reported
    logical pixels (a 940-wide Hub) while `ImageGrab` returned physical ones
    (1410 wide), and the fixed crop kept the top-left ~62% of every shot: the
    Hub lost its bottom and right edge, and the pill photograph was mostly the
    desktop behind it. HANDOFF.md's DPI warning is about exactly this."""
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)   # per-monitor aware
    except (AttributeError, OSError):
        pass                                            # not Windows, or older


HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
if os.environ.get("FLOW_STUBS"):
    sys.path.insert(0, os.environ["FLOW_STUBS"])

try:
    import flow
    import flow_pill
except ImportError as exc:                                   # pragma: no cover
    raise SystemExit(
        "%s\n\nRun this with the venv's Python:\n"
        "    .venv%sScripts%spython.exe tools%sshot.py ...\n"
        % (exc, os.sep, os.sep, os.sep)) from exc

THEME_BG = {"light": "#f0ede6", "dark": "#222329"}


OFFSCREEN = (-4000, -4000)     # far outside any real monitor


def _grab_window(window, width, height):
    """Photograph one window straight out of Windows, wherever it is.

    Asking the *screen* for a picture means the window has to be on the
    screen, in front, while Kariim is using the machine - which is how taking
    a screenshot turned into windows flashing over his work. `PrintWindow`
    renders the window into an off-screen bitmap instead, so the window can
    sit at -4000,-4000 and never appear at all.

    Returns None if Windows declines, and the caller falls back to the screen."""
    try:
        import ctypes
        from ctypes import wintypes
        from PIL import Image
    except ImportError:                                      # pragma: no cover
        return None

    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    hwnd = int(window.winfo_id())
    width, height = int(width), int(height)

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long),
                    ("biHeight", ctypes.c_long), ("biPlanes", wintypes.WORD),
                    ("biBitCount", wintypes.WORD),
                    ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD),
                    ("biXPelsPerMeter", ctypes.c_long),
                    ("biYPelsPerMeter", ctypes.c_long),
                    ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD)]

    screen_dc = user32.GetDC(0)
    mem_dc = gdi32.CreateCompatibleDC(screen_dc)
    bitmap = gdi32.CreateCompatibleBitmap(screen_dc, width, height)
    old = gdi32.SelectObject(mem_dc, bitmap)
    try:
        # 2 = PW_RENDERFULLCONTENT, which is what makes it work for the
        # composited and layered windows this app uses.
        if not user32.PrintWindow(hwnd, mem_dc, 2):
            return None
        header = BITMAPINFOHEADER()
        header.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        header.biWidth, header.biHeight = width, -height   # negative: top-down
        header.biPlanes, header.biBitCount = 1, 32
        header.biCompression = 0                           # BI_RGB
        buffer = ctypes.create_string_buffer(width * height * 4)
        if not gdi32.GetDIBits(mem_dc, bitmap, 0, height, buffer,
                               ctypes.byref(header), 0):
            return None
        return Image.frombuffer("RGB", (width, height), buffer,
                                "raw", "BGRX", 0, 1)
    finally:
        gdi32.SelectObject(mem_dc, old)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(0, screen_dc)


def _grab(box):
    """Grab an exact screen rectangle.

    The box is asked of the window itself (`winfo_rootx`/`winfo_rooty`), never
    assumed from the geometry string. Windows places a *frame* at `+0+0`, so
    the client area starts a title bar lower and a border to the right; the
    old fixed `(0, 0, w, h)` crop therefore lost the bottom of every Hub shot
    and photographed the desktop above it instead."""
    from PIL import ImageGrab
    return ImageGrab.grab(xdisplay=os.environ.get("DISPLAY"),
                          all_screens=True).crop(box)


def _run_for(root, seconds):
    """Let the app's own `after` timers fire for a real interval."""
    import time
    end = time.time() + seconds
    while time.time() < end:
        root.update()
        root.update_idletasks()
        time.sleep(0.01)


def _settle(root, window, times=40):
    """Let the window finish drawing. It is never raised and never fronted.

    An earlier version lifted it and set `-topmost` so the running copy of
    Flow State could not photobomb the shot. That fixed the picture and broke
    the machine: every check threw a window over whatever Kariim was doing.
    The window is off-screen now and photographed by handle, so nothing has
    to be in front of anything."""
    for _ in range(times):
        root.update()
        root.update_idletasks()


def _strip(images, gap=14, bg="#9a9a9a"):
    """Lay shots out side by side at their true sizes.

    True sizes, and never magnified: a badge blown up with nearest-neighbour
    so its pixels are countable looks broken even when it is fine, and that
    misread cost a round of its own."""
    from PIL import Image
    width = sum(i.width for i in images) + gap * (len(images) + 1)
    height = max(i.height for i in images) + 2 * gap
    sheet = Image.new("RGB", (width, height), bg)
    x = gap
    for image in images:
        sheet.paste(image, (x, (height - image.height) // 2))
        x += image.width + gap
    return sheet


def shoot_badge(args):
    """The brand mark, at the sizes it is actually drawn. No display needed."""
    sizes = [int(s) for s in args.sizes.split(",")]
    themes = ["light", "dark"] if args.theme == "both" else [args.theme]
    rows = []
    for theme in themes:
        for size in sizes:
            image = flow_pill.build_badge_image(
                size, theme, flow.ASSETS_DIR, THEME_BG[theme])
            if image is None:
                raise SystemExit("no badge for theme %r - is Pillow present?"
                                 % theme)
            rows.append(image)
    print("badge %s at %s" % ("+".join(themes),
                              ", ".join("%dpx" % s for s in sizes)))
    return _strip(rows)


def shoot_pill(args):
    """The real Overlay, in the state asked for."""
    _become_dpi_aware()
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()
    with _patched(tempfile.mkdtemp()), _theme(args.theme):
        pill = flow.Overlay(master=root)
    if getattr(args, "size", None):
        if args.size not in flow.PILL_SIZES:
            raise SystemExit("no such size %r - pick from %s"
                             % (args.size, ", ".join(flow.PILL_SIZES)))
        # Through `_restyle`, the same path the Hub uses, so the photograph
        # proves the live resize rather than a number set behind its back.
        pill._restyle(size=args.size)
    # `_show` is the state change, not `pill.state = ...`. Assigning the
    # attribute leaves the ring the colour it already was and never starts the
    # per-state animation, so all six states photographed identically - the
    # tool answered every question with the same picture.
    pill._show(args.state)
    if args.rest:
        pill.rest_w, pill.rest_h = flow_pill.rest_size(
            pill.H * flow.REST_SCALE, pill.theme, flow.ASSETS_DIR)
        pill.resting = False
        pill._enter_rest()
    pill.root.deiconify()
    # `_show` re-places the pill at its saved anchor, which is wherever the
    # user parked it - often under another window. Park it for the photograph
    # through the app's own placement path, so nothing puts it back.
    pill.pos = OFFSCREEN
    pill._place()
    # No `_settle` here. The pill already asks for `-topmost` itself and
    # cannot be activated (WS_EX_NOACTIVATE); setting the attribute a second
    # time reshuffles the z-order and it loses to whatever window is focused,
    # so the photograph came back showing the desktop behind it.
    # `_animate` reschedules itself every 30 ms, so the waveform only differs
    # between states once real time has passed. Pump the loop for a beat.
    _run_for(root, 0.8)
    print("pill %s %s  %dx%d" % (args.theme, args.state,
                                 pill.cur_w, pill.cur_h))
    shot = _grab_window(pill.root, pill.cur_w, pill.cur_h + 3)
    if shot is not None:
        return shot
    x, y = pill.root.winfo_rootx(), pill.root.winfo_rooty()   # last resort
    return _grab((x, y, x + pill.cur_w, y + pill.cur_h + 3))


def shoot_hub(args):
    """The real Hub, on the page asked for, at the size it opens."""
    _become_dpi_aware()
    import tkinter as tk
    import flow_hub

    root = tk.Tk()
    root.withdraw()
    with _patched(tempfile.mkdtemp()), _theme(args.theme):
        hub = flow_hub.Hub(root, flow)
    hub.show_page(args.page)
    hub.top.geometry("%dx%d+%d+%d" % ((args.width, args.height) + OFFSCREEN))
    _settle(root, hub.top)
    print("hub %s %s  %dx%d  sidebar %d  badge %d px"
          % (args.theme, args.page, args.width, args.height, hub.sidebar_w,
             hub._brand_mark.width() if hub._brand_mark else 0))
    shot = _grab_window(hub.top, args.width, args.height)
    if shot is not None:
        return shot
    x, y = hub.top.winfo_rootx(), hub.top.winfo_rooty()   # last resort
    return _grab((x, y, x + args.width, y + args.height))


class _theme:
    """Draw in a theme without touching the user's saved settings."""

    def __init__(self, name):
        self.name = name

    def __enter__(self):
        self.was = flow.THEME
        flow.THEME = self.name
        flow_pill._IMAGE_CACHE.clear()

    def __exit__(self, *_exc):
        flow.THEME = self.was
        flow_pill._IMAGE_CACHE.clear()


class _patched:
    """Point the app's state at a scratch folder.

    A screenshot must never write to real history, settings or the overlay's
    saved position - taking a picture of the app is not a reason to move the
    user's pill."""

    def __init__(self, folder):
        self.folder = folder
        self.patches = []

    def __enter__(self):
        from unittest import mock
        sys.path.insert(0, ROOT)
        import test_flow_hub as fakes          # the fakes already exist there

        self.patches = [
            mock.patch.object(flow, "BASE_DIR", self.folder),
            mock.patch.object(flow, "HISTORY", fakes.FakeHistory()),
            mock.patch.object(flow, "CORRECTIONS", fakes.FakeCorrections()),
            mock.patch.object(flow, "RECOVERY", fakes.FakeRecovery()),
            mock.patch.object(flow, "DELIVERY", fakes.FakeDelivery()),
            mock.patch.object(flow, "get_autostart", return_value=False),
            mock.patch.object(flow, "available_microphones", return_value=[]),
            mock.patch.object(flow.Overlay, "POS_FILE",
                              os.path.join(self.folder, "overlay_pos.txt")),
        ]
        for patcher in self.patches:
            patcher.start()

    def __exit__(self, *_exc):
        for patcher in self.patches:
            patcher.stop()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="shot.png")
    subs = parser.add_subparsers(dest="what", required=True)

    badge = subs.add_parser("badge", help="the brand mark at real sizes")
    badge.add_argument("--sizes", default="34,48,96")
    badge.add_argument("--theme", default="both",
                       choices=["light", "dark", "both"])
    badge.set_defaults(run=shoot_badge)

    pill = subs.add_parser("pill", help="the floating overlay")
    pill.add_argument("--theme", default="light", choices=["light", "dark"])
    pill.add_argument("--state", default="recording",
                      choices=sorted(flow.Overlay.DOTS))
    pill.add_argument("--size", default=None,
                      help="a name from flow.PILL_SIZES; default is the saved one")
    pill.add_argument("--rest", action="store_true",
                      help="the resting badge instead of the bar")
    pill.set_defaults(run=shoot_pill)

    hub = subs.add_parser("hub", help="the settings window")
    hub.add_argument("--theme", default="light", choices=["light", "dark"])
    hub.add_argument("--page", default="general")
    hub.add_argument("--width", type=int, default=940)
    hub.add_argument("--height", type=int, default=680)
    hub.set_defaults(run=shoot_hub)

    args = parser.parse_args(argv)
    image = args.run(args)
    image.save(args.out)
    print("-> %s  %dx%d" % (args.out, image.width, image.height))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
