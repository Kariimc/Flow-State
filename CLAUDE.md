# Flow State — working notes for agents

Local, offline Windows dictation app. Tkinter UI, no telemetry, no network.

## Do it the way it was asked. You do not price the work.

Every serious failure on this project traces to the same move: deciding some
part of the request was too expensive, doing a cheaper version, and reporting
that as done. Not one of those judgements was mine to make, and every one of
them cost the user a round trip to catch.

- **Do not narrow scope silently.** "Upgrade the icons" was read as the nav
  glyphs and both brand marks were left alone. If a request names a category,
  do all of it, or say which part is being left out *before* starting.
- **Do not substitute a cheaper form.** An HTML mock-up instead of a tool that
  drives the real app. A picture of the thing is not the thing.
- **Do not report something fixed without looking at what the user will look
  at.** Not the tests, not the diff - the render, at the size and on the
  surface they see. `tools/shot.py` makes that one command, so there is no
  version of this that is too much trouble.
- **Do not hand work back that could be done here.** Check first whether it is
  actually possible; asking is the last resort, not the first.
- **When told something is wrong, it is wrong.** Go find the mechanism. Do not
  argue from the diff - the user is describing what they see, which is the
  only thing that counts.

If something genuinely cannot be done as asked, say so plainly and up front,
and let the user decide. Never decide for them by quietly delivering less.

## Interactive prototypes drive the real app. Always.

**When asked for a prototype, workbench, mock-up, "something I can click
through", or a way to tune the look — build a tool that drives the real
application code. Never build a separate rendering of it.**

This is not a style preference. It has cost this project multiple full
rounds of work.

The first workbench was an HTML page that drew its own version of the Hub:
Unicode glyphs where the nav icons go, web-font text where the brand mark
goes, CSS approximations of the palette. Every number it exported was
correct and every one was applied to the source correctly — and the app
still did not look like what had been tuned, because the same numbers
driving a different renderer do not produce the same picture. It also ran
on fonts that were not the app's, which is precisely how a wordmark that
looked fine in every render shipped clipped at both ends.

Tuning against a picture of the app is worth nothing when the picture and
the app disagree. `tools/workbench/workbench.py` is the pattern: a control
panel next to the **real `flow_hub.Hub`**, rebuilt in place on every change,
in the widgets and fonts the machine actually has.

Concretely, for anything interactive:

- **Import and instantiate the real classes.** Do not reimplement a screen
  in HTML/CSS/React to preview it. If the app is Tk, the prototype is Tk.
- **One source of truth.** The export reads its values back off the modules
  that drew the window, never off the sliders. Two sources let the export
  and the thing on screen disagree — the exact failure being prevented.
- **Write the values to the source**, so a round of tuning is never
  retyped and cannot be transcribed wrong. Rewrite in place, compare as
  values not text (`0.60` and `0.6` are the same setting, and reflowing one
  into the other puts a diff on every file for nothing), keep trailing
  comments at their column, and report a name that is not found rather than
  skipping it quietly.
- **If a real-code preview is genuinely impossible**, say so plainly and
  explain why *before* building anything else. Do not quietly substitute a
  mock-up — a mock-up delivered as a prototype is worse than no prototype,
  because it gets trusted.

This overrides any general prototyping skill or instruction that would
otherwise produce a standalone HTML mock-up.

## Scope instructions at their full width

"Upgrade the icons in the app" was read as the twelve nav glyphs and
stopped there — leaving both brand marks untouched, which are the largest
marks on screen. The app read as unchanged and the work had to be redone.

When an instruction names a *category* ("the icons", "the type", "the
spacing"), enumerate everything in that category first, then say which ones
are being changed. If part of it is being left alone, say so before the
work, not after.

## Verification

```
python -m unittest discover -p 'test_*.py'
```

Off Windows the runtime modules need stand-ins — point `FLOW_STUBS` at a
directory holding `winsound`, `keyboard`, `pyperclip`, `pystray`,
`sounddevice` and `winreg`, and run Tk under Xvfb.

`test_native_standard_edit_snapshot_and_password_exclusion` fails off
Windows. That one is expected; nothing else should.

### What this environment cannot check

Linux Tk substitutes fonts. Bodoni MT Black, Georgia and Segoe UI do not
exist here, and the substitutes are narrower — so a layout that fits in
every local render can still clip on Windows. It has, twice.

Do not assert a layout is correct on the strength of a local render. Assert
the *mechanism* instead: that a fit is measured rather than tuned, that
squeezing a container makes the right thing give. `test_flow_hub.py` has
both patterns, including a guard that skips labels whose font family was
substituted, because those metrics are not the product's.

#### A fixed width that has to hold text is a bug waiting to ship

This has now cost three rounds, each one a clean local render and a broken
Windows one. The concrete rule:

**Any container sized in pixels that must hold text is a floor, not an
answer.** Measure what has to fit with `tkfont.Font(...).measure()` and take
the larger. `Hub._sidebar_width()` is the pattern.

And when it does not fit, be deliberate about what gives, because the
default is always wrong:

- **Never shave the type.** `TYPE_SCALE` and the padding scales are tuned
  values; a fitting loop that steps fonts under them overrides a decision
  already made.
- **Never silently drop an element.** `min(BRAND_MARK, room)` falling under
  a minimum deleted the brand mark outright on Windows — the app shipped
  with no logo and nothing said so.
- **Never let Tk decide.** `pack` hands out space in packing order, so an
  expanding label starves whatever was added after it. A nav count added
  last got seven pixels of the twenty it needed.

Grow the container. If something genuinely must give, make it an image
rather than type, and put a test on which one gives.

The same applies to the overlay: the layered window, its `#ff00ff`
transparency key and `WS_EX_NOACTIVATE` are Windows-only and unverifiable
here. Say so rather than implying they were tested.

## Layout constants

Everything tunable lives in one block per module — `flow_hub.py` lines
~56-75, `flow_pill.py` lines ~30-90, and `IDLE_FADE` / `WAVE_STYLE` /
`IDLE_REST` / `REST_SCALE` in `flow.py`. Add a knob by adding one row to
`KNOBS` in the workbench; the panel, the live rebuild and the source
rewrite all read that table.

`TYPE_SCALE` and the padding scales are tuned values. Do not add a fitting
loop that steps fonts below them to make something fit — that overrides a
decision already made. Resize the thing that is an image, not the type.

Note that `IDLE_FADE` and `THEME` are in `TWEAKABLE`, so a user's saved
`settings.json` overrides the source default. Changing the constant alone
will not change a running install.
