"""The pill must never take the keyboard away from the window being dictated into.

This is the check that was owed since the pill was rebuilt, and it was owed
because neither the suite nor a screenshot could answer it. It is answered here
by asking the real window, not by trusting that the code ran:

  1. The real `Overlay` is created, the same way `tools/shot.py` creates it.
  2. `WS_EX_NOACTIVATE` is read back OFF the live window handle. Calling
     `SetWindowLongW` and calling it a pass is the mistake this avoids; the bit
     is either set on the window or it is not.
  3. The foreground window is recorded before the pill is shown and again
     after. If the pill steals focus, those two differ. This is the behaviour
     the flag exists to produce, checked separately from the flag.

Nothing here is ever shown on screen, given focus, or sent a keystroke. The
window is built and questioned, never displayed. An earlier version of this
file raised a window and typed into it; that took Kariim's screen while he was
working, and it is never doing that again.

Run under a real desktop session. Skipped where there is no display.
"""

import time
import unittest

import tkinter as tk

import flow
import flow_platform
from test_quiet import demand_screen


WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080
GWL_EXSTYLE = -20


def _extended_style(root) -> int:
    """The extended style Windows actually holds for this window."""
    ctypes = flow_platform.PLATFORM.ctypes
    hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
    return int(ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE) or 0)


class PillFocusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        demand_screen()
        if not isinstance(flow_platform.PLATFORM, flow_platform.WindowsPlatform):
            raise unittest.SkipTest("the no-activate flag is a Windows window style")
        try:
            cls.root = tk.Tk()
        except tk.TclError as exc:
            raise unittest.SkipTest("no display: %s" % exc)
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.root.destroy()
        except tk.TclError:
            pass

    def setUp(self):
        self.pill = flow.Overlay(master=self.root)
        self.addCleanup(self._close)

    def _close(self):
        try:
            self.pill.root.destroy()
        except tk.TclError:
            pass

    def test_the_live_window_carries_the_no_activate_flag(self):
        style = _extended_style(self.pill.root)
        self.assertTrue(
            style & WS_EX_NOACTIVATE,
            "WS_EX_NOACTIVATE is not set on the real window (style=0x%08X)" % style,
        )
        self.assertTrue(
            style & WS_EX_TOOLWINDOW,
            "WS_EX_TOOLWINDOW is not set on the real window (style=0x%08X)" % style,
        )

    def test_showing_the_pill_leaves_the_foreground_window_alone(self):
        before = flow_platform.PLATFORM.active_window_handle()
        self.pill._show("recording")
        self.pill.root.update_idletasks()
        after = flow_platform.PLATFORM.active_window_handle()
        self.assertEqual(
            after, before,
            "the pill moved the foreground window from %s to %s"
            % (flow_platform.PLATFORM.window_info(before),
               flow_platform.PLATFORM.window_info(after)),
        )

    def test_the_pill_is_not_the_foreground_window_while_it_is_up(self):
        self.pill._show("recording")
        self.pill.root.update_idletasks()
        ctypes = flow_platform.PLATFORM.ctypes
        pill_hwnd = int(
            ctypes.windll.user32.GetParent(self.pill.root.winfo_id())
            or self.pill.root.winfo_id()
        )
        self.assertNotEqual(
            flow_platform.PLATFORM.active_window_handle(), pill_hwnd,
            "the pill itself became the foreground window",
        )

    def test_every_state_change_leaves_the_foreground_window_alone(self):
        """Each state redraws and re-places the pill. None may grab focus."""
        self.pill._show("idle")
        self.pill.root.update_idletasks()
        before = flow_platform.PLATFORM.active_window_handle()
        for state in flow.Overlay.DOTS:
            self.pill._show(state)
            self.pill.root.update_idletasks()
            self.assertEqual(
                flow_platform.PLATFORM.active_window_handle(), before,
                "showing state %r moved the foreground window" % state,
            )


if __name__ == "__main__":
    unittest.main()
