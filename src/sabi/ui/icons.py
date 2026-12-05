"""SABI tray icons, drawn in code.

Every icon is a solid round badge with a simple white (or dark) glyph, so it
reads well on both light and dark taskbars and stays clear at 16 px:

    idle          brand indigo badge, microphone
    idle+paused   grey badge, microphone with a slash
    recording     bright red badge, white ring, microphone (obvious at a glance)
    transcribing  teal badge, three dots ("working on it")
    error         amber badge, dark exclamation mark

Shapes are drawn at 4x size and scaled down for smooth edges.
"""

from __future__ import annotations

from PIL import Image, ImageDraw

from sabi.common import TrayState

ICON_SIZE = 64
"""Size (px) of the images handed to the tray. Windows scales from this."""

_CANVAS = 256  # drawing size; everything below is in canvas coordinates

_INDIGO = (79, 70, 229, 255)
_RED = (229, 56, 59, 255)
_TEAL = (13, 148, 136, 255)
_AMBER = (245, 158, 11, 255)
_GREY = (107, 114, 128, 255)
_WHITE = (255, 255, 255, 255)
_DARK = (31, 41, 55, 255)

_STROKE = 20


def _badge(color: tuple[int, int, int, int]) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGBA", (_CANVAS, _CANVAS), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((4, 4, _CANVAS - 4, _CANVAS - 4), fill=color)
    return img, draw


def _round_line(draw: ImageDraw.ImageDraw, xy: tuple[int, int, int, int], fill) -> None:
    """A line with round caps."""
    x0, y0, x1, y1 = xy
    draw.line(xy, fill=fill, width=_STROKE)
    r = _STROKE // 2
    for x, y in ((x0, y0), (x1, y1)):
        draw.ellipse((x - r, y - r, x + r, y + r), fill=fill)


def _microphone(draw: ImageDraw.ImageDraw, fill) -> None:
    # capsule
    draw.rounded_rectangle((98, 50, 158, 148), radius=30, fill=fill)
    # U-shaped holder
    draw.arc((70, 88, 186, 182), start=0, end=180, fill=fill, width=_STROKE)
    for x in (80, 176):  # round the arc's top ends
        r = _STROKE // 2
        draw.ellipse((x - r, 135 - r, x + r, 135 + r), fill=fill)
    # stem + base
    _round_line(draw, (128, 182, 128, 204), fill)
    _round_line(draw, (100, 206, 156, 206), fill)


def _slash(draw: ImageDraw.ImageDraw, badge_color, fill) -> None:
    # badge-coloured gap under the slash keeps it legible over the mic
    draw.line((66, 66, 190, 190), fill=badge_color, width=_STROKE + 22)
    _round_line(draw, (70, 70, 186, 186), fill)


def _dots(draw: ImageDraw.ImageDraw, fill) -> None:
    r = 20
    for x in (74, 128, 182):
        draw.ellipse((x - r, 128 - r, x + r, 128 + r), fill=fill)


def _exclamation(draw: ImageDraw.ImageDraw, fill) -> None:
    draw.rounded_rectangle((113, 46, 143, 152), radius=15, fill=fill)
    draw.ellipse((111, 172, 145, 206), fill=fill)


def render_icon(state: TrayState, paused: bool = False, size: int = ICON_SIZE) -> Image.Image:
    """Draw the tray icon for ``state``. ``paused`` only changes the idle icon."""
    state = TrayState(state)
    if state is TrayState.RECORDING:
        img, draw = _badge(_RED)
        # white ring: a shape cue on top of the colour, so it never relies on red alone
        draw.ellipse((20, 20, _CANVAS - 20, _CANVAS - 20), outline=_WHITE, width=14)
        # slightly smaller mic so it sits inside the ring
        glyph = Image.new("RGBA", (_CANVAS, _CANVAS), (0, 0, 0, 0))
        _microphone(ImageDraw.Draw(glyph), _WHITE)
        small = int(_CANVAS * 0.8)
        glyph = glyph.resize((small, small), Image.Resampling.LANCZOS)
        offset = (_CANVAS - small) // 2
        img.alpha_composite(glyph, (offset, offset))
    elif state is TrayState.TRANSCRIBING:
        img, draw = _badge(_TEAL)
        _dots(draw, _WHITE)
    elif state is TrayState.ERROR:
        img, draw = _badge(_AMBER)
        _exclamation(draw, _DARK)
    elif paused:
        img, draw = _badge(_GREY)
        _microphone(draw, _WHITE)
        _slash(draw, _GREY, _WHITE)
    else:
        img, draw = _badge(_INDIGO)
        _microphone(draw, _WHITE)
    return img.resize((size, size), Image.Resampling.LANCZOS)
