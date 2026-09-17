"""Exercise the XI2 wire decoder on an explicitly isolated X server."""
import os
import sys
import time
import unittest


@unittest.skipUnless(sys.platform.startswith("linux") and
                     os.environ.get("FLOW_TESTS_MAY_USE_THE_SCREEN") == "1",
                     "requires a private Linux desktop")
class NativeInputTests(unittest.TestCase):
    def test_chord_release_repeat_and_synthetic_exclusion(self):
        from Xlib import X, XK, display
        from Xlib.ext import xtest
        from flow_linux_input import X11InputMonitor
        from flow_platform import LinuxX11Platform
        connection = display.Display()
        self.addCleanup(connection.close)
        events, excluded, chords = [], [], []
        platform = object.__new__(LinuxX11Platform)
        platform._hotkeys = [{"combo": {"ctrl", "f8"}, "kind": "hotkey",
                              "callback": lambda: chords.append(True)}]

        def observe(name, held, value):
            events.append((name, held, value))
            platform._fire(name, held, value)

        monitor = X11InputMonitor(observe, include_test_devices=True)
        production = X11InputMonitor(lambda *event: excluded.append(event))
        self.addCleanup(monitor.close)
        self.addCleanup(production.close)
        for symbol, down in [("Control_L", True), ("F8", True), ("a", True),
                             ("a", False), ("F8", False), ("Control_L", False)]:
            xtest.fake_input(connection, X.KeyPress if down else X.KeyRelease,
                             connection.keysym_to_keycode(XK.string_to_keysym(symbol)))
        connection.sync()
        deadline = time.monotonic() + 2
        while len(events) < 6 and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertIsNone(monitor.error)
        self.assertEqual(len(events), 6)
        self.assertEqual(chords, [True], "unrelated typing retriggered the chord")
        self.assertEqual(events[-1], ("ctrl", set(), 0))
        self.assertEqual(excluded, [], "our generated text was treated as user typing")


if __name__ == "__main__":
    unittest.main()
