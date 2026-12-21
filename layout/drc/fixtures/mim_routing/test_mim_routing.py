#!/usr/bin/env python3
"""Geometry checks for the MiM top-plate routing fixture (gf180-bandgap#353).

``layout/netlist/verify_mim_routing.py`` was an on-demand diagnostic that no
test or CI step ran. It rejected three kinds of top-plate routing defect by
reading layer geometry out of a GDS: no recognised plate, a number of Via4
landings other than one, and an off-plate landing not joined to the plate.
Its predicate now lives in ``mim_routing_check.py`` beside this file, and
these tests apply it to small synthetic GDS files, one per case, drawn by
``generate.py``:

==================================  =====  ============================
fixture                             ok     reason
==================================  =====  ============================
``control_on_plate``                pass   ``via4_on_plate``
``control_tab``                     pass   ``plate_and_landing_joined``
``missing_plate_no_cap_mk``         fail   ``no_recognised_plate``
``missing_plate_no_mim_l_mk``       fail   ``no_recognised_plate``
``missing_plate_fusetop_off_mk``    fail   ``no_recognised_plate``
``via4_zero_absent``                fail   ``via4_landing_count``
``via4_zero_off_fusetop``           fail   ``via4_landing_count``
``via4_two``                        fail   ``via4_landing_count``
``carrier_island``                  fail   ``plate_not_on_carrier``
``carrier_straddle``                fail   ``carrier_count``
==================================  =====  ============================

Every case asserts the *reason*, not only the pass/fail bit, so a defect
that is rejected by the wrong branch fails here.

Scope: this proves the predicate on the synthetic fixtures. It does not read
``layout/bandgap_top/bandgap_top.gds``.

The klayout-dependent cases skip where the ``klayout`` python module is
absent; the CI ``signoff`` job runs them through
``.github/scripts/test_layout.sh --require-no-skips``::

    uv run --with klayout python3 -m unittest \\
        layout.drc.fixtures.mim_routing.test_mim_routing -v
"""

from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent

try:
    import klayout.db as kdb

    HAVE_KLAYOUT = True
except ImportError:  # pragma: no cover - environment-dependent
    kdb = None  # type: ignore[assignment]
    HAVE_KLAYOUT = False


def _load(unique_name: str, filename: str):
    # Loaded by path under a unique name rather than a bare import: this repo
    # has several `generate.py` modules, and a bare import picks whichever
    # one a sibling test already put in `sys.modules` (same reason as
    # m2m3_stack_probe's test).
    spec = importlib.util.spec_from_file_location(unique_name, HERE / filename)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check = None
fixture = None
if HAVE_KLAYOUT:
    check = _load("mim_routing_check", "mim_routing_check.py")
    fixture = _load("mim_routing_generate", "generate.py")

#: fixture name -> (passes, reason). Stated here, independently of the
#: generator, so a variant cannot quietly change what it is expected to prove.
EXPECTED = {
    "control_on_plate": (True, "via4_on_plate"),
    "control_tab": (True, "plate_and_landing_joined"),
    "missing_plate_no_cap_mk": (False, "no_recognised_plate"),
    "missing_plate_no_mim_l_mk": (False, "no_recognised_plate"),
    "missing_plate_fusetop_off_mk": (False, "no_recognised_plate"),
    "via4_zero_absent": (False, "via4_landing_count"),
    "via4_zero_off_fusetop": (False, "via4_landing_count"),
    "via4_two": (False, "via4_landing_count"),
    "carrier_island": (False, "plate_not_on_carrier"),
    "carrier_straddle": (False, "carrier_count"),
}

# Layers, gf180mcu GDS numbering. Repeated here so the fixture-property
# probes below do not depend on the module under test.
FUSETOP = (75, 0)
CAP_MK = (117, 5)
MIM_L_MK = (117, 10)
VIA4 = (41, 0)

PLATE_AREA_DBU2 = 10000 * 10000  # the 10 um square top plate, in dbu^2


def gds_path(name: str) -> Path:
    return HERE / f"{name}.gds"


class Probe:
    """What a fixture actually contains, measured without the predicate.

    Each defect has to be the *only* thing wrong with its fixture, otherwise
    a rejection does not show which check fired. These numbers let a test
    state that directly.
    """

    def __init__(self, name: str) -> None:
        layout = kdb.Layout()
        layout.read(str(gds_path(name)))
        cell = layout.top_cell()

        def region(spec: tuple[int, int]):
            index = layout.find_layer(*spec)
            if index is None:
                return kdb.Region()
            return kdb.Region(cell.begin_shapes_rec(index)).merged()

        fusetop = region(FUSETOP)
        via4 = region(VIA4)
        recognised = fusetop & region(CAP_MK) & region(MIM_L_MK)
        landings = via4.interacting(fusetop)
        self.plate_area = recognised.area()
        self.via4_shapes = via4.count()
        self.landings = landings.count()
        self.landings_on_plate = (landings & recognised).count()
        self.fusetop_polygons = fusetop.count()


class FixtureInventoryTests(unittest.TestCase):
    """Runs on a bare runner too: a deleted or stray GDS fails without klayout."""

    def test_every_expected_case_has_a_committed_gds(self) -> None:
        for name in EXPECTED:
            with self.subTest(fixture=name):
                self.assertTrue(gds_path(name).is_file(), f"missing {name}.gds")

    def test_no_gds_is_left_without_an_expected_verdict(self) -> None:
        committed = {path.stem for path in HERE.glob("*.gds")}
        self.assertEqual(committed, set(EXPECTED))


@unittest.skipUnless(HAVE_KLAYOUT, "requires the klayout python module")
class _GeometryCase(unittest.TestCase):
    def assertVerdict(self, name: str) -> None:
        ok, reason = EXPECTED[name]
        verdict = check.check_gds(gds_path(name))
        self.assertEqual(
            (verdict.ok, verdict.reason), (ok, reason), f"{name}: {verdict.detail}"
        )


class ControlTests(_GeometryCase):
    """Valid routing passes, by both of the predicate's passing branches."""

    def test_one_via4_on_the_recognised_plate_passes(self) -> None:
        probe = Probe("control_on_plate")
        self.assertEqual(probe.plate_area, PLATE_AREA_DBU2)
        self.assertEqual((probe.landings, probe.landings_on_plate), (1, 1))
        self.assertVerdict("control_on_plate")

    def test_off_plate_via4_on_a_continuous_tab_passes(self) -> None:
        """The same off-plate landing ``carrier_island`` rejects, with the
        tab drawn all the way back to the plate."""
        probe = Probe("control_tab")
        self.assertGreater(probe.plate_area, 0)
        self.assertEqual((probe.landings, probe.landings_on_plate), (1, 0))
        self.assertEqual(probe.fusetop_polygons, 1)
        self.assertVerdict("control_tab")


class MissingPlateTests(_GeometryCase):
    """``FuseTop & CAP_MK & MIM_L_MK`` is empty; a Via4 still lands on
    FuseTop, so the missing plate is the only defect. One fixture per term
    of the intersection."""

    def check_missing_plate(self, name: str) -> None:
        probe = Probe(name)
        self.assertEqual(probe.plate_area, 0)
        self.assertEqual(probe.landings, 1)
        self.assertVerdict(name)

    def test_no_cap_mk_is_rejected(self) -> None:
        self.check_missing_plate("missing_plate_no_cap_mk")

    def test_no_mim_l_mk_is_rejected(self) -> None:
        self.check_missing_plate("missing_plate_no_mim_l_mk")

    def test_fusetop_outside_the_markers_is_rejected(self) -> None:
        self.check_missing_plate("missing_plate_fusetop_off_mk")


class Via4CountTests(_GeometryCase):
    """The recognised plate is intact; the number of Via4 landings on
    FuseTop is not exactly one."""

    def check_count(self, name: str, via4_shapes: int, landings: int) -> None:
        probe = Probe(name)
        self.assertEqual(probe.plate_area, PLATE_AREA_DBU2)
        self.assertEqual((probe.via4_shapes, probe.landings), (via4_shapes, landings))
        self.assertVerdict(name)

    def test_no_via4_at_all_is_rejected(self) -> None:
        self.check_count("via4_zero_absent", via4_shapes=0, landings=0)

    def test_a_via4_that_misses_fusetop_is_rejected(self) -> None:
        """One Via4 is drawn, so only the on-FuseTop filter makes this zero."""
        self.check_count("via4_zero_off_fusetop", via4_shapes=1, landings=0)

    def test_two_distinct_landings_are_rejected(self) -> None:
        self.check_count("via4_two", via4_shapes=2, landings=2)


class DisconnectedCarrierTests(_GeometryCase):
    """The recognised plate is intact and exactly one Via4 lands on FuseTop,
    but off the plate, so the predicate reaches its carrier checks."""

    def check_reaches_carrier(self, name: str) -> Probe:
        probe = Probe(name)
        self.assertEqual(probe.plate_area, PLATE_AREA_DBU2)
        self.assertEqual((probe.landings, probe.landings_on_plate), (1, 0))
        return probe

    def test_via4_on_a_separate_fusetop_island_is_rejected(self) -> None:
        probe = self.check_reaches_carrier("carrier_island")
        self.assertEqual(probe.fusetop_polygons, 2)  # the plate, and the island
        self.assertVerdict("carrier_island")

    def test_via4_bridging_two_fusetop_islands_is_rejected(self) -> None:
        probe = self.check_reaches_carrier("carrier_straddle")
        self.assertEqual(probe.fusetop_polygons, 3)  # the plate, and two islands
        self.assertVerdict("carrier_straddle")


@unittest.skipUnless(HAVE_KLAYOUT, "requires the klayout python module")
class GenerationTests(unittest.TestCase):
    def test_generator_draws_exactly_the_expected_cases(self) -> None:
        self.assertEqual(set(fixture.VARIANTS), set(EXPECTED))

    def test_generation_is_deterministic(self) -> None:
        """Re-running the generator must reproduce each committed GDS
        byte-for-byte, the contract ``layout/README.md`` documents for every
        generated layout in this repo."""
        with tempfile.TemporaryDirectory() as tmp:
            for name in EXPECTED:
                with self.subTest(fixture=name):
                    out = Path(tmp) / f"{name}.gds"
                    fixture.build(name).layout.write(str(out), fixture.save_options())
                    self.assertEqual(out.read_bytes(), gds_path(name).read_bytes())


if __name__ == "__main__":
    unittest.main()
