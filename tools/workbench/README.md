# Layout workbench

A single self-contained HTML page for tuning the floating pill and the Hub
against the real geometry, rather than against a mock-up of it. It ports
`flow_pill.py`'s layout and all six waveform styles to canvas and renders the
shipped brand art, so a value that looks right in the page is a value that
works in the app.

Open `workbench.html` in a browser. Drag the pill, drag the ⠿ handles on the
Hub, move the sliders, then **Export changes** — the export names the real
constant behind every value you moved.

## Keeping it honest

The page reports what you changed *against a baseline*, and that baseline is
generated from the source, not hand-written:

```
python tools/workbench/sync_baseline.py          # rewrite the baseline
python tools/workbench/sync_baseline.py --stamp  # what the source is now
```

Run the sync after applying a round of changes. Every export begins with the
baseline stamp it was produced from; if that stamp does not match `--stamp`,
the export came from a stale page and its values may already be applied.

Off Windows, point `FLOW_STUBS` at a directory holding stand-ins for
`winsound`, `keyboard`, `pyperclip`, `pystray` and `sounddevice` so the
runtime modules import.
