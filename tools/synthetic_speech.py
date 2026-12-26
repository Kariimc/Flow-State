"""Offline stage measurements. Windows Zira only, no microphone or saved speech.

This is a direct ONNX experiment. The cut schedules are controlled proxies,
not a reimplementation of Sherpa's segmenter or a stop-to-insert benchmark.
"""
import argparse
import base64
import hashlib
import json
import math
import os
from pathlib import Path
import re
import statistics
import subprocess
import time

import numpy as np
import onnxruntime as ort


RATE = 16000
SCRIPTS = [
    ("garden", 0,
     "We walked through the garden in the early morning. The leaves were wet and "
     "the path was quiet. I took a picture of the flowers before we went home."),
    ("meeting", 1,
     "Please move the meeting to Friday afternoon and send a copy of the report "
     "to the whole team. We can review the changes together before we leave for the weekend."),
    ("train", 0,
     "After lunch we decided to take the train to the other side of town because "
     "the roads were busy and the weather was getting worse. We arrived just before the rain."),
    ("kitchen", -1,
     "I put the bread on the table and made a cup of tea. After breakfast I opened "
     "the window and listened to the birds singing in the trees."),
    # Second set reserved until after the first comparison.
    ("library", 2,
     "The library will open an hour early tomorrow so everyone can return their "
     "books before work. I plan to borrow a new story and read it on the bus."),
    ("trip", -2,
     "We packed a blue jacket and a pair of walking shoes for our trip. My brother "
     "brought a map and a small camera to take pictures along the way."),
    ("repair", 0,
     "Call the repair shop this morning and ask when the car will be ready. If "
     "they need another day we can take the bus to school and walk back home."),
    ("park", 1,
     "Every Sunday the farmers bring fresh fruit and vegetables to the park near "
     "our house. This week I bought apples and pears and shared them with my neighbors."),
]


def synthesize(text, rate, shell):
    """Render fixed, public test sentences to memory with no audio device."""
    command = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$s = [System.Speech.Synthesis.SpeechSynthesizer]::new()
$stream = [IO.MemoryStream]::new()
try {
    $s.SetOutputToNull()
    $s.SelectVoice('Microsoft Zira Desktop')
    $s.Rate = [int]$env:FLOW_TEST_RATE
    $fmt = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(16000,
        [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
        [System.Speech.AudioFormat.AudioChannel]::Mono)
    $s.SetOutputToAudioStream($stream, $fmt)
    $s.Speak($env:FLOW_TEST_SENTENCE)
    $s.SetOutputToNull()
    [Console]::Write([Convert]::ToBase64String($stream.ToArray()))
} finally {
    $s.Dispose()
    $stream.Dispose()
}
"""
    data = subprocess.check_output(
        [str(shell), "-NoProfile", "-NonInteractive", "-Command", command],
        env=dict(os.environ, FLOW_TEST_SENTENCE=text, FLOW_TEST_RATE=str(rate)),
        timeout=30, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    raw = base64.b64decode(data, validate=True)
    if not raw or len(raw) % 2:
        raise ValueError("Expected mono signed 16-bit PCM at 16 kHz")
    return np.frombuffer(raw, "<i2").astype(np.float32) / 32768


def graph(path, threads):
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    session = ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
    keys = [item.name for item in session.get_inputs()]
    return lambda *args: session.run(None, dict(zip(keys, args, strict=True)))


class Moonshine:
    """Greedy decode of the four bundled English Base graphs."""
    def __init__(self, root, threads):
        model = root / "sherpa-onnx-moonshine-base-en-int8"
        self.capped = 0
        self.tokens = {}
        for line in (model / "tokens.txt").read_text("utf8").split("\n"):
            if line:
                token, index = line.rsplit("\t", 1)
                self.tokens[int(index)] = token
        self.pre, self.enc, self.first, self.cached = (
            graph(model / (name + ".onnx"), threads)
            for name in ("preprocess", "encode.int8", "uncached_decode.int8", "cached_decode.int8")
        )

    def decode(self, samples, *, cached=True):
        x = self.pre(samples[None, :])[0]
        encoded = self.enc(x, np.array([x.shape[1]], np.int32))[0]
        ids = [1]
        state = []
        for _ in range(10 + math.ceil(8 * len(samples) / RATE)):
            use_cache = cached and len(ids) > 1
            inputs = np.array([ids[-1:] if use_cache else ids], np.int32)
            length = np.array([len(ids)], np.int32)
            if use_cache:
                logits, *state = self.cached(inputs, encoded, length, *state)
            else:
                logits, *state = self.first(inputs, encoded, length)
            token = int(logits[0, -1].argmax())
            if token == 2:
                break
            ids.append(token)
        else:
            # Keep all emitted tokens in the error score, including repetitions.
            self.capped += 1
        return "".join(self.tokens[i] for i in ids[1:]).replace("▁", " ").strip()


def speech_windows(detector, samples):
    # Each paragraph starts with fresh recurrent state. Pad only the final window.
    h = c = np.zeros((2, 1, 64), np.float32)
    probabilities = []
    for block in np.pad(samples, (0, -len(samples) % 512)).reshape(-1, 512):
        prob, h, c = detector(block[None, :], h, c)
        probabilities.append(float(prob.item()))
    return np.array(probabilities)


def words(text):
    return re.findall("[a-z]+", text.lower())


def errors(ref, hyp):
    row = list(range(len(hyp) + 1))
    for i, expected in enumerate(ref, 1):
        new = [i]
        for j, got in enumerate(hyp, 1):
            new.append(min(row[j] + 1, new[-1] + 1, row[j - 1] + (expected != got)))
        row = new
    return row[-1]


def timings(values):
    return dict(n=len(values), median_ms=round(statistics.median(values), 2),
                p95_ms=round(sorted(values)[math.ceil(len(values) * .95) - 1], 2))


def parts(samples, align):
    """A controlled cut at 3.5 s or in quiet audio between 2.5 and 3.5 s."""
    cap = int(3.5 * RATE)
    while len(samples) > cap:
        end = cap
        if align:
            first = cap - RATE
            frames = samples[first:cap].reshape(-1, 640)
            energy = np.mean(frames ** 2, axis=1)
            end = first + int(np.argmin(energy)) * 640 + 320
        yield samples[:end]
        samples = samples[end:]
    yield samples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--powershell", type=Path, required=True, help="Full path to PowerShell 7")
    parser.add_argument("--rounds", type=int, default=5, choices=range(1, 21))
    args = parser.parse_args()
    fixtures = [(name, words(text), synthesize(text, rate, args.powershell))
                for name, rate, text in SCRIPTS]
    total = sum(len(ref) for _, ref, _ in fixtures)
    print(json.dumps(dict(onnxruntime=ort.__version__, numpy=np.__version__, words=total,
                          clips=[(name, len(a), hashlib.sha256(a.tobytes()).hexdigest()[:16])
                                 for name, _, a in fixtures])), flush=True)
    detector = graph(args.models / "silero_vad.onnx", 1)
    for scale in (1.0, .01, .1, 0.0):
        windows = [speech_windows(detector, a * scale) for _, _, a in fixtures]
        positive = [int((p >= .5).sum()) for p in windows]
        print(json.dumps(dict(gain=scale, windows=sum(map(len, windows)),
                              speech_windows=sum(positive), per_clip=positive)), flush=True)
    baseline = Moonshine(args.models, 4)
    check = fixtures[0][2][:40000]
    text = baseline.decode(check)
    if not text or text != baseline.decode(check, cached=False) or baseline.capped:
        raise RuntimeError("Cached decode disagreed with the uncached control")
    for mode in ("whole", "fixed", "quiet", "quiet_input"):
        counts = []
        capped = {}
        for name, ref, samples in fixtures:
            before = baseline.capped
            if mode in ("whole", "quiet_input"):
                chunks = [samples if mode == "whole" else samples * .01]
            else:
                chunks = parts(samples, mode == "quiet")
            transcript = " ".join(baseline.decode(p) for p in chunks if len(p) >= RATE // 4)
            counts.append(errors(ref, words(transcript)))
            if baseline.capped != before:
                capped[name] = baseline.capped - before
        print(json.dumps(dict(mode=mode, errors=counts, total_errors=sum(counts), capped=capped,
                              wer_percent=round(100 * sum(counts) / total, 2))), flush=True)

    # Compare equal work. Alternate the order on each clip to limit timing bias.
    engines = {4: baseline, 2: Moonshine(args.models, 2)}
    durations = {n: [] for n in engines}
    for engine in engines.values():
        engine.decode(check)
        engine.capped = 0
    for run in range(args.rounds):
        for index, (_, _, samples) in enumerate(fixtures):
            segment = samples[-int(RATE * 3.5):]
            outputs = []
            for n in ((4, 2) if (run + index) % 2 else (2, 4)):
                start = time.perf_counter()
                outputs.append(engines[n].decode(segment))
                durations[n].append((time.perf_counter() - start) * 1000)
            if outputs[0] != outputs[1]:
                raise ValueError("Thread comparison changed decoded text")
    for n, values in durations.items():
        print(json.dumps(dict(threads=n, capped=engines[n].capped, **timings(values))))

    # Only the final chunk is timed. Real backlog, user input and paste are excluded.
    tails = {mode: [list(parts(a, mode == "quiet"))[-1] for _, _, a in fixtures]
             for mode in ("fixed", "quiet")}
    elapsed = {mode: [] for mode in tails}
    capped = dict.fromkeys(tails, 0)
    for run in range(args.rounds):
        for index in range(len(fixtures)):
            for mode in (("fixed", "quiet") if (run + index) % 2 else ("quiet", "fixed")):
                segment = tails[mode][index]
                before = baseline.capped
                start = time.perf_counter()
                if len(segment) >= RATE // 4:
                    baseline.decode(segment)
                elapsed[mode].append((time.perf_counter() - start) * 1000)
                capped[mode] += baseline.capped - before
    for mode, values in elapsed.items():
        print(json.dumps(dict(final_chunk=mode, capped=capped[mode],
                              skipped=sum(len(a) < RATE // 4 for a in tails[mode]) * args.rounds,
                              **timings(values))))


if __name__ == "__main__":
    main()
