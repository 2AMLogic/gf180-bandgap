"""The one parser for the measurement lines of a raw corner log.

Every raw per-corner log (``sim/<slug>/corners/<record-id>/<corner-id>.log``)
carries its numbers as ngspice ``print`` output for a length-1 vector, one
``m_<name> = <scalar>`` per line, and two readers parse those lines: the PVT
runner (``sim/harness/runner.py``), which classifies a live run, and the
spec-line suite (``sim/suite/analysis.py``), which replays the committed
evidence. Both come here, so they cannot disagree about what counts as a
measurement -- the accepted number syntax, or how a name printed twice is
settled -- and a replay reads a log exactly as the run that wrote it did.

A finite scalar is a measurement; anything else printed under the name is
not. Text that overflows ``float`` (``1e999``) is dropped and also cancels an
earlier finite value under the same name, while a finite value printed after
an overflow is kept: the last line printed under a name decides, and only a
finite one counts.

The same module owns the first line of the trailer the runner appends to the
log of a point it did not accept (:data:`INVALID_POINT_MARKER`). The fleet
ingest tools (``sim/tools/fleet_ingest.py``, ``sim/tools/tc_ingest.py``)
write that trailer too, and the suite reads it back to withhold every value
of a marked point; one definition is what keeps a written trailer and the
reader's test for it the same string.

This module is independent of both readers and of the code that writes the
logs, and it sits directly under ``sim/`` because that is the directory the
readers' packages share: each puts it on ``sys.path`` before importing, the
way ``corner_id_grammar.py`` is shared. Stdlib only.
"""

from __future__ import annotations

import math
import re

#: ``print`` output for a length-1 vector: "m_vref = 1.2291153728e+00".
MEASUREMENT_RE = re.compile(r"^\s*m_(\w+)\s*=\s*([-+]?[0-9.]+(?:[eE][-+]?[0-9]+)?)\s*$")

#: First line of the trailer the PVT runner appends to the raw log of any
#: point it did not accept (``status != "ok"``), *after* ngspice's own output,
#: which is preserved verbatim above it, and that the fleet ingest tools
#: append to a corner that produced no valid measurement set. Downstream
#: readers of the raw logs (``sim/suite/analysis.py``) key on this so an
#: invalid point's numbers can never feed a PASS verdict.
INVALID_POINT_MARKER = "*** sim/harness: INVALID POINT"


def scan_measurements(text: str) -> tuple[dict[str, float], dict[str, str]]:
    """Split the ``m_<name> = <scalar>`` lines of ``text`` by finiteness.

    Returns ``(found, nonfinite)``: ``found`` maps a name to the finite value
    printed under it, ``nonfinite`` maps a name to the text that overflowed
    (``"1e999"``) so a caller can report it. A name printed more than once is
    settled by its last line: a finite value replaces whatever came before and
    clears the name from ``nonfinite``; a non-finite one removes the name from
    ``found``. A line the pattern does not match -- a vector longer than one,
    ``v(x) = ...``, any other text -- is not a measurement.
    """
    found: dict[str, float] = {}
    nonfinite: dict[str, str] = {}
    for line in text.splitlines():
        match = MEASUREMENT_RE.match(line)
        if match:
            try:
                value = float(match.group(2))
            except ValueError:  # e.g. `1.2.3`: the pattern's digits and dots, not a number
                continue
            name = match.group(1)
            if math.isfinite(value):
                found[name] = value
                nonfinite.pop(name, None)
            else:
                # Text such as ``1e999`` overflows to inf; never evidence.
                found.pop(name, None)
                nonfinite[name] = match.group(2)
    return found, nonfinite
