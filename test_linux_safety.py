"""Linux safety regressions; these never connect to a desktop or input device."""
import unittest
from types import SimpleNamespace
from unittest import mock

from flow_platform import LinuxX11Platform


class LinuxSafetyTests(unittest.TestCase):
    def test_failed_keyboard_monitor_blocks_delivery_before_any_input(self):
        import flow
        with mock.patch.object(flow, "PLATFORM", SimpleNamespace(
            keyboard_error=lambda: "connection lost"
        )), mock.patch.object(flow, "send_keys") as send, mock.patch.object(flow, "write_keys") as write:
            with self.assertRaisesRegex(RuntimeError, "keyboard monitoring"):
                flow.inject("kept recovery text")
            send.assert_not_called()
            write.assert_not_called()

    def test_keyboard_health_exposes_late_monitor_failure(self):
        self.platform._input_monitor = SimpleNamespace(error="connection lost")
        self.assertEqual(self.platform.keyboard_error(), "connection lost")

    def setUp(self):
        bus = mock.patch.dict("os.environ", {"DBUS_SESSION_BUS_ADDRESS": "test-only"})
        bus.start()
        self.addCleanup(bus.stop)
        bus_ready = mock.patch.object(LinuxX11Platform, "_accessibility_bus_ready", return_value=True, create=True)
        bus_ready.start()
        self.addCleanup(bus_ready.stop)
        with mock.patch.object(LinuxX11Platform, "_setup_display"), mock.patch.object(
            LinuxX11Platform, "_setup_sound"
        ):
            self.platform = LinuxX11Platform()

    def test_missing_injection_must_raise_so_delivery_can_be_queued(self):
        for method, args in (("send_keys", ("ctrl+v",)),
                             ("write_keys", ("saved speech", 0))):
            with self.subTest(method=method), self.assertRaises(RuntimeError):
                getattr(self.platform, method)(*args)

    def test_unknown_key_must_not_report_success(self):
        self.platform._display = mock.Mock()
        self.platform._xtest = mock.Mock()
        with mock.patch.object(self.platform, "_code", return_value=0):
            with self.assertRaises(ValueError):
                self.platform.send_keys("not-a-key")
        self.platform._xtest.fake_input.assert_not_called()

    def test_no_spare_keycode_must_not_discard_text(self):
        self.keyboard([[99, 67]])
        with self.assertRaises(RuntimeError):
            self.platform.write_keys("saved speech", 0)
        self.platform._xtest.fake_input.assert_not_called()

    def test_password_role_is_rejected_before_reading_text(self):
        field = mock.Mock()
        field.getRole.return_value = 40
        field.getState.return_value.contains.return_value = True
        atspi = SimpleNamespace(ROLE_PASSWORD_TEXT=40, STATE_EDITABLE=1)
        with mock.patch.dict("sys.modules", {"pyatspi": atspi}), mock.patch.object(
            self.platform, "_focused_accessible", return_value=field
        ), mock.patch.object(self.platform, "active_window_handle", return_value=42
        ):
            atspi.Registry = mock.Mock()
            self.assertIsNone(self.platform.focused_edit_snapshot())
        field.queryText.assert_not_called()

    def test_password_traversal_never_enters_text_interface(self):
        field = mock.Mock()
        field.getRole.return_value = 40
        with mock.patch.dict("sys.modules", {"pyatspi": SimpleNamespace(
            ROLE_PASSWORD_TEXT=40, STATE_FOCUSED=2
        )}):
            self.assertIsNone(self.platform._focused_accessible(field))
        field.queryText.assert_not_called()
        field.getChildAtIndex.assert_not_called()

    def test_missing_accessibility_bus_never_enters_native_reader(self):
        with mock.patch.object(self.platform, "_accessibility_bus_ready", return_value=False), mock.patch.object(
            self.platform, "_focused_accessible"
        ) as reader:
            self.assertIsNone(self.platform.focused_edit_snapshot())
        reader.assert_not_called()

    def test_hotkey_does_not_refire_when_an_unrelated_key_is_pressed(self):
        callback = mock.Mock()
        self.platform._hotkeys = [{"combo": {"ctrl", "windows"},
                                   "callback": callback, "kind": "hotkey"}]
        self.platform._fire("windows", {"ctrl", "windows"}, 1)
        self.platform._fire("a", {"ctrl", "windows", "a"}, 1)
        callback.assert_called_once_with()

    def test_unknown_clipboard_sequence_never_restores_stale_text(self):
        import flow
        with mock.patch.object(flow, "clipboard_sequence", return_value=None), mock.patch.object(
            flow, "_clipboard_restore_original", "old private clipboard"
        ), mock.patch.object(flow, "_clipboard_restore_token", 5), mock.patch.object(
            flow.time, "sleep"
        ), mock.patch.object(flow.pyperclip, "copy") as copy:
            flow._restore_clipboard_after_delay(5, None)
        copy.assert_not_called()

    def test_display_is_not_permission_to_take_the_screen(self):
        import test_quiet
        with mock.patch.dict("os.environ", {"DISPLAY": ":0"}, clear=True):
            self.assertFalse(test_quiet.screen_is_free())

    def test_held_modifier_after_wait_never_copies_or_sends(self):
        import flow
        with mock.patch.object(flow, "PLATFORM", self.platform), mock.patch.object(
            flow, "wait_for_modifiers_released"
        ), mock.patch.object(self.platform, "is_pressed", return_value=True), mock.patch.object(
            flow.pyperclip, "copy"
        ) as copy, mock.patch.object(flow, "send_keys") as send, mock.patch.object(
            flow, "write_keys"
        ) as write:
            with self.assertRaisesRegex(RuntimeError, "modifier"):
                flow.inject("speech")
        copy.assert_not_called()
        send.assert_not_called()
        write.assert_not_called()

    def test_failed_paste_still_restores_only_owned_clipboard(self):
        import flow
        for current in (8, 9):
            callbacks = []
            with self.subTest(current=current), mock.patch.object(flow, "PLATFORM", self.platform), mock.patch.object(
                flow, "wait_for_modifiers_released"
            ), mock.patch.object(flow, "INJECTION", "paste"), mock.patch.object(
                flow, "clipboard_sequence", side_effect=[7, 8, current, current]
            ), mock.patch.object(flow.pyperclip, "paste", side_effect=["original", "speech", "speech"]), mock.patch.object(
                flow.pyperclip, "copy"
            ) as copy, mock.patch.object(flow, "send_keys", side_effect=RuntimeError("XTEST failed")), mock.patch.object(
                flow, "_clipboard_restore_original", None
            ), mock.patch.object(flow, "_clipboard_last_sequence", None), mock.patch.object(
                flow, "_clipboard_restore_token", 0
            ), mock.patch.object(flow.threading, "Thread", side_effect=lambda **kw: callbacks.append(kw["target"]) or mock.Mock()), mock.patch.object(
                flow.time, "sleep"
            ):
                with self.assertRaisesRegex(RuntimeError, "XTEST failed"):
                    flow.inject("speech", trailing_space=False)
                self.assertEqual(len(callbacks), 1)
                callbacks[0]()
                self.assertEqual(copy.call_args_list, [mock.call("speech")] + (
                    [mock.call("original")] if current == 8 else []
                ))

    def test_paste_waits_for_x11_to_serve_the_new_payload(self):
        import flow
        callbacks = []
        with mock.patch.object(flow, "PLATFORM", self.platform), mock.patch.object(
            flow, "wait_for_modifiers_released"
        ), mock.patch.object(self.platform, "is_pressed", return_value=False), mock.patch.object(
            flow, "clipboard_sequence", side_effect=[4, 5, 5]
        ), mock.patch.object(
            flow.pyperclip, "paste", side_effect=["original", "original", "speech"]
        ) as paste, mock.patch.object(flow.pyperclip, "copy") as copy, mock.patch.object(
            flow, "send_keys"
        ) as send, mock.patch.object(
            flow, "_clipboard_restore_original", None
        ), mock.patch.object(flow, "_clipboard_last_sequence", None), mock.patch.object(
            flow, "_clipboard_restore_token", 0
        ), mock.patch.object(
            flow.threading, "Thread",
            side_effect=lambda **kw: callbacks.append(kw["target"]) or mock.Mock()
        ), mock.patch.object(flow.time, "sleep"):
            flow.inject("speech", trailing_space=False)

        self.assertEqual(paste.call_count, 3)
        copy.assert_called_once_with("speech")
        send.assert_called_once_with("ctrl+v")

    def test_clipboard_readiness_failure_restores_owned_original(self):
        import flow
        callbacks = []
        with mock.patch.object(flow, "PLATFORM", self.platform), mock.patch.object(
            flow, "wait_for_modifiers_released"
        ), mock.patch.object(self.platform, "is_pressed", return_value=False), mock.patch.object(
            flow, "clipboard_sequence", side_effect=[10, 11, 11, 11]
        ), mock.patch.object(
            flow.pyperclip, "paste", side_effect=["original", RuntimeError("xclip not ready"), "speech"]
        ), mock.patch.object(flow.pyperclip, "copy") as copy, mock.patch.object(
            flow, "send_keys"
        ) as send, mock.patch.object(flow, "write_keys") as write, mock.patch.object(
            flow, "_clipboard_restore_original", None
        ), mock.patch.object(flow, "_clipboard_last_sequence", None), mock.patch.object(
            flow, "_clipboard_restore_token", 0
        ), mock.patch.object(
            flow.threading, "Thread",
            side_effect=lambda **kw: callbacks.append(kw["target"]) or mock.Mock()
        ), mock.patch.object(flow.time, "sleep"):
            flow.inject("speech", trailing_space=False)
            self.assertEqual(len(callbacks), 1)
            callbacks[0]()

        send.assert_not_called()
        write.assert_called_once_with("speech")
        self.assertEqual(copy.call_args_list, [mock.call("speech"), mock.call("original")])
    def test_external_copy_during_confirmation_is_never_restored_over(self):
        import flow
        callbacks = []
        with mock.patch.object(flow, "PLATFORM", self.platform), mock.patch.object(
            flow, "wait_for_modifiers_released"
        ), mock.patch.object(self.platform, "is_pressed", return_value=False), mock.patch.object(
            flow, "clipboard_sequence", side_effect=[10, 12, 12]
        ), mock.patch.object(
            flow.pyperclip, "paste", side_effect=["original", "external copy", "external copy"]
        ), mock.patch.object(flow.pyperclip, "copy") as copy, mock.patch.object(
            flow, "send_keys"
        ) as send, mock.patch.object(flow, "write_keys") as write, mock.patch.object(
            flow, "_clipboard_restore_original", None
        ), mock.patch.object(flow, "_clipboard_last_sequence", None), mock.patch.object(
            flow, "_clipboard_restore_token", 0
        ), mock.patch.object(
            flow.threading, "Thread",
            side_effect=lambda **kw: callbacks.append(kw["target"]) or mock.Mock()
        ), mock.patch.object(flow.time, "monotonic", side_effect=[0.0, 1.0]), mock.patch.object(
            flow.time, "sleep"
        ):
            flow.inject("speech", trailing_space=False)
            self.assertEqual(len(callbacks), 1)
            callbacks[0]()

        send.assert_not_called()
        write.assert_called_once_with("speech")
        self.assertEqual(copy.call_args_list, [mock.call("speech")])
    def test_no_keyboard_devices_rejects_registration(self):
        self.platform._display = mock.Mock()
        self.platform._xtest = mock.Mock()
        evdev = mock.Mock()
        evdev.list_devices.return_value = []
        with mock.patch.object(self.platform, "_require_evdev", return_value=evdev), mock.patch(
            "flow_linux_input.X11InputMonitor", side_effect=RuntimeError("XI2 unavailable")
        ):
            with self.assertRaisesRegex(RuntimeError, "No readable"):
                self.platform.add_hotkey("ctrl+windows", lambda: None)
        self.assertEqual(self.platform._hotkeys, [])

    def test_single_key_suppression_never_silently_leaks_the_key(self):
        with self.assertRaisesRegex(RuntimeError, "suppression"):
            self.platform.on_press_key("a", lambda event: None, suppress=True)

    def test_atspi_selection_and_field_identity_are_preserved(self):
        field = mock.Mock()
        field.getRole.return_value = 61
        field.getState.return_value.contains.side_effect = lambda state: state in (1, 2)
        field.app.bus_name = ":1.5"
        field.path = "/accessible/7"
        text = field.queryText.return_value
        text.characterCount, text.caretOffset = 8, 8
        text.getText.return_value = "one two!"
        text.getNSelections.return_value = 1
        text.getSelection.return_value = (4, 7)
        atspi = SimpleNamespace(ROLE_PASSWORD_TEXT=40, STATE_EDITABLE=1, STATE_FOCUSED=2,
                                Registry=mock.Mock())
        with mock.patch.dict("sys.modules", {"pyatspi": atspi}), mock.patch.object(
            self.platform, "_focused_accessible", return_value=field
        ), mock.patch.object(self.platform, "active_window_handle", return_value=42):
            self.assertEqual(self.platform.focused_edit_snapshot(), {
                "window": 42, "control": (":1.5", "/accessible/7"), "text": "one two!",
                "selection_start": 4, "selection_end": 7,
            })
            with mock.patch.object(self.platform, "active_window_handle", side_effect=[42, 77]):
                self.assertIsNone(self.platform.focused_edit_snapshot())
            field.getState.return_value.contains.side_effect = lambda state: state == 1
            self.assertIsNone(self.platform.focused_edit_snapshot())

    def test_linux_autostart_uses_current_python_and_quotes_field_codes(self):
        import flow
        with mock.patch.object(flow.sys, "platform", "linux"), mock.patch.object(
            flow.sys, "executable", "/opt/Flow State/bin/python"
        ), mock.patch.object(flow, "APP_DIR", "/opt/100% Flow"):
            self.assertEqual(flow.autostart_cmd(),
                             '"/opt/Flow State/bin/python" "/opt/100%% Flow/flow.py"')

    def test_focus_waits_for_window_manager_acknowledgement(self):
        self.platform._display = mock.Mock()
        self.platform._root = mock.Mock()
        self.platform._atom = {"_NET_ACTIVE_WINDOW": 1}
        self.platform._X = SimpleNamespace(SubstructureRedirectMask=1,
                                           SubstructureNotifyMask=2, Above=0)
        with mock.patch.dict("sys.modules", {"Xlib": SimpleNamespace(protocol=mock.Mock())}), mock.patch.object(
            self.platform, "active_window_handle", side_effect=[1, 42]
        ), mock.patch("flow_platform.time.sleep"):
            self.assertTrue(self.platform.focus_window(42))

    def test_failed_key_release_still_releases_earlier_modifiers(self):
        self.platform._display = mock.Mock()
        self.platform._X = SimpleNamespace(KeyPress=2, KeyRelease=3)
        self.platform._xtest = mock.Mock()
        failed = False
        def send(display, kind, code):
            nonlocal failed
            if kind == 3 and code == 55 and not failed:
                failed = True
                raise OSError("release failed")
        self.platform._xtest.fake_input.side_effect = send
        with mock.patch.object(self.platform, "_code", side_effect=[37, 55]):
            self.platform.send_keys("ctrl+v")
        calls = self.platform._xtest.fake_input.call_args_list
        self.assertIn(mock.call(self.platform._display, 3, 37), calls)
        self.assertEqual(calls.count(mock.call(self.platform._display, 3, 55)), 2)

    def test_permanent_key_release_failure_still_releases_modifiers_and_raises(self):
        self.platform._display = mock.Mock()
        self.platform._X = SimpleNamespace(KeyPress=2, KeyRelease=3)
        self.platform._xtest = mock.Mock()
        def send(display, kind, code):
            if kind == 3 and code == 55:
                raise OSError("release failed")
        self.platform._xtest.fake_input.side_effect = send
        with mock.patch.object(self.platform, "_code", side_effect=[37, 55]):
            with self.assertRaisesRegex(OSError, "release failed"):
                self.platform.send_keys("ctrl+v")
        self.assertIn(mock.call(self.platform._display, 3, 37),
                      self.platform._xtest.fake_input.call_args_list)

    def test_typing_release_retry_and_permanent_failure_restore_mapping(self):
        for failures in (1, 2):
            with self.subTest(failures=failures):
                self.keyboard([[97, 65]])
                left = failures
                def send(display, kind, code):
                    nonlocal left
                    if kind == 3 and left:
                        left -= 1
                        raise OSError("release failed")
                self.platform._xtest.fake_input.side_effect = send
                if failures == 1:
                    self.platform.write_keys("a", 0)
                else:
                    with self.assertRaisesRegex(OSError, "release failed"):
                        self.platform.write_keys("a", 0)
                self.platform._display.change_keyboard_mapping.assert_not_called()

    def test_control_characters_fail_before_sending_any_text(self):
        self.platform._display = mock.Mock()
        self.platform._xtest = mock.Mock()
        for control in ("\x00", "\n", "\t", "\r"):
            with self.subTest(control=repr(control)), self.assertRaises(ValueError):
                self.platform.write_keys("hello" + control + "world", 0)
        self.platform._xtest.fake_input.assert_not_called()

    def keyboard(self, rows):
        mapping = {8 + i: list(row) for i, row in enumerate(rows)}
        self.platform._display = mock.Mock()
        self.platform._display.display.info.min_keycode = 8
        self.platform._display.display.info.max_keycode = 7 + len(rows)
        self.platform._root = mock.Mock()
        self.platform._root.query_pointer.return_value.mask = 0
        self.platform._display.get_keyboard_mapping.side_effect = lambda first, count: [
            mapping[i][:] for i in range(first, first + count)
        ]
        self.platform._display.change_keyboard_mapping.side_effect = lambda first, values: mapping.update(
            {first + i: list(row) for i, row in enumerate(values)}
        )
        self.platform._X = SimpleNamespace(KeyPress=2, KeyRelease=3, LockMask=2)
        self.platform._xtest = mock.Mock()
        self.platform._code = mock.Mock(return_value=50)
        self.platform._owned_keycodes = {}
        return mapping

    def test_unicode_mappings_are_reused_and_cleanup_preserves_external_change(self):
        mapping = self.keyboard([[0, 0], [0, 0]])
        self.platform.write_keys("日語", 0)
        self.platform.write_keys("語日", 0)
        self.assertEqual(self.platform._display.change_keyboard_mapping.call_count, 2)
        mapping[8] = [123, 123]
        self.platform._xtest.fake_input.reset_mock()
        with self.assertRaisesRegex(RuntimeError, "layout changed"):
            self.platform.write_keys("語", 0)
        self.platform._xtest.fake_input.assert_not_called()
        self.platform._restore_text_keycodes()
        self.assertEqual(mapping, {8: [123, 123], 9: [0, 0]})

    def test_caps_lock_holds_direct_typing_without_changing_keyboard(self):
        self.keyboard([[97, 65]])
        self.platform._root.query_pointer.return_value.mask = 2
        with self.assertRaisesRegex(RuntimeError, "Caps Lock"):
            self.platform.write_keys("a", 0)
        self.platform._xtest.fake_input.assert_not_called()

    def test_linux_missing_clipboard_monitor_and_read_failure_use_typing(self):
        import flow
        for monitor in (None, 1):
            with self.subTest(monitor=monitor), mock.patch.object(flow, "PLATFORM", self.platform), mock.patch.object(
                flow, "wait_for_modifiers_released"
            ), mock.patch.object(flow, "clipboard_sequence", return_value=monitor), mock.patch.object(
                flow, "write_keys"
            ) as write, mock.patch.object(flow.pyperclip, "paste", side_effect=OSError("clipboard unreadable")), mock.patch.object(
                flow.pyperclip, "copy"
            ) as copy, mock.patch.object(flow, "_clipboard_restore_original", None):
                flow.inject("preserved speech", trailing_space=False)
                write.assert_called_once_with("preserved speech")
                copy.assert_not_called()


if __name__ == "__main__":
    unittest.main()
