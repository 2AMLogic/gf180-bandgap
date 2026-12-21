#!/usr/bin/env python3
"""The MiM top-plate routing geometry check, as a function of a GDS path.

This is the predicate of the retired ``layout/netlist/verify_mim_routing.py``
(gf180-bandgap#17, retired by gf180-bandgap#353), moved here with its
conditions and their order unchanged so ``test_mim_routing.py`` can apply it
to the synthetic fixtures in this directory. Three things differ from the
script: the GDS is a parameter instead of the hard-wired ``bandgap_top.gds``;
each outcome is returned as a ``Verdict`` with a stable ``reason`` instead of
being printed; and the script's closing printout of the bottom plate's
``Metal4`` area, which decided nothing, is not carried over.

The question it answers: is the ``Via4`` that carries a net off the MiM
capacitor's top plate physically on that plate? The *recognised* top plate
is ``FuseTop & CAP_MK & MIM_L_MK``, the region the gf180mcu extraction deck
treats as the capacitor. In order:

==============================  =====  ====================================
``reason``                      ok     condition
==============================  =====  ====================================
``no_recognised_plate``         fail   the recognised region is empty
``via4_landing_count``          fail   Via4 polygons touching FuseTop != 1
``via4_on_plate``               pass   that Via4 overlaps the recognised
                                       region
``carrier_count``               fail   the off-plate Via4 touches a number
                                       of merged FuseTop polygons != 1
``plate_not_on_carrier``        fail   some recognised area lies outside
                                       the FuseTop polygon the Via4 is on
``plate_and_landing_joined``    pass   plate and landing are one merged
                                       FuseTop polygon
==============================  =====  ====================================

Nothing here runs against ``layout/bandgap_top/bandgap_top.gds``. See
``layout/netlist/README.md`` for the history of the check and for what
establishes the top-plate connection on the block layout.
"""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

import klayout.db as kdb

# gf180mcu GDS layer numbers, the same table layout/bandgap_top/generate.py uses.
FUSETOP = (75, 0)
CAP_MK = (117, 5)
MIM_L_MK = (117, 10)
VIA4 = (41, 0)

NO_RECOGNISED_PLATE = "no_recognised_plate"
VIA4_LANDING_COUNT = "via4_landing_count"
VIA4_ON_PLATE = "via4_on_plate"
CARRIER_COUNT = "carrier_count"
PLATE_NOT_ON_CARRIER = "plate_not_on_carrier"
PLATE_AND_LANDING_JOINED = "plate_and_landing_joined"


class Verdict(NamedTuple):
    ok: bool
    reason: str
    detail: str


def _region(layout: kdb.Layout, cell: kdb.Cell, spec: tuple[int, int]) -> kdb.Region:
    index = layout.find_layer(*spec)
    if index is None:
        return kdb.Region()
    return kdb.Region(cell.begin_shapes_rec(index))


def check_cell(layout: kdb.Layout, cell: kdb.Cell) -> Verdict:
    """Apply the check to ``cell`` and everything below it."""
    fusetop = _region(layout, cell, FUSETOP).merged()
    cap_mk = _region(layout, cell, CAP_MK).merged()
    mim_l_mk = _region(layout, cell, MIM_L_MK).merged()
    via4 = _region(layout, cell, VIA4).merged()

    recognised = fusetop & cap_mk & mim_l_mk
    if recognised.is_empty():
        return Verdict(
            False,
            NO_RECOGNISED_PLATE,
            "no FuseTop & CAP_MK & MIM_L_MK region -- no recognised top plate",
        )

    # The Via4 that carries the net off the top plate: the one landing on FuseTop.
    via4_on_fusetop = via4.interacting(fusetop)
    if via4_on_fusetop.count() != 1:
        return Verdict(
            False,
            VIA4_LANDING_COUNT,
            f"expected exactly 1 Via4 landing on FuseTop, got {via4_on_fusetop.count()}",
        )

    if not (via4_on_fusetop & recognised).is_empty():
        return Verdict(
            True,
            VIA4_ON_PLATE,
            "the Via4 lands inside the recognised plate region",
        )

    # Off-plate landing: plate and landing must be one merged FuseTop polygon,
    # so the Via4 is electrically on the plate.
    carrier = fusetop.interacting(via4_on_fusetop)
    if carrier.count() != 1:
        return Verdict(
            False,
            CARRIER_COUNT,
            f"Via4 lands on {carrier.count()} FuseTop polygons, expected 1",
        )
    if (recognised - carrier).area() != 0:
        return Verdict(
            False,
            PLATE_NOT_ON_CARRIER,
            "the recognised plate is not part of the FuseTop polygon the Via4 "
            "lands on -- the top plate is floating",
        )

    dbu2 = layout.dbu * layout.dbu
    return Verdict(
        True,
        PLATE_AND_LANDING_JOINED,
        f"recognised top plate ({recognised.area() * dbu2:.1f} um^2) and the Via4 "
        f"landing are one merged FuseTop polygon ({carrier.area() * dbu2:.1f} um^2)",
    )


def check_gds(path: str | Path) -> Verdict:
    """Read ``path`` and apply the check to its single top cell."""
    layout = kdb.Layout()
    layout.read(str(path))
    return check_cell(layout, layout.top_cell())
