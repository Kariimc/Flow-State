"""Time Stop to simulated insertion with a 50 ms worker and real temporary recovery files.

Run as a standalone Python process on Windows. Pass the source root of a
trusted Flow State checkout. No user profile, speech files or devices are needed.
"""
import argparse
import contextlib
import io
import os
from pathlib import Path
import queue
import shutil
import statistics
import sys
import tempfile
import threading
import time
from types import ModuleType, SimpleNamespace

import numpy as np


def measure(flow):
    flow.ui_events = queue.Queue()
    flow.vad_queue = queue.Queue()
    flow.chunks = list(np.linspace(-.05, .05, 160000, dtype=np.float32).reshape(-1, 1600, 1))
    flow.ACTIVE_ENGINE = SimpleNamespace(name="fixture")
    flow.vad_enabled = True
    flow.command_mode = flow.continuous_mode = False
    flow.beep = lambda **kw: None
    flow.log_history = lambda *a, **kw: {"id": "simulated"}
    flow.current_profile = lambda: "default"
    flow.start_correction_watch = lambda *a: None
    flow.active_window_info = lambda: dict(process="editor", title="bench", hwnd=42)
    flow.delivery_target = flow.active_window_info()
    markers = []

    def insert(text, **kwargs):
        markers.append((time.perf_counter_ns(), text))
        return time.time()

    flow.inject = insert
    warm, rounds = 3, 40

    def worker():
        for _ in range(2 * (warm + rounds)):
            kind, end = flow.vad_queue.get(timeout=10)
            if kind != "flush":
                raise RuntimeError("Unexpected input to timed worker")
            time.sleep(.05)
            flow.partials.append("hello world")
            end.set()

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    samples = {True: [], False: []}
    for i in range(warm + rounds):
        for save in ((True, False) if i % 2 else (False, True)):
            flow.SAVE_AUDIO = save
            flow.begin_recovery("default", "dictation")
            if not flow.recovery_session:
                raise RuntimeError("Temporary recovery journal unavailable")
            flow.recording = True
            flow.partials.clear()
            markers.clear()
            with contextlib.redirect_stdout(io.StringIO()):
                start = time.perf_counter_ns()
                flow.stop_and_transcribe()
            if (len(markers) != 1 or "hello world" not in markers[0][1].lower()
                    or flow.recovery_failed or flow.recovery_session or flow.RECOVERY.orphans()):
                raise RuntimeError("Invalid insertion or unfinished recovery")
            if i >= warm:
                samples[save].append((markers[0][0] - start) / 1e6)
    thread.join(2)
    if thread.is_alive():
        raise RuntimeError("Timing worker did not drain")
    for save, values in samples.items():
        print("save", save, "n", len(values), "median/p95 ms",
              round(statistics.median(values), 2), round(sorted(values)[37], 2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    if sys.platform != "win32" or getattr(sys, "frozen", False) or "flow" in sys.modules:
        parser.error("Use a fresh Windows Python process")
    with tempfile.TemporaryDirectory(prefix="flow-stop-") as tmp:
        root = Path(tmp).resolve()
        for name in ("flow", "flow_platform", "flow_features", "flow_pill", "flow_hub"):
            shutil.copyfile(args.source / (name + ".py"), root / (name + ".py"))
        for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"):
            os.environ[key] = str(root)
        sys.path.insert(0, str(root))
        sys.modules["pyperclip"] = ModuleType("pyperclip")
        import flow
        if Path(flow.BASE_DIR).resolve() != root:
            raise RuntimeError("Unexpected data folder")
        measure(flow)


if __name__ == "__main__":
    main()
