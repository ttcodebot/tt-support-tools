"""Build a GF180MCU logo macro (GDS, LEF, Verilog stub) from a drawn bitmap.

The art is drawn identically on Metal1-5, like the corner logos. Solid areas
wide enough for a 28 x 28 um square get a grid of holes (MSLOT.1 limits
unslotted metal to 30 um), and pixels touching only at a corner are joined, so
the macro passes DRC on its own. Callers draw the art as a boolean image at
any resolution and pass its size in um.
"""

import os
from typing import Sequence

import gdstk
import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage, signal

PRBOUNDARY_LAYER = (0, 0)
METAL_LAYERS = {
    "Metal1": (34, 0),
    "Metal2": (36, 0),
    "Metal3": (42, 0),
    "Metal4": (46, 0),
    "Metal5": (81, 0),
}

# Pad ring chamfer inside the 220 x 220 um top-right corner logo box (box coordinates, um)
CORNER_TR_KEEPOUT = [(0.0, 0.0), (0.0, 150.34), (150.34, 0.0)]
KEEPOUT_MARGIN_UM = 6

Polygon = Sequence[tuple[float, float]]


def smooth(drawing: np.ndarray) -> np.ndarray:
    """Remove anti-aliasing jaggies from a drawing before it is resampled."""
    return ndimage.median_filter(drawing, size=7)


def crop(mask: np.ndarray) -> np.ndarray:
    ys, xs = np.nonzero(mask)
    return mask[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]


def rasterise(drawing: np.ndarray, scale: float, rotate_deg: float = 0) -> np.ndarray:
    """Resample to macro pixels; `scale` is macro pixels per drawing pixel.

    A macro pixel is set when the art covers at least half of it.
    """
    supersample = 8
    im = Image.fromarray((drawing * 255).astype(np.uint8))
    if rotate_deg:
        im = im.rotate(rotate_deg, resample=Image.BILINEAR, expand=True)
    w = max(1, int(round(im.width * scale * supersample)))
    h = max(1, int(round(im.height * scale * supersample)))
    fine = np.asarray(im.resize((w, h), Image.BOX)).astype(np.float32) / 255
    rows, cols = -(-h // supersample), -(-w // supersample)
    padded = np.zeros((rows * supersample, cols * supersample), np.float32)
    padded[:h, :w] = fine
    coverage = padded.reshape(rows, supersample, cols, supersample).mean(axis=(1, 3))
    return coverage >= 0.5


def allowed_area(
    width_um: float,
    height_um: float,
    pixel_um: float,
    edge_margin_um: float,
    keepouts: Sequence[Polygon] = (),
) -> np.ndarray:
    """Pixels the art may use: inside the edge margin, away from the keep-out polygons."""
    rows, cols = int(round(height_um / pixel_um)), int(round(width_um / pixel_um))
    allowed = np.zeros((rows, cols), bool)
    e = int(np.ceil(edge_margin_um / pixel_um))
    allowed[e : rows - e, e : cols - e] = True
    if keepouts:
        img = Image.new("L", (cols, rows), 0)
        draw = ImageDraw.Draw(img)
        for poly in keepouts:
            points = [(x / pixel_um, rows - y / pixel_um) for x, y in poly]
            draw.polygon(points, fill=255, outline=255)
        r = int(np.ceil(KEEPOUT_MARGIN_UM / pixel_um))
        yy, xx = np.mgrid[-r : r + 1, -r : r + 1]
        disk = xx**2 + yy**2 <= r * r
        allowed &= ~ndimage.binary_dilation(np.asarray(img) > 0, structure=disk)
    return allowed


def fit(drawing: np.ndarray, allowed: np.ndarray, rotate_deg: float) -> np.ndarray:
    """Place the art at the largest scale that fits `allowed`, centred among the valid positions.

    Binary search over the scale, in macro pixels per drawing pixel.
    """
    blocked = (~allowed).astype(np.float32)
    lo, hi = 1e-3, 2.0
    best = None
    for _ in range(18):
        scale = (lo + hi) / 2
        art = crop(rasterise(drawing, scale, rotate_deg))
        if art.shape[0] > blocked.shape[0] or art.shape[1] > blocked.shape[1]:
            hi = scale
            continue
        hits = signal.fftconvolve(
            blocked, art[::-1, ::-1].astype(np.float32), mode="valid"
        )
        ys, xs = np.nonzero(hits < 0.5)
        if len(ys) == 0:
            hi = scale
        else:
            lo = scale
            best = (art, ys, xs)
    if best is None:
        raise ValueError("the art does not fit the allowed area")
    art, ys, xs = best
    i = np.argmin((ys - ys.mean()) ** 2 + (xs - xs.mean()) ** 2)
    placed = np.zeros(allowed.shape, bool)
    placed[ys[i] : ys[i] + art.shape[0], xs[i] : xs[i] + art.shape[1]] = art
    return placed


def join_diagonals(mask: np.ndarray) -> np.ndarray:
    """Fill one pixel wherever two pixels touch only at a corner."""
    mask = mask.copy()
    while True:
        a, b = mask[:-1, :-1], mask[1:, 1:]
        c, d = mask[:-1, 1:], mask[1:, :-1]
        back = a & b & ~c & ~d
        forward = c & d & ~a & ~b
        if not (back.any() or forward.any()):
            return mask
        mask[:-1, 1:] |= back
        mask[:-1, :-1] |= forward


def add_slot_holes(mask: np.ndarray, pixel_um: float) -> np.ndarray:
    """Punch 2 x 2 um holes on a 14 um grid wherever a 28 x 28 um square of metal fits."""
    limit = int(28 / pixel_um)
    hole = int(round(2 / pixel_um))
    pitch = int(round(14 / pixel_um))
    wide = ndimage.binary_opening(mask, structure=np.ones((limit, limit), bool))
    if not wide.any():
        return mask
    inner = ndimage.binary_erosion(mask, structure=np.ones((7, 7), bool))
    zone = ndimage.binary_dilation(wide, structure=np.ones((5, 5), bool)) & inner
    yy, xx = np.mgrid[0 : mask.shape[0], 0 : mask.shape[1]]
    holes = ((yy % pitch) < hole) & ((xx % pitch) < hole) & zone
    return mask & ~holes


def make_drc_clean(
    mask: np.ndarray, allowed: np.ndarray, pixel_um: float
) -> np.ndarray:
    """Drop slivers and specks, join corner contacts and slot wide areas, within `allowed`."""
    mask = ndimage.binary_opening(mask, structure=np.ones((3, 3), bool))
    mask = ndimage.binary_closing(mask, structure=np.ones((2, 2), bool)) & allowed
    labels, n = ndimage.label(mask)
    sizes = ndimage.sum(mask, labels, range(1, n + 1))
    mask = np.isin(labels, 1 + np.nonzero(sizes >= int(4 / pixel_um**2))[0])
    return join_diagonals(add_slot_holes(mask, pixel_um)) & allowed


def _runs(row: np.ndarray) -> list[tuple[int, int]]:
    """(x0, x1) of every run of set pixels in a row."""
    edges = np.flatnonzero(np.diff(np.concatenate(([0], row.astype(np.int8), [0]))))
    return [(int(x0), int(x1)) for x0, x1 in zip(edges[::2], edges[1::2])]


def _obs_rects(mask: np.ndarray, pixel_um: float) -> list[tuple[float, ...]]:
    """Cover the mask with rectangles: runs merged with identical runs in the rows below."""
    rows = mask.shape[0]
    open_runs: dict[tuple[int, int], int] = {}
    rects = []
    for y in range(rows + 1):
        runs = set(_runs(mask[y])) if y < rows else set()
        bottom = rows - y
        for run in [r for r in open_runs if r not in runs]:
            rects.append((run[0], bottom, run[1], open_runs.pop(run)))
        for run in runs:
            open_runs.setdefault(run, bottom)
    return [tuple(v * pixel_um for v in r) for r in rects]


def write_macro(
    name: str,
    mask: np.ndarray,
    pixel_um: float,
    output_dir: str,
    full_box_obs_layers: Sequence[str] = (),
) -> None:
    """Write <output_dir>/<name>/{gds,lef,src}/<name>.* (the tt-multiplexer logo layout).

    The LEF blocks the drawn shapes on each metal layer, or the whole macro on
    the layers in `full_box_obs_layers`.
    """
    height_um, width_um = mask.shape[0] * pixel_um, mask.shape[1] * pixel_um
    for sub in ("gds", "lef", "src"):
        os.makedirs(os.path.join(output_dir, name, sub), exist_ok=True)

    rows = mask.shape[0]
    pixels = [
        gdstk.rectangle(
            (x0 * pixel_um, (rows - 1 - y) * pixel_um),
            (x1 * pixel_um, (rows - y) * pixel_um),
        )
        for y in range(rows)
        for x0, x1 in _runs(mask[y])
    ]
    lib = gdstk.Library(unit=1e-6, precision=1e-9)
    cell = lib.new_cell(name)
    cell.add(
        gdstk.rectangle(
            (0, 0),
            (width_um, height_um),
            layer=PRBOUNDARY_LAYER[0],
            datatype=PRBOUNDARY_LAYER[1],
        )
    )
    for layer, datatype in METAL_LAYERS.values():
        cell.add(*gdstk.boolean(pixels, [], "or", layer=layer, datatype=datatype))
    lib.write_gds(os.path.join(output_dir, name, "gds", f"{name}.gds"))

    shapes = _obs_rects(mask, pixel_um)
    lef = [
        "VERSION 5.7 ;",
        "  NOWIREEXTENSIONATPIN ON ;",
        '  DIVIDERCHAR "/" ;',
        '  BUSBITCHARS "[]" ;',
        f"MACRO {name}",
        "  CLASS BLOCK ;",
        f"  FOREIGN {name} ;",
        "  ORIGIN 0.000 0.000 ;",
        f"  SIZE {width_um:.3f} BY {height_um:.3f} ;",
        "  OBS",
    ]
    for layer_name in METAL_LAYERS:
        lef.append(f"      LAYER {layer_name} ;")
        rects = (
            [(0, 0, width_um, height_um)]
            if layer_name in full_box_obs_layers
            else shapes
        )
        lef += ["        RECT {:.3f} {:.3f} {:.3f} {:.3f} ;".format(*r) for r in rects]
    lef += ["  END", f"END {name}", "END LIBRARY", ""]
    with open(os.path.join(output_dir, name, "lef", f"{name}.lef"), "w") as f:
        f.write("\n".join(lef))

    with open(os.path.join(output_dir, name, "src", f"{name}.v"), "w") as f:
        f.write(f"(* blackbox *)\nmodule {name} ();\nendmodule\n")
