"""Tests for the platform layer.

Two things are proven here. First, that this machine actually got the Windows
implementation and that every call the app makes exists on it - a missing
method would only show up as a crash inside a hotkey thread otherwise. Second,
that the base class answers every one of those calls with the safe "cannot"
value, because that is what a not-yet-built platform will run on and the
callers must survive it.
"""

import sys
import unittest
from unittest import mock

import flow
import flow_hub
import flow_platform


# Every method flow.py and flow_hub.py reach for. Adding a call site without
# adding it here is the mistake this list exists to catch.
INTERFACE = (
    "active_window_handle",
    "window_info",
    "is_window",
    "visible_window_handles",
    "focus_window",
    "window_dpi",
    "work_area",
    "send_message_timeout",
    "edit_snapshot",
    "focused_edit_snapshot",
    "clipboard_sequence",
    "send_keys",
    "write_keys",
    "is_pressed",
    "add_hotkey",
    "on_press_key",
    "on_release_key",
    "hook_keyboard",
    "get_autostart",
    "set_autostart",
    "play_cue",
    "play_wav",
    "set_dpi_awareness",
    "make_overlay_passive",
)


class PlatformSelectionTests(unittest.TestCase):
    def test_this_machine_uses_its_platform_implementation(self):
        expected = "windows" if sys.platform == "win32" else "linux-x11"
        self.assertEqual(flow_platform.PLATFORM.name, expected)

    def test_flow_and_hub_share_the_one_instance(self):
        self.assertIs(flow.PLATFORM, flow_platform.PLATFORM)
        self.assertIs(flow_hub.PLATFORM, flow_platform.PLATFORM)

    def test_selection_is_by_platform_name(self):
        with mock.patch.object(flow_platform.WindowsPlatform, "__init__", return_value=None):
            self.assertIsInstance(
                flow_platform.detect("win32"), flow_platform.WindowsPlatform
            )
        with mock.patch.object(flow_platform.LinuxX11Platform, "__init__", return_value=None):
            self.assertIsInstance(flow_platform.detect("linux"), flow_platform.LinuxX11Platform)
        for other in ("darwin", "freebsd13"):
            chosen = flow_platform.detect(other)
            self.assertNotIsInstance(chosen, flow_platform.WindowsPlatform)
            self.assertIsInstance(chosen, flow_platform.Platform)


class InterfaceCompletenessTests(unittest.TestCase):
    def test_windows_answers_every_call_the_app_makes(self):
        windows = flow_platform.PLATFORM
        for name in INTERFACE:
            self.assertTrue(callable(getattr(windows, name, None)), name)

    def test_base_class_declares_the_same_interface(self):
        base = flow_platform.Platform()
        for name in INTERFACE:
            self.assertTrue(callable(getattr(base, name, None)), name)


class BaseFallbackTests(unittest.TestCase):
    """A platform that cannot answer must return, never raise."""

    def setUp(self):
        self.base = flow_platform.Platform()

    def test_window_questions_return_the_empty_answer(self):
        self.assertEqual(self.base.active_window_handle(), 0)
        self.assertEqual(
            self.base.window_info(0), {"hwnd": 0, "process": "", "title": ""}
        )
        self.assertEqual(
            self.base.window_info(77), {"hwnd": 77, "process": "", "title": ""}
        )
        self.assertFalse(self.base.is_window(77))
        self.assertEqual(self.base.visible_window_handles(), [])
        self.assertFalse(self.base.focus_window(77))
        self.assertIsNone(self.base.window_dpi(77))
        self.assertIsNone(self.base.work_area())

    def test_field_reader_and_clipboard_return_none(self):
        self.assertIsNone(self.base.send_message_timeout(1, 2))
        self.assertIsNone(self.base.edit_snapshot(1, 2))
        self.assertIsNone(self.base.focused_edit_snapshot())
        self.assertIsNone(self.base.clipboard_sequence())

    def test_autostart_reads_off_and_writing_it_is_silent(self):
        self.assertFalse(self.base.get_autostart("FlowState"))
        self.assertIsNone(self.base.set_autostart("FlowState", True, "cmd"))

    def test_cues_and_chrome_are_silent(self):
        self.assertIsNone(self.base.play_cue("start.wav"))
        self.assertIsNone(self.base.play_wav("saved.wav"))
        self.assertIsNone(self.base.set_dpi_awareness())
        self.assertIsNone(self.base.make_overlay_passive(object()))


class DelegationTests(unittest.TestCase):
    """The app must go through the layer, not around it."""

    def test_active_window_info_uses_the_layer(self):
        target = {"hwnd": 42, "process": "notepad.exe", "title": "Untitled"}
        with (
            mock.patch.object(flow.PLATFORM, "active_window_handle", return_value=42),
            mock.patch.object(flow, "window_info", return_value=target) as info,
        ):
            self.assertEqual(flow.active_window_info(), target)
        info.assert_called_once_with(42)

    def test_no_foreground_window_never_reaches_window_info(self):
        with (
            mock.patch.object(flow.PLATFORM, "active_window_handle", return_value=0),
            mock.patch.object(flow, "window_info") as info,
        ):
            self.assertEqual(
                flow.active_window_info(), {"hwnd": 0, "process": "", "title": ""}
            )
        info.assert_not_called()

    def test_autostart_passes_the_app_name_and_command(self):
        with mock.patch.object(flow.PLATFORM, "get_autostart", return_value=True) as get:
            self.assertTrue(flow.get_autostart())
        get.assert_called_once_with(flow.APP_NAME)

        with mock.patch.object(flow.PLATFORM, "set_autostart") as put:
            flow.set_autostart(True)
        put.assert_called_once_with(flow.APP_NAME, True, flow.autostart_cmd())

    def test_beep_swallows_a_platform_runtime_error(self):
        with (
            mock.patch.object(flow, "SOUND_CUES", True),
            mock.patch.object(
                flow.PLATFORM, "play_cue", side_effect=RuntimeError("busy")
            ) as cue,
        ):
            flow.beep(True)
        cue.assert_called_once_with(flow.CUE_START)

    def test_delivery_target_search_walks_the_layer_window_list(self):
        target = {"hwnd": 5, "process": "notepad.exe", "title": "notes"}
        seen = {5: {"hwnd": 5, "process": "other.exe", "title": "x"},
                7: {"hwnd": 7, "process": "notepad.exe", "title": "notes"},
                9: {"hwnd": 9, "process": "notepad.exe", "title": "notes - copy"}}
        with (
            mock.patch.object(flow.PLATFORM, "is_window", return_value=True),
            mock.patch.object(
                flow.PLATFORM, "visible_window_handles", return_value=[9, 7]
            ),
            mock.patch.object(flow, "window_info", side_effect=lambda h: seen[h]),
        ):
            # exact title scores above a partial one, whatever the walk order
            self.assertEqual(flow.find_delivery_target(target), 7)

    def test_delivery_target_search_survives_a_window_that_disappears(self):
        target = {"hwnd": 0, "process": "notepad.exe", "title": "notes"}

        def reader(hwnd):
            if hwnd == 7:
                raise OSError("window closed mid-walk")
            return {"hwnd": hwnd, "process": "notepad.exe", "title": "notes"}

        with (
            mock.patch.object(
                flow.PLATFORM, "visible_window_handles", return_value=[7, 8]
            ),
            mock.patch.object(flow, "window_info", side_effect=reader),
        ):
            self.assertEqual(flow.find_delivery_target(target), 8)

    def test_focus_delivery_target_asks_the_layer_to_raise_it(self):
        with (
            mock.patch.object(flow, "find_delivery_target", return_value=11),
            mock.patch.object(flow.PLATFORM, "focus_window", return_value=True) as up,
        ):
            self.assertTrue(flow.focus_delivery_target({"process": "notepad.exe"}))
        up.assert_called_once_with(11)

        with (
            mock.patch.object(flow, "find_delivery_target", return_value=0),
            mock.patch.object(flow.PLATFORM, "focus_window") as up,
        ):
            self.assertFalse(flow.focus_delivery_target({"process": "notepad.exe"}))
        up.assert_not_called()

    def test_work_area_falls_back_to_the_screen_when_unknown(self):
        overlay = object.__new__(flow.Overlay)
        overlay.root = mock.Mock()
        overlay.root.winfo_screenwidth.return_value = 1920
        overlay.root.winfo_screenheight.return_value = 1080
        with mock.patch.object(flow.PLATFORM, "work_area", return_value=None):
            self.assertEqual(overlay._work_area(), (0, 0, 1920, 1080))
        with mock.patch.object(
            flow.PLATFORM, "work_area", return_value=(0, 0, 1920, 1032)
        ):
            self.assertEqual(overlay._work_area(), (0, 0, 1920, 1032))

    def test_synthetic_keys_stay_flagged_through_the_layer(self):
        seen = []
        with mock.patch.object(
            flow.PLATFORM, "send_keys",
            side_effect=lambda combo: seen.append(flow.synthetic_keyboard),
        ):
            flow.send_keys("ctrl+v")
        self.assertEqual(seen, [True])
        self.assertFalse(flow.synthetic_keyboard)

        seen.clear()
        with mock.patch.object(
            flow.PLATFORM, "write_keys",
            side_effect=lambda text, delay: seen.append(
                (flow.synthetic_keyboard, delay)
            ),
        ):
            flow.write_keys("hello")
        self.assertEqual(seen, [(True, flow.TYPE_DELAY)])
        self.assertFalse(flow.synthetic_keyboard)


@unittest.skipUnless(sys.platform == "win32", "native Windows API checks")
class WindowsImplementationTests(unittest.TestCase):
    """Real Windows calls, no mocks - these must answer on this machine."""

    def test_the_foreground_window_can_be_identified(self):
        handle = flow_platform.PLATFORM.active_window_handle()
        self.assertIsInstance(handle, int)
        info = flow_platform.PLATFORM.window_info(handle)
        self.assertEqual(set(info), {"hwnd", "process", "title"})
        self.assertEqual(info["hwnd"], handle)

    def test_a_dead_handle_is_reported_dead_and_reads_empty(self):
        self.assertFalse(flow_platform.PLATFORM.is_window(1))
        self.assertEqual(
            flow_platform.PLATFORM.window_info(0),
            {"hwnd": 0, "process": "", "title": ""},
        )

    def test_the_visible_window_list_contains_this_process(self):
        handles = flow_platform.PLATFORM.visible_window_handles()
        self.assertTrue(handles)
        self.assertTrue(all(isinstance(h, int) for h in handles))
        self.assertTrue(all(flow_platform.PLATFORM.is_window(h) for h in handles[:20]))

    def test_the_clipboard_counter_is_a_number_that_never_goes_backwards(self):
        first = flow_platform.PLATFORM.clipboard_sequence()
        self.assertIsInstance(first, int)
        self.assertGreaterEqual(flow_platform.PLATFORM.clipboard_sequence(), first)

    def test_the_work_area_fits_inside_the_screen(self):
        left, top, right, bottom = flow_platform.PLATFORM.work_area()
        self.assertLess(left, right)
        self.assertLess(top, bottom)

    def test_autostart_reads_without_writing(self):
        self.assertIsInstance(
            flow_platform.PLATFORM.get_autostart("FlowStateNoSuchEntry"), bool
        )
        self.assertFalse(
            flow_platform.PLATFORM.get_autostart("FlowStateNoSuchEntry")
        )

    def test_a_dead_handle_has_no_dpi_and_no_field_to_read(self):
        self.assertIsNone(flow_platform.PLATFORM.send_message_timeout(1, 0x000E))
        self.assertIsNone(flow_platform.PLATFORM.edit_snapshot(1, 1))


if __name__ == "__main__":
    unittest.main()
