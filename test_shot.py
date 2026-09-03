"""`tools/shot.py` photographs the real app, so it must not disturb it.

The tool exists to make looking cheap, which only helps if looking is also
safe: a screenshot that writes history, settings or the overlay's saved
position would make checking the app cost more than not checking it. The
preview pill already moved the real pill once this way."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "tools"))
import shot                                                       # noqa: E402


class BadgeShotTests(unittest.TestCase):
    """The cheapest mode, and the one most often needed: no display at all."""

    def test_it_writes_one_strip_at_the_sizes_asked_for(self):
        with tempfile.TemporaryDirectory() as folder:
            out = os.path.join(folder, "badge.png")
            shot.main(["--out", out, "badge", "--sizes", "34,96",
                       "--theme", "light"])
            self.assertTrue(os.path.exists(out))
            from PIL import Image
            with Image.open(out) as sheet:
                # both badges plus the gaps between and around them
                self.assertGreaterEqual(sheet.width, 34 + 96)
                self.assertGreaterEqual(sheet.height, 96)

    def test_both_themes_are_wider_than_one(self):
        with tempfile.TemporaryDirectory() as folder:
            from PIL import Image
            widths = {}
            for theme in ("light", "both"):
                out = os.path.join(folder, "%s.png" % theme)
                shot.main(["--out", out, "badge", "--sizes", "34",
                           "--theme", theme])
                with Image.open(out) as sheet:
                    widths[theme] = sheet.width
            self.assertGreater(widths["both"], widths["light"])


class SafetyTests(unittest.TestCase):
    def test_taking_a_picture_never_touches_the_apps_own_state(self):
        """Specifically the overlay's saved position: taking a screenshot is
        not a reason to move where the user's pill lives."""
        import flow

        before = {
            "base": flow.BASE_DIR,
            "pos": flow.Overlay.POS_FILE,
            "theme": flow.THEME,
            "history": flow.HISTORY,
        }
        with tempfile.TemporaryDirectory() as folder:
            with shot._patched(folder):
                self.assertEqual(flow.BASE_DIR, folder)
                self.assertTrue(flow.Overlay.POS_FILE.startswith(folder),
                                "the pill's position file was not redirected")
                self.assertIsNot(flow.HISTORY, before["history"])
            with shot._theme("dark"):
                self.assertEqual(flow.THEME, "dark")

        self.assertEqual(flow.BASE_DIR, before["base"])
        self.assertEqual(flow.Overlay.POS_FILE, before["pos"])
        self.assertEqual(flow.THEME, before["theme"])
        self.assertIs(flow.HISTORY, before["history"])

    def test_the_strip_never_magnifies_what_it_is_showing(self):
        """A badge blown up so its pixels are countable reads as broken even
        when it is fine. That misread cost a round of its own, so the layout
        pastes at true size and the assertion says so."""
        from PIL import Image

        images = [Image.new("RGB", (34, 34)), Image.new("RGB", (96, 96))]
        sheet = shot._strip(images, gap=10)
        self.assertEqual(sheet.width, 34 + 96 + 30)
        self.assertEqual(sheet.height, 96 + 20)


if __name__ == "__main__":
    unittest.main()
