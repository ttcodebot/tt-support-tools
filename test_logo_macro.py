import os
import re
import sys

import numpy as np
from scipy import ndimage  # type: ignore

sys.path.append(os.path.join(os.path.dirname(__file__), "tech", "gf180mcuD", "logo"))
from logo_macro import add_slot_holes, write_macro  # type: ignore # noqa: E402

PIXEL_UM = 0.5


def test_slot_holes_leave_no_metal_wider_than_mslot1():
    solid = np.ones((200, 200), bool)  # 100 x 100 um
    slotted = add_slot_holes(solid, PIXEL_UM)
    mslot1_px = int(30 / PIXEL_UM)
    assert not ndimage.binary_opening(
        slotted, structure=np.ones((mslot1_px, mslot1_px), bool)
    ).any()


def test_lef_obs_covers_exactly_the_drawn_shapes(tmp_path):
    mask = np.zeros((40, 60), bool)
    mask[5:35, 10:20] = True
    mask[5:15, 20:50] = True
    write_macro(
        "tt_logo_test", mask, PIXEL_UM, str(tmp_path), full_box_obs_layers=("Metal1",)
    )

    lef = (tmp_path / "tt_logo_test" / "lef" / "tt_logo_test.lef").read_text()
    metal2 = lef.split("LAYER Metal2 ;")[1].split("LAYER Metal3 ;")[0]
    rows = mask.shape[0]
    covered = np.zeros_like(mask)
    for x0, y0, x1, y1 in re.findall(r"RECT (\S+) (\S+) (\S+) (\S+) ;", metal2):
        covered[
            rows - int(float(y1) / PIXEL_UM) : rows - int(float(y0) / PIXEL_UM),
            int(float(x0) / PIXEL_UM) : int(float(x1) / PIXEL_UM),
        ] = True
    assert (covered == mask).all()
    metal1 = lef.split("LAYER Metal1 ;")[1].split("LAYER Metal2 ;")[0]
    assert re.findall(r"RECT (.*) ;", metal1) == ["0.000 0.000 30.000 20.000"]
