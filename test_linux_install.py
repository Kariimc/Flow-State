"""Linux install paths must keep writable data away from packaged code."""
import os
import tempfile
import unittest
from unittest import mock

import flow


class LinuxInstallPaths(unittest.TestCase):
    def test_installed_linux_uses_xdg_data_and_seeds_without_overwrite(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(
            flow.sys, "platform", "linux"
        ), mock.patch.dict(os.environ, {"FLOW_STATE_INSTALLED": "1", "XDG_DATA_HOME": directory}):
            code, data = flow._app_dirs()
            self.assertEqual(data, os.path.join(directory, "flow-state"))
            self.assertNotEqual(code, data)
            with mock.patch.object(flow, "APP_DIR", code), mock.patch.object(flow, "BASE_DIR_", data):
                flow._seed_user_files()
                path = os.path.join(data, "dictionary.txt")
                self.assertTrue(os.path.isfile(path))
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write("user words")
                flow._seed_user_files()
                with open(path, encoding="utf-8") as handle:
                    self.assertEqual(handle.read(), "user words")

    def test_linux_source_autostart_points_to_code_not_data(self):
        with mock.patch.object(flow.sys, "platform", "linux"), mock.patch.object(
            flow, "APP_DIR", "/opt/Flow State"
        ), mock.patch.object(flow, "BASE_DIR", "/home/user/data"), mock.patch.object(
            flow.sys, "frozen", False, create=True
        ):
            self.assertIn("/opt/Flow State/flow.py", flow.autostart_cmd())

    def test_installed_autostart_preserves_data_mode_across_login(self):
        with mock.patch.object(flow.sys, "platform", "linux"), mock.patch.object(
            flow.sys, "frozen", False, create=True
        ), mock.patch.dict(os.environ, {"FLOW_STATE_INSTALLED": "1"}):
            command = flow.autostart_cmd()
            self.assertTrue(command.startswith('"/usr/bin/env" "FLOW_STATE_INSTALLED=1" '))


if __name__ == "__main__":
    unittest.main()
