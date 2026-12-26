# Flow State release repairs

Reviewed 2026-12-24 and rerun 2026-12-26 UTC against main `0e6daa0621ddf0208fca12e0e6ca6ab18efc2e91`.
Candidate is the commit containing this report on `codex/flow-release-repairs`.
Scope is ordinary offline behavior on a clean profile. The two other
checkouts, real user data and desktop devices were left untouched.
The wargame method pairs each expected result with a failure trigger,
a cause to check, a response and a verification step. The checklist
score covers the test plan. Native release clearance is still open.

## Passes and results

Severity describes the original impact. Each row gives the expected result,
the failure that stops the pass and the corrective action taken.

| Pass | Expected and observed locally | Stop condition, cause and fix |
| --- | --- | --- |
| W1 Critical, startup | 4/4 simulated Windows and X11 starts reached Ready with a fresh or existing folder. Pillow reopened the generated tray icon. | If startup stops before model loading with a missing icon, create the profile directory before generating assets. |
| W2 High, interrupted speech | 12/12 dictation and continuous cases passed across completion, timeout and History failure with audio on or off. Late words remained in the old journal. | If a timeout finalizes partial text, the wait result was ignored. Check the result, retain unpaused audio when enabled and isolate the session until its final marker arrives. |
| W3 High, shortcuts | 7/7 simulated X11 key sequences invoked only the requested action. Delayed Alt at 350 and 490 ms selected command mode. A 600 ms hold stopped on release. | If a prefix starts dictation, defer it to release or the hold threshold. Cancel it for a longer chord and let a completed hold own the gesture. Preserve the audio lead-in. |
| W4 Medium, retry | 4/4 Hub cases passed. Success cleared Recovery. Busy editor, failed History and failed queue each kept the copy. | If a queued retry claims delivery, separate the queued result from a successful insert and History save. Retry from one place to avoid duplicate insertion. |
| W5 High, offline startup | The Windows spec selected only eight required model, token and license files. All five existing ONNX graphs loaded on CPU. An absent default failed locally. The Whisper test double received the offline flag. | If files are missing or empty, stop packaging. Include the named files, prefer the bundle, never switch engines silently and require a local Whisper model or cache. |
| W6 High, recording privacy | After saving and reloading the disabled setting, no new WAV appeared in Recovery or History. Text survived a failed write to History. | If audio survives with saving off, the recovery writer skipped the preference. Check it before writing any WAV. Keep existing files untouched. |

## Repeatable checks

Use a disposable copy with Python 3.12 and existing project dependencies.
Redirect home, app data and temporary paths into the copy. Leave display
access disabled. Use simulated keyboard, clipboard, audio and speech
backends. Abort on network or desktop access, writes outside the fixture,
lost text, overwritten newer input, duplicate actions or any failed check.

1. Use unittest to compare the release tests on main with the candidate.
   Run both `test_release` and `test_speech` on the candidate. The baseline
   must expose all six failures. Use the controlled clock and wait
   results in the tests so no real microphone or two-minute wait is needed.
2. Run the headless feature, runtime, platform, pill, shot, workbench,
   Linux safety and install-path tests. Exclude native desktop cases, real
   installers and out-of-scope path exercises. Check the 10 focused
   clipboard, focus, typing and correction cases separately. All 10 passed.
3. Compile the Python sources and Windows spec in memory, check the diff
   for whitespace errors and verify the other worktrees are unchanged.

The isolated runner substituted an unavailable clipboard dependency and
refused real desktop operations. The counts below include repeated subtests
in the baseline failure total. The focused checks overlap the larger run.
Five additional sequences using real timers and simulated keys passed.
Separate worker threads also drained late speech in both recording modes
without typing or writing a partial History entry after a simulated timeout.

```text
main + resumed tests   Ran 17 tests, errors 2 failures 25 external calls 0
interrupted edits      Ran 17 tests, errors 0 failures 6 external calls 0
before tail fix        Ran 2 tests, errors 0 failures 7 external calls 0
before timing guards   Ran 22 tests, errors 0 failures 7 external calls 0
before overlap         Ran 4 tests, errors 0 failures 1 external calls 0
before window/save fix Ran 25 tests, errors 0 failures 2 external calls 0
candidate              Ran 25 tests, errors 0 failures 0 external calls 0
selected suite         Ran 230 tests in 19.701s  OK
unexpected native boundary calls 0
In-memory compile OK 40
```

## Speech diagnosis and latency

**W7 High, capture and end of speech.** A simulated Stop or Pause during
meter calculation put the end marker ahead of the last accepted 100 ms
block. Start, Stop and Pause now share a short lock with the callback.
The meter runs outside it. Reused input buffers retained every sample in
both modes. A second test found that seven of eight block counts dropped
64 to 448 samples (4 to 28 ms) before the detector's final 512-sample
window. The worker now zero-pads just that window. The test verifies every
sample, the padding, a reset and a second empty flush. Neither issue
establishes why a particular paragraph was missed.

**W8 High, detector and recognition.** The accuracy-learning branch
`a91437e`, launch checkout `439006f`, X11 recovery `62ffffa` and main
`0e6daa0` had structurally identical Moonshine, callback, detector,
transcriber, splitter and ordinary Stop implementations. They used 16 kHz
mono, 1,600 samples per block, a 0.5 s lead-in, a 3.5 s segment limit and
a 45 s ordinary recording limit. The previous choice of English Base and
four threads stands. Keep corrections approval-only and the existing
12 corrected audio labels requirement for ranking alternative engines.

The local experiment used Windows Zira, eight fixed English paragraphs at
five speaking rates, CPU ONNX Runtime 1.29.0 and NumPy 2.5.1. Each prompt
was synthesized in memory. Silero scored 1,724 of 2,203 windows at or
above 0.5, 1,854 at 10% amplitude, 1,660 at 1% and zero on digital silence.
The library paragraph fell from 181 positive windows to 39 at 1%. These
are counts without labeled speech boundaries. They cannot measure recall.
Avoid a global threshold or gain change on this evidence.

| Direct Base decoding | First 118 words | Next 116 words | Errors / 234 | Word error rate |
| --- | ---: | ---: | ---: | ---: |
| Whole paragraphs | 0 | 0 | 0 | 0% |
| Whole at 1% amplitude | 0 | 0 | 0 | 0% |
| Fixed cuts every 3.5 s | 21 | 40 | 61 | 26.07% |
| Cut in the quietest 40 ms between 2.5 and 3.5 s | 5 | 8 | 13 | 5.56% |

Count substitutions, insertions and deletions on lowercase alphabetic
words. The fixed-cut run hit its token cap once on the library prompt.
All emitted tokens count, including repetitions. Both cut schedules skip
pieces under 250 ms as the worker does. A cached and uncached control
agreed on the first 2.5 s. The second set was added after the first trial.
The cut experiment tests sensitivity to word boundaries. Sherpa's actual
segmentation was unavailable. Neither cut schedule measures live app
accuracy. Trial quieter boundaries with the real detector before adopting
them. No human speech, personal history or competing product was used.

**W9 Medium, latency.** With the same last 3.5 s of each clip, four CPU
threads took 414.54 ms median and 761.07 ms p95 against 462.56 and
1,018.13 ms for two. Text matched in all 40 pairs. On the final piece
only, fixed cuts took 162.09 / 564.90 ms and quiet cuts 222.96 / 487.84 ms.
Fixed cuts skipped 10 of 40 tails under 250 ms. Quiet cuts skipped none.
That tradeoff and variable machine load rule out a speed claim for the
experimental split.

For ordinary dictation the final recognition request now precedes the
recovery WAV write. Text and audio use separate files. Delivery waits for
both operations. If a write or flush fails, the recovery guard preserves available data.
A failed continuous flush can expose its journal only after audio saving
finishes. The test below times Stop to a simulated insertion with a
10 s synthetic array, real temporary recovery files, a 50 ms worker,
mock focus, keyboard and History, three warmups and 40 trials per setting.
Results are milliseconds, median / nearest-rank p95. Run order was reversed
to check whether warmup alone accounted for the difference.

| Order | Audio setting | Main | Candidate |
| --- | --- | ---: | ---: |
| Main first | On | 76.56 / 85.52 | 51.63 / 52.66 |
| Main first | Off | 79.17 / 84.70 | 51.58 / 52.52 |
| Candidate first | On | 100.01 / 157.71 | 51.86 / 53.00 |
| Candidate first | Off | 97.24 / 193.40 | 51.81 / 52.60 |

Main still wrote recovery audio when saving was off. That baseline
includes the extra write fixed by W6. The On rows isolate the overlap
more closely.

An earlier in-memory harness also saw the median drop from 78.03 to 52.50
ms with saving on and 85.49 to 52.34 ms in reverse order. These are local
scheduling measurements. Hardware, real inference and actual insertion
are absent. They cannot be compared to historical native timings.

### Reproduce the measurements

In PowerShell 7 on Windows, use the repair checkout and an existing Python
3.12 interpreter with NumPy and Pillow. No administrator access is needed.
The speech check also needs ONNX Runtime, the local Zira Desktop voice and
the five existing model graphs with their token file. Set `$python` to the
absolute interpreter path, `$baseline` to a disposable source copy of main
at `0e6daa0` and `$models` to the local model directory. The timing tool
copies only five code files into its temporary directory. The speech tool
prints sample counts and hashes so changes to synthesis can be detected.

```powershell
& $python -I -B tools/stop_timing.py $baseline
& $python -I -B tools/stop_timing.py .
& $python -I -B tools/stop_timing.py .
& $python -I -B tools/stop_timing.py $baseline
& $python -I -B tools/synthetic_speech.py --models $models --powershell (Join-Path $PSHOME 'pwsh.exe') --rounds 5
```

## Independent challenge and remaining gates

Independent review found that a 300 ms shortcut delay still let a slow
command turn into a dictation tap. The new test failed twice with
`['dictate'] != ['command']`. Matching the half-second hold threshold fixed
both cases. A second timing check found that Recovery could offer a journal
while it was still receiving words. The Hub now excludes it until completion
or restart. If a worker never drains, restart is required to recover what
was saved. With audio off, unrecognized speech cannot be reconstructed.

The resumed review also found five timing problems. The tests forced a
timeout during modifier or clipboard delays, Stop during meter work, a
rejected start with a finished journal, an identical second window title
and a failed continuous flush during the WAV save. The first attempts
failed. After the fixes all five cases passed. The independent reviewer
returned PASS for the patched code and local evidence in a static review.
The reviewer did not execute the tests.

**RECON NEEDED** before release

- Start each actual package offline with empty app data. Run the frozen
  Windows check, confirm Ready, then dictate and recover a sample. Verify
  optional Whisper separately with a populated cache and an empty cache.
- On native Windows and Ubuntu X11, confirm actual tap, hold, command,
  pause and resume with the microphone and a disposable editor. Check that
  no words are lost, no input is overwritten and the clipboard is preserved.
- Repeat the stop-to-insert benchmark against the same baseline recordings
  and hardware. Hold release on a regression in the slowest 5% of stops.
  Measure memory during a long continuous recording with audio enabled.

These gates remain open. No installer, real user session, live microphone,
GUI, native input, deployment or competitor comparison was exercised.
Wargame checklist score is 8/8 for the plan and evidence boundaries.
