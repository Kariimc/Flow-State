# Flow State — the approved plan

Approved by Kariim on 2026-09-03. Nine phases. One fresh session per phase.
A phase is finished only when its proof is recorded here and the suite is green.
The next phase always starts in a new session.

## The decisions behind this plan

- **Linux: full parity on both display systems.** X11 gets a direct port. Wayland
  gets full parity through a per-desktop helper (GNOME shell extension, KWin
  script, wlroots protocols for Sway/Hyprland/river/Wayfire). Approved knowing
  it costs an extra phase.
- **The local brain: offline only, strictly fenced.** It wakes only when Kariim
  asks for it. Plain dictation never waits for it, never calls it, and its
  stop-to-insert numbers must not move. It runs on the Iris Xe through OpenVINO,
  not on the CPU, because this is an i5-1245U low-power chip.
- **Linux first, sequential.** No parallel writing agents. Almost every phase
  edits `flow.py` and `flow_hub.py`; two writers collide and the test suite is
  the only proof there is. Agents are read-only inside a phase: research, second
  opinion, verification. Firing fresh sessions and waiting for their reports is
  a banned road (ledger F-65).

## The machine this is built for

15.6 GB RAM, Intel i5-1245U (2P + 8E, 12 threads), Intel Iris Xe integrated
graphics, 10.9 GB free disk at plan time. Disk is the binding constraint: the
Parakeet model plus the brain is roughly 2 GB of the 10.9 GB remaining.

## Release gate (unchanged, applies to every phase)

A phase does not land if it raises stop-to-insert p95, loses captured speech,
overwrites newer user input, or weakens offline operation.

---

## Phase 0 — Land what is already unfinished

**Why first:** work is sitting uncommitted and unpushed. Leaving it there through
four Linux phases is a loose end waiting to trip a later session.

- Finish and commit the packaging work (`packaging/`, `test_installer.py`).
- Commit the DPI-aware `tools/shot.py` work and the doc updates.
- Settle the three open loose ends:
  - **E1** CORRECTED 2026-09-03. HANDOFF.md's note "local main is ahead of the
    remote and has NOT been pushed" is stale and was repeated here without being
    checked. Verified: `git rev-list --left-right --count origin/main...main`
    returns `0 0`, and `git branch -a --no-merged main` returns nothing, so all
    seven branches (local and remote) are already merged and the remote is in
    sync. What is genuinely unsaved is the working tree only: the packaging
    work, the DPI-aware shot tool, and the doc edits. Strike the stale line from
    HANDOFF.md as part of Phase 0.
  - **E2** SETTLED by Kariim on 2026-09-03, in his own words: "use my value and
    stop me shrinking the pill below my size." So: set `WAVE_PAD` back to 0.05,
    and floor the pill's size at his own 150 by 23 so it can never reach the
    height where 0.05 rounds to under a pixel of gap. The floor belongs in the
    Appearance size control and in `Overlay._set_size()`, and `test_flow_pill`
    must assert the floor rather than the old pad value. Do not add a minimum
    pixel gap as well; he did not ask for one, and it is offered separately.
  - **E3** `tools/workbench/sync_baseline.py` is documented as shipped and has
    never existed. Either build it or strike it from the docs.

**Proof to record:** full suite green (185 at plan time), the installer produces
a working double-click executable on a copy, `git status` clean, remote in sync.

### PROOF — Phase 0 done, 2026-09-03

**The suite: 196 tests, 0 failures.** `Ran 196 tests in 76.725s` then `OK`,
one process, `.venv\Scripts\python.exe -m unittest`. Up from 185 because this
phase added 4 installer tests and 6 pill-floor tests, and the working tree
already carried 1 more from the DPI shot work. Per module: features 31, hub 27,
runtime 82, pill 30, shot 4, workbench 18, installer 4. All seventeen Python,
test, benchmark, tool and packaging files compile.

**The installer: built from this source and run for real.** Two PyInstaller
steps, both exit 0, producing `build/setup/Flow State Setup.exe`, 131 MB. Run
on a copy - `USERPROFILE` and `LOCALAPPDATA` pointed at a throwaway folder, so
his own Desktop shortcut, install and history were never in reach:

- installed 1131 files, exit 0
- Desktop shortcut created, and it points at the installed `Flow State.exe`
- listed in Apps & features (checked in the registry before and after)
- the installed program checked itself: **15 checks, 0 failed** - frozen, art
  bundled, user folder writable and separate from the program folder, and every
  native wheel imports (numpy, sounddevice, keyboard, pyperclip, sherpa_onnx,
  pystray, PIL, faster_whisper), pill renders at every size
- uninstalled: listing gone, shortcuts gone, install folder gone once its own
  detached sweep-up finished (checked with a wait, not at the instant it exited)

**E1 settled.** The stale "ahead of the remote and has NOT been pushed" line is
struck from HANDOFF.md and replaced with what checking actually returns.

**E2 settled, his value.** `WAVE_PAD` is 0.05. `flow.PILL_FLOOR` is his own
150 by 23; the 125 by 18 "small" size is gone. The floor is enforced in
`Overlay._set_size` (the only door into a new bar size, and the rest state is
exempt because it is the badge alone, not a small bar) and in the Hub's
Appearance size control, which filters on the floor rather than trusting the
table. `test_flow_pill.PillFloorTests` asserts all of it - his value, the
floor, that no offered size is under it, that a whole pixel of daylight
survives at the floor, that `_set_size(125, 18)` comes back 150 by 23, and that
the resting badge is not inflated. No minimum pixel gap was added; he has not
asked for one.

CORRECTED the same day. This block first said "the trace starts clear of the
ring", on my own reading of the zoomed photograph. That was my eyes, which his
standing order does not accept, and it was also wrong. Gemini looked at the
same image and reported the opposite: "the waveform trace overlaps and draws
directly on top of the red ring... 0 zoomed pixels of gap". The floor and the
tests are sound; what they guard is not what is visible. See the open item in
PROGRESS.md dated 2026-09-03 (found at close).

**E3 struck, not built.** `sync_baseline.py` was drawn up for the workbench
before this one - an HTML page you exported values out of, where an export
could be older than the source with no way to say so. That page was deleted on
2026-08-23. The workbench that exists has no export: it reads its values off
the live modules that drew the window and writes them straight back into the
source. There is nothing that can go stale, so there is nothing to stamp.

**Updated 2026-09-28:** the first Windows launch happened. Focus is now proven
by `test_flow_focus.py` with a real second window. Still open: the light-desktop
transparency case, all six waveform styles, live restyling without restart,
and idle shrink/wake behaviour.

---

## Phase 1 — The platform layer

**Why:** every Linux phase depends on this and nothing else can start until it
is done.

- Move all Windows-specific calls behind one interface (26 sites in `flow.py`,
  2 in `flow_hub.py`). They cover: foreground window identity, window title and
  process path, text injection, global hotkeys, clipboard sequence number,
  layered/transparent overlay, `WS_EX_NOACTIVATE`, autostart registry, sound
  cues, DPI awareness, and the Edit/RichEdit reader the accuracy watcher uses.
- Windows behaviour must not change by one pixel or one millisecond.

**Proof to record:** full suite green on Windows, `benchmark_flow.py` and
`native_delivery_benchmark.py` within noise of their pre-refactor numbers, and a
real Notepad insertion verified by hand.

### PROOF - Phase 1 done, 2026-09-03

**The layer exists and nothing reaches around it.** `flow_platform.py` holds one
`Platform` interface of 24 calls, one `WindowsPlatform` carrying the moved code,
and one selector. `flow.py` and `flow_hub.py` no longer contain the words
`ctypes`, `windll`, `winsound`, `winreg`, `wintypes` or `keyboard` anywhere:
`grep -n "ctypes|windll|winsound|winreg|wintypes|keyboard\." flow.py flow_hub.py`
returns nothing. 26 sites moved out of `flow.py` and 2 out of `flow_hub.py`,
which is what this phase promised.

**The suite: 221 tests, 0 failures.** `Ran 221 tests in 159.614s` then `OK`, one
process, `.venv\Scripts\python.exe -m unittest`. Up from 196 because
`test_flow_platform.py` adds 25: that this machine selected the Windows
implementation, that `flow` and `flow_hub` share the one instance, that both
classes carry all 24 calls (the list is written out, so a new call site without
a base-class method fails here rather than inside a hotkey thread), that the
base class returns the safe "cannot" value for every one of them instead of
raising, that the app's own functions delegate, and eight tests that make real
Windows calls with no mocks. All nineteen Python, test, benchmark, tool and
packaging files compile.

**`benchmark_flow.py`, against the numbers recorded in PROGRESS.md:** import
median 551.2 ms / p95 578.0 (was 604.8 / 790.4), text finish median 0.3 ms / p95
0.7 (was 0.2 / 0.6), delivery-return median 0.0024 ms (was 0.0043), history text
median 1.1 ms (was 2.3), 10-second audio history median 3.4 ms (was 3.8). Every
line at or better than baseline.

**The real Notepad run: 16 insertions, every payload compared exactly.**
`native_delivery_benchmark.py`, 2 clips x 8 rounds, uniquely named temporary
document, insertion through the production path, only its own window closed.
Delivery median 50.9 ms and 53.2 ms per clip, p95 110.2 ms. The same command on
the pre-refactor tree, same machine, same clips, same minutes: delivery median
50.5 ms, p95 103.9 ms. Within noise.

**The 24.7 ms in PROGRESS.md was not reproduced, and the layer is not why.**
Both trees measure ~51 ms today, so the gap is this machine under load, not the
refactor. Measured separately with the OS call stubbed on both sides, 200,000
rounds x 7: the indirection costs 0.000034 ms per keystroke call. A 50 ms
delivery makes a handful of them.

**Found and left open, with a check:** `native_delivery_benchmark.py` is
intermittent - roughly half its runs abort with "Notepad saved different text"
at a random round, the file holding the previous round's payload or nothing.
Proven pre-existing, not caused by this phase: a `git worktree` at HEAD failed
the same way on its first round. It is the benchmark's own harness (its
`focus_window` and Notepad's Ctrl+S), not the delivery path, and every round
that completes verifies its payload exactly. The check: run the command above
twice; a run that completes prints JSON and a run that aborts names the round.
Not fixed because this phase's promise was the platform layer, and rewriting a
measuring tool's window handling is a different job.

---

## Phase 2 — Linux, X11, full build — IMPLEMENTATION COMMITTED, PROOF OPEN

**2026-09-17 recovery:** the branch implementation is committed. It
covers XInput2 hotkeys with an evdev fallback, ownership-safe clipboard delivery,
ARGB click-through overlay, PulseAudio cues, AT-SPI field safety, XDG startup,
real-editor delivery and the ten reliability paths. Current proof and measured
limits are recorded in `PROGRESS.md`.
- Foreground window identity and process path via python-xlib.
- Text injection via XTEST, both paste and type paths.
- Global hotkeys via evdev, with the input-group requirement handled by the
  installer rather than left to the user.
- Clipboard via the X selection, including the Clipboard Shield sequence guard.
- Autostart via an XDG desktop entry.
- Sound cues without `winsound`.
- The floating pill on an ARGB visual, click-through, never stealing focus.
- The accuracy watcher's field reader via AT-SPI2.

**Proof to record:** the suite green on Linux, all ten reliability features
exercised on a real desktop, and a delivery benchmark against a real editor.
Nothing runs on Kariim's machine until it has run on a throwaway box first.

### Phase 2 proof status — OPEN, 2026-09-28

Recorded evidence, now copied into the plan instead of left only in handoff
notes:

- native Ubuntu X11 suite: 40 tests in 10.498 seconds, `OK`;
- real GTK editor: 10 saved-audio rounds delivered exact text, median
  stop-to-insert 2006.5 ms and p95 3568.6 ms; and
- current Windows regression: 262 tests in 14.534 seconds, `OK (skipped=44)`.

Still missing before this phase counts as done:

- an item-by-item record showing all ten reliability features working on a real
  Linux desktop; and
- a dated receipt showing the work ran on a throwaway machine before anything
  ran on Kariim's machine.

Phase 3 must not start until both missing records exist and the completed proof
has independent review.

---

## Phase 3 — Linux, Wayland, full parity — NOT STARTED

Wayland blocks synthetic input and window identity by design. Full parity means
one helper per desktop:

- **GNOME:** a shell extension.
- **KDE:** a KWin script.
- **Sway / Hyprland / river / Wayfire:** the wlroots virtual-keyboard and
  virtual-pointer protocols directly.
- Global shortcuts through the XDG GlobalShortcuts portal where available.
- Clipboard through wl-clipboard.
- The pill through layer-shell.

**Proof to record:** Focus Lock and Typing Collision Guard demonstrated working
on GNOME Wayland and KDE Wayland, not assumed. Any desktop where parity is not
reached is named in the README with what exactly is missing.

---

## Phase 4 — Linux proof and packaging — NOT STARTED

The X11 preview branch contains an early `.deb` and real-editor measurements.
Those preview artifacts do not start or complete this phase. Phase 4 still
requires the plan's Linux-wide installer and final speed proof after Phase 3.

- A Linux delivery benchmark equivalent to the guarded Notepad probe: a uniquely
  named temporary document, insertion through the production path, exact payload
  verified, only its own window closed.
- A Linux installer that needs no Python knowledge.
- README and handoff updated with real Linux numbers, never claims.

**Proof to record:** median and p95 stop-to-insert on Linux, measured.

---

## Phase 5 — The speech engine — NOT STARTED, BLOCKED ON DATA

- Bring in Parakeet TDT 0.6B v3 int8 through the existing sherpa-onnx path.
- Measure it against Moonshine Base on Kariim's own corrected recordings, not on
  vendor claims. Accuracy and stop-to-insert, median and p95.
- **Known risk:** sherpa-onnx issue #2605 reports missing words with the int8 v3
  export. If it reproduces on his audio, Moonshine Base stays the default and
  that result is recorded here.
- If it wins, 25 European languages and auto-detection come with it.

**Proof to record:** the side-by-side numbers, and the decision either way.

Data gate: 12 corrected History entries with saved audio are required; 0
eligible entries exist (3 audio rows, none corrected).

---

## Phase 6 — The local brain — NOT STARTED

- A small model (roughly 1 GB) running through OpenVINO on the Iris Xe.
- Fenced: it wakes only on an explicit request. It is never in the plain
  dictation path, and the stop-to-insert percentiles must not move.
- Loads on demand, unloads when idle, so it does not hold 1 GB forever.

**Proof to record:** plain-dictation percentiles before and after, proving the
fence holds. Brain latency measured separately.

---

## Phase 7 — Real command mode and real context — NOT STARTED

- Replace the nine keyword rules in `transform_selected_text` with the brain.
  Anything Kariim can say, it can do. It must still refuse safely rather than
  mangle a selection.
- Replace the hardcoded process-name table in `choose_profile` with real context:
  the text before, after and inside the selection, plus the app.
- Everything stays offline.

**Proof to record:** a fixed set of spoken commands run end to end, each one
verified against the selection it was given.

---

## Phase 8 — Words while you speak — NOT STARTED

- Partial text in the pill as the sentence forms; final text still delivered
  once, through the same guarded path.
- Partials must never be delivered to the target window.

**Proof to record:** stop-to-insert unchanged, and the partial path proven
unable to reach the target window.

Not part of a completed phase: speaker separation has never been built, and
computer-audio recording still depends on Windows exposing Stereo Mix. C had
under 4 GiB free when checked on 2026-09-28; Phase 5 and Phase 6 need about 2
GB of models between them, so live free space must be rechecked before either
starts.

---

## How each session ends

1. The suite is run and its real result recorded, pass or fail.
2. The proof named in the phase is produced and written into this file and
   `PROGRESS.md`.
3. Anything found and not fixed is written down with a working check and the
   plain reason it is still open.
4. The session ends. The next phase starts fresh.
