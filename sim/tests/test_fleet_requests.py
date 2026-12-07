#!/usr/bin/env python3
"""tb.json-driven fleet requests and their ingest to PointResult (issue #424).

No PDK, ngspice, fleet credentials or network: the PDK include is a stub file
and every klt report is synthesized.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM))
sys.path.insert(0, str(SIM / "tools"))

import fleet_common as fc  # noqa: E402
import mk_klt_fleet_request as mk  # noqa: E402

REMOTE = {"provider": "aws-batch", "job_id": "job-424", "runner_klt_version": "0.7.0", "client_klt_version": "0.7.0",
          "runner_compatibility": "match"}

#: Every bench with a tb.json and no dedicated builder before #424, and the
#: verdict `classify_bench` must give (the table in sim/harness/README.md).
UNCOVERED = {
    "smoke-bias": True, "device-resistor-tc": True, "device-mos-vth": True, "device-pnp-vbe": True,
    "device-mos-mismatch": True, "device-pnp-mismatch": True,
    "amp-loop-stability": False, "amp-offset-sensitivity": False, "amp-psrr": False, "bandgap-loop-smoke": False,
    "core-mirror-sensitivity": False, "core-psrr-ideal-amp": False, "startup-disabled-control": False,
    "startup-extracted": False, "startup-slow-ramp": False, "startup-state-search": False,
    "startup-state-search-extracted": False, "trim-coverage": False,
}


def load(bench):
    tb = json.loads((SIM / bench / "testbench" / "tb.json").read_text())
    return tb, SIM / bench / "testbench" / tb["netlist"]


def build(bench, d):
    """``(tb, plan, files)`` of a generic bench, on a stub PDK include under ``d``."""
    inc = Path(d) / "design.ngspice"
    inc.write_text("* stub pdk\n")
    tb, net = load(bench)
    plan, files = mk.build_plan(bench, tb, design_include=inc, dut=inc, tb_netlist=net, dut_rel="x",
                                submitting_klt_version="0.7.0")
    return tb, plan, files


def klt_report(tb, plan, *, drop=None, status=None, null=None, spell=None, deck="match", value=None):
    """A synthesized klt report of the plan's ``run`` request: every expected unit is a ``pass``
    corner (``status`` overrides by corner id, ``drop`` removes one) with finite measurements
    (``null`` blanks the first one of its corner). ``spell`` re-spells that corner id the other
    parseable way klt formats a temperature (``ff/novdd/-40.0C``). ``deck`` is what the report's
    root-input identity names: the plan's frozen deck (``"match"``), another deck (``"other"``) or
    nothing (``None``). ``value(i, j)`` is unit ``i``'s measurement ``j`` (0.7)."""
    entry = plan["requests"][0]
    names = list(tb["measure"])
    if value is None:
        def value(i, j):
            return 0.7
    corners = []
    for i, (p, s, t) in enumerate(entry["expected_units"]):
        head = f"{p}/{'novdd' if s is None else f'{s:.3f}V'}"
        cid = f"{head}/{t:g}C"
        if cid == spell:
            cid = f"{head}/{t:.1f}C"
        if cid == drop:
            continue
        ms = [{"name": n, "value": value(i, j)} for j, n in enumerate(names)]
        if cid == null:
            ms[0]["value"] = None
        corners.append({"corner_id": cid, "status": (status or {}).get(cid, "pass"), "measurements": ms,
                        "diagnostics": []})
    env = {"remote": REMOTE}
    if deck == "match":
        env["netlist_sha256"] = entry["deck_sha256"]
    elif deck == "other":
        env["netlist_sha256"] = fc.sha256_bytes(b"another deck")
    return {"corners": corners, "environment": env, "provenance": {"klt_version": "0.7.0"}}


class Classify(unittest.TestCase):
    def test_every_uncovered_bench_is_classified(self):
        for bench, want in UNCOVERED.items():
            tb, net = load(bench)
            ok, why = mk.classify_bench(tb, net.read_text())
            self.assertEqual(ok, want, f"{bench}: {why}")
            self.assertTrue(why)
        self.assertEqual(sorted(b for b, w in UNCOVERED.items() if w), sorted(mk.GENERIC_BENCHES))

    def test_unsupported_bench_is_refused_by_build_plan(self):
        with tempfile.TemporaryDirectory() as d:
            inc = Path(d) / "design.ngspice"
            inc.write_text("* stub\n")
            tb, net = load("amp-psrr")
            with self.assertRaises(ValueError):
                mk.build_plan("amp-psrr", tb, design_include=inc, dut=inc, tb_netlist=net, dut_rel="x")


class Request(unittest.TestCase):
    def plan(self, bench, d):
        return build(bench, d)

    def test_smoke_bias_request_comes_from_tb_json(self):
        with tempfile.TemporaryDirectory() as d:
            tb, plan, files = self.plan("smoke-bias", d)
            req = json.loads(files["run/request.json"])
            self.assertEqual(req["analysis"], {"kind": "op", "args": ""})
            self.assertEqual({m["name"]: m["expr"] for m in req["measurements"]}, tb["measure"])
            self.assertEqual(req["corners"]["temperature_c"], tb["temperatures_c"])
            self.assertEqual(req["corners"]["supply_v"], {"vsup": [2.97, 3.3, 3.63]})
            self.assertEqual(len(plan["requests"][0]["expected_units"]), 9 * 3 * 3)
            self.assertNotIn("ngspice_init", req["options"])

    def test_supplyless_bench_has_no_supply_axis(self):
        with tempfile.TemporaryDirectory() as d:
            tb, plan, files = self.plan("device-mos-vth", d)
            req = json.loads(files["run/request.json"])
            self.assertNotIn("supply_v", req["corners"])
            self.assertTrue(all(u[1] is None for u in plan["requests"][0]["expected_units"]))
            self.assertEqual([c["name"] for c in req["corners"]["process"]], ["tt", "ff", "ss", "fs", "sf"])

    def test_params_reach_the_deck(self):
        with tempfile.TemporaryDirectory() as d:
            _, _, files = self.plan("device-resistor-tc", d)
            self.assertIn(".param v_nwell=3.3", files["run/body.spice"])


class Ingest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.tb, self.plan, _ = build("device-mos-vth", self._td.name)
        self.names = list(self.tb["measure"])

    def report(self, **kw):
        return klt_report(self.tb, self.plan, **kw)

    def test_complete_report_is_all_ok(self):
        res, problems = fc.generic_point_results(self.tb, self.plan, self.report())
        self.assertEqual(problems, [])
        self.assertEqual(len(res), 15)
        self.assertTrue(all(r.status == "ok" and set(r.measurements) == set(self.names) for r in res))

    def test_missing_corner_is_an_error_point_naming_corner_and_job(self):
        res, _ = fc.generic_point_results(self.tb, self.plan, self.report(drop="ss/novdd/125C"))
        self.assertEqual(len(res), 15)
        bad = [r for r in res if r.status != "ok"]
        self.assertEqual(len(bad), 1)
        self.assertEqual(bad[0].status, "error")
        self.assertIn("ss/novdd/125C", bad[0].message)
        self.assertIn("job-424", bad[0].message)

    def test_failed_corner_and_missing_measurement(self):
        res, _ = fc.generic_point_results(self.tb, self.plan, self.report(status={"tt/novdd/27C": "error"},
                                                                          null="ff/novdd/-40C"))
        by = {(r.point.corner.name, r.point.temp_c): r for r in res}
        self.assertEqual(by[("tt", 27.0)].status, "error")
        self.assertEqual(by[("ff", -40.0)].status, "failed")
        self.assertEqual(by[("ff", -40.0)].missing, [self.names[0]])
        self.assertEqual(sum(r.status != "ok" for r in res), 2)

    def test_alternative_corner_spelling_keeps_the_partial_result(self):
        res, problems = fc.generic_point_results(self.tb, self.plan, self.report(spell="ff/novdd/-40C",
                                                                                null="ff/novdd/-40.0C"))
        self.assertEqual(problems, [])
        bad = [r for r in res if r.status != "ok"]
        self.assertEqual([(r.point.corner.name, r.point.temp_c, r.status) for r in bad], [("ff", -40.0, "failed")])
        self.assertEqual(bad[0].missing, [self.names[0]])
        self.assertEqual(bad[0].measurements, {n: 0.7 for n in self.names[1:]})
        self.assertIn("ff/novdd/-40C", bad[0].message)

    def test_alternative_corner_spelling_maps_the_klt_status(self):
        res, _ = fc.generic_point_results(self.tb, self.plan, self.report(spell="ff/novdd/-40C",
                                                                         status={"ff/novdd/-40.0C": "error"}))
        self.assertEqual([(r.point.corner.name, r.point.temp_c, r.status) for r in res if r.status != "ok"],
                         [("ff", -40.0, "error")])

    def assert_every_point_downgraded(self, rep, needle):
        """Every otherwise-valid point is ``failed`` (never PASS), keeps its measurements for
        investigation, and its message names the defect and the fleet job."""
        res, problems = fc.generic_point_results(self.tb, self.plan, rep)
        self.assertEqual(len(res), 15)
        self.assertTrue(any(needle in p for p in problems), problems)
        for r in res:
            self.assertEqual(r.status, "failed", r.message)
            self.assertIn(needle, r.message)
            self.assertIn("job-424", r.message)
            self.assertEqual(r.measurements, {n: 0.7 for n in self.names})

    def test_mismatched_deck_identity_downgrades_every_point(self):
        self.assert_every_point_downgraded(self.report(deck="other"), "different deck")

    def test_missing_root_input_identity_downgrades_every_point(self):
        self.assert_every_point_downgraded(self.report(deck=None), "no root-input identity")

    def test_runner_incompatibility_downgrades_every_point(self):
        rep = self.report()
        rep["environment"]["remote"] = dict(REMOTE, runner_compatibility="mismatch")
        res, problems = fc.generic_point_results(self.tb, self.plan, rep)
        self.assertTrue(problems)
        self.assertTrue(all(r.status == "failed" and "job-424" in r.message for r in res))

    def test_local_run_is_not_evidence(self):
        rep = self.report()
        del rep["environment"]["remote"]
        res, problems = fc.generic_point_results(self.tb, self.plan, rep)
        self.assertEqual(problems, ["run: report has no environment.remote: not a fleet run"])
        self.assertTrue(all(r.status == "failed" and "fleet job unknown" in r.message for r in res))

    def test_no_report_is_all_error_never_dropped(self):
        res, problems = fc.generic_point_results(self.tb, self.plan, None)
        self.assertEqual(len(res), 15)
        self.assertTrue(all(r.status == "error" for r in res))
        self.assertEqual(problems, ["request 'run': no report.json (batch submit failed or result not fetched)"])
        self.assertTrue(all(r.message.startswith("[fleet job unknown] corner ") and "/novdd/" in r.message
                            for r in res))

    def check_grid(self, bench, n_units, supplies):
        """The report lists its corners in reverse plan order with values distinct per unit and
        per measurement: the results must come back in plan order, each carrying its own corner's
        grid point (the nominal supply for a supply-less unit) and values."""
        tb, plan, _ = build(bench, self._td.name)
        names = list(tb["measure"])

        def value(i, j):
            return float(i * 100 + j + 1)

        rep = klt_report(tb, plan, value=value)
        rep["corners"].reverse()
        res, problems = fc.generic_point_results(tb, plan, rep)
        self.assertEqual(problems, [])
        self.assertEqual(len(res), n_units)
        self.assertEqual([(r.point.corner.name, r.point.temp_c, r.point.vdd) for r in res],
                         [(p, t, tb["nominal_supply_v"] if s is None else s)
                          for p, s, t in plan["requests"][0]["expected_units"]])
        self.assertEqual([r.point.index for r in res], list(range(n_units)))
        self.assertEqual({r.point.vdd for r in res}, supplies)
        for i, r in enumerate(res):
            self.assertEqual(r.status, "ok", r.message)
            self.assertEqual(r.measurements, {n: value(i, j) for j, n in enumerate(names)})

    def test_no_supply_plan_maps_its_grid_and_values(self):
        self.check_grid("device-mos-vth", 5 * 3, {3.3})

    def test_supplied_plan_maps_its_grid_and_values(self):
        self.check_grid("smoke-bias", 9 * 3 * 3, {2.97, 3.3, 3.63})

    def test_legacy_three_decimal_rails_match_a_four_decimal_plan(self):
        """klt writes ``3.119V`` for a planned 3.1185 V rail: that is the same unit, not an unexpected
        corner plus an absent one (the checked-in grids are exactly representable at three decimals).
        0.055 is a tolerance where half-up and ``.3f`` agree on every rail; 0.015 is the smallest where
        they do not (the binary float 3.2670... is below the tie, so ``.3f`` rounds it down)."""
        for tol in (0.055, 0.015):
            with self.subTest(supply_tolerance=tol):
                tb, net = load("smoke-bias")
                tb["supply_tolerance"] = tol
                inc = Path(self._td.name) / "design.ngspice"
                inc.write_text("* stub pdk\n")
                plan, _ = mk.build_plan("smoke-bias", tb, design_include=inc, dut=inc, tb_netlist=net, dut_rel="x",
                                        submitting_klt_version="0.7.0")
                rails = {s for _, s, _ in plan["requests"][0]["expected_units"]}
                self.assertTrue(any(abs(s * 1000 - round(s * 1000)) > 1e-6 for s in rails), rails)
                res, problems = fc.generic_point_results(tb, plan, klt_report(tb, plan))
                self.assertEqual(problems, [])
                self.assertEqual({r.status for r in res}, {"ok"})
                self.assertEqual(len(res), 81)

    def test_ambiguous_legacy_rail_is_not_matched(self):
        """Two planned rails both within rounding of one written rail: neither is guessed."""
        req = {"supply_v": None, "expected_units": [("tt", 3.1185, 27.0), ("tt", 3.1189, 27.0)]}
        key_of = fc._unit_key(req)
        self.assertEqual(key_of("tt/3.119V/27C"), ("tt", 3.119, 27.0))
        self.assertEqual(key_of("tt/3.1185V/27C"), ("tt", 3.1185, 27.0))  # exact still matches
        # one planned rail within rounding, another process / temperature is never borrowed
        req = {"supply_v": None, "expected_units": [("tt", 3.1185, 27.0), ("ss", 3.1189, 27.0)]}
        key_of = fc._unit_key(req)
        self.assertEqual(key_of("tt/3.119V/27C"), ("tt", 3.1185, 27.0))
        self.assertEqual(key_of("tt/3.119V/85C"), ("tt", 3.119, 85.0))


    def test_off_grid_and_wrong_side_of_rounding_are_not_matched(self):
        """Only a voltage klt's formatter could emit for a planned rail names it: 3.3004 V is not a
        rendering of 3.3 V, and 3.118 V is the wrong side of the boundary for 3.1185 V (-> 3.119)."""
        req = {"supply_v": None, "expected_units": [("tt", 3.3, 27.0), ("tt", 3.1185, 27.0)]}
        key_of = fc._unit_key(req)
        self.assertEqual(key_of("tt/3.3004V/27C"), ("tt", 3.3004, 27.0))
        self.assertEqual(key_of("tt/3.300V/27C"), ("tt", 3.3, 27.0))
        self.assertEqual(key_of("tt/3.118V/27C"), ("tt", 3.118, 27.0))
        self.assertEqual(key_of("tt/3.119V/27C"), ("tt", 3.1185, 27.0))
        self.assertEqual(key_of("tt/3.1185V/27C"), ("tt", 3.1185, 27.0))

    def test_off_grid_reported_rail_is_unexpected_end_to_end(self):
        tb, net = load("smoke-bias")
        tb["supply_tolerance"] = 0.055
        inc = Path(self._td.name) / "design.ngspice"
        inc.write_text("* stub pdk\n")
        plan, _ = mk.build_plan("smoke-bias", tb, design_include=inc, dut=inc, tb_netlist=net, dut_rel="x",
                                submitting_klt_version="0.7.0")
        rep = klt_report(tb, plan)
        cs = rep["corners"]
        victim = next(c for c in cs if c["corner_id"].startswith("tt/3.119V/"))
        victim["corner_id"] = victim["corner_id"].replace("3.119V", "3.118V")
        res, problems = fc.generic_point_results(tb, plan, rep)
        self.assertNotEqual({r.status for r in res}, {"ok"})


if __name__ == "__main__":
    unittest.main()
