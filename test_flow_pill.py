import math
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
from PIL import Image

import flow_pill

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")


class FakeCanvas:
    """Records what a style draws, so the styles can be exercised without a
    display. Every style is only allowed to create items in build() and to
    move them in apply(), which is exactly what this can tell apart."""

    def __init__(self):
        self.items = {}
        self.moves = []
        self._next = 0

    def _create(self, kind, coords):
        self._next += 1
        self.items[self._next] = {"kind": kind, "coords": list(coords)}
        return self._next

    def create_line(self, *coords, **_kw):
        return self._create("line", coords)

    def create_rectangle(self, *coords, **_kw):
        return self._create("rectangle", coords)

    def create_oval(self, *coords, **_kw):
        return self._create("oval", coords)

    def create_polygon(self, *coords, **_kw):
        return self._create("polygon", coords)

    def coords(self, item, *values):
        self.moves.append(item)
        self.items[item]["coords"] = list(values)

    def itemconfigure(self, *_args, **_kw):
        pass

    def delete(self, item):
        self.items.pop(item, None)


def levels(panel, bands=6):
    return [0.8 + (math.sin(i * 1.3) + 1) / 2 * (panel.amp - 0.8)
            for i in range(bands)]


class WaveStyleTests(unittest.TestCase):
    def setUp(self):
        self.panel, self.badge = flow_pill.pill_layout(190, 26)

    def test_every_advertised_style_is_selectable_and_labelled(self):
        self.assertEqual(len(flow_pill.STYLES), len(set(flow_pill.STYLE_KEYS)))
        self.assertEqual(len(flow_pill.STYLES), len(set(flow_pill.STYLE_LABELS)))
        for key, label in zip(flow_pill.STYLE_KEYS, flow_pill.STYLE_LABELS):
            with self.subTest(style=key):
                self.assertEqual(flow_pill.LABEL_TO_KEY[label], key)
                self.assertEqual(flow_pill.KEY_TO_LABEL[key], label)
                self.assertIs(flow_pill.style_class(key).key, key)
        self.assertIn(flow_pill.DEFAULT_STYLE, flow_pill.STYLE_KEYS)

    def test_each_style_draws_inside_the_panel_and_only_moves_on_update(self):
        for cls in flow_pill.STYLES:
            for theme in ("light", "dark"):
                with self.subTest(style=cls.key, theme=theme):
                    canvas = FakeCanvas()
                    style = cls(canvas, self.panel, 6, theme)
                    self.assertTrue(style.items)
                    created = set(canvas.items)
                    canvas.moves.clear()
                    style.apply(levels(self.panel), [i * 1.7 for i in range(6)])
                    self.assertEqual(set(canvas.items), created,
                                     "apply() must not create canvas items")
                    self.assertTrue(canvas.moves)
                    for item in style.items + style.accents:
                        pairs = canvas.items[item]["coords"]
                        xs, ys = pairs[0::2], pairs[1::2]
                        self.assertGreaterEqual(min(xs), self.panel.x0 - 2)
                        self.assertLessEqual(max(xs), self.panel.x1 + 2)
                        self.assertGreaterEqual(min(ys), self.panel.y0 - 2)
                        self.assertLessEqual(max(ys), self.panel.y1 + 2)

    def test_a_style_that_is_not_shipped_falls_back_to_the_signature_curves(self):
        for junk in ("", "spectrogram", None, 7):
            with self.subTest(value=junk):
                self.assertIs(flow_pill.style_class(junk), flow_pill.OctaveCurves)

    def test_a_theme_that_is_not_shipped_still_leaves_a_colour_to_draw_in(self):
        for junk in ("", "sepia", None):
            with self.subTest(value=junk):
                self.assertEqual(flow_pill.theme_name(junk), "light")
                style = flow_pill.OctaveCurves(
                    FakeCanvas(), self.panel, 6, junk)
                self.assertIn(style.ink, flow_pill.INK_BY_THEME.values())
        self.assertEqual(flow_pill.theme_name("dark"), "dark")

    def test_a_silent_room_still_leaves_every_style_something_to_draw(self):
        for cls in flow_pill.STYLES:
            with self.subTest(style=cls.key):
                canvas = FakeCanvas()
                style = cls(canvas, self.panel, 6)
                style.apply([0.0] * 6, [0.0] * 6)
                for item in style.items + style.accents:
                    coords = canvas.items[item]["coords"]
                    self.assertTrue(coords)
                    self.assertTrue(all(math.isfinite(v) for v in coords))


class PillLayoutTests(unittest.TestCase):
    def test_the_waveform_never_reaches_the_badge_or_the_rounded_end(self):
        for width, height in ((190, 26), (240, 32), (400, 60)):
            with self.subTest(size=(width, height)):
                panel, (bx, by, br) = flow_pill.pill_layout(width, height)
                self.assertGreater(panel.x0, bx + br,
                                   "panel must start clear of the F badge")
                self.assertLess(panel.x1, width)
                self.assertGreater(panel.y0, 0)
                self.assertLess(panel.y1, height)
                self.assertGreater(panel.amp, 0)

    def test_grid_lines_stay_inside_the_panel(self):
        panel, _ = flow_pill.pill_layout(190, 26)
        lines = flow_pill.grid_lines(panel)
        self.assertTrue(lines)
        self.assertGreaterEqual(min(lines), panel.x0)
        self.assertLess(max(lines), panel.x1)


class PillArtTests(unittest.TestCase):
    """The pill the overlay shows is the shipped art, so these read the
    committed PNGs rather than a stand-in."""

    def test_both_themes_rebuild_at_the_size_the_overlay_asks_for(self):
        for theme in ("light", "dark"):
            with self.subTest(theme=theme):
                image = flow_pill.build_pill_image(190, 26, theme, ASSETS)
                self.assertIsNotNone(image, "shipped pill art should load")
                self.assertEqual(image.size, (190, 26))

    def test_missing_art_reports_back_instead_of_raising(self):
        self.assertIsNone(
            flow_pill.build_pill_image(190, 26, "light", ASSETS + "-gone"))

    def test_the_paper_under_every_reachable_point_is_solid_and_unpainted(self):
        """The panel now runs to the paper's rounded end, so its corners sit
        outside the pill entirely. What must hold is that everywhere the
        waveform can actually reach is opaque paper with the art's own curves
        flattened away - which is the job `Panel.reach` does."""
        keyed = np.array([int(flow_pill.KEY_COLOR[i:i + 2], 16)
                          for i in (1, 3, 5)])
        for theme in ("light", "dark"):
            with self.subTest(theme=theme):
                image = flow_pill.build_pill_image(125, 18, theme, ASSETS)
                panel, _ = flow_pill.pill_layout(125, 18)
                a = np.asarray(image).astype(np.int16)
                checked = 0
                for x in range(panel.x0, panel.x1 + 1):
                    half = panel.amp * panel.reach(x)
                    for y in (panel.mid - half, panel.mid + half):
                        px = a[int(round(y)), x]
                        self.assertFalse(
                            np.all(px == keyed),
                            "key colour reachable at x=%d" % x)
                        self.assertLess(
                            int(px.max() - px.min()), flow_pill.CURVE_SAT,
                            "painted art reachable at x=%d" % x)
                        checked += 1
                self.assertGreater(checked, 100)

    def test_no_style_leaves_a_blunt_end_against_the_rounded_cap(self):
        """The trace has to settle into the cap. Anything still at full size
        where the paper has run out reads as a square end stuck on the edge."""
        panel, _ = flow_pill.pill_layout(125, 18)
        for cls in flow_pill.STYLES:
            if cls.key == "pulse":
                continue                      # centred; never reaches the cap
            with self.subTest(style=cls.key):
                canvas = FakeCanvas()
                style = cls(canvas, panel, 6)
                style.apply(levels(panel), [i * 1.7 for i in range(6)])
                for item in style.items + style.accents:
                    pairs = canvas.items[item]["coords"]
                    xs, ys = pairs[0::2], pairs[1::2]
                    for x, y in zip(xs, ys):
                        if x >= panel.x1 - 0.5:
                            self.assertLessEqual(
                                abs(y - panel.mid), 1.0,
                                "%s still has height at the cap" % cls.key)

    def test_the_octave_curves_carry_no_endpoint_markers(self):
        """They were plotted squares back when the trace stopped mid-panel.
        Against the rounded end they read as the trace being cut off."""
        panel, _ = flow_pill.pill_layout(125, 18)
        canvas = FakeCanvas()
        style = flow_pill.OctaveCurves(canvas, panel, 6)
        self.assertEqual(style.accents, [])
        kinds = {canvas.items[i]["kind"] for i in style.items}
        self.assertEqual(kinds, {"line"})

    def test_nothing_is_drawn_left_of_the_f_badge(self):
        # The floor is the smallest of these on purpose: it is the smallest
        # pill the app can be put into, so it is the one where WAVE_PAD is
        # tightest. See PillFloorTests below for why 125 by 18 is not here.
        import flow

        for width, height in (flow.PILL_FLOOR, (190, 26), (320, 40)):
            with self.subTest(size=(width, height)):
                panel, badge = flow_pill.pill_layout(width, height)
                self.assertGreaterEqual(panel.x0, badge[0] + badge[2])
                for cls in flow_pill.STYLES:
                    canvas = FakeCanvas()
                    style = cls(canvas, panel, 6)
                    style.apply(levels(panel), [0.0] * 6)
                    for item in style.items + style.accents:
                        xs = canvas.items[item]["coords"][0::2]
                        self.assertGreaterEqual(
                            min(xs), badge[0] + badge[2] - 0.5,
                            "%s draws over the badge" % cls.key)

    def test_the_trace_closes_before_the_paper_runs_out(self):
        panel, _ = flow_pill.pill_layout(125, 18)
        self.assertEqual(panel.reach(panel.x0), 1.0)
        self.assertEqual(panel.reach(panel.x1), 0.0)
        mid = (panel.x0 + panel.x1) // 2
        self.assertEqual(panel.reach(mid), 1.0)
        # monotonically closing, never negative
        seq = [panel.reach(x) for x in range(panel.x0, panel.x1 + 1)]
        self.assertTrue(all(b <= a for a, b in zip(seq, seq[1:])))
        self.assertTrue(all(v >= 0 for v in seq))

    def _gem_core(self, image, height):
        """The middle of the crystal in a rebuilt pill, away from its edges."""
        a = np.asarray(image).astype(int)[:, :, :3]
        _panel, (bx, by, br) = flow_pill.pill_layout(image.width, height)
        xs = [bx - br + fx * 2 * br for fx, _fy in flow_pill.GEM_POLY]
        ys = [by - br + fy * 2 * br for _fx, fy in flow_pill.GEM_POLY]
        w, h = max(xs) - min(xs), max(ys) - min(ys)
        return a[int(min(ys) + 0.35 * h):int(min(ys) + 0.72 * h),
                 int(min(xs) + 0.30 * w):int(min(xs) + 0.70 * w)]

    def test_the_crystal_is_recut_in_obsidian(self):
        """Volcanic glass, not a pale crystal: the body has to sit near black
        while the F beside it keeps its foil."""
        height = 340
        for theme in ("light", "dark"):
            with self.subTest(theme=theme):
                image = flow_pill.build_pill_image(
                    height * 7, height, theme, ASSETS)
                core = self._gem_core(image, height)
                # the median, not the mean: obsidian's whole look is a black
                # body under a hard specular, and the specular drags a mean
                # far above what the glass actually reads as
                self.assertLess(int(np.median(core)), 45)
                self.assertGreaterEqual(int(core.max()), 120,
                                        "the facets should still catch light")

    def test_the_obsidian_leaves_the_foil_on_the_f(self):
        height = 340
        image = flow_pill.build_pill_image(height * 7, height, "light", ASSETS)
        a = np.asarray(image).astype(int)[:, :, :3]
        _panel, (bx, by, br) = flow_pill.pill_layout(image.width, height)
        # a block of the F's stem, clear of the crystal
        stem = a[int(by - br * 0.2):int(by + br * 0.2),
                 int(bx + br * 0.1):int(bx + br * 0.5)]
        chroma = stem.max(axis=2) - stem.min(axis=2)
        self.assertGreater(int(chroma.max()), 60, "the F lost its holofoil")

    def test_the_caps_keep_their_shape_when_the_pill_is_stretched(self):
        """Only the middle is stretched, so a wider pill has to leave the
        cap columns pixel-identical instead of squashing the whole art."""
        narrow = flow_pill.build_pill_image(190, 26, "light", ASSETS)
        wide = flow_pill.build_pill_image(320, 26, "light", ASSETS)
        cap = int(flow_pill.SPLIT_LEFT * 26 / flow_pill.ART_RATIO)
        self.assertEqual(
            narrow.crop((0, 0, cap, 26)).tobytes(),
            wide.crop((0, 0, cap, 26)).tobytes(),
        )

    def test_the_key_colour_is_kept_off_the_pill_itself(self):
        image = flow_pill.build_pill_image(190, 26, "light", ASSETS)
        a = np.asarray(image)
        keyed = tuple(int(flow_pill.KEY_COLOR[i:i + 2], 16) for i in (1, 3, 5))
        transparent = np.all(a == np.array(keyed), axis=2)
        # the corners fall outside the stadium, the centre never should
        self.assertTrue(transparent[0, 0])
        self.assertFalse(transparent[13, 95])


class ShippedArtTests(unittest.TestCase):
    """The committed brand PNGs, as `assets/build_assets.py` writes them."""

    def test_the_desktop_icon_is_cut_to_the_icon_and_nothing_else(self):
        """Same regression as the pills: the icon's drop shadow reads as
        subject, so a detected box ran past the rounded square and left bare
        export checkerboard down its left and bottom edges."""
        art = Image.open(os.path.join(ASSETS, "flow-icon.png")).convert("RGBA")
        a = np.asarray(art).astype(np.int16)
        alpha, lum = a[:, :, 3], a[:, :, :3].mean(axis=2)
        x0, y0, x1, y1 = art.getbbox()
        w, h = x1 - x0, y1 - y0
        self.assertGreater((alpha[y0 + h // 3:y1 - h // 3,
                                  x0 + w // 3:x1 - w // 3] > 200).mean(), 0.999)
        # Surviving checkerboard is opaque, so alpha alone cannot see it. It
        # is mid-gray though (the export's two shades sit near 120 and 185),
        # while the icon's own outer bevel is dark navy and tops out under
        # 90 - so a bright pixel in the outermost ring is background that the
        # mask failed to cut.
        ring = np.zeros(alpha.shape, bool)
        band = max(2, int(min(w, h) * 0.03))
        ring[y0:y1, x0:x1] = True
        ring[y0 + band:y1 - band, x0 + band:x1 - band] = False
        edge = lum[ring & (alpha > 200)]
        self.assertTrue(edge.size)
        self.assertLess(int(edge.max()), 105)

    def test_the_pill_art_is_cut_to_the_pill_and_nothing_else(self):
        """The pills are masked to measured bounds precisely because a
        detected box is taller than the pill and leaves a band of bare export
        checkerboard along the bottom. That regression is exactly an alpha
        channel that stops matching the stadium, so assert the stadium."""
        for name in ("pill-light.png", "pill-dark.png"):
            with self.subTest(art=name):
                art = Image.open(os.path.join(ASSETS, name)).convert("RGBA")
                alpha = np.asarray(art).astype(np.int16)[:, :, 3]
                h, w = alpha.shape
                r = h / 2.0
                ys = np.arange(h)[:, None]
                xs = np.arange(w)[None, :]
                cx = np.clip(xs, r, w - r)
                dist = np.hypot(xs - cx, ys - (h - 1) / 2.0)
                self.assertGreater((alpha[dist <= r - 4] > 200).mean(), 0.999)
                self.assertGreater((alpha[dist >= r + 2] < 40).mean(), 0.999)

    def test_the_waveform_art_keeps_whole_strokes(self):
        """The old global luminance key bit chunks out of the curves where a
        stroke desaturated; the chroma key must leave them continuous."""
        art = Image.open(os.path.join(ASSETS, "waveform.png")).convert("RGBA")
        alpha = np.asarray(art).astype(np.int16)[:, :, 3]
        # Every column of the artwork carries at least one stroke. The
        # threshold sits below half alpha so the two anti-aliased columns the
        # crop ends on still count as covered.
        covered = (alpha > 64).sum(axis=0)
        self.assertEqual(int((covered == 0).sum()), 0)


if __name__ == "__main__":
    unittest.main()

class BadgeSourceTests(unittest.TestCase):
    """The badge takes its pixels from a high-resolution asset when one is
    shipped, and from the pill art when it is not. Both paths matter: the
    fallback is what keeps the mark working with no extra asset at all, and
    the preference is the only thing that actually adds detail rather than
    sharpening what is left of it."""

    ASSETS = os.path.join(os.path.dirname(os.path.abspath(flow_pill.__file__)),
                          "assets")

    def test_it_falls_back_to_the_pill_art_when_no_badge_asset_is_shipped(self):
        """The badge assets ship, so this has to build a folder without them
        rather than read the real one - otherwise it tests nothing and only
        looks like it passes."""
        with tempfile.TemporaryDirectory() as folder:
            for name in ("pill-light.png", "pill-dark.png"):
                shutil.copy(os.path.join(self.ASSETS, name),
                            os.path.join(folder, name))
            art, bx, by, br = flow_pill.badge_source("light", folder)
            self.assertEqual(art.size, (922, 337), "not the pill art")
            self.assertAlmostEqual(br, flow_pill.BADGE[2] * 337, places=3)

    def test_a_shipped_badge_asset_wins_and_is_read_as_a_full_frame_disc(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("pill-light.png", "pill-dark.png"):
                shutil.copy(os.path.join(self.ASSETS, name),
                            os.path.join(folder, name))
            side = 600
            Image.new("RGB", (side, side), "#808080").save(
                os.path.join(folder, "badge-light.png"))

            art, bx, by, br = flow_pill.badge_source("light", folder)
            self.assertEqual(art.size, (side, side))
            self.assertAlmostEqual(bx, side / 2.0)
            self.assertAlmostEqual(by, side / 2.0)
            # a shipped asset is cut at BADGE_ASSET_REACH of the badge's
            # radius, so the disc is that fraction of the frame. Reading the
            # frame as the disc keeps the pill bezel it was padded with.
            self.assertAlmostEqual(br * flow_pill.BADGE_ASSET_REACH,
                                   side / 2.0)

            # the dark theme has no asset, so it still comes off the pill art
            dark_art, _bx, _by, _br = flow_pill.badge_source("dark", folder)
            self.assertNotEqual(dark_art.size, (side, side))

    def test_the_sheet_splits_into_one_badge_per_theme(self):
        sys.path.insert(0, self.ASSETS)
        import build_assets

        src_w, src_h, _pad, _lw, _dw = build_assets.BADGE_SHEET
        with tempfile.TemporaryDirectory() as folder:
            sheet = os.path.join(folder, "sheet.png")
            Image.new("RGB", (src_w * 4, src_h * 4), "#404040").save(sheet)
            out = build_assets.split_badge_sheet(sheet)
            self.assertEqual(set(out), {"badge-light.png", "badge-dark.png"})
            for name, image in out.items():
                with self.subTest(name=name):
                    # square, and a real fraction of the sheet rather than a
                    # sliver from a box that drifted
                    self.assertAlmostEqual(image.width / image.height, 1.0,
                                           places=1)
                    self.assertGreater(image.width, src_w)



class PillFloorTests(unittest.TestCase):
    """Kariim's floor, and the reason WAVE_PAD is his own 0.05 again.

    His word, 2026-09-03: "use my value and stop me shrinking the pill below
    my size." For eleven days the clearance between the waveform and the F
    badge was held at 0.07 against his 0.05, because a 125 by 18 pill leaves
    under a pixel of gap at his value and the trace draws over the badge.
    The fix he chose was the other way round: keep his clearance and take the
    pill that breaks it out of the app. These assert the floor holds, so
    nothing quietly reintroduces a size his value cannot survive.
    """

    def setUp(self):
        import flow

        self.flow = flow

    def test_his_value_is_what_ships(self):
        self.assertEqual(flow_pill.WAVE_PAD, 0.05)

    def test_the_floor_is_his_own_pill(self):
        self.assertEqual(self.flow.PILL_FLOOR, (150, 23))

    def test_no_offered_size_is_below_the_floor(self):
        floor_w, floor_h = self.flow.PILL_FLOOR
        self.assertTrue(self.flow.PILL_SIZES, "no sizes are offered at all")
        for name, (width, height) in self.flow.PILL_SIZES.items():
            with self.subTest(size=name):
                self.assertGreaterEqual(width, floor_w)
                self.assertGreaterEqual(height, floor_h)

    def test_the_gap_survives_at_the_floor(self):
        """A whole pixel of daylight between the badge and the trace."""
        panel, badge = flow_pill.pill_layout(*self.flow.PILL_FLOOR)
        self.assertGreaterEqual(panel.x0 - (badge[0] + badge[2]), 1.0)

    def test_the_bar_cannot_be_set_below_the_floor(self):
        """`Overlay._set_size` is the only door into a new bar size, so it is
        where a hand-edited settings.json or a later caller is stopped."""
        overlay = self.flow.Overlay.__new__(self.flow.Overlay)
        overlay.resting = False
        overlay.state = None
        overlay.theme = "dark"
        overlay.wave_style = "curves"
        overlay.canvas = mock.Mock()
        overlay.curves, overlay.tips, overlay.wave = [], [], None
        for name in ("_draw_shadow", "_draw_pill", "_build_wave",
                     "_build_partial_items"):
            setattr(overlay, name, mock.Mock())

        overlay._set_size(125, 18)

        self.assertEqual((overlay.cur_w, overlay.cur_h), self.flow.PILL_FLOOR)

    def test_the_resting_badge_is_exempt(self):
        """The rest state is the badge alone, not a small bar: there is no
        waveform in it to collide with anything, so the floor must not
        inflate it back into a bar."""
        overlay = self.flow.Overlay.__new__(self.flow.Overlay)
        overlay.resting = True
        overlay.state = None
        overlay.theme = "dark"
        overlay.wave_style = "curves"
        overlay.canvas = mock.Mock()
        overlay.curves, overlay.tips, overlay.wave = [], [], None
        for name in ("_draw_shadow", "_draw_pill", "_build_wave",
                     "_build_partial_items"):
            setattr(overlay, name, mock.Mock())

        overlay._set_size(23, 23)

        self.assertEqual((overlay.cur_w, overlay.cur_h), (23, 23))
