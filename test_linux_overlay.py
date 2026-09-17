"""Native compositor, focus and input tests on a helper-owned X server."""
import os
import sys
import time
import unittest


@unittest.skipUnless(sys.platform.startswith("linux") and
                     os.environ.get("FLOW_TESTS_MAY_USE_THE_SCREEN") == "1",
                     "requires the private Linux test desktop")
class NativeOverlayTests(unittest.TestCase):
    def test_no_compositor_fails_before_showing_an_opaque_pill(self):
        import select
        import subprocess
        server = subprocess.Popen(["Xvfb", "-displayfd", "1", "-screen", "0", "640x480x24", "-nolisten", "tcp"],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        try:
            self.assertTrue(select.select([server.stdout], [], [], 5)[0])
            number = server.stdout.readline().strip()
            self.assertTrue(number.isdigit())
            result = subprocess.run([sys.executable, "-c",
                "from flow_linux_overlay import LinuxOverlayRoot; LinuxOverlayRoot()"],
                env={**os.environ, "DISPLAY": ":" + number}, capture_output=True, text=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("active desktop compositor", result.stderr)
        finally:
            server.terminate()
            server.wait(timeout=3)
            server.stdout.close()

    def test_rgba_corners_and_clicks_pass_through_to_editor(self):
        import tkinter as tk
        from unittest import mock
        from Xlib import X, display
        from Xlib.ext import xtest
        import flow
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.geometry("450x250+100+100")
        field = tk.Text(root, bg="#2478ba", borderwidth=0, highlightthickness=0)
        field.pack(fill="both", expand=True)
        clicks = []
        field.bind("<ButtonPress-1>", lambda event: clicks.append(event.x))
        root.update()
        field.focus_force()
        connection = display.Display()
        self.addCleanup(connection.close)
        screen = connection.screen().root
        def pump(seconds=0.3):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                root.update()
                time.sleep(0.005)
        def pixel(x, y):
            connection.sync()
            return bytes(screen.get_image(x, y, 1, 1, X.ZPixmap, 0xffffffff).data)
        pump()
        corner = pixel(140, 140)
        center = pixel(215, 152)
        with mock.patch.object(flow, "set_tray_state"):
            pill = flow.Overlay(master=root)
            self.addCleanup(pill.root.destroy)
            # A master marks workbench previews as non-persistent. This test
            # exercises the real app's Hub-driven position persistence.
            pill.preview = False
            pill.pos = (140, 140)
            pill._show("recording")
            pump(0.5)
            self.assertEqual(pill.root.window.get_visual().get_depth(), 32)
            self.assertEqual(pixel(140, 140), corner, "transparent corner obscures editor")
            self.assertNotEqual(pixel(215, 152), center, "pill did not render")
            self.assertEqual(root.focus_get(), field)
            import tempfile
            from pathlib import Path
            with tempfile.TemporaryDirectory() as directory:
                pill.POS_FILE = str(Path(directory) / "position.txt")
                flow.ui_events.put(("pill_position", "top-center"))
                pill._poll()
                self.assertEqual(pill.pos, "top-center")
                self.assertEqual(Path(pill.POS_FILE).read_text(), "anchor=top-center")
                self.assertEqual((pill.root.x, pill.root.y), pill._anchors()["top-center"])
                pill.pos = (140, 140)
                pill._place()
                pump()
            xtest.fake_input(connection, X.MotionNotify, x=215, y=152)
            xtest.fake_input(connection, X.ButtonPress, 1)
            xtest.fake_input(connection, X.ButtonRelease, 1)
            connection.sync()
            pump()
            self.assertEqual(len(clicks), 1, "pill intercepted editor click")
            self.assertEqual(root.focus_get(), field)
            for style in flow.flow_pill.STYLE_KEYS:
                pill._restyle(wave_style=style)
                self.assertEqual(pill.wave.key, style)
                pump(0.04)
            pill._enter_rest()
            pump()
            self.assertLess(pill.cur_w, pill.W)


if __name__ == "__main__":
    unittest.main()
