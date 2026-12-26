"""Audio-boundary tests with deterministic arrays. No microphone or profile."""
import queue
import threading
import unittest
from unittest import mock

import numpy as np

import flow


class CaptureTests(unittest.TestCase):
    def test_callback_preserves_all_samples_across_recording_modes(self):
        source = np.linspace(-0.1, 0.1, flow.BLOCK * 7, dtype=np.float32)
        for continuous in (False, True):
            with (self.subTest(continuous=continuous),
                  mock.patch.multiple(flow, recording=True, continuous_mode=continuous,
                                      continuous_paused=False, vad_enabled=True, SAVE_AUDIO=True,
                                      preroll=[], chunks=[], continuous_audio=[], vad_queue=queue.Queue()),
                  mock.patch.object(flow, "_update_spectrum")):
                for block in source.reshape(-1, flow.BLOCK, 1):
                    buffer = block.copy()
                    flow.audio_callback(buffer, len(buffer), None, None)
                    buffer.fill(0)  # device reuses the callback buffer
                delivered = [flow.vad_queue.get_nowait()[1] for _ in range(7)]
                recorded = flow.continuous_audio if continuous else flow.chunks
                np.testing.assert_array_equal(np.concatenate(delivered).ravel(), source)
                np.testing.assert_array_equal(np.concatenate(recorded).ravel(), source)

    def test_stop_or_pause_during_meter_work_cannot_overtake_audio(self):
        for continuous in (False, True):
            with (self.subTest(continuous=continuous),
                  mock.patch.multiple(flow, recording=True, continuous_mode=continuous,
                                      continuous_paused=False, continuous_resumed_at=0,
                                      vad_enabled=True, SAVE_AUDIO=True, ui_events=queue.Queue(),
                                      command_mode=False, command_selection="", delivery_keyboard_generation=0,
                                      preroll=[], chunks=[], continuous_audio=[], vad_queue=queue.Queue()),
                  mock.patch.object(flow, "beep"),
                  mock.patch.object(flow, "journal_audio") as save,
                  mock.patch.object(flow, "pending_flush", None),
                  mock.patch.object(flow, "recovery_failed", False),
                  mock.patch.object(threading.Event, "wait", return_value=False),
                  mock.patch.object(flow, "_update_spectrum") as meter):
                meter.side_effect = lambda _: flow.toggle_pause() if continuous else flow.stop_and_transcribe()
                block = np.full((flow.BLOCK, 1), 0.05, dtype=np.float32)
                flow.audio_callback(block, len(block), None, None)
                self.assertEqual([flow.vad_queue.get_nowait()[0] for _ in range(2)], ["audio", "flush"])
                if continuous:
                    np.testing.assert_array_equal(flow.continuous_audio[0], block)
                else:
                    np.testing.assert_array_equal(save.call_args.args[0], block.ravel())

    def test_final_decode_can_overlap_audio_save_but_delivery_waits_for_both(self):
        events = []
        done = threading.Event()
        with (mock.patch.multiple(flow, recording=True, continuous_mode=False, vad_enabled=True,
                                  partials=["example"], chunks=[np.zeros(flow.BLOCK, np.float32)],
                                  recovery_failed=False, pending_flush=None, ui_events=queue.Queue(),
                                  command_mode=False, command_selection="", delivery_keyboard_generation=0),
              mock.patch.object(flow, "beep"),
              mock.patch.object(flow, "finish_recovery"),
              mock.patch.object(flow, "finish_text", return_value="Example."),
              mock.patch.object(flow, "current_profile", return_value="default"),
              mock.patch.object(flow.threading, "Event", return_value=done),
              mock.patch.object(flow.vad_queue, "put", side_effect=lambda msg: events.append(msg[0])),
              mock.patch.object(flow, "journal_audio", side_effect=lambda _: events.append("save")),
              mock.patch.object(done, "wait", side_effect=lambda timeout: events.append("drained") or True),
              mock.patch.object(flow, "deliver_text", side_effect=lambda *a, **kw: events.append("insert"))):
            flow.stop_and_transcribe()
        self.assertEqual(events, ["flush", "save", "drained", "insert"])

    def test_unexpected_save_error_keeps_late_words_with_their_journal(self):
        with (mock.patch.multiple(flow, recording=True, continuous_mode=False, vad_enabled=True,
                                  chunks=[np.zeros(flow.BLOCK, np.float32)], recovery_session="original",
                                  recovery_failed=False, pending_flush=None, ui_events=queue.Queue(),
                                  command_mode=False, command_selection="", delivery_keyboard_generation=0,
                                  vad_queue=queue.Queue()),
              mock.patch.object(flow, "beep"),
              mock.patch.object(flow, "journal_audio", side_effect=RuntimeError("save failed")),
              mock.patch.object(flow, "deliver_text") as insert):
            with self.assertRaisesRegex(RuntimeError, "save failed"):
                flow.stop_and_transcribe()
            kind, end = flow.vad_queue.get_nowait()
            self.assertEqual(kind, "flush")
            self.assertIs(flow.pending_flush, end)
            self.assertTrue(flow._still_finishing())
            self.assertEqual(flow.recovery_session, "original")
            end.set()
            self.assertFalse(flow._still_finishing())
            self.assertIsNone(flow.recovery_session)
            insert.assert_not_called()

    def test_flush_keeps_final_samples_and_never_replays_them(self):
        for count in range(1, 9):
            with self.subTest(blocks=count):
                samples = np.linspace(-0.1, 0.1, flow.BLOCK * count, dtype=np.float32)
                vad = mock.Mock()
                vad.empty.return_value = True
                vad.is_speech_detected.return_value = False
                end = threading.Event()
                messages = [("audio", b) for b in samples.reshape(-1, flow.BLOCK, 1)]
                messages.extend([("flush", end), ("reset",), ("flush", threading.Event()),
                                 KeyboardInterrupt])
                with (mock.patch.object(flow, "create_vad", return_value=vad),
                      mock.patch.object(flow, "seg_queue", queue.Queue()),
                      mock.patch.object(flow.vad_queue, "get", side_effect=messages),
                      self.assertRaises(KeyboardInterrupt)):
                    flow.vad_worker()
                frames = [c.args[0] for c in vad.accept_waveform.call_args_list]
                self.assertTrue(all(len(frame) == 512 for frame in frames))
                padded = np.concatenate(frames)
                self.assertEqual(len(padded), (len(samples) + 511) // 512 * 512)
                np.testing.assert_array_equal(padded[:len(samples)], samples)
                self.assertFalse(padded[len(samples):].any())
