#!/usr/bin/env python3
"""Fixture checks for the output-voltage-tc fleet ingestion (issue #209).

No PDK, ngspice or fleet required:

    python3 -m unittest discover -s sim/tests -t sim/tests -v
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM))
sys.path.insert(0, str(SIM / "tools"))

import mk_klt_request as mk  # noqa: E402
import tc_ingest as ti  # noqa: E402
from suite import analysis  # noqa: E402

TB = ti.load_tb()
EXPECTED = ti.expected_points(TB)


def curve_fn(t, vmid=1.2, bow=-2e-6, lin=0.0):
    return vmid + lin * (t - 27) + bow * (t - 27) ** 2 / 100


def good_vals(vmid=1.2, bow=-2e-6, lin=0.0, curve=True):
    ts = range(-40, 126)
    vs = [curve_fn(t, vmid, bow, lin) for t in ts]
    vals = {
        "vref_m40": curve_fn(-40, vmid, bow, lin),
        "vref_27": curve_fn(27, vmid, bow, lin),
        "vref_125": curve_fn(125, vmid, bow, lin),
        "vref_box_max": max(vs),
        "vref_box_min": min(vs),
    }
    if curve:
        for t in range(-40, 126, 5):
            vals["vref_t" + str(t).replace("-", "m")] = curve_fn(t, vmid, bow, lin)
    return vals


def corner(key, vals, status="pass", diag=None):
    p, v = key
    return {
        "corner_id": f"{p}/{v:.3f}V/27C",
        "status": status,
        "measurements": [{"name": k, "value": x} for k, x in vals.items()],
        "diagnostics": diag or [],
    }


def report(vals_by_key=None, skip=(), override=None):
    cs = []
    for key in EXPECTED:
        if key in skip:
            continue
        if override and key in override:
            cs.append(override[key])
            continue
        cs.append(corner(key, (vals_by_key or {}).get(key, good_vals())))
    return {"corners": cs}


def run(rep):
    pts, miss, fail, prob, _ = ti.collect(rep, EXPECTED)
    return pts, miss, fail, prob, ti.assess(pts, miss, fail, prob, TB)


class Matrix(unittest.TestCase):
    def test_expected_is_full_process_supply_matrix(self):
        self.assertEqual(len(EXPECTED), 27)
        self.assertEqual({v for _, v in EXPECTED}, {2.97, 3.3, 3.63})
        self.assertEqual(
            {p for p, _ in EXPECTED},
            {"tt", "ff", "ss", "fs", "sf", "res_ff", "res_ss", "bjt_ff", "bjt_ss"},
        )

    def test_request_covers_same_matrix(self):
        # the request helper and the ingestion read the same tb.json
        names = [c.name for c in mk.hc.resolve_corners(TB["corners"])]
        self.assertEqual(sorted(set(p for p, _ in EXPECTED)), sorted(names))


class Tc(unittest.TestCase):
    def test_box_tc_formula(self):
        # (1.2010 - 1.1990)/(1.2 * 165) * 1e6
        self.assertAlmostEqual(ti.box_tc_ppm(1.2010, 1.1990, 1.2), 0.002 / (1.2 * 165) * 1e6, places=9)
        self.assertAlmostEqual(ti.box_tc_ppm(1.2010, 1.1990, 1.2), 10.101010, places=5)

    def test_tc_uses_full_box_not_three_points(self):
        v = good_vals()
        v["vref_box_max"] += 0.01  # a peak the three endpoints miss
        pts, miss, fail, prob, res = run(report({EXPECTED[0]: v}))
        row = res["rows"][EXPECTED[0]]
        self.assertAlmostEqual(row["tc_ppm"], ti.box_tc_ppm(v["vref_box_max"], v["vref_box_min"], v["vref_27"]))
        self.assertGreater(row["tc_ppm"], 50)  # failed on the box, though endpoints are flat
        self.assertFalse(row["tc_ok"])

    def test_curve_helpers(self):
        c = ti.curve_of(good_vals())
        self.assertEqual(min(c), -40)
        self.assertEqual(max(c), 125)
        self.assertIn(-5, c)
        self.assertGreater(ti.curve_tc_ppm(c), 0)


class Verdicts(unittest.TestCase):
    def test_all_good_passes(self):
        *_, res = run(report())
        self.assertEqual(res["overall"], "PASS")

    def test_vref_window_edges(self):
        for vmid, ok in ((1.176, True), (1.1755, False), (1.224, True), (1.2245, False)):
            v = good_vals(vmid=vmid, bow=0.0)
            *_, res = run(report({EXPECTED[3]: v}))
            self.assertEqual(res["rows"][EXPECTED[3]]["vref_ok"], ok, vmid)
            self.assertEqual(res["overall"], "PASS" if ok else "FAIL")

    def test_accuracy_checked_on_box_extrema_not_just_endpoints(self):
        v = good_vals()
        v["vref_box_max"] = 1.23  # beyond the window mid-sweep only
        *_, res = run(report({EXPECTED[0]: v}))
        self.assertFalse(res["rows"][EXPECTED[0]]["vref_ok"])
        self.assertEqual(res["overall"], "FAIL")

    def test_tc_threshold_edge(self):
        span = 49.999 * 1.2 * 165 / 1e6
        v = good_vals(bow=0.0)
        v["vref_box_max"], v["vref_box_min"] = 1.2 + span / 2, 1.2 - span / 2
        *_, res = run(report({EXPECTED[0]: v}))
        self.assertTrue(res["rows"][EXPECTED[0]]["tc_ok"])  # just under the <= 50 limit passes
        v["vref_box_max"] += 1e-5  # now ~50.05 ppm/C
        *_, res = run(report({EXPECTED[0]: v}))
        self.assertFalse(res["rows"][EXPECTED[0]]["tc_ok"])
        self.assertEqual(res["overall"], "FAIL")


class Completeness(unittest.TestCase):
    def test_missing_corner_is_incomplete_never_pass(self):
        pts, miss, fail, prob, res = run(report(skip=[EXPECTED[5]]))
        self.assertEqual([k for k, _ in miss], [EXPECTED[5]])
        self.assertEqual(res["overall"], "INCOMPLETE")

    def test_backend_error_is_visible(self):
        bad = corner(EXPECTED[1], {k: None for k in good_vals()}, status="error",
                     diag=[{"code": "batch_job_failed", "message": "boom"}])
        pts, miss, fail, prob, res = run(report(override={EXPECTED[1]: bad}))
        self.assertEqual([k for k, _ in fail], [EXPECTED[1]])
        self.assertIn("boom", fail[0][1])
        self.assertEqual(res["overall"], "INCOMPLETE")

    def test_finite_values_with_invalid_execution_give_no_verdict(self):
        for kw in ({"status": "weird"}, {"status": "inconclusive"},
                   {"diag": [{"severity": "error", "code": "simulation_failed", "message": "boom"}]}):
            bad = corner(EXPECTED[1], good_vals(), **kw)
            pts, miss, fail, prob, res = run(report(override={EXPECTED[1]: bad}))
            self.assertEqual([k for k, _ in fail], [EXPECTED[1]])
            self.assertNotIn(EXPECTED[1], pts)
            self.assertEqual(res["overall"], "INCOMPLETE")

    def test_null_measurement_is_missing(self):
        v = good_vals()
        v["vref_box_min"] = None
        pts, miss, fail, prob, res = run(report({EXPECTED[2]: v}))
        self.assertTrue(miss or fail)
        self.assertNotIn(EXPECTED[2], pts)
        self.assertEqual(res["overall"], "INCOMPLETE")

    def test_all_error_report_is_incomplete(self):
        cs = [corner(k, {n: None for n in good_vals()}, status="error") for k in EXPECTED]
        pts, miss, fail, prob, res = run({"corners": cs})
        self.assertEqual(len(fail), 27)
        self.assertEqual(res["overall"], "INCOMPLETE")

    def test_duplicate_and_unexpected_corners(self):
        rep = report()
        rep["corners"].append(corner(EXPECTED[0], good_vals()))
        rep["corners"].append(corner(("zz", 3.3), good_vals()))
        *_, prob, res = run(rep)
        self.assertEqual(len(prob), 2)
        self.assertEqual(res["overall"], "INCOMPLETE")

    def test_failure_does_not_mask_missing(self):
        v = good_vals(vmid=1.3, bow=0.0)
        *_, res = run(report({EXPECTED[0]: v}, skip=[EXPECTED[1]]))
        self.assertEqual(res["overall"], "INCOMPLETE")

    def test_truncated_sweep_is_detected(self):
        # box extrema that do not bracket the sampled temperature points:
        # a sweep that stopped early / a stale measurement
        v = good_vals(bow=-2e-6)
        v["vref_box_max"] = v["vref_27"] - 1e-3
        *_, res = run(report({EXPECTED[0]: v}))
        self.assertTrue(res["rows"][EXPECTED[0]]["sweep_errs"])
        self.assertEqual(res["overall"], "INCOMPLETE")

    def test_sample_must_span_endpoints(self):
        v = good_vals()
        del v["vref_t125"]
        errs = ti.sweep_consistency(v)
        self.assertTrue(any("span" in e for e in errs))


class OuterIdentity(unittest.TestCase):
    """The returned unit's FULL corner id must match the request (outer 27 C)."""

    BAD_IDS = ["tt/{v}/-40C", "tt/{v}/125C", "tt/{v}/garbage", "tt/{v}/27", "tt/{v}/nanC",
               "tt/{v}/infC", "tt/{v}/27.5C", "tt/nanV/27C", "tt/infV/27C", "tt/novdd/27C", "tt/{v}"]

    def _swap(self, cid_fmt):
        key = ("tt", 2.97)
        self.assertIn(key, EXPECTED)
        c = corner(key, good_vals())
        c["corner_id"] = cid_fmt.format(v="2.970V")
        return key, report(override={key: c})

    def test_collect_rejects_bad_outer_identity(self):
        for fmt in self.BAD_IDS:
            with self.subTest(cid=fmt):
                key, rep = self._swap(fmt)
                pts, miss, fail, prob, res = run(rep)
                self.assertNotIn(key, pts)
                self.assertIn(key, [k for k, _ in miss])
                self.assertEqual(res["overall"], "INCOMPLETE")
                self.assertTrue(any(fmt.format(v="2.970V") in p and "27C" in p for p in prob), prob)

    def test_valid_27c_still_passes(self):
        pts, miss, fail, prob, res = run(report())
        self.assertEqual((miss, fail, prob), ([], [], []))
        self.assertEqual(res["overall"], "PASS")

    def test_log_export_skips_bad_ids_and_round_trips_good(self):
        good = report()
        pts, _, _, _, units = ti.collect(good, EXPECTED)
        key, bad = self._swap("tt/{v}/125C")
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            ti.write_corner_logs(d / "bad", d, ti.collect(bad, EXPECTED)[4], pts, "rec")
            names = {p.name for p in (d / "bad").glob("*.log")}
            self.assertNotIn("tt_125c_2.97v.log", names)
            self.assertNotIn("tt_27c_2.97v.log", names)
            self.assertEqual(len(names), 3 * (len(EXPECTED) - 1))
            ti.write_corner_logs(d / "good", d, units, pts, "rec")
            self.assertEqual(len(list((d / "good").glob("*.log"))), 3 * len(EXPECTED))
            self.assertIn("m_vref =", (d / "good" / "tt_27c_2.97v.log").read_text())

    def test_exported_invalid_log_withholds_its_numbers_from_the_suite(self):
        """A corner lacking a required measurement is exported with the INVALID POINT trailer, so the
        suite reads none of the numbers its raw log does carry (#619)."""
        key = EXPECTED[0]
        vals = good_vals()
        del vals["vref_m40"]
        c = corner(key, vals)
        c["artifacts"] = {"log": "unit.log"}
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "unit.log").write_text("m_vref = 1.2000000000e+00\n")
            rep = report(override={key: c})
            pts, _, _, _, units = ti.collect(rep, EXPECTED)
            self.assertNotIn(key, pts)
            self.assertIn(key, units)  # an identifiable incomplete row is still exported, for its diagnostics
            ti.write_corner_logs(d / "c", d, units, pts, "rec")
            log = (d / "c" / f"{ti.corner_id_at(key[0], 27, key[1])}.log").read_text()
            samples = analysis.read_corner_logs(d / "c")
        self.assertIn("m_vref = 1.2000000000e+00", log)  # the raw log does carry a number
        self.assertIn(ti.INVALID_POINT_MARKER, log)
        self.assertEqual(len(samples), 3 * len(EXPECTED))
        invalid = [cid for cid, v in samples.items() if not v]
        self.assertEqual(sorted(invalid), sorted(ti.corner_id_at(key[0], t, key[1]) for t in ti.OUTER_TEMPS_C))
        self.assertTrue(all("vref" in v for cid, v in samples.items() if cid not in invalid))

    def test_log_export_malformed_ids_write_nothing(self):
        pts, *_ = ti.collect(report(), EXPECTED)
        for fmt in self.BAD_IDS:
            with self.subTest(cid=fmt), tempfile.TemporaryDirectory() as d:
                key, rep = self._swap(fmt)
                rep = {"corners": [c for c in rep["corners"] if c["corner_id"] == fmt.format(v="2.970V")]}
                units = ti.collect(rep, EXPECTED)[4]
                self.assertEqual(units, {})  # a rejected identity is not an exportable row
                ti.write_corner_logs(Path(d) / "c", Path(d), units, pts, "rec")
                self.assertEqual(list((Path(d) / "c").glob("*")), [])


class ExportedRows(unittest.TestCase):
    """The log writer exports the rows the assessment graded -- `collect`'s
    selected report row per expected key -- never a second walk of the raw
    report (#646): an unexpected row cannot take over an expected point's
    files, and a duplicated key's logs and deck come from its one selected row."""

    KEY = ("tt", 3.3)

    def row(self, key, log, deck=None, **kw):
        """A report row of `key` whose fleet artifacts are `log` / `deck` (work-dir file names)."""
        c = corner(key, kw.pop("vals", good_vals()), **kw)
        c["artifacts"] = {"log": log, "deck": deck}
        return c

    def export(self, rep, files):
        """`collect` -> `write_corner_logs` -> the suite's replay over `rep`, with
        `files` (`{name: text}`) written into the fleet work dir first.

        -> (pts, problems, verdict, samples, texts); `texts` is every file written
        under the record's corners dir, `{name: content}`."""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for name, text in files.items():
                (d / name).write_text(text)
            pts, miss, fail, prob, units = ti.collect(rep, EXPECTED)
            verdict = ti.assess(pts, miss, fail, prob, TB)
            cdir = d / "c"
            ti.write_corner_logs(cdir, d, units, pts, "rec")
            samples = analysis.read_corner_logs(cdir)
            texts = {p.name: p.read_text() for p in sorted(cdir.glob("*"))}
        return pts, prob, verdict, samples, texts

    def test_unexpected_supply_row_cannot_take_over_the_expected_point(self):
        # 'tt/3.301V/27C' is not a requested point, and its two-decimal file name is
        # the expected 3.30 V point's; whichever side of the expected row it lands
        # on, the 3.30 V files stay the expected row's and keep their numbers
        key, odd = self.KEY, ("tt", 3.301)
        files = {"expected.log": "EXPECTED ROW LOG\n", "expected.cir": "EXPECTED DECK",
                 "odd.log": "UNEXPECTED ROW LOG\n", "odd.cir": "UNEXPECTED DECK"}
        for where in ("before", "after"):
            with self.subTest(unexpected_row=where):
                rep = report(override={key: self.row(key, "expected.log", "expected.cir")})
                at = [c["corner_id"] for c in rep["corners"]].index("tt/3.300V/27C")
                rep["corners"].insert(at if where == "before" else at + 1, self.row(odd, "odd.log", "odd.cir"))
                pts, probs, res, samples, texts = self.export(rep, files)
                self.assertEqual(res["overall"], "INCOMPLETE")
                self.assertTrue(any("unexpected corner" in p for p in probs), probs)
                self.assertEqual(pts[key]["vref_27"], 1.2)  # the assessment still grades the expected row
                self.assertEqual(len(samples), 3 * len(EXPECTED))  # the unexpected row leaves no files ...
                self.assertFalse([cid for cid, v in samples.items() if not v])  # ... and no point loses its numbers
                for t in ti.OUTER_TEMPS_C:
                    name = ti.corner_id_at(key[0], t, key[1])
                    self.assertIn("* klt corner : tt/3.300V/27C", texts[name + ".log"])
                    self.assertIn("EXPECTED ROW LOG", texts[name + ".log"])
                    self.assertNotIn("UNEXPECTED ROW LOG", texts[name + ".log"])
                    self.assertIn("vref", samples[name])
                self.assertEqual(texts["tt_27c_3.30v.cir"], "EXPECTED DECK")

    def test_duplicate_key_exports_the_selected_row_and_only_its_deck(self):
        # `collect_units` grades the later row of a duplicated key; the files come
        # from that same row, so the earlier row's deck is never lent to its log
        key = self.KEY
        first_vals = good_vals(vmid=1.21)
        for deck_on in ("earlier", "later"):
            with self.subTest(deck_on=deck_on):
                rep = report(override={key: self.row(key, "first.log", "first.cir" if deck_on == "earlier" else None,
                                                      vals=first_vals)})
                rep["corners"].append(self.row(key, "second.log", "second.cir" if deck_on == "later" else None))
                files = {"first.log": "FIRST ROW LOG\n", "second.log": "SECOND ROW LOG\n"}
                files["first.cir" if deck_on == "earlier" else "second.cir"] = deck_on.upper() + " DECK"
                pts, probs, res, samples, texts = self.export(rep, files)
                self.assertEqual(res["overall"], "INCOMPLETE")
                self.assertTrue(any("duplicate corner" in p for p in probs), probs)
                self.assertEqual(pts[key]["vref_27"], 1.2)  # the later row is the one assessed ...
                self.assertNotEqual(first_vals["vref_27"], 1.2)
                for t in ti.OUTER_TEMPS_C:
                    log = texts[ti.corner_id_at(key[0], t, key[1]) + ".log"]
                    self.assertIn("SECOND ROW LOG", log)
                    self.assertNotIn("FIRST ROW LOG", log)
                self.assertAlmostEqual(samples["tt_27c_3.30v"]["vref"], 1.2, places=9)  # ... and the one exported
                deck = "tt_27c_3.30v.cir"
                if deck_on == "earlier":
                    self.assertNotIn(deck, texts)  # the selected row brought no deck
                else:
                    self.assertEqual(texts[deck], "LATER DECK")

    def test_failed_expected_row_still_gets_its_diagnostic_logs(self):
        key = self.KEY
        bad = self.row(key, "failed.log", vals={n: None for n in good_vals()}, status="error",
                       diag=[{"code": "batch_job_failed", "message": "boom"}])
        pts, _, res, samples, texts = self.export(report(override={key: bad}), {"failed.log": "FAILED ROW LOG\n"})
        self.assertEqual(res["overall"], "INCOMPLETE")
        self.assertNotIn(key, pts)
        self.assertEqual(len(samples), 3 * len(EXPECTED))
        for t in ti.OUTER_TEMPS_C:
            name = ti.corner_id_at(key[0], t, key[1])
            self.assertIn("FAILED ROW LOG", texts[name + ".log"])
            self.assertIn(ti.INVALID_POINT_MARKER, texts[name + ".log"])
            self.assertEqual(samples[name], {})

    def test_units_are_the_collectors_selected_rows_for_expected_keys_only(self):
        # one report carrying every row class at once: `units` is the collector's
        # selection filtered to the expected keys (#675), so each expected point
        # present in the report maps to the report row the assessment read --
        # a failed or measurement-incomplete one included, the later row of a
        # duplicate -- and nothing else does
        dup, failed, incomplete, rejected = self.KEY, EXPECTED[3], EXPECTED[6], EXPECTED[9]
        first = self.row(dup, "first.log", vals={**good_vals(), "vref_27": None})
        later = self.row(dup, "second.log", "second.cir")
        bad = corner(rejected, good_vals())
        bad["corner_id"] = f"{rejected[0]}/{rejected[1]:.3f}V/125C"  # a rejected outer identity
        fail_row = self.row(failed, "failed.log", vals={n: None for n in good_vals()}, status="error")
        inc_row = self.row(incomplete, "incomplete.log", vals={**good_vals(), "vref_m40": None})
        rep = report(override={dup: first, failed: fail_row, incomplete: inc_row, rejected: bad})
        rep["corners"].append(later)
        rep["corners"].append(self.row(("tt", 3.301), "odd.log"))  # an unexpected rail
        pts, miss, fail, prob, units = ti.collect(rep, EXPECTED)
        self.assertEqual(set(units), set(EXPECTED) - {rejected})
        self.assertIs(units[dup], later)  # the later row: the one `pts` was read from
        self.assertEqual(pts[dup]["vref_27"], 1.2)
        self.assertIs(units[failed], fail_row)
        self.assertIs(units[incomplete], inc_row)
        self.assertEqual([k for k, _ in fail], [failed])
        self.assertEqual([k for k, _ in miss], [incomplete, rejected])  # a rejected identity is an absent point
        self.assertTrue(prob[0].startswith("rejected corner identity"), prob)  # TC's own diagnostics stay first
        self.assertEqual(sorted(p.split()[0] for p in prob[1:]), ["duplicate", "unexpected"], prob)


class Reconstruct(unittest.TestCase):
    def test_affine_in_r1(self):
        # Vref(T) = a(T) + b(T) * R1, exactly affine
        def vals(r1):
            return {f"vref_t{str(t).replace('-', 'm')}": 0.7 - 1.7e-3 * (t - 27) + (1e-5 + 1e-8 * t) * r1
                    for t in range(-40, 126, 5)}
        va, vb = vals(70000.0), vals(80000.0)
        got = ti.reconstruct(va, vb, 70000.0, 80000.0, 75500.0)
        want = ti.curve_of(vals(75500.0))
        for t in want:
            self.assertAlmostEqual(got[t], want[t], places=9)


class RecordProvenance(unittest.TestCase):
    """`build_record` classifies the DUT off its path (#553, #555), not a
    hard-coded `schematic` and not the display label: an extracted or frozen
    `--dut` must report itself, and neither a ` @ <rev>` suffix (from
    --dut-rev) nor a free-form `--dut-label` may change the class."""

    REQ = {"measurements": [{"name": n} for n in
                            ("vref_m40", "vref_27", "vref_125", "vref_box_min", "vref_box_max")],
           "corners": {"process": [{"name": "tt", "sections": ["tt"]}]}}

    def record_text(self, dut_path, dut_label=None):
        rep = report()
        pts, miss, fail, prob, _ = ti.collect(rep, EXPECTED)
        verdict = ti.assess(pts, miss, fail, prob, TB)
        return ti.build_record("20261122-120000-abc1234", datetime(2026, 11, 22, 12, 0, 0), rep, self.REQ,
                               TB, EXPECTED, pts, miss, fail, prob, verdict, dut_path,
                               dut_path if dut_label is None else dut_label,
                               "0" * 64, "0" * 64, "0" * 64, 209, None, None)

    def test_schematic_dut_is_unchanged(self):
        text = self.record_text("sim/dut/bandgap_top.spice")
        self.assertIn("- **Netlist provenance**: schematic -- DUT `sim/dut/bandgap_top.spice`", text)

    def test_extracted_dut_says_extracted_with_and_without_a_rev_suffix(self):
        text = self.record_text("layout/netlist/bandgap_top_extracted.spice")
        self.assertIn("- **Netlist provenance**: extracted -- DUT `layout/netlist/bandgap_top_extracted.spice`", text)
        text = self.record_text("layout/netlist/bandgap_top_extracted.spice",
                                "layout/netlist/bandgap_top_extracted.spice @ 3803845f")
        self.assertIn("- **Netlist provenance**: extracted -- "
                      "DUT `layout/netlist/bandgap_top_extracted.spice @ 3803845f`", text)

    def test_frozen_dut_says_frozen_schematic(self):
        text = self.record_text("sim/dut/frozen/bandgap_amp-20260801-issue10.spice")
        self.assertIn("- **Netlist provenance**: frozen schematic -- "
                      "DUT `sim/dut/frozen/bandgap_amp-20260801-issue10.spice`", text)
        text = self.record_text("sim/dut/frozen/bandgap_amp-20260801-issue10.spice",
                                "sim/dut/frozen/bandgap_amp-20260801-issue10.spice @ 3803845f")
        self.assertIn("- **Netlist provenance**: frozen schematic -- "
                      "DUT `sim/dut/frozen/bandgap_amp-20260801-issue10.spice @ 3803845f`", text)

    def test_prose_dut_label_cannot_override_the_class(self):
        text = self.record_text("layout/netlist/bandgap_top_extracted.spice",
                                "extracted netlist (rev X)")
        self.assertIn("- **Netlist provenance**: extracted -- DUT `extracted netlist (rev X)`", text)
        text = self.record_text("layout/netlist/bandgap_top_extracted.spice",
                                "bandgap_top_extracted.spice (post-layout)")
        self.assertIn("- **Netlist provenance**: extracted -- "
                      "DUT `bandgap_top_extracted.spice (post-layout)`", text)

    def test_schematic_dut_with_extracted_prose_label_stays_schematic(self):
        text = self.record_text("sim/dut/bandgap_top.spice", "extracted netlist regenerated 2026-11-22")
        self.assertIn("- **Netlist provenance**: schematic -- "
                      "DUT `extracted netlist regenerated 2026-11-22`", text)

    def test_prose_label_containing_rev_separator_is_display_only(self):
        text = self.record_text("sim/dut/bandgap_top.spice", "retune baseline @ 3803845f")
        self.assertIn("- **Netlist provenance**: schematic -- DUT `retune baseline @ 3803845f`", text)


if __name__ == "__main__":
    unittest.main()
