"""The workbench rewrites the source in place, so its rewriter is tested.

`_set_constant` is the only thing in the tool that can damage the repository,
and the two ways it can do that quietly are the ones under test: reflowing a
value that did not change, and eating the comment that explains it."""
import os
import sys
import tempfile
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "tools", "workbench"))
import workbench                                                  # noqa: E402

from test_quiet import demand_screen                              # noqa: E402


class SetConstantTests(unittest.TestCase):
    def rewrite(self, text, prefix, value):
        return workbench._set_constant(text, prefix, value)

    def test_an_unchanged_value_is_left_exactly_alone(self):
        """The trap this was written for: 0.60 and 0.6 are the same setting,
        and a formatter that reflowed one into the other put a diff on every
        file every time Apply was pressed."""
        for literal, applied in (("0.60", "0.6"), ("0.910", "0.91"),
                                 ("8", "8"), ("(0.117, 0.910)", "(0.117, 0.91)")):
            with self.subTest(literal=literal):
                text = "X = %s        # why\n" % literal
                out, changed = self.rewrite(text, "X = ", applied)
                self.assertFalse(changed)
                self.assertEqual(out, text)

    def test_a_changed_value_is_written_and_keeps_its_comment_column(self):
        text = "SIDEBAR_W = 170        # px\n"
        out, changed = self.rewrite(text, "SIDEBAR_W = ", "186")
        self.assertTrue(changed)
        self.assertEqual(out, "SIDEBAR_W = 186        # px\n")
        self.assertEqual(out.index("#"), text.index("#"))

    def test_a_wider_value_eats_the_gap_and_keeps_the_comment(self):
        """A longer value takes its room out of the padding, and once the
        padding is gone it pushes the comment right rather than colliding
        with it. Either way the comment survives with a space in front."""
        for value, gap in (("12345", "  "), ("1234567890123", " ")):
            with self.subTest(value=value):
                out, _changed = self.rewrite("N = 8      # note\n",
                                             "N = ", value)
                self.assertEqual(out, "N = %s%s# note\n" % (value, gap))

    def test_a_line_with_no_comment_gains_no_trailing_space(self):
        out, _changed = self.rewrite("N = 8\n", "N = ", "9")
        self.assertEqual(out, "N = 9\n")

    def test_a_string_value_is_quoted_and_a_number_is_not(self):
        out, _c = self.rewrite('S = "curves"   # style\n', "S = ", "bars")
        self.assertIn('S = "bars"', out)
        out, _c = self.rewrite("N = 1\n", "N = ", "2")
        self.assertIn("N = 2", out)

    def test_a_missing_name_reports_rather_than_passing_silently(self):
        """A typo in the knob table must not look like a successful write."""
        out, changed = self.rewrite("A = 1\n", "MISSING = ", "2")
        self.assertIsNone(changed)
        self.assertEqual(out, "A = 1\n")

    def test_only_the_first_definition_is_touched(self):
        text = "N = 1  # real\nif x:\n    N = 2  # local\n"
        out, _c = self.rewrite(text, "N = ", "5")
        self.assertIn("N = 5  # real", out)
        self.assertIn("    N = 2  # local", out)

    def test_the_tuple_form_round_trips(self):
        text = "WAVE_BAND = (0.117, 0.910)                 # of pill height\n"
        out, changed = self.rewrite(text, "WAVE_BAND = ", "(0.12, 0.9)")
        self.assertTrue(changed)
        self.assertIn("WAVE_BAND = (0.12, 0.9)", out)
        self.assertIn("# of pill height", out)


class KnobTableTests(unittest.TestCase):
    def test_every_knob_names_a_constant_that_exists(self):
        """The apply reports a missing name rather than skipping it, but a
        table that cannot be applied at all is worth catching here."""
        for _group, knobs in workbench.KNOBS:
            for target, name, _label, _kind, _lo, _hi, _step in knobs:
                with self.subTest(name=name):
                    self.assertTrue(hasattr(target, name))
        for target, name, _label, _options in workbench.CHOICES:
            with self.subTest(name=name):
                self.assertTrue(hasattr(target, name))

    def test_every_knob_starts_inside_its_own_range(self):
        """A slider whose default sits outside its bounds silently moves the
        value the moment the panel is built."""
        for _group, knobs in workbench.KNOBS:
            for target, name, _label, _kind, low, high, _step in knobs:
                with self.subTest(name=name):
                    self.assertGreaterEqual(getattr(target, name), low)
                    self.assertLessEqual(getattr(target, name), high)

    def test_every_choice_offers_the_value_the_source_currently_holds(self):
        for target, name, _label, options in workbench.CHOICES:
            with self.subTest(name=name):
                self.assertIn(getattr(target, name), options)

    def test_every_knob_target_has_a_file_to_write_to(self):
        targets = [t for _g, knobs in workbench.KNOBS for t, *_ in knobs]
        targets += [t for t, *_ in workbench.CHOICES]
        for target in targets:
            with self.subTest(target=target):
                self.assertIn(target, workbench.FILES)

class EmbeddedPillTests(unittest.TestCase):
    """The workbench's docstring claimed it drove the real `flow.Overlay`
    while it built no overlay at all, so the pill could only ever be seen as
    a full bar - and the one geometry with its own constant, the rested F,
    was the one you could not look at. These pin both halves."""

    def setUp(self):
        demand_screen()
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def pill(self):
        overlay = workbench.flow.Overlay(master=self.root)
        # Parked far off any monitor. A real pill on a real desktop is a real
        # window over Kariim's work, every time these tests run.
        overlay.root.geometry("+-4000+-4000")
        self.addCleanup(overlay.root.destroy)
        return overlay

    def test_the_overlay_can_be_embedded_beside_another_window(self):
        """Without a master it owns the process root, which cannot be put
        next to the Hub - a second `tk.Tk()` is a second interpreter."""
        overlay = self.pill()
        self.assertIsInstance(getattr(overlay.root, "controller", overlay.root), tk.Toplevel)
        self.assertIs(overlay.root.master, self.root)

    def test_resting_follows_REST_SCALE_and_is_reversible(self):
        overlay = self.pill()
        full = (overlay.cur_w, overlay.cur_h)

        sizes = {}
        for scale in (0.5, 0.8, 1.0):
            with mock.patch.object(workbench.flow, "REST_SCALE", scale):
                overlay.rest_w, overlay.rest_h = workbench.flow_pill.rest_size(
                    overlay.H * scale, overlay.theme,
                    workbench.flow.ASSETS_DIR)
                overlay.resting = False
                overlay._enter_rest()
                sizes[scale] = (overlay.cur_w, overlay.cur_h)
                overlay._leave_rest()

        for scale, size in sizes.items():
            with self.subTest(scale=scale):
                self.assertLess(size[0], full[0],
                                "rest at %s was not smaller than the bar" % scale)
        self.assertLess(sizes[0.5], sizes[0.8])
        self.assertLess(sizes[0.8], sizes[1.0])
        self.assertEqual((overlay.cur_w, overlay.cur_h), full,
                         "leaving rest did not restore the bar")

    def test_the_panel_itself_puts_a_real_pill_on_screen(self):
        """The one that matters, and the one that was missing.

        Testing that `Overlay` *can* be embedded says nothing about whether
        the workbench embeds it - it did not, for a whole release, while its
        docstring said it did. So this builds the actual panel and asks the
        object it built."""
        import test_flow_hub as hub_tests

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patches = [
            mock.patch.object(workbench.flow, "BASE_DIR", temp.name),
            mock.patch.object(workbench.flow, "DICT", SimpleNamespace(
                path=os.path.join(temp.name, "dictionary.txt"))),
            mock.patch.object(workbench.flow, "HISTORY", hub_tests.FakeHistory()),
            mock.patch.object(workbench.flow, "CORRECTIONS", hub_tests.FakeCorrections()),
            mock.patch.object(workbench.flow, "RECOVERY", hub_tests.FakeRecovery()),
            mock.patch.object(workbench.flow, "DELIVERY", hub_tests.FakeDelivery()),
            mock.patch.object(workbench.flow, "get_autostart", return_value=False),
            mock.patch.object(workbench.flow, "available_microphones", return_value=[]),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

        panel = workbench.Workbench(self.root)

        def teardown():
            # before the root goes, and in this order: the Hub schedules
            # `after` callbacks on its own toplevel, so cancelling them after
            # that toplevel is gone is what raises "can't delete Tcl command"
            hub_tests.cancel_tk_callbacks(self.root, panel.hub.top)
            for window in (panel.overlay.root, panel.hub.top):
                try:
                    window.destroy()
                except tk.TclError:
                    pass

        self.addCleanup(teardown)
        self.root.update_idletasks()

        self.assertIsNotNone(panel.overlay, "the panel built no pill")
        self.assertIsInstance(getattr(panel.overlay.root, "controller", panel.overlay.root), tk.Toplevel)
        full = (panel.overlay.cur_w, panel.overlay.cur_h)

        panel.rest_var.set("rested (the F)")
        self.root.update_idletasks()
        rested = (panel.overlay.cur_w, panel.overlay.cur_h)
        self.assertLess(rested[0], full[0],
                        "the rest control did not shrink the pill")

        panel.rest_var.set("full bar")
        self.root.update_idletasks()
        self.assertEqual((panel.overlay.cur_w, panel.overlay.cur_h), full)

        panel.state_var.set("idle")
        self.root.update_idletasks()
        self.assertEqual(panel.overlay.state, "idle")

    def test_the_panel_never_opens_taller_than_the_screen(self):
        """The panel opened at a hardcoded 900px. On a laptop - and on any
        scaled display, where the same pixels buy less screen - the bottom of
        the window sat below the bottom of the monitor, taking the pill
        controls and the Apply button with it. Nothing looked broken; those
        controls simply were not on screen, which reads as the tool not
        having them."""
        for screen in (600, 720, 768, 800, 900, 1080, 1440, 2160):
            with self.subTest(screen=screen):
                height = workbench.fit_height(screen)
                self.assertLessEqual(
                    30 + height, screen,
                    "a %dpx window opens past the bottom of a %dpx screen"
                    % (height, screen))
                self.assertGreater(height, 300, "unusably short")
        # and it still uses the room a tall screen has
        self.assertGreater(workbench.fit_height(1440),
                           workbench.fit_height(768))

    def test_a_preview_pill_never_writes_the_apps_saved_position(self):
        """The workbench's pill is dragged around constantly while tuning,
        and every drop was writing `overlay_pos.txt`. The next real launch
        then put the app's pill wherever the workbench had last left it -
        beside a Hub that was no longer there. A preview may move; it does
        not get to decide where the app's pill lives."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        pos_file = os.path.join(temp.name, "overlay_pos.txt")
        with open(pos_file, "w") as handle:
            handle.write("anchor=bottom-center")

        with mock.patch.object(workbench.flow.Overlay, "POS_FILE", pos_file):
            preview = self.pill()
            self.assertTrue(preview.preview)
            preview.pos = (11, 22)
            preview._save_pos()
            self.assertEqual(open(pos_file).read(), "anchor=bottom-center",
                             "the preview overwrote the app's position")

            # and the app's own pill, which owns the file, still writes it
            owner = workbench.flow.Overlay.__new__(workbench.flow.Overlay)
            owner.preview = False
            owner.pos = (11, 22)
            owner.POS_FILE = pos_file
            owner._save_pos()
            self.assertEqual(open(pos_file).read(), "xy=11,22")

    def test_the_panel_offers_every_state_the_pill_can_be_in(self):
        """A state missing from the list is a state that cannot be tuned."""
        self.assertEqual(set(workbench.STATES),
                         set(workbench.flow.Overlay.DOTS))

if __name__ == "__main__":
    unittest.main()
