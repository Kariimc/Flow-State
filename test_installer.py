"""The installer, proven against a pretend home folder.

It is never run against the real one. Kariim already has a Flow State
shortcut on his Desktop that runs the copy in this project folder, with all
of his history beside it; an installer that overwrote it would silently move
him onto an empty install, and an uninstaller that deleted it would take his
way into the app with it. Both of those are tested here, on a Desktop made
for the test.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

if sys.platform != "win32":
    raise unittest.SkipTest("Windows installer requires Windows registry and shortcuts")

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "packaging"))
import install                                                    # noqa: E402


def _target_of(link):
    out = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command",
         "(New-Object -COM WScript.Shell).CreateShortcut('%s').TargetPath"
         % link],
        capture_output=True, text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return out.stdout.strip()


class PretendHome:
    """A home folder with a Desktop and an AppData, and nothing real in it."""

    def __init__(self, folder):
        self.home = folder
        self.desktop = os.path.join(folder, "Desktop")
        self.local = os.path.join(folder, "AppData", "Local")
        for path in (self.desktop, self.local):
            os.makedirs(path, exist_ok=True)
        self.payload = os.path.join(folder, "payload")
        os.makedirs(self.payload, exist_ok=True)
        # a stand-in for the program; the installer only ever copies it
        with open(os.path.join(self.payload, "Flow State.exe"), "wb") as f:
            f.write(b"not a real program")

    def env(self):
        return mock.patch.dict(
            os.environ, {"LOCALAPPDATA": self.local, "USERPROFILE": self.home})


class InstallerTests(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.home = PretendHome(self.folder.name)
        # the registry entry is the one thing that cannot be faked with a
        # folder, and writing to the real one is not this test's business
        self.addCleanup(mock.patch.object(install, "_register").stop)
        mock.patch.object(install, "_register").start()
        self.addCleanup(mock.patch.object(
            install, "_bundled", return_value=self.home.payload).stop)
        mock.patch.object(install, "_bundled",
                          return_value=self.home.payload).start()

    def test_it_installs_and_leaves_a_working_shortcut(self):
        with self.home.env():
            self.assertEqual(install.install(), 0)
            link = os.path.join(self.home.desktop, "Flow State.lnk")
            self.assertTrue(os.path.exists(link), "no Desktop shortcut")
            self.assertTrue(
                _target_of(link).startswith(install.target()),
                "the shortcut does not run the copy that was installed")

    def test_a_shortcut_of_his_own_is_never_overwritten(self):
        """The whole reason this file exists."""
        mine = os.path.join(self.home.desktop, "Flow State.lnk")
        elsewhere = os.path.join(self.home.home, "project", "python.exe")
        os.makedirs(os.path.dirname(elsewhere), exist_ok=True)
        open(elsewhere, "wb").close()
        with self.home.env():
            install._shortcut(mine, elsewhere, "his own copy")
            self.assertEqual(_target_of(mine), elsewhere)

            install.install()

            self.assertEqual(_target_of(mine), elsewhere,
                             "the installer overwrote his own shortcut")
            self.assertTrue(
                os.path.exists(os.path.join(
                    self.home.desktop, "Flow State (installed).lnk")),
                "it did not put its own shortcut anywhere")

    def test_removing_leaves_a_shortcut_of_his_own_alone(self):
        mine = os.path.join(self.home.desktop, "Flow State.lnk")
        elsewhere = os.path.join(self.home.home, "project", "python.exe")
        os.makedirs(os.path.dirname(elsewhere), exist_ok=True)
        open(elsewhere, "wb").close()
        with self.home.env():
            install._shortcut(mine, elsewhere, "his own copy")
            install.install()
            install.uninstall()

            self.assertEqual(_target_of(mine), elsewhere,
                             "removing took his own shortcut with it")
            self.assertFalse(os.path.isdir(install.target()),
                             "the installed copy is still there")

    def test_removing_keeps_the_settings_and_history(self):
        with self.home.env():
            install.install()
            mine = os.path.join(self.home.local, "Flow State")
            os.makedirs(mine, exist_ok=True)
            with open(os.path.join(mine, "settings.json"), "w") as handle:
                handle.write("{}")

            install.uninstall()

            self.assertTrue(
                os.path.exists(os.path.join(mine, "settings.json")),
                "uninstalling deleted the user's own settings")


if __name__ == "__main__":
    unittest.main()
