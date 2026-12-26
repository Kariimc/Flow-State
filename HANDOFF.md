# Flow State — Engineering Handoff

## Speech and release checks, 2026-12-26 UTC

The isolated repair branch includes the interrupted work, six release
fixes and follow-up checks for capture, window identity and recovery.
The [report](wargames/release-repairs.md) records the baselines, 230
passing isolated tests, the independent static PASS and reproduction
steps. Final recognition now overlaps the recovery WAV write. Delivery
waits for both. Next, verify the real segmenter with the same synthetic
prompts in a disposable offline build. Keep native and package checks
open until separately cleared.

## Release repairs, 2026-12-24 UTC

The isolated branch `codex/flow-release-repairs` starts at `0e6daa0`.
See [the release checks](wargames/release-repairs.md) for startup, dictation,
X11 shortcuts, recovery, offline models and recording privacy. The next
release gate is an offline check of the actual packages and native input.

## Previous recovery, 2026-09-17

`codex/linux-x11-recovery` completes the tested Ubuntu 24.04 amd64 X11 preview.
Read the current section of `PROGRESS.md` for the exact proof. The preview now
includes XInput2 hotkeys with an evdev fallback, ownership-safe clipboard
recovery, Unicode paste and type delivery, AT-SPI password exclusion, XDG
startup, PulseAudio cues, a native transparent click-through pill, and an
offline `.deb` with bundled speech and VAD models.

Final Windows suite: 262 tests in 23.848 seconds, OK with 44 deliberate desktop
or platform skips. Final native X11 suite: 40 tests in 10.498 seconds, OK.
Independent code review passed after reproducing and closing both clipboard
races. Independent video review passed the real moving Ubuntu overlay for
transparency, clipping, stability and waveform motion. Package install, upgrade
and removal preserve user data and remove generated package bytecode.

README contains the supported system, compositor requirement, package commands
and direct-typing limits. This is X11 preview clearance only. Wayland and later
engine work remain in `PLAN.md`. The branch may be pushed and PR #21 marked
ready; merging to main still needs Kariim's fresh approval.
## Historical implementation notes

A local, offline voice-dictation app for Windows in the spirit of Wispr Flow.
Hold or tap a hotkey, speak, and the text is inserted into the captured target
window. No audio leaves the machine. The app uses five production modules:
`flow.py` for capture/delivery, `flow_features.py` for durable data and text
features, `flow_pill.py` for the floating pill's art and waveform styles,
`flow_hub.py` for the standard-library Tk UI, and `flow_platform.py` for every
call only one operating system can answer.

Status: shipped on `main`. The floating pill is the shipped brand art rebuilt
at bar size instead of a drawn stand-in, six waveform styles ship behind a new
Appearance setting, the badge carries a holofoil F and an obsidian crystal with
a red ring while the microphone is open, the Hub is retuned with a redrawn icon
family, and `assets/build_assets.py` no longer leaves export checkerboard in
`pill-light.png` / `pill-dark.png` / `flow-icon.png` or bites chunks out of
`waveform.png`. 226 tests pass, including 27 native Tk Hub tests, 30
`test_flow_pill.py` tests, 25 platform-layer tests, 5 focus tests and 4
installer tests; all twenty Python, test, benchmark, tool and packaging files
compile.

Verified off Windows under Xvfb by photographing the real `Overlay` and the
real Hub in both themes across all six styles, plus the resting pill and the
rounded cards. **Historical note, superseded by PROGRESS.md's September 3 native proof:** the first Windows launch was still owed: layered-window
transparency (`-transparentcolor`) and `WS_EX_NOACTIVATE` cannot be exercised
elsewhere, and one Hub test (the Win32 edit-control snapshot) can only pass
there. Merged on Kariim's explicit approval ahead of that run.

The accuracy-lab scratch artifacts that were committed here on 2026-07-18
(`accuracy-native-smoke.png`, `flow-state-accuracy-lab-preview.html`,
`ui_accuracy_smoke_temp.py`) were removed on 2026-08-23, along with the stale
`flowstateworkbench.html` export. Nothing imported or opened any of them; the
`test_flow_hub.py` coverage and the PROGRESS/README notes from that round stay.

## The laptop caught up — 2026-08-22

Local main was 16 commits behind. The newer work is merged in and his own pill
settings survived it: THEME dark, IDLE_FADE 20, pill 150 by 23, REST_SCALE 1.

Two calls made by hand during the merge:
- CLAUDE.md stays deleted. His fresh-world reset on 22 Aug is newer than the
  29 July edit the remote still carries.
- `WAVE_PAD` was held at 0.07, not his 0.05, because at a 125 by 18 pill his
  value leaves under a pixel between the trace and the badge. SETTLED by him
  on 2026-09-03: "use my value and stop me shrinking the pill below my size."
  It is 0.05 now and the 125 by 18 size is gone. `flow.PILL_FLOOR` is his own
  150 by 23, enforced in `Overlay._set_size` and in the Hub's Appearance size
  control, and `test_flow_pill.PillFloorTests` asserts it. A minimum pixel gap
  was offered as the deeper fix and he has not asked for it; do not add one.

Test state at that merge: 181 run, 2 fail, both of them the Hub sidebar tests
that already failed on the remote beforehand. Not caused by the merge and not
fixed by it. Corrected on 2026-08-22: the suite is green at 185.

CORRECTED 2026-09-03. This section used to end "Local main is now ahead of the
remote and has NOT been pushed." That was stale and was repeated to Kariim
before anyone checked it. `git rev-list --left-right --count origin/main...main`
returns `0 0` and `git branch -a --no-merged main` returns nothing: every
branch is merged and the remote is in sync.

---

## 1. Quick start

```powershell
# From the project folder, one time:
powershell -ExecutionPolicy Bypass -File setup.ps1
# then:
.\run.bat
```

`setup.ps1` creates the `.venv` (Python 3.12 via `uv`, or the `py` launcher as
fallback), installs `requirements.txt`, and downloads the two speech models into
`models/`. Sound cues and the desktop icon are generated on first launch.

Use it: hold or tap **Ctrl+Win**, speak, release. Text appears at your cursor.
- **Hold** Ctrl+Win = walkie-talkie (release to finish).
- **Tap** Ctrl+Win = hands-free; stops after ~1.5 s of silence, or tap again.
- **Ctrl+Win+Space** = continuous mode; mic stays open, text streams in until
  you press it again.
- **Ctrl+Win+Shift+Space** = pause or resume the same continuous session.
- **Esc twice** quickly = quit.

The desktop shortcut opens the **Hub**. Its navigation is General, Delivery
queue, History, Dictionary, Dictation, Accuracy, Audio & mic, Appearance,
Files & meetings, Statistics, Recovery, and Privacy - ordered by how often a
page is opened rather than by kind. The app also lives in the system
tray and can start with Windows when the Hub's autostart setting is enabled.

---

## 2. Why these technology choices (the hardware story)

The original target CPU had **no AVX2**. This constraint drove the stack even
though the current laptop has more headroom:

- **faster-whisper / CTranslate2** falls back to a generic SSE path without AVX2.
  Measured here: **~35 s to transcribe 4 s of audio** with `base`. Unusable.
- **Moonshine base int8 via sherpa-onnx (ONNX Runtime)** does the same clip in
  **~1–2.5 s**, with equal or better accuracy, a 58 MB model, and no AVX2
  requirement. This is the default engine. Whisper stays available as a config
  option for non-English dictation (it is slow on this box but correct).
- A **local LLM cleanup** step (Wispr's real magic) is not viable here — a
  0.5 B model would add 5–20 s per dictation competing for the same 2 cores. So
  cleanup is **rule-based** (`clean_text`, `Dictionary`) behind the same
  interface an LLM would use. On stronger hardware, swap `clean_text` for a
  local model call and nothing else changes. See RESEARCH.md §5.

Full research (Wispr feature/architecture teardown, open-source survey, the
community wishlist, and the hardware feasibility study with sources) is in
**RESEARCH.md**.

---

## 3. Architecture

### Responsiveness model (the important part)

Naïve record-then-transcribe made the app feel dead: you finish talking, then
wait 20–40 s while the whole clip is processed, and Moonshine loops/repeats on
long audio. The fix is **incremental transcription while you speak**:

```
mic (sounddevice, 0.1s blocks)
      │
      ▼
audio_callback ──► FFT → spectrum (6 octave bands, drives the waveform)
      │
      ├──► vad_queue ──► vad_worker (Silero VAD)
      │                     │  cuts speech into utterances at pauses
      │                     ▼
      │                  seg_queue ──► transcriber_worker (Moonshine)
      │                                   │ transcribes each utterance NOW
      │                                   ├─ continuous mode: inject immediately
      │                                   └─ hold/tap mode: collect in `partials`
      ▼
   chunks[] (raw fallback buffer if VAD finds nothing)
```

When you stop, only the final unspoken utterance still needs work, so the wait
after release is ~1–3 s instead of the whole recording. On startup we run one
throwaway `transcribe()` to pay Moonshine's ~2.5 s first-inference warm-up
before the user's first dictation.

### Threads

- **Main thread**: Tkinter overlay + Hub (Tkinter must own the main thread).
  Everything else talks to it through the `ui_events` queue.
- **sounddevice callback thread**: mic capture, spectrum FFT, feeds queues.
- **vad_worker thread**: Silero VAD segmentation + tap-mode auto-stop.
- **transcriber_worker thread**: runs the ASR engine on finished utterances.
- **pystray thread**: system tray icon (`run_detached`).
- **keyboard hooks**: global hotkeys (the `keyboard` library).
- **correction watcher threads**: bounded read-only checks of one standard Windows edit control after insertion.
- **IPC thread**: single-instance socket server (see §6).

`busy` (a Lock) serializes the finish/stop paths so a key-release and a
VAD-auto-stop can't both transcribe the same recording.

### Feature → code map

| Feature | Where |
|---|---|
| ASR engines (Moonshine default, Whisper fallback) | `MoonshineEngine`, `WhisperEngine`, `load_engine` |
| Rule cleanup, profiles, corrections, vocabulary | `flow_features.py`, `finish_text` |
| Personal dictionary (live-reload replacements) | `Dictionary`, `read_rules`, `write_rules` |
| Reviewed correction memory and bounded edit watching | `CorrectionStore`, `extract_correction_pairs`, `watch_inserted_correction` |
| History, corrected labels, recordings, recovery, delivery queue | `HistoryStore`, `RecoveryJournal`, `DeliveryQueue` |
| Incremental pipeline | `audio_callback`, `vad_worker`, `transcriber_worker` |
| Long-audio fallback split | `split_audio` |
| Hold / tap / continuous / pause logic | `on_key_down/up`, `toggle_continuous`, `toggle_pause` |
| Focus/typing guards and delivery | `protect_delivery`, `deliver_text` |
| Clipboard Shield, scoped undo/redo | `inject`, `undo_last_insertion`, `redo_last_insertion` |
| Floating pill: brand art, panel geometry, waveform styles | `flow_pill.py` |
| Floating pill size (four named sizes) | `flow.PILL_SIZES`, `PILL_SIZE` |
| Waveform overlay (state, animation, drag, fade) | `Overlay` |
| Hub pages and controls | `flow_hub.Hub` |
| Sidebar icon family | `flow_hub.Hub._nav_icon` |
| Hub layout scale (sidebar, padding, type, graph paper) | `flow_hub` module constants |
| Autostart + single instance + desktop/tray icons | `set_autostart`, `ipc_server/send`, `make_icon` |
| Settings persistence | `load_settings`, `save_settings`, `settings.json` |

---

## 4. Settings

Defaults live in the config block at the top of `flow.py`. `settings.json`
(written by the Hub settings pages) overrides them through `load_settings()`.
`TWEAKABLE` covers the six shortcuts, engine/injection, cleanup/profile,
microphone and cues, audio/history retention, correction approval mode, theme,
pill waveform style, idle rest behaviour, and startup Hub behavior.
The Hub marks changes that need a restart; use-time values apply immediately.

---

## 5. Design system

**Hub layout** is a block of module constants in `flow_hub.py` - `SIDEBAR_W`,
`PAGE_PAD`, `SECTION_GAP`, `ROW_PAD`, `TYPE_SCALE`, `GRID_STEP` - applied
through `_f()` for fonts and `_pad()` for spacing. They exist because the
layout workbench tunes exactly these, and sixty scattered font tuples is not
something to re-hunt each round. `TYPE_SCALE` multiplies every font size in the
Hub; nothing should build a font tuple by hand.

The sidebar has no "SETTINGS" divider any more. `NAV` is ordered by how often a
page is opened rather than by kind, which interleaves settings pages with
content pages and leaves no line to draw between them.

Section cards are rounded (`SECTION_RADIUS`), which a `tk.Frame` cannot do on
its own. `_section()` packs the content into a plain frame and `_card()` draws
the card beneath it on a canvas: paper fill, rounded outline, via
`_round_rect()` - a smoothed polygon with doubled corner points, since a Tk
canvas has no rounded-rectangle primitive. The card can be opaque because the
page behind it is the same flat paper; the graph rules are separate 1px
widgets stacked below the sections, so a square section was already covering
them. Only the border changes shape.

Palette is deliberate — no violet, no generic blue gradients, no vibe-coded
look. It is the "Aural Imbalance" reference artwork: warm ink on paper.

```
INK       #26231d   PAPER    #f8f5ee   HAIRLINE #e3dccb
VERMILION #c8371e   AMBER    #e8912a   TEAL     #1f7f93
```

**The pill** is a 125×18 bar built from the shipped brand art, not a redraw of
it. `flow_pill.build_pill_image()` rebuilds `assets/pill-light.png` /
`pill-dark.png` at bar size in three parts — the left cap with the F badge and
the right cap keep the art's own proportions, and the flat middle between them
is stretched from one clean column — so the caps stay circular and the bezel an
even thickness at any width. The art's *painted* waveform is flattened away
first, row by row, leaving the artwork's own paper and grid for the live
waveform to draw on. Alpha is 1-bit by the time it reaches the screen (a
layered window keyed on one colour), so the pill is composited onto the key
with a hard cut rather than blended into a magenta fringe. Missing art or a
missing Pillow falls back to `Overlay._draw_vector_pill()`.

Recording state lives on a ring around the F badge: the art owns the badge, so
recolouring a ring keeps the brand mark and still reads at a glance. The ring
is `VERMILION` while the microphone is open - recording or continuous - and
nothing else in the app uses that red, so it keeps meaning exactly that.

The badge's F is **holofoil** (`_holofoil`). The F and its diamond are the only
blue things inside the badge, so `blue - red` isolates them without touching the
bezel or the paper. Their shading is kept and only the hue is replaced, swept
diagonally so it reads as one sheet of foil catching the light rather than a
rainbow painted on, with saturation following the midtones so highlights stay
near white. It runs on the full-resolution art before the rebuild, so the
downscale averages the bands into a soft iridescence at bar size.
`HOLO_BLEND = 0` ships the plain chrome F.

The crystal on the F's shoulder is **obsidian** (`_obsidian`). It is masked by
shape (`GEM_POLY`), not by colour: the crystal's pale facets and the badge's
cream paper overlap in every channel, and only the outline tells them apart.
The polygon is drawn loose so it contains the crystal's soft edge, which means
it also clips a slice of the badge's bevel - the crystal is cool and the bevel
is warm, and that is what separates them. Volcanic glass is near-opaque, so
almost all of its detail is specular: the body is crushed to a hair above
black with a cool cast and the facets are relit from the crystal's own
highlights, which keeps the conchoidal fracture readable instead of leaving a
silhouette. It is excluded from the holofoil pass - foil and glass are
different materials.

Both effects run at art resolution, where the crystal is about 90px. At bar
size it is three pixels: a dark glint beside the F, which is all it can be. It
replaced the drawn microphone glyph, which had nowhere to sit once the art
arrived.

The waveform spans the paper — from where the F badge stops blocking it to the
paper's far edge — so it reads as one continuous trace rather than a short dash
floating in the middle. That end is round, and a Tk canvas has no clip path, so
`Panel.reach(x)` tapers the amplitude into the stadium instead of a hard cut:
the trace settles into the cap rather than being sliced by it. Every style
multiplies by it. Two constants that used to be one:

- `PANEL_BOX` is what the paper *measures* on the art, and `_flatten_panel`
  erases exactly that much — so it is not a styling knob.
- `WAVE_BAND` is how much of that paper the waveform may use, and is.

**Idle rest** (`IDLE_REST`): after `IDLE_FADE` seconds the pill shrinks to the
F rather than fading away — `rest_size()` picks the narrowest width that still
keeps both caps, and `Overlay._set_size()` rebuilds the pill at it. The resting
pill stays on screen and stays draggable; any state change or new phrase wakes
it back to full width. Set `IDLE_REST = "fade"` for the original behaviour.

**Waveform styles**: six, in `flow_pill.STYLES`, chosen in Appearance and saved
as `WAVE_STYLE`. All six read the same six octave bands (80 Hz–5 kHz,
`SPEC_BANDS`); they differ only in how they draw them.

| Style | Reads as |
|---|---|
| `curves` (default) | Six thin ink curves, one per octave — Flow State's signature |
| `bars` | Classic level equaliser, coloured left to right as a spectrum |
| `trace` | One ink line for the whole voice; the calmest |
| `ribbon` | Filled band swelling around the centre line |
| `dots` | Plotted point pairs mirrored about the centre |
| `pulse` | One breathing capsule, no travelling motion at all |

Each octave leaves the panel at its own point, so the bundle thins into the
cap instead of six curves piling onto one blunt end, and there are no endpoint
markers: when the trace ran out mid-panel a plotted square read as a
measurement, but against the rounded end it read as the trace being cut off.
Bars and dots taper away with `reach()` for the same reason.

Each style creates its canvas items once in `build()` and only moves
coordinates in `apply()` — rebuilding items every frame is what made an earlier
version choppy. ~33 fps via `after(30, ...)`. Styles that draw in a single
colour flip ink with the theme, or they vanish into the dark panel. Quiet high
octaves are boosted with a sqrt so the whole chord stays visible. The pill
rests after `IDLE_FADE` seconds and never steals keyboard focus
(WS_EX_NOACTIVATE).

Saving Appearance restyles the *live* pill through the overlay's own event
queue (`("appearance", {...})`), so style and theme apply without a restart.

**Brand art** (`assets/`): the shipped source art lives in `assets/` as the
committed brand source of truth — the diamond-topped chrome **F** wordmark, the
desktop app icon (graph-paper waveform on a dark rounded square), the tray
crystal, the light/dark pills, and the standalone waveform. Each was exported as
a JPEG with a baked-in transparency checkerboard; `assets/build_assets.py` keys
that out to real alpha and writes the clean transparent PNGs alongside the
sources. Three routes, because one does not fit all of them:

- **Luminance key** (tray crystal, F wordmark): drop the border-connected
  checker, which is low-saturation at two gray shades.
- **Chroma key** (waveform): its curves are the only saturated thing in frame,
  while the checker, the loops the curves enclose, and the soft white glow
  smeared over the checker are all gray. A luminance key used to bite chunks
  out of the strokes wherever one desaturated.
- **Shape mask** (desktop icon, both pills): their bodies share the checker's
  colour, so no key can find them. All three are masked to *measured* outer
  bounds (`MEASURED_BOUNDS`) rather than a detected box — each is drawn with a
  soft drop shadow that reads as subject, so a detected box runs larger than
  the art and the mask cuts through open background. That is exactly what
  shipped before: a band of bare checkerboard along the bottom of both pills,
  and down the left and bottom edges of the desktop icon. The dark pill is
  worse still — its checkerboard is vignetted and its two shades differ by
  about four luminance levels, below the noise floor of any keying or
  periodicity fit. Each box was measured off an averaged luminance profile
  across the middle of every edge, taking the hard step from background to
  body rather than the gradual shadow ramp before it.

**Icons**: `models/flow.ico` (desktop/Hub) and `models/flow-tray.ico` (tray) are
built at startup from `assets/flow-icon.png` and `assets/flow-tray.png` by
`build_brand_icons()`, rebuilt whenever the source PNG is newer than the `.ico`.
If the brand PNGs are missing, `make_icon()` still draws the original vector
icons as a fallback. The `.ico` files stay generated (gitignored) under
`models/`. Tray state tinting derives from the tray artwork as before.

**Hub header**: the F wordmark is shown at the left of the Hub header
(`flow_hub.Hub`), loaded from the pre-sized `assets/flow-wordmark-72.png`
(Tk's `PhotoImage` cannot scale). Absent art falls back to the text titles.

**Overlay pill** (`Overlay` + `flow_pill`): the pill *body* is now the shipped
`assets/pill-*.png` art, rebuilt at bar size; the waveform on top of it is
still live and voice-reactive, animated per frame. The art is never used as a
flat 125×18 bitmap — squashing a 2.7:1 stadium into a 7:1 bar, or letting its
painted curves sit under the live ones, is what kept it out of the overlay
before. Three-slicing plus a flattened panel solves both (see **The pill**).

---

## 6. Gotchas (hard-won — read before editing)

- **No `winsound.Beep` in the keyboard-hook path.** It blocks for its full
  duration and stalls the global hook, making every app stutter. We use async
  `winsound.PlaySound(...SND_ASYNC)` with soft generated sine chimes instead.
- **Wait for modifiers before pasting.** If the user still holds Ctrl/Win when
  transcription finishes, a synthetic Ctrl+V becomes Ctrl+Win+V and pastes
  nowhere. `inject()` polls `keyboard.is_pressed(...)` until the modifiers are
  released.
- **The overlay must not take focus.** Clicking/dragging a normal window steals
  focus from the target and the paste lands in the void. The pill sets
  WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW.
- **Long audio makes Moonshine loop.** Always segment (VAD, or `split_audio`
  as fallback) so no single chunk is longer than ~12–14 s.
- **DPI awareness matters.** `SetProcessDpiAwareness(2)` in `main()` — without
  it the overlay is placed at the wrong coordinates and renders blurry on
  scaled displays. Test screenshots also need it, or they grab the wrong region.
- **`pythonw.exe` from a uv venv is a stub** that re-spawns the real
  `python.exe`. Process/port checks must look at `python.exe`, not the stub.
- **`Fn` cannot be a hotkey.** Laptop firmware handles it; Windows never sees a
  keystroke. That's why the default is Ctrl+Win (same as Wispr on Windows).
- **Single instance** is enforced by binding TCP `127.0.0.1:47821`. A second
  launch (e.g. the desktop icon while it's already running) fails the bind and
  sends `"hub"` over that socket so the running copy opens its Hub instead of
  starting a duplicate.
- **Tkinter is single-threaded.** Never touch widgets off the main thread; push
  a string onto `ui_events` and let `Overlay._poll` handle it.

---

## 7. Testing approach

The formal suite is `test_flow_features.py`, `test_flow_hub.py`,
`test_flow_runtime.py`, `test_flow_pill.py`, `test_flow_platform.py`,
`test_flow_focus.py`, `test_shot.py`, `test_workbench.py` and
`test_installer.py`.

**The suite never opens a window on Kariim's screen.** Every test that builds a
real Tk window calls `test_quiet.demand_screen()` first, which skips unless the
machine is one nobody is sitting at: `FLOW_TESTS_MAY_USE_THE_SCREEN=1` in the
environment, or a Linux box pointed at Xvfb. On Windows a Tk window lands on
his desktop, in front of what he is doing, and can take his keyboard; he said
to stop it, and a guard is worth more than a promise to remember. So the plain
run below is 221 tests in ~28 seconds with 34 skipped, and those 34 run in full
on the throwaway Linux box, which is where the standing rule says they belong.

Run it from the repository root:

```powershell
.venv\Scripts\python.exe -m unittest -v
```

The suite drives pure features, runtime control paths, and native Tk pages.
Runtime/UI changes also need the focused real checks below:

- **Cleanup/dictionary**: call `clean_text` / `Dictionary.apply` on strings and
  assert exact output.
- **Engine + pipeline**: generate speech WAVs with Windows SAPI
  (`SpVoice`/`SpFileStream`, format type 22 = 22.05 kHz → resample to 16 k),
  feed them through `vad_worker`/`transcriber_worker` in a background thread at
  real-time pace, and assert the transcript plus the incremental timing.
- **Overlay/Hub**: launch with DPI awareness, drive states via `ui_events`, and
  `PIL.ImageGrab.grab(..., all_screens=True)` the pill/window to inspect it.
- **Injection**: `inject()` into a focused Tk `Text` widget and read it back.
- **Autostart/IPC/settings**: registry round-trip, socket handoff, JSON
  round-trip — all assertable without the GUI.

---

## 8. Roadmap (what's next)

The approved Hub roadmap, ten reliability differentiators, and Accuracy
Learning are shipped. Accuracy observations remain pending until explicit
approval. Candidate-engine comparison is the next evidence step, but it stays
blocked until History contains 12 corrected entries with saved audio.

Future ideas require a new decision rather than silent implementation:

1. **Same-machine competitor testing**, only if Kariim chooses desktop installs.

Packaging is no longer on this list: the installer is built and tested, see
§9. Local LLM cleanup and word-level streaming are now Phases 6-8 of the
approved plan in `PLAN.md`, which supersedes this section for what comes next.

---

## 9. File inventory

Committed:
- `flow.py` — capture, engines, overlay, delivery, tray, and runtime wiring.
- `flow_features.py` — text transforms and durable History/Recovery/Delivery stores.
- `flow_pill.py` — the floating pill's brand art and its six waveform styles,
  shared by the overlay and the Hub's Appearance preview.
- `flow_hub.py` — the full Hub UI.
- `flow_platform.py` — the platform layer: every call only one operating system
  can answer, behind one interface, so a second OS is a subclass and not an
  edit spread over thirty call sites. Holds `WindowsPlatform` and
  `LinuxX11Platform`; the Linux one names anything it is missing (python-xlib,
  XTEST, evdev and the `input` group, AT-SPI2, a sound player) in `missing`
  rather than half-working in silence.
- `test_quiet.py` — the guard that stops the suite opening a window on the
  screen Kariim is using. See §7.
- `test_flow_features.py`, `test_flow_hub.py`, `test_flow_runtime.py`,
  `test_flow_pill.py`, `test_flow_platform.py`, `test_flow_focus.py`,
  `test_shot.py`, `test_workbench.py`, `test_installer.py` — 226 tests.
- `benchmark_flow.py`, `native_delivery_benchmark.py` — repeatable performance probes.
- `tools/workbench/` — the layout workbench: a control panel that opens beside
  the real `flow_hub.Hub`, rebuilt as you move a slider, with **Apply to
  source** writing the values back into `flow.py`, `flow_hub.py` and
  `flow_pill.py`. See `tools/workbench/README.md`.
  STRUCK 2026-09-03. This entry used to describe a `sync_baseline.py` that
  stamps the workbench's baseline, listed as shipped since 2026-07-29. It has
  never existed in the repository. It is struck rather than built, because the
  problem it was drawn up for belonged to the workbench before this one: an
  HTML page you exported values out of, where an export could be older than
  the source and had no way to say so. That page (`flowstateworkbench.html`)
  was deleted on 2026-08-23. This workbench has no export. It reads its values
  off the live modules that drew the window and writes them straight back into
  `flow.py`, `flow_hub.py` and `flow_pill.py`; the only thing it puts on the
  clipboard is a list you can read. There is nothing that can go stale, so
  there is nothing to stamp.
- `tools/shot.py` — photographs the real Hub, the real Overlay and the badge
  in one command, so checking a visual is cheap. See its module docstring.
- `packaging/` — the installer. `install.py` is both the installer and its own
  uninstaller; `selftest.py` is `Flow State Check.exe`, a console program that
  proves a frozen bundle imports and can write without opening a window or
  taking the single-instance port. Two steps, in this order, from the repo
  root in PowerShell (no administrator rights needed):

  ```powershell
  .\.venv\Scripts\python.exe -m PyInstaller --noconfirm --distpath build/dist `
    --workpath build/work packaging/flow-state.spec
  .\.venv\Scripts\python.exe -m PyInstaller --noconfirm --distpath build/setup `
    --workpath build/work-setup packaging/installer.spec
  ```

  The second step zips the first step's folder and carries it inside a single
  `build/setup/Flow State Setup.exe`. It installs per user into
  `%LOCALAPPDATA%\Programs\Flow State`, appears in Apps & features, and never
  overwrites a `Flow State.lnk` that points somewhere else — the copy Kariim
  runs from this project folder, with his history beside it, is exactly that.
  `test_installer.py` proves that against a pretend home folder. Before
  building, provide the Moonshine base directory, `silero_vad.onnx` and
  `SILERO_LICENSE` under `models/`. The spec checks the eight required files,
  including both licenses. The frozen check loads both models. Keep the
  models and `build/` out of Git.
- `run.bat` — launches it in the venv.
- `run.vbs` — launches it without a console window.
- `setup.ps1` — creates the venv and downloads models.
- `requirements.txt` — Python deps.
- `assets/` — committed brand art: source JPEGs, clean transparent PNGs, and
  `build_assets.py` (regenerates the PNGs and the two `.ico` files).
- `dictionary.txt`, `vocabulary.txt` — tracked starter content; review personal
  entries before pushing.
- `README.md` — user guide. `RESEARCH.md` — the research. `PROGRESS.md` — working
  log. `HANDOFF.md` — this file.

Not committed (see `.gitignore`): `.venv/`, `models/*` (275 MB of models,
downloaded by setup + generated cues/icons), `history.txt`, `history.jsonl`,
`settings.json`, `overlay_pos.txt`, `data/`, `__pycache__/`, `.claude/`.
