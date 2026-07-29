"""The workbench rewrites the source in place, so its rewriter is tested.

`_set_constant` is the only thing in the tool that can damage the repository,
and the two ways it can do that quietly are the ones under test: reflowing a
value that did not change, and eating the comment that explains it."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "tools", "workbench"))
import workbench                                                  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
