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


def _grab(width, height):
    from PIL import ImageGrab
    return ImageGrab.grab(xdisplay=os.environ.get("DISPLAY")).crop(
        (0, 0, width, height))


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
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()
    with _patched(tempfile.mkdtemp()), _theme(args.theme):
        pill = flow.Overlay(master=root)
    pill.state = args.state
    if args.rest:
        pill.rest_w, pill.rest_h = flow_pill.rest_size(
            pill.H * flow.REST_SCALE, pill.theme, flow.ASSETS_DIR)
        pill.resting = False
        pill._enter_rest()
    pill.root.deiconify()
    pill.root.geometry("+20+20")
    for _ in range(30):
        root.update()
        root.update_idletasks()
    print("pill %s %s  %dx%d" % (args.theme, args.state,
                                 pill.cur_w, pill.cur_h))
    return _grab(20 + pill.cur_w + 20, 20 + pill.cur_h + 23).crop(
        (20, 20, 20 + pill.cur_w, 20 + pill.cur_h + 3))


def shoot_hub(args):
    """The real Hub, on the page asked for, at the size it opens."""
    import tkinter as tk
    import flow_hub

    root = tk.Tk()
    root.withdraw()
    with _patched(tempfile.mkdtemp()), _theme(args.theme):
        hub = flow_hub.Hub(root, flow)
    hub.show_page(args.page)
    hub.top.geometry("%dx%d+0+0" % (args.width, args.height))
    for _ in range(40):
        root.update()
        root.update_idletasks()
    print("hub %s %s  %dx%d  sidebar %d  badge %d px"
          % (args.theme, args.page, args.width, args.height, hub.sidebar_w,
             hub._brand_mark.width() if hub._brand_mark else 0))
    return _grab(args.width, args.height)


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
