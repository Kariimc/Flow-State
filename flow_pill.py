"""The floating pill's looks: the brand pill art, and the waveform styles
drawn inside it.

Two callers share this module. `flow.py` builds the live overlay from it, and
`flow_hub.py` builds the Appearance preview from the same code, so what the
Hub shows is what the overlay draws rather than a mock-up of it.

The pill itself is the shipped art (`assets/pill-light.png` /
`pill-dark.png`), not a redraw of it. The art is a wide stadium - about 2.7:1
- while the overlay is a slim 7:1 bar, so it is rebuilt at the size the
overlay needs in three parts: the left cap with the F badge and the right cap
keep the art's own proportions, and the flat middle between them is stretched
from a single clean column. That keeps the caps circular and the bezel an
even thickness at any width.

The art's painted waveform is flattened away first (`_flatten_panel`), row by
row, so the panel behind the live curves is the artwork's own paper and grid
with nothing painted on it. Without that, stretching the middle would smear a
frozen curve across the panel and the live waveform would draw on top of a
second, static one.

Alpha is 1-bit by the time it reaches the screen: the overlay is a layered Tk
window keyed on a single colour, so the pill is composited onto that key here
and every partially transparent pixel has to fall to one side. Blending them
instead would ring the pill in half-key-coloured pixels.
"""
import math
import os

# ---------------------------------------------------------------- geometry

# Every landmark below is a fraction of the pill art's own size, measured
# once from assets/pill-light.png and checked against pill-dark.png (the two
# are the same drawing in two colourways). Fractions rather than pixels so a
# re-export at a different resolution still lands in the right place.
PANEL_BOX = (0.030, 0.095, 0.967, 0.896)   # inner paper panel, as a stadium
BADGE = (0.177, 0.500, 0.380)              # F badge: centre x, centre y, radius
BADGE_CROP = 1.06          # crop past the badge's rim so it keeps its edge
# A shipped badge asset is cut from the pill art at this much of the badge's
# radius, so its disc is this fraction of the frame. Without it the frame is
# mistaken for the disc and the crop keeps the pill bezel it was padded with.
BADGE_ASSET_REACH = 1.30
# The badge lands at ~34px from a 271px crop. An 8:1 downscale is correct and
# soft - the F's serifs and the crystal's facets are two or three pixels wide
# by the end of it - so the edges are put back afterwards. 120%: enough to
# read as cut rather than printed, under the ~170% where the light art starts
# ringing a white halo around the mark.
BADGE_SHARPEN = 120                # unsharp strength, %. 0 turns it off
BADGE_UNSHARP = (1.2, 2)           # its radius and threshold
SPLIT_LEFT = 0.313                         # left slice ends here (past the badge)
SPLIT_RIGHT = 0.802                        # right slice starts here
CLEAN_COLUMN = 0.564                       # the column the middle is stretched from
CURVE_SAT = 30                             # above this chroma, a pixel is painted art

# `PANEL_BOX` is what the paper measures on the art, and `_flatten_panel`
# erases exactly that much of it - so it is not a styling knob. How much of
# the paper the waveform is allowed to use is separate, and is:
WAVE_BAND = (0.117, 0.910)                 # top and bottom, of pill height

# The waveform runs from the badge to the paper's far end, so it reads as one
# continuous trace rather than a short dash floating in the middle. Only the
# badge holds it off, by this much of the pill's height.
#
# Kariim's own value, settled by him on 2026-09-03: "use my value and stop me
# shrinking the pill below my size." It was held at 0.07 for eleven days
# because at a 125 by 18 pill 0.05 leaves under a pixel of gap and the trace
# draws over the badge. The answer is his: that pill no longer exists. The
# smallest size the app can be set to is his own 150 by 23 (flow.PILL_FLOOR,
# enforced in Overlay._set_size and in the Hub's Appearance size control), and
# at that height 0.05 is a clear gap. test_flow_pill asserts the floor.
WAVE_PAD = 0.05

# Holofoil on the badge's F. HOLO_CYCLES is how many bands of colour cross
# the mark, HOLO_GRAIN the finer diffraction on top, HOLO_ANGLE the direction
# the sheet is tilted, and the two mixes how far it goes: HOLO_MIX inside the
# tint, HOLO_BLEND against the original metal. Set HOLO_BLEND to 0 to ship the
# plain chrome F.
HOLO_CYCLES = 1.15
HOLO_GRAIN = 0.16
HOLO_ANGLE = -32.0
HOLO_MIX = 0.68
HOLO_BLEND = 0.62

# The crystal on the F's shoulder, as fractions of the badge's bounding box.
# Measured off the art; it clears the F, so the two are shaded separately.
GEM_POLY = ((0.315, 0.020), (0.418, 0.112), (0.418, 0.252),
            (0.315, 0.432), (0.212, 0.252), (0.212, 0.112))
# Obsidian is volcanic glass: a near-black body that swallows the midtones,
# and a hard specular glint off every conchoidal facet. GEM_GAMMA is how
# hard the body is crushed, GEM_BODY how far from true black it settles,
# GEM_SPEC where the glints start, and GEM_TINT the cool cast in the glass.
GEM_GAMMA = 3.1
GEM_BODY = 0.30
GEM_SPEC = 0.80
GEM_SHEEN = 1.55
GEM_TINT = (0.84, 0.89, 1.00)
GEM_EDGE = (14.0, 46.0)     # colour distance from the paper: fade in, full

KEY_COLOR = "#ff00ff"
# Used instead of the key wherever "-transparentcolor" is not honoured, so
# what shows around the pill is a neutral and never a magenta box.
FALLBACK_KEY = "#3a3a3a"
ALPHA_CUT = 128

# The shipped art's height / width. A slice `f` of the art's width is
# `f / ART_RATIO` of the pill's height once the pill is rebuilt, because the
# cap slices keep the art's own proportions at any overlay width.
ART_RATIO = 337 / 922


class Panel:
    """Where the waveform may draw, in overlay pixels."""

    __slots__ = ("x0", "y0", "x1", "y1", "mid", "amp")

    def __init__(self, x0, y0, x1, y1):
        self.x0, self.y0, self.x1, self.y1 = x0, y0, x1, y1
        self.mid = (y0 + y1) / 2.0
        self.amp = max(1.0, (y1 - y0) / 2.0 - 1.0)

    @property
    def width(self):
        return self.x1 - self.x0

    def reach(self, x):
        """Fraction of the amplitude available at `x`, 0 to 1.

        The panel now runs all the way to the paper's far end, and that end
        is round, so a trace at full amplitude would spill over the bezel
        there. A Tk canvas has no clip path, so the amplitude is tapered to
        the stadium instead - which reads better than a hard cut anyway: the
        trace settles into the cap rather than being sliced off by it."""
        radius = (self.y1 - self.y0) / 2.0
        if radius <= 0:
            return 1.0
        straight_to = self.x1 - radius
        if x <= straight_to:
            return 1.0
        drop = min(radius, x - straight_to)
        return math.sqrt(max(0.0, 1.0 - (drop / radius) ** 2))


def pill_layout(width, height):
    """Panel rectangle and badge circle (centre x, centre y, radius) for a
    pill of this size.

    The panel spans the paper: it starts where the F badge stops blocking it
    and ends at the paper's far edge, so the waveform reads as one unbroken
    trace across the pill. Keying the left edge off the badge rather than off
    the slice point means the gap stays the same whatever `SPLIT_LEFT` does
    to the rebuild."""
    bx, by, br = BADGE
    badge = (bx * height / ART_RATIO, by * height, br * height)
    panel = Panel(
        round(badge[0] + badge[2] + WAVE_PAD * height),
        round(WAVE_BAND[0] * height + 1),
        round(width - (1.0 - PANEL_BOX[2]) * height / ART_RATIO),
        round(WAVE_BAND[1] * height - 1),
    )
    return panel, badge


def rest_size(height, theme, assets_dir):
    """Size of the resting pill: the badge, square.

    It used to be the art squeezed to its two caps - a small stadium, and
    shorter than the bar as well, so the shrink changed width, height and
    outline together and read as one shape being swapped for another. Square
    at the bar's own height means only the width moves, which is what makes
    the transition smooth. `theme` and `assets_dir` are kept because the
    caller has always passed them and the signature is public."""
    height = max(12, int(round(height)))
    return height, height


def _art_size(theme, assets_dir):
    path = art_path(theme, assets_dir)
    if not os.path.exists(path):
        return None
    try:
        from PIL import Image

        with Image.open(path) as art:
            return art.size
    except (ImportError, OSError, ValueError):
        return None


# ---------------------------------------------------------------- pill art

_IMAGE_CACHE = {}


def theme_name(value):
    """Normalise a saved theme. Anything that is not the night paper is the
    day paper, so a hand-edited settings.json cannot leave the pill without
    a colour to draw in."""
    return "dark" if value == "dark" else "light"


def art_path(theme, assets_dir):
    name = "pill-dark.png" if theme_name(theme) == "dark" else "pill-light.png"
    return os.path.join(assets_dir, name)


def _flatten_panel(rgb, sat, size):
    """Erase the art's painted waveform, keeping its paper and grid.

    Each panel row is replaced by the median of that row's unpainted pixels,
    so the paper's vertical shading and its horizontal rules survive while
    the curves, and the vertical rules they cross, do not."""
    import numpy as np

    w, h = size
    x0, y0, x1, y1 = (PANEL_BOX[0] * w, PANEL_BOX[1] * h,
                      PANEL_BOX[2] * w, PANEL_BOX[3] * h)
    radius = (y1 - y0) / 2.0
    bx, by, br = BADGE[0] * w, BADGE[1] * h, BADGE[2] * h

    ys = np.arange(h)[:, None]
    xs = np.arange(w)[None, :]
    # inside the panel stadium
    cx = np.clip(xs, x0 + radius, x1 - radius)
    cy = np.full_like(ys, (y0 + y1) / 2.0, dtype=float)
    inside = ((np.hypot(xs - cx, ys - cy) <= radius)
              & (ys >= y0) & (ys <= y1) & (xs >= x0) & (xs <= x1))
    # ...but never the badge, which is artwork rather than paper
    inside &= np.hypot(xs - bx, ys - by) > br + 2

    # A row's paper colour, taken from the flat stretch between the badge and
    # the panel's rounded right end.
    lo, hi = int(SPLIT_LEFT * w), int(SPLIT_RIGHT * w)
    strip = rgb[:, lo:hi]
    unpainted = sat[:, lo:hi] <= CURVE_SAT
    counts = unpainted.sum(axis=1)
    med = np.zeros((h, 3), dtype=np.float64)
    for y in range(h):
        pick = strip[y][unpainted[y]] if counts[y] > 8 else strip[y]
        med[y] = np.median(pick, axis=0)
    out = rgb.copy()
    out[inside] = med[:, None, :].repeat(w, axis=1)[inside]
    return out


def badge_at(size):
    """Where the badge sits in a full pill-art frame."""
    w, h = size
    return BADGE[0] * w, BADGE[1] * h, BADGE[2] * h


def _gem_mask(size, at=None):
    """The crystal's outline, rasterised. A polygon beats a colour key here:
    the crystal's pale facets and the badge's cream paper overlap in every
    channel, and only the shape tells them apart.

    `at` is the badge's (centre x, centre y, radius). It is passed rather
    than derived because the badge is also rendered on its own, from a
    high-resolution asset that is only the badge - where BADGE's fractions,
    which are relative to a whole pill, mean nothing."""
    from PIL import Image, ImageDraw
    import numpy as np

    w, h = size
    bx, by, br = at if at is not None else badge_at(size)
    points = [(bx - br + fx * 2 * br, by - br + fy * 2 * br)
              for fx, fy in GEM_POLY]
    shape = Image.new("L", (w, h), 0)
    ImageDraw.Draw(shape).polygon(points, fill=255)
    return np.asarray(shape) > 0


def _obsidian(rgb, size, gem, at=None):
    """Recut the crystal in obsidian.

    Volcanic glass is not a dark diamond - it is near-opaque, so almost all
    of its detail is specular. The body is crushed to a hair above black with
    a cool cast, and the facets are relit from the crystal's own highlights,
    which is what keeps the conchoidal fracture readable instead of turning
    the gem into a silhouette.

    The mask fades in by how far a pixel sits from the badge's paper, so the
    polygon's corners - the only background it catches - stay paper rather
    than becoming black notches."""
    import numpy as np

    paper = np.median(rgb[gem_ring(size, gem, at)], axis=0)
    dist = np.abs(rgb - paper).mean(axis=2)
    lo, hi = GEM_EDGE
    weight = np.clip((dist - lo) / (hi - lo), 0.0, 1.0) * gem
    # The polygon is drawn loose so it contains the crystal's soft edge, which
    # means it also clips a slice of the badge's bevel. The crystal is cool and
    # the bevel is warm, so that is what separates them.
    weight *= (rgb[:, :, 2] - rgb[:, :, 0]) > -6

    lum = rgb.mean(axis=2) / 255.0
    body = (lum ** GEM_GAMMA) * GEM_BODY
    glint = np.clip((lum - GEM_SPEC) / max(1e-6, 1.0 - GEM_SPEC), 0.0, 1.0)
    glint = glint ** GEM_SHEEN
    tint = np.array(GEM_TINT)
    glass = 255.0 * (body[:, :, None] * tint + glint[:, :, None])
    out = rgb * (1.0 - weight[:, :, None]) + np.clip(glass, 0, 255) * weight[:, :, None]
    return out.astype(np.int16)


def gem_ring(size, gem, at=None):
    """Badge pixels that are plainly paper: inside the badge, outside the
    crystal, and outside the mark's own colours."""
    import numpy as np

    w, h = size
    bx, by, br = at if at is not None else badge_at(size)
    ys = np.arange(h)[:, None]
    xs = np.arange(w)[None, :]
    return (np.hypot(xs - bx, ys - by) <= br * 0.9) & ~gem


def _holofoil(rgb, size, skip=None, at=None):
    """Give the badge's F the iridescence of a holofoil card.

    The F and its diamond are the only blue things inside the badge - the
    paper around them is warm on the light art and neutral on the dark - so
    `blue - red` isolates them without touching the bezel or the paper.

    Their own shading is kept and only the hue is replaced, swept diagonally
    across the mark so it reads as one sheet of foil catching the light
    rather than a rainbow painted on. A second, finer sweep adds the grain
    real foil has. Saturation follows the midtones: highlights stay near
    white and shadows stay dark, which is what stops it looking like a
    sticker."""
    import numpy as np

    w, h = size
    bx, by, br = at if at is not None else badge_at(size)
    ys = np.arange(h)[:, None]
    xs = np.arange(w)[None, :]
    inside = np.hypot(xs - bx, ys - by) <= br * 0.94
    blueness = rgb[:, :, 2] - rgb[:, :, 0]
    chroma = rgb.max(axis=2) - rgb.min(axis=2)
    mark = inside & (blueness > 8) & (chroma > 14)
    if skip is not None:
        mark &= ~skip          # the crystal is obsidian, not foil
    if not mark.any():
        return rgb

    lum = rgb.mean(axis=2) / 255.0
    angle = math.radians(HOLO_ANGLE)
    sweep = ((xs - bx) * math.cos(angle) + (ys - by) * math.sin(angle)) / (2 * br)
    phase = 2 * math.pi * (HOLO_CYCLES * sweep + HOLO_GRAIN * sweep * 7.0)

    out = rgb.astype(np.float64).copy()
    third = 2 * math.pi / 3
    tint = np.stack([1.0 + math.sqrt(2) * np.sin(phase + i * third)
                     for i in range(3)], axis=2)
    # vivid through the midtones, tapering into the highlights and shadows
    vivid = HOLO_MIX * np.sqrt(np.clip(1.0 - (2 * lum - 1.0) ** 2, 0.0, 1.0))
    vivid = vivid[:, :, None]
    foil = lum[:, :, None] * 255.0 * (1.0 - vivid + vivid * tint)
    out[mark] = np.clip(
        rgb[mark] * (1.0 - HOLO_BLEND) + foil[mark] * HOLO_BLEND, 0, 255)
    return out.astype(np.int16)


def _finish(art, at):
    """Holofoil the F, recut the crystal in obsidian. Shared by the pill and
    by a badge rendered on its own, so the two cannot come out different."""
    import numpy as np
    from PIL import Image

    size = art.size
    a = np.asarray(art).astype(np.int16)
    rgb, alpha = a[:, :, :3], a[:, :, 3]
    gem = _gem_mask(size, at)
    if HOLO_BLEND > 0:
        rgb = _holofoil(rgb, size, skip=gem, at=at)
    rgb = _obsidian(rgb, size, gem, at=at)
    return Image.fromarray(np.dstack([rgb, alpha]).astype(np.uint8), "RGBA")


def _finished_art(theme, assets_dir):
    """The art with its painted waveform erased, its F in holofoil and its
    crystal recut in obsidian - the shared front half of both renderers."""
    import numpy as np
    from PIL import Image

    path = art_path(theme, assets_dir)
    if not os.path.exists(path):
        return None
    art = Image.open(path).convert("RGBA")
    aw, ah = art.size
    a = np.asarray(art).astype(np.int16)
    rgb, alpha = a[:, :, :3], a[:, :, 3]
    sat = rgb.max(axis=2) - rgb.min(axis=2)
    clean = _flatten_panel(rgb, sat, (aw, ah))
    gem = _gem_mask((aw, ah))
    if HOLO_BLEND > 0:
        clean = _holofoil(clean, (aw, ah), skip=gem)
    clean = _obsidian(clean, (aw, ah), gem)
    return Image.fromarray(np.dstack([clean, alpha]).astype(np.uint8), "RGBA")


def build_rest_image(size, theme, assets_dir, key=KEY_COLOR):
    """The resting pill: the badge alone, on the transparency key.

    Rest used to be the whole pill squeezed until only its two caps were
    left - a small stadium, shorter than the bar it came from, so shrinking
    into it changed height and shape at once and read as a jump. The badge on
    its own at the bar's own height changes one dimension, which is what
    makes the transition read as the pill closing rather than swapping."""
    badge = build_badge_image(size, theme, assets_dir, None)
    if badge is None:
        return None
    try:
        return _key_out(badge, key)
    except (OSError, ValueError):
        return None


def badge_source(theme, assets_dir):
    """Where the badge's pixels come from, and how big its disc is there.

    Prefers a dedicated high-resolution badge if one is shipped. The pill art
    carries the badge at ~256px across, which is a heavy downscale by the time
    it reaches 34 and is why the mark reads soft; a larger source is the only
    thing that actually adds detail, as opposed to sharpening what is left.

    Falls back to cropping the pill art, so the badge never depends on an
    asset being present."""
    hi = os.path.join(assets_dir, "badge-%s.png" % theme_name(theme))
    if os.path.exists(hi):
        try:
            from PIL import Image
            art = Image.open(hi).convert("RGBA")
            w, h = art.size
            at = (w / 2.0, h / 2.0, min(w, h) / 2.0 / BADGE_ASSET_REACH)
            # the same treatment the pill gets, or the sidebar would show a
            # plain steel F beside a pill wearing holofoil and obsidian
            return _finish(art, at), at[0], at[1], at[2]
        except (OSError, ValueError, ImportError):
            pass
    art = _finished_art(theme, assets_dir)
    if art is None:
        return None
    aw, ah = art.size
    return art, BADGE[0] * aw, BADGE[1] * ah, BADGE[2] * ah


def build_badge_image(size, theme, assets_dir, bg):
    """Just the F badge, at `size` px square.

    `bg` is an "#rrggbb" string to flatten onto, for a Tk label that cannot
    show what sits behind a transparent pixel. Pass None to get it back RGBA
    with everything outside the disc cut away, which is what the overlay
    needs so the desktop shows through.

    The same holofoil F and obsidian crystal the pill carries, cut out of the
    same art so the two marks cannot drift apart. `bg` is an "#rrggbb" string
    rather than an alpha channel because this sits on a Tk label, and a label
    cannot show what is behind a partly transparent pixel.

    Returns None when the art or Pillow is missing, which is the caller's cue
    to fall back to type."""
    cache_key = ("badge", size, theme_name(theme), assets_dir, bg,
                 BADGE_SHARPEN)   # tunable live, so it keys the cache
    if cache_key in _IMAGE_CACHE:
        return _IMAGE_CACHE[cache_key]
    try:
        from PIL import Image, ImageDraw, ImageFilter
    except ImportError:
        return None
    try:
        found = badge_source(theme, assets_dir)
        if found is None:
            return None
        flat, bx, by, br = found
        reach = br * BADGE_CROP
        crop = flat.crop((round(bx - reach), round(by - reach),
                          round(bx + reach), round(by + reach)))
        crop = crop.resize((size, size), Image.LANCZOS)
        if BADGE_SHARPEN:
            radius, threshold = BADGE_UNSHARP
            crop = crop.filter(ImageFilter.UnsharpMask(
                radius=radius, percent=int(BADGE_SHARPEN),
                threshold=threshold))
        # The badge is round and the crop is square, so its corners carry the
        # pill's paper. On the pill that paper is the background; here it is a
        # visible tile behind the disc, so cut it away.
        big = size * 4                        # oversampled, then averaged down
        disc = Image.new("L", (big, big), 0)
        ImageDraw.Draw(disc).ellipse(
            (0, 0, big - 1, big - 1), fill=255)
        disc = disc.resize((size, size), Image.LANCZOS)
        if bg is None:
            out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            out.paste(crop, (0, 0), disc)
        else:
            paper = tuple(int(bg[i:i + 2], 16) for i in (1, 3, 5))
            out = Image.new("RGB", (size, size), paper)
            out.paste(crop, (0, 0), disc)
        image = out
    except (OSError, ValueError):
        return None
    _IMAGE_CACHE[cache_key] = image
    return image


def build_pill_image(width, height, theme, assets_dir, key=KEY_COLOR):
    """The pill at overlay size, already composited onto the transparency key.

    Returns None when the art or Pillow is unavailable, which is the caller's
    cue to fall back to the drawn pill."""
    cache_key = (width, height, theme, assets_dir, key)
    if cache_key in _IMAGE_CACHE:
        return _IMAGE_CACHE[cache_key]
    try:
        import numpy as np
        from PIL import Image
    except ImportError:
        return None
    path = art_path(theme, assets_dir)
    if not os.path.exists(path):
        return None
    try:
        flat = _finished_art(theme, assets_dir)
        if flat is None:
            return None
        aw, ah = flat.size
        scale = height / ah
        lo, hi = int(SPLIT_LEFT * aw), int(SPLIT_RIGHT * aw)
        left_w = max(1, round(lo * scale))
        right_w = max(1, round((aw - hi) * scale))
        mid_w = width - left_w - right_w
        if mid_w < 1:                      # too narrow to slice: plain squash
            out = flat.resize((width, height), Image.LANCZOS)
        else:
            out = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            out.paste(flat.crop((0, 0, lo, ah)).resize(
                (left_w, height), Image.LANCZOS), (0, 0))
            col = int(CLEAN_COLUMN * aw)
            out.paste(flat.crop((col, 0, col + 1, ah)).resize(
                (mid_w, height), Image.LANCZOS), (left_w, 0))
            out.paste(flat.crop((hi, 0, aw, ah)).resize(
                (right_w, height), Image.LANCZOS), (left_w + mid_w, 0))
        image = _key_out(out, key)
    except (OSError, ValueError):
        return None
    _IMAGE_CACHE[cache_key] = image
    return image


def _key_out(rgba, key):
    """Composite onto the transparency key with a 1-bit cut (see module doc)."""
    import numpy as np
    from PIL import Image

    if key is None:
        return rgba.copy()
    keyed = tuple(int(key[i:i + 2], 16) for i in (1, 3, 5))
    a = np.asarray(rgba).astype(np.int16)
    rgb, alpha = a[:, :, :3].copy(), a[:, :, 3]
    solid = alpha >= ALPHA_CUT
    rgb[~solid] = keyed
    # An art pixel that happens to land on the key colour would punch a hole
    # in the pill, so nudge it off by one level.
    collide = solid & np.all(rgb == np.array(keyed), axis=2)
    rgb[collide] = [keyed[0], keyed[1], max(0, keyed[2] - 1)]
    return Image.fromarray(rgb.astype(np.uint8), "RGB")


# ---------------------------------------------------------- waveform styles

# Warm ink on paper, warm chalk on charcoal: a style that draws in one colour
# needs to flip with the pill art or it disappears into the dark panel.
INK_BY_THEME = {"light": "#26231d", "dark": "#efe9dc"}
ACCENT_BY_THEME = {"light": "#4a4a73", "dark": "#aaa7d4"}
OCTAVE_COLORS = ["#4a4a73", "#e8912a", "#1f7f93",
                 "#d9a53f", "#a32c14", "#4d9fb0"]
# The paper's own rules, redrawn over the rebuilt panel: the vertical ones do
# not survive `_flatten_panel` (a rule is a minority of its row, so the median
# drops it), and stretching one column could not have carried them anyway.
GRID = {"light": "#e3dccb", "dark": "#3b4046"}
PAPER = {"light": "#f4f1e6", "dark": "#2b2f34"}
TEXT = {"light": "#6f685c", "dark": "#b9b3a6"}


def grid_lines(panel, step=26):
    """Vertical hairline positions across the panel, in overlay pixels."""
    start = int(panel.x0) + step // 2
    return list(range(start, int(panel.x1), step))


class WaveStyle:
    """One way of drawing the voice inside the pill.

    `build` creates every canvas item once; `apply` only moves coordinates,
    because rebuilding items each frame is what made an earlier overlay
    choppy. `items` and `accents` are what the overlay shows and hides when
    rendered text takes the pill over."""

    key = ""
    label = ""

    def __init__(self, canvas, panel, bands, theme="light"):
        self.canvas = canvas
        self.panel = panel
        self.bands = bands
        self.theme = theme_name(theme)
        self.ink = INK_BY_THEME[self.theme]
        self.accent = ACCENT_BY_THEME[self.theme]
        self.items = []
        self.accents = []
        self.build()

    # -- helpers shared by the styles

    def samples(self, step=4):
        xs = list(range(int(self.panel.x0), int(self.panel.x1) + 1, step))
        return xs or [int(self.panel.x0)]

    def wave(self, amps, phases, n, cycles, count, x=None):
        """The summed octave chord at sample `n`, as an offset from centre.

        Scaled by the panel's reach at `x` so the trace tapers into the
        paper's rounded end instead of running over the bezel."""
        total = 0.0
        for i in range(self.bands):
            k = 2 * math.pi * cycles[i] / max(1, count)
            total += amps[i] * math.sin(k * n + phases[i])
        return total if x is None else total * self.panel.reach(x)

    def build(self):
        raise NotImplementedError

    def apply(self, amps, phases):
        raise NotImplementedError


class OctaveCurves(WaveStyle):
    """Six thin ink curves, one per octave of your voice, drawn like a
    precision instrument chart. Flow State's own signature."""

    key = "curves"
    label = "Octave curves"
    WIDTHS = [1.7, 1.3, 1.3, 1.1, 1.0, 1.0]
    CYCLES = [1.3, 2.1, 3.2, 4.4, 5.7, 7.2]   # higher octave = more waves

    def build(self):
        p = self.panel
        self.xs = self.samples()
        # Each octave leaves the panel at its own point, so the bundle thins
        # out into the cap instead of six curves piling onto one blunt end.
        # There are no endpoint markers: when the trace ran out mid-panel a
        # plotted square read as a measurement, but against the rounded end it
        # reads as the trace being cut off.
        span = (p.y1 - p.y0) * 0.55
        self.stops = [p.x1 - span * i / max(1, self.bands - 1)
                      for i in range(self.bands)]
        flat = []
        for x in self.xs:
            flat += [x, p.mid]
        self.curves = [None] * self.bands
        self.tips = []
        for i in reversed(range(self.bands)):   # low octaves drawn on top
            self.curves[i] = self.canvas.create_line(
                *flat, fill=OCTAVE_COLORS[i % len(OCTAVE_COLORS)],
                width=self.WIDTHS[i % len(self.WIDTHS)], smooth=True,
                capstyle="round",
            )
        self.items = list(self.curves)
        self.accents = []

    def apply(self, amps, phases):
        p, c = self.panel, self.canvas
        count = len(self.xs)
        for i in range(self.bands):
            a = amps[i]
            k = 2 * math.pi * self.CYCLES[i % len(self.CYCLES)] / max(1, count)
            ph, stop = phases[i], self.stops[i]
            coords = []
            for n, x in enumerate(self.xs):
                # past this octave's stop the points collapse onto it, which
                # ends the stroke there without changing the point count
                xx = x if x <= stop else stop
                coords.append(xx)
                coords.append(p.mid + a * math.sin(k * n + ph) * p.reach(xx))
            c.coords(self.curves[i], *coords)


class Bars(WaveStyle):
    """The classic level equaliser: a column per slice of the spectrum,
    growing from the centre line."""

    key = "bars"
    label = "Bars"
    COUNT = 15

    def build(self):
        p = self.panel
        gap = max(1.0, p.width / (self.COUNT * 4.0))
        self.bar_w = max(1.0, (p.width - gap * (self.COUNT - 1)) / self.COUNT)
        self.step = self.bar_w + gap
        for n in range(self.COUNT):
            x = p.x0 + n * self.step
            # Bars are coloured by the octave they report, not by their index,
            # so the palette reads left to right as a spectrum rather than
            # cycling through six hues twice.
            band = int(round(self._band_pos(n)))
            self.items.append(self.canvas.create_rectangle(
                x, p.mid - 1, x + self.bar_w, p.mid + 1,
                fill=OCTAVE_COLORS[band % len(OCTAVE_COLORS)], outline="",
            ))

    def _band_pos(self, n):
        return n * (self.bands - 1) / max(1, self.COUNT - 1)

    def _band_level(self, amps, n):
        """Read the six bands as a continuous curve so 15 bars stay smooth."""
        pos = self._band_pos(n)
        i = min(self.bands - 2, int(pos))
        t = pos - i
        return amps[i] * (1 - t) + amps[i + 1] * t

    def apply(self, amps, phases):
        p, c = self.panel, self.canvas
        for n, item in enumerate(self.items):
            level = self._band_level(amps, n)
            shimmer = 0.12 * math.sin(phases[n % self.bands] + n * 0.6)
            x = p.x0 + n * self.step
            half = max(0.6, level * (1.0 + shimmer)) * p.reach(x + self.bar_w)
            c.coords(item, x, p.mid - half, x + self.bar_w, p.mid + half)


class Trace(WaveStyle):
    """One ink line for the whole voice - the calmest of the styles, and the
    closest to an oscilloscope."""

    key = "trace"
    label = "Single trace"
    CYCLES = OctaveCurves.CYCLES

    def build(self):
        p = self.panel
        self.xs = self.samples(3)
        flat = []
        for x in self.xs:
            flat += [x, p.mid]
        self.items.append(self.canvas.create_line(
            *flat, fill=self.ink, width=1.6, smooth=True, capstyle="round"))

    def apply(self, amps, phases):
        p, c = self.panel, self.canvas
        count = len(self.xs)
        coords = []
        for n, x in enumerate(self.xs):
            coords.append(x)
            coords.append(p.mid + self.wave(amps, phases, n,
                                            self.CYCLES, count, x) * 0.42)
        c.coords(self.items[0], *coords)


class Ribbon(WaveStyle):
    """A filled band that swells around the centre line - the fluid look most
    voice UIs settle on."""

    key = "ribbon"
    label = "Ribbon"
    CYCLES = OctaveCurves.CYCLES

    def build(self):
        p = self.panel
        self.xs = self.samples(3)
        flat = []
        for x in self.xs:
            flat += [x, p.mid]
        for x in reversed(self.xs):
            flat += [x, p.mid]
        self.items.append(self.canvas.create_polygon(
            *flat, fill=self.accent, outline="", smooth=True))
        self.accents.append(self.canvas.create_line(
            *[c for x in self.xs for c in (x, p.mid)],
            fill=self.ink, width=1.0, smooth=True))

    def apply(self, amps, phases):
        p, c = self.panel, self.canvas
        count = len(self.xs)
        top, bottom, centre = [], [], []
        for n, x in enumerate(self.xs):
            env = abs(self.wave(amps, phases, n, self.CYCLES, count, x)) * 0.5
            env = max(0.7 * p.reach(x), env)
            top += [x, p.mid - env]
            centre += [x, p.mid]
            bottom = [x, p.mid + env] + bottom
        c.coords(self.items[0], *(top + bottom))
        c.coords(self.accents[0], *centre)


class Dots(WaveStyle):
    """The same chord as the curves, plotted instead of drawn: a pair of dots
    per sample, mirrored about the centre. Reads as a waveform without a
    continuous line sweeping in the corner of the eye."""

    key = "dots"
    label = "Dots"
    CYCLES = OctaveCurves.CYCLES

    def build(self):
        p = self.panel
        self.xs = self.samples(8)
        # One colour, not one per dot: cycling the palette across every
        # sample turns a waveform into confetti at this size.
        for _ in self.xs:
            for store in (self.items, self.accents):
                store.append(self.canvas.create_oval(
                    0, p.mid, 0, p.mid, fill=self.accent, outline=""))

    def apply(self, amps, phases):
        p, c = self.panel, self.canvas
        count = len(self.xs)
        for n, x in enumerate(self.xs):
            env = abs(self.wave(amps, phases, n, self.CYCLES, count, x)) * 0.42
            env = max(0.5 * p.reach(x), env)
            r = (0.9 + 0.7 * min(1.0, env / p.amp)) * max(0.0, p.reach(x))
            c.coords(self.items[n], x - r, p.mid - env - r,
                     x + r, p.mid - env + r)
            c.coords(self.accents[n], x - r, p.mid + env - r,
                     x + r, p.mid + env + r)


class Pulse(WaveStyle):
    """One capsule breathing with your voice. No travelling motion at all,
    for when a moving waveform in the corner of the eye is too much."""

    key = "pulse"
    label = "Pulse"

    def build(self):
        p = self.panel
        cx = (p.x0 + p.x1) / 2.0
        self.cx = cx
        self.items.append(self.canvas.create_oval(
            cx - 6, p.mid - 3, cx + 6, p.mid + 3,
            fill=self.accent, outline=""))
        self.accents.append(self.canvas.create_oval(
            cx - 10, p.mid - 5, cx + 10, p.mid + 5,
            fill="", outline=OCTAVE_COLORS[2], width=1.0))

    def apply(self, amps, phases):
        p, c = self.panel, self.canvas
        level = min(1.0, (sum(amps) / max(1, len(amps))) / p.amp)
        half_h = max(0.8, level * p.amp)
        half_w = max(3.0, min(p.width / 2.0, half_h * 3.4))
        c.coords(self.items[0], self.cx - half_w, p.mid - half_h,
                 self.cx + half_w, p.mid + half_h)
        ring = 1.0 + 0.55 * (1.0 - level)
        c.coords(self.accents[0], self.cx - half_w * ring,
                 p.mid - half_h * ring - 1.0,
                 self.cx + half_w * ring, p.mid + half_h * ring + 1.0)


STYLES = (OctaveCurves, Bars, Trace, Ribbon, Dots, Pulse)
STYLE_KEYS = tuple(s.key for s in STYLES)
STYLE_LABELS = tuple(s.label for s in STYLES)
LABEL_TO_KEY = {s.label: s.key for s in STYLES}
KEY_TO_LABEL = {s.key: s.label for s in STYLES}
DEFAULT_STYLE = OctaveCurves.key


def style_class(key):
    """The style for `key`, falling back to the default for anything else so
    a hand-edited settings.json can never leave the pill without a waveform."""
    for cls in STYLES:
        if cls.key == key:
            return cls
    return OctaveCurves
