#!/usr/bin/env python3
"""Generate the MiM top-plate routing fixtures (gf180-bandgap#353).

Ten small GDS files, one per case, for ``test_mim_routing.py`` to read back
through klayout and hand to ``mim_routing_check.py``. They are synthetic:
nothing here is derived from, or says anything about,
``layout/bandgap_top/bandgap_top.gds``.

Every case starts from the same capacitor and changes one thing::

    y (um)
    12 +-------------------------+   CAP_MK, MIM_L_MK and the Metal4
       |  +-------------------+  |   bottom plate: 0..12 um square
       |  |                   |  |
       |  |  FuseTop top      |==+===========+   tab / island row,
       |  |  plate, 1..11 um  |==+===========+   y 5.5..6.5 um
       |  |                   |  |
       |  +-------------------+  |
     0 +-------------------------+
       0  1                  11  12          17   x (um)

The *recognised* top plate is ``FuseTop & CAP_MK & MIM_L_MK``, here the
10 um square. A ``Via4`` is "off-plate" when it sits on FuseTop to the right
of x = 12 um, outside both markers.

================================  ==========================================
case                              what is drawn
================================  ==========================================
``control_on_plate``              one Via4 at the centre of the plate
``control_tab``                   one Via4 off-plate, on a FuseTop tab that
                                  runs continuously back into the plate
``missing_plate_no_cap_mk``       ``control_on_plate`` without ``CAP_MK``
``missing_plate_no_mim_l_mk``     ``control_on_plate`` without ``MIM_L_MK``
``missing_plate_fusetop_off_mk``  both markers, but the only FuseTop is an
                                  island outside them, with one Via4 on it
``via4_zero_absent``              the plate, and no Via4 at all
``via4_zero_off_fusetop``         the plate, and one Via4 where there is no
                                  FuseTop
``via4_two``                      the plate, and two separate Via4 on it
``carrier_island``                ``control_tab`` with the tab cut 2 um short
                                  of the plate, leaving an island
``carrier_straddle``              the plate, and one Via4 bridging a 200 nm
                                  gap between two FuseTop islands
================================  ==========================================

The fixtures are sized to make each case unambiguous to the geometry check,
not to be DRC-clean: ``carrier_straddle``'s gap, for one, is far under any
FuseTop spacing rule.

Run from the repo root::

    uv run --with klayout python3 layout/drc/fixtures/mim_routing/generate.py

Output is byte-for-byte deterministic (GDSII header timestamps disabled), so
re-running leaves ``git diff`` empty.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Callable

import klayout.db as kdb

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "common"))

from klayout_builder import BuilderBase  # noqa: E402

# --------------------------------------------------------------------------- #
# Layers (gf180mcu GDS numbering, same table layout/bandgap_top/generate.py
# uses).
# --------------------------------------------------------------------------- #
L_VIA4 = (41, 0)
L_METAL4 = (46, 0)
L_FUSETOP = (75, 0)
L_CAP_MK = (117, 5)
L_MIM_L_MK = (117, 10)

LAYER_NAMES = {
    L_VIA4: "Via4",
    L_METAL4: "Metal4",
    L_FUSETOP: "FuseTop",
    L_CAP_MK: "CAP_MK",
    L_MIM_L_MK: "MIM_L_MK",
}

# --------------------------------------------------------------------------- #
# Geometry, in nanometres (dbu = 0.001 um).
# --------------------------------------------------------------------------- #
MARKER = (0, 0, 12000, 12000)  # CAP_MK, MIM_L_MK and the Metal4 bottom plate
PLATE = (1000, 1000, 11000, 11000)  # FuseTop top plate, 1 um inside the markers
PLATE_CENTRE = (6000, 6000)

VIA = 260  # Via4 drawn size, the DRM's fixed via width

ROW_Y0, ROW_Y1 = 5500, 6500  # the 1 um tall row that tabs and islands sit in
ROW_CY = (ROW_Y0 + ROW_Y1) // 2
TAB = (10000, ROW_Y0, 17000, ROW_Y1)  # overlaps the plate by 1 um, ends at 17 um
ISLAND = (13000, ROW_Y0, 17000, ROW_Y1)  # the tab, cut 2 um short of the plate
OFF_PLATE_VIA = (15000, ROW_CY)  # 3 um outside the markers

# carrier_straddle: two islands either side of a gap centred on OFF_PLATE_VIA,
# narrower than the via so that one Via4 touches both.
STRADDLE_GAP = 200
STRADDLE_LEFT = (13000, ROW_Y0, OFF_PLATE_VIA[0] - STRADDLE_GAP // 2, ROW_Y1)
STRADDLE_RIGHT = (OFF_PLATE_VIA[0] + STRADDLE_GAP // 2, ROW_Y0, 17000, ROW_Y1)

TWO_VIAS = ((4000, 6000), (8000, 6000))  # both on the plate, 4 um apart


class Builder(BuilderBase):
    def __init__(self, top_cell: str) -> None:
        super().__init__(top_cell, LAYER_NAMES)

    def rect(self, layer: tuple[int, int], rect: tuple[int, int, int, int]) -> None:
        self.box(layer, *rect)

    def via(self, centre: tuple[int, int]) -> None:
        cx, cy = centre
        self.box(L_VIA4, cx - VIA // 2, cy - VIA // 2, cx + VIA // 2, cy + VIA // 2)

    def capacitor(self, *, cap_mk: bool = True, mim_l_mk: bool = True, plate: bool = True) -> None:
        """The shared starting point; each flag drops one layer of it."""
        self.rect(L_METAL4, MARKER)
        if cap_mk:
            self.rect(L_CAP_MK, MARKER)
        if mim_l_mk:
            self.rect(L_MIM_L_MK, MARKER)
        if plate:
            self.rect(L_FUSETOP, PLATE)


def _control_on_plate(b: Builder) -> None:
    b.capacitor()
    b.via(PLATE_CENTRE)


def _control_tab(b: Builder) -> None:
    b.capacitor()
    b.rect(L_FUSETOP, TAB)
    b.via(OFF_PLATE_VIA)


def _missing_plate_no_cap_mk(b: Builder) -> None:
    b.capacitor(cap_mk=False)
    b.via(PLATE_CENTRE)


def _missing_plate_no_mim_l_mk(b: Builder) -> None:
    b.capacitor(mim_l_mk=False)
    b.via(PLATE_CENTRE)


def _missing_plate_fusetop_off_mk(b: Builder) -> None:
    b.capacitor(plate=False)
    b.rect(L_FUSETOP, ISLAND)
    b.via(OFF_PLATE_VIA)


def _via4_zero_absent(b: Builder) -> None:
    b.capacitor()


def _via4_zero_off_fusetop(b: Builder) -> None:
    b.capacitor()
    b.via(OFF_PLATE_VIA)


def _via4_two(b: Builder) -> None:
    b.capacitor()
    for centre in TWO_VIAS:
        b.via(centre)


def _carrier_island(b: Builder) -> None:
    b.capacitor()
    b.rect(L_FUSETOP, ISLAND)
    b.via(OFF_PLATE_VIA)


def _carrier_straddle(b: Builder) -> None:
    b.capacitor()
    b.rect(L_FUSETOP, STRADDLE_LEFT)
    b.rect(L_FUSETOP, STRADDLE_RIGHT)
    b.via(OFF_PLATE_VIA)


#: case name -> drawing function. The name is the GDS file stem; the expected
#: verdict for each lives in test_mim_routing.py, not here.
VARIANTS: dict[str, Callable[[Builder], None]] = {
    "control_on_plate": _control_on_plate,
    "control_tab": _control_tab,
    "missing_plate_no_cap_mk": _missing_plate_no_cap_mk,
    "missing_plate_no_mim_l_mk": _missing_plate_no_mim_l_mk,
    "missing_plate_fusetop_off_mk": _missing_plate_fusetop_off_mk,
    "via4_zero_absent": _via4_zero_absent,
    "via4_zero_off_fusetop": _via4_zero_off_fusetop,
    "via4_two": _via4_two,
    "carrier_island": _carrier_island,
    "carrier_straddle": _carrier_straddle,
}


def build(name: str) -> Builder:
    b = Builder(f"mim_routing_{name}")
    VARIANTS[name](b)
    return b


def save_options() -> kdb.SaveLayoutOptions:
    opts = kdb.SaveLayoutOptions()
    opts.gds2_write_timestamps = False
    return opts


def main() -> None:
    out_dir = Path(__file__).resolve().parent
    for name in VARIANTS:
        out_path = out_dir / f"{name}.gds"
        build(name).layout.write(str(out_path), save_options())
        print(f"wrote {out_path}")


if __name__ == "__main__":
    main()
