# Flow State

Local voice dictation for Windows. Hold or tap **Ctrl+Win**, speak, and the
text appears in whatever window you're using. Everything runs on your PC;
nothing is sent to the internet.

## First-time setup

```powershell
powershell -ExecutionPolicy Bypass -File setup.ps1
```

This builds the Python environment and downloads the speech models. Do it
once. After that, use `run.bat` or the Desktop shortcut.

For a PC with no Python on it, there is an installer instead: a single
`Flow State Setup.exe` you double-click. It installs for one user, so it never
asks for administrator rights, it appears in Apps & features like any other
program, and it leaves an existing Flow State Desktop shortcut alone if that
shortcut runs a copy from somewhere else. The Windows build now includes
Moonshine and Silero so first launch can stay offline. See HANDOFF.md §9
for the required local files and build steps.

## Run It

Flow State can start with Windows when **Start with Windows** is enabled in the
Hub. The **Flow State** Desktop icon opens History, Recovery, Delivery queue,
Dictionary, Accuracy, shortcuts, dictation behavior, audio, appearance, privacy,
file transcription, and statistics.

1. Double-click `run.bat`, or open the Desktop shortcut.
2. Wait until Flow State says **Ready**.
3. Click into any app where you want text to appear.
4. Dictate either way:
   - **Hold Ctrl+Win**: speak, release to finish.
   - **Tap Ctrl+Win**: speak, then let silence stop it.
   - **Ctrl+Win+Space**: start or stop continuous dictation.
   - **Ctrl+Win+Shift+Space**: pause or resume that continuous session.
5. The slim floating pill shows recording/transcribing state as a coloured
   ring around its F badge, and draws your voice beside it. Drag it to move
   it; Flow State remembers the position. Pick one of six waveform styles,
   and one of three sizes (medium, large, extra large), under **Appearance**
   in the Hub. Saving changes the pill on screen straight away; no restart.
6. Use the tray icon near the clock to open the Hub, restart, or quit.

To quit, press **Esc** twice quickly, use the tray menu, or close the console
window if one is open.

## How To Know It Worked

After you stop speaking, the transcript appears in the active app. The same
dictation is saved locally under `data/`.

While you speak, completed segments are also written to `data/recovery/`.
Successful dictations remove that temporary journal; an interrupted session
leaves it intact for the Recovery Inbox.

Open **Recovery** in the Hub to copy an interrupted transcript, retry delivery
to the app behind the Hub, or permanently remove it. Retry keeps the recovery
copy unless the delivered text is also saved successfully in History.
If a retry is queued, use **Delivery queue** to finish it. The recovery
copy stays available, so retrying both copies can insert the text twice.
If transcription takes over two minutes after Stop, Flow keeps the session
open for late words. Reopen Recovery once processing finishes. If the
worker stays stuck, restart Flow to access the saved portion.
When a stopped recording has recoverable audio, the same page offers **Retry
transcription** and keeps the contained WAV until the new History item is safe.

Open **Delivery queue** when text could not be inserted. Each row keeps the
exact text and intended app. Retry is enabled only while Flow State can identify
that app; otherwise copy remains available and no other window receives the text.
Flow State also checks the foreground window again before every normal delivery;
switching apps while it transcribes holds the text here instead of misdirecting it.
Typing after recording stops also holds delivery, even if you stayed in the same
app, so your newer keyboard input is never overwritten by a late transcript.

## What It Does To Your Speech

- Removes filler words like "um", "uh", and "erm".
- Understands spoken punctuation: "comma", "period", "question mark",
  "new line", and "new paragraph".
- Keeps a 0.5-second pre-roll so your first word is less likely to be cut off.
- Can polish text into light local formats such as lists, email spacing, and
  app-aware writing profiles.

Turn on `VERBATIM` for exact transcripts with no cleanup.

## Dictionary And Vocabulary

Open `dictionary.txt` to add spoken replacements:

```text
kary => Karii
whisper flow => Wispr Flow
my email => kariimchiles@gmail.com
```

Left side = what you say. Right side = what Flow State types. Save the file;
changes apply on the next dictation.

Open `vocabulary.txt` to save product names, people, and acronyms whose
capitalization should be restored automatically.

## Accuracy And Learning

Open **Accuracy** to review correction pairs Flow State has noticed. Approved
pairs are applied on the next dictation; pending and rejected pairs never change
text. Whisper also receives approved replacement terms as recognition hints.
Moonshine does not support those hints, so it uses the same approved pairs after
recognition instead.

For apps that expose a standard Windows Edit or RichEdit field, Flow State
watches only the exact field and character range it just used. The watcher is
read-only, stops after 12 seconds or as soon as focus changes, and saves small
replacements for review. Unsupported apps are skipped without touching them.

Every History item also has a **Corrected label** field. Saving it preserves the
original and delivered transcript, adds any changed phrase to review, and gives
the Personal Accuracy Lab ground truth for later engine comparisons. Flow State
will not rank or download candidate engines until at least 12 corrected saved
audio recordings exist. Correction memory stays local in `data/corrections.json`. Privacy includes a
separate confirmed action to remove every learned correction without changing
History.

## Settings

Open the Flow State Hub from the Desktop icon or tray menu. The Options screen
lets you change:

- `HOTKEY` - hold/tap dictation shortcut.
- `CONTINUOUS_HOTKEY` - continuous dictation shortcut.
- `PAUSE_HOTKEY` - pause/resume shortcut for the same continuous session.
- `COMMAND_HOTKEY` - selected-text command mode. Select text, press the
  command shortcut, speak an instruction like "make this shorter", then press
  again to replace the selection. With no selection, say "undo" or "redo".
- `UNDO_HOTKEY` and `REDO_HOTKEY` - scoped controls for the latest untouched
  Flow State insertion in the same target window.
- `ENGINE` - `"moonshine"` for fast English or `"whisper"` for broader
  language support. Whisper requires a local model in `models/faster-whisper-base`
  or an existing faster-whisper cache. It is an optional offline choice.
- `INJECTION` - `"paste"` for speed or `"type"` for apps that block paste.
- `POLISH`, `VERBATIM`, and `PROFILE` - cleanup and writing behavior.
- `MICROPHONE`, `SOUND_CUES`, `SAVE_AUDIO`, `HISTORY_DAYS`, and `THEME`.
  With `SAVE_AUDIO` off, new recordings leave no WAV in History or Recovery.
  Recognized text is still saved. Existing files are unchanged.
- `CORRECTION_MODE` - review every detected edit, wait until a pair repeats
  twice before showing it for review, or use only corrections saved manually
  from History. Automatic observations are never approved without you.

The tray also offers scoped Undo and Redo for the latest Flow State insertion.
They are available only while the same target window is active and no later
typing has occurred; Redo restores the exact saved text without retranscribing.

History items with saved audio include Reprocess Lab. It compares Verbatim,
Light, Notes, Email, and Coding previews from the saved raw transcript and lets
you copy any result without altering the original entry.

Statistics includes a local Reliability view with exact stop-to-insert median
and p95 for newly timed deliveries, pending Delivery count, completed recovery
count, and hard-cap cutoff warnings. Older records without exact paste timing
are excluded from those delivery percentiles.

The **Files & meetings** page can transcribe local WAV files now. System-audio
capture is available when Windows exposes a Stereo Mix input device.

## If Something Goes Wrong

- **Text does not appear but Flow State shows it** - some apps block paste.
  Try `INJECTION = "type"` or test in Notepad.
- **No audio captured** - check the microphone or choose an input device in
  the Hub.
- **First word missing** - increase `PRE_ROLL`.

## Performance Check

The current suite contains 226 tests, including 27 native Tk page/button
tests, 25 platform-layer tests and 5 focus tests. Run it in one process before and after a code change:

```powershell
.venv\Scripts\python.exe -m unittest -v
```

The [offline speech and timing checks](wargames/release-repairs.md#speech-diagnosis-and-latency)
use synthetic input and temporary profiles. They cover detection,
recognition and Stop timing without a microphone or saved recordings.

Run the repeatable local benchmark after changing startup, text cleanup,
history, or the overlay:

```powershell
.venv\Scripts\python.exe benchmark_flow.py
```

Add `--engine` to include loading and warming the configured speech model. The
report uses median and p95 timings so one unusually cold run stays visible
without distorting the typical result.

To measure the same bounded final segment used by live dictation, repeat
`--audio` for representative saved recordings and cap each sample to the
3.5-second VAD window:

```powershell
.venv\Scripts\python.exe benchmark_flow.py --engine `
  --moonshine-dir models\sherpa-onnx-moonshine-base-en-int8 `
  --audio data\recordings\example.wav --audio-rounds 5 `
  --max-audio-seconds 3.5
```

Flow State opens its overlay and Hub before the model finishes warming. The Hub
shows `Starting...`; WAV transcription and audio retry remain guarded until the
status changes to `Ready`. A startup failure is shown in the overlay and Hub.

For a real Windows delivery measurement, the native probe opens a uniquely
named temporary Notepad document, inserts through Flow State's production paste
path, verifies the exact saved payload, and closes only that test window:

```powershell
.venv\Scripts\python.exe native_delivery_benchmark.py `
  --model-dir models\sherpa-onnx-moonshine-base-en-int8 `
  --audio data\recordings\example.wav --rounds 5
```

Paste delivery returns immediately after `Ctrl+V`. Clipboard Shield waits 1.2
seconds on a background worker before restoring the original value, and skips
that restore if a person or another app changed the clipboard. Rapid Flow pastes
share the same original value instead of restoring an older transcript.

The completed no-install comparison used Wispr and Superwhisper browser tools,
not their desktop apps. Those numbers are browser-only evidence and are not a
desktop-app speed ranking. Aqua was excluded because the browser control could
not reproduce its held-Space interaction fairly.

## Linux X11 preview

Flow State now has a tested Ubuntu 24.04 amd64 X11 preview. It is not Linux-wide
parity: Wayland remains a later phase, and single-key suppression is unavailable.
The normal Ctrl+Win chords use XInput2 first. Readable evdev devices and `input`
group permission are required only when XInput2 is unavailable.

The desktop needs an active compositor such as picom so the floating pill can
use real transparent corners. Flow refuses to show an opaque replacement when
no compositor is active. For the isolated test desktop, install Python 3.12 with
Tk, NumPy, Pillow and ImageTk, python-xlib, evdev, pyperclip, PyGObject, pyatspi,
Xvfb, Openbox, picom, xclip, GTK 3, D-Bus and the AT-SPI service. Then run:

```sh
dbus-run-session -- python3 tools/linux_test_session.py -v
```

The helper creates and closes its own virtual desktop and limits the suite to
five minutes. A pre-existing `DISPLAY` never permits desktop-driving tests.

Build the self-contained preview package on Ubuntu 24.04 amd64 from a prepared
Python 3.12 environment whose dependencies are already installed:

```sh
python3 packaging/build_linux.py \
  --vendor /path/to/venv/lib/python3.12/site-packages \
  --output build/flow-state-linux-amd64.deb
sudo apt install ./build/flow-state-linux-amd64.deb
```

Open **Flow State** from the applications menu or run `flow-state --hub`.
Installation and removal preserve the user's dictionary, settings, history and
recordings. The package bundles both speech models and performs no download when
installed.

On X11, complete a longer shortcut such as **Ctrl+Win+Alt** within half
a second of pressing **Ctrl+Win**. A quick release counts as a tap.
Holding for half a second starts dictation until release.

Paste is the default Unicode delivery path. Clipboard restoration protects text
only and skips restoration after a newer copy or an unknown change counter.
Linux delivery holds text while a modifier remains pressed. Direct typing
rejects newline, tab and control characters before sending input; multiline text
uses paste. It requires Caps Lock off and borrows a finite bank of unused
keycodes for missing characters. Layout changes or exhausted capacity stop
delivery. A mid-send failure can leave a partial prefix while the full item is
queued. Normal exit restores only mappings Flow still owns; an X-session reset
clears any mapping left by a crash.
## Reinstall From Scratch

Delete `.venv` and `models/`, then run `setup.ps1` again. For contributor
notes and architecture, see `HANDOFF.md`; for research, see `RESEARCH.md`.
