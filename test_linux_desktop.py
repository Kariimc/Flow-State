"""Real X11 tests. Opt in ONLY on an isolated virtual desktop.

FLOW_TESTS_MAY_USE_THE_SCREEN=1 DISPLAY=:99 python -m unittest test_linux_desktop -v
No microphone, personal files, or real keyboard devices are used.
"""
import os
import sys
import time
import unittest


@unittest.skipUnless(sys.platform.startswith("linux") and
                     os.environ.get("FLOW_TESTS_MAY_USE_THE_SCREEN") == "1",
                     "requires an explicitly isolated Linux desktop")
class LinuxDesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        cls.root = tk.Tk()
        cls.root.title("Flow State isolated test %s" % os.getpid())
        cls.text = tk.Text(cls.root)
        cls.text.pack()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        from Xlib import X, display
        from flow_platform import LinuxX11Platform

        self.text.delete("1.0", "end")
        self.root.update()
        self.pump(0.2)
        deadline = time.monotonic() + 2
        while self.root.focus_get() != self.text and time.monotonic() < deadline:
            self.root.lift()
            self.text.focus_force()
            self.pump(0.05)
        self.connection = display.Display()
        self.addCleanup(self.connection.close)
        self.window = self.connection.create_resource_object("window", self.text.winfo_id())
        self.assertEqual(self.root.focus_get(), self.text)
        self.platform = LinuxX11Platform()
        self.assertIsNotNone(self.platform._xtest, self.platform.missing)
        self.addCleanup(self.platform._display.close)
        if getattr(self.platform, "_clipboard_display", None):
            self.addCleanup(self.platform._clipboard_display.close)
        if hasattr(self.platform, "_restore_text_keycodes"):
            self.addCleanup(self.platform._restore_text_keycodes)

    def pump(self, seconds=0.1):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.002)

    def test_same_clipboard_owner_new_copy_advances_sequence(self):
        from Xlib import X
        selection = self.connection.intern_atom("CLIPBOARD")
        first = self.platform.clipboard_sequence()
        self.assertIsNotNone(first, self.platform.missing)
        self.window.set_selection_owner(selection, X.CurrentTime)
        self.connection.sync()
        second = self.platform.clipboard_sequence()
        self.window.set_selection_owner(selection, X.CurrentTime)
        self.connection.sync()
        third = self.platform.clipboard_sequence()
        self.assertGreater(second, first)
        self.assertGreater(third, second)

    def test_paste_delivers_exact_unicode_through_production_path(self):
        import flow
        from unittest import mock
        payload = "Flow State café Ελληνικά 日本語 👋"
        keys = []
        self.text.bind("<KeyPress>", lambda e: keys.append((e.keysym, e.state)))
        self.text.focus_force()
        self.pump(0.1)
        with mock.patch.object(flow, "PLATFORM", self.platform), mock.patch.object(
            flow, "_clipboard_restore_original", None
        ), mock.patch.object(flow, "_clipboard_last_sequence", None):
            for external_copy in (False, True):
                with self.subTest(external_copy=external_copy):
                    self.text.delete("1.0", "end")
                    flow.pyperclip.copy("original fixture clipboard")
                    flow.inject(payload, trailing_space=False)
                    self.pump(0.2)
                    self.assertEqual(self.text.get("1.0", "end-1c"), payload,
                                     (keys, self.root.focus_get(), flow.pyperclip.paste()))
                    if external_copy:
                        flow.pyperclip.copy("new external copy")
                    self.pump(1.3)
                    self.assertEqual(flow.pyperclip.paste(), "new external copy"
                                     if external_copy else "original fixture clipboard")

    def test_direct_typing_delivers_exact_text(self):
        # Tk must process MappingNotify and keys concurrently with the sender.
        import threading
        errors = []
        for control in ("\n", "\t"):
            with self.assertRaises(ValueError):
                self.platform.write_keys("must not send" + control, 0)
        self.pump()
        self.assertEqual(self.text.get("1.0", "end-1c"), "")
        payload = "Flow café Ελληνικά 日本語 👋"
        def send():
            try:
                self.platform.write_keys(payload, 0.012)
            except Exception as exc:
                errors.append(exc)
        worker = threading.Thread(target=send, daemon=True)
        worker.start()
        deadline = time.monotonic() + 5
        while worker.is_alive() and time.monotonic() < deadline:
            self.pump(0.01)
        self.assertFalse(worker.is_alive(), "typing exceeded its test deadline")
        self.pump()
        self.assertFalse(errors, errors)
        self.assertEqual(self.text.get("1.0", "end-1c"), payload)

    def test_xdg_autostart_launches_real_script_with_reserved_path_characters(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from gi.repository import Gio
        import flow
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory) / 'Flow % $ ` " \\ test'
            base.mkdir()
            script = base / "flow.py"
            script.write_text('from pathlib import Path\nPath(__file__).with_suffix(".ran").write_text("ok")\n')
            with mock.patch.object(flow, "BASE_DIR", str(base)), mock.patch.dict(
                os.environ, {"XDG_CONFIG_HOME": directory}
            ):
                self.platform.set_autostart("FlowStateTest", True, flow.autostart_cmd())
                path = self.platform._autostart_file("FlowStateTest")
                launcher = Gio.DesktopAppInfo.new_from_filename(path)
                self.assertIsNotNone(launcher)
                self.assertTrue(launcher.launch([], None))
                deadline = time.monotonic() + 3
                while not script.with_suffix(".ran").exists() and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertEqual(script.with_suffix(".ran").read_text(), "ok")

    def test_stale_accessibility_bus_returns_none_without_native_abort(self):
        import subprocess
        code = ("from flow_platform import LinuxX11Platform; "
                "p=LinuxX11Platform(); p.active_window_handle=lambda:42; "
                "assert p.focused_edit_snapshot() is None; print('STALE_BUS_SAFE')")
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                                env={**os.environ, "DBUS_SESSION_BUS_ADDRESS": "unix:path=/no-such-flow-bus"},
                                timeout=8)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("STALE_BUS_SAFE", result.stdout)

    def test_atspi_reads_selection_tracks_fields_and_excludes_password(self):
        import subprocess
        import select
        from concurrent.futures import ThreadPoolExecutor
        from pathlib import Path
        self.assertTrue(os.environ.get("DBUS_SESSION_BUS_ADDRESS"),
                        "run this suite under dbus-run-session")
        child = subprocess.Popen(
            [sys.executable, str(Path(__file__).parent / "tools/linux_field_fixture.py")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
            env={**os.environ, "GTK_MODULES": "gail:atk-bridge", "NO_AT_BRIDGE": "0"},
        )
        def close():
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=3)
            child.stdin.close()
            child.stdout.close()
        self.addCleanup(close)
        self.assertTrue(select.select([child.stdout], [], [], 5)[0])
        self.assertEqual(child.stdout.readline().strip(), "ready")
        def snapshot(expected):
            deadline = time.monotonic() + 4
            result = None
            while time.monotonic() < deadline:
                result = self.platform.focused_edit_snapshot()
                if result and result["text"] == expected:
                    return result
                time.sleep(0.05)
            self.fail("AT-SPI field not ready: %r" % result)
        # Production correction watchers run on threads, and can overlap.
        # Exercise first-time native initialization there, not only on main.
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = [pool.submit(snapshot, "test fixture public") for _ in range(3)]
            results = [future.result(timeout=6) for future in futures]
        first = results[0]
        self.assertEqual((first["selection_start"], first["selection_end"]), (5, 12))
        child.stdin.write("other\n")
        child.stdin.flush()
        other = snapshot("test fixture other")
        self.assertNotEqual(first["control"], other["control"])
        child.stdin.write("password\n")
        child.stdin.flush()
        deadline = time.monotonic() + 4
        password_focused = False
        import pyatspi
        def focused_password(node, depth=0):
            if depth > 12:
                return False
            try:
                if (node.getRole() == pyatspi.ROLE_PASSWORD_TEXT
                        and node.getState().contains(pyatspi.STATE_FOCUSED)):
                    return True
                return any(focused_password(node.getChildAtIndex(i), depth + 1)
                           for i in range(node.childCount))
            except Exception:
                return False
        while time.monotonic() < deadline:
            if focused_password(pyatspi.Registry.getDesktop(0)):
                password_focused = True
                break
            time.sleep(0.05)
        self.assertTrue(password_focused, "password fixture did not gain focus")
        self.assertIsNone(self.platform.focused_edit_snapshot())


if __name__ == "__main__":
    unittest.main()
