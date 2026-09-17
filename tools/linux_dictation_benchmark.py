"""Saved public audio -> production recognizer/injection -> real GTK editor.

Run only on a disposable desktop with FLOW_TESTS_MAY_USE_THE_SCREEN=1.
The editor writes its actual buffer, independently of the injected payload.
"""
import argparse
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import time


def editor(path):
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import GLib, Gtk
    window = Gtk.Window(title="Flow State private dictation benchmark")
    field = Gtk.TextView()
    window.add(field)
    window.set_default_size(640, 300)
    buffer = field.get_buffer()

    def save(*_):
        path.write_text(buffer.get_text(*buffer.get_bounds(), True), encoding="utf-8")

    def command(*_):
        line = sys.stdin.readline().strip()
        if line != "clear":
            Gtk.main_quit()
            return False
        buffer.set_text("")
        save()
        window.present()
        field.grab_focus()
        print("ready", flush=True)
        return True

    buffer.connect("changed", save)
    window.connect("destroy", Gtk.main_quit)
    GLib.io_add_watch(sys.stdin, GLib.IO_IN | GLib.IO_HUP, command)
    window.show_all()
    Gtk.main()


def benchmark(audio_paths, model, rounds):
    if not 1 <= rounds <= 50:
        raise ValueError("rounds must be between 1 and 50")
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import flow
    from flow_features import read_wav
    flow.MOONSHINE_DIR = str(model.resolve())
    engine = flow.MoonshineEngine()
    engine.transcribe(flow.np.zeros(flow.SAMPLE_RATE // 2, dtype=flow.np.float32))
    flow.INJECTION = "paste"
    results = []
    with tempfile.TemporaryDirectory(prefix="flow-benchmark-") as directory:
        saved = Path(directory) / "editor.txt"
        process = subprocess.Popen([sys.executable, __file__, "--editor", str(saved)],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            for audio_path in audio_paths:
                audio = read_wav(audio_path)[-int(3.5 * flow.SAMPLE_RATE):]
                for index in range(rounds):
                    process.stdin.write("clear\n")
                    process.stdin.flush()
                    if not select.select([process.stdout], [], [], 5)[0] or process.stdout.readline().strip() != "ready":
                        raise RuntimeError("Private editor did not become ready")
                    deadline = time.monotonic() + 3
                    while "private dictation benchmark" not in flow.active_window_info().get("title", ""):
                        if time.monotonic() >= deadline:
                            raise RuntimeError("Private editor did not receive focus")
                        time.sleep(0.01)
                    started = time.perf_counter()
                    text = flow.finish_text(engine.transcribe(audio), "default")
                    recognized = time.perf_counter()
                    if not text:
                        raise RuntimeError("No speech recognized")
                    flow.inject(text, trailing_space=False)
                    deadline = time.monotonic() + 5
                    actual = saved.read_text(encoding="utf-8")
                    while actual != text:
                        if time.monotonic() >= deadline:
                            raise AssertionError(
                                "Real editor text differs from recognition: expected %r, got %r"
                                % (text, actual)
                            )
                        time.sleep(0.002)
                        actual = saved.read_text(encoding="utf-8")
                    finished = time.perf_counter()
                    results.append({"file": audio_path.name, "round": index + 1,
                                    "text": text, "recognition_ms": (recognized-started)*1000,
                                    "delivery_ms": (finished-recognized)*1000,
                                    "total_ms": (finished-started)*1000})
        finally:
            if process.poll() is None:
                process.stdin.write("quit\n")
                process.stdin.flush()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    process.wait(timeout=3)
            process.stdin.close()
            process.stdout.close()
    values = [row["total_ms"] for row in results]
    return {"environment": "isolated Linux desktop, CPU saved-audio tail, exact GTK buffer",
            "median_ms": float(flow.np.median(values)),
            "p95_ms": float(flow.np.percentile(values, 95)), "samples": results}


if __name__ == "__main__":
    if not sys.platform.startswith("linux") or os.environ.get("FLOW_TESTS_MAY_USE_THE_SCREEN") != "1":
        raise SystemExit("Requires an explicitly isolated Linux desktop")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--editor", type=Path)
    parser.add_argument("--audio", action="append", type=Path)
    parser.add_argument("--model-dir", type=Path)
    parser.add_argument("--rounds", type=int, default=5)
    args = parser.parse_args()
    if args.editor:
        editor(args.editor)
    elif args.audio and args.model_dir:
        print(json.dumps(benchmark(args.audio, args.model_dir, args.rounds), indent=2))
    else:
        parser.error("--audio and --model-dir are required")
