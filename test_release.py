"""Headless release checks. No devices, downloads, installs or real profiles."""
import os
import queue
import runpy
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
from PIL import Image

import flow
import flow_hub
from flow_platform import LinuxX11Platform


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_fresh_profile_builds_readable_tray_before_startup(self):
        folder = self.root / "models"
        with (mock.patch.multiple(flow, TRAY_ICON_FILE=str(folder / "tray.ico"),
                                  ICON_FILE=str(folder / "app.ico")),
              mock.patch.object(flow, "make_cues"), mock.patch.object(flow, "make_icon")):
            flow.ensure_assets()
            with Image.open(flow.TRAY_ICON_FILE) as image:
                image.load()

    def test_windows_bundle_carries_only_required_model_files(self):
        model = "sherpa-onnx-moonshine-base-en-int8"
        required = {model + "/" + f for f in (
            "preprocess.onnx", "encode.int8.onnx", "cached_decode.int8.onnx",
            "uncached_decode.int8.onnx", "tokens.txt", "LICENSE",
        )} | {"silero_vad.onnx", "SILERO_LICENSE"}
        for name in required | {"flow.ico", model + "/extra.wav"}:
            path = self.root / "models" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"fixture")
        spec = Path(__file__).parent / "packaging" / "flow-state.spec"
        analysis = mock.Mock(side_effect=StopIteration)
        env = {"SPECPATH": str(self.root / "packaging"), "Analysis": analysis}
        with self.assertRaises(StopIteration):
            runpy.run_path(str(spec), init_globals=env)
        files = {Path(dst, Path(src).name).as_posix()
                 for src, dst in analysis.call_args.kwargs["datas"]
                 if Path(dst).parts[:1] == ("models",)}
        self.assertEqual(files, {"models/" + name for name in required})
        (self.root / "models/silero_vad.onnx").unlink()
        with self.assertRaisesRegex((FileNotFoundError, RuntimeError), "silero_vad"):
            runpy.run_path(str(spec), init_globals=env)

    def test_missing_default_never_switches_engines(self):
        with (mock.patch.multiple(flow, ENGINE="moonshine", MOONSHINE_DIR=str(self.root / "absent")),
              mock.patch.object(flow, "WhisperEngine") as other):
            with self.assertRaisesRegex(RuntimeError, "Moonshine"):
                flow.load_engine()
            other.assert_not_called()

    def test_missing_whisper_stays_offline_with_clear_remedy(self):
        fake = mock.Mock()
        fake.WhisperModel.side_effect = OSError("empty cache")
        with mock.patch.dict(sys.modules, {"faster_whisper": fake}):
            with self.assertRaisesRegex(RuntimeError, "Moonshine"):
                flow.WhisperEngine()

    def test_whisper_never_requests_an_online_model(self):
        fake = mock.Mock()
        with (mock.patch.dict(sys.modules, {"faster_whisper": fake}),
              mock.patch.dict(os.environ, {"FLOW_STATE_INSTALLED": "0"})):
            flow.WhisperEngine()
        self.assertIs(fake.WhisperModel.call_args.kwargs.get("local_files_only"), True)

    def test_audio_off_keeps_text_only_even_on_failure(self):
        recovery = flow.RecoveryJournal(self.root)
        with mock.patch.multiple(flow, SAVE_AUDIO=False, RECOVERY=recovery,
                                 recovery_session=None, recovery_failed=False):
            flow.begin_recovery("default", "dictation")
            flow.journal_partial("keep text")
            flow.journal_audio(np.zeros(8000, dtype=np.float32))
            flow.finish_recovery(False)
        self.assertEqual(recovery.orphans()[0]["text"], "keep text")
        self.assertFalse(list(self.root.rglob("*.wav")))

    def test_text_recovery_queued_is_not_delivered(self):
        recovery = flow.RecoveryJournal(self.root)
        sid = recovery.begin()
        recovery.append(sid, "retry me")
        hub = object.__new__(flow_hub.Hub)
        hub.app = flow
        hub._selected_recovery = lambda: recovery.orphans()[0]
        hub.top = SimpleNamespace(withdraw=lambda: None, after=lambda ms, fn: fn())
        hub.status, hub.colors = mock.Mock(), {"brand": "test"}
        hub.flash, hub.show = mock.Mock(), mock.Mock()
        hub.post_ui = lambda fn: fn()
        delivery = flow.DeliveryQueue(self.root)
        with (mock.patch.multiple(flow, RECOVERY=recovery, DELIVERY=delivery,
                                  HISTORY=flow.HistoryStore(self.root), ui_events=queue.Queue()),
              mock.patch.object(flow, "active_window_info", return_value={"process": "editor"}),
              mock.patch.object(flow, "inject", side_effect=OSError("busy")),
              mock.patch.object(flow_hub.messagebox, "askyesno", return_value=True),
              mock.patch.object(flow_hub.threading, "Thread",
                                side_effect=lambda target, daemon: SimpleNamespace(start=target))):
            hub.retry_recovery()
        self.assertEqual(delivery.read()[0]["text"], "retry me")
        self.assertEqual(len(recovery.orphans()), 1)
        self.assertIn("queue", hub.flash.call_args.args[0].lower())
        self.assertNotIn("delivered", hub.flash.call_args.args[0].lower())

    def test_pending_continuous_audio_includes_unprocessed_blocks(self):
        with (mock.patch.multiple(flow, recording=True, continuous_mode=True,
                                  continuous_paused=False, SAVE_AUDIO=True,
                                  vad_enabled=True, continuous_audio=[], preroll=[],
                                  vad_queue=queue.Queue()),
              mock.patch.object(flow, "_update_spectrum")):
            block = np.zeros((flow.BLOCK, 1), np.float32)
            flow.audio_callback(block, len(block), None, None)
            flow.continuous_paused = True
            flow.audio_callback(block, len(block), None, None)
            self.assertEqual(sum(b.size for b in flow.continuous_audio), len(block))

    def test_statistics_only_count_actual_recovery_deliveries(self):
        history = flow.HistoryStore(self.root)
        delivery = flow.DeliveryQueue(self.root)
        with (mock.patch.multiple(flow, HISTORY=history, DELIVERY=delivery, ui_events=queue.Queue()),
              mock.patch.object(flow, "focus_delivery_target", return_value=True),
              mock.patch.object(flow, "active_window_info", return_value={"process": "editor"}),
              mock.patch.object(flow, "remember_insertion"),
              mock.patch.object(flow, "inject") as insert):
            insert.side_effect = OSError("busy")
            for i in range(2):
                flow.deliver_text("retry", source="recovery")
            with mock.patch.object(delivery, "add", side_effect=OSError("disk full")):
                flow.deliver_text("retry", source="recovery")
            self.assertEqual(len(delivery.read()), 2)
            self.assertEqual(history.stats()["recovered_sessions"], 0)
            insert.side_effect = None
            self.assertTrue(flow.retry_queued_delivery(delivery.read()[0]))
            self.assertEqual(history.stats()["recovered_sessions"], 1)

    def test_failed_flush_cannot_overtake_speech_in_the_queue(self):
        done = threading.Event()
        vad = mock.Mock()
        vad.flush.side_effect = RuntimeError("flush failed")
        segments = queue.Queue()
        segments.put(("seg", np.zeros(16000, dtype=np.float32)))
        with (mock.patch.multiple(flow, seg_queue=segments, recovery_failed=False,
                                  vad_queue=mock.Mock(), ui_events=queue.Queue(),
                                  partials=[], continuous_mode=False),
              mock.patch.object(flow, "create_vad", return_value=vad),
              mock.patch.object(flow, "journal_partial") as journal,
              mock.patch.object(flow, "ACTIVE_ENGINE", SimpleNamespace(transcribe=lambda a: "late"))):
            flow.vad_queue.get.side_effect = [("flush", done), KeyboardInterrupt]
            with self.assertRaises(KeyboardInterrupt):
                flow.vad_worker()
            self.assertFalse(done.is_set())
            first, end = segments.get_nowait(), segments.get_nowait()
            with (mock.patch.object(segments, "get", side_effect=[first, end, KeyboardInterrupt]),
                  self.assertRaises(KeyboardInterrupt)):
                flow.transcriber_worker()
            journal.assert_called_once_with("late")
            self.assertTrue(done.is_set())

    def test_timeout_during_cleanup_cannot_deliver_to_a_new_target(self):
        def clean(*args):
            flow.pending_flush = threading.Event()
            flow.continuous_mode = False
            return "Late."

        with (mock.patch.multiple(flow, continuous_mode=True, continuous_original_text=[],
                                  continuous_final_text=[], continuous_audio=[],
                                  ACTIVE_ENGINE=SimpleNamespace(transcribe=lambda a: "late")),
              mock.patch.object(flow, "pending_flush", None, create=True),
              mock.patch.object(flow, "current_profile", return_value="default"),
              mock.patch.object(flow, "active_window_info", return_value={"process": "new"}),
              mock.patch.object(flow, "finish_text", side_effect=clean),
              mock.patch.object(flow, "journal_partial") as journal,
              mock.patch.object(flow, "deliver_text") as deliver,
              mock.patch.object(flow.seg_queue, "get", side_effect=[
                  ("seg", np.zeros(16000, dtype=np.float32)), KeyboardInterrupt])):
            with self.assertRaises(KeyboardInterrupt):
                flow.transcriber_worker()
            journal.assert_called_once_with("late")
            deliver.assert_not_called()
            self.assertEqual(flow.continuous_final_text, [])

    def test_live_piece_checks_timeout_after_wait_and_clipboard_work(self):
        original = {"process": "editor", "title": "first", "hwnd": 1}
        for stage in ("wait", "copy", "fallback", "focus", "same title"):
            with (self.subTest(stage=stage),
                  mock.patch.multiple(flow, pending_flush=None, INJECTION="paste",
                                      _clipboard_restore_original=None, ui_events=queue.Queue()),
                  mock.patch.object(flow, "active_window_info", return_value=original) as window,
                  mock.patch.object(flow, "wait_for_modifiers_released") as wait,
                  mock.patch.object(flow.PLATFORM, "is_pressed", return_value=False),
                  mock.patch.object(flow.PLATFORM, "name", "windows"),
                  mock.patch.object(flow, "clipboard_sequence", return_value=None),
                  mock.patch.object(flow.pyperclip, "paste", return_value="old"),
                  mock.patch.object(flow.pyperclip, "copy") as copy,
                  mock.patch.object(flow.PLATFORM, "write_keys") as write,
                  mock.patch.object(flow.PLATFORM, "send_keys") as send,
                  mock.patch.object(flow, "remember_insertion") as remember,
                  mock.patch.object(flow, "protect_delivery") as protect):
                def interrupt(*args):
                    if stage not in ("focus", "same title"):
                        flow.pending_flush = threading.Event()
                    if stage == "same title":
                        window.return_value = dict(original, hwnd=2)
                    elif stage == "focus":
                        window.return_value = {"process": "other"}
                    if stage == "fallback":
                        raise OSError("clipboard busy")
                if stage in ("wait", "focus"):
                    wait.side_effect = interrupt
                else:
                    copy.side_effect = interrupt
                flow.deliver_text("late", target=original, source="continuous", persist_history=False)
                send.assert_not_called()
                write.assert_not_called()
                remember.assert_not_called()
                if stage in ("wait", "focus"):
                    copy.assert_not_called()
                if stage in ("focus", "same title"):
                    protect.assert_called_once()
                else:
                    protect.assert_not_called()

    def test_continuous_recovery_hidden_during_audio_save_after_failed_flush(self):
        recovery = flow.RecoveryJournal(self.root)
        sid = recovery.begin()
        recovery.append(sid, "saved")
        hub = object.__new__(flow_hub.Hub)
        hub.app = flow
        seen = []
        done = threading.Event()
        save = flow.journal_audio

        def fail_flush(msg):
            self.assertEqual(msg, ("flush", done))
            done.flush_failed = True
            done.set()

        def save_audio(audio):
            seen.extend(hub._recovery_rows())
            return save(audio)

        with (mock.patch.multiple(flow, RECOVERY=recovery, recovery_session=sid, pending_flush=None,
                                  recovery_failed=False, recording=True, continuous_mode=True,
                                  continuous_paused=False, continuous_active_elapsed=1.0,
                                  continuous_resumed_at=0, SAVE_AUDIO=True, vad_enabled=True,
                                  continuous_audio=[np.zeros(1600, np.float32)], ui_events=queue.Queue(),
                                  continuous_final_text=["saved"], continuous_original_text=["saved"]),
              mock.patch.object(flow, "beep"),
              mock.patch.object(flow, "journal_audio", side_effect=save_audio),
              mock.patch.object(flow.vad_queue, "put", side_effect=fail_flush),
              mock.patch.object(flow.threading, "Event", return_value=done)):
            flow._end_continuous()
            self.assertEqual(seen, [])
            row, = hub._recovery_rows()
            self.assertEqual(row["id"], sid)
            self.assertTrue(Path(row["audio_path"]).is_file())

    def test_busy_start_cannot_hide_a_finished_journal(self):
        recovery = flow.RecoveryJournal(self.root)
        sid = recovery.begin()
        recovery.append(sid, "last phrase")
        done = threading.Event()
        done.set()
        hub = object.__new__(flow_hub.Hub)
        hub.app = flow
        with mock.patch.multiple(flow, RECOVERY=recovery, recovery_session=sid, pending_flush=done,
                                 busy=threading.Lock(), ui_events=queue.Queue()):
            with flow.busy:
                flow.start_recording()
                self.assertEqual([r["id"] for r in hub._recovery_rows()], [sid])
            self.assertFalse(flow._still_finishing())
            self.assertIsNone(flow.recovery_session)
            self.assertEqual([r["id"] for r in hub._recovery_rows()], [sid])

    def test_failed_processing_releases_saved_words_to_the_hub(self):
        recovery = flow.RecoveryJournal(self.root)
        sid = recovery.begin()
        recovery.append(sid, "saved")
        with (mock.patch.multiple(flow, recording=True, RECOVERY=recovery, recovery_session=sid,
                                  command_mode=False, command_selection="", vad_enabled=False,
                                  chunks=[np.zeros(16000, dtype=np.float32)], SAVE_AUDIO=False,
                                  delivery_keyboard_generation=0, ui_events=queue.Queue()),
              mock.patch.object(flow, "beep"),
              mock.patch.object(flow, "ACTIVE_ENGINE", mock.Mock()) as engine):
            engine.transcribe.side_effect = RuntimeError("transcription failed")
            with self.assertRaises(RuntimeError):
                flow.stop_and_transcribe()
            self.assertIsNone(flow.recovery_session)
            self.assertEqual(recovery.orphans()[0]["text"], "saved")

    def test_incomplete_transcription_stays_in_recovery(self):
        for continuous in (False, True):
            for audio in (False, True):
                with self.subTest(continuous=continuous, audio=audio):
                    self.check_timeout(continuous, audio)

    def test_hub_waits_for_late_words_before_offering_recovery(self):
        recovery = flow.RecoveryJournal(self.root)
        old = recovery.begin()
        recovery.append(old, "earlier")
        sid = recovery.begin()
        recovery.append(sid, "opening")
        done = threading.Event()
        hub = object.__new__(flow_hub.Hub)
        hub.app = SimpleNamespace(RECOVERY=recovery, recovery_session=sid, pending_flush=done)
        hub.recovery_badge = object()
        hub._show_badge = mock.Mock()
        hub._update_recovery_badge()
        hub._show_badge.assert_called_once_with(hub.recovery_badge, "recovery", 1)
        recovery.append(sid, "ending")
        done.set()
        hub._update_recovery_badge()
        hub._show_badge.assert_called_with(hub.recovery_badge, "recovery", 2)
        self.assertIn("opening ending", [r["text"] for r in hub._recovery_rows()])

    def check_timeout(self, continuous, audio):
        recovery = flow.RecoveryJournal(self.root / f"{continuous}-{audio}")
        sid = recovery.begin()
        recovery.append(sid, "first part")
        done = threading.Event()
        samples = np.zeros(16000, dtype=np.float32)
        with (mock.patch.multiple(
                flow, SAVE_AUDIO=audio, RECOVERY=recovery, recovery_session=sid,
                recovery_failed=False, recording=True, continuous_mode=continuous,
                command_mode=False, command_selection="", continuous_paused=False,
                continuous_active_elapsed=1.0, continuous_resumed_at=0.0,
                vad_enabled=True, vad_queue=queue.Queue(), ui_events=queue.Queue(),
                continuous_final_text=["first part"], continuous_original_text=["first part"],
                chunks=[samples], continuous_audio=[samples], partials=["first part"],
                delivery_keyboard_generation=0, delivery_target={}, key_is_down=False),
              mock.patch.object(flow, "pending_flush", None, create=True),
              mock.patch.object(flow, "beep"),
              mock.patch.object(flow, "current_profile", return_value="default"),
              mock.patch.object(flow, "active_window_info", return_value={}),
              mock.patch.object(flow, "deliver_text") as deliver,
              mock.patch.object(flow, "log_history") as save,
              mock.patch.object(flow.threading, "Event", return_value=done),
              mock.patch.object(done, "wait", return_value=False) as wait):
            if continuous:
                flow.end_continuous()
            else:
                flow.stop_and_transcribe()
            wait.assert_called_once_with(timeout=120)
            deliver.assert_not_called()
            save.assert_not_called()
            self.assertFalse(flow.continuous_mode or flow.recording)
            row, = recovery.orphans()
            self.assertEqual(row["text"], "first part")
            self.assertEqual(bool(row["audio_path"]), audio)
            flow.start_recording()
            self.assertFalse(flow.recording)
            # Drain late recognition into the old journal without typing it.
            engine = SimpleNamespace(transcribe=lambda data: "last part")
            with (mock.patch.object(flow, "ACTIVE_ENGINE", engine),
                  mock.patch.object(flow.seg_queue, "get", side_effect=[
                      ("seg", samples), ("end", done), KeyboardInterrupt]),
                  self.assertRaises(KeyboardInterrupt)):
                flow.transcriber_worker()
            self.assertEqual(recovery.orphans()[0]["text"], "first part last part")
            deliver.assert_not_called()
            flow.start_recording()
            self.assertTrue(flow.recording)
            self.assertNotEqual(flow.recovery_session, sid)


class X11ShortcutTests(unittest.TestCase):
    def setUp(self):
        with (mock.patch.object(LinuxX11Platform, "_setup_display"),
              mock.patch.object(LinuxX11Platform, "_setup_sound")):
            self.platform = LinuxX11Platform()
        self.platform._display = self.platform._xtest = object()
        self.platform._ensure_reader = lambda: None
        self.actions = []
        self.timers = []
        self.delays = []
        self.held = set()

        def timer(delay, callback):
            self.timers.append(callback)
            self.delays.append(delay)
            return mock.Mock()

        self.enterContext(mock.patch("flow_platform.threading.Timer", side_effect=timer))
        self.enterContext(mock.patch.object(flow, "PLATFORM", self.platform))
        self.down, self.up, self.command = flow.on_key_down, flow.on_key_up, flow.toggle_command_mode
        for name in ("on_key_down", "toggle_continuous", "toggle_pause",
                     "toggle_command_mode", "undo_last_insertion", "redo_last_insertion"):
            self.enterContext(mock.patch.object(
                flow, name, side_effect=lambda n=name: self.actions.append(n)))
        self.enterContext(mock.patch.object(flow, "note_keyboard_activity"))
        self.enterContext(mock.patch.object(flow, "on_key_up"))
        flow.register_hotkeys()

    def press(self, chord):
        for name in chord.split("+"):
            self.held.add(name)
            self.platform._fire(name, set(self.held), 1)

    def release(self, chord):
        for name in reversed(chord.split("+")):
            self.held.remove(name)
            self.platform._fire(name, set(self.held), 0)
        # Even a timer already waking when cancelled must do nothing.
        for callback in self.timers:
            callback()
        self.timers.clear()
        self.delays.clear()

    def test_slow_command_and_hold_never_share_a_gesture(self):
        clock = mock.Mock()
        flow.on_key_down.side_effect = self.down
        flow.on_key_up.side_effect = self.up
        flow.toggle_command_mode.side_effect = self.command

        def start():
            flow.recording = True
            self.actions.append("command" if flow.command_mode else "dictate")
            clock.time.return_value += 0.02  # startup work after the physical release

        def finish():
            flow.recording = False
            self.actions.append("stop")

        inline = SimpleNamespace(Thread=lambda target, **kw: SimpleNamespace(start=target))
        with (mock.patch("flow_platform.time", clock),
              mock.patch.multiple(flow, time=clock, threading=inline, recording=False,
                                  key_is_down=False, press_time=0, continuous_mode=False,
                                  command_mode=False, command_selection="", ui_events=queue.Queue(),
                                  start_recording=start, _finish=finish),
              mock.patch.object(flow, "capture_selected_text", return_value="selection")):
            for delay, alt, expected in ((0.35, True, ["command"]), (0.49, True, ["command"]),
                                         (0.49, False, ["dictate"]),
                                         (0.51, True, ["dictate", "stop"]),
                                         (0.6, True, ["dictate", "stop"])):
                with self.subTest(delay=delay, alt=alt):
                    flow.recording = flow.command_mode = False
                    self.actions.clear()
                    clock.time.return_value = 10
                    self.press("ctrl+windows")
                    clock.time.return_value = 10 + delay
                    if self.timers and self.delays[0] <= delay and delay != 0.51:
                        self.timers[0]()
                    if alt:
                        self.press("alt")
                    self.release("ctrl+windows+alt" if alt else "ctrl+windows")
                    self.assertEqual(self.actions, expected)
                    self.assertEqual(flow.recording, expected[-1] != "stop")
                    self.assertFalse(flow.key_is_down)

    def test_only_requested_action_for_each_key_order(self):
        for chord, expected in (
            ("ctrl+windows+shift+space", "toggle_pause"),
            ("ctrl+windows+space", "toggle_continuous"),
            ("ctrl+windows+shift+z", "redo_last_insertion"),
            ("shift+ctrl+windows+z", "redo_last_insertion"),
            ("ctrl+windows+z", "undo_last_insertion"),
            ("ctrl+windows+alt", "toggle_command_mode"),
            ("alt+ctrl+windows", "toggle_command_mode"),
            ("ctrl+windows", "on_key_down"),
        ):
            with self.subTest(chord=chord):
                self.actions.clear()
                self.press(chord)
                self.release(chord)
                self.assertEqual(self.actions, [expected])

    def test_hold_starts_before_release_and_fires_once(self):
        self.press("ctrl+windows")
        self.assertEqual(self.actions, [])
        self.timers[0]()
        self.assertEqual(self.actions, ["on_key_down"])
        self.press("z")
        self.release("ctrl+windows+z")
        self.assertEqual(self.actions, ["on_key_down"])
