"""Flow State - press a hotkey, speak, and the text appears in
whatever window you're using. Runs 100% locally.

Dictate with the same keys, three ways (defaults):
  * HOLD Ctrl+Win  - speak while holding, release to finish
  * TAP  Ctrl+Win  - recording stays on; stops after a pause or another tap
  * Ctrl+Win+Space - continuous mode: the mic stays open and text flows in
                     as you speak, until you press it again
Press Esc twice quickly to quit.
"""

import json
import math
import os
import queue
import re
import sys
import threading
import time
import tkinter as tk
from collections import deque
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, font as tkfont, messagebox

import numpy as np
import pyperclip

import flow_platform
from flow_platform import PLATFORM

from flow_features import (
    PROFILE_PRESETS,
    CorrectionStore,
    DeliveryQueue,
    HistoryStore,
    RecoveryJournal,
    apply_vocabulary,
    choose_profile,
    extract_correction_pairs,
    polish_text,
    read_wav,
    transform_selected_text,
)
import flow_pill
from flow_hub import Hub as ModernHub

# ---------------- settings you can change ----------------
HOTKEY = "ctrl+windows"           # dictation key or combo (hold OR tap)
CONTINUOUS_HOTKEY = "ctrl+windows+space"  # toggles open-mic continuous mode
PAUSE_HOTKEY = "ctrl+windows+shift+space"  # pauses/resumes continuous capture
COMMAND_HOTKEY = "ctrl+windows+alt"       # selected-text voice command toggle
UNDO_HOTKEY = "ctrl+windows+z"            # scoped undo for latest insertion
REDO_HOTKEY = "ctrl+windows+shift+z"      # scoped redo for latest insertion
ENGINE = "moonshine"    # "moonshine" (fast, English) or "whisper" (slower, any language)
WHISPER_SIZE = "base"   # only used when ENGINE = "whisper"
LANGUAGE = None         # only used with whisper: None = auto-detect, or e.g. "en"
INJECTION = "paste"     # "paste" (fast, recommended) or "type" (character by character)
VERBATIM = False        # True = exact transcript, no cleanup at all
PRE_ROLL = 0.5          # seconds of audio kept from BEFORE you press the key
HOLD_THRESHOLD = flow_platform.HOLD_THRESHOLD
AUTO_STOP = 1.5         # tap mode: seconds of silence that end the recording (0 = off)
MAX_RECORD = 45         # hard cap in seconds for hold/tap mode (continuous has none)
IDLE_FADE = 20          # seconds of idle before the pill rests
HISTORY_FILE = "history.txt"        # every transcript is appended here ("" to disable)
DICTIONARY_FILE = "dictionary.txt"  # your words & shortcuts, see the file itself
TYPE_DELAY = 0.005      # only used when INJECTION = "type"
POLISH = True           # local cleanup, self-correction, lists, and app profiles
PROFILE = "auto"        # auto, default, messages, email, notes, or coding
APP_PROFILES = {}       # optional {"process-name": "profile"} overrides
MICROPHONE = None       # None = system default, otherwise a sounddevice index
SOUND_CUES = True
SAVE_AUDIO = True       # retain WAV audio beside searchable history
HISTORY_DAYS = 30       # 0 = keep forever
THEME = "dark"          # light or dark Hub theme (also picks the pill art)
WAVE_STYLE = "curves"   # pill waveform: see flow_pill.STYLE_KEYS
PILL_SIZE = "medium"    # floating pill size: see PILL_SIZES
# Named sizes rather than free numbers. The waveform's clearance from the F
# badge is a fraction of the bar's height (`flow_pill.WAVE_PAD`), so a size
# picked at random can leave the trace drawing over the badge; these three are
# the ones the pill is drawn and tested at.
#
# There used to be a fourth, "small" at 125 by 18. It is gone on Kariim's word
# of 2026-09-03: "use my value and stop me shrinking the pill below my size."
# At that height his own 0.05 clearance rounds to under a pixel and the trace
# draws over the badge, so the pill floors at his size rather than the pad
# being held above his value. PILL_FLOOR is that floor. It is enforced in
# `Overlay._set_size`, which is the only door a hand-edited settings.json or a
# later caller can come through, as well as by this dict being the whole of
# what the Hub's Appearance size control offers.
PILL_SIZES = {
    "medium": (150, 23),
    "large": (175, 27),
    "extra large": (200, 31),
}
PILL_FLOOR = (150, 23)  # his own pill; nothing may set the bar smaller
IDLE_REST = "minimize"  # after IDLE_FADE: "minimize" to the F, or "fade" away
REST_SCALE = 1          # resting badge height, as a fraction of the bar's
OPEN_HUB = False        # show the Hub after startup
CORRECTION_MODE = "always_review"  # always_review, after_2_matches, or manual_only
# ----------------------------------------------------------

# settings.json (edited from the Hub's Options tab) overrides the defaults
def _app_dirs():
    """Where the code lives, and where this user's own files live.

    Run from the source folder these are the same folder, exactly as Flow
    State has always behaved - settings, history and models sit beside the
    code and nothing moves.

    Installed, the bundled models stay with the program. Settings, history,
    recordings and generated icons go in the user's writable data folder."""
    if sys.platform.startswith("linux") and (
        getattr(sys, "frozen", False) or os.environ.get("FLOW_STATE_INSTALLED") == "1"
    ):
        code = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
        base = os.environ.get("XDG_DATA_HOME", "")
        if not os.path.isabs(base):
            base = os.path.expanduser("~/.local/share")
        mine = os.path.join(base, "flow-state")
        os.makedirs(mine, mode=0o700, exist_ok=True)
        return code, mine
    if getattr(sys, "frozen", False):
        # `_MEIPASS` is where the packager actually puts the shipped files.
        # Not the folder holding the .exe: that holds the .exe and an
        # `_internal` folder, and the art is inside `_internal`.
        code = getattr(sys, "_MEIPASS", None) or os.path.dirname(
            os.path.abspath(sys.executable))
        mine = os.path.join(
            os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
            "Flow State")
        os.makedirs(mine, exist_ok=True)
        return code, mine
    here = os.path.dirname(os.path.abspath(__file__))
    return here, here


APP_DIR, BASE_DIR_ = _app_dirs()
SETTINGS_FILE = os.path.join(BASE_DIR_, "settings.json")
TWEAKABLE = [
    "HOTKEY", "CONTINUOUS_HOTKEY", "PAUSE_HOTKEY", "COMMAND_HOTKEY", "UNDO_HOTKEY",
    "REDO_HOTKEY", "ENGINE", "INJECTION",
    "VERBATIM", "AUTO_STOP", "MAX_RECORD", "IDLE_FADE", "POLISH", "PROFILE",
    "APP_PROFILES", "MICROPHONE", "SOUND_CUES", "SAVE_AUDIO", "HISTORY_DAYS",
    "THEME", "OPEN_HUB", "CORRECTION_MODE", "WAVE_STYLE", "IDLE_REST",
    "PILL_SIZE",
]


def _seed_user_files():
    """Put the starter word lists in the user's folder on a fresh install.

    `dictionary.txt` and `vocabulary.txt` ship with the program but the user
    edits them, so an installed copy cannot read them from Program Files.
    Copied once, never overwritten - an existing list is the user's."""
    if APP_DIR == BASE_DIR_:
        return                        # running from source: same folder
    import shutil
    for name in ("dictionary.txt", "vocabulary.txt"):
        target = os.path.join(BASE_DIR_, name)
        source = os.path.join(APP_DIR, name)
        if not os.path.exists(target) and os.path.exists(source):
            try:
                shutil.copyfile(source, target)
            except OSError:
                pass                  # a missing starter list is not fatal


_seed_user_files()


def load_settings() -> None:
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        globals().update({k: data[k] for k in TWEAKABLE if k in data})
    except (OSError, ValueError):
        pass


def save_settings(data: dict) -> None:
    current = {}
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            current = json.load(f)
    except (OSError, ValueError):
        pass
    current.update(data)
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(current, f, indent=2)
    # VERBATIM / INJECTION / AUTO_STOP / IDLE_FADE / MAX_RECORD are read at
    # use-time, so they apply immediately; HOTKEY and ENGINE need a restart
    globals().update({k: v for k, v in data.items() if k in TWEAKABLE})


load_settings()

SAMPLE_RATE = 16000
BLOCK = 1600  # 0.1 s of audio per callback
VAD_MAX_SPEECH = 3.5  # measured cap keeps final stop-to-text p95 under 450 ms

BASE_DIR = BASE_DIR_          # the user's own files; see `_app_dirs`
def _model_path(name):
    user = os.path.join(BASE_DIR, "models", name)
    bundled = os.path.join(APP_DIR, "models", name)
    return bundled if os.path.exists(bundled) else user


MOONSHINE_DIR = _model_path("sherpa-onnx-moonshine-base-en-int8")
VAD_MODEL = _model_path("silero_vad.onnx")
DATA_DIR = os.path.join(BASE_DIR, "data")
HISTORY = HistoryStore(DATA_DIR)
RECOVERY = RecoveryJournal(DATA_DIR)
DELIVERY = DeliveryQueue(DATA_DIR)
CORRECTIONS = CorrectionStore(DATA_DIR)


def active_window_info() -> dict:
    """Return stable identity for the foreground window."""
    hwnd = PLATFORM.active_window_handle()
    if not hwnd:
        return dict(flow_platform.EMPTY_WINDOW)
    return window_info(hwnd)


def _send_message_timeout(hwnd: int, message: int, wparam=0, lparam=0) -> int | None:
    return PLATFORM.send_message_timeout(hwnd, message, wparam, lparam)


def _edit_snapshot(window: int, control: int) -> dict | None:
    return PLATFORM.edit_snapshot(window, control)


def focused_edit_snapshot() -> dict | None:
    """Read the focused plain text field without changing it."""
    return PLATFORM.focused_edit_snapshot()

def watch_inserted_correction(
    inserted: str,
    target: dict,
    *,
    snapshot_reader=focused_edit_snapshot,
    sleep=time.sleep,
    timeout: float = 12.0,
    interval: float = 0.5,
) -> list[tuple[str, str]]:
    """Watch one inserted range briefly and queue only overlapping replacements."""
    sleep(0.08)
    baseline = snapshot_reader()
    if not baseline or baseline.get("window") != int(target.get("hwnd", 0) or 0):
        return []
    end = int(baseline.get("selection_end", 0))
    start = end - len(inserted)
    if start < 0 or baseline.get("text", "")[start:end] != inserted:
        return []
    deadline = time.monotonic() + max(0.0, timeout)
    source_id = "watch-%s" % time.time_ns()
    while time.monotonic() < deadline:
        sleep(interval)
        current = snapshot_reader()
        if (
            not current
            or current.get("window") != baseline.get("window")
            or current.get("control") != baseline.get("control")
        ):
            return []
        if current.get("text") == baseline.get("text"):
            continue
        pairs = extract_correction_pairs(
            baseline.get("text", ""),
            current.get("text", ""),
            start,
            end,
        )
        observed = []
        for spoken, replacement in pairs:
            item = CORRECTIONS.observe(
                spoken,
                replacement,
                source_id=source_id,
            )
            if item is not None:
                observed.append(item)
        visible = CORRECTION_MODE == "always_review" or any(
            int(item.get("matches", 0)) >= 2
            for item in observed
        )
        if pairs and visible:
            ui_events.put(("accuracy_changed", "Correction ready in Accuracy"))
        return pairs
    return []


def _correction_watch_worker(inserted: str, target: dict) -> None:
    try:
        watch_inserted_correction(inserted, target)
    except (OSError, ValueError) as exc:
        print("Correction watch save failed: %s" % exc)
        ui_events.put(("notice", "Correction was detected but could not be saved"))

def start_correction_watch(inserted: str, target: dict) -> None:
    if CORRECTION_MODE == "manual_only" or not inserted or not target.get("hwnd"):
        return
    threading.Thread(
        target=_correction_watch_worker,
        args=(inserted, target),
        daemon=True,
    ).start()


def active_process_name() -> str:
    return active_window_info()["process"]


def window_info(hwnd: int) -> dict:
    return PLATFORM.window_info(hwnd)


def delivery_target_matches(target: dict, current: dict) -> bool:
    saved_process = str((target or {}).get("process", "")).casefold()
    current_process = str((current or {}).get("process", "")).casefold()
    if not saved_process or saved_process != current_process:
        return False
    saved_title = str((target or {}).get("title", "")).strip().casefold()
    current_title = str((current or {}).get("title", "")).strip().casefold()
    return (
        not saved_title
        or saved_title == current_title
        or saved_title in current_title
        or (current_title and current_title in saved_title)
    )


def find_delivery_target(target: dict) -> int:
    process = str((target or {}).get("process", "")).casefold()
    title = str((target or {}).get("title", "")).casefold()
    if not process:
        return 0

    stored = int((target or {}).get("hwnd", 0) or 0)
    if stored and PLATFORM.is_window(stored):
        current = window_info(stored)
        if delivery_target_matches(target, current):
            return stored

    matches = []
    for hwnd in PLATFORM.visible_window_handles():
        try:
            current = window_info(int(hwnd))
            if not delivery_target_matches(target, current):
                continue
            current_title = current["title"].casefold()
            score = 2 if title and current_title == title else 1
            matches.append((score, int(hwnd)))
        except Exception:
            pass
    return max(matches, default=(0, 0))[1]


def focus_delivery_target(target: dict) -> bool:
    hwnd = find_delivery_target(target)
    if not hwnd:
        return False
    return PLATFORM.focus_window(hwnd)


def retry_queued_delivery(record: dict) -> bool:
    if not focus_delivery_target(record.get("target", {})):
        return False
    inject(record.get("text", ""), trailing_space=False)
    remember_insertion(
        record.get("text", ""), active_window_info(), trailing_space=False
    )
    try:
        log_history(
            record.get("text", ""),
            original=record.get("text", ""),
            profile=record.get("profile", "default"),
            source="recovery" if record.get("source") == "recovery" else "delivery-retry",
        )
    except (OSError, ValueError) as exc:
        print("History save failed after queued delivery: %s" % exc)
        ui_events.put(("notice", "Text delivered; history save failed"))
    return True


def current_profile() -> str:
    if PROFILE in PROFILE_PRESETS:
        return PROFILE
    return choose_profile(active_process_name(), APP_PROFILES)


def _label(combo: str) -> str:
    names = {"windows": "Win", "ctrl": "Ctrl", "alt": "Alt",
             "shift": "Shift", "space": "Space"}
    return "+".join(names.get(p.strip(), p.strip().upper())
                    for p in combo.split("+"))


HOTKEY_LABEL = _label(HOTKEY)
CONTINUOUS_LABEL = _label(CONTINUOUS_HOTKEY)
PAUSE_LABEL = _label(PAUSE_HOTKEY)
COMMAND_LABEL = _label(COMMAND_HOTKEY)
UNDO_LABEL = _label(UNDO_HOTKEY)
REDO_LABEL = _label(REDO_HOTKEY)

ui_events = queue.Queue()   # thread-safe channel to the overlay (main thread)
_pre_blocks = max(1, int(PRE_ROLL * SAMPLE_RATE / BLOCK))
_hold_blocks = math.ceil(HOLD_THRESHOLD * SAMPLE_RATE / BLOCK) if PLATFORM.name == "linux-x11" else 0
preroll = deque(maxlen=_pre_blocks + _hold_blocks)
chunks = []
recording = False
continuous_mode = False
continuous_paused = False
continuous_final_text = []
continuous_original_text = []
continuous_audio = []
continuous_profile = "default"
continuous_active_elapsed = 0.0
continuous_resumed_at = 0.0
command_mode = False
command_selection = ""
key_is_down = False
press_time = 0.0
busy = threading.Lock()
# Order accepted blocks with start, stop and pause. Never wait for a worker
# or update the meter while holding this lock.
capture_lock = threading.Lock()
ACTIVE_ENGINE = None
AUDIO_STREAM = None
runtime_ready = False
runtime_error = ""
sd = None
_audio_load_error = None
recovery_session = None
recovery_failed = False
pending_flush = None
delivery_target = {}
keyboard_generation = 0
delivery_keyboard_generation = 0
last_insertion = None
last_insertion_lock = threading.Lock()
synthetic_keyboard = False
synthetic_keyboard_lock = threading.Lock()
_clipboard_restore_lock = threading.Lock()
_clipboard_restore_original = None
_clipboard_restore_token = 0
_clipboard_last_sequence = None


def report_runtime_error(area: str, exc: Exception) -> None:
    """Surface a background failure without letting its worker disappear."""
    detail = str(exc) or type(exc).__name__
    print("%s failed: %s" % (area, detail))
    ui_events.put(("notice", "%s failed; your recovery copy was kept" % area))


def begin_recovery(profile: str, source: str) -> None:
    global recovery_session, recovery_failed
    recovery_session = None
    recovery_failed = False
    try:
        recovery_session = RECOVERY.begin(profile=profile, source=source)
    except (OSError, ValueError) as exc:
        print("Recovery journal could not start: %s" % exc)
        ui_events.put(("notice", "Dictation works; crash recovery unavailable"))


def journal_partial(text: str) -> None:
    global recovery_failed
    if not recovery_session or not text:
        return
    try:
        if not RECOVERY.append(recovery_session, text):
            recovery_failed = True
    except (OSError, ValueError) as exc:
        recovery_failed = True
        print("Recovery journal write failed: %s" % exc)
        ui_events.put(("notice", "Dictation works; recovery write failed"))


def journal_audio(audio: np.ndarray) -> str:
    global recovery_failed
    if not SAVE_AUDIO or not recovery_session or not len(audio):
        return ""
    try:
        path = RECOVERY.attach_audio(recovery_session, audio, SAMPLE_RATE)
        if not path:
            recovery_failed = True
        return path
    except (OSError, ValueError) as exc:
        recovery_failed = True
        print("Recovery audio write failed: %s" % exc)
        ui_events.put(("notice", "Dictation works; recovery audio failed"))
        return ""


def finish_recovery(success: bool) -> None:
    global recovery_session
    session_id = recovery_session
    recovery_session = None
    if not success or not session_id:
        return
    try:
        RECOVERY.complete(session_id)
    except OSError as exc:
        print("Recovery journal cleanup failed: %s" % exc)


def load_audio_backend():
    """Load PortAudio only when startup actually needs microphone access."""
    global sd, _audio_load_error
    if sd is not None:
        return sd
    try:
        import sounddevice as backend
    except Exception as exc:
        _audio_load_error = exc
        return None
    sd = backend
    _audio_load_error = None
    return sd


# ---------------------------------------------------------------- engines

class MoonshineEngine:
    """Moonshine base int8 via sherpa-onnx - ~14x faster than Whisper on
    CPUs without AVX2, English only."""

    name = "Moonshine base (English)"

    def __init__(self):
        import sherpa_onnx

        p = MOONSHINE_DIR
        self.rec = sherpa_onnx.OfflineRecognizer.from_moonshine(
            preprocessor=os.path.join(p, "preprocess.onnx"),
            encoder=os.path.join(p, "encode.int8.onnx"),
            uncached_decoder=os.path.join(p, "uncached_decode.int8.onnx"),
            cached_decoder=os.path.join(p, "cached_decode.int8.onnx"),
            tokens=os.path.join(p, "tokens.txt"),
            num_threads=4,
        )

    def transcribe(self, audio: np.ndarray) -> str:
        s = self.rec.create_stream()
        s.accept_waveform(SAMPLE_RATE, audio)
        self.rec.decode_stream(s)
        return s.result.text.strip()


class WhisperEngine:
    name = "Whisper %s (multilingual)" % WHISPER_SIZE

    def __init__(self):
        from faster_whisper import WhisperModel

        local = _model_path("faster-whisper-" + WHISPER_SIZE)
        try:
            self.model = WhisperModel(
                local if os.path.isdir(local) else WHISPER_SIZE,
                device="cpu", compute_type="int8", local_files_only=True,
            )
        except (OSError, ValueError, RuntimeError) as exc:
            raise RuntimeError(
                "Whisper could not load offline. Choose Moonshine in Dictation "
                "and restart, or provide the local Whisper model."
            ) from exc

    def transcribe(self, audio: np.ndarray) -> str:
        options = {
            "language": LANGUAGE,
            "vad_filter": True,
            "beam_size": 1,
        }
        hotwords = CORRECTIONS.hotwords()
        if hotwords:
            options["hotwords"] = hotwords
        segments, _ = self.model.transcribe(audio, **options)
        return " ".join(seg.text.strip() for seg in segments).strip()


def load_engine():
    if ENGINE == "moonshine":
        if not os.path.isdir(MOONSHINE_DIR):
            raise RuntimeError("Moonshine is missing. Restore the offline model files.")
        if not os.path.isfile(VAD_MODEL):
            raise RuntimeError("Silero voice detection is missing. Restore the offline model files.")
        return MoonshineEngine()
    return WhisperEngine()


# ---------------------------------------------------------------- cleanup

FILLERS = re.compile(r"\s*\b(?:um+|uh+|uhm+|erm+|mm-hmm|hmm+)\b[,.]?", re.I)

SPOKEN_PUNCT = [
    (r"new paragraph", "\n\n"),
    (r"new line", "\n"),
    (r"full stop", "."),
    (r"period", "."),
    (r"comma", ","),
    (r"question mark", "?"),
    (r"exclamation (?:mark|point)", "!"),
    (r"semicolon", ";"),
    (r"colon", ":"),
]


def clean_text_mode(text: str, verbatim: bool = False) -> str:
    if verbatim:
        return text
    text = FILLERS.sub("", text)
    for phrase, sym in SPOKEN_PUNCT:
        text = re.sub(r"[,.]?\s*\b%s\b[,.]?" % phrase, sym, text, flags=re.I)
    text = re.sub(r" *\n *", "\n", text)            # no stray spaces around newlines
    text = re.sub(r"\s+([,.;:?!])", r"\1", text)   # no space before punctuation
    text = re.sub(r"[ \t]{2,}", " ", text)          # collapse double spaces
    text = re.sub(r"([,.;:?!])(?=\w)", r"\1 ", text)  # space after punctuation
    return text.strip()


def clean_text(text: str) -> str:
    return clean_text_mode(text, VERBATIM)


def finish_text_mode(
    raw: str,
    profile: str,
    *,
    verbatim: bool = False,
    polish: bool = True,
) -> str:
    text = DICT.apply(clean_text_mode(raw, verbatim))
    text = CORRECTIONS.apply(text)
    text = apply_vocabulary(text, os.path.join(BASE_DIR, "vocabulary.txt"))
    if polish and not verbatim:
        text = polish_text(text, profile)
    return text


def finish_text(raw: str, profile: str | None = None) -> str:
    return finish_text_mode(
        raw,
        profile or current_profile(),
        verbatim=VERBATIM,
        polish=POLISH,
    )


def reprocess_previews(raw: str) -> dict[str, str]:
    """Build independent local style previews without changing saved history."""
    return {
        "Verbatim": finish_text_mode(raw, "default", verbatim=True, polish=False),
        "Light": finish_text_mode(raw, "default", polish=False),
        "Notes": finish_text_mode(raw, "notes"),
        "Email": finish_text_mode(raw, "email"),
        "Coding": finish_text_mode(raw, "coding"),
    }


# ---------------------------------------------------------------- dictionary

class Dictionary:
    """User-editable replacements from dictionary.txt: one `spoken => typed`
    rule per line. Fixes names/jargon the model mishears and expands
    shortcuts. Reloads automatically when the file is saved, and applies
    even in VERBATIM mode (it corrects recognition, not style)."""

    def __init__(self, path: str):
        self.path = path
        self.mtime = None
        self.rules = []

    def _reload_if_changed(self) -> None:
        try:
            mtime = os.path.getmtime(self.path)
        except OSError:
            self.rules = []
            return
        if mtime == self.mtime:
            return
        self.mtime = mtime
        entries = read_rules(self.path)
        # longest triggers first so "wispr flow" wins over "wispr"
        entries.sort(key=lambda e: len(e[0]), reverse=True)
        self.rules = [
            (re.compile(r"\b%s\b" % re.escape(spoken), re.I), typed)
            for spoken, typed in entries
        ]

    def apply(self, text: str) -> str:
        self._reload_if_changed()
        for pattern, typed in self.rules:
            text = pattern.sub(lambda _m: typed, text)
        return text


def read_rules(path: str) -> list:
    entries = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=>" not in line:
                    continue
                spoken, typed = (part.strip() for part in line.split("=>", 1))
                if spoken and typed:
                    entries.append((spoken, typed))
    except OSError:
        pass
    return entries


DICT_HEADER = """# Your personal dictionary. One rule per line:
#
#     what you say  =>  what gets typed
#
# Lines starting with # are ignored. Save the file (or use the Hub window)
# and the app picks up changes on your next dictation.
"""


def write_rules(path: str, rules: list) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(DICT_HEADER + "\n")
        for spoken, typed in rules:
            f.write("%s => %s\n" % (spoken, typed))


DICT = Dictionary(os.path.join(BASE_DIR, DICTIONARY_FILE))


# ------------------------------------------------- autostart & one instance

APP_NAME = "FlowState"
IPC_PORT = 47821


def autostart_cmd() -> str:
    if sys.platform.startswith("linux"):
        import posixpath
        # Desktop Entry Exec quoting is not shell quoting. Percent introduces
        # a field code, so literal percent signs must also be escaped.
        def quote(value):
            value = str(value).replace("%", "%%")
            for character in ("\\", '"', "`", "$"):
                value = value.replace(character, "\\" + character)
            value = value.replace("\\", "\\\\")
            return '"' + value + '"'
        args = [sys.executable]
        if not getattr(sys, "frozen", False):
            args.append(posixpath.join(APP_DIR, "flow.py"))
            if os.environ.get("FLOW_STATE_INSTALLED") == "1":
                args = ["/usr/bin/env", "FLOW_STATE_INSTALLED=1",
                        "PYTHONPATH=" + posixpath.join(APP_DIR, "vendor"), *args]
        return " ".join(quote(arg) for arg in args)
    pyw = os.path.join(BASE_DIR, ".venv", "Scripts", "pythonw.exe")
    return '"%s" "%s"' % (pyw, os.path.join(BASE_DIR, "flow.py"))


def get_autostart() -> bool:
    return PLATFORM.get_autostart(APP_NAME)


def set_autostart(on: bool) -> None:
    PLATFORM.set_autostart(APP_NAME, on, autostart_cmd())


def ipc_server() -> bool:
    """Claim the single-instance socket. Returns False if another copy of
    the app already owns it. The desktop icon uses this channel to tell the
    running app 'open your Hub' instead of starting a duplicate."""
    import socket

    srv = socket.socket()
    try:
        srv.bind(("127.0.0.1", IPC_PORT))
        srv.listen(2)
    except OSError:
        return False

    def loop():
        while True:
            try:
                conn, _ = srv.accept()
                msg = conn.recv(64).decode("utf-8", "ignore").strip()
                conn.close()
                if msg in ("hub", "quit"):
                    ui_events.put(msg)
            except OSError:
                return

    threading.Thread(target=loop, daemon=True).start()
    return True


def ipc_send(msg: str) -> bool:
    import socket

    try:
        s = socket.create_connection(("127.0.0.1", IPC_PORT), timeout=1.5)
        s.sendall(msg.encode())
        s.close()
        return True
    except OSError:
        return False


ICON_FILE = os.path.join(BASE_DIR, "models", "flow.ico")
TRAY_ICON_FILE = os.path.join(BASE_DIR, "models", "flow-tray.ico")

# Shipped brand art (committed). The .ico files above are built from these at
# startup; make_icon() below is the drawn fallback when the art is absent.
ASSETS_DIR = os.path.join(APP_DIR, "assets")   # shipped art, never written
ICON_SOURCE = os.path.join(ASSETS_DIR, "flow-icon.png")
TRAY_SOURCE = os.path.join(ASSETS_DIR, "flow-tray.png")


def _icon_font(size: int):
    from PIL import ImageFont

    for path in (
        r"C:\Windows\Fonts\georgiab.ttf",
        r"C:\Windows\Fonts\georgia.ttf",
    ):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default()


def make_icon() -> None:
    """Draw the desktop and tray icons."""
    from PIL import Image, ImageDraw, ImageFilter

    scale = 4
    size = 256

    def downsample(image):
        return image.resize((size, size), Image.Resampling.LANCZOS)

    def rounded_mask(box_size, radius):
        mask = Image.new("L", box_size, 0)
        md = ImageDraw.Draw(mask)
        md.rounded_rectangle((0, 0, box_size[0] - 1, box_size[1] - 1),
                             radius=radius, fill=255)
        return mask

    big = Image.new("RGBA", (size * scale, size * scale), (0, 0, 0, 0))
    bd = ImageDraw.Draw(big)
    box = tuple(v * scale for v in (12, 12, 244, 244))
    shadow = Image.new("RGBA", big.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle(box, radius=54 * scale, fill=(28, 25, 20, 90))
    shadow = shadow.filter(ImageFilter.GaussianBlur(5 * scale))
    big.alpha_composite(shadow, (0, 5 * scale))
    bd.rounded_rectangle(box, radius=54 * scale, fill="#f8f5ee",
                         outline="#26231d", width=8 * scale)
    for gx in range(48, 230, 26):
        width = 4 if gx % 52 == 0 else 2
        bd.line((gx * scale, 42 * scale, gx * scale, 214 * scale),
                fill="#ded6c6", width=width * scale)
    for gy in range(58, 208, 26):
        bd.line((34 * scale, gy * scale, 222 * scale, gy * scale),
                fill="#eee5d6", width=1 * scale)
    bd.line((30 * scale, 128 * scale, 226 * scale, 128 * scale),
            fill="#d3cabb", width=3 * scale)
    for color, cycles, amp, width, phase in (
        ("#1f7f93", 3.0, 26, 8, 1.2),
        ("#e8912a", 2.0, 40, 10, 2.6),
        ("#4a4a73", 1.2, 54, 12, 0.0),
    ):
        pts = []
        for i in range(0, 101, 2):
            x = 34 + (224 - 34) * i / 100
            y = 132 + amp * math.sin(2 * math.pi * cycles * i / 100 + phase)
            pts.append((x * scale, y * scale))
        bd.line(pts, fill=color, width=width * scale, joint="curve")
    font = _icon_font(116 * scale)
    bd.text((29 * scale, 18 * scale), "F", fill=(38, 35, 29, 80), font=font)
    bd.text((25 * scale, 14 * scale), "F", fill="#4a4a73", font=font)
    img = downsample(big)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((12, 12, 244, 244), radius=54, outline="#fdfbf6", width=2)
    try:
        img.save(ICON_FILE, sizes=[(256, 256), (64, 64), (48, 48),
                                   (32, 32), (16, 16)])
    except OSError:
        pass

    tray_big = Image.new("RGBA", (size * scale, size * scale), (0, 0, 0, 0))
    td = ImageDraw.Draw(tray_big)
    mic = "#8f8a80"
    dark = "#6f695e"
    light = "#b9b3a8"
    mic_shadow = Image.new("RGBA", tray_big.size, (0, 0, 0, 0))
    msd = ImageDraw.Draw(mic_shadow)
    msd.rounded_rectangle(tuple(v * scale for v in (84, 20, 172, 152)),
                          radius=42 * scale, fill=(0, 0, 0, 90))
    msd.arc(tuple(v * scale for v in (47, 83, 209, 195)), 0, 180,
            fill=(0, 0, 0, 90), width=23 * scale)
    msd.line(tuple(v * scale for v in (128, 193, 128, 226)),
             fill=(0, 0, 0, 90), width=23 * scale)
    msd.line(tuple(v * scale for v in (78, 226, 178, 226)),
             fill=(0, 0, 0, 90), width=23 * scale)
    mic_shadow = mic_shadow.filter(ImageFilter.GaussianBlur(3 * scale))
    tray_big.alpha_composite(mic_shadow, (0, 4 * scale))
    td.rounded_rectangle(tuple(v * scale for v in (84, 20, 172, 152)),
                         radius=42 * scale, fill=mic)
    td.line(tuple(v * scale for v in (108, 31, 108, 139)),
            fill=light, width=5 * scale)
    td.line(tuple(v * scale for v in (164, 43, 164, 132)),
            fill=dark, width=5 * scale)
    td.arc(tuple(v * scale for v in (47, 83, 209, 195)), 0, 180,
           fill=mic, width=23 * scale)
    td.arc(tuple(v * scale for v in (54, 91, 202, 187)), 0, 180,
           fill=light, width=5 * scale)
    td.line(tuple(v * scale for v in (128, 193, 128, 226)),
            fill=mic, width=23 * scale)
    td.line(tuple(v * scale for v in (78, 226, 178, 226)),
            fill=mic, width=23 * scale)
    small_font = _icon_font(70 * scale)
    td.text((109 * scale, 49 * scale), "F", fill=(38, 35, 29, 80),
            font=small_font)
    td.text((105 * scale, 45 * scale), "F", fill="#4a4a73", font=small_font)
    tray = downsample(tray_big)
    try:
        tray.save(TRAY_ICON_FILE, sizes=[(256, 256), (64, 64), (48, 48),
                                         (32, 32), (16, 16)])
    except OSError:
        pass


# ---------------------------------------------------------------- sounds

def _make_cue(path: str, freqs, dur: float = 0.14, vol: float = 0.16) -> None:
    """Write a soft sine chime (gentle fade in/out) - far kinder on the ears
    than a system beep's harsh square wave."""
    import wave as wavemod

    sr = 44100
    n = int(sr * dur)
    t = np.arange(n) / sr
    tone = sum(np.sin(2 * np.pi * f * t) for f in freqs) / len(freqs)
    fade = min(n // 6, int(sr * 0.02))
    env = np.ones(n)
    env[:fade] = np.linspace(0, 1, fade)
    env[-fade:] = np.linspace(1, 0, fade)
    pcm = (tone * env * vol * 32767).astype(np.int16)
    with wavemod.open(path, "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


CUE_START = os.path.join(BASE_DIR, "models", "cue_start.wav")
CUE_STOP = os.path.join(BASE_DIR, "models", "cue_stop.wav")


def make_cues() -> None:
    try:
        if not os.path.exists(CUE_START):
            _make_cue(CUE_START, (523.25, 783.99))   # soft C5+G5
        if not os.path.exists(CUE_STOP):
            _make_cue(CUE_STOP, (392.0, 523.25))     # soft G4+C5
    except OSError:
        pass


def build_brand_icons() -> bool:
    """Build models/flow.ico and models/flow-tray.ico from the shipped brand
    PNGs in assets/. Returns False when the art is missing or PIL fails, so the
    caller can fall back to the drawn icons."""
    from PIL import Image

    plans = (
        (ICON_SOURCE, ICON_FILE,
         [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)]),
        (TRAY_SOURCE, TRAY_ICON_FILE,
         [(256, 256), (64, 64), (48, 48), (32, 32), (16, 16)]),
    )
    if not all(os.path.exists(src) for src, _, _ in plans):
        return False
    try:
        for src, dest, sizes in plans:
            img = Image.open(src).convert("RGBA")
            side = max(img.size)
            canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
            canvas.alpha_composite(img, ((side - img.size[0]) // 2,
                                         (side - img.size[1]) // 2))
            canvas.save(dest, sizes=sizes)
        return True
    except (OSError, ValueError):
        return False


def _brand_icons_stale() -> bool:
    """True when an .ico is missing or its source art has changed since."""
    for src, dest in ((ICON_SOURCE, ICON_FILE), (TRAY_SOURCE, TRAY_ICON_FILE)):
        if not os.path.exists(dest):
            return True
        if os.path.exists(src) and os.path.getmtime(src) > os.path.getmtime(dest):
            return True
    return False


def ensure_assets() -> None:
    """Create startup assets only when the shipped files are missing."""
    # Installed profiles start empty, even when speech models ship with the app.
    os.makedirs(os.path.dirname(TRAY_ICON_FILE), exist_ok=True)
    make_cues()
    icons_present = all(os.path.exists(p) for p in (ICON_FILE, TRAY_ICON_FILE))
    if _brand_icons_stale():
        if not build_brand_icons() and not icons_present:
            make_icon()


def beep(start: bool) -> None:
    if not SOUND_CUES:
        return
    path = CUE_START if start else CUE_STOP
    try:
        PLATFORM.play_cue(path)
    except RuntimeError:
        pass


# ---------------------------------------------------------------- output

def clipboard_sequence() -> int | None:
    """Return the system clipboard change counter when available."""
    return PLATFORM.clipboard_sequence()


def wait_for_modifiers_released() -> None:
    deadline = time.time() + 2.0
    while time.time() < deadline and any(
        PLATFORM.is_pressed(k) for k in ("ctrl", "windows", "alt", "shift")
    ):
        time.sleep(0.03)


def _same_window(target: dict, current: dict) -> bool:
    # Retrying a queue entry can find a replacement window. Live dictation
    # must stay in its original window even if a second title is identical.
    return (not target.get("hwnd") or target["hwnd"] == current.get("hwnd")) and (
        delivery_target_matches(target, current)
    )


def _check_live_target(target: dict | None) -> None:
    if target is None:
        return
    if not _same_window(target, active_window_info()):
        raise RuntimeError("Destination changed before insertion")
    if pending_flush is not None:
        raise RuntimeError("Continuous session timed out")


def send_keys(combo: str, *, live_target=None) -> None:
    global synthetic_keyboard
    with synthetic_keyboard_lock:
        _check_live_target(live_target)
        synthetic_keyboard = True
        try:
            PLATFORM.send_keys(combo)
        finally:
            synthetic_keyboard = False


def write_keys(text: str, *, live_target=None) -> None:
    global synthetic_keyboard
    with synthetic_keyboard_lock:
        _check_live_target(live_target)
        synthetic_keyboard = True
        try:
            PLATFORM.write_keys(text, TYPE_DELAY)
        finally:
            synthetic_keyboard = False


def _restore_clipboard_after_delay(token: int, inserted_sequence: int | None,
                                   expected_payload: str | None = None) -> None:
    global _clipboard_restore_original, _clipboard_last_sequence
    time.sleep(1.2)
    with _clipboard_restore_lock:
        if token != _clipboard_restore_token:
            return
        current_sequence = clipboard_sequence()
        original = _clipboard_restore_original
        _clipboard_restore_original = None
        _clipboard_last_sequence = None
        if (inserted_sequence is None
                or current_sequence != inserted_sequence):
            return
        if expected_payload is not None:
            try:
                current_payload = pyperclip.paste()
            except Exception:
                return
            if (current_payload != expected_payload
                    or clipboard_sequence() != current_sequence):
                return
        if original is not None:
            for attempt in range(3):
                try:
                    pyperclip.copy(original)
                    break
                except Exception as exc:
                    if attempt < 2:
                        time.sleep(0.05)
                    else:
                        report_runtime_error("Clipboard restore", exc)

def inject(text: str, trailing_space: bool = True, *, live_target=None) -> float:
    global _clipboard_restore_original, _clipboard_restore_token
    global _clipboard_last_sequence
    observation_error = getattr(PLATFORM, "keyboard_error", lambda: None)()
    if observation_error:
        raise RuntimeError("Cannot safely deliver without keyboard monitoring: " + observation_error)
    # If the user is still holding the hotkey (or any modifier), a synthetic
    # Ctrl+V would turn into Ctrl+Win+V etc. and paste nowhere - wait for
    # their fingers to leave the keyboard first.
    wait_for_modifiers_released()
    live = {"live_target": live_target} if live_target is not None else {}
    _check_live_target(live_target)

    if PLATFORM.name == "linux-x11" and any(
        PLATFORM.is_pressed(key) for key in ("ctrl", "windows", "alt", "shift")
    ):
        raise RuntimeError("Release modifier keys before Linux text delivery")

    if INJECTION == "type":
        write_keys(text + (" " if trailing_space else ""), **live)
        return time.time()
    payload = text + (" " if trailing_space else "")
    initial_sequence = None
    if PLATFORM.name == "linux-x11":
        initial_sequence = clipboard_sequence()
        if initial_sequence is None:
            write_keys(payload, **live)
            return time.time()
    restore = None
    paste_error = None
    copy_failed = False
    paste_ready = PLATFORM.name != "linux-x11"
    inserted_sequence = None
    with _clipboard_restore_lock:
        if _clipboard_restore_original is not None:
            current_sequence = clipboard_sequence()
            if (_clipboard_last_sequence is not None
                    and current_sequence != _clipboard_last_sequence):
                _clipboard_restore_original = None
                _clipboard_last_sequence = None
                _clipboard_restore_token += 1
        old = _clipboard_restore_original
        if old is None:
            try:
                old = pyperclip.paste()
            except Exception:
                copy_failed = PLATFORM.name == "linux-x11"
        if not copy_failed:
            _check_live_target(live_target)
            try:
                pyperclip.copy(payload)
            except Exception:
                copy_failed = True
        if not copy_failed and PLATFORM.name == "linux-x11":
            # xclip serves the selection from a child process. It can return
            # before X11 has changed owners, so an immediate Ctrl+V may paste
            # the previous dictation. Track the owner as soon as it changes so
            # the original clipboard is still restored if confirmation fails.
            deadline = time.monotonic() + 0.25
            while True:
                current_sequence = clipboard_sequence()
                if current_sequence is not None and current_sequence != initial_sequence:
                    inserted_sequence = current_sequence
                try:
                    paste_ready = pyperclip.paste() == payload
                except Exception:
                    break
                if paste_ready or time.monotonic() >= deadline:
                    break
                time.sleep(0.005)
        elif not copy_failed:
            inserted_sequence = clipboard_sequence()
        if not copy_failed:
            if paste_ready:
                try:
                    send_keys("ctrl+v", **live)
                except Exception as exc:
                    paste_error = exc
            inserted_at = time.time()
            if old is not None and inserted_sequence is not None:
                if _clipboard_restore_original is None:
                    _clipboard_restore_original = old
                _clipboard_restore_token += 1
                _clipboard_last_sequence = inserted_sequence
                token = _clipboard_restore_token
                restore = lambda: _restore_clipboard_after_delay(
                    token, inserted_sequence,
                    payload if PLATFORM.name == "linux-x11" else None,
                )
    if restore is not None:
        try:
            threading.Thread(target=restore, daemon=True).start()
        except RuntimeError:
            restore()
    if copy_failed or not paste_ready:
        write_keys(payload, **live)
        return time.time()
    if paste_error is not None:
        raise paste_error
    return inserted_at

def remember_insertion(text: str, target: dict, trailing_space: bool) -> None:
    global last_insertion
    payload = text + (" " if trailing_space else "")
    with last_insertion_lock:
        last_insertion = {
            "text": payload,
            "target": dict(target),
            "keyboard_generation": keyboard_generation,
            "undone": False,
        }


def _insertion_is_current(record: dict, undone: bool) -> bool:
    target = record.get("target", {})
    current = active_window_info()
    return (
        bool(record)
        and bool(record.get("undone")) is undone
        and int(target.get("hwnd", 0) or 0) == int(current.get("hwnd", 0) or 0)
        and delivery_target_matches(target, current)
        and int(record.get("keyboard_generation", -1)) == keyboard_generation
    )


def insertion_action_available(undone: bool) -> bool:
    with last_insertion_lock:
        return bool(last_insertion) and _insertion_is_current(last_insertion, undone)


def undo_last_insertion() -> bool:
    with last_insertion_lock:
        record = last_insertion
        if not record or not _insertion_is_current(record, False):
            ui_events.put(("notice", "Undo unavailable: target changed or text was edited"))
            return False
        wait_for_modifiers_released()
        send_keys("ctrl+z")
        record["undone"] = True
        record["keyboard_generation"] = keyboard_generation
    ui_events.put(("notice", "Last Flow State insertion undone"))
    return True


def redo_last_insertion() -> bool:
    with last_insertion_lock:
        record = last_insertion
        if not record or not _insertion_is_current(record, True):
            ui_events.put(("notice", "Redo unavailable: target changed or text was edited"))
            return False
        inject(record["text"], trailing_space=False)
        record["undone"] = False
        record["keyboard_generation"] = keyboard_generation
    ui_events.put(("notice", "Flow State insertion restored"))
    return True


def run_voice_control(command: str) -> bool | None:
    normalized = re.sub(r"[^a-z ]", "", command.casefold()).strip()
    if normalized in ("undo", "undo that", "undo last", "undo last insertion"):
        return undo_last_insertion()
    if normalized in ("redo", "redo that", "redo last", "redo last insertion"):
        return redo_last_insertion()
    return None


def log_history(
    text: str,
    *,
    original: str = "",
    audio: np.ndarray | None = None,
    duration: float = 0.0,
    latency: float = 0.0,
    delivery_latency: float = 0.0,
    engine: str = "",
    profile: str = "default",
    source: str = "dictation",
) -> dict:
    return HISTORY.add(
        original=original or text,
        final=text,
        duration=duration,
        latency=latency,
        delivery_latency=delivery_latency,
        engine=engine,
        profile=profile,
        audio=audio if SAVE_AUDIO else None,
        sample_rate=SAMPLE_RATE,
        source=source,
    )


def protect_delivery(
    text: str,
    target: dict,
    history: dict,
    reason: str,
    persist_history: bool = True,
) -> dict | None:
    queued = False
    try:
        DELIVERY.add(
            text,
            target=target,
            profile=history.get("profile", "default"),
            source=history.get("source", "dictation"),
            reason=reason[:240],
        )
        queued = True
        ui_events.put(("notice", "Text protected in Delivery queue"))
    except (OSError, ValueError) as queue_exc:
        print("Delivery queue save failed: %s" % queue_exc)
        ui_events.put(("notice", "Delivery failed; recovery copy kept"))
    if not persist_history:
        return {"protected": True} if queued else None
    recovering = history.get("source") == "recovery"
    if recovering:
        # Statistics counts only actual recoveries, including a later queue retry.
        history = dict(history, source="recovery-queued" if queued else "recovery-failed")
    try:
        record = log_history(text, **history)
    except (OSError, ValueError) as history_exc:
        print("History save failed after protected delivery: %s" % history_exc)
        return None
    if queued and recovering:
        return {"queued": True}
    return record if queued else None


def deliver_text(
    text: str,
    *,
    trailing_space: bool = True,
    target: dict | None = None,
    persist_history: bool = True,
    delivery_started: float | None = None,
    **history,
) -> dict | None:
    """Insert completed text before slower, non-critical history persistence."""
    target_info = target or active_window_info()
    live = history.get("source") == "continuous"
    if (
        target
        and not live
        and keyboard_generation != delivery_keyboard_generation
    ):
        return protect_delivery(
            text,
            target_info,
            history,
            "Keyboard input detected after recording stopped",
            persist_history,
        )
    moved = target and not _same_window(target, active_window_info())
    if live and pending_flush is not None:
        return None
    if moved:
        return protect_delivery(
            text,
            target_info,
            history,
            "Destination changed before insertion",
            persist_history,
        )
    try:
        guard = {"live_target": target} if target else {}
        inserted_at = inject(text, trailing_space=trailing_space, **guard)
    except Exception as exc:
        if live and pending_flush is not None:
            return None  # Only the interrupted journal owns these words.
        return protect_delivery(
            text,
            target_info,
            history,
            type(exc).__name__ + ": " + str(exc),
            persist_history,
        )
    if delivery_started is not None:
        history["delivery_latency"] = max(
            0.0, float((inserted_at or time.time()) - delivery_started)
        )
    remember_insertion(text, target_info, trailing_space)
    if history.get("source") != "continuous":
        start_correction_watch(text + (" " if trailing_space else ""), target_info)
    if not persist_history:
        return {"delivered": True}
    try:
        return log_history(text, **history)
    except (OSError, ValueError) as exc:
        print("History save failed: %s" % exc)
        ui_events.put(("notice", "Text inserted; history save failed"))
        return None


def read_history() -> list:
    """Return (timestamp, text) pairs, including legacy history.txt."""
    modern = [
        (item.get("timestamp", "").replace("T", " "), item.get("final", ""))
        for item in HISTORY.read()
    ]
    path = os.path.join(BASE_DIR, HISTORY_FILE or "history.txt")
    entries = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.rstrip("\n")
                if line.startswith("[") and "] " in line:
                    ts, _, text = line[1:].partition("] ")
                    entries.append((ts, text))
                elif entries:
                    entries[-1] = (entries[-1][0], entries[-1][1] + "\n" + line)
    except OSError:
        pass
    entries.reverse()
    return modern + entries


# ---------------------------------------------------------------- spectrum

# one band per OCTAVE of your voice (80 Hz - 5 kHz); each octave drives
# its own curve in the overlay
SPEC_BANDS = 6
spectrum = np.zeros(SPEC_BANDS)
_spec_peak = 0.05  # adapts to your voice volume so curves stay lively
_hann = np.hanning(BLOCK).astype(np.float32)
_freqs = np.fft.rfftfreq(BLOCK, 1.0 / SAMPLE_RATE)
_edges = 80.0 * 2.0 ** np.arange(SPEC_BANDS + 1)  # 80,160,...,5120 Hz
_band_idx = [
    np.where((_freqs >= _edges[i]) & (_freqs < _edges[i + 1]))[0]
    for i in range(SPEC_BANDS)
]


def _update_spectrum(mono: np.ndarray) -> None:
    global spectrum, _spec_peak
    mag = np.abs(np.fft.rfft(mono * _hann))
    bands = np.array([mag[idx].mean() if len(idx) else 0.0 for idx in _band_idx])
    _spec_peak = max(_spec_peak * 0.97, float(bands.max()), 0.05)
    spectrum = np.clip(bands / _spec_peak, 0.0, 1.0)


# ------------------------------------------------- capture & transcription
#
# Responsiveness architecture: while you speak, Silero VAD slices your
# speech into utterances at natural pauses, and a background worker
# transcribes each utterance IMMEDIATELY - so when you stop, only the last
# couple of seconds still need processing instead of the whole recording.

vad_queue = queue.Queue()   # ("audio", block) | ("reset",) | ("flush", event)
seg_queue = queue.Queue()   # ("seg", samples) | ("end", event)
partials = []               # transcribed pieces of the current dictation
vad_enabled = False


def audio_callback(indata, frames, time_info, status):
    with capture_lock:
        if continuous_mode and continuous_paused:
            return
        block = indata.copy()
        preroll.append(block)
        if not recording:
            return
        auto_stop = False
        if vad_enabled:
            vad_queue.put(("audio", block))
        if continuous_mode:
            # Keep unpaused audio even if recognition is behind at Stop.
            if SAVE_AUDIO:
                continuous_audio.append(block)
        else:
            chunks.append(block)
            auto_stop = len(chunks) == MAX_RECORD * 10
    if auto_stop:
        print("  (auto-stop: %ds limit)" % MAX_RECORD)
        threading.Thread(target=_finish, daemon=True).start()
    _update_spectrum(block[:, 0])


def create_vad():
    import sherpa_onnx

    cfg = sherpa_onnx.VadModelConfig()
    cfg.silero_vad.model = VAD_MODEL
    cfg.silero_vad.threshold = 0.5
    cfg.silero_vad.min_silence_duration = 0.35
    cfg.silero_vad.max_speech_duration = VAD_MAX_SPEECH
    cfg.sample_rate = SAMPLE_RATE
    return sherpa_onnx.VoiceActivityDetector(cfg, buffer_size_in_seconds=120)


def vad_worker() -> None:
    """Feeds Silero VAD, emits finished speech utterances to the
    transcriber, and auto-stops tap-mode recordings after silence."""
    global vad_enabled, recovery_failed
    try:
        vad = create_vad()
    except Exception as exc:
        vad_enabled = False
        report_runtime_error("Voice detection", exc)
        return

    window = 512  # silero processes fixed 512-sample windows
    buf = np.zeros(0, dtype=np.float32)
    had_speech = False
    last_speech = 0.0

    def drain():
        while not vad.empty():
            seg_queue.put(("seg", np.array(vad.front.samples, dtype=np.float32)))
            vad.pop()

    while True:
        msg = vad_queue.get()
        kind = msg[0]
        try:
            if kind == "reset":
                vad.reset()
                buf = np.zeros(0, dtype=np.float32)
                had_speech = False
            elif kind == "flush":
                # A callback contains 1,600 samples. Feed the remaining 0-448
                # samples before Stop or Pause clears the detector's state.
                if len(buf):
                    vad.accept_waveform(np.pad(buf, (0, window - len(buf))))
                vad.flush()
                drain()
                vad.reset()
                buf = np.zeros(0, dtype=np.float32)
                had_speech = False
            else:  # audio
                buf = np.concatenate([buf, msg[1].flatten()])
                while len(buf) >= window:
                    vad.accept_waveform(buf[:window])
                    buf = buf[window:]
                drain()
                if vad.is_speech_detected():
                    had_speech = True
                    last_speech = time.time()
                elif (AUTO_STOP > 0 and had_speech and recording
                      and not key_is_down and not continuous_mode
                      and time.time() - last_speech > AUTO_STOP):
                    had_speech = False
                    print("  (auto-stop: silence)")
                    threading.Thread(target=_finish, daemon=True).start()
        except Exception as exc:
            recovery_failed = True
            if kind == "flush":
                msg[1].flush_failed = True
            try:
                vad.reset()
            except Exception:
                pass
            buf = np.zeros(0, dtype=np.float32)
            had_speech = False
            report_runtime_error("Voice detection", exc)
        finally:
            # Even a failed flush must wait behind all preceding speech.
            if kind == "flush":
                seg_queue.put(("end", msg[1]))


def transcriber_worker() -> None:
    """Transcribes utterances the moment the VAD finishes them - while the
    recording is still going. In continuous mode the text is pasted
    immediately; otherwise pieces collect until the dictation ends."""
    global recovery_failed
    while True:
        kind, data = seg_queue.get()
        if kind == "end":
            data.set()
            continue
        try:
            if len(data) < SAMPLE_RATE * 0.25:
                continue
            t0 = time.time()
            text = ACTIVE_ENGINE.transcribe(data)
            if not text:
                continue
            journal_partial(text)
            if pending_flush is not None:
                continue  # Late words belong only to the interrupted journal.
            print("  piece (%.1fs audio, %.1fs work): %s"
                  % (len(data) / SAMPLE_RATE, time.time() - t0, text))
            if continuous_mode:
                profile = current_profile()
                piece = finish_text(text, profile)
                if piece and pending_flush is None:
                    target = active_window_info()
                    if pending_flush is not None:
                        continue
                    continuous_original_text.append(text)
                    continuous_final_text.append(piece)
                    record = deliver_text(
                        piece,
                        original=text,
                        audio=data,
                        duration=len(data) / SAMPLE_RATE,
                        latency=time.time() - t0,
                        engine=getattr(ACTIVE_ENGINE, "name", ""),
                        profile=profile,
                        source="continuous",
                        target=target,
                        persist_history=False,
                        delivery_started=t0,
                    )
                    if record is None:
                        recovery_failed = True
            else:
                partials.append(text)
                ui_events.put(("partial", text))
        except Exception as exc:
            recovery_failed = True
            report_runtime_error("Transcription", exc)


def split_audio(audio: np.ndarray, max_s: int = 14) -> list:
    """Fallback path (VAD unavailable): cut at the quietest moment of each
    8-14s stretch so chunks stay a size the model handles well."""
    max_len = max_s * SAMPLE_RATE
    parts = []
    start = 0
    while len(audio) - start > max_len:
        win = audio[start + 8 * SAMPLE_RATE: start + max_len]
        frames = win[: len(win) // BLOCK * BLOCK].reshape(-1, BLOCK)
        quietest = int(np.argmin((frames ** 2).mean(axis=1)))
        cut = start + 8 * SAMPLE_RATE + (quietest + 1) * BLOCK
        parts.append(audio[start:cut])
        start = cut
    parts.append(audio[start:])
    return parts


def transcribe_audio(audio: np.ndarray) -> str:
    samples = np.asarray(audio, dtype=np.float32).reshape(-1)
    if len(samples) < SAMPLE_RATE * 0.25:
        return ""
    return " ".join(
        filter(None, (ACTIVE_ENGINE.transcribe(part) for part in split_audio(samples)))
    ).strip()


def transcribe_wav_path(path: str, source: str = "file") -> dict | None:
    audio = read_wav(path, SAMPLE_RATE)
    started = time.time()
    raw = transcribe_audio(audio)
    profile = current_profile()
    final = finish_text(raw, profile)
    if not final:
        return None
    return log_history(
        final,
        original=raw,
        audio=audio,
        duration=len(audio) / SAMPLE_RATE,
        latency=time.time() - started,
        engine=getattr(ACTIVE_ENGINE, "name", ""),
        profile=profile,
        source=source,
    )


def available_microphones() -> list[tuple[int, str]]:
    devices = []
    try:
        backend = load_audio_backend()
        if backend is None:
            return devices
        for index, info in enumerate(backend.query_devices()):
            if int(info.get("max_input_channels", 0)) > 0:
                devices.append((index, str(info.get("name", "Microphone"))))
    except Exception:
        pass
    return devices


def _still_finishing() -> bool:
    global pending_flush
    if busy.locked() or (pending_flush is not None and not pending_flush.is_set()):
        ui_events.put(("notice", "Finishing previous dictation"))
        return True
    if pending_flush is not None:
        finish_recovery(success=False)
        pending_flush = None
    return False


def _flush_transcription(recovery_audio=None) -> bool:
    global pending_flush, recovery_failed
    done = threading.Event()
    done.flush_failed = False
    vad_queue.put(("flush", done))
    # Final recognition can run during the independent WAV write. Wait for
    # both before delivery. Unexpected save errors must also isolate late words.
    if recovery_audio is not None:
        try:
            journal_audio(recovery_audio)
        except Exception:
            pending_flush = done
            recovery_failed = True
            raise
    drained = done.wait(timeout=120)
    if drained and not done.flush_failed:
        return True
    # Starting another session before the queue reaches this end marker
    # would redirect late words to a different recovery journal.
    pending_flush = done
    recovery_failed = True
    if not drained:
        ui_events.put(("notice", "Timed out. Check Recovery after processing or restart."))
    return False


def start_recording() -> None:
    global recording, chunks, delivery_target
    if _still_finishing():
        return
    del partials[:]
    delivery_target = active_window_info()
    source = "command" if command_mode else "continuous" if continuous_mode else "dictation"
    begin_recovery(current_profile(), source)
    # Preserve the usual lead-in even when X11 waited for a longer shortcut.
    pressed = getattr(PLATFORM, "hotkey_pressed_at", None)
    extra = math.ceil(max(0, time.time() - pressed) * SAMPLE_RATE / BLOCK) if pressed else 0
    with capture_lock:
        chunks = list(preroll)[-(_pre_blocks + extra):]
        if vad_enabled:
            vad_queue.put(("reset",))
            for b in chunks:
                vad_queue.put(("audio", b))
        if continuous_mode and SAVE_AUDIO:
            continuous_audio.extend(chunks)
        recording = True
    ui_events.put("continuous" if continuous_mode else "recording")
    beep(start=True)
    print("Recording%s..." % (" (continuous)" if continuous_mode else ""))


def stop_and_transcribe() -> None:
    global recording, command_mode, command_selection, delivery_keyboard_generation
    with capture_lock:
        recording = False
        delivery_keyboard_generation = keyboard_generation
    ui_events.put("transcribing")
    beep(start=False)
    try:
        t0 = time.time()
        audio = np.concatenate(chunks).reshape(-1) if chunks else np.zeros(0, dtype=np.float32)
        if vad_enabled:
            if not _flush_transcription(audio):
                return
            raw = " ".join(partials).strip()
            if not raw and len(audio):  # VAD heard nothing; try the raw buffer
                if len(audio) >= SAMPLE_RATE * 0.3:
                    raw = " ".join(
                        filter(None, (ACTIVE_ENGINE.transcribe(p)
                                      for p in split_audio(audio)))
                    )
        else:
            journal_audio(audio)
            if not len(audio):
                print("No audio captured.")
                finish_recovery(success=True)
                return
            if len(audio) < SAMPLE_RATE * 0.3:
                print("Recording too short, ignored.")
                finish_recovery(success=True)
                return
            raw = " ".join(
                filter(None, (ACTIVE_ENGINE.transcribe(p)
                              for p in split_audio(audio)))
            )
        if raw and not partials:
            journal_partial(raw)
        profile = current_profile()
        text = finish_text(raw, profile)
        if not text:
            print("Heard nothing intelligible.")
            finish_recovery(success=not recovery_failed)
            return
        latency = time.time() - t0
        if command_mode:
            if not command_selection:
                handled = run_voice_control(text)
                if handled is None:
                    ui_events.put(("notice", "Say undo or redo"))
                    print("Voice control supports undo or redo.")
                finish_recovery(success=not recovery_failed)
                return
            transformed = transform_selected_text(command_selection, text)
            if transformed is None:
                print("Command not supported; selected text was left unchanged.")
                ui_events.put(("notice", "Command not supported"))
                finish_recovery(success=not recovery_failed)
                return
            record = deliver_text(
                transformed,
                trailing_space=False,
                original=text,
                audio=audio,
                duration=len(audio) / SAMPLE_RATE,
                latency=latency,
                engine=getattr(ACTIVE_ENGINE, "name", ""),
                profile=profile,
                source="command",
                target=delivery_target,
                delivery_started=t0,
            )
            finish_recovery(success=not recovery_failed and record is not None)
            print("Command applied: %s" % text)
            return
        print("-> (%.1fs wait) %s" % (latency, text))
        record = deliver_text(
            text,
            original=raw,
            audio=audio,
            duration=len(audio) / SAMPLE_RATE,
            latency=latency,
            engine=getattr(ACTIVE_ENGINE, "name", ""),
            profile=profile,
            target=delivery_target,
            delivery_started=t0,
        )
        finish_recovery(success=not recovery_failed and record is not None)
    except Exception:
        if pending_flush is None:
            finish_recovery(success=False)
        raise
    finally:
        command_mode = False
        command_selection = ""
        ui_events.put("idle")


def _finish() -> None:
    with busy:
        if recording and not continuous_mode:
            try:
                stop_and_transcribe()
            except Exception as exc:
                report_runtime_error("Dictation", exc)


def _end_continuous() -> None:
    global recording, continuous_mode, continuous_paused, recovery_failed
    global continuous_active_elapsed, continuous_resumed_at
    with busy:
        if not continuous_mode:
            return
        with capture_lock:
            recording = False
            continuous_paused = False
        if continuous_resumed_at:
            continuous_active_elapsed += time.time() - continuous_resumed_at
            continuous_resumed_at = 0.0
        ui_events.put("transcribing")
        beep(start=False)
        audio = (
            np.concatenate(continuous_audio).reshape(-1)
            if continuous_audio else np.zeros(0, dtype=np.float32)
        )
        # Keep Recovery closed until its audio write is finished, including
        # when the worker has already reported a failed flush.
        complete = not vad_enabled or _flush_transcription(audio)
        if not vad_enabled and len(audio):
            journal_audio(audio)
        continuous_mode = False
        text = " ".join(continuous_final_text).strip()
        original = " ".join(continuous_original_text).strip()
        record = None
        if complete and text:
            try:
                record = log_history(
                    text,
                    original=original or text,
                    audio=audio,
                    duration=continuous_active_elapsed,
                    engine=getattr(ACTIVE_ENGINE, "name", ""),
                    profile=continuous_profile,
                    source="continuous",
                )
            except (OSError, ValueError) as exc:
                recovery_failed = True
                print("Continuous history save failed: %s" % exc)
                ui_events.put(("notice", "Session delivered; history save failed"))
        if complete:
            finish_recovery(success=not recovery_failed and (record is not None or not text))
        continuous_final_text.clear()
        continuous_original_text.clear()
        continuous_audio.clear()
        continuous_active_elapsed = 0.0
        ui_events.put("idle")
        print("Continuous mode off.")


def end_continuous() -> None:
    global recording, continuous_mode, continuous_paused, recovery_failed
    global continuous_active_elapsed, continuous_resumed_at
    try:
        _end_continuous()
    except Exception as exc:
        recovery_failed = True
        with capture_lock:
            recording = False
            continuous_mode = False
            continuous_paused = False
        continuous_active_elapsed = 0.0
        continuous_resumed_at = 0.0
        continuous_final_text.clear()
        continuous_original_text.clear()
        continuous_audio.clear()
        if pending_flush is None:
            finish_recovery(success=False)
        report_runtime_error("Continuous dictation", exc)
        ui_events.put("idle")


def toggle_continuous() -> None:
    global continuous_mode, continuous_paused, continuous_profile
    global continuous_active_elapsed, continuous_resumed_at
    if continuous_mode:
        threading.Thread(target=end_continuous, daemon=True).start()
        return
    if _still_finishing():
        return
    if not vad_enabled:
        print("Continuous mode needs the VAD model (models/silero_vad.onnx).")
        return
    continuous_profile = current_profile()
    continuous_active_elapsed = 0.0
    continuous_resumed_at = time.time()
    with capture_lock:
        continuous_final_text.clear()
        continuous_original_text.clear()
        continuous_audio.clear()
        continuous_mode = True
        continuous_paused = False
        already_recording = recording
        if already_recording and SAVE_AUDIO:
            continuous_audio.extend(chunks)
    if already_recording:
        ui_events.put("continuous")
        print("Continuous mode on (mic locked open).")
    else:
        start_recording()


def toggle_pause() -> None:
    global continuous_paused, continuous_active_elapsed, continuous_resumed_at
    if not continuous_mode:
        ui_events.put(("notice", "Pause is available in continuous mode"))
        return
    with capture_lock:
        continuous_paused = not continuous_paused
        if continuous_paused:
            if continuous_resumed_at:
                continuous_active_elapsed += time.time() - continuous_resumed_at
                continuous_resumed_at = 0.0
            if vad_enabled:
                vad_queue.put(("flush", threading.Event()))
        else:
            continuous_resumed_at = time.time()
            if vad_enabled:
                vad_queue.put(("reset",))
    if continuous_paused:
        ui_events.put("paused")
        print("Continuous mode paused.")
    else:
        ui_events.put("continuous")
        print("Continuous mode resumed.")


# ---------------------------------------------------------------- hotkeys

def capture_selected_text() -> str:
    """Copy selected text without leaving Flow State's marker in the clipboard."""
    marker = "__FLOW_STATE_SELECTION_%d__" % time.time_ns()
    old = None
    try:
        old = pyperclip.paste()
    except Exception:
        pass
    try:
        pyperclip.copy(marker)
        send_keys("ctrl+c")
        deadline = time.time() + 0.8
        while time.time() < deadline:
            time.sleep(0.03)
            copied = pyperclip.paste()
            if copied != marker:
                return copied.strip()
        return ""
    finally:
        if old is not None:
            try:
                pyperclip.copy(old)
            except Exception:
                pass


def toggle_command_mode() -> None:
    """Capture a selected-text command with a press-once/press-again flow."""
    global command_mode, command_selection
    if command_mode and recording:
        threading.Thread(target=_finish, daemon=True).start()
        return
    if recording or _still_finishing():
        return
    selected = capture_selected_text()
    command_selection = selected
    command_mode = True
    start_recording()
    ui_events.put((
        "notice",
        "Speak a command; press again to apply" if selected
        else "Say undo or redo; press again to apply",
    ))


def on_key_down() -> None:
    global key_is_down, press_time
    if key_is_down or continuous_mode:
        return  # auto-repeat, or continuous mode owns the mic
    key_is_down = True
    press_time = getattr(PLATFORM, "hotkey_pressed_at", None) or time.time()
    if not recording:
        start_recording()
    else:
        threading.Thread(target=_finish, daemon=True).start()


def on_key_up(released_at=None) -> None:
    global key_is_down
    if not key_is_down:
        return  # a lone modifier release (e.g. Ctrl+C while dictating)
    key_is_down = False
    if continuous_mode:
        return
    if released_at is None:
        released_at = time.time()
    if recording and released_at - press_time >= HOLD_THRESHOLD:
        threading.Thread(target=_finish, daemon=True).start()


def register_hotkeys() -> None:
    parts = [p.strip() for p in HOTKEY.lower().split("+")]
    if len(parts) == 1:
        PLATFORM.on_press_key(parts[0], lambda e: on_key_down(), suppress=True)
        PLATFORM.on_release_key(parts[0], lambda e: on_key_up(), suppress=True)
    else:
        PLATFORM.add_hotkey(HOTKEY, on_key_down)
        for p in dict.fromkeys(parts):
            PLATFORM.on_release_key(p, lambda e: on_key_up(getattr(e, "released_at", None)))
    PLATFORM.add_hotkey(CONTINUOUS_HOTKEY, toggle_continuous)
    PLATFORM.add_hotkey(PAUSE_HOTKEY, toggle_pause)
    PLATFORM.add_hotkey(COMMAND_HOTKEY, toggle_command_mode)
    PLATFORM.add_hotkey(UNDO_HOTKEY, undo_last_insertion)
    PLATFORM.add_hotkey(REDO_HOTKEY, redo_last_insertion)
    PLATFORM.hook_keyboard(note_keyboard_activity)


def note_keyboard_activity(event) -> None:
    global keyboard_generation
    name = str(getattr(event, "name", "") or "").casefold()
    if (
        getattr(event, "event_type", "") == "down"
        and not recording
        and not synthetic_keyboard
        and name not in ("ctrl", "windows", "alt", "shift")
        and not any(
            name in {part.strip() for part in combo.casefold().split("+")}
            and all(PLATFORM.is_pressed(part.strip()) for part in combo.casefold().split("+"))
            for combo in (
                HOTKEY, CONTINUOUS_HOTKEY, PAUSE_HOTKEY, COMMAND_HOTKEY,
                UNDO_HOTKEY, REDO_HOTKEY,
            )
        )
    ):
        keyboard_generation += 1


# ---------------------------------------------------------------- tray icon

TRAY = None
TRAY_ICONS = {}


def start_tray() -> None:
    global TRAY, TRAY_ICONS
    import pystray
    from PIL import Image

    base = Image.open(TRAY_ICON_FILE).convert("RGBA").resize((64, 64), Image.Resampling.LANCZOS)
    TRAY_ICONS = {
        "idle": base.copy(),
        "recording": base.copy(),
        "continuous": base.copy(),
        "paused": base.copy(),
        "transcribing": base.copy(),
    }

    menu = pystray.Menu(
        pystray.MenuItem("%s = dictate | %s = open mic | %s = pause"
                         % (HOTKEY_LABEL, CONTINUOUS_LABEL, PAUSE_LABEL),
                         None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Open Hub (history & dictionary)",
                         lambda icon, item: ui_events.put("hub")),
        pystray.MenuItem("Undo last Flow State insertion",
                         lambda icon, item: undo_last_insertion(),
                         enabled=lambda item: insertion_action_available(False)),
        pystray.MenuItem("Redo last Flow State insertion",
                         lambda icon, item: redo_last_insertion(),
                         enabled=lambda item: insertion_action_available(True)),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit", lambda icon, item: ui_events.put("quit")),
    )
    TRAY = pystray.Icon("flow-state", TRAY_ICONS["idle"],
                        "Flow State", menu)
    TRAY.run_detached()


def set_tray_state(state: str) -> None:
    if TRAY and TRAY_ICONS:
        TRAY.icon = TRAY_ICONS.get(state, TRAY_ICONS["idle"])


# ---------------------------------------------------------------- theme

INK = "#26231d"        # near-black warm ink
PAPER = "#f8f5ee"      # warm paper white
PAPER_DIM = "#efeadd"
HAIRLINE = "#e3dccb"
RIM = "#b9b1a0"
ACCENT = "#4a4a73"
AMBER = "#e8912a"
TEAL = "#1f7f93"
VERMILION = "#c8371e"   # the brand red: live microphone, and only that


# ---------------------------------------------------------------- overlay

class Overlay:
    """The floating bar. The brand pill art, rebuilt at bar size, with your
    voice drawn live inside its paper panel in whichever waveform style is
    selected. Stays visible after use and fades away after IDLE_FADE seconds.
    Drag to move; snaps to screen anchors; never steals keyboard focus."""

    W, H = 150, 23
    POLL_MS = 20
    REST_MS = 220           # one step of the shrink into, or out of, rest
    CURVE_SPEED = [0.10, -0.14, 0.17, -0.21, 0.26, -0.31]
    # The ring around the F badge. Red means the microphone is open, which is
    # the one state worth spotting from across the room; everything else stays
    # in the paper-and-ink palette so red keeps meaning that.
    DOTS = {"recording": VERMILION, "continuous": VERMILION, "paused": AMBER,
            "transcribing": AMBER, "loading": ACCENT, "idle": "#b6afa2"}
    SNAP_DIST = 150
    POS_FILE = os.path.join(BASE_DIR, "overlay_pos.txt")

    def __init__(self, master=None):
        """The floating bar.

        `master` exists so the layout workbench can put the real pill on
        screen beside the real Hub. Without it this owns the process's root
        window, which is right for the app and impossible to embed - a second
        `tk.Tk()` is a second interpreter that cannot share images with the
        first. The app passes nothing and is unchanged.

        It also marks the pill as a preview, which means it does not own the
        saved position. A preview is dragged around constantly while tuning,
        and every drop was writing `overlay_pos.txt` - so the next real launch
        put the pill wherever the workbench had last left it, next to a Hub
        that was not there any more. A preview may move; it may not decide
        where the app's pill lives."""
        self.preview = master is not None
        self.state = None
        self.phase = 0.0
        self.idle_since = None
        self.fading = False
        self.pos = self._load_pos()
        self.hub = None
        self.theme = flow_pill.theme_name(THEME)
        self.wave_style = WAVE_STYLE
        # Per instance, not the class attribute, so the size is a setting the
        # Hub can change instead of an edit to this file.
        self.W, self.H = PILL_SIZES.get(PILL_SIZE, PILL_SIZES["medium"])
        self.root = PLATFORM.create_overlay_root(master)
        self.root.withdraw()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        # everything magenta becomes see-through -> true rounded pill.
        # Windows only; elsewhere the key colour just shows as magenta, which
        # is what the workbench sees when it is run off Windows.
        # If the key cannot be made transparent, it must not be the key: an
        # #ff00ff square around the pill is worse than a square of desktop
        # grey, and it is what shows up wherever this attribute is not
        # honoured. So the fallback keys to a neutral instead of to magenta.
        self.key = flow_pill.KEY_COLOR
        try:
            self.root.attributes("-transparentcolor", flow_pill.KEY_COLOR)
            if self.root.attributes("-transparentcolor") not in (
                    flow_pill.KEY_COLOR, flow_pill.KEY_COLOR.lower()):
                raise tk.TclError("not honoured")
        except tk.TclError:
            self.key = flow_pill.FALLBACK_KEY
        self.root.configure(bg=self.key)
        canvas_type = getattr(self.root, "flow_canvas", tk.Canvas)
        self.canvas = canvas_type(self.root, width=self.W, height=self.H + 3,
                                bg=self.key, highlightthickness=0)
        self.canvas.pack()
        self.canvas.bind("<ButtonPress-1>", self._drag_start)
        self.canvas.bind("<B1-Motion>", self._drag_move)
        self.canvas.bind("<ButtonRelease-1>", self._drag_end)

        self.partial_font = tkfont.Font(
            root=self.root, family="Segoe UI", size=8,
        )
        self.resting = False
        self.cur_w, self.cur_h = self.W, self.H
        self.rest_w, self.rest_h = flow_pill.rest_size(
            self.H * REST_SCALE, self.theme, ASSETS_DIR)
        self.panel, self.badge = flow_pill.pill_layout(self.W, self.H)
        self.amps = [0.6] * SPEC_BANDS
        self.phases = [i * 1.7 for i in range(SPEC_BANDS)]
        self.wave = None
        self.curves = []
        self.tips = []
        self._pill_photo = None
        self._art_items = []
        # static art, drawn ONCE - animation only moves coordinates
        self._draw_shadow()
        self._draw_pill()
        self._build_wave()

        self.partial_generation = 0
        self._build_partial_items()
        # never steal focus from the window being dictated into
        self.root.update_idletasks()
        PLATFORM.make_overlay_passive(self.root)
        self._place()
        self.root.after(self.POLL_MS, self._poll)
        self.root.after(30, self._animate)

    # ---- the pill itself

    def _capsule(self, x0, y0, x1, y1, fill):
        cr = (y1 - y0) / 2
        return [
            self.canvas.create_oval(x0, y0, x0 + 2 * cr, y1, fill=fill, outline=""),
            self.canvas.create_oval(x1 - 2 * cr, y0, x1, y1, fill=fill, outline=""),
            self.canvas.create_rectangle(x0 + cr, y0, x1 - cr, y1,
                                         fill=fill, outline=""),
        ]

    def _draw_shadow(self):
        """A hard capsule under the pill. The overlay is keyed on one colour,
        so a soft shadow has no alpha to fade into."""
        self._shadow_items = self._capsule(
            0, 2.5, self.cur_w, self.cur_h + 2.5, "#0b0c0e")

    def _draw_pill(self):
        """The brand art at bar size, or the drawn pill if it is unavailable."""
        self._art_items = []
        art_key = None if getattr(self.root, "native_alpha", False) else self.key
        if self.resting:
            # the badge alone, no pill around it - see flow_pill.rest_size
            image = flow_pill.build_rest_image(
                min(self.cur_w, self.cur_h), self.theme, ASSETS_DIR,
                key=art_key)
        else:
            image = flow_pill.build_pill_image(self.cur_w, self.cur_h,
                                               self.theme, ASSETS_DIR,
                                               key=art_key)
        if image is not None:
            try:
                from PIL import ImageTk

                self._pill_photo = image if getattr(self.root, "native_alpha", False) else ImageTk.PhotoImage(image, master=self.root)
                self._art_items.append(self.canvas.create_image(
                    0, 0, image=self._pill_photo, anchor="nw"))
            except (ImportError, tk.TclError):
                image = None
        if image is None:
            self._draw_vector_pill()
        if not self.resting:
            grid = flow_pill.GRID[self.theme]
            for gx in flow_pill.grid_lines(self.panel):
                self._art_items.append(self.canvas.create_line(
                    gx, self.panel.y0 + 1, gx, self.panel.y1 - 1, fill=grid))
        # State lives on a ring around the F badge: the art owns the badge, so
        # recolouring a ring keeps the brand mark and still reads at a glance.
        if self.resting:
            side = min(self.cur_w, self.cur_h)
            bx = by = side / 2.0
            br = side / 2.0 - 1.0
        else:
            bx, by, br = self.badge
        self._ring = self.canvas.create_oval(
            bx - br, by - br, bx + br, by + br,
            outline=self.DOTS["idle"], width=1.2,
        )
        self._art_items.append(self._ring)

    def _draw_vector_pill(self):
        """Fallback pill, drawn rather than composited, for a machine whose
        brand art or Pillow install is missing."""
        self._art_items += self._capsule(0, 0, self.cur_w, self.cur_h, RIM)
        self._art_items += self._capsule(1.2, 1.2, self.cur_w - 1.2,
                                         self.cur_h - 1.2, PAPER)
        self._art_items.append(self.canvas.create_line(
            self.panel.x0, self.panel.mid, self.panel.x1, self.panel.mid,
            fill=HAIRLINE))
        bx, by, br = self.badge
        self._art_items.append(self.canvas.create_oval(
            bx - br, by - br, bx + br, by + br,
            fill=PAPER_DIM, outline=HAIRLINE, width=1))
        self._art_items.append(self.canvas.create_text(
            bx, by, text="F", fill=INK, font=("Georgia", int(br * 1.3), "bold")))

    def _build_wave(self):
        """(Re)create the selected waveform style's canvas items."""
        for item in self.curves + self.tips:
            self.canvas.delete(item)
        cls = flow_pill.style_class(self.wave_style)
        self.wave = cls(self.canvas, self.panel, SPEC_BANDS, self.theme)
        self.curves = list(self.wave.items)
        self.tips = list(self.wave.accents)
        self._redraw_curves()

    def _build_partial_items(self):
        """The rendered-text phase. Rebuilt with the pill, because it is sized
        to whatever panel the pill currently has."""
        self.partial_bg = self.canvas.create_rectangle(
            self.panel.x0 - 2, self.panel.y0, self.panel.x1, self.panel.y1,
            fill=flow_pill.PAPER[self.theme], outline="", state="hidden",
        )
        self.partial_max_width = max(10, self.panel.width - 6)
        self.partial_text = self.canvas.create_text(
            self.panel.x0 + 2, self.panel.mid, text="", anchor="w",
            fill=flow_pill.TEXT[self.theme],
            font=self.partial_font, state="hidden",
        )

    def _set_size(self, width, height):
        """Rebuild the whole pill at a new size.

        Everything on the canvas is positioned from the panel, so a size
        change is a full rebuild rather than a rescale - which is also how
        the art gets re-sliced at the new proportions.

        The bar never goes below `PILL_FLOOR`, Kariim's own 150 by 23. Below
        it the waveform's clearance from the badge rounds to under a pixel
        and the trace draws over the F. The rest state is exempt because it
        is not a small bar - it is the badge on its own, with no waveform to
        collide with anything."""
        if not self.resting:
            width = max(int(width), PILL_FLOOR[0])
            height = max(int(height), PILL_FLOOR[1])
        self.cur_w, self.cur_h = int(width), int(height)
        self.panel, self.badge = flow_pill.pill_layout(self.cur_w, self.cur_h)
        self.canvas.delete("all")
        self.curves, self.tips, self.wave = [], [], None
        self.canvas.configure(width=self.cur_w, height=self.cur_h + 3)
        self._draw_shadow()
        self._draw_pill()
        if not self.resting:
            self._build_wave()
        self._build_partial_items()
        if self.state:
            self.canvas.itemconfigure(self._ring, outline=self.DOTS[self.state])

    def _enter_rest(self):
        """Shrink to the F. The pill stays on screen and stays draggable;
        it just stops taking up a bar's worth of desktop while nothing is
        being dictated."""
        if self.resting:
            return
        self.resting = True
        self._set_size(self.rest_w, self.rest_h)
        self._place()

    def _leave_rest(self):
        if not self.resting:
            return
        self.resting = False
        self._set_size(self.W, self.H)
        self._place()

    def _restyle(self, wave_style=None, theme=None, size=None):
        """Apply a Hub change without restarting the app."""
        theme = None if theme is None else flow_pill.theme_name(theme)
        if wave_style is not None:
            self.wave_style = wave_style
        if size is not None and size in PILL_SIZES:
            self.W, self.H = PILL_SIZES[size]
            self.rest_w, self.rest_h = flow_pill.rest_size(
                self.H * REST_SCALE, self.theme, ASSETS_DIR)
        if theme is not None and theme != self.theme:
            self.theme = theme
            self.rest_w, self.rest_h = flow_pill.rest_size(
                self.H * REST_SCALE, self.theme, ASSETS_DIR)
        self._set_size(*( (self.rest_w, self.rest_h) if self.resting
                          else (self.W, self.H) ))

    # ---- position, drag & snap

    def _work_area(self):
        area = PLATFORM.work_area()
        if area:
            return area
        return 0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight()

    def _anchors(self):
        l, t, r, b = self._work_area()
        cx = l + (r - l - self.cur_w) // 2
        by = b - self.cur_h - 8   # Wispr Flow's spot: hugging the taskbar
        return {
            "bottom-center": (cx, by),
            "bottom-left": (l + 16, by),
            "bottom-right": (r - self.cur_w - 16, by),
            "top-center": (cx, t + 8),
        }

    def _load_pos(self):
        try:
            kind, _, val = open(self.POS_FILE).read().strip().partition("=")
            if kind == "anchor":
                return val
            if kind == "xy":
                x, y = val.split(",")
                return (int(x), int(y))
        except (OSError, ValueError):
            pass
        return "bottom-center"

    def _save_pos(self):
        if self.preview:
            return          # the workbench's pill does not own this file
        try:
            with open(self.POS_FILE, "w") as f:
                if isinstance(self.pos, str):
                    f.write("anchor=%s" % self.pos)
                else:
                    f.write("xy=%d,%d" % self.pos)
        except OSError:
            pass

    def _place(self):
        anchors = self._anchors()
        if isinstance(self.pos, str):
            x, y = anchors.get(self.pos, anchors["bottom-center"])
        else:
            x, y = self.pos
        self.root.geometry("%dx%d+%d+%d" % (self.cur_w, self.cur_h + 3, x, y))

    def _drag_start(self, e):
        self._grab = (e.x, e.y)

    def _drag_move(self, e):
        x = self.root.winfo_pointerx() - self._grab[0]
        y = self.root.winfo_pointery() - self._grab[1]
        self.root.geometry("+%d+%d" % (x, y))

    def _drag_end(self, e):
        x, y = self.root.winfo_x(), self.root.winfo_y()
        name, (ax, ay) = min(
            self._anchors().items(),
            key=lambda a: (a[1][0] - x) ** 2 + (a[1][1] - y) ** 2,
        )
        if ((ax - x) ** 2 + (ay - y) ** 2) ** 0.5 <= self.SNAP_DIST:
            self.pos = name       # close to an anchor spot: snap into it
        else:
            self.pos = (x, y)     # park it exactly where you dropped it
        self._save_pos()
        self._place()

    # ---- appearing, fading

    def _show(self, state):
        self.state = state
        self.fading = False
        self.idle_since = time.time() if state == "idle" else None
        self._leave_rest()
        self.canvas.itemconfigure(self._ring, outline=self.DOTS[state])
        try:
            self.root.attributes("-alpha", 1.0)
        except tk.TclError:
            pass
        self._place()
        self.root.deiconify()
        set_tray_state(state)

    def _fade_step(self, alpha):
        if not self.fading:
            return
        if alpha <= 0:
            self.root.withdraw()
            try:
                self.root.attributes("-alpha", 1.0)
            except tk.TclError:
                pass
            self.fading = False
            self.state = None
            return
        try:
            self.root.attributes("-alpha", alpha)
        except tk.TclError:
            self.root.withdraw()
            self.fading = False
            self.state = None
            return
        self.root.after(40, lambda: self._fade_step(alpha - 0.08))

    # ---- animation

    def _redraw_curves(self):
        """Hand the current levels to the selected style. Every style only
        moves coordinates here; its items were created once."""
        if self.wave is not None:
            self.wave.apply(self.amps, self.phases)

    def _animate(self):
        max_a = self.panel.amp
        if self.state in ("recording", "continuous"):
            # every octave drives its own curve; sqrt lifts the quiet
            # high octaves so the whole chord stays visible
            for i in range(SPEC_BANDS):
                target = 0.5 + math.sqrt(float(spectrum[i])) * max_a
                self.amps[i] += (target - self.amps[i]) * 0.38
                self.phases[i] += self.CURVE_SPEED[i]
            self._redraw_curves()
        elif self.state in ("transcribing", "loading"):
            self.phase += 0.22
            for i in range(SPEC_BANDS):
                self.amps[i] = 1.6 + 1.4 * (1 + math.sin(self.phase * 0.8 + i * 0.9)) / 2
                self.phases[i] += self.CURVE_SPEED[i] * 0.6
            self._redraw_curves()
        elif self.state == "idle":
            # near-flat resting trace, barely breathing
            self.phase += 0.05
            for i in range(SPEC_BANDS):
                self.amps[i] += (0.8 - self.amps[i]) * 0.15
                self.phases[i] += self.CURVE_SPEED[i] * 0.25
            self._redraw_curves()
            if (self.idle_since and not self.fading and not self.resting
                    and time.time() - self.idle_since > IDLE_FADE):
                if IDLE_REST == "fade":
                    self.fading = True
                    self._fade_step(1.0)
                else:
                    self._enter_rest()
        self.root.after(30, self._animate)

    # ---- event pump

    def _fit_partial_text(self, text: str) -> str:
        one_line = " ".join(text.split())
        if self.partial_font.measure(one_line) <= self.partial_max_width:
            return one_line
        suffix = one_line
        while suffix and self.partial_font.measure("..." + suffix) > self.partial_max_width:
            suffix = suffix[1:]
        return "..." + suffix

    def _set_waveform_visible(self, visible: bool) -> None:
        state = "normal" if visible else "hidden"
        for item in self.curves + self.tips:
            self.canvas.itemconfigure(item, state=state)

    def _show_partial(self, text: str, duration: int = 1800):
        self._leave_rest()      # there is nowhere to put text while resting
        self.partial_generation += 1
        generation = self.partial_generation
        fitted = self._fit_partial_text(text)
        self._set_waveform_visible(False)
        self.canvas.itemconfigure(self.partial_text, text=fitted, state="normal")
        self.canvas.itemconfigure(self.partial_bg, state="normal")
        self.canvas.tag_raise(self.partial_bg)
        self.canvas.tag_raise(self.partial_text)
        self.root.after(
            duration,
            lambda current=generation: self._hide_partial(current),
        )

    def _hide_partial(self, generation: int | None = None):
        if generation is not None and generation != self.partial_generation:
            return
        if generation is None:
            self.partial_generation += 1
        self.canvas.itemconfigure(self.partial_bg, state="hidden")
        self.canvas.itemconfigure(self.partial_text, state="hidden")
        self.amps = [0.0] * len(self.amps)
        self._redraw_curves()
        self._set_waveform_visible(True)

    def _poll(self):
        global runtime_ready, runtime_error, keyboard_generation
        keyboard_error = getattr(PLATFORM, "keyboard_error", lambda: None)()
        if runtime_ready and keyboard_error:
            runtime_ready = False
            runtime_error = "Keyboard monitoring failed: " + keyboard_error
            keyboard_generation += 1
            ui_events.put(("startup_error", runtime_error))
        try:
            while True:
                state = ui_events.get_nowait()
                if isinstance(state, tuple):
                    kind, text = state
                    if kind == "partial":
                        self._show_partial(text)
                    elif kind == "notice":
                        self._show_partial(text, 2600)
                    elif kind == "accuracy_changed":
                        self._show_partial(text, 2600)
                        if self.hub and self.hub.top.winfo_exists():
                            self.hub._update_accuracy_badge()
                    elif kind == "startup_error":
                        self._show_partial("Startup failed: " + text, 5000)
                        if self.hub and self.hub.top.winfo_exists():
                            self.hub.set_runtime_status(text, failed=True)
                    elif kind == "appearance":
                        # Saving Appearance restyles the live pill in place;
                        # nothing here needs the app restarted.
                        self._restyle(wave_style=text.get("wave_style"),
                                      theme=text.get("theme"),
                                      size=text.get("pill_size"))
                    elif kind == "pill_position" and text in self._anchors():
                        self.pos = text
                        self._save_pos()
                        self._place()
                    continue
                if state == "quit":
                    if TRAY:
                        TRAY.stop()
                    self.root.destroy()
                    os._exit(0)
                elif state == "hub":
                    self._open_hub()
                elif state == "ready":
                    if self.hub and self.hub.top.winfo_exists():
                        self.hub.set_runtime_status("Ready")
                    self._show("idle")
                elif state in self.DOTS:
                    if state == "idle":
                        self._hide_partial()
                    self._show(state)
                else:  # "hide"
                    self.root.withdraw()
                    self.state = None
                    set_tray_state("idle")
        except queue.Empty:
            pass
        self.root.after(self.POLL_MS, self._poll)

    def _open_hub(self):
        if self.hub is None or not self.hub.top.winfo_exists():
            self.hub = ModernHub(self.root, sys.modules[__name__])
        self.hub.show()

    def run(self):
        self.root.mainloop()


def initialize_runtime() -> None:
    global vad_enabled, ACTIVE_ENGINE, AUDIO_STREAM
    global runtime_ready, runtime_error
    runtime_ready = False
    runtime_error = ""
    try:
        ensure_assets()
        start_tray()
        if HISTORY_DAYS:
            removed = HISTORY.prune(int(HISTORY_DAYS))
            if removed:
                print("History retention removed %d old dictation(s)." % removed)
        print("Loading local speech model...")
        audio_loader = threading.Thread(target=load_audio_backend, daemon=True)
        audio_loader.start()
        ACTIVE_ENGINE = load_engine()
        print("Engine: %s" % ACTIVE_ENGINE.name)
        ACTIVE_ENGINE.transcribe(np.zeros(SAMPLE_RATE // 2, dtype=np.float32))
        print("Engine warmed up.")

        audio_loader.join()
        if sd is None:
            raise RuntimeError("Audio backend failed to load") from _audio_load_error

        AUDIO_STREAM = sd.InputStream(
            samplerate=SAMPLE_RATE, blocksize=BLOCK, channels=1,
            dtype="float32", callback=audio_callback, device=MICROPHONE,
        )
        AUDIO_STREAM.start()

        if os.path.exists(VAD_MODEL):
            vad_enabled = True
            threading.Thread(target=vad_worker, daemon=True).start()
            threading.Thread(target=transcriber_worker, daemon=True).start()
            print("Live transcription: on (speech is transcribed while you talk)")

        register_hotkeys()

        last_esc = [0.0]

        def on_esc():
            now = time.time()
            if now - last_esc[0] < 0.6:
                print("Bye!")
                ui_events.put("quit")
            last_esc[0] = now

        PLATFORM.add_hotkey("esc", on_esc)
        runtime_ready = True
        print("Ready. Hold or tap %s to dictate; %s = continuous; %s = pause. "
              "Esc twice to quit." % (
                  HOTKEY_LABEL, CONTINUOUS_LABEL, PAUSE_LABEL,
              ))
        ui_events.put("ready")
    except Exception as exc:
        if AUDIO_STREAM is not None:
            for action in (AUDIO_STREAM.stop, AUDIO_STREAM.close):
                try:
                    action()
                except Exception:
                    pass
            AUDIO_STREAM = None
        runtime_error = str(exc) or type(exc).__name__
        print("Startup failed: %s" % runtime_error)
        ui_events.put(("startup_error", runtime_error))


# ---------------------------------------------------------------- main

def main() -> None:
    # Status prints must stay ASCII. Under a redirected/piped stdout Windows
    # picks cp1252 (strict), so those chars raise UnicodeEncodeError and silently
    # kill the recording/finish worker threads. Force UTF-8 with replacement so a
    # print can never take a thread (and the dictation) down.
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    want_hub = "--hub" in sys.argv or OPEN_HUB
    if not ipc_server():
        # another copy is already running - ask it to show its Hub instead
        ipc_send("hub")
        print("Already running; opened the Hub in the existing instance.")
        return
    PLATFORM.set_dpi_awareness()
    overlay = Overlay()
    ui_events.put("loading")
    if want_hub:
        ui_events.put("hub")
    threading.Thread(target=initialize_runtime, daemon=True).start()
    overlay.run()  # the overlay owns the main thread (tkinter requirement)


if __name__ == "__main__":
    main()
