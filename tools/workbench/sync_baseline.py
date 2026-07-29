"""Rewrite the workbench's baseline from the live source, and stamp it.

The workbench reports what you change against a baseline. That baseline used
to be hand-written, so after a round of changes was applied it kept reporting
values that were already in the source - and there was no way to tell a stale
page from a current one just by looking at it.

This reads the real constants out of flow.py / flow_pill.py / flow_hub.py,
regenerates the baseline, and stamps it with a short digest that the workbench
shows in its header and repeats at the top of every export. If an export's
stamp does not match what `python tools/workbench/sync_baseline.py --stamp`
prints, that export came from a stale page.

Run after applying a round of changes, then republish the page.
"""
import argparse
import hashlib
import json
import os
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))
# Off Windows the runtime modules need stand-ins for the platform packages.
_stubs = os.environ.get("FLOW_STUBS")
if _stubs:
    sys.path.insert(0, _stubs)

import flow                                                  # noqa: E402
import flow_hub                                              # noqa: E402
import flow_pill                                             # noqa: E402


def _grid_step_default():
    import inspect
    return inspect.signature(flow_pill.grid_lines).parameters["step"].default


def baseline():
    """Every value the workbench can change, as the source currently has it."""
    return {
        "theme": flow_pill.theme_name(flow.THEME),
        "style": flow.WAVE_STYLE,
        "state": "recording", "level": 70, "auto": True,
        "W": flow.Overlay.W, "H": flow.Overlay.H,
        "zoom": 2, "shadow": 2.5,
        "anchor": "bottom-center", "pos": None,
        "padW": flow_pill.WAVE_PAD,
        "panelT": flow_pill.WAVE_BAND[0],
        "panelB": flow_pill.WAVE_BAND[1],
        "splitL": flow_pill.SPLIT_LEFT,
        "splitR": flow_pill.SPLIT_RIGHT,
        "grid": _grid_step_default(),
        "ring": 1.2,
        "fade": flow.IDLE_FADE,
        "showText": False,
        "partial": "text appears at your cursor",
        "edge": True,                       # pill_layout spans the paper
        "minimize": flow.IDLE_REST == "minimize",
        "miniScale": flow.REST_SCALE,
        "hubTheme": flow_pill.theme_name(flow.THEME),
        "side": flow_hub.SIDEBAR_W,
        "pad": flow_hub.PAGE_PAD,
        "gap": flow_hub.SECTION_GAP,
        "row": flow_hub.ROW_PAD,
        "font": flow_hub.TYPE_SCALE,
        "radius": flow_hub.SECTION_RADIUS,
        "graph": True,
        "gridSize": flow_hub.GRID_STEP,
        "navOrder": [key for key, _label in flow_hub.Hub.NAV],
        "rowOrder": None,
    }


def stamp(values):
    blob = json.dumps(values, sort_keys=True).encode("utf-8")
    digest = hashlib.sha1(blob).hexdigest()[:6]
    label = "%dx%d · fade %ss · hub %d/%.2fx · nav %s-first" % (
        values["W"], values["H"], values["fade"], values["side"],
        values["font"], values["navOrder"][0],
    )
    return digest, label


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stamp", action="store_true",
                        help="print the current stamp and exit")
    parser.add_argument("--page", default=str(HERE / "workbench.html"))
    args = parser.parse_args()

    values = baseline()
    digest, label = stamp(values)
    if args.stamp:
        print("%s  (%s)" % (digest, label))
        return

    page = pathlib.Path(args.page)
    text = page.read_text(encoding="utf-8")

    lines = ["const D = {"]
    for key, value in values.items():
        lines.append("  %s:%s," % (key, json.dumps(value)))
    lines.append("};")
    block = re.compile(r"const D = \{.*?\n\};", re.S)
    if not block.search(text):
        raise SystemExit("baseline block not found in " + str(page))
    text = block.sub(lambda _m: "\n".join(lines), text, count=1)

    # a lambda, not a string: json.dumps escapes the label's separator to
    # · and re.sub would read that backslash as a template escape
    replacement = 'const BASELINE = {stamp:%s, label:%s};' % (
        json.dumps(digest), json.dumps(label))
    text, hits = re.subn(r'const BASELINE = \{[^}]*\};',
                         lambda _m: replacement, text, count=1)
    if not hits:
        raise SystemExit("stamp block not found in " + str(page))
    page.write_text(text, encoding="utf-8")
    print("synced %s\n  stamp %s\n  %s" % (page.name, digest, label))


if __name__ == "__main__":
    main()
