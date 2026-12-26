#!/usr/bin/env python3
"""Helpers shared by the fleet (`klt sim`) request adapters and ingestors.

Factored out of `sim/tools/tc_ingest.py` (issue #237) so the TC ingestion and
the psrr-dc / line-regulation / startup ingestion (`sim/tools/fleet_ingest.py`)
apply one completeness rule instead of three copies:

* an expected unit that is absent, errored, or lacks a *finite numeric*
  required measurement is never dropped -- it is reported as missing/failed;
* duplicate and unexpected corner ids are report-level problems;
* provenance (DUT hash, bench hash, submitting vs worker klt version) that is
  absent or inconsistent is a problem, not a footnote.

Stdlib only: no PDK, ngspice, fleet or network. The functions are pure apart
from the artifact copiers and :func:`klt_version`, the one local `klt
--version` probe that fills a plan's ``submitting_klt_version``.

Also the one home of the `klt sim` request *boilerplate* every ``mk_klt_*``
adapter emits (issue #597): the pinned model arguments, the supply source klt
alters, the deck header, the process axis, the SPICE number literal parser and
the plan-file writer -- so a change to any of them is made once, and no
request adapter imports an ingestor's private helper.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

#: ``runner_compatibility`` values `klt sim --backend batch` can report
#: (klayout_tools/sim_batch.py `_read_runner_identity`).
COMPAT_OK = "match"


# --------------------------------------------------------------------------
# request-builder boilerplate shared by every `mk_klt_*` adapter (issue #597)
# --------------------------------------------------------------------------

#: The pinned fleet model arguments (a request's ``models``): the gf180mcu 3.3 V
#: flavor's model library.
MODELS = {"pdk": "gf180mcuD", "lib": "libs.tech/ngspice/sm141064.ngspice"}
#: klt `alter`s this *device* per supply point: it is the bench's
#: `vsup vdd 0 dc {vdd_val}` source (an `alter vdd_val=` on the .param name
#: matches no device and errors).
SUPPLY_SOURCE = "vsup"

#: SPICE scale suffixes, as ngspice reads them (case-insensitive; ``mil`` and
#: ``t`` are not among them).
_SUFFIX = {"f": 1e-15, "p": 1e-12, "n": 1e-9, "u": 1e-6, "m": 1e-3, "k": 1e3, "meg": 1e6, "g": 1e9}


def spice_number(tok: str) -> float:
    """A SPICE number literal with its optional scale suffix: ``'10meg'`` -> 1e7,
    ``'100k'`` -> 1e5, ``'2.97'`` -> 2.97. Raises ValueError on anything else,
    so a token with a suffix SPICE does not have is refused, never read as a
    bare mantissa."""
    mt = re.fullmatch(r"([-+0-9.eE]+?)(meg|[fpnumkg])?", tok.lower())
    if not mt:
        raise ValueError(f"unparseable SPICE number {tok!r}")
    return float(mt.group(1)) * _SUFFIX.get(mt.group(2), 1.0)


def head_lines(tb: dict, vdd: float, extra_params: dict | None = None) -> list[str]:
    """The header every fleet deck opens with: the bench's nominal supply, this
    request's ``vdd_val`` (the rail `supply_v` alters, or the nominal), the
    fixed corner temperature, any extra ``.param``s, then ``.options wnflag=1``.

    gf180mcu's BSIM4 bins are per finger. ngspice only divides the instance W
    by nf for bin selection when wnflag=1 (inpgmod.c); the default
    (hspice/spectre-off) bins on the total W and fails "could not find a valid
    modelname" for W=300u nf=12 on ngspice 42..47. Set explicitly so the fleet
    (ngspice 46) agrees with a workstation whose ~/.spiceinit may already set it."""
    lines = [
        f".param vdd_nom={tb['nominal_supply_v']!r}",
        f".param vdd_val={vdd!r}",
        ".param temp_c=27.0",
    ]
    for k, v in (extra_params or {}).items():
        lines.append(f".param {k}={v}")
    lines.append(".options wnflag=1")
    return lines


def process_axis(tb: dict) -> list[dict]:
    """A request's ``corners.process``: the manifest's corner list as klt takes
    it, each corner with its model ``.lib`` sections."""
    from harness import corners as hc

    return [{"name": c.name, "sections": list(c.sections)} for c in hc.resolve_corners(tb["corners"])]


def write_plan_files(outdir: Path, files: dict[str, str]) -> Path:
    """Write a builder's ``files`` (relative path -> text, the second half of its
    ``(plan, files)``) under ``outdir`, creating the tree; :func:`load_work`'s
    writer counterpart. Returns the resolved ``outdir``."""
    out = Path(outdir).resolve()
    for rel, text in files.items():
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return out


def sha256_bytes(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(Path(path).read_bytes())


def is_finite_number(x) -> bool:
    """A real, finite number. ``bool`` is not a measurement; NaN/inf are not
    evidence (a ``nan`` that slipped through `isinstance(x, float)` would
    compare False against every limit and could read as PASS downstream)."""
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def parse_klt_corner_id(corner_id: str) -> tuple[str, float | None, float]:
    """'tt/2.970V/-40C' -> ('tt', 2.97, -40.0); 'tt/novdd/27C' -> ('tt', None, 27.0).

    Raises ValueError on anything else (including Monte Carlo ``/mcN`` ids,
    which these deterministic corner benches never request)."""
    parts = corner_id.split("/")
    if len(parts) != 3:
        raise ValueError(f"unparseable corner id {corner_id!r}")
    process, supply, temp = parts
    if not temp.endswith(("C", "c")):
        raise ValueError(f"unparseable temperature in {corner_id!r}")
    sup = None if supply == "novdd" else float(supply.rstrip("Vv"))
    return process, sup, float(temp[:-1])


def parse_klt_mc_corner_id(corner_id: str) -> tuple[str, float | None, float, int]:
    """'tt/3.300V/-40C/mc17' -> ('tt', 3.3, -40.0, 17).

    The Monte Carlo sample form of :func:`parse_klt_corner_id` (klt appends
    ``/mc<sample_index>`` to the corner a sample was drawn from). Deliberately
    a separate function: the deterministic corner benches must keep rejecting
    an ``/mcN`` id (a sampled id in a corner report is a wrong report), while
    the MC ingester must reject the *absence* of one. Raises ValueError on
    anything that is not exactly ``<process>/<supply>/<temp>C/mc<N>``."""
    base, sep, tail = corner_id.rpartition("/")
    if not sep or not tail.startswith("mc") or not tail[2:].isdigit():
        raise ValueError(f"not a Monte Carlo sample corner id {corner_id!r}")
    process, supply, temp = parse_klt_corner_id(base)
    return process, supply, temp, int(tail[2:])


def diagnostics_text(c: dict, limit: int = 300) -> str:
    diag = "; ".join(
        (f"{d.get('code')}: {d.get('message')}" if isinstance(d, dict) else f"malformed diagnostic {d!r}")
        for d in c.get("diagnostics", []) or []
    )
    return diag[:limit]


ACCEPTED_CORNER_STATUSES = ("pass", "fail")  # fail = legitimate spec miss; still graded
FATAL_SEVERITIES = ("error", "fatal")


def _is_fatal_diag(d) -> bool:
    """Missing / non-dict / non-string severity is treated as fatal (fail closed)."""
    if not isinstance(d, dict):
        return True
    sev = d.get("severity")
    return not isinstance(sev, str) or sev.strip().lower() in FATAL_SEVERITIES


def execution_rejection(c: dict) -> str | None:
    """Why a corner's execution cannot be trusted, or None.

    Status must be exactly ``pass`` or ``fail``; independently, any error/fatal
    (or severity-less) diagnostic rejects. Warnings are retained, not fatal."""
    status = c.get("status")
    reasons = []
    if not isinstance(status, str) or status not in ACCEPTED_CORNER_STATUSES:
        reasons.append(f"status={status!r}" + ("" if status in ("error", "inconclusive") else " (unknown corner status)"))
    fatal = [d for d in (c.get("diagnostics") or []) if _is_fatal_diag(d)]
    if fatal:
        txt = "; ".join(
            f"{d.get('code')}: {d.get('message')}" if isinstance(d, dict) else f"malformed diagnostic {d!r}"
            for d in fatal
        )
        reasons.append(f"error diagnostic {txt}"[:300])
    return "; ".join(reasons) if reasons else None


def collect_units(report: dict, expected: list, required, key_of):
    """Generic completeness collection over one klt report.

    ``expected`` is a list of hashable unit keys; ``key_of(corner_id)`` maps a
    report corner id to such a key (raising on an unparseable id). ``required``
    are the measurement names every unit must return as finite numbers.

    -> (points, missing, failed, problems, rows)

    points  : {key: {measurement: finite value}} for units with every required
              measurement.
    missing : [(key, reason)] absent units, or units lacking a finite required
              measurement (null / absent / NaN / inf), whatever klt's status.
    failed  : [(key, reason)] units whose execution is untrusted: klt status
              ``error`` / ``inconclusive`` / missing / unknown (only ``pass``
              and ``fail`` are accepted), any error/fatal diagnostic, or
              repeated measurement names (ambiguous payload, even if identical).
    problems: report-level issues (duplicate / unexpected / unparseable ids).
    rows    : {key: report row} -- the row every entry above was read from, for
              each parseable corner: expected or not, complete or not (the
              later row of a duplicated key, the one graded). The one
              selection an ingestor's log / waveform lookup may use, so a
              unit's artifacts come from the row its verdict came from (#675).
    """
    points, failed, missing, problems = {}, [], [], []
    seen = {}
    for c in report.get("corners", []):
        try:
            key = key_of(c["corner_id"])
        except Exception:
            problems.append(f"unparseable corner id {c.get('corner_id')!r}")
            continue
        if key in seen:
            problems.append(f"duplicate corner {key}")
        seen[key] = c
    expected_set = set(expected)
    for key in seen:
        if key not in expected_set:
            problems.append(f"unexpected corner {key}")
    for key in expected:
        c = seen.get(key)
        if c is None:
            missing.append((key, "absent from report"))
            continue
        names = [m["name"] for m in c.get("measurements", [])]
        dups = sorted({n for n in names if names.count(n) > 1}, key=str)
        if dups:
            failed.append((key, "ambiguous report: duplicate measurement name(s) " + ", ".join(map(repr, dups))))
            continue
        vals = {m["name"]: m.get("value") for m in c.get("measurements", [])}
        nonfinite = sorted(
            n for n, v in vals.items() if isinstance(v, (int, float)) and not isinstance(v, bool) and not math.isfinite(v)
        )
        bad = [n for n in required if not is_finite_number(vals.get(n))]
        status = c.get("status")
        diag = diagnostics_text(c)
        rej = execution_rejection(c)
        if rej:
            failed.append((key, rej + (f" ({diag})" if diag and status == "error" and "error diagnostic" not in rej else "")))
            continue
        if bad:
            why = f"status={status}; measurement(s) without a finite value: " + ", ".join(bad)
            if nonfinite:
                why += " (non-finite: " + ", ".join(nonfinite) + ")"
            if diag:
                why += f" ({diag})"
            missing.append((key, why))
            continue
        points[key] = {k: v for k, v in vals.items() if is_finite_number(v)}
    return points, missing, failed, problems, seen


_HEX64 = re.compile(r"[0-9a-fA-F]{64}")


def _norm_sha256(value, label: str) -> tuple[str | None, str | None]:
    """-> (lowercase 64-hex, None) or (None, problem). Only an explicit ``sha256:`` prefix is stripped."""
    if not isinstance(value, str):
        return None, f"{label} is not a string ({value!r})"
    text = value[len("sha256:"):] if value.startswith("sha256:") else value
    if not _HEX64.fullmatch(text):
        return None, f"{label} {value!r} is not a SHA-256 (64 hex digits, optional 'sha256:' prefix)"
    return text.lower(), None


def report_identity_problems(report: dict, expected_sha256: str) -> list[str]:
    """Why the returned report cannot be bound to the frozen generated deck.

    Root-input identity is ``environment.netlist_sha256`` (bare hex) and/or
    ``provenance.input.content_hash`` (``sha256:``-prefixed); at least one must
    be present, all present ones must be valid and agree, and the value must
    equal ``expected_sha256``. ``provenance.deck.content_hash`` names the PDK
    model deck, never the simulation deck, and is deliberately ignored.
    Returns problems; never raises on malformed report data.
    """
    env = report.get("environment") if isinstance(report, dict) else None
    prov = report.get("provenance") if isinstance(report, dict) else None
    inp = prov.get("input") if isinstance(prov, dict) else None
    fields = []
    if isinstance(env, dict) and "netlist_sha256" in env:
        fields.append(("environment.netlist_sha256", env["netlist_sha256"]))
    if isinstance(inp, dict) and "content_hash" in inp:
        fields.append(("provenance.input.content_hash", inp["content_hash"]))
    if not fields:
        return ["report carries no root-input identity (environment.netlist_sha256 / "
                "provenance.input.content_hash): cannot bind it to the frozen deck"]
    probs: list[str] = []
    seen: dict[str, str] = {}
    for label, value in fields:
        norm, why = _norm_sha256(value, label)
        if why:
            probs.append(why)
        else:
            seen[label] = norm
    if probs:
        return probs
    if len(set(seen.values())) > 1:
        return ["report root-input identity fields disagree: " + "; ".join(f"{k}={v}" for k, v in seen.items())]
    want, why = _norm_sha256(expected_sha256, "expected deck sha256")
    if why:
        return [why]
    got = next(iter(seen.values()))
    if got != want:
        return [f"report was produced from a different deck: root-input sha256 {got[:12]} "
                f"differs from the frozen deck's {want[:12]}"]
    return []


def klt_version() -> str | None:
    """The local `klt --version`, or None if klt is absent/unreadable/slow.

    The single probe that fills a plan's ``submitting_klt_version`` -- the
    field :func:`provenance_problems` below compares against what actually
    ran. One copy so the request builders cannot disagree about what that
    field means.
    """
    try:
        out = subprocess.run(["klt", "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return out.split()[-1] if out else None


def provenance_problems(report: dict, plan: dict | None, *, require_remote: bool = True) -> list[str]:
    """Why the report's provenance cannot back the plan that requested it.

    ``plan`` carries what the submitting side knew (``submitting_klt_version``);
    the report carries what ran. Missing or inconsistent versions are problems
    (the batch image can lag the submitting client and silently ignore request
    options), never silently accepted.
    """
    probs: list[str] = []
    env = report.get("environment") or {}
    remote = env.get("remote") or {}
    prov = report.get("provenance") or {}
    if require_remote:
        if not remote:
            probs.append("report has no environment.remote: not a fleet run")
        else:
            if remote.get("runner_compatibility") != COMPAT_OK:
                probs.append(
                    f"fleet runner klt compatibility is {remote.get('runner_compatibility')!r} "
                    f"(runner {remote.get('runner_klt_version')!r}, client {remote.get('client_klt_version')!r}); "
                    f"required {COMPAT_OK!r}"
                )
            if not remote.get("runner_klt_version"):
                probs.append("worker (runner) klt version not recorded")
            if not remote.get("client_klt_version"):
                probs.append("submitting (client) klt version not recorded")
    if not prov.get("klt_version"):
        probs.append("report provenance.klt_version missing")
    sub = (plan or {}).get("submitting_klt_version")
    client = remote.get("client_klt_version") or prov.get("klt_version")
    if sub and client and sub != client:
        probs.append(f"submitting klt version {sub!r} in the plan differs from the report's {client!r}")
    return probs


#: The per-request files a plan freezes: plan key -> (file in the work dir, what
#: the "differs" problem calls it).
_FROZEN_FILES = {"deck_sha256": ("body.spice", "deck"), "request_sha256": ("request.json", "request.json")}


def _frozen_problems(on_disk: dict[str, str], name: str, frozen: str | None, key: str) -> list[str]:
    """Why request ``name``'s frozen file cannot be shown to be the bytes the plan froze.

    ``on_disk`` maps request name -> the file's exact text as found in the work
    dir; ``frozen`` is the plan's ``key`` for it. Three distinct problems, never
    one: the plan froze no hash, the file is absent, or its bytes differ."""
    fname, label = _FROZEN_FILES[key]
    if not frozen:
        return [f"request {name!r}: plan has no {key} to verify {fname} against"]
    if name not in on_disk:
        return [f"request {name!r}: {fname} missing, cannot verify it against the plan"]
    if sha256_bytes(on_disk[name].encode()) != frozen:
        return [f"request {name!r}: {label} sha256 differs from the plan (edited after generation?)"]
    return []


def hash_problems(plan: dict, *, dut_sha: str | None = None, tb_sha: str | None = None,
                  manifest_sha: str | None = None, decks: dict[str, str] | None = None,
                  requests: dict[str, str] | None = None) -> list[str]:
    """Hash mismatches between what the plan froze and what is on disk now.

    One contract for every argument: ``None`` skips that check (a caller
    without that artifact, or without a work dir); anything else is compared
    against the plan and never defaulted from it. ``dut_sha``, ``tb_sha`` and
    ``manifest_sha`` are the sha256 of the DUT file, the testbench netlist and
    ``tb.json`` on disk. ``decks`` maps request name -> text of the
    ``body.spice`` actually in the work dir (what the fleet was handed) and
    ``requests`` maps request name -> exact text of its ``request.json``; when
    either dict is supplied -- ``{}`` included, which is what :func:`load_work`
    returns when every file is absent -- every planned request must carry its
    frozen hash, be present in the dict, and hash-match it."""
    probs = []
    if dut_sha is not None and plan.get("dut", {}).get("sha256") != dut_sha:
        probs.append(f"DUT sha256 {dut_sha[:12]} differs from the plan's {str(plan.get('dut', {}).get('sha256'))[:12]}")
    if tb_sha is not None and plan.get("tb_netlist_sha256") != tb_sha:
        probs.append("testbench netlist changed since the request was generated")
    if manifest_sha is not None and plan.get("manifest_sha256") != manifest_sha:
        probs.append("tb.json changed since the request was generated")
    for r in plan.get("requests", []):
        if decks is not None:
            probs += _frozen_problems(decks, r["name"], r.get("deck_sha256"), "deck_sha256")
        if requests is not None:
            probs += _frozen_problems(requests, r["name"], r.get("request_sha256"), "request_sha256")
    return probs


# --------------------------------------------------------------------------
# evidence-minting scaffolding shared by the ingestors (issue #301)
# --------------------------------------------------------------------------


def remote_job_id(report: dict) -> str:
    """The fleet job id of a report (``environment.remote.job_id``), or ``unknown``."""
    return str(((report.get("environment") or {}).get("remote") or {}).get("job_id") or "unknown")


def generic_point_results(tb: dict, plan: dict, report: dict | None, request: str = "run") -> tuple[list, list[str]]:
    """Map one fleet report of a ``tb.json``-driven bench to harness ``PointResult``s.

    -> (results, problems). One result per expected unit of ``plan['requests']``
    entry ``request``, in plan order, never omitted: a unit that is absent or
    whose klt execution cannot be trusted is ``status="error"`` / ``"failed"``,
    one lacking a finite measurement is ``"failed"`` with ``missing`` set, and
    every non-ok message names the corner and the fleet job id. Report-level
    problems (no report, duplicate/unexpected ids, deck identity, runner
    incompatibility, version mismatch) are returned too and downgrade every
    otherwise-ok point to ``"failed"``: evidence ends INCOMPLETE, never PASS.
    Nothing here runs a simulation, so there is no local fallback.

    The report is read by :func:`collect_request` -- the same provenance, deck
    identity and completeness rules, and the same parsed-corner lookup, as the
    spec and load ingestors (#644). This adapter only maps its lists onto
    ``PointResult``s; it validates nothing of its own.
    """
    from harness import corners as hc
    from harness.runner import PointResult

    entry = next(r for r in plan["requests"] if r["name"] == request)
    required = list(entry["measurements"])
    by_name = {c.name: c for c in hc.resolve_corners(tb["corners"])}
    points, missing, failed, problems, corners_of = collect_request(plan, entry, report)
    if report is None:
        problems = [f"request {request!r}: no report.json (batch submit failed or result not fetched)"]
    miss = {k[1:]: why for k, why in missing}
    fail = {k[1:]: why for k, why in failed}
    job = remote_job_id(report) if report is not None else "unknown"
    out = []
    for i, k in enumerate(_expected_keys(entry)):
        process, supply, temp = k
        label = f"{process}/{'novdd' if supply is None else f'{supply:.3f}V'}/{temp:g}C"
        pt = hc.PvtPoint(by_name[process], temp, tb["nominal_supply_v"] if supply is None else supply, index=i)
        tag = f"[fleet job {job}] corner {label}"
        corner = corners_of.get((request, k), {})
        if k in fail:
            st = "error" if corner.get("status") == "error" else "failed"
            out.append(PointResult(pt, st, message=f"{tag}: {fail[k]}", diagnostic=fail[k]))
        elif k in miss:
            vals = {m["name"]: m["value"] for m in corner.get("measurements", [])
                    if is_finite_number(m.get("value"))}
            out.append(PointResult(pt, "error" if not corner else "failed", measurements=vals,
                                   missing=[n for n in required if n not in vals], message=f"{tag}: {miss[k]}"))
        elif problems:
            out.append(PointResult(pt, "failed", measurements=points[k],
                                   message=f"{tag}: report not trusted: {'; '.join(problems)}"[:400]))
        else:
            out.append(PointResult(pt, "ok", measurements={n: points[k][n] for n in required}))
    return out, problems


def fmt_num(x, n: int = 6) -> str:
    """Record-table number: ``-`` for None, else ``n`` significant digits."""
    return "-" if x is None else f"{x:.{n}g}"


def load_work(work: Path) -> tuple[dict, dict, dict, dict]:
    """Read a fleet work dir: ``(plan, reports, decks, requests)``.

    ``reports`` are parsed ``<request>/report.json``, ``decks`` the
    ``body.spice`` text, ``requests`` the raw ``request.json`` text; each is
    keyed by request name and omits requests whose file is absent."""
    work = Path(work)
    plan = json.loads((work / "plan.json").read_text())
    reports, decks, requests = {}, {}, {}
    for r in plan.get("requests", []):
        d = work / r["name"]
        if (d / "report.json").exists():
            reports[r["name"]] = json.loads((d / "report.json").read_text())
        if (d / "body.spice").exists():
            decks[r["name"]] = (d / "body.spice").read_text()
        if (d / "request.json").exists():
            requests[r["name"]] = (d / "request.json").read_text()
    return plan, reports, decks, requests


def begin_evidence(exp_dir: Path, *, repo: Path, git=None, stamp: datetime | None = None):
    """Start minting a record: provenance, a fresh record-id, its UTC stamp
    and the ``corners/<record>`` path. Returns ``(record, stamp, cdir, git)``.

    The caller must already have refused (ValueError, nothing written) on its
    own condition -- ``result["problems"]`` or an INCOMPLETE grid -- before
    calling this, so a refused run never allocates a record-id."""
    from harness import report as hreport

    git = git or hreport.git_provenance(repo)
    record = hreport.allocate_record_id(repo, exp_dir / "records", when=stamp, git=git)
    st = datetime.strptime(record[:15], "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc)
    return record, st, exp_dir / "corners" / record, git


def copy_request_artifacts(
    work: Path, cdir: Path, names, reports: dict, *, compact_reports: bool = False, require_reports: bool = False
) -> None:
    """Copy ``plan.json`` and, per request name, ``request.json`` ->
    ``request-<name>.json`` and the report -> ``report-<name>.json`` into
    ``cdir``. Reports are re-serialised (indent 2, or compact when
    ``compact_reports``); a missing report is skipped unless
    ``require_reports`` (then KeyError)."""
    cdir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(work / "plan.json", cdir / "plan.json")
    for name in names:
        shutil.copyfile(work / name / "request.json", cdir / f"request-{name}.json")
        if name in reports or require_reports:
            text = (json.dumps(reports[name], separators=(",", ":")) if compact_reports
                    else json.dumps(reports[name], indent=2))
            (cdir / f"report-{name}.json").write_text(text + "\n")


# --------------------------------------------------------------------------
# per-request collection and record-tail formatting shared by the ingestors (#586)
# --------------------------------------------------------------------------


def _expected_keys(r: dict) -> list[tuple]:
    sup = r.get("supply_v")
    return [(p, None if (s is None and sup is None) else round(sup if s is None else s, 4), t) for p, s, t in r["expected_units"]]


# klt writes a corner id's supply with three decimals (``3.119V``) while a planned rail can carry a
# fourth (3.1185 V). A reported rail names a planned one only when it is exactly that rail's
# three-decimal rendering (``format(v, '.3f')``, the formatter klt uses) -- a voltage klt's formatter could never have emitted for the
# rail (3.3004 V, or 3.118 V for 3.1185 V) stays its own, unexpected key -- and only when exactly one
# planned rail of the same process and temperature renders that way.
def _legacy_render(v: float) -> float:
    return float(format(v, ".3f"))


_ID_SUPPLY_TOL = 1e-9


def _unit_key(r: dict):
    sup = r.get("supply_v")
    expected = set(_expected_keys(r))

    def key_of(cid: str):
        p, s, t = parse_klt_corner_id(cid)
        s = sup if s is None else s
        if s is None:
            return (p, None, t)
        key = (p, round(s, 4), t)
        if key in expected:
            return key
        near = [e for e in expected if e[0] == p and e[2] == t and e[1] is not None and abs(_legacy_render(e[1]) - s) <= _ID_SUPPLY_TOL]
        return near[0] if len(near) == 1 else key  # ambiguous or unplanned: stays its own (unexpected) key

    return key_of


def collect_request(plan: dict, req: dict, rep: dict | None, *, require_remote: bool = True) -> tuple:
    """Collect one planned request's report into an ingestor's result lists.

    The per-request half of every deterministic-corner ingestor's ``assess``
    (`fleet_ingest.assess_bench`, `load_ingest.assess`) and of the generic bench
    adapter (:func:`generic_point_results`), so a provenance, deck-identity or
    completeness change is made once. ``req`` is the plan's request entry,
    ``rep`` its parsed ``report.json`` -- or None when none came back.

    -> (points, missing, failed, problems, corners_of)

    points    : :func:`collect_units`' finite measurements keyed by unit key
                (``{}`` without a report).
    missing   : ``[(('name', *unit key), why)]`` absent / non-finite units, or
                every expected unit of a request without a report.
    failed    : the same shape, units whose execution is untrusted.
    problems  : run-level defects, each prefixed ``"<name>: "`` -- provenance,
                then deck identity, then report-level completeness.
    corners_of: ``{('name', unit key): corner}`` for every *parseable* corner,
                expected or not, for the caller's waveform / log lookups --
                :func:`collect_units`' own ``rows`` keyed by request name,
                never a second walk of the report.

    A unit key is ``(process, supply, temp)`` with the supply taken from the
    corner id, or from the request's ``supply_v`` for a ``novdd`` id."""
    name = req["name"]
    expected = _expected_keys(req)
    key_of = _unit_key(req)
    missing: list = []
    failed: list = []
    problems: list[str] = []
    corners_of: dict[tuple, dict] = {}
    if rep is None:
        missing += [((name,) + k, "no report.json for this request") for k in expected]
        return {}, missing, failed, problems, corners_of
    problems += [f"{name}: {p}" for p in provenance_problems(rep, plan, require_remote=require_remote)]
    problems += [f"{name}: {p}" for p in report_identity_problems(rep, req.get("deck_sha256"))]
    pts, mi, fa, pr, rows = collect_units(rep, expected, req["measurements"], key_of)
    missing += [((name,) + k, why) for k, why in mi]
    failed += [((name,) + k, why) for k, why in fa]
    problems += [f"{name}: {x}" for x in pr]
    corners_of = {(name, k): c for k, c in rows.items()}
    return pts, missing, failed, problems, corners_of


def execution_line(name: str, rep: dict) -> str:
    """The record's ``- Fleet execution`` link bullet for one request's report:
    provider / job / instance / lifecycle / state / exit as klt recorded them
    under ``environment.remote``, or NOT RECORDED when it did not."""
    remote = (rep.get("environment") or {}).get("remote") or {}
    if remote:
        return (f"  - Fleet execution `{name}`: {remote.get('provider')} job `{remote.get('job_id')}`, "
                f"{remote.get('instance_type')} ({remote.get('lifecycle')}), state {remote.get('state')}, "
                f"exit {remote.get('exit_code')}")
    return f"  - Fleet execution `{name}`: NOT RECORDED in the report (`environment.remote` absent)"


def incomplete_lines(result: dict, corner_id_fn) -> list[str]:
    """The record's INCOMPLETE breakdown: every missing unit, failed unit,
    invalid corner and run-level problem, in that order -- nothing that kept
    a run from completing is dropped from its record. ``corner_id_fn`` renders
    a grid key (``fleet_ingest.corner_id``) for the invalid list."""
    L = ["  - **INCOMPLETE.**"]
    for k, why in result["missing"]:
        L.append(f"    - missing {k}: {why}")
    for k, why in result["failed"]:
        L.append(f"    - failed {k}: {why}")
    for k, why in result["invalid"].items():
        L.append(f"    - invalid `{corner_id_fn(k)}`: {why}")
    for p in result["problems"]:
        L.append(f"    - problem: {p}")
    return L


def record_footer_lines(reports: dict, plan: dict, stamp: datetime, issue, supersedes, git, *, writer: str,
                        dirty_clause: str = "the frozen decks, not the tree, are the evidence") -> list[str]:
    """The record's tail, from the ``Fleet execution`` bullets to the end: the
    per-request fleet links (:func:`execution_line`), timestamp / author,
    supersedes, the ``## Environment`` block (per-report klt / engine / PDK,
    the plan's submitting klt, the git state) and the append-only footer.

    ``writer`` is the ingestor's repo path the footer names. ``dirty_clause``
    completes the dirty-git parenthetical -- what the record says the
    evidence is in place of the tree: the default, or the singular
    ``"the frozen deck, not the tree, is the evidence"`` on a bench that
    freezes one deck."""
    L: list[str] = []
    add = L.append
    for name, rep in reports.items():
        add(execution_line(name, rep))
    add(f"- **Timestamp / author**: {stamp:%Y-%m-%dT%H:%M:%SZ}, agent-builder (issue #{issue})")
    add(f"- **Supersedes**: {supersedes or '(none)'}")
    add("")
    add("## Environment")
    add("")
    for name, rep in reports.items():
        remote = (rep.get("environment") or {}).get("remote") or {}
        prov = rep.get("provenance") or {}
        env = rep.get("environment") or {}
        add(f"- `{name}`: submitting klt {remote.get('client_klt_version')}, worker klt {remote.get('runner_klt_version')} "
            f"(compatibility: {remote.get('runner_compatibility')}); report provenance klt {prov.get('klt_version')}; "
            f"engine {env.get('engine')} {env.get('engine_version')}; PDK {(prov.get('pdk') or {}).get('name')} "
            f"({(prov.get('pdk') or {}).get('version')})")
    add(f"- plan submitting klt: {plan.get('submitting_klt_version')}")
    if git:
        add(f"- git: `{git.get('commit', git.get('short'))}` on `{git.get('branch')}`"
            f"{(' (dirty working tree at ingest; ' + dirty_clause + ')') if git.get('dirty') else ''}")
    add("")
    add("---")
    add("")
    add(f"Written by `{writer}`. Append-only: never edit or delete this file -- a re-run or "
        "correction mints a new record-id and points back here via **Supersedes** (see `sim/README.md`).")
    add("")
    return L
