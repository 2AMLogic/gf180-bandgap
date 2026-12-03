#!/usr/bin/env python3
"""Unit tests for the measurement-line parser both log readers share.

    python3 -m unittest discover -s sim/tests -v

``sim/harness/runner.py`` (the PVT runner, reading a live run) and
``sim/suite/analysis.py`` (the suite, replaying the committed evidence) both
read ``m_<name> = <scalar>`` lines through ``sim/corner_log_syntax.py``; the
runner, the suite and the fleet ingest tools (``sim/tools/fleet_ingest.py``,
``sim/tools/tc_ingest.py``) all take the INVALID POINT trailer's first line
from it too. These tests hold them to that: both parsing entry points accept
the same lines and keep their own interface, a marked log yields no values,
the marker has one definition, and each reader still imports on its own.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SIM_DIR.parent
sys.path.insert(0, str(SIM_DIR))
sys.path.insert(0, str(SIM_DIR / "tools"))

import corner_log_syntax as syntax  # noqa: E402
import fleet_ingest as fi  # noqa: E402
import tc_ingest as ti  # noqa: E402
from harness import runner  # noqa: E402
from suite import analysis  # noqa: E402

#: One line per accepted shape, mapped to the measurement it yields.
SCALAR_LINES = {
    "m_vref = 1.2291153728e+00": ("vref", 1.2291153728),
    "m_iq = -4.5e-05": ("iq", -4.5e-05),
    "m_gain = +3": ("gain", 3.0),
    "   m_vout = 2.5e-01  ": ("vout", 0.25),
}

#: Lines that look like a measurement but do not yield one, each mapped to the
#: non-finite token text (if any) the scanner keeps for a diagnostic.
NOT_SCALAR_LINES = (
    ("m_f_check = 1.0000000000e+00,0.0000000000e+00", {}),  # a vector of length 2
    ("v(vref) = 1.23", {}),
    ("m_bad = not_a_number", {}),
    ("m_nan = nan", {}),
    ("m_inf = inf", {}),
    ("m_dots = 1.2.3", {}),  # matches the pattern; float() rejects it
    ("m_big = 1e999", {"big": "1e999"}),  # overflows float: never evidence
    ("m_big = -1e999", {"big": "-1e999"}),
)

#: One name printed more than once, mapped to the ``(found, nonfinite)`` the
#: scanner must report.
REPEATED_NAME_TEXTS = {
    "m_gain = 1.5\nm_gain = 2.5\n": ({"gain": 2.5}, {}),  # the later print wins
    "m_gain = 1.5\nm_gain = 1e999\n": ({}, {"gain": "1e999"}),  # ...and an overflow drops it
    "m_gain = 1e999\nm_gain = 1.5\n": ({"gain": 1.5}, {}),  # ...and is undone by a finite one
    "m_gain = 1e999\nm_gain = -1e999\n": ({}, {"gain": "-1e999"}),
}

#: The two public parsing entry points.
ENTRY_POINTS = (
    ("runner.parse_measurements", runner.parse_measurements),
    ("analysis.parse_log", analysis.parse_log),
)


class SharedScannerTests(unittest.TestCase):
    def test_a_scalar_line_yields_its_finite_value(self):
        for line, (name, value) in SCALAR_LINES.items():
            with self.subTest(line=line):
                self.assertEqual(syntax.scan_measurements(line), ({name: value}, {}))

    def test_anything_else_is_not_a_measurement(self):
        for line, nonfinite in NOT_SCALAR_LINES:
            with self.subTest(line=line):
                self.assertEqual(syntax.scan_measurements(line), ({}, nonfinite))

    def test_the_last_line_under_a_name_decides(self):
        for text, expected in REPEATED_NAME_TEXTS.items():
            with self.subTest(text=text):
                self.assertEqual(syntax.scan_measurements(text), expected)


class ReaderTests(unittest.TestCase):
    def test_both_entry_points_accept_the_same_lines(self):
        expected = {name: value for name, value in SCALAR_LINES.values()}
        text = "\n".join(["Circuit: * x", *(line for line, _ in NOT_SCALAR_LINES), *SCALAR_LINES])
        for label, parse in ENTRY_POINTS:
            with self.subTest(entry_point=label):
                self.assertEqual(parse(text), expected)
                for repeated, (found, _) in REPEATED_NAME_TEXTS.items():
                    self.assertEqual(parse(repeated), found)

    def test_both_entry_points_agree_on_every_committed_corner_log(self):
        """The evidence is frozen by the append-only rule; the parsers adapt to it.

        The comparison behind #619 (``80497b45``) found the two entry points in
        agreement on every one of the 9,357 committed logs, 9,075 of which
        carry a scalar.
        """
        logs = sorted((REPO_ROOT / "sim").glob("*/corners/*/*.log"))
        self.assertGreater(len(logs), 0, "no committed corner logs found")
        with_scalars = 0
        for log in logs:
            text = log.read_text(errors="replace")
            expected = syntax.scan_measurements(text)[0]
            with self.subTest(log=log.relative_to(REPO_ROOT).as_posix()):
                for label, parse in ENTRY_POINTS:
                    self.assertEqual(parse(text), expected)
            with_scalars += bool(expected)
        self.assertGreater(with_scalars, 0, "no committed log carries a scalar")

    def test_the_runner_keeps_its_non_finite_token_diagnostics(self):
        """``classify_point`` names the token that overflowed; the suite only drops it."""
        status, meas, missing, _, message = runner.classify_point("m_gain = 1e999\n", 0, ["gain"])
        self.assertEqual((status, meas, missing), ("failed", {}, ["gain"]))
        self.assertEqual(message, "non-finite m_gain = 1e999")
        self.assertEqual(analysis.parse_log("m_gain = 1e999\n"), {})

    def test_a_marked_log_withholds_every_value_from_the_suite(self):
        """Numbers printed above the trailer are not evidence: NO DATA, never PASS."""
        trailer = f"\n{syntax.INVALID_POINT_MARKER} -- status=failed ***\n*** exit status: 0\n"
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "tt_27c_3.30v.log").write_text("m_iq_ua = 4.4277512345e+01\n" + trailer)
            (Path(tmp) / "tt_-40c_2.97v.log").write_text("m_iq_ua = 3.0e+01\n")
            samples = analysis.read_corner_logs(Path(tmp))
        self.assertEqual(samples, {"tt_27c_3.30v": {}, "tt_-40c_2.97v": {"iq_ua": 30.0}})
        self.assertFalse(analysis.log_is_invalid("m_iq_ua = 3.0e+01\n"))


class MarkerTests(unittest.TestCase):
    def test_every_user_of_the_trailer_marker_shares_the_one_definition(self):
        for module in (runner, analysis, fi, ti):
            with self.subTest(module=module.__name__):
                self.assertIs(module.INVALID_POINT_MARKER, syntax.INVALID_POINT_MARKER)

    def test_the_marker_literal_is_defined_once(self):
        """The literal once had four definitions that had to be kept in step by hand."""
        definers = sorted(
            path.relative_to(REPO_ROOT).as_posix()
            for path in (REPO_ROOT / "sim").rglob("*.py")
            if syntax.INVALID_POINT_MARKER in path.read_text(errors="replace")
        )
        self.assertEqual(definers, ["sim/corner_log_syntax.py"])


class StandaloneImportTests(unittest.TestCase):
    """Each reader imports by itself: neither needs the other's package."""

    def python(self, *argv: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
        """Run ``python <argv>`` in a fresh interpreter; it must exit 0."""
        completed = subprocess.run(
            [sys.executable, *argv],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return completed

    def modules_after(self, statement: str) -> set[str]:
        """``sys.modules`` of a fresh interpreter that ran ``statement``."""
        script = (
            "import sys\n"
            "sys.path.insert(0, sys.argv[1])\n"
            f"{statement}\n"
            "print('\\n'.join(sorted(sys.modules)))\n"
        )
        return set(self.python("-I", "-c", script, str(SIM_DIR)).stdout.split())

    def test_the_runner_imports_without_the_suite(self):
        modules = self.modules_after("import harness.runner")
        self.assertIn("harness.runner", modules)
        self.assertIn("corner_log_syntax", modules)
        self.assertNotIn("suite", modules)

    def test_the_suite_reader_imports_without_the_harness(self):
        modules = self.modules_after("import suite.analysis")
        self.assertIn("suite.analysis", modules)
        self.assertIn("corner_log_syntax", modules)
        self.assertNotIn("harness", modules)

    def test_the_shared_module_imports_neither_reader(self):
        modules = self.modules_after("import corner_log_syntax")
        self.assertIn("corner_log_syntax", modules)
        self.assertNotIn("harness", modules)
        self.assertNotIn("suite", modules)

    def test_each_reader_still_imports_under_the_dotted_module_form(self):
        """``python3 -m <dotted.module>`` puts the CWD, not the package, on sys.path."""
        # runner has no CLI of its own: a clean exit is the import check.
        self.python("-m", "sim.harness.runner", cwd=REPO_ROOT)
        self.python("-m", "sim.suite.analysis", "--help", cwd=REPO_ROOT)


if __name__ == "__main__":
    unittest.main()
