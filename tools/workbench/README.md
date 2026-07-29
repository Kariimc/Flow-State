# Layout workbench

Tune the app's layout against the app.

```
.\.venv\Scripts\python.exe tools\workbench\workbench.py
```

The venv's Python, not the system one — `flow.py` imports `keyboard`,
`sounddevice` and friends, and those are installed in `.venv`. And
`python.exe` rather than `pythonw.exe`, so a traceback lands in the console
instead of the window silently never appearing.

A control panel opens next to **the real Hub** — the actual `flow_hub.Hub`,
in the actual fonts and widgets your machine has, rebuilt as you move a
slider. Not a preview of it, not a mock-up of it. The window you are looking
at is the window the app opens.

**Apply to source** writes the values into `flow.py`, `flow_hub.py` and
`flow_pill.py` in place, keeping each line's trailing comment where it was.
It only rewrites a name whose value actually differs, compared as a number —
`0.60` and `0.6` are the same setting — so pressing it twice does nothing the
second time. Then run the tests and commit:

```
python -m unittest discover -p 'test_*.py'
```

**Copy values** puts the same list on the clipboard if you would rather apply
them by hand.

## Why it works this way

The previous workbench was an HTML page that drew its own Hub — Unicode
glyphs where the nav icons go, web-font text where the brand mark goes, CSS
approximations of the palette. Its numbers were real and they transferred to
the source correctly, and the app still did not look like what had been
tuned, because the same numbers driving a different renderer do not produce
the same picture. It also ran on fonts that were not the app's, which is the
difference that let a clipped wordmark ship.

Tuning against a picture of the app is worth nothing if the picture and the
app disagree. So there is no picture here.

For the same reason the export reads its values back off the modules that
drew the window rather than off the sliders. One source of truth, so what
gets written is what you were looking at.

## Adding a knob

Add a row to `KNOBS` in `workbench.py`:

```python
(flow_hub, "SECTION_RADIUS", "Card radius", int, 0, 24, 1),
```

That is the whole change — the panel, the live rebuild and the source
rewrite all read the same table. The name must match the constant's name in
its module, because that is what gets rewritten on disk. If it does not
match, the apply reports it as missed rather than skipping it quietly.

## Off Windows

Point `FLOW_STUBS` at a directory holding stand-ins for `winsound`,
`keyboard`, `pyperclip`, `pystray`, `sounddevice` and `winreg` so the runtime
modules import, and run it under Xvfb.
