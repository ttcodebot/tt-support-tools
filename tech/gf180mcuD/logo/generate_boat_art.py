"""BOAT artwork: the top-right corner logo and the unused tile below tt_um_factory_test.

Writes tt_logo_corner_boat and tt_art_boat_slot in the tt-multiplexer layout
(<output-dir>/<macro>/{gds,lef,src}); copy them to tt-multiplexer/logo/gf180mcuD/.
The shuttle's mux_overrides.yaml places them under tt.logo.

The tile artwork follows the TTBOAT26 floorplan: the tile is mux 0, block 1,
lower half (x 1559.6, y 1983.88 um), and its art sits in the gaps between the
Metal5 PDN straps that cross it (TILE_PDN_STRAPS). Update those for another
floorplan or PDN.
"""

import argparse
import math
import os

import numpy as np
from logo_macro import (
    CORNER_TR_KEEPOUT,
    allowed_area,
    crop,
    fit,
    make_drc_clean,
    rasterise,
    smooth,
    write_macro,
)
from PIL import Image, ImageDraw, ImageFont

SUPPORT_TOOLS_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."
)
FONT = os.path.join(
    SUPPORT_TOOLS_DIR,
    "docs",
    "typst",
    "resources",
    "fonts",
    "Montserrat",
    "static",
    "Montserrat-Bold.ttf",
)
DRAWING_PX_PER_UM = 10
MACRO_PIXEL_UM = 0.5
MACRO_PIXELS_PER_DRAWING_PX = 1 / (DRAWING_PX_PER_UM * MACRO_PIXEL_UM)
EDGE_MARGIN_UM = 2

CORNER_SIZE_UM = 220
TILE_WIDTH_UM, TILE_HEIGHT_UM = 356, 160
# Metal5 PDN strap groups crossing the tile, (bottom, top) in tile um, measured in the boat26 GDS
TILE_PDN_STRAPS = [(15.99, 61.69), (98.31, 144.01)]
TILE_STRAP_CLEARANCE_UM = 3


class Drawing:
    """A drawing canvas in um, y down; ink is True in `mask()`."""

    def __init__(self, width_um: float, height_um: float):
        self.image = Image.new(
            "L",
            (int(width_um * DRAWING_PX_PER_UM), int(height_um * DRAWING_PX_PER_UM)),
            0,
        )
        self.draw = ImageDraw.Draw(self.image)

    def mask(self) -> np.ndarray:
        return np.asarray(self.image) > 128

    def polygon(self, points) -> None:
        self.draw.polygon([_px(p) for p in points], fill=255)

    def rectangle(self, x0: float, y0: float, x1: float, y1: float) -> None:
        self.draw.rectangle([_px((x0, y0)), _px((x1, y1))], fill=255)

    def polyline(self, points, width_um: float) -> None:
        self.draw.line(
            [_px(p) for p in points],
            fill=255,
            width=int(width_um * DRAWING_PX_PER_UM),
            joint="curve",
        )

    def text(self, center, s: str, size_um: float, ink: bool = True) -> None:
        """Draw s with its ink bounding box centred on `center`."""
        font = ImageFont.truetype(FONT, int(size_um * DRAWING_PX_PER_UM))
        left, top, right, bottom = font.getbbox(s)
        cx, cy = _px(center)
        self.draw.text(
            (cx - (left + right) / 2, cy - (top + bottom) / 2),
            s,
            font=font,
            fill=255 if ink else 0,
        )

    def fitted_text(self, box, s: str) -> None:
        """Draw s as large as fits in box (x0, y0, x1, y1), centred."""
        x0, y0, x1, y1 = box
        lo, hi = 1.0, 200.0
        for _ in range(30):
            mid = (lo + hi) / 2
            left, top, right, bottom = ImageFont.truetype(
                FONT, int(mid * DRAWING_PX_PER_UM)
            ).getbbox(s)
            fits = (right - left) / DRAWING_PX_PER_UM <= x1 - x0 and (
                bottom - top
            ) / DRAWING_PX_PER_UM <= y1 - y0
            lo, hi = (mid, hi) if fits else (lo, mid)
        self.text(((x0 + x1) / 2, (y0 + y1) / 2), s, lo)

    def wave(
        self,
        x0: float,
        x1: float,
        y: float,
        amplitude: float,
        period: float,
        width_um: float,
    ) -> None:
        steps = int((x1 - x0) / 0.5)
        points = [
            (x0 + i * 0.5, y + amplitude * math.sin(2 * math.pi * i * 0.5 / period))
            for i in range(steps + 1)
        ]
        self.polyline(points, width_um)

    def hatch(self, polygon, pitch: float, width_um: float, angle_deg: float) -> None:
        """Fill polygon with parallel lines, like metal tracks."""
        inside = Image.new("L", self.image.size, 0)
        ImageDraw.Draw(inside).polygon([_px(p) for p in polygon], fill=255)
        lines = Image.new("L", self.image.size, 0)
        draw = ImageDraw.Draw(lines)
        span = int(math.hypot(*self.image.size))
        c, s = math.cos(math.radians(angle_deg)), math.sin(math.radians(angle_deg))
        half = width_um * DRAWING_PX_PER_UM / 2
        for offset in range(-span, span, int(pitch * DRAWING_PX_PER_UM)):
            x, y = -s * offset, c * offset
            draw.polygon(
                [
                    (x - c * span + s * half, y - s * span - c * half),
                    (x + c * span + s * half, y + s * span - c * half),
                    (x + c * span - s * half, y + s * span + c * half),
                    (x - c * span - s * half, y - s * span + c * half),
                ],
                fill=255,
            )
        self.image.paste(
            255,
            (0, 0),
            Image.composite(lines, Image.new("L", self.image.size, 0), inside),
        )


def _px(point):
    return (point[0] * DRAWING_PX_PER_UM, point[1] * DRAWING_PX_PER_UM)


def draw_sailboat(d: Drawing, x: float, y: float) -> None:
    """Sailboat in a 150 x 141 um box with its top-left corner at (x, y): hatched sails,
    BOAT knocked out of the hull, two waves."""

    def at(points):
        return [(x + px, y + py) for px, py in points]

    d.rectangle(x + 73, y + 6, x + 77, y + 98)
    d.polygon(at([(77, 6), (95, 11), (77, 16)]))
    for sail, angle in (
        (at([(70, 18), (70, 94), (14, 94)]), 0),
        (at([(80, 26), (80, 94), (124, 94)]), 90),
    ):
        d.polyline(sail + sail[:2], 2.5)
        d.hatch(sail, pitch=4, width_um=2, angle_deg=angle)
    d.polygon(at([(2, 100), (148, 100), (128, 122), (20, 122)]))
    d.text((x + 75, y + 111.5), "BOAT", 15, ink=False)
    d.wave(x, x + 150, y + 130, 2.2, 18, 2.5)
    d.wave(x + 10, x + 140, y + 138, 2.2, 18, 2.5)


def draw_boat_icon(d: Drawing, x: float, y: float, height: float) -> None:
    """Solid sailboat icon with its top-left corner at (x, y)."""
    k = height / 32
    d.rectangle(x + 19 * k, y, x + 21.5 * k, y + 24 * k)
    d.polygon(
        [(x + 18 * k, y + 2 * k), (x + 18 * k, y + 22 * k), (x + 3 * k, y + 22 * k)]
    )
    d.polygon(
        [(x + 23 * k, y + 5 * k), (x + 23 * k, y + 22 * k), (x + 35 * k, y + 22 * k)]
    )
    d.polygon(
        [
            (x, y + 24.5 * k),
            (x + 40 * k, y + 24.5 * k),
            (x + 34 * k, y + 32 * k),
            (x + 6 * k, y + 32 * k),
        ]
    )


def corner_logo() -> np.ndarray:
    """Sailboat rotated 45 degrees along the chamfer, with TT 2026 upright in the top-left."""
    label = Drawing(CORNER_SIZE_UM, CORNER_SIZE_UM)
    label.text((44, 16), "TT 2026", 13)
    left, top, right, bottom = (v / DRAWING_PX_PER_UM for v in label.image.getbbox())
    # The label box (3 um around the text) is a keep-out for the boat, in macro coordinates
    x0, x1 = left - 3, right + 3
    y0, y1 = CORNER_SIZE_UM - bottom - 3, CORNER_SIZE_UM - top + 3
    label_keepout = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    boat = Drawing(CORNER_SIZE_UM, CORNER_SIZE_UM)
    draw_sailboat(boat, 66, 4)
    allowed_for_boat = allowed_area(
        CORNER_SIZE_UM,
        CORNER_SIZE_UM,
        MACRO_PIXEL_UM,
        EDGE_MARGIN_UM,
        [CORNER_TR_KEEPOUT, label_keepout],
    )
    placed = fit(crop(smooth(boat.mask())), allowed_for_boat, rotate_deg=-45)
    boat_mask = make_drc_clean(placed, allowed_for_boat, MACRO_PIXEL_UM)

    allowed = allowed_area(
        CORNER_SIZE_UM,
        CORNER_SIZE_UM,
        MACRO_PIXEL_UM,
        EDGE_MARGIN_UM,
        [CORNER_TR_KEEPOUT],
    )
    label_mask = rasterise(smooth(label.mask()), MACRO_PIXELS_PER_DRAWING_PX)
    return make_drc_clean(boat_mask | label_mask, allowed, MACRO_PIXEL_UM)


def tile_art() -> np.ndarray:
    """TINY TAPEOUT 2026 / boat icon, BOAT, BEST OF ALL TIME / waves, each in a gap between straps."""
    w, h, m = TILE_WIDTH_UM, TILE_HEIGHT_UM, TILE_STRAP_CLEARANCE_UM
    (low_bottom, low_top), (high_bottom, high_top) = TILE_PDN_STRAPS
    top_band = (m, h - high_top - m)
    middle_band = (h - high_bottom + m, h - low_top - m)
    bottom_band = (h - low_bottom + m, h - m)

    d = Drawing(w, h)
    d.fitted_text((60, top_band[0], w - 60, top_band[1]), "TINY TAPEOUT 2026")
    band_height = middle_band[1] - middle_band[0]
    draw_boat_icon(d, 6, middle_band[0], band_height)
    d.fitted_text((60, middle_band[0], 190, middle_band[1]), "BOAT")
    line_height = (band_height - 4) / 2
    d.fitted_text((200, middle_band[0], w - 6, middle_band[0] + line_height), "BEST OF")
    d.fitted_text(
        (200, middle_band[1] - line_height, w - 6, middle_band[1]), "ALL TIME"
    )
    d.wave(4, w - 4, (bottom_band[0] + bottom_band[1]) / 2, 2.6, 18, 2.6)

    allowed = allowed_area(w, h, MACRO_PIXEL_UM, EDGE_MARGIN_UM)
    art = rasterise(smooth(d.mask()), MACRO_PIXELS_PER_DRAWING_PX)
    return make_drc_clean(art, allowed, MACRO_PIXEL_UM)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output-dir", default="build")
    args = parser.parse_args()
    write_macro("tt_logo_corner_boat", corner_logo(), MACRO_PIXEL_UM, args.output_dir)
    write_macro(
        "tt_art_boat_slot",
        tile_art(),
        MACRO_PIXEL_UM,
        args.output_dir,
        full_box_obs_layers=("Metal1", "Metal2", "Metal3", "Metal4"),
    )
