#!/usr/bin/env python3
"""Fixture checks for the psrr-dc / line-regulation / startup fleet adapters (#237).

No PDK, ngspice, fleet credentials or network: the PDK include is a stub file,
and every klt report / waveform is synthesized.

    python3 -m unittest discover -s sim/tests -t sim/tests -v
"""

from __future__ import annotations

import ast
import contextlib
import copy
import io
import json
import math
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

SIM = Path(__file__).resolve().parents[1]
REPO = SIM.parent
sys.path.insert(0, str(SIM))
sys.path.insert(0, str(SIM / "tools"))

import fleet_common as fc  # noqa: E402
import fleet_ingest as fi  # noqa: E402
import mk_klt_device_request as dev  # noqa: E402
import mk_klt_fleet_request as mk  # noqa: E402
import mk_klt_mc_request as mc  # noqa: E402
import mk_klt_request as mkr  # noqa: E402
import tc_ingest as ti  # noqa: E402
from harness import evidence_lint  # noqa: E402
from harness import report as hreport  # noqa: E402
from suite import analysis, completeness, spec  # noqa: E402
from suite.cli import BenchRun, expected_corner_ids  # noqa: E402
from suite.combined import provenance_of_path  # noqa: E402

DUT = REPO / "sim" / "dut" / "bandgap_top.spice"
REMOTE = {
    "provider": "aws-batch", "job_id": "job-1", "instance_type": "c7a", "lifecycle": "spot", "state": "SUCCEEDED",
    "exit_code": 0, "runner_klt_version": "0.7.0+gtest", "client_klt_version": "0.7.0+gtest", "runner_compatibility": "match",
}
GIT = {"short": "abc1234", "commit": "abc1234", "branch": "test", "dirty": False}


# ---------------------------------------------------------------- waveforms


def write_wave(path: Path, cols: dict) -> str:
    names = list(cols)
    rows = [list(r) for r in zip(*cols.values())]
    path.write_text(json.dumps({"plotname": "x", "variables": [{"index": i, "name": n, "type": "voltage"} for i, n in enumerate(names)], "points": rows}))
    return str(path)


def ac_wave(psrr_db=80.0):
    f = [0.1 * 10 ** (i / 20) for i in range(161)]
    return {"frequency": f, "v(vref)": [10 ** (-psrr_db / 20)] * len(f)}


def op_wave(vref=1.2):
    x = [2.97 + 0.33 * i for i in range(3)]
    return {"v-sweep": x, "v(vref)": [vref] * 3}


def dc_wave(slope=1e-5, n=133):
    x = [2.97 + 0.005 * i for i in range(n)]
    return {"v-sweep": x, "v(vref)": [1.2 + slope * (v - 3.3) for v in x], "v(vdd)": x}


def iq_vals(iq_ua=(20.0, 25.0, 30.0), vref=1.2):
    """isup/vref `.meas` readings of one iq sweep unit at -40 / 27 / 125 C (A, V; isup is negative)."""
    out = {}
    for tag, ua in zip(("m40", "27", "125"), iq_ua):
        out[f"isup_{tag}"], out[f"vref_{tag}"] = -ua * 1e-6, vref
    return out


def tran_wave(supply, kind="clean", n=1000):
    """vdd ramps 0->supply in 1 us (or 2 ms for 'negative'); vref settles with
    tau; 'chatter' re-exits the 1 % band late; 'negative' is in band from t=0."""
    t = [3e-3 * i / (n - 1) for i in range(n)]
    ramp = 2e-3 if kind == "negative" else 1e-6
    vdd = [min(supply, supply * x / ramp) for x in t]
    final = 1.2
    if kind == "negative":
        vref = [final] * n
    else:
        vref = [final * (1 - math.exp(-x / 50e-6)) for x in t]
        if kind == "chatter":
            for i, x in enumerate(t):
                if 1.8e-3 <= x <= 1.82e-3:
                    vref[i] = final * 1.03  # leaves the band again long after the first entry
    return {
        "time": t, "v(vdd)": vdd, "v(vref)": vref,
        "i(vsup)": [-30e-6] * n, "i(v.xtop.vsu_sense)": [0.2e-6] * n, "v(xtop.xx3.det)": [0.05] * n,
    }


# ---------------------------------------------------------------- fixtures


class Fixture:
    """A synthetic work dir (plan, decks, reports, waveforms) for one bench."""

    def __init__(self, bench, tmp: Path, *, wave=None, vals=None, include_wave=True, dut=DUT,
                 dut_rel="sim/dut/bandgap_top.spice"):
        self.bench, self.tmp = bench, tmp
        self.tb = fi.load_tb(bench)
        self.dut, self.dut_rel = dut, dut_rel
        (tmp / "design.ngspice").write_text("* stub pdk include\n")
        self.plan, self.files = mk.build_plan(
            bench, self.tb, design_include=tmp / "design.ngspice", dut=dut,
            tb_netlist=SIM / bench / "testbench" / self.tb["netlist"], dut_rel=dut_rel,
            submitting_klt_version="0.7.0+gtest")
        for rel, text in self.files.items():
            p = tmp / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        self.wave = wave
        self.vals = vals
        self.include_wave = include_wave
        self.reports = {r["name"]: self.make_report(r) for r in self.plan["requests"]}

    def corner_id(self, r, p, s, t):
        sup = r["supply_v"] if s is None else s
        label = "novdd" if (s is None and r["supply_v"] is None) else f"{sup:.3f}V"
        return f"{p}/{label}/{t:g}C"

    def unit_vals(self, r, p, s, t):
        if self.vals:
            return self.vals(r, p, s, t)
        if self.bench == "psrr-dc":
            if r["role"] == "ac":
                return {f"vdb_{tag}": -80.0 for tag in fi.PSRR_TAGS}
            return {}
        if self.bench == "line-regulation":
            return {"vref_min": 1.2 - 3.3e-6, "vref_max": 1.2 + 3.3e-6, "v_lo_check": 2.97, "v_hi_check": 3.63}
        if self.bench == "iq":
            return iq_vals()
        return {}

    def unit_wave(self, r, p, s, t):
        if self.wave:
            return self.wave(r, p, s, t)
        if self.bench == "psrr-dc":
            return ac_wave() if r["role"] == "ac" else op_wave()
        if self.bench == "line-regulation":
            return dc_wave()
        if self.bench == "iq":
            return None  # the iq request asks for no waveform: `.meas` readings only
        return tran_wave(r["supply_v"])

    def make_report(self, r):
        corners = []
        for p, s, t in r["expected_units"]:
            cid = self.corner_id(r, p, s, t)
            art = {}
            w = self.unit_wave(r, p, s, t)
            if w is not None and self.include_wave:
                d = self.tmp / r["name"] / "out"
                d.mkdir(parents=True, exist_ok=True)
                slug = cid.replace("/", "_")
                art["waveform"] = write_wave(d / f"{slug}.json", w)
                (d / f"{slug}.log").write_text(f"ngspice log {cid}\n")
                art["log"] = str(d / f"{slug}.log")
            corners.append({
                "corner_id": cid, "status": "pass", "diagnostics": [],
                "measurements": [{"name": k, "value": v} for k, v in self.unit_vals(r, p, s, t).items()],
                "artifacts": art,
            })
        return {"corners": corners, "environment": {"engine": "ngspice", "engine_version": "46", "remote": dict(REMOTE),
                                "netlist_sha256": r["deck_sha256"]},
                "provenance": {"klt_version": "0.7.0+gtest", "pdk": {"name": "gf180mcuD", "version": "x"},
                               "input": {"content_hash": "sha256:" + r["deck_sha256"], "role": "netlist"}}}

    def decks(self):
        return {r["name"]: (self.tmp / r["name"] / "body.spice").read_text() for r in self.plan["requests"]}

    def requests(self):
        return {r["name"]: (self.tmp / r["name"] / "request.json").read_text()
                for r in self.plan["requests"] if (self.tmp / r["name"] / "request.json").exists()}

    def assess(self, **kw):
        kw.setdefault("dut_sha", fc.sha256_file(self.dut))
        kw.setdefault("decks", self.decks())
        kw.setdefault("requests", self.requests())
        return fi.assess_bench(self.bench, self.tb, self.plan, self.reports, self.tmp, **kw)

    def record(self, res, dut_label=None):
        """build_record() in memory (#492): the bench render is part of the
        reporting contract, so tests assert on it without writing evidence."""
        return fi.build_record("20261115-120000-gtest", datetime(2026, 11, 15, 12, 0, 0), self.bench,
                               self.tb, self.plan, res, self.reports,
                               dut_label=dut_label or self.dut_rel, issue=492, supersedes=None, note=None)

    def corner(self, name, idx=0):
        return self.reports[name]["corners"][idx]


def printed(x: float) -> float:
    """A value as klt reads it from ngspice's `print` line: 7 significant digits."""
    return float(f"{x:e}")


#: Known-resistor references from sim/output-noise/unit-probe/README.md (#252):
#: amplitude-mode ngspice output for Req = 5 kohm at 27 C.
PROBE_TOTAL_V = 2.8644637779e-08      # onoise_total over 0.1-10 Hz, V rms
PROBE_DENSITY_V_RTHZ = 9.1038635016e-09  # onoise_spectrum, V/sqrt(Hz)


class NoiseFixture(Fixture):
    """Synthetic output-noise work dir: the three requests (op, noise_1 band,
    noise_2 spot), klt expr measurements with their reported units, and the
    waveform artifacts klt returns (operating-point plot / integrated-noise
    plot with ngspice's variable types)."""

    def __init__(self, bench, tmp, *, raw=None, docs=None, units=None, include_wave=True, dut=DUT,
                 dut_rel="sim/dut/bandgap_top.spice"):
        self.raw_override, self.docs_override, self.units_override = raw, docs, units
        super().__init__(bench, tmp, include_wave=include_wave, dut=dut, dut_rel=dut_rel)

    # full-precision "true" values of one corner (index i over the report)
    def truth(self, r, i):
        total = PROBE_TOTAL_V * (600.0 + 7.0 * i)  # ~17 uVrms, moves with the corner (spread floor)
        dens = PROBE_DENSITY_V_RTHZ * 97.0 * (1.0 + 0.01 * i)
        vals = {"vref_op": 1.2019834567 + 1e-5 * i, "onoise_int_0p1_10hz_uvrms": total,
                "onoise_1khz_nv_rthz": dens, "onoise_10khz_nv_rthz": dens * 0.97, "onoise_100khz_nv_rthz": dens * 1.1}
        for name, s in self.plan["noise"]["measures"].items():
            if s["vector"] == "frequency":
                idx = int(s["expr"].split("[")[1].rstrip("])"))
                rq = self.plan["noise"]["requests"][s["request"]]
                vals[name] = rq["f_lo"] * 10 ** (idx / rq["per_dec"])
        return vals

    def corner_raw(self, r, i):
        nspec = self.plan["noise"]
        t = self.truth(r, i)
        out = {f"raw_{m}": printed(t[m]) for m, s in nspec["measures"].items() if s["request"] == r["name"]}
        if r["role"] == "noise":
            out.update({"n_points": float(r["n_points"]), "sqrnoise_set": 0.0})
        if self.raw_override:
            out = self.raw_override(r, i, out)
        return out

    def corner_doc(self, r, i):
        t = self.truth(r, i)
        if r["role"] == "op_point":
            doc = {"plotname": "Operating Point",
                   "variables": [{"index": 0, "name": "v(vdd)", "type": "voltage"},
                                 {"index": 1, "name": "v(vref)", "type": "voltage"}],
                   "points": [[3.3, t["vref_op"]]]}
        else:
            total = t["onoise_int_0p1_10hz_uvrms"] if r["name"] == "noise_1" else t["onoise_int_0p1_10hz_uvrms"] * 3
            doc = {"plotname": "Integrated Noise",
                   "variables": [{"index": 0, "name": "v(onoise_total)", "type": "voltage"},
                                 {"index": 1, "name": "v(inoise_total)", "type": "voltage"}],
                   "points": [[total, total * 2]]}
        if self.docs_override:
            doc = self.docs_override(r, i, doc)
        return doc

    def make_report(self, r):
        mk_units = {m["name"]: m["unit"] for m in json.loads(self.files[f"{r['name']}/request.json"])["measurements"]}
        corners = []
        for i, (p, s, t) in enumerate(r["expected_units"]):
            cid = self.corner_id(r, p, s, t)
            slug = cid.replace("/", "_")
            d = self.tmp / r["name"] / "out"
            d.mkdir(parents=True, exist_ok=True)
            art = {}
            doc = self.corner_doc(r, i)
            if doc is not None and self.include_wave:
                (d / f"{slug}.json").write_text(json.dumps(doc))
                art["waveform"] = str(d / f"{slug}.json")
            (d / f"{slug}.log").write_text(f"ngspice log {cid}\n")
            art["log"] = str(d / f"{slug}.log")
            u = dict(mk_units)
            if self.units_override:
                u = self.units_override(r, i, u)
            corners.append({
                "corner_id": cid, "status": "pass", "diagnostics": [],
                "measurements": [{"name": k, "value": v, "unit": u.get(k)} for k, v in self.corner_raw(r, i).items()],
                "artifacts": art,
            })
        return {"corners": corners, "environment": {"engine": "ngspice", "engine_version": "46", "remote": dict(REMOTE),
                                "netlist_sha256": r["deck_sha256"]},
                "provenance": {"klt_version": "0.7.0+gtest", "pdk": {"name": "gf180mcuD", "version": "x"},
                               "input": {"content_hash": "sha256:" + r["deck_sha256"], "role": "netlist"}}}

class TmpCase(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.tmp = Path(self._td.name)

    def fx(self, bench, **kw):
        return (NoiseFixture if bench == mk.NOISE_BENCH else Fixture)(bench, self.tmp, **kw)


# ---------------------------------------------------------------- requests


class Requests(TmpCase):
    def test_corner_list_is_the_harness_corner_list(self):
        for bench in mk.BENCHES:
            with self.subTest(bench=bench):
                f = self.fx(bench) if bench != "psrr-dc" else Fixture(bench, self.tmp)
                names = [c.name for c in fi.hc.resolve_corners(f.tb["corners"])]
                for r in f.plan["requests"]:
                    req = json.loads((self.tmp / r["name"] / "request.json").read_text())
                    self.assertEqual([p["name"] for p in req["corners"]["process"]], names)
                    if bench == "iq":  # the temperatures are read inside the dc temp sweep (IqRequests)
                        continue
                    self.assertEqual(req["corners"]["temperature_c"], f.tb["temperatures_c"])
                    self.assertEqual({(p, t) for p, _, t in r["expected_units"]},
                                     {(n, float(t)) for n in names for t in f.tb["temperatures_c"]})
                    self.assertTrue(req["options"]["keep_artifacts"])

    def test_psrr_ac_request_and_companion(self):
        f = self.fx("psrr-dc")
        ac = json.loads((self.tmp / "ac" / "request.json").read_text())
        self.assertEqual(ac["analysis"], {"kind": "ac", "args": "dec 20 0.1 10meg"})
        self.assertEqual(ac["corners"]["supply_v"], {"vsup": [2.97, 3.3, 3.63]})
        self.assertEqual({m["name"] for m in ac["measurements"]}, {f"vdb_{t}" for t in fi.PSRR_TAGS})
        op = json.loads((self.tmp / "op" / "request.json").read_text())
        self.assertEqual(op["analysis"]["kind"], "dc")
        self.assertNotIn("supply_v", op["corners"])
        self.assertEqual(op["measurements"], [])  # values come from the returned waveform
        self.assertTrue(op["options"]["waveforms"])
        self.assertEqual(len(f.plan["requests"]), 2)

    def test_line_regulation_keeps_internal_sweep_and_nominal_only_outer_supply(self):
        self.fx("line-regulation")
        req = json.loads((self.tmp / "sweep" / "request.json").read_text())
        self.assertEqual(req["analysis"], {"kind": "dc", "args": "vsup 2.97 3.63 0.005"})
        self.assertEqual(req["corners"]["supply_v"], {"vsup": [3.3]})  # never the three rails

    def test_startup_one_request_per_supply_no_alter_of_pwl_source(self):
        f = self.fx("startup")
        self.assertEqual(sorted(r["supply_v"] for r in f.plan["requests"]), [2.97, 3.3, 3.63])
        for r in f.plan["requests"]:
            req = json.loads((self.tmp / r["name"] / "request.json").read_text())
            self.assertNotIn("supply_v", req["corners"])  # klt refuses it for a PWL source
            self.assertEqual(req["analysis"], {"kind": "tran", "args": "1u 3m"})
            body = (self.tmp / r["name"] / "body.spice").read_text()
            self.assertIn(f".param vdd_val={r['supply_v']!r}", body)
            self.assertIn(".param tramp=1u", body)

    def test_embedded_core_is_not_duplicated_by_the_canonical_dut(self):
        f = self.fx("startup")
        for deck in f.decks().values():
            self.assertEqual(deck.lower().count(".subckt bandgap_top"), 1)
            self.assertNotIn("begin inlined DUT", deck)
        self.assertTrue(f.plan["embedded_core"])
        self.assertEqual(f.plan["dut"]["sha256"], fc.sha256_file(DUT))
        for deck in self.fx("psrr-dc").decks().values():
            self.assertEqual(deck.lower().count(".subckt bandgap_top"), 1)
            self.assertIn("begin inlined DUT", deck)

    def test_unsupported_bench_is_refused(self):
        with self.assertRaises(ValueError):
            mk.build_plan("output-voltage-tc", fi.load_tb("psrr-dc"), design_include=DUT, dut=DUT, tb_netlist=DUT, dut_rel="x")

    def test_plan_matches_tb_and_corners(self):
        for bench in mk.BENCHES:
            f = self.fx(bench)
            self.assertEqual(fi.plan_problems(bench, f.tb, f.plan), [])
        f = self.fx("psrr-dc")
        f.plan["requests"][0]["expected_units"].pop()
        self.assertTrue(fi.plan_problems("psrr-dc", f.tb, f.plan))


# ---------------------------------------------------------------- PSRR


class Psrr(TmpCase):
    def test_success_sign_and_reference_not_gated(self):
        f = self.fx("psrr-dc")
        res = f.assess()
        self.assertEqual(res["overall"], "PASS", res["problems"] + [str(v) for v in res["invalid"].values()])
        row = res["rows"][res["grid"][0]]
        self.assertAlmostEqual(row["measures"]["psrr_1hz_db"], 80.0)  # PSRR = -vdb
        self.assertAlmostEqual(row["measures"]["f_dc_hz"], 1.0, places=6)
        self.assertAlmostEqual(row["measures"]["f_band_edge_hz"], 1000.0, places=3)
        self.assertEqual(set(row["spec"]), {"psrr_1hz_db", "psrr_1khz_db"})

    def test_reference_columns_never_change_the_verdict(self):
        def vals(r, p, s, t):
            if r["role"] == "ac":
                d = {f"vdb_{tag}": -80.0 for tag in fi.PSRR_TAGS}
                d["vdb_1mhz"] = -5.0  # 5 dB at 1 MHz: stretch goal, recorded not gated
                return d
            return {}
        self.assertEqual(self.fx("psrr-dc", vals=vals).assess()["overall"], "PASS")

    def test_gated_1khz_failure_is_fail(self):
        def vals(r, p, s, t):
            d = {f"vdb_{tag}": -80.0 for tag in fi.PSRR_TAGS}
            if r["role"] != "ac":
                return {}
            d["vdb_1khz"] = -59.0
            return d
        res = self.fx("psrr-dc", vals=vals).assess()
        self.assertEqual(res["overall"], "FAIL")
        self.assertEqual(len(res["spec_fail"]), 81)

    def test_operating_point_outside_window_is_invalid_not_pass(self):
        def vals(r, p, s, t):
            if r["role"] == "ac":
                return {f"vdb_{tag}": -80.0 for tag in fi.PSRR_TAGS}
            return {}
        def wave(r, p, s, t):
            return ac_wave() if r["role"] == "ac" else op_wave(0.2)  # degenerate state
        res = self.fx("psrr-dc", vals=vals, wave=wave).assess()
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertEqual(len(res["invalid"]), 81)

    def test_missing_op_companion_is_incomplete(self):
        f = self.fx("psrr-dc")
        del f.reports["op"]
        res = f.assess()
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertEqual(len(res["invalid"]), 81)

    def test_coarse_ac_grid_is_caught(self):
        def wave(r, p, s, t):
            if r["role"] != "ac":
                return None
            w = ac_wave()
            return {k: v[::2] for k, v in w.items()}  # 10 pts/dec: 1 Hz is still on grid, but the count is wrong
        res = self.fx("psrr-dc", wave=wave).assess()
        self.assertEqual(res["overall"], "INCOMPLETE")

    def test_off_grid_frequency_index_is_caught(self):
        def wave(r, p, s, t):
            if r["role"] != "ac":
                return None
            f = [0.1 * 10 ** (i / 20) * 1.5 for i in range(161)]
            return {"frequency": f, "v(vref)": [1e-4] * 161}
        res = self.fx("psrr-dc", wave=wave).assess()
        self.assertEqual(res["overall"], "INCOMPLETE")

    def _axis_wave(self, mutate):
        # Valid op companion for every non-ac role: the AC axis is the only defect.
        def wave(r, p, s, t):
            if r["role"] != "ac":
                return op_wave()
            w = ac_wave()
            w["frequency"] = mutate(list(w["frequency"]))
            return w
        return wave

    def _bad_axis(self, mutate):
        res = self.fx("psrr-dc", wave=self._axis_wave(mutate)).assess()
        self.assertEqual(res["overall"], "INCOMPLETE")
        reasons = list(map(str, res["invalid"].values()))
        self.assertTrue(reasons, res["problems"])
        for why in reasons:
            self.assertIn("ac frequency axis", why)
        self.assertEqual(len(res["invalid"]), 81)
        self.assertFalse(any("fails" in str(p) for p in res["problems"]))
        return res

    def test_full_valid_grid_still_passes(self):
        res = self.fx("psrr-dc").assess()
        self.assertEqual(res["overall"], "PASS")

    def test_float_jitter_on_valid_grid_still_passes(self):
        # ~1e-12 relative jitter (serialisation rounding) is far inside the tolerance.
        def m(f):
            return [x * (1 + (1e-12 if i % 2 else -1e-12)) for i, x in enumerate(f)]
        res = self.fx("psrr-dc", wave=self._axis_wave(m)).assess()
        self.assertEqual(res["overall"], "PASS", res["problems"] + list(map(str, res["invalid"].values())))

    def test_repro_two_distinct_frequencies(self):
        self._bad_axis(lambda f: [1.0] * 80 + [1000.0] * 81)

    def test_duplicated_points(self):
        def m(f):
            f[70] = f[69]
            return f
        self._bad_axis(m)

    def test_reordered_points(self):
        def m(f):
            f[70], f[71] = f[71], f[70]
            return f
        self._bad_axis(m)

    def test_endpoint_substitutions(self):
        def lo(f):
            f[0] = 0.05
            return f
        def hi(f):
            f[-1] = 2e7
            return f
        for name, m in (("lo", lo), ("hi", hi)):
            with self.subTest(endpoint=name):
                self._bad_axis(m)

    def test_interior_perturbation_keeps_count_and_spot_frequencies(self):
        def m(f):
            f[100] *= 1.01  # still increasing; f[20]=1 Hz and f[80]=1 kHz untouched
            return f
        self._bad_axis(m)

    def test_nonpositive_axis(self):
        def neg(f):
            f[5] = -1.0
            return f
        def zero(f):
            f[5] = 0.0
            return f
        for name, m in (("negative", neg), ("zero", zero)):
            with self.subTest(value=name):
                self._bad_axis(m)

    def test_nonfinite_axis_is_invalid(self):
        # Guarded upstream by column() (pre-dates the axis check): NaN never
        # reaches ac_axis_errors, so assert that guard's reason instead.
        def nan(f):
            f[5] = float("nan")
            return f
        res = self.fx("psrr-dc", wave=self._axis_wave(nan)).assess()
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertEqual(len(res["invalid"]), 81)
        for why in res["invalid"].values():
            self.assertIn("non-finite values in waveform column 'frequency'", str(why))

    def test_ac_card_scale_suffixes_are_parsed_like_tran_and_noise(self):
        # The ac card's f0 / f1 go through fc.spice_number, the parser _tran_stop
        # and the noise card already used: every SPICE scale suffix, not `meg`
        # alone (#597).
        def run(card, n):
            tb = dict(fi.load_tb("psrr-dc"))
            tb["analyses"] = [card] + [c for c in tb["analyses"] if not c.startswith("ac ")]
            f = [10 ** (i / 20) for i in range(n)]
            return fi.derive_psrr({f"vdb_{tag}": -80.0 for tag in fi.PSRR_TAGS}, {"frequency": f, "v(vref)": [1e-4] * n},
                                  {"vref_op_s0": 1.2}, 0, tb)
        for card in ("ac dec 20 1 100k", "ac dec 20 1 100000", "ac dec 20 1 0.1meg"):
            with self.subTest(card=card):
                m, errs = run(card, 101)  # 5 decades x 20 points + 1
                self.assertEqual(errs, [])
                self.assertEqual((m["f_dc_hz"], m["f_band_edge_hz"]), (1.0, 1000.0))
        # the parsed f1 drives the point-count check
        self.assertEqual(run("ac dec 20 1 100k", 100)[1], ["ac grid has 100 points, the bench's `ac` card implies 101"])
        # a suffix SPICE does not have is refused, never read as a bare mantissa
        self.assertEqual(run("ac dec 20 1 100mil", 101)[1], ["ac waveform unusable: unparseable SPICE number '100mil'"])


# ---------------------------------------------------------------- line regulation


class LineReg(TmpCase):
    def test_success_and_box_figure(self):
        res = self.fx("line-regulation").assess()
        self.assertEqual(res["overall"], "PASS", res["problems"] + list(map(str, res["invalid"].values())))
        m = res["rows"][res["grid"][0]]["measures"]
        self.assertAlmostEqual(m["linereg_mv_per_v"], 6.6e-6 * 1000 / 0.66, places=9)
        self.assertEqual(m["sweep_points"], 133.0)
        self.assertEqual(len(res["grid"]), 27)  # 9 process x 3 temperature, nominal supply only

    def test_box_not_endpoint_chord(self):
        def vals(r, p, s, t):
            return {"vref_min": 1.19, "vref_max": 1.2, "v_lo_check": 2.97, "v_hi_check": 3.63}
        def wave(r, p, s, t):
            w = dc_wave()
            w["v(vref)"] = [1.19 + 0.01 * (i == 60) for i in range(133)]
            return w
        res = self.fx("line-regulation", vals=vals, wave=wave).assess()
        m = res["rows"][res["grid"][0]]["measures"]
        self.assertAlmostEqual(m["linereg_mv_per_v"], 0.01 * 1000 / 0.66)
        self.assertEqual(res["overall"], "FAIL")  # > 1 mV/V although the endpoints are equal

    def test_coarsened_sweep_is_incomplete(self):
        res = self.fx("line-regulation", wave=lambda r, p, s, t: dc_wave(n=67)).assess()  # wrong count
        self.assertEqual(res["overall"], "INCOMPLETE")

    def test_malformed_waveform_row_invalidates_only_its_corner(self):
        f = self.fx("line-regulation")
        clean = f.assess()
        self.assertEqual(clean["overall"], "PASS")

        corner = f.corner("sweep")
        proc, supply, temp = fc.parse_klt_corner_id(corner["corner_id"])
        bad_key = fi.harness_key(proc, temp, supply)
        path = Path(corner["artifacts"]["waveform"])
        doc = json.loads(path.read_text())
        doc["points"][0] = None
        path.write_text(json.dumps(doc))

        res = f.assess()
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertEqual(set(res["invalid"]), {bad_key})
        for key, row in clean["rows"].items():
            if key != bad_key:
                self.assertEqual(res["rows"][key], row, key)

    def test_meas_vs_waveform_disagreement_is_incomplete(self):
        def vals(r, p, s, t):
            return {"vref_min": 1.2, "vref_max": 1.3, "v_lo_check": 2.97, "v_hi_check": 3.63}
        res = self.fx("line-regulation", vals=vals).assess()
        self.assertEqual(res["overall"], "INCOMPLETE")

    def test_small_disagreement_beyond_print_precision_is_incomplete(self):
        # 5e-5 V at 1.2 V is ~4e-5 relative: well past 6-digit rounding (<= 5e-6)
        w = dc_wave()
        hi, lo = max(w["v(vref)"]), min(w["v(vref)"])
        def vals(r, p, s, t):
            return {"vref_min": lo, "vref_max": hi + 5e-5, "v_lo_check": 2.97, "v_hi_check": 3.63}
        res = self.fx("line-regulation", vals=vals).assess()
        self.assertEqual(res["overall"], "INCOMPLETE")

    def test_meas_rounded_like_ngspice_prints_is_valid(self):
        # ngspice prints `.meas` lines with %e (7 significant digits); klt parses
        # that line, while the waveform keeps full rawfile precision.
        def wave(r, p, s, t):
            x = [2.97 + 0.005 * i for i in range(133)]
            return {"v-sweep": x, "v(vref)": [1.200342379 + 6.6e-6 * (v - 2.97) / 0.66 + 1.23456789e-10 * i
                                             for i, v in enumerate(x)], "v(vdd)": x}
        def vals(r, p, s, t):
            v = wave(r, p, s, t)["v(vref)"]
            return {"vref_min": float(f"{min(v):e}"), "vref_max": float(f"{max(v):e}"),
                    "v_lo_check": 2.97, "v_hi_check": 3.63}
        sample = wave(None, None, None, None)["v(vref)"]
        rounded = float(f"{max(sample):e}")
        self.assertNotEqual(rounded, max(sample))
        self.assertGreater(abs(rounded - max(sample)), 1e-9)  # the old 1e-9 tolerance would reject this
        res = self.fx("line-regulation", vals=vals, wave=wave).assess()
        self.assertEqual(res["overall"], "PASS", res["problems"] + list(map(str, res["invalid"].values())))
        m = res["rows"][res["grid"][0]]["measures"]
        # gated values come from the full-precision waveform, not the rounded .meas
        self.assertEqual(m["vref_max"], max(sample))
        self.assertEqual(m["vref_min"], min(sample))
        self.assertEqual(m["linereg_mv_per_v"], (max(sample) - min(sample)) * 1000.0 / 0.66)

    def test_meas_agrees_tolerance_is_print_precision(self):
        for x in (1.200348979, 1.200342379, 2.0726349036795e-3, 3.63, 0.0):
            self.assertTrue(fi.meas_agrees(float(f"{x:e}"), x))
            # ngspice 46 (batch fleet) prints 6 significant digits
            self.assertTrue(fi.meas_agrees(float(f"{x:.5e}"), x))
        self.assertFalse(fi.meas_agrees(1.20035, 1.20035 + 3e-5))

    def test_sweep_endpoint_sanity(self):
        def vals(r, p, s, t):
            return {"vref_min": 1.2, "vref_max": 1.2, "v_lo_check": 3.0, "v_hi_check": 3.63}
        res = self.fx("line-regulation", vals=vals, wave=lambda *a: {"x": [2.97 + 0.005 * i for i in range(133)], "v(vref)": [1.2] * 133}).assess()
        self.assertEqual(res["overall"], "INCOMPLETE")


# ---------------------------------------------------------------- startup


class Startup(TmpCase):
    def test_clean_success_matches_the_bench_convention(self):
        res = self.fx("startup").assess()
        self.assertEqual(res["overall"], "PASS", res["problems"] + list(map(str, res["invalid"].values())))
        m = res["rows"][res["grid"][0]]["measures"]
        self.assertGreater(m["startup_time_s"], 0)
        self.assertLess(m["startup_time_s"], 1e-3)
        self.assertAlmostEqual(m["iq_total_final_ua"], 30.0)
        self.assertEqual(len(res["grid"]), 81)

    def test_late_chattering_pushes_settle_later_than_first_crossing(self):
        w = tran_wave(3.3, "chatter")
        m, errs = fi.derive_startup(w, 3.3, fi.load_tb("startup"))
        self.assertEqual(errs, [])
        # first entry into the band (a first-crossing approximation) is early...
        vf = w["v(vref)"][-1]
        first = next(t for t, v in zip(w["time"], w["v(vref)"]) if abs(v - vf) <= 0.01 * vf)
        self.assertLess(first, 1e-3)
        # ...the backward scan lands after the late excursion
        self.assertGreater(m["t_settle_s"], 1.82e-3)
        self.assertGreater(m["startup_time_s"], 1e-3)
        res = self.fx("startup", wave=lambda r, p, s, t: tran_wave(r["supply_v"], "chatter")).assess()
        self.assertEqual(res["overall"], "FAIL")

    def test_negative_startup_time_is_legitimate(self):
        w = tran_wave(3.3, "negative")
        m, errs = fi.derive_startup(w, 3.3, fi.load_tb("startup"))
        self.assertEqual(errs, [])
        self.assertLess(m["startup_time_s"], 0)
        self.assertEqual(m["t_settle_s"], 0.0)
        res = self.fx("startup", wave=lambda r, p, s, t: tran_wave(r["supply_v"], "negative")).assess()
        self.assertEqual(res["overall"], "PASS")  # <= 1 ms: the best possible outcome, not an error

    def test_wrong_rail_is_invalid(self):
        # an `alter` on a PWL source being ignored would leave vdd at the nominal rail
        res = self.fx("startup", wave=lambda r, p, s, t: tran_wave(3.3)).assess()
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertTrue(any("rail" in why for why in res["invalid"].values()))

    def test_truncated_run_is_invalid(self):
        def wave(r, p, s, t):
            w = tran_wave(r["supply_v"])
            return {k: v[:500] for k, v in w.items()}
        self.assertEqual(self.fx("startup", wave=wave).assess()["overall"], "INCOMPLETE")

    def test_missing_waveform_never_becomes_a_pass(self):
        res = self.fx("startup", include_wave=False).assess()
        self.assertEqual(res["overall"], "INCOMPLETE")

    def test_sanity_windows_gate_validity(self):
        def wave(r, p, s, t):
            w = tran_wave(r["supply_v"])
            w["v(xtop.xx3.det)"] = [1.0] * len(w["time"])  # startup branch still conducting
            return w
        res = self.fx("startup", wave=wave).assess()
        self.assertEqual(res["overall"], "INCOMPLETE")


# ---------------------------------------------------------------- completeness (all benches)


def ingest_from_disk(f: Fixture) -> tuple[dict, dict]:
    """Assess a fixture's work dir the way ``fleet_ingest.main`` does: the fleet's
    reports written next to the requests, everything read back by ``fc.load_work``.
    -> ``(decks, result)``."""
    for name, rep in f.reports.items():
        (f.tmp / name / "report.json").write_text(json.dumps(rep))
    plan, reports, decks, requests = fc.load_work(f.tmp)
    res = fi.assess_bench(f.bench, f.tb, plan, reports, f.tmp, dut_sha=fc.sha256_file(DUT), decks=decks,
                          requests=requests)
    return decks, res


class Fails(TmpCase):
    BENCHES = mk.BENCHES

    def first_request(self, f):
        return f.plan["requests"][0]["name"]

    def test_missing_corner(self):
        for bench in self.BENCHES:
            with self.subTest(bench=bench):
                self.setUp()
                f = self.fx(bench)
                n = self.first_request(f)
                f.reports[n]["corners"].pop(3)
                res = f.assess()
                self.assertEqual(res["overall"], "INCOMPLETE")
                self.assertTrue(res["missing"])

    def test_backend_error(self):
        for bench in self.BENCHES:
            with self.subTest(bench=bench):
                self.setUp()
                f = self.fx(bench)
                n = self.first_request(f)
                c = f.corner(n, 2)
                c["status"], c["measurements"] = "error", []
                c["diagnostics"] = [{"code": "batch_job_failed", "message": "boom"}]
                res = f.assess()
                self.assertEqual(res["overall"], "INCOMPLETE")
                self.assertTrue(any("boom" in why for _, why in res["failed"]))

    def test_missing_status_is_failed_closed(self):
        for bench in self.BENCHES:
            with self.subTest(bench=bench):
                self.setUp()
                f = self.fx(bench)
                c = f.corner(self.first_request(f), 2)
                del c["status"]
                res = f.assess()
                self.assertEqual(res["overall"], "INCOMPLETE")
                self.assertTrue(any("unknown corner status" in why for _, why in res["failed"]))

    def test_unknown_or_untrusted_status_is_failed_closed(self):
        for st in ("weird", "pass_partial", "inconclusive", None, 1):
            for bench in self.BENCHES:
                with self.subTest(bench=bench):
                    self.setUp()
                    f = self.fx(bench)
                    f.corner(self.first_request(f), 2)["status"] = st
                    res = f.assess()
                    self.assertEqual(res["overall"], "INCOMPLETE", st)
                    self.assertEqual(len(res["failed"]), 1, st)

    def test_complete_values_with_error_diagnostic_is_not_pass(self):
        for sev in ("error", "ERROR", "fatal", None):
            for bench in self.BENCHES:
                with self.subTest(bench=bench):
                    self.setUp()
                    f = self.fx(bench)
                    c = f.corner(self.first_request(f), 2)
                    d = {"code": "simulation_failed", "message": "kaboom"}
                    if sev is not None:
                        d["severity"] = sev  # None: severity absent, treated as error
                    c["diagnostics"] = [d]
                    res = f.assess()
                    self.assertEqual(res["overall"], "INCOMPLETE", sev)
                    self.assertTrue(any("kaboom" in why for _, why in res["failed"]), sev)

    def test_warning_only_diagnostic_is_retained_not_fatal(self):
        for bench in self.BENCHES:
            with self.subTest(bench=bench):
                self.setUp()
                f = self.fx(bench)
                before = f.assess()["overall"]
                f.corner(self.first_request(f), 2)["diagnostics"] = [
                    {"severity": "warning", "code": "recovered_stepping", "message": "gmin stepping"}]
                res = f.assess()
                self.assertEqual(res["failed"], [])
                self.assertEqual(res["overall"], before)

    def test_legitimate_fail_status_is_graded_not_missing(self):
        for bench in self.BENCHES:
            with self.subTest(bench=bench):
                self.setUp()
                f = self.fx(bench)
                before = f.assess()["overall"]
                f.corner(self.first_request(f), 2)["status"] = "fail"
                res = f.assess()
                self.assertEqual(res["failed"], [])
                self.assertEqual(res["missing"], [])
                self.assertEqual(res["overall"], before)

    def test_duplicate_measurement_names_are_rejected(self):
        # ambiguity is rejected whichever value comes first, and when identical (#290)
        for first, second in ((None, 1.0), (1.0, None), (1e9, 1.0), (1.0, 1e9), (2.0, 2.0)):
            for bench in self.BENCHES:
                with self.subTest(bench=bench):
                    self.setUp()
                    f = self.fx(bench)
                    n = self.first_request(f)
                    ms = f.corner(n, 2)["measurements"]
                    if not ms:
                        continue  # waveform-derived bench: no scalar measurements to duplicate
                    name = ms[0]["name"]
                    ms[0:1] = [{"name": name, "value": first}, {"name": name, "value": second}]
                    res = f.assess()
                    self.assertEqual(res["overall"], "INCOMPLETE", (first, second))
                    self.assertEqual(len(res["failed"]), 1, (first, second))
                    self.assertIn("duplicate measurement", res["failed"][0][1])
                    self.assertIn(name, res["failed"][0][1])
                    # nothing graded is minted for the ambiguous unit: its log is an INVALID POINT
                    cdir = self.tmp / "logs"
                    fi.write_corner_logs(cdir, self.tmp, f.plan, res, "rec")
                    logs = [p.read_text() for p in sorted(cdir.glob("*.log"))]
                    bad = [t for t in logs if fi.INVALID_POINT_MARKER in t]
                    self.assertGreaterEqual(len(bad), 1)
                    self.assertEqual(len(bad), len(res["invalid"]))
                    self.assertTrue(all("derived by" not in t for t in bad))

    def test_uniquely_named_measurements_are_unaffected(self):
        for bench in self.BENCHES:
            with self.subTest(bench=bench):
                self.setUp()
                f = self.fx(bench)
                res = f.assess()
                self.assertFalse(any("duplicate measurement" in w for _, w in res["failed"]))

    def test_null_and_nonfinite_measurements(self):
        for bench in self.BENCHES:
            with self.subTest(bench=bench):
                self.setUp()
                f = self.fx(bench)
                n = self.first_request(f)
                ms = f.corner(n, 1)["measurements"]
                if not ms:  # startup has no .meas: nothing to null
                    continue
                ms[0]["value"] = None
                ms[1]["value"] = float("nan")
                res = f.assess()
                self.assertEqual(res["overall"], "INCOMPLETE")
                self.assertTrue(res["missing"] or res["failed"])

    def test_duplicate_and_unexpected_corners(self):
        for bench in self.BENCHES:
            with self.subTest(bench=bench):
                self.setUp()
                f = self.fx(bench)
                n = self.first_request(f)
                cs = f.reports[n]["corners"]
                cs.append(copy.deepcopy(cs[0]))
                extra = copy.deepcopy(cs[0])
                extra["corner_id"] = extra["corner_id"].replace(cs[0]["corner_id"].split("/")[0], "zz", 1)
                cs.append(extra)
                res = f.assess()
                self.assertEqual(res["overall"], "INCOMPLETE")
                self.assertGreaterEqual(len([p for p in res["problems"] if "duplicate" in p or "unexpected" in p]), 2)

    def test_mismatched_dut(self):
        for bench in self.BENCHES:
            with self.subTest(bench=bench):
                self.setUp()
                f = self.fx(bench)
                res = f.assess(dut_sha="0" * 64)
                self.assertEqual(res["overall"], "INCOMPLETE")
                self.assertTrue(any("DUT sha256" in p for p in res["problems"]))

    def test_edited_deck_or_testbench_after_generation(self):
        for bench in self.BENCHES:
            with self.subTest(bench=bench):
                self.setUp()
                f = self.fx(bench)
                n = self.first_request(f)
                decks = f.decks()
                decks[n] += "* tampered\n"
                self.assertTrue(any("deck sha256" in p for p in f.assess(decks=decks)["problems"]))
                self.assertTrue(any("testbench netlist" in p for p in f.assess(tb_sha="1" * 64)["problems"]))
                self.assertTrue(any("tb.json changed" in p for p in f.assess(manifest_sha="1" * 64)["problems"]))

    def test_frozen_request_bytes_verified(self):
        for bench in self.BENCHES:
            with self.subTest(bench=bench):
                self.setUp()
                f = self.fx(bench)
                n = self.first_request(f)
                base = f.assess()
                self.assertFalse([p for p in base["problems"] if "request" in p and "sha256" in p], base["problems"])
                rp = f.tmp / n / "request.json"
                orig = rp.read_text()
                doc = json.loads(orig)
                edits = {
                    "analysis": lambda d: d.__setitem__("analysis", {"kind": "dc", "args": ["vsup", "3.0", "3.6", "0.005"]}),
                    "options": lambda d: d.__setitem__("options", {"reltol": 1e-1}),
                    "model": lambda d: d.__setitem__("model_selection", "tampered"),
                }
                for what, edit in edits.items():
                    with self.subTest(edit=what):
                        d = copy.deepcopy(doc)
                        edit(d)
                        rp.write_text(json.dumps(d, indent=2) + "\n")
                        res = f.assess()
                        self.assertEqual(res["overall"], "INCOMPLETE")
                        self.assertTrue(any("request.json sha256 differs" in p for p in res["problems"]), res["problems"])
                rp.write_text(orig + " ")  # whitespace-only change is still a different frozen byte stream
                self.assertTrue(any("request.json sha256 differs" in p for p in f.assess()["problems"]))
                rp.write_text(orig)
                rp.unlink()
                res = f.assess()
                self.assertEqual(res["overall"], "INCOMPLETE")
                self.assertTrue(any("request.json missing" in p for p in res["problems"]), res["problems"])
                rp.write_text(orig)
                f.plan["requests"][[r["name"] for r in f.plan["requests"]].index(n)].pop("request_sha256")
                res = f.assess()
                self.assertEqual(res["overall"], "INCOMPLETE")
                self.assertTrue(any("no request_sha256" in p for p in res["problems"]), res["problems"])

    def test_missing_body_spice_is_a_problem_not_a_matching_deck(self):
        for bench in self.BENCHES:
            with self.subTest(bench=bench):
                self.setUp()
                f = self.fx(bench)
                gone = self.first_request(f)
                (f.tmp / gone / "body.spice").unlink()
                decks, res = ingest_from_disk(f)
                self.assertNotIn(gone, decks)  # load_work omits an absent file and keeps the rest
                self.assertEqual(res["overall"], "INCOMPLETE")
                missing = [p for p in res["problems"] if "body.spice missing" in p]
                self.assertEqual(missing, [f"request {gone!r}: body.spice missing, cannot verify it against the plan"],
                                 res["problems"])

    def test_empty_decks_from_load_work_verify_every_planned_request(self):
        for bench in self.BENCHES:
            with self.subTest(bench=bench):
                self.setUp()
                f = self.fx(bench)
                for r in f.plan["requests"]:
                    (f.tmp / r["name"] / "body.spice").unlink()
                decks, res = ingest_from_disk(f)
                self.assertEqual(decks, {})
                self.assertEqual(res["overall"], "INCOMPLETE")
                self.assertEqual([p for p in res["problems"] if "body.spice missing" in p],
                                 [f"request {r['name']!r}: body.spice missing, cannot verify it against the plan"
                                  for r in f.plan["requests"]], res["problems"])

    def test_decks_and_requests_are_verified_without_dut_manifest_or_tb_sha(self):
        for bench in self.BENCHES:
            with self.subTest(bench=bench):
                self.setUp()
                f = self.fx(bench)
                n = self.first_request(f)
                decks, reqs = f.decks(), f.requests()
                decks[n] += "* tampered\n"
                reqs[n] += " "
                res = fi.assess_bench(f.bench, f.tb, f.plan, f.reports, f.tmp, decks=decks, requests=reqs)
                self.assertEqual(res["overall"], "INCOMPLETE")
                self.assertTrue(any(repr(n) in p and "deck sha256 differs" in p for p in res["problems"]), res["problems"])
                self.assertTrue(any(repr(n) in p and "request.json sha256 differs" in p for p in res["problems"]),
                                res["problems"])
                # None still skips: a caller with no work dir gets no hash verdict at all
                self.assertEqual(fi.assess_bench(f.bench, f.tb, f.plan, f.reports, f.tmp)["problems"], [])

    def test_duplicate_subckt_definition_in_deck(self):
        for bench in self.BENCHES:
            with self.subTest(bench=bench):
                self.setUp()
                f = self.fx(bench)
                n = self.first_request(f)
                decks = f.decks()
                decks[n] += "\n.subckt bandgap_top a b c\n.ends\n"
                probs = f.assess(decks=decks)["problems"]
                self.assertTrue(any("defined 2 times" in p for p in probs), probs)

    def test_version_and_provenance_mismatch(self):
        for bench in self.BENCHES:
            with self.subTest(bench=bench):
                self.setUp()
                f = self.fx(bench)
                n = self.first_request(f)
                f.reports[n]["environment"]["remote"]["runner_compatibility"] = "mismatch"
                f.reports[n]["environment"]["remote"]["runner_klt_version"] = "0.6.0"
                res = f.assess()
                self.assertEqual(res["overall"], "INCOMPLETE")
                self.assertTrue(any("compatibility" in p for p in res["problems"]))

    def test_unsupported_analysis_never_yields_data(self):
        # a worker that dropped the waveform artifact (capability not delivered)
        for bench in self.BENCHES:
            if bench == "iq":
                continue  # `.meas` readings only: the iq request asks for no waveform
            with self.subTest(bench=bench):
                self.setUp()
                res = self.fx(bench, include_wave=False).assess()
                self.assertEqual(res["overall"], "INCOMPLETE")


class FixedBenchFails(TmpCase):
    """Fixed-bench failure fixtures that do not depend on Fails.BENCHES."""

    def test_nan_alone_is_rejected(self):
        f = self.fx("line-regulation")
        f.corner("sweep", 0)["measurements"][0]["value"] = float("inf")
        res = f.assess()
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertIn("non-finite", res["missing"][0][1])
        self.assertEqual(res["failed"], [])

    def test_nonfinite_waveform_value_is_rejected(self):
        def wave(r, p, s, t):
            w = tran_wave(r["supply_v"])
            w["v(vref)"][-1] = float("nan")
            return w
        # json.dumps writes NaN literal; reading it back must not produce a PASS
        res = self.fx("startup", wave=wave).assess()
        self.assertEqual(res["overall"], "INCOMPLETE")

    def test_unknown_runner_and_missing_remote(self):
        f = self.fx("line-regulation")
        r = f.reports["sweep"]["environment"]["remote"]
        r["runner_compatibility"], r["runner_klt_version"] = "unknown", None
        self.assertEqual(f.assess()["overall"], "INCOMPLETE")
        g = self.fx("line-regulation")
        del g.reports["sweep"]["environment"]["remote"]  # a local run is not fleet evidence
        self.assertTrue(any("not a fleet run" in p for p in g.assess()["problems"]))

    def test_submitting_version_differs_from_plan(self):
        f = self.fx("line-regulation")
        f.plan["submitting_klt_version"] = "0.5.0"
        self.assertTrue(any("differs" in p for p in f.assess()["problems"]))

    def test_missing_request_report(self):
        f = self.fx("startup")
        del f.reports[f.plan["requests"][0]["name"]]
        res = f.assess()
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertEqual(len(res["invalid"]), 27)


# ---------------------------------------------------------------- output-noise (#268)


def noise_tb(**changes) -> dict:
    tb = copy.deepcopy(fi.load_tb("output-noise"))
    for k, v in changes.items():
        tb[k] = v
    return tb


class NoiseRequests(TmpCase):
    """Phase A: the request/plan contract, derived from tb.json, PDK-free."""

    def test_three_requests_both_bands_and_operating_point(self):
        f = self.fx("output-noise")
        self.assertEqual([(r["name"], r["role"]) for r in f.plan["requests"]],
                         [("op", "op_point"), ("noise_1", "noise"), ("noise_2", "noise")])
        reqs = {r["name"]: json.loads((self.tmp / r["name"] / "request.json").read_text()) for r in f.plan["requests"]}
        self.assertEqual(reqs["op"]["analysis"], {"kind": "op", "args": ""})
        self.assertEqual(reqs["noise_1"]["analysis"], {"kind": "noise", "args": "v(vref) vsup dec 20 0.1 10"})
        self.assertEqual(reqs["noise_2"]["analysis"], {"kind": "noise", "args": "v(vref) vsup dec 20 0.1 100k"})
        for name, req in reqs.items():
            self.assertEqual(req["corners"]["supply_v"], {"vsup": [2.97, 3.3, 3.63]})  # vsup is DC + ac 1: alter-able
            self.assertEqual(req["corners"]["temperature_c"], [-40, 27, 125])
            self.assertEqual(req["options"]["ngspice_init"], ["unset sqrnoise"])  # #252: forced amplitude mode
            self.assertTrue(req["options"]["waveforms"])  # the unit metadata the ingestor checks
            self.assertTrue(all("expr" in m and "spice" not in m for m in req["measurements"]))  # no .meas noise type
        self.assertEqual(len(f.plan["requests"][0]["expected_units"]), 81)
        self.assertEqual(fi.plan_problems("output-noise", f.tb, f.plan), [])

    def test_frequency_endpoints_and_point_counts(self):
        nspec = self.fx("output-noise").plan["noise"]
        self.assertEqual(nspec["requests"]["noise_1"]["n_points"], 41)
        self.assertEqual(nspec["requests"]["noise_2"]["n_points"], 121)
        m = nspec["measures"]
        self.assertEqual((m["f_band_lo_hz"]["request"], m["f_band_lo_hz"]["expr"]), ("noise_1", "real(noise1.frequency[0])"))
        self.assertEqual((m["f_band_hi_hz"]["request"], m["f_band_hi_hz"]["expr"]), ("noise_1", "real(noise1.frequency[40])"))
        for name, idx in (("f_spot_1khz_hz", 80), ("f_spot_10khz_hz", 100), ("f_spot_100khz_hz", 120)):
            self.assertEqual((m[name]["request"], m[name]["expr"]), ("noise_2", f"real(noise1.frequency[{idx}])"))

    def test_plot_renumbering_and_scale_stripped_conversions_from_tb_json(self):
        m = self.fx("output-noise").plan["noise"]["measures"]
        # band total: harness noise2 -> request noise_1's own noise2; tb.json scale only, no sqrt (#252)
        self.assertEqual(m["onoise_int_0p1_10hz_uvrms"], {
            "request": "noise_1", "expr": "noise2.onoise_total", "manifest_expr": "noise2.onoise_total * 1e6",
            "kind": "total", "vector": "onoise_total", "scale": 1e6, "si_unit": "V", "unit": "uVrms"})
        # spot density: harness noise3 is the second card's spectrum -> its own request's noise1
        self.assertEqual((m["onoise_1khz_nv_rthz"]["request"], m["onoise_1khz_nv_rthz"]["expr"],
                          m["onoise_1khz_nv_rthz"]["scale"], m["onoise_1khz_nv_rthz"]["si_unit"]),
                         ("noise_2", "noise1.onoise_spectrum[80]", 1e9, "V/sqrt(Hz)"))
        self.assertEqual((m["vref_op"]["request"], m["vref_op"]["expr"]), ("op", "op1.v(vref)"))
        for name, s in m.items():
            self.assertNotIn("sqrt", s["expr"])
            self.assertEqual(s["manifest_expr"], fi.load_tb("output-noise")["measure"][name])

    def test_noise_requests_carry_mode_and_point_count_probes(self):
        self.fx("output-noise")
        for name in ("noise_1", "noise_2"):
            meas = {x["name"]: x for x in json.loads((self.tmp / name / "request.json").read_text())["measurements"]}
            self.assertEqual(meas["sqrnoise_set"]["expr"], "$?sqrnoise")
            self.assertEqual(meas["n_points"]["expr"], "length(noise1.frequency)")
        op = json.loads((self.tmp / "op" / "request.json").read_text())["measurements"]
        self.assertEqual(op, [{"name": "raw_vref_op", "expr": "op1.v(vref)", "unit": "V"}])

    def test_deterministic_serialization_and_identities(self):
        f = self.fx("output-noise")
        plan2, files2 = mk.build_plan("output-noise", f.tb, design_include=self.tmp / "design.ngspice", dut=DUT,
                                      tb_netlist=SIM / "output-noise" / "testbench" / f.tb["netlist"],
                                      dut_rel="sim/dut/bandgap_top.spice", submitting_klt_version="0.7.0+gtest")
        self.assertEqual(files2, f.files)
        self.assertEqual(f.plan["dut"], {"path": "sim/dut/bandgap_top.spice", "sha256": fc.sha256_file(DUT),
                                         "provenance_class": "schematic"})
        self.assertEqual(f.plan["manifest_sha256"], fc.sha256_file(SIM / "output-noise" / "testbench" / "tb.json"))
        self.assertEqual(f.plan["tb_netlist_sha256"], fc.sha256_file(SIM / "output-noise" / "testbench" / f.tb["netlist"]))
        for r in f.plan["requests"]:
            self.assertEqual(r["deck_sha256"], fc.sha256_bytes(f.files[f"{r['name']}/body.spice"].encode()))
            self.assertEqual(r["request_sha256"], fc.sha256_bytes(f.files[f"{r['name']}/request.json"].encode()))
            self.assertIn("begin inlined DUT", f.files[f"{r['name']}/body.spice"])
        self.assertIn("never a spec pass", f.plan["scope"])

    def test_supplied_extracted_dut(self):
        dut = self.tmp / "layout" / "extracted.spice"
        dut.parent.mkdir()
        dut.write_text(DUT.read_text())
        f = self.fx("output-noise", dut=dut, dut_rel="layout/extracted.spice")
        self.assertEqual(f.plan["dut"]["provenance_class"], "extracted")
        self.assertEqual(f.assess()["overall"], fi.MEASURED)
        dut.write_text(".include other.spice\n" + DUT.read_text())  # the fleet stages only the deck
        with self.assertRaises(ValueError):
            self.fx("output-noise", dut=dut, dut_rel="layout/extracted.spice")

    def test_off_contract_manifests_are_refused(self):
        base = fi.load_tb("output-noise")
        bad = {
            "double square root (pre-#252)": {"measure": {**base["measure"],
                                              "onoise_int_0p1_10hz_uvrms": "sqrt(noise2.onoise_total) * 1e6"}},
            "scale disagrees with the name": {"measure": {**base["measure"], "onoise_1khz_nv_rthz": "noise3.onoise_spectrum[80] * 1e6"}},
            "squared vector": {"measure": {**base["measure"], "vref_op": "noise2.onoise_total"}},
            "index past the sweep": {"measure": {**base["measure"], "f_band_hi_hz": "real(noise1.frequency[41])"}},
            "plot not produced": {"measure": {**base["measure"], "f_spot_1khz_hz": "real(noise5.frequency[80])"}},
            "sqrnoise not forced": {"analyses": base["analyses"][1:]},
            "squared mode": {"analyses": ["set sqrnoise"] + base["analyses"][1:]},
            "unmapped analysis": {"analyses": base["analyses"] + ["ac dec 20 0.1 10"]},
            "off-grid band edge": {"analyses": base["analyses"][:2] + ["noise v(vref) vsup dec 20 0.1 15"] + base["analyses"][3:]},
            "threshold-shaped check": {"checks": {**base["checks"], "onoise_int_0p1_10hz_uvrms": {"max_spread_pct": 1}}},
        }
        for why, change in bad.items():
            with self.subTest(why=why), self.assertRaises(ValueError):
                mk.noise_spec(noise_tb(**change))

    def test_plan_drift_from_tb_json_is_a_problem(self):
        f = self.fx("output-noise")
        f.plan["noise"]["measures"]["onoise_int_0p1_10hz_uvrms"]["scale"] = 1e3
        self.assertTrue(any("noise contract" in p for p in fi.plan_problems("output-noise", f.tb, f.plan)))
        g = self.fx("output-noise")
        g.plan["requests"] = g.plan["requests"][:2]  # a band dropped from the plan
        self.assertTrue(fi.plan_problems("output-noise", g.tb, g.plan))

    def test_existing_benches_keep_their_contract(self):
        self.assertEqual(mk.BENCHES, ("psrr-dc", "line-regulation", "startup", "iq"))
        self.assertEqual(fi.BENCHES, mk.BENCHES)
        self.assertNotIn("output-noise", mk.BENCHES)
        self.assertIn("output-noise", mk.SUPPORTED)


class NoiseIngest(TmpCase):
    """Phase B: conversion-aware, unit-checked ingestion (#252 contract)."""

    def test_complete_run_is_measured_never_pass(self):
        f = self.fx("output-noise")
        res = f.assess()
        self.assertEqual(res["overall"], fi.MEASURED, res["problems"] + list(map(str, res["invalid"].values())))
        self.assertNotIn(res["overall"], ("PASS", "FAIL"))
        self.assertEqual(len(res["grid"]), 81)
        self.assertEqual(res["spec_fail"], [])
        row = res["rows"][res["grid"][0]]
        self.assertEqual(row["spec"], {})  # no ratified threshold: nothing is graded as spec
        self.assertTrue(all(row["sanity"].values()))

    def test_each_waveform_file_is_read_once(self):
        """#545: the request loop read every output-noise waveform twice -- the
        column reader whose value the noise/op_point branches discard, then the
        document reader they actually use. One read per artifact must carry the
        same clean assessment."""
        f = self.fx("output-noise")
        wave_paths = {Path(c["artifacts"]["waveform"]).resolve()
                      for rep in f.reports.values() for c in rep["corners"]}
        self.assertEqual(len(wave_paths), 243)  # 81 corners x 3 requests
        reads = {}
        real = Path.read_text

        def counting(self, *args, **kwargs):
            reads[self.resolve()] = reads.get(self.resolve(), 0) + 1
            return real(self, *args, **kwargs)

        with mock.patch.object(Path, "read_text", counting):
            res = f.assess()
        self.assertEqual({p: reads.get(p, 0) for p in sorted(wave_paths)}, {p: 1 for p in sorted(wave_paths)})
        self.assertEqual(res["overall"], fi.MEASURED)
        self.assertEqual(res["invalid"], {})
        self.assertEqual(res["problems"], [])

    def test_corrected_conversions_scale_only(self):
        # Known-resistor values from the #252 unit probe: amplitude mode, so
        # uVrms = V * 1e6 and nV/sqrt(Hz) = V/sqrt(Hz) * 1e9 -- no square root.
        def raw(r, i, out):
            if "raw_onoise_1khz_nv_rthz" in out:
                out["raw_onoise_1khz_nv_rthz"] = printed(PROBE_DENSITY_V_RTHZ)
            if "raw_onoise_int_0p1_10hz_uvrms" in out:
                out["raw_onoise_int_0p1_10hz_uvrms"] = printed(PROBE_TOTAL_V * (1 + 0.01 * i))
            return out

        def docs(r, i, doc):
            if r["name"] == "noise_1":
                doc["points"] = [[PROBE_TOTAL_V * (1 + 0.01 * i), 0.0]]
            return doc
        res = self.fx("output-noise", raw=raw, docs=docs).assess()
        self.assertEqual(res["overall"], fi.MEASURED, res["problems"] + list(map(str, res["invalid"].values())))
        m = res["rows"][res["grid"][0]]["measures"]
        self.assertEqual(m["onoise_int_0p1_10hz_uvrms"], PROBE_TOTAL_V * 1e6)  # full precision from the waveform
        self.assertAlmostEqual(m["onoise_int_0p1_10hz_uvrms"], 0.028644637779, places=12)
        self.assertAlmostEqual(m["onoise_1khz_nv_rthz"], 9.103864, places=6)
        self.assertNotAlmostEqual(m["onoise_int_0p1_10hz_uvrms"], math.sqrt(PROBE_TOTAL_V) * 1e6, places=3)

    def test_frequency_endpoints_and_operating_point(self):
        res = self.fx("output-noise").assess()
        m = res["rows"][res["grid"][0]]["measures"]
        self.assertAlmostEqual(m["f_band_lo_hz"], 0.1)
        self.assertAlmostEqual(m["f_band_hi_hz"], 10.0, places=5)
        self.assertAlmostEqual(m["f_spot_1khz_hz"], 1e3, places=2)
        self.assertAlmostEqual(m["f_spot_100khz_hz"], 1e5, places=0)
        self.assertEqual(m["vref_op"], 1.2019834567)  # full precision from the op waveform

    def test_band_edge_off_index_is_invalid(self):
        def raw(r, i, out):
            if "raw_f_band_hi_hz" in out:
                out["raw_f_band_hi_hz"] = 9.0
            return out
        res = self.fx("output-noise", raw=raw).assess()
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertEqual(len(res["invalid"]), 81)
        self.assertTrue(all("f_band_hi_hz" in why for why in res["invalid"].values()))

    def test_operating_point_outside_window_is_invalid(self):
        res = self.fx("output-noise", docs=lambda r, i, d: (
            {**d, "points": [[3.3, 0.2]]} if r["name"] == "op" else d),
            raw=lambda r, i, out: {**out, "raw_vref_op": 0.2} if "raw_vref_op" in out else out).assess()
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertTrue(all("vref_op" in why for why in res["invalid"].values()))

    def test_squared_mode_is_rejected(self):
        res = self.fx("output-noise", raw=lambda r, i, out: {**out, "sqrnoise_set": 1.0} if "sqrnoise_set" in out else out).assess()
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertTrue(all("sqrnoise" in why for why in res["invalid"].values()))

        def docs(r, i, d):
            if r["role"] != "noise":
                return d
            return {**d, "plotname": "Integrated Noise - V^2 or A^2",
                    "variables": [{"index": 0, "name": "onoise_total", "type": "voltage^2"},
                                  {"index": 1, "name": "inoise_total", "type": "voltage^2"}]}
        res = self.fx("output-noise", docs=docs).assess()
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertTrue(all("voltage^2" in why for why in res["invalid"].values()))

    def test_unit_mismatch_is_rejected(self):
        def units(r, i, u):
            if "raw_onoise_1khz_nv_rthz" in u:
                u["raw_onoise_1khz_nv_rthz"] = "V^2/Hz"
            return u
        res = self.fx("output-noise", units=units).assess()
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertTrue(all("V^2/Hz" in why for why in res["invalid"].values()))
        res = self.fx("output-noise", units=lambda r, i, u: {}).assess()  # a report with no unit metadata at all
        self.assertEqual(res["overall"], "INCOMPLETE")

    def test_wrong_point_count_is_rejected(self):
        res = self.fx("output-noise", raw=lambda r, i, out: {**out, "n_points": 21.0} if "n_points" in out else out).assess()
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertTrue(all("points" in why for why in res["invalid"].values()))

    def test_printed_total_disagreeing_with_waveform_is_rejected(self):
        res = self.fx("output-noise", raw=lambda r, i, out: (
            {**out, "raw_onoise_int_0p1_10hz_uvrms": out["raw_onoise_int_0p1_10hz_uvrms"] * 1.001}
            if "raw_onoise_int_0p1_10hz_uvrms" in out else out)).assess()
        self.assertEqual(res["overall"], "INCOMPLETE")

    def test_missing_artifacts_and_companion(self):
        res = self.fx("output-noise", docs=lambda r, i, d: None if r["name"] == "noise_2" else d).assess()
        self.assertEqual(res["overall"], "INCOMPLETE")  # spot request without unit metadata
        self.assertEqual(len(res["invalid"]), 81)
        f = self.fx("output-noise")
        del f.reports["op"]
        res = f.assess()
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertTrue(all("op" in why for why in res["invalid"].values()))
        g = self.fx("output-noise")
        g.reports["noise_1"]["corners"].pop(0)  # one band corner never came back
        res = g.assess()
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertEqual(len(res["invalid"]), 1)

    def test_flat_grid_fails_the_spread_floor(self):
        f = self.fx("output-noise", docs=lambda r, i, d: (
            {**d, "points": [[PROBE_TOTAL_V * 600, 0.0]]} if r["name"] == "noise_1" else d),
            raw=lambda r, i, out: ({**out, "raw_onoise_int_0p1_10hz_uvrms": printed(PROBE_TOTAL_V * 600)}
                                   if "raw_onoise_int_0p1_10hz_uvrms" in out else out))
        res = f.assess()
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertEqual(res["invalid"], {})
        self.assertTrue(any("spread" in p for p in res["problems"]))

    def test_single_valid_corner_skips_the_spread_floor(self):
        """harness.report skips a min_spread_pct floor at n == 1; the ingest
        floor carries the same guard so the two cannot drift. The spread stays
        on `spreads` (informational); only the below-floor problem is waived."""
        def raw(r, i, out):
            if "raw_vref_op" in out and i != 40:
                out["raw_vref_op"] = 0.2
            return out

        def docs(r, i, doc):
            if r["name"] == "op" and i != 40:
                doc["points"] = [[3.3, 0.2]]
            return doc
        res = self.fx("output-noise", raw=raw, docs=docs).assess()
        self.assertEqual(len(res["invalid"]), 80)
        self.assertEqual(res["spreads"]["onoise_int_0p1_10hz_uvrms"][0], 0.0)
        self.assertFalse(any("spread" in p for p in res["problems"]))

    # ---- #492: the fleet render reports the spread-floor waiver, not silently

    def single_corner_fixture(self):
        """The #491 shape: 80 invalid op corners, exactly 1 valid (n == 1)."""
        def raw(r, i, out):
            if "raw_vref_op" in out and i != 40:
                out["raw_vref_op"] = 0.2
            return out

        def docs(r, i, doc):
            if r["name"] == "op" and i != 40:
                doc["points"] = [[3.3, 0.2]]
            return doc
        return self.fx("output-noise", raw=raw, docs=docs)

    def spread_lines(self, text):
        return [l for l in text.splitlines() if "Grid spread of" in l]

    def test_single_corner_render_states_the_floor_waiver(self):
        f = self.single_corner_fixture()
        res = f.assess()
        self.assertEqual(len(res["invalid"]), 80)
        got, lim, skipped = res["spreads"]["onoise_int_0p1_10hz_uvrms"]
        self.assertEqual((got, lim), (0.0, 5.0))  # spreads[..] keeps (spread, floor) up front
        self.assertEqual(skipped, fi.SPREAD_FLOOR_SKIP_REASON)
        (line,) = self.spread_lines(f.record(res))
        self.assertIn("**Floor not evaluated** (floor 5 %)", line)
        self.assertIn(fi.SPREAD_FLOOR_SKIP_REASON, line)
        self.assertNotIn("% (floor", line)  # no figure presented as if the floor had been evaluated

    def test_multi_corner_render_is_unchanged(self):
        # >= 2 valid corners: the rendered line and the below-floor problem keep
        # #491's exact wording; no waiver annotation anywhere in the record.
        def flat(r, i, d):
            return {**d, "points": [[PROBE_TOTAL_V * 600, 0.0]]} if r["name"] == "noise_1" else d
        f = self.fx("output-noise", docs=flat,
                    raw=lambda r, i, out: ({**out, "raw_onoise_int_0p1_10hz_uvrms": printed(PROBE_TOTAL_V * 600)}
                                           if "raw_onoise_int_0p1_10hz_uvrms" in out else out))
        res = f.assess()
        self.assertEqual(res["spreads"]["onoise_int_0p1_10hz_uvrms"], (0.0, 5.0, None))
        text = f.record(res)
        (line,) = self.spread_lines(text)
        self.assertEqual(line, "  - Grid spread of `onoise_int_0p1_10hz_uvrms` over valid corners: 0 % (floor 5 %).")
        self.assertNotIn("Floor not evaluated", text)
        self.assertTrue(any(p.startswith("onoise_int_0p1_10hz_uvrms: spread over the valid corners is 0 %, "
                                         "below the 5 % floor") for p in res["problems"]))

    def test_single_zero_sample_waives_without_a_figure(self):
        # spread_pct([0.0]) is None (zero mean): the waived line must not show a
        # "-" figure next to the waiver claim.
        def raw(r, i, out):
            if "raw_vref_op" in out and i != 40:
                out["raw_vref_op"] = 0.2
            elif i == 40 and "raw_onoise_int_0p1_10hz_uvrms" in out:
                out["raw_onoise_int_0p1_10hz_uvrms"] = 0.0
            return out

        def docs(r, i, doc):
            if r["name"] == "op" and i != 40:
                doc["points"] = [[3.3, 0.2]]
            elif r["name"] == "noise_1" and i == 40:
                doc["points"] = [[0.0, 0.0]]
            return doc
        f = self.fx("output-noise", raw=raw, docs=docs)
        res = f.assess()
        self.assertEqual(len(res["invalid"]), 80)
        self.assertEqual(res["spreads"]["onoise_int_0p1_10hz_uvrms"],
                         (None, 5.0, fi.SPREAD_FLOOR_SKIP_REASON))
        (line,) = self.spread_lines(f.record(res))
        self.assertIn(fi.SPREAD_FLOOR_SKIP_REASON, line)
        self.assertNotIn("- %", line)

    def test_waiver_is_per_measurement_not_per_bench(self):
        # A second min_spread_pct floor on the same bench: each spreads entry
        # carries its own skip reason and its own floor in the render. (Valid
        # sets coincide across checks by construction -- a corner missing a
        # check measurement is invalid -- so both are n == 1 here; what is
        # asserted is that the annotation lives per entry, never bench-wide.)
        f = self.single_corner_fixture()
        f.tb["checks"]["onoise_1khz_nv_rthz"] = {"min_spread_pct": 20.0}  # a second floor, same n == 1 grid
        res = f.assess()
        self.assertEqual(set(res["spreads"]), {"onoise_int_0p1_10hz_uvrms", "onoise_1khz_nv_rthz"})
        self.assertEqual([e[2] for e in res["spreads"].values()], [fi.SPREAD_FLOOR_SKIP_REASON] * 2)
        lines = self.spread_lines(f.record(res))
        self.assertEqual(len(lines), 2)
        self.assertTrue(all("Floor not evaluated" in l and fi.SPREAD_FLOOR_SKIP_REASON in l for l in lines))
        self.assertIn("(floor 5 %)", lines[0])
        self.assertIn("(floor 20 %)", lines[1])

    def test_waiver_wording_is_pinned_to_the_harness_skip(self):
        # One wording for both paths (#492): report.inapplicable_checks is the
        # harness source of the reason string; if either site drifts, this fails.
        skipped = hreport.inapplicable_checks({"m": {"min_spread_pct": 5.0}}, {"m": {"n": 1}})
        self.assertEqual([s["reason"] for s in skipped], [fi.SPREAD_FLOOR_SKIP_REASON])

    def test_worker_identity_mismatch(self):
        f = self.fx("output-noise")
        f.reports["noise_2"]["environment"]["remote"]["runner_compatibility"] = "mismatch"
        f.reports["noise_2"]["environment"]["remote"]["runner_klt_version"] = "0.5.0"  # predates measurements[].expr
        res = f.assess()
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertTrue(any("compatibility" in p for p in res["problems"]))

    def test_record_says_measured_and_writes_suite_logs(self):
        f = self.fx("output-noise")
        res = f.assess()
        exp = self.tmp / "exp" / "output-noise"
        rec = fi.write_evidence(exp, self.tmp, "output-noise", f.tb, f.plan, res, f.reports,
                                dut_label="sim/dut/bandgap_top.spice", issue=268, git=GIT)
        text = rec.read_text()
        self.assertIn("Overall: MEASURED", text)
        self.assertNotIn("Overall: PASS", text)
        self.assertNotIn("| PASS |", text)
        self.assertIn("noise2.onoise_total * 1e6", text)  # the conversion is tb.json's, stated
        self.assertIn("unset sqrnoise", text)
        (cdir,) = list((exp / "corners").iterdir())
        samples = analysis.read_corner_logs(cdir)
        self.assertEqual(len(samples), 81)
        self.assertIn("onoise_int_0p1_10hz_uvrms", next(iter(samples.values())))
        # evidence_lint: one flat snapshot per record; per-request decks live in corners/<record>/
        self.assertEqual(len(list((exp / "netlist-snapshots").glob("*.spice"))), 1)
        self.assertEqual(len(list(cdir.glob("deck-*.spice"))), 3)
        self.assertEqual([p for p in cdir.iterdir() if p.is_dir()], [])


class NoiseFails(Fails):
    """The shared completeness / provenance fixtures, run on output-noise."""
    BENCHES = (mk.NOISE_BENCH,)

    def first_request(self, f):
        return "noise_1"


# ---------------------------------------------------------------- suite integration


def bench_run_from(slug, cdir: Path) -> BenchRun:
    lines = spec.by_slug()[slug]
    expected = expected_corner_ids(slug)
    run = BenchRun(slug=slug, lines=lines, expected_corners=expected)
    run.status = "ok"
    run.logs_dir = cdir
    run.samples = analysis.read_corner_logs(cdir)
    run.outcomes = [analysis.evaluate_line(line, run.samples, expected) for line in lines]
    return run


class SuiteIntegration(TmpCase):
    def ingest(self, bench, fx):
        res = fx.assess()
        exp = self.tmp / "exp" / bench
        rec = fi.write_evidence(exp, self.tmp, bench, fx.tb, fx.plan, res, fx.reports, dut_label="sim/dut/bandgap_top.spice",
                                issue=237, git=GIT)
        return res, exp, rec

    def test_expected_corner_ids_equal_the_log_names(self):
        for bench in mk.BENCHES:
            fx = self.fx(bench)
            self.assertEqual([fi.corner_id(k) for k in fi.expected_grid(fx.tb)], expected_corner_ids(bench))

    def test_record_tail_is_the_shared_footer_and_the_helpers_have_one_home(self):
        """#586: the INCOMPLETE breakdown and the links tail / Environment /
        append-only footer are rendered by `fleet_common`, and the per-request
        key helpers live there too -- `fleet_ingest` keeps no private copy for
        `load_ingest` to reach into."""
        fx = self.fx("psrr-dc")
        fx.reports["ac"]["corners"].pop(0)
        fx.reports["op"]["corners"][1]["status"] = "error"
        fx.reports["op"]["environment"].pop("remote")
        res = fx.assess()
        self.assertEqual(res["overall"], "INCOMPLETE")
        text = fx.record(res, dut_label="x")
        self.assertIn("\n".join(fc.incomplete_lines(res, fi.corner_id)), text)
        tail = fc.record_footer_lines(fx.reports, fx.plan, datetime(2026, 11, 15, 12, 0, 0), 492, None, None,
                                      writer="sim/tools/fleet_ingest.py")
        lines = text.split("\n")
        adapter = lines.index("  - Request adapter: `sim/tools/mk_klt_fleet_request.py`; ingestion: `sim/tools/fleet_ingest.py`")
        self.assertEqual(lines[adapter + 1:], tail)  # the shared footer is the record's tail, verbatim
        self.assertIn("  - Fleet execution `op`: NOT RECORDED in the report (`environment.remote` absent)", text)
        for private in ("_unit_key", "_expected_keys"):
            self.assertFalse(hasattr(fi, private), private)

    def test_ingested_pass_is_read_by_the_suite_as_pass(self):
        for bench in ("psrr-dc", "line-regulation"):
            with self.subTest(bench=bench):
                self.setUp()
                fx = self.fx(bench)
                res, exp, rec = self.ingest(bench, fx)
                self.assertEqual(res["overall"], "PASS")
                (cdir,) = list((exp / "corners").iterdir())
                run = bench_run_from(bench, cdir)
                self.assertEqual([o.status for o in run.outcomes], ["PASS"] * len(run.outcomes))
                done = completeness.assess([run], None, [bench], smoke=True)
                self.assertEqual(done.missing, [])
                self.assertEqual(done.failures, [])
                self.assertEqual(done.n_gated, done.n_pass)
                self.assertIn("Overall: PASS", rec.read_text())

    def test_ingested_incomplete_is_no_data_never_pass(self):
        for bench in ("psrr-dc", "line-regulation"):
            with self.subTest(bench=bench):
                self.setUp()
                fx = self.fx(bench)
                fx.reports[fx.plan["requests"][0]["name"]]["corners"].pop(5)  # one corner never came back
                res, exp, rec = self.ingest(bench, fx)
                self.assertEqual(res["overall"], "INCOMPLETE")
                (cdir,) = list((exp / "corners").iterdir())
                run = bench_run_from(bench, cdir)
                self.assertTrue(all(o.status == "NO DATA" for o in run.outcomes))
                done = completeness.assess([run], None, [bench], smoke=True)
                self.assertTrue(done.blocked)
                self.assertNotEqual(done.exit_code, 0)
                self.assertIn("INCOMPLETE", rec.read_text())

    def test_ingested_spec_fail_is_fail_in_the_suite(self):
        fx = self.fx("line-regulation", vals=lambda r, p, s, t: {
            "vref_min": 1.19, "vref_max": 1.2, "v_lo_check": 2.97, "v_hi_check": 3.63},
            wave=lambda *a: {"x": [2.97 + 0.005 * i for i in range(133)], "v(vref)": [1.19] * 66 + [1.2] * 67})
        res, exp, _ = self.ingest("line-regulation", fx)
        self.assertEqual(res["overall"], "FAIL")  # 10 mV over 0.66 V = 15 mV/V > 1
        (cdir,) = list((exp / "corners").iterdir())
        run = bench_run_from("line-regulation", cdir)
        self.assertEqual(next(o for o in run.outcomes if o.line.key == "line-regulation").status, "FAIL")
        done = completeness.assess([run], None, ["line-regulation"], smoke=True)
        self.assertTrue(done.failures)
        self.assertEqual(done.exit_code, completeness.EXIT_SPEC_FAIL)

    def test_invalid_sanity_corner_is_no_data_in_suite(self):
        fx = self.fx("psrr-dc", vals=lambda r, p, s, t: (
            {f"vdb_{tag}": -80.0 for tag in fi.PSRR_TAGS} if r["role"] == "ac" else {}),
            wave=lambda r, p, s, t: ac_wave() if r["role"] == "ac" else op_wave(0.1))
        res, exp, _ = self.ingest("psrr-dc", fx)
        (cdir,) = list((exp / "corners").iterdir())
        run = bench_run_from("psrr-dc", cdir)
        self.assertTrue(all(o.status == "NO DATA" for o in run.outcomes))
        self.assertTrue(all(not v for v in run.samples.values()))  # INVALID POINT: no numbers reach a verdict

    def test_startup_logs_are_written_and_record_has_both_identities(self):
        fx = self.fx("startup")
        res, exp, rec = self.ingest("startup", fx)
        text = rec.read_text()
        self.assertIn(fc.sha256_file(DUT), text)  # canonical DUT identity
        for r in fx.plan["requests"]:
            self.assertIn(r["deck_sha256"], text)  # frozen embedded deck identity
        self.assertIn("Embedded-core convention", text)
        (cdir,) = list((exp / "corners").iterdir())
        samples = analysis.read_corner_logs(cdir)
        self.assertEqual(len(samples), 81)
        self.assertIn("startup_time_s", next(iter(samples.values())))
        self.assertTrue((cdir / "plan.json").exists())
        self.assertEqual(len(list((exp / "netlist-snapshots").glob("*.spice"))), 1)
        self.assertTrue(any(cdir.glob("deck-vdd_*.spice")))
        self.assertEqual([p for p in cdir.iterdir() if p.is_dir()], [])  # corners/<record>/ is flat

    def test_append_only_second_ingest_mints_a_new_record(self):
        fx = self.fx("line-regulation")
        _, exp, r1 = self.ingest("line-regulation", fx)
        res = fx.assess()
        r2 = fi.write_evidence(exp, self.tmp, "line-regulation", fx.tb, fx.plan, res, fx.reports,
                               dut_label="x", issue=237, git=GIT)
        self.assertNotEqual(r1, r2)
        from harness import report as hreport
        with self.assertRaises(RuntimeError):
            hreport.device_write_record(exp / "records", r1.stem, "overwrite")

    def test_occupied_snapshot_refuses_with_record_exists(self):
        """An occupied ``netlist-snapshots/<record>.spice`` aborts the ingest.

        ``allocate_record_id`` normally skips an occupied id (it checks the
        snapshot path via ``_record_id_occupied``), so reaching this path takes
        a stubbed allocator -- it is the shared writer's last-line refusal, not
        a state a healthy run produces. It must still raise rather than
        overwrite: ``sim/`` is append-only.
        """
        from unittest import mock

        from harness import report as hreport

        fx = self.fx("line-regulation")
        res = fx.assess()
        exp = self.tmp / "exp" / "line-regulation"
        rec_id = "20260801-120000-abc1234"
        snap = exp / "netlist-snapshots" / f"{rec_id}.spice"
        snap.parent.mkdir(parents=True)
        snap.write_bytes(b"* earlier evidence -- must survive\n")
        with mock.patch.object(hreport, "allocate_record_id", return_value=rec_id):
            with self.assertRaises(hreport.RecordExists) as cm:
                fi.write_evidence(exp, self.tmp, "line-regulation", fx.tb, fx.plan, res, fx.reports,
                                  dut_label="x", issue=237, git=GIT)
        self.assertIn("sim/ is append-only", str(cm.exception))
        self.assertEqual(snap.read_bytes(), b"* earlier evidence -- must survive\n")
        self.assertFalse((exp / "records" / f"{rec_id}.md").exists())

    # ---- run-level rejection must not become suite-valid evidence (#284)

    def _tree(self, root: Path) -> list:
        return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())

    def _assert_rejected(self, bench, fx, res):
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertTrue(res["problems"])
        exp = self.tmp / "exp" / bench
        before = self._tree(self.tmp)
        with self.assertRaises(ValueError) as cm:
            fi.write_evidence(exp, self.tmp, bench, fx.tb, fx.plan, res, fx.reports,
                              dut_label="sim/dut/bandgap_top.spice", issue=284, git=GIT)
        self.assertIn("run-level problems", str(cm.exception))
        self.assertFalse(exp.exists())  # no record, corner or snapshot files
        self.assertEqual(self._tree(self.tmp), before)  # diagnostics in the work dir untouched
        # direct log export fails closed too: nothing a suite could grade
        cdir = self.tmp / "direct"
        with self.assertRaises(ValueError):
            fi.write_corner_logs(cdir, self.tmp, fx.plan, res, "rec")
        self.assertFalse(cdir.exists())
        if cdir.exists():
            run = bench_run_from(bench, cdir)
            self.assertNotIn("PASS", [o.status for o in run.outcomes])

    def test_run_level_rejections_write_nothing_and_cannot_pass(self):
        def runner(fx):
            fx.reports["sweep"]["environment"]["remote"]["runner_compatibility"] = "mismatch"
            return fx.assess()

        def dut(fx):
            return fx.assess(dut_sha="0" * 64)

        def deck(fx):
            d = fx.decks()
            d["sweep"] += "* tampered\n"
            return fx.assess(decks=d)

        def manifest(fx):
            return fx.assess(manifest_sha="1" * 64)

        def dup(fx):
            cs = fx.reports["sweep"]["corners"]
            cs.append(copy.deepcopy(cs[0]))
            extra = copy.deepcopy(cs[0])
            extra["corner_id"] = extra["corner_id"].replace(cs[0]["corner_id"].split("/")[0], "zz", 1)
            cs.append(extra)
            return fx.assess()

        for name, mut in [("runner", runner), ("dut", dut), ("deck", deck), ("manifest", manifest), ("dup", dup)]:
            with self.subTest(case=name):
                self.setUp()
                fx = self.fx("line-regulation")
                self._assert_rejected("line-regulation", fx, mut(fx))

    def test_missing_decks_are_refused_before_anything_is_written(self):
        for bench in mk.BENCHES:
            with self.subTest(bench=bench):
                self.setUp()
                fx = self.fx(bench)
                for r in fx.plan["requests"]:
                    (self.tmp / r["name"] / "body.spice").unlink()
                decks, res = ingest_from_disk(fx)
                self.assertEqual(decks, {})
                self._assert_rejected(bench, fx, res)

    def test_valid_spec_failure_is_still_recorded_as_fail(self):
        fx = self.fx("line-regulation", vals=lambda r, p, s, t: {
            "vref_min": 1.19, "vref_max": 1.2, "v_lo_check": 2.97, "v_hi_check": 3.63},
            wave=lambda *a: {"x": [2.97 + 0.005 * i for i in range(133)], "v(vref)": [1.19] * 66 + [1.2] * 67})
        res, exp, rec = self.ingest("line-regulation", fx)
        self.assertEqual(res["problems"], [])
        self.assertEqual(res["overall"], "FAIL")
        self.assertIn("FAIL", rec.read_text())
        self.assertTrue(list((exp / "netlist-snapshots").glob("*.spice")))


    def test_suite_index_and_manifests_agree_with_spec_checks(self):
        for bench in mk.BENCHES:
            tb = fi.load_tb(bench)
            for line in spec.by_slug().get(bench, []):
                self.assertEqual(analysis.check_limits_match_manifest(line, tb["checks"]), [])
                for lim in line.limits:
                    self.assertIn(lim.measurement, fi.SPEC_CHECKS[bench])
            self.assertTrue(fi.SPEC_CHECKS[bench] <= set(tb["checks"]))


class SharedHelpers(unittest.TestCase):
    PLAN = {"dut": {"sha256": "a"}, "tb_netlist_sha256": "b", "manifest_sha256": "c",
            "requests": [{"name": "r", "deck_sha256": fc.sha256_bytes(b"deck"),
                          "request_sha256": fc.sha256_bytes(b"req")}]}
    INTACT = {"dut_sha": "a", "tb_sha": "b", "manifest_sha": "c", "decks": {"r": "deck"}, "requests": {"r": "req"}}

    def test_hash_problems_none_skips_and_everything_else_is_compared(self):
        hp = fc.hash_problems
        self.assertEqual(hp(self.PLAN), [])  # no artifact supplied: nothing to compare
        self.assertEqual(hp(self.PLAN, **self.INTACT), [])
        self.assertEqual([hp(self.PLAN, dut_sha="x"), hp(self.PLAN, tb_sha="x"), hp(self.PLAN, manifest_sha="x")],
                         [["DUT sha256 x differs from the plan's a"],
                          ["testbench netlist changed since the request was generated"],
                          ["tb.json changed since the request was generated"]])
        self.assertEqual(hp(self.PLAN, **dict(self.INTACT, dut_sha="x", tb_sha="x", manifest_sha="x")),
                         ["DUT sha256 x differs from the plan's a",
                          "testbench netlist changed since the request was generated",
                          "tb.json changed since the request was generated"])

    def test_hash_problems_dict_verifies_and_an_empty_dict_is_not_a_skip(self):
        hp = fc.hash_problems
        decks = {"r": "deck"}
        requests = {"r": "req"}
        gone = {"deck_sha256": "request 'r': body.spice missing, cannot verify it against the plan",
                "request_sha256": "request 'r': request.json missing, cannot verify it against the plan"}
        edited = {"deck_sha256": "request 'r': deck sha256 differs from the plan (edited after generation?)",
                  "request_sha256": "request 'r': request.json sha256 differs from the plan (edited after generation?)"}
        unhashed = {"deck_sha256": "request 'r': plan has no deck_sha256 to verify body.spice against",
                    "request_sha256": "request 'r': plan has no request_sha256 to verify request.json against"}
        self.assertEqual(hp(self.PLAN, decks=decks, requests=requests), [])
        # {} is what load_work returns when every file is absent: every planned request fails
        self.assertEqual(hp(self.PLAN, decks={}), [gone["deck_sha256"]])
        self.assertEqual(hp(self.PLAN, requests={}), [gone["request_sha256"]])
        self.assertEqual(hp(self.PLAN, decks={"r": "decj"}), [edited["deck_sha256"]])
        self.assertEqual(hp(self.PLAN, requests={"r": "req "}), [edited["request_sha256"]])
        for key in ("deck_sha256", "request_sha256"):
            plan = copy.deepcopy(self.PLAN)
            del plan["requests"][0][key]
            self.assertEqual(hp(plan, decks=decks, requests=requests), [unhashed[key]])
        # one dict supplied does not imply the other, and neither is gated by the three file hashes
        self.assertEqual(hp(self.PLAN, requests=requests), [])
        self.assertEqual(hp(self.PLAN, decks=decks), [])
        no_file_hashes = {"dut_sha": None, "tb_sha": None, "manifest_sha": None}
        self.assertEqual(hp(self.PLAN, **no_file_hashes, decks=decks, requests=requests), [])
        self.assertEqual(hp(self.PLAN, **no_file_hashes, decks={}), [gone["deck_sha256"]])
        self.assertEqual(hp(self.PLAN, **no_file_hashes, requests={}), [gone["request_sha256"]])

    def test_tc_ingest_still_uses_the_shared_helpers(self):
        self.assertFalse(hasattr(ti, "sha256"))
        rep = {"corners": [{"corner_id": "tt/3.300V/27C", "status": "pass",
                            "measurements": [{"name": n, "value": float("nan")} for n in ti.REQUIRED]}]}
        pts, miss, fail, prob, _ = ti.collect(rep, [("tt", 3.3)])
        self.assertEqual(pts, {})
        self.assertTrue(miss)  # NaN is not a measurement (was silently accepted before #237)

    def test_collect_units_execution_policy(self):
        def rep(**kw):
            c = {"corner_id": "tt/3.300V/27C", "status": "pass", "diagnostics": [],
                 "measurements": [{"name": "a", "value": 1.0}]}
            c.update(kw)
            return {"corners": [c]}
        def run(r):
            return fc.collect_units(r, [("tt", 3.3)], ["a"], lambda cid: fc.parse_klt_corner_id(cid)[:2])
        pts, miss, fail, _, _ = run(rep())
        self.assertTrue(pts and not miss and not fail)
        pts, miss, fail, _, _ = run(rep(status="fail"))
        self.assertTrue(pts and not fail)
        warn = [{"severity": "warning", "code": "w", "message": "m"}]
        self.assertTrue(run(rep(diagnostics=warn))[0])
        for bad in (rep(status="inconclusive"), rep(status="weird"), rep(status=None),
                    rep(diagnostics=[{"severity": "error", "code": "e", "message": "m"}]),
                    rep(diagnostics=[{"code": "e", "message": "no severity"}]),
                    rep(diagnostics=["junk"])):
            pts, miss, fail, _, _ = run(bad)
            self.assertEqual(pts, {})
            self.assertEqual(len(fail), 1)
        r = rep(); del r["corners"][0]["status"]
        self.assertEqual(len(run(r)[2]), 1)

    def test_collect_units_rejects_duplicate_measurement_names(self):
        def run(ms):
            r = {"corners": [{"corner_id": "tt/3.300V/27C", "status": "pass", "diagnostics": [], "measurements": ms}]}
            return fc.collect_units(r, [("tt", 3.3)], ["a"], lambda cid: fc.parse_klt_corner_id(cid)[:2])
        a = lambda v: {"name": "a", "value": v}
        pts, miss, fail, _, _ = run([a(1.0), {"name": "b", "value": 2.0}])
        self.assertEqual(pts, {("tt", 3.3): {"a": 1.0, "b": 2.0}})
        for ms in ([a(None), a(1.2)], [a(1.2), a(None)], [a(1.0), a(1.0)], [a(9e9), a(1.0)], [a(1.0), a(9e9)]):
            pts, miss, fail, _, _ = run(ms)
            self.assertEqual(pts, {})
            self.assertEqual(len(fail), 1)
            self.assertIn("'a'", fail[0][1])

    def test_collect_units_returns_the_rows_it_graded(self):
        # the fifth value is the collector's own selection: every parseable row,
        # expected or not, whatever its status, and the later row of a
        # duplicated key -- the one the verdicts above were read from (#675)
        def row(cid, **kw):
            c = {"corner_id": cid, "status": "pass", "diagnostics": [],
                 "measurements": [{"name": "a", "value": 1.0}]}
            c.update(kw)
            return c
        key_of = lambda cid: fc.parse_klt_corner_id(cid)[:2]
        expected = [("tt", 3.3), ("ff", 3.3)]
        r = {"corners": [row("tt/3.300V/27C"), row("zz/3.300V/27C"),
                         row("ff/3.300V/27C", status="error"), {"corner_id": "garbage"}]}
        pts, miss, fail, problems, rows = fc.collect_units(r, expected, ["a"], key_of)
        self.assertEqual(sorted(rows), [("ff", 3.3), ("tt", 3.3), ("zz", 3.3)])
        self.assertIs(rows[("zz", 3.3)], r["corners"][1])  # unexpected: not graded, still a row to look up
        self.assertIs(rows[("ff", 3.3)], r["corners"][2])  # failed: the row the failure was read from
        later = row("tt/3.300V/27C", measurements=[{"name": "a", "value": 2.0}])
        r["corners"].append(later)
        pts, miss, fail, problems, rows = fc.collect_units(r, expected, ["a"], key_of)
        self.assertEqual(pts[("tt", 3.3)], {"a": 2.0})  # the later row is the one graded ...
        self.assertIs(rows[("tt", 3.3)], later)  # ... and the one the lookup gets

    def test_corner_id_parsing(self):
        self.assertEqual(fc.parse_klt_corner_id("bjt_ff/2.970V/-40C"), ("bjt_ff", 2.97, -40.0))
        self.assertEqual(fc.parse_klt_corner_id("tt/novdd/125C"), ("tt", None, 125.0))
        with self.assertRaises(ValueError):
            fc.parse_klt_corner_id("tt/3.300V/27C/mc3")

    # ---- per-request collection and record-tail formatting shared by the ingestors (#586)

    STAMP = datetime(2026, 11, 15, 12, 0, 0)
    REQ = {"name": "ac", "supply_v": 3.3, "measurements": ["a"], "deck_sha256": fc.sha256_bytes(b"deck"),
           "expected_units": [["tt", None, 27.0], ["ff", None, 27.0]]}
    TT, FF = ("ac", "tt", 3.3, 27.0), ("ac", "ff", 3.3, 27.0)
    NO_REMOTE = "ac: report has no environment.remote: not a fleet run"

    @staticmethod
    def request_report(*corner_ids, deck="deck"):
        def corner(cid, **kw):
            c = {"corner_id": cid, "status": "pass", "diagnostics": [], "measurements": [{"name": "a", "value": 1.0}]}
            c.update(kw)
            return c
        return {"corners": [corner(cid) for cid in corner_ids],
                "environment": {"engine": "ngspice", "engine_version": "46", "remote": dict(REMOTE),
                                "netlist_sha256": fc.sha256_bytes(deck.encode())},
                "provenance": {"klt_version": "0.7.0+gtest", "pdk": {"name": "gf180mcuD", "version": "x"},
                               "input": {"content_hash": "sha256:" + fc.sha256_bytes(deck.encode())}}}

    def test_collect_request_is_the_one_per_request_contract(self):
        req, plan = self.REQ, {"submitting_klt_version": "0.7.0+gtest"}
        # no report: every expected unit is missing; nothing else is claimed
        self.assertEqual(fc.collect_request(plan, req, None),
                         ({}, [(self.TT, "no report.json for this request"), (self.FF, "no report.json for this request")],
                          [], [], {}))
        rep = self.request_report("tt/3.300V/27C", "ff/3.300V/27C")
        pts, missing, failed, problems, corners = fc.collect_request(plan, req, rep)
        self.assertEqual(sorted(pts), [("ff", 3.3, 27.0), ("tt", 3.3, 27.0)])
        self.assertEqual((missing, failed, problems), ([], [], []))
        self.assertEqual(sorted(corners), [("ac", ("ff", 3.3, 27.0)), ("ac", ("tt", 3.3, 27.0))])
        self.assertIs(corners[("ac", ("tt", 3.3, 27.0))], rep["corners"][0])
        # a `novdd` id takes the request's own supply
        rep = self.request_report("tt/novdd/27C", "ff/3.300V/27C")
        self.assertEqual(sorted(fc.collect_request(plan, req, rep)[0]), [("ff", 3.3, 27.0), ("tt", 3.3, 27.0)])
        # provenance, identity and completeness problems, in that order, each names the request
        rep = self.request_report("tt/3.300V/27C", "zz/3.300V/27C", deck="other")
        rep["environment"].pop("remote")
        other, deck = fc.sha256_bytes(b"other")[:12], fc.sha256_bytes(b"deck")[:12]
        self.assertEqual(fc.collect_request(plan, req, rep)[3], [
            self.NO_REMOTE,
            f"ac: report was produced from a different deck: root-input sha256 {other} differs from the frozen deck's {deck}",
            "ac: unexpected corner ('zz', 3.3, 27.0)"])
        self.assertEqual(fc.collect_request(plan, req, rep, require_remote=False)[3], [
            f"ac: report was produced from a different deck: root-input sha256 {other} differs from the frozen deck's {deck}",
            "ac: unexpected corner ('zz', 3.3, 27.0)"])
        rep = self.request_report("tt/3.300V/27C")
        rep["environment"].pop("remote")
        self.assertEqual(fc.collect_request(plan, req, rep)[3], [self.NO_REMOTE])
        self.assertEqual(fc.collect_request(plan, req, rep, require_remote=False)[3], [])
        # an absent unit, an errored unit and an unparseable id land in missing / failed / problems;
        # every parseable corner (unexpected ones too) is returned for waveform lookup
        rep = self.request_report("tt/3.300V/27C")
        rep["corners"][0]["status"] = "error"
        rep["corners"].append({"corner_id": "zz/3.300V/27C", "status": "pass", "diagnostics": [],
                               "measurements": [{"name": "a", "value": 1.0}]})
        rep["corners"].append({"corner_id": "garbage", "status": "pass"})
        self.assertEqual(fc.collect_request(plan, req, rep), (
            {}, [(self.FF, "absent from report")], [(self.TT, "status='error'")],
            ["ac: unparseable corner id 'garbage'", "ac: unexpected corner ('zz', 3.3, 27.0)"],
            {("ac", ("tt", 3.3, 27.0)): rep["corners"][0], ("ac", ("zz", 3.3, 27.0)): rep["corners"][1]}))

    def test_collect_request_lookup_is_the_collectors_row_selection(self):
        # `corners_of` is `collect_units`' own selection keyed by request name
        # (#675): an artifact lookup returns the very row a unit was graded
        # from -- the later row of a duplicated key -- and the row of a failed
        # or unexpected unit too, since callers read its log and waveform
        req, plan = self.REQ, {"submitting_klt_version": "0.7.0+gtest"}
        rep = self.request_report("tt/3.300V/27C", "ff/3.300V/27C", "zz/3.300V/27C", "tt/3.300V/27C")
        rep["corners"][1]["status"] = "error"
        rep["corners"][3]["measurements"][0]["value"] = 2.0
        pts, missing, failed, problems, corners = fc.collect_request(plan, req, rep)
        self.assertEqual((pts, missing, failed), ({("tt", 3.3, 27.0): {"a": 2.0}}, [], [(self.FF, "status='error'")]))
        self.assertEqual(problems, ["ac: duplicate corner ('tt', 3.3, 27.0)", "ac: unexpected corner ('zz', 3.3, 27.0)"])
        self.assertEqual(sorted(corners), [("ac", ("ff", 3.3, 27.0)), ("ac", ("tt", 3.3, 27.0)), ("ac", ("zz", 3.3, 27.0))])
        self.assertIs(corners[("ac", ("tt", 3.3, 27.0))], rep["corners"][3])  # the graded (later) row, with its artifacts
        self.assertIs(corners[("ac", ("ff", 3.3, 27.0))], rep["corners"][1])
        self.assertIs(corners[("ac", ("zz", 3.3, 27.0))], rep["corners"][2])

    def test_execution_line_wording_is_shared_by_every_ingestor(self):
        self.assertEqual(fc.execution_line("ac", {"environment": {"remote": REMOTE}}),
                         "  - Fleet execution `ac`: aws-batch job `job-1`, c7a (spot), state SUCCEEDED, exit 0")
        for rep in ({"environment": {"remote": {}}}, {}, {"environment": None}):
            self.assertEqual(fc.execution_line("op", rep),
                             "  - Fleet execution `op`: NOT RECORDED in the report (`environment.remote` absent)")
        self.assertEqual(fc.execution_line("x", {"environment": {"remote": {"provider": "p", "job_id": "j"}}}),
                         "  - Fleet execution `x`: p job `j`, None (None), state None, exit None")

    def test_incomplete_lines_list_every_defect_class_in_order(self):
        result = {"missing": [(self.TT, "absent from report")], "failed": [(self.FF, "status='error'")],
                  "invalid": {("tt", 27.0, 3.3): "sweep unit unavailable"}, "problems": ["ac: boom"]}
        self.assertEqual(fc.incomplete_lines(result, fi.corner_id), [
            "  - **INCOMPLETE.**",
            "    - missing ('ac', 'tt', 3.3, 27.0): absent from report",
            "    - failed ('ac', 'ff', 3.3, 27.0): status='error'",
            "    - invalid `tt_27c_3.30v`: sweep unit unavailable",
            "    - problem: ac: boom",
        ])
        self.assertEqual(fc.incomplete_lines({"missing": [], "failed": [], "invalid": {}, "problems": []}, fi.corner_id),
                         ["  - **INCOMPLETE.**"])

    def test_record_footer_lines_wording_and_variants(self):
        plan = {"submitting_klt_version": "0.7.0+gtest"}
        reports = {"ac": self.request_report("tt/3.300V/27C"),
                   "op": {"environment": {"engine": "ngspice", "engine_version": "46"}}}
        dirty = dict(GIT, dirty=True)
        footer = "Written by `sim/tools/fleet_ingest.py`. Append-only: never edit or delete this file -- a re-run or " \
                 "correction mints a new record-id and points back here via **Supersedes** (see `sim/README.md`)."
        self.assertEqual(fc.record_footer_lines(reports, plan, self.STAMP, 492, None, dirty, writer="sim/tools/fleet_ingest.py"), [
            "  - Fleet execution `ac`: aws-batch job `job-1`, c7a (spot), state SUCCEEDED, exit 0",
            "  - Fleet execution `op`: NOT RECORDED in the report (`environment.remote` absent)",
            f"- **Timestamp / author**: {self.STAMP:%Y-%m-%dT%H:%M:%SZ}, agent-builder (issue #492)",
            "- **Supersedes**: (none)",
            "",
            "## Environment",
            "",
            "- `ac`: submitting klt 0.7.0+gtest, worker klt 0.7.0+gtest (compatibility: match); report provenance klt "
            "0.7.0+gtest; engine ngspice 46; PDK gf180mcuD (x)",
            "- `op`: submitting klt None, worker klt None (compatibility: None); report provenance klt None; "
            "engine ngspice 46; PDK None (None)",
            "- plan submitting klt: 0.7.0+gtest",
            "- git: `abc1234` on `test` (dirty working tree at ingest; the frozen decks, not the tree, are the evidence)",
            "",
            "---",
            "",
            footer,
            "",
        ])
        # the git clause: clean tree, no `commit` key (falls back to `short`), no git at all, the load
        # bench's singular clause (`is`, where the multi-deck benches say `are`)
        def git_line(git, **kw):
            return [x for x in fc.record_footer_lines({}, plan, self.STAMP, 492, None, git, writer="w", **kw) if x.startswith("- git:")]
        self.assertEqual(git_line(GIT), ["- git: `abc1234` on `test`"])
        self.assertEqual(git_line({"short": "abc1234", "branch": "test", "dirty": True}),
                         ["- git: `abc1234` on `test` (dirty working tree at ingest; the frozen decks, not the tree, are the evidence)"])
        self.assertEqual(git_line(dirty, dirty_clause="the frozen deck, not the tree, is the evidence"),
                         ["- git: `abc1234` on `test` (dirty working tree at ingest; the frozen deck, not the tree, is the evidence)"])
        for no_git in (None, {}):
            self.assertEqual(git_line(no_git), [])
        # no reports: no execution bullet, no per-report environment line; a supersedes id is stated verbatim
        self.assertEqual(fc.record_footer_lines({}, plan, self.STAMP, 492, "20260101-000000-deadbee", GIT, writer="w"), [
            f"- **Timestamp / author**: {self.STAMP:%Y-%m-%dT%H:%M:%SZ}, agent-builder (issue #492)",
            "- **Supersedes**: 20260101-000000-deadbee",
            "",
            "## Environment",
            "",
            "- plan submitting klt: 0.7.0+gtest",
            "- git: `abc1234` on `test`",
            "",
            "---",
            "",
            footer.replace("sim/tools/fleet_ingest.py", "w"),
            "",
        ])

    # ---- request-builder boilerplate shared by the mk_klt_* adapters (#597)

    def test_spice_number_reads_every_scale_suffix_and_refuses_the_rest(self):
        sn = fc.spice_number
        for tok, want in (("1", 1.0), ("2.97", 2.97), ("-40", -40.0), ("1meg", 1e6), ("10MEG", 1e7), ("100k", 1e5),
                          ("1K", 1e3), ("100u", 1e-4), ("5p", 5e-12), ("3n", 3e-9), ("2f", 2e-15), ("1m", 1e-3),
                          ("1g", 1e9), ("0.1meg", 1e5), ("+2.5", 2.5), (".5", 0.5), ("5.", 5.0)):
            with self.subTest(tok=tok):
                self.assertAlmostEqual(sn(tok), want, delta=abs(want) * 1e-12)  # mantissa x suffix, a float product
        # the mantissa is read, never the suffix alone, and a suffix SPICE does not
        # have (mil, t) or any non-number is refused by the parser
        for tok in ("meg", "k", "1mil", "1t", "abc", "", "1 1", "1kk", "nan", "inf", "1_0"):
            with self.subTest(tok=tok):
                with self.assertRaisesRegex(ValueError, "unparseable SPICE number"):
                    sn(tok)
        # a token of number characters that is not a number is still a ValueError (from float)
        for tok in ("1.2.3", "--1", "1-", "1e"):
            with self.subTest(tok=tok):
                with self.assertRaises(ValueError):
                    sn(tok)
        # the noise card and the load sweep read the same parser
        self.assertEqual(mk._noise_card("noise v(out) vsrc dec 10 1 1meg")["n_points"], 61)  # 6 decades x 10 + 1
        with self.assertRaisesRegex(ValueError, "unparseable SPICE number"):
            mk._noise_card("noise v(out) vsrc dec 10 1 1000mil")

    def test_head_lines_is_the_one_deck_header(self):
        tb = fi.load_tb("iq")
        head = [f".param vdd_nom={tb['nominal_supply_v']!r}", f".param vdd_val={tb['nominal_supply_v']!r}",
                ".param temp_c=27.0", ".options wnflag=1"]
        self.assertEqual(fc.head_lines(tb, tb["nominal_supply_v"]), head)
        # build_body splices exactly this header in after the deck's title line
        self.assertEqual(mkr.build_body("iq", tb, DUT, DUT).split("\n")[1:5], head)
        # a per-request vdd and extra .params sit between temp_c and .options
        self.assertEqual(fc.head_lines(tb, 2.97, {"a": 1, "b": "x"}),
                         [head[0], ".param vdd_val=2.97", head[2], ".param a=1", ".param b=x", head[3]])

    def test_process_axis_is_the_corner_axis_every_request_emits(self):
        for bench in mk.SUPPORTED:
            tb = fi.load_tb(bench)
            self.assertEqual(fc.process_axis(tb), mkr.build_request("iq", tb)["corners"]["process"], bench)

    def test_write_plan_files_is_load_work_s_writer_counterpart(self):
        files = {"plan.json": json.dumps({"requests": [{"name": "ac"}, {"name": "vdd_2p970"}]}) + "\n",
                 "ac/body.spice": "* deck\n", "ac/request.json": "{}\n", "vdd_2p970/body.spice": "* x\n"}
        with tempfile.TemporaryDirectory() as d:
            out = fc.write_plan_files(Path(d) / "work" / "nested", files)  # the tree is created
            self.assertEqual(out, (Path(d) / "work" / "nested").resolve())
            self.assertEqual({str(p.relative_to(out)): p.read_text() for p in out.rglob("*.*") if p.is_file()}, files)
            plan, reports, decks, requests = fc.load_work(out)
            self.assertEqual((plan, reports, decks, requests),
                             ({"requests": [{"name": "ac"}, {"name": "vdd_2p970"}]}, {}, {"ac": "* deck\n", "vdd_2p970": "* x\n"},
                              {"ac": "{}\n"}))

    def test_pinned_models_and_supply_source_have_one_copy(self):
        self.assertEqual(fc.MODELS, {"pdk": "gf180mcuD", "lib": "libs.tech/ngspice/sm141064.ngspice"})
        self.assertEqual(fc.SUPPLY_SOURCE, "vsup")
        # the literal lives in fleet_common alone: no adapter re-types it
        tools = Path(fc.__file__).parent
        for needle in ("sm141064.ngspice", '"gf180mcuD"'):
            self.assertEqual([p.name for p in tools.glob("mk_klt_*.py") if needle in p.read_text()], [], needle)
            self.assertIn(needle, (tools / "fleet_common.py").read_text())
        for mod in (mk, mkr, mc, dev):
            self.assertFalse(hasattr(mod, "MODELS") or hasattr(mod, "SUPPLY_SOURCE"), mod.__name__)
        # every adapter's request carries the pinned models, keyed by the one supply source
        tb = fi.load_tb("iq")
        vdds = fi.hc.supply_points(tb["nominal_supply_v"], tb.get("supply_tolerance", 0.0))
        req = mkr.build_request("iq", tb)
        self.assertEqual((req["models"], req["corners"]["supply_v"]), (fc.MODELS, {fc.SUPPLY_SOURCE: vdds}))
        run = mc.load_run_module()
        req = mc.build_request(run, temp_c=27.0, n=300, seed=1)
        self.assertEqual((req["models"], req["corners"]["supply_v"]), (fc.MODELS, {fc.SUPPLY_SOURCE: [run.SUPPLY_V]}))
        self.assertEqual(dev.build_request()["models"], fc.MODELS)
        with tempfile.TemporaryDirectory() as d:
            inc = Path(d) / "design.ngspice"
            inc.write_text("* stub\n")
            psrr = fi.load_tb("psrr-dc")
            _, files = mk.build_plan("psrr-dc", psrr, design_include=inc, dut=DUT,
                                     tb_netlist=SIM / "psrr-dc" / "testbench" / psrr["netlist"],
                                     dut_rel="x", submitting_klt_version="0.7.0")
            ac = json.loads(files["ac/request.json"])
            self.assertEqual((ac["models"], ac["corners"]["supply_v"]), (fc.MODELS, {fc.SUPPLY_SOURCE: vdds}))

    def test_request_adapters_import_each_other_at_module_level_not_lazily(self):
        # The mk_klt_fleet_request <-> fleet_ingest import cycle is gone: the
        # adapter imports mk_klt_request once at the top and nothing from the
        # ingestor; the ingestor's plan check imports the adapters at the top.
        def imports(path, only=None):
            tree = ast.parse(Path(path).read_text())
            if only is None:
                return [ast.unparse(n) for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
            fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == only)
            return [ast.unparse(n) for n in ast.walk(fn) if isinstance(n, (ast.Import, ast.ImportFrom))]

        def all_function_local(path):
            tree = ast.parse(Path(path).read_text())
            return [ast.unparse(n) for f in ast.walk(tree) if isinstance(f, ast.FunctionDef)
                    for n in ast.walk(f) if isinstance(n, (ast.Import, ast.ImportFrom))]

        top = imports(mk.__file__)
        self.assertIn("import mk_klt_request", top)
        self.assertFalse([s for s in top if "fleet_ingest" in s], top)
        self.assertEqual(all_function_local(mk.__file__), [])
        self.assertEqual(imports(fi.__file__, "plan_problems"), [])
        self.assertIn("import mk_klt_fleet_request as mkfr", imports(fi.__file__))
        self.assertIn("import mk_klt_request as mkr", imports(fi.__file__))
        self.assertIs(mk.mk_klt_request, mkr)
        self.assertIs(fi.mkfr, mk)
        self.assertIs(fi.mkr, mkr)

    def test_fleet_common_is_loaded_once_under_one_name(self):
        import load_ingest
        import mc_fleet_ingest

        callers = (fi, load_ingest, mc_fleet_ingest, mk, mc, mkr, dev, ti)
        self.assertEqual([k for k in sys.modules if k == "fleet_common" or k.endswith(".fleet_common")],
                         ["fleet_common"])
        for mod in callers:
            self.assertIs(mod.fc, fc, mod.__name__)

    def test_dead_read_waveform_wrapper_stays_removed(self):
        # #570 routed read_waveform_for through _read_waveform_artifact; the
        # public wrapper had no caller left (#597).
        self.assertFalse(hasattr(fi, "read_waveform"))
        with tempfile.TemporaryDirectory() as d:
            write_wave(Path(d) / "w.json", {"x": [0, 1], "v(vref)": [1.2, 1.3]})
            self.assertEqual(fi.read_waveform_for({"artifacts": {"waveform": "w.json"}}, Path(d)),
                             {"x": [0, 1], "v(vref)": [1.2, 1.3]})


# ---------------------------------------------------------------- duplicate waveform columns (#294)


def raw_doc(names, rows, types=None):
    return {"plotname": "x", "variables": [{"index": i, "name": n, "type": (types or {}).get(n, "voltage")}
                                           for i, n in enumerate(names)], "points": rows}


class DuplicateWaveformColumns(TmpCase):
    def test_wave_columns_rejects_duplicates_either_order_and_identical(self):
        for names, rows in ((["x", "v(vref)", "v(vref)"], [[0, 1.2, 1.3]]),
                            (["x", "v(vref)", "v(vref)"], [[0, 1.3, 1.2]]),
                            (["x", "v(vref)", "v(vref)"], [[0, 1.2, 1.2]]),
                            (["x", "v(vref)", "V(VREF)"], [[0, 1.2, 1.3]])):
            with self.assertRaisesRegex(ValueError, "duplicate waveform column"):
                fi.wave_columns(raw_doc(names, rows))
            path = self.tmp / "w.json"
            path.write_text(json.dumps(raw_doc(names, rows)))
            with self.assertRaisesRegex(ValueError, "duplicate waveform column"):
                fi._read_waveform_artifact(path)

    def test_unique_columns_unchanged(self):
        doc = raw_doc(["x", "v(vref)"], [[0, 1.2], [1, 1.3]])
        self.assertEqual(fi.wave_columns(doc), {"x": [0, 1], "v(vref)": [1.2, 1.3]})
        self.assertEqual(fi.column(fi.wave_columns(doc), "v(vref)", "vref"), [1.2, 1.3])

    def test_column_rejects_case_collision_in_a_mapping(self):
        with self.assertRaisesRegex(ValueError, "duplicate waveform column"):
            fi.column({"v(vref)": [1.2], "V(VREF)": [1.3]}, "v(vref)")

    def test_alias_candidates_agree_or_reject(self):
        self.assertEqual(fi.column({"v(vref)": [1.2], "vref": [1.2]}, "v(vref)", "vref"), [1.2])
        for w in ({"v(vref)": [1.2], "vref": [1.3]}, {"vref": [1.3], "v(vref)": [1.2]}):
            with self.assertRaisesRegex(ValueError, "conflicting waveform columns"):
                fi.column(w, "v(vref)", "vref")
        with self.assertRaisesRegex(ValueError, "conflicting waveform columns"):
            fi.column({"i(vs)": [1.0], "vs#branch": [2.0]}, "i(vs)")

    def test_noise_type_lookup_rejects_duplicates_and_conflicts(self):
        good = raw_doc(["v(onoise_total)"], [[1.0]])
        good["plotname"] = fi.NOISE_TOTAL_PLOT
        self.assertEqual(fi.noise_unit_problems(good), [])
        for names, types in ((["v(onoise_total)", "V(ONOISE_TOTAL)"], ["voltage", "voltage^2"]),
                             (["v(onoise_total)", "V(ONOISE_TOTAL)"], ["voltage^2", "voltage"]),
                             (["v(onoise_total)", "v(onoise_total)"], ["voltage", "voltage"]),
                             (["v(onoise_total)", "onoise_total"], ["voltage", "voltage^2"]),
                             (["onoise_total", "v(onoise_total)"], ["voltage^2", "voltage"])):
            doc = {"plotname": fi.NOISE_TOTAL_PLOT,
                   "variables": [{"index": i, "name": n, "type": t} for i, (n, t) in enumerate(zip(names, types))],
                   "points": [[1.0] * len(names)]}
            self.assertTrue(fi.noise_unit_problems(doc), (names, types))

    def _dup_files(self, fx, mutate):
        for rep in fx.reports.values():
            for c in rep["corners"]:
                p = (c.get("artifacts") or {}).get("waveform")
                if p:
                    doc = json.loads(Path(p).read_text())
                    Path(p).write_text(json.dumps(mutate(doc)))

    def _dup_vref(self, order):
        def mutate(doc):
            names = [v["name"] for v in doc["variables"]]
            i = names.index("v(vref)")
            doc["variables"].append({"index": len(names), "name": "v(vref)", "type": "voltage"})
            for r in doc["points"]:
                r.append(r[i] + (1e-3 if order == "bad-last" else 0.0))
            if order == "bad-first":
                for r in doc["points"]:
                    r[i] += 1e-3
            return doc
        return mutate

    def test_deterministic_benches_are_incomplete_for_every_duplicate_form(self):
        for bench in ("line-regulation", "startup"):
            for order in ("bad-last", "bad-first", "identical"):
                with self.subTest(bench=bench, order=order):
                    tmp = self.tmp / f"{bench}-{order}"
                    tmp.mkdir()
                    fx = Fixture(bench, tmp)
                    self._dup_files(fx, self._dup_vref(order))
                    res = fx.assess()
                    self.assertEqual(res["overall"], "INCOMPLETE")
                    self.assertNotIn("PASS", [res["overall"]])

    def test_noise_duplicate_type_metadata_is_incomplete(self):
        def docs(r, i, d):
            if r["role"] != "noise":
                return d
            v = d["variables"]
            return {**d, "variables": v + [{"index": 2, "name": "V(ONOISE_TOTAL)", "type": "voltage^2"}],
                    "points": [row + [row[0]] for row in d["points"]]}
        res = self.fx("output-noise", docs=docs).assess()
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertTrue(res["invalid"] or res["problems"])

    def test_noise_clean_run_unchanged(self):
        res = self.fx("output-noise").assess()
        self.assertNotEqual(res["overall"], "INCOMPLETE", res["problems"])

# ---------------------------------------------------------------- iq (#344)


class IqRequests(TmpCase):
    def test_request_is_the_one_mk_klt_request_emits(self):
        f = self.fx("iq")
        self.assertEqual(json.loads((self.tmp / "temp" / "request.json").read_text()), mkr.build_request("iq", f.tb))
        self.assertEqual((self.tmp / "temp" / "body.spice").read_text(),
                         mkr.build_body("iq", f.tb, DUT, self.tmp / "design.ngspice"))

    def test_plan_maps_each_bench_temperature_to_sweep_readings(self):
        f = self.fx("iq")
        (r,) = f.plan["requests"]
        self.assertEqual(r["analysis"], {"kind": "dc", "args": "temp -40 125 1"})
        self.assertEqual(len(r["expected_units"]), 27)  # 9 process x 3 supply; the temperatures are inside the sweep
        self.assertEqual(len(f.assess()["grid"]), 81)  # 9 process x 3 temperature x 3 supply
        self.assertEqual([t["isup"] for t in r["temp_points"]], ["isup_m40", "isup_27", "isup_125"])

    def test_plan_drift_is_a_problem(self):
        f = self.fx("iq")
        f.plan["requests"][0]["temp_points"][0]["temp_c"] = -39.0
        self.assertTrue(fi.plan_problems("iq", f.tb, f.plan))
        g = self.fx("iq")
        g.plan["requests"][0]["analysis"] = {"kind": "dc", "args": "temp -40 125 5"}
        self.assertTrue(fi.plan_problems("iq", g.tb, g.plan))


class IqIngest(TmpCase):
    def run_iq(self, vals=None, **kw):
        f = self.fx("iq", vals=vals)
        return f, f.assess(**kw)

    def at(self, bad):
        """Per-unit values: ``bad`` overrides iq_ua at (-40, 27, 125) C for unit index 0 only."""
        def vals(r, p, s, t):
            first = (p, s) == tuple(r["expected_units"][0][:2])
            return iq_vals(**bad) if first else iq_vals()
        return vals

    def test_complete_run_passes_with_81_points_and_worst_case_is_the_maximum(self):
        f, res = self.run_iq(self.at({"iq_ua": (20.0, 25.0, 33.8)}))
        self.assertEqual(res["overall"], "PASS", res["problems"] + list(map(str, res["invalid"].values())))
        self.assertEqual(len(res["rows"]), 81)
        self.assertEqual(res["missing"] + res["failed"] + list(res["invalid"]), [])
        w = fi.worst(res, f.tb)["iq_ua"]
        self.assertAlmostEqual(w[0], 33.8)  # the largest, not the smallest
        self.assertEqual(w[1][1], 125.0)
        key = next(k for k, r in res["rows"].items() if k[1] == -40.0)
        self.assertAlmostEqual(res["rows"][key]["measures"]["iq_ua"], 20.0)

    def test_over_limit_is_a_spec_fail(self):
        f, res = self.run_iq(self.at({"iq_ua": (20.0, 25.0, 50.5)}))
        self.assertEqual(res["overall"], "FAIL")
        self.assertEqual({k[1] for k in res["spec_fail"]}, {125.0})
        self.assertEqual(res["invalid"], {})

    def test_exactly_the_limit_passes_and_collapse_floor_is_inclusive(self):
        _, res = self.run_iq(self.at({"iq_ua": (1.0, 25.0, 50.0)}))
        self.assertEqual(res["overall"], "PASS")

    def test_collapsed_current_is_invalid_never_pass_or_fail(self):
        f, res = self.run_iq(self.at({"iq_ua": (0.2, 25.0, 30.0)}))
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertEqual(len(res["invalid"]), 1)
        self.assertEqual(res["spec_fail"], [])
        self.assertIn("iq_ua", next(iter(res["invalid"].values())))

    def test_supply_current_with_the_wrong_sign_is_invalid(self):
        _, res = self.run_iq(lambda r, p, s, t: {**iq_vals(), "isup_27": 25e-6})
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertTrue(res["invalid"])

    def test_vref_outside_the_sanity_window_is_invalid(self):
        f = self.fx("iq", vals=lambda r, p, s, t: iq_vals(vref=0.3))
        res = f.assess()
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertEqual(len(res["invalid"]), 81)

    def test_missing_unit_is_incomplete(self):
        f = self.fx("iq")
        f.reports["temp"]["corners"].pop(4)
        res = f.assess()
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertEqual(len(res["missing"]), 1)
        self.assertEqual(len(res["invalid"]), 3)  # that unit carried three of the 81 points

    def test_null_and_nonfinite_measurements_are_never_pass(self):
        for bad in (None, float("nan"), float("inf")):
            with self.subTest(bad=bad):
                self.setUp()
                f = self.fx("iq")
                f.reports["temp"]["corners"][7]["measurements"][2]["value"] = bad  # isup_125
                res = f.assess()
                self.assertEqual(res["overall"], "INCOMPLETE")
                self.assertEqual(len(res["invalid"]), 3)

    def test_wrong_dut_is_incomplete(self):
        _, res = self.run_iq(dut_sha="0" * 64)
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertTrue(any("DUT sha256" in p for p in res["problems"]))

    def test_limits_come_from_tb_json_unchanged(self):
        f = self.fx("iq")
        f.tb["checks"]["iq_ua"]["max"] = 25.0  # a tightened tb.json is honoured, not a hard-coded 50
        res = f.assess()
        self.assertEqual(res["overall"], "FAIL")

    def test_evidence_is_suite_readable_and_lints_clean(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            fx = self.fx("iq", vals=self.at({"iq_ua": (20.0, 25.0, 33.8)}))
            res = fx.assess()
            exp = root / "sim" / "iq"
            rec = fi.write_evidence(exp, self.tmp, "iq", fx.tb, fx.plan, res, fx.reports,
                                    dut_label="sim/dut/bandgap_top.spice", issue=344, git=GIT, repo=root)
            text = rec.read_text()
            self.assertIn("Overall: PASS", text)
            self.assertIn(fc.sha256_file(DUT), text)
            self.assertIn("limit max 50", text)
            self.assertNotIn("min 1", text)
            (cdir,) = list((exp / "corners").iterdir())
            run = bench_run_from("iq", cdir)
            self.assertEqual(len(run.samples), 81)
            self.assertEqual([o.status for o in run.outcomes], ["PASS"] * len(run.outcomes))
            self.assertTrue((exp / "netlist-snapshots" / f"{rec.stem}.spice").exists())
            paths, _ = evidence_lint.list_evidence_paths(root)
            self.assertEqual(evidence_lint.check_experiments(root, evidence_lint.collect_experiments(paths)), [])

    def test_incomplete_record_reads_as_no_data_in_the_suite(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            fx = self.fx("iq")
            fx.reports["temp"]["corners"].pop(0)
            res = fx.assess()
            exp = root / "sim" / "iq"
            rec = fi.write_evidence(exp, self.tmp, "iq", fx.tb, fx.plan, res, fx.reports,
                                    dut_label="sim/dut/bandgap_top.spice", issue=344, git=GIT, repo=root)
            self.assertIn("INCOMPLETE", rec.read_text())
            (cdir,) = list((exp / "corners").iterdir())
            run = bench_run_from("iq", cdir)
            done = completeness.assess([run], None, ["iq"], smoke=True)
            self.assertTrue(done.blocked)


# ---------------------------------------------------------------- DUT provenance (#553)


class DutProvenance(TmpCase):
    """One classifier feeds every fleet plan and record: the canonical DUT's
    plans/records stay byte-identical (key-less `plan["dut"]`, `Canonical`
    wording), a supplied DUT states its class, and the suite reads it back."""

    EXTRACTED = "layout/netlist/bandgap_top_extracted.spice"

    def extracted_fixture(self, bench):
        dut = self.tmp / "layout" / "netlist" / "bandgap_top_extracted.spice"
        dut.parent.mkdir(parents=True, exist_ok=True)
        dut.write_text(DUT.read_text())  # a stand-in extracted netlist: same class, offline
        return self.fx(bench, dut=dut, dut_rel=self.EXTRACTED)

    def test_canonical_dut_plans_and_records_are_byte_stable(self):
        for bench in ("psrr-dc", "line-regulation", "iq"):
            with self.subTest(bench=bench):
                f = self.fx(bench)
                self.assertNotIn("provenance_class", f.plan["dut"])
                text = f.record(f.assess())
                self.assertIn("**Netlist provenance**: schematic. Canonical DUT `sim/dut/bandgap_top.spice`", text)
        f = self.fx("output-noise")
        self.assertEqual(f.plan["dut"]["provenance_class"], "schematic")  # unconditional since #237/#268
        self.assertIn("**Netlist provenance**: schematic. Supplied DUT `sim/dut/bandgap_top.spice`",
                      f.record(f.assess()))

    def test_extracted_dut_states_its_class_on_every_bench(self):
        for bench in ("psrr-dc", "line-regulation", "iq", "output-noise"):
            with self.subTest(bench=bench):
                f = self.extracted_fixture(bench)
                self.assertEqual(f.plan["dut"]["provenance_class"], "extracted")
                res = f.assess()
                self.assertIn(res["overall"], ("PASS", fi.MEASURED))
                p = self.tmp / f"record-{bench}.md"
                p.write_text(f.record(res))
                self.assertIn(f"**Netlist provenance**: extracted. Supplied DUT `{self.EXTRACTED}`", p.read_text())
                self.assertEqual(provenance_of_path(p), "extracted")  # the suite/postlayout reader

    def test_startup_embedded_core_stays_schematic(self):
        f = self.fx("startup")
        self.assertTrue(f.plan["embedded_core"])
        self.assertNotIn("provenance_class", f.plan["dut"])
        f = self.extracted_fixture("startup")
        self.assertEqual(f.plan["dut"]["provenance_class"], "schematic")  # the deck simulates the embedded core
        self.assertIn("**Netlist provenance**: schematic. Supplied DUT", f.record(f.assess()))

    def test_plan_problems_flags_a_mismatched_class(self):
        f = self.fx("iq")
        f.plan["dut"]["provenance_class"] = "extracted"  # path says schematic
        self.assertTrue(any("provenance class" in p for p in fi.plan_problems("iq", f.tb, f.plan)))
        del f.plan["dut"]["provenance_class"]  # older plans predate the key: still valid
        self.assertEqual(fi.plan_problems("iq", f.tb, f.plan), [])
        f = self.fx("startup")
        f.plan["dut"]["provenance_class"] = "extracted"  # embedded core must stay schematic
        self.assertTrue(any("provenance class" in p for p in fi.plan_problems("startup", f.tb, f.plan)))


# ---------------------------------------------------------------- command line


class CommandLine(unittest.TestCase):
    """`fleet_ingest.py <bench> WORK --dry-run`: the exit code a caller scripts around."""

    def dry_run(self, bench, *, drop_decks):
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            fx = Fixture(bench, work)
            for name, rep in fx.reports.items():
                (work / name / "report.json").write_text(json.dumps(rep))
            if drop_decks:
                for r in fx.plan["requests"]:
                    (work / r["name"] / "body.spice").unlink()
            out = io.StringIO()
            argv = ["fleet_ingest.py", bench, td, "--dry-run"]
            with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(out):
                return fi.main(), out.getvalue()

    def test_dry_run_exits_nonzero_on_a_workdir_without_its_frozen_decks(self):
        for bench in mk.BENCHES:
            with self.subTest(bench=bench):
                rc, out = self.dry_run(bench, drop_decks=False)
                self.assertEqual((rc, "problem:" in out), (0, False), out)  # the same work dir, decks intact
                rc, out = self.dry_run(bench, drop_decks=True)
                self.assertEqual(rc, 2, out)
                self.assertIn("body.spice missing, cannot verify it against the plan", out)


if __name__ == "__main__":
    unittest.main()
