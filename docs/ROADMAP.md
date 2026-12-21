# Roadmap

gf180-bandgap is a 1.20 V bandgap voltage reference on the open gf180mcu PDK (3.3 V flavor), designed and verified
end to end by AI agents on the open-source analog flow (xschem, ngspice, klayout-tools), and built to turn every
tool gap it hits into a generic upstream klayout-tools issue ([`README.md`](../README.md),
[`CLAUDE.md`](../CLAUDE.md)). The deliverable it is driving toward is a block whose ratified spec table is met
with committed evidence and whose T1 sim-validated checklist grades 11 of 11 under the pinned `klt signoff`, on a
layout regenerated from the DR-0007 schematic (#94, #202). Today that grade is 5 of 11, no measured silicon
exists and no tapeout is scheduled.

Status as of 2026-12-21, `main` @ `66b367a4`.

This file says where the block is going and why. Live label state is in [`WORK_PLAN.md`](../WORK_PLAN.md)
(generated); the graded verdict of record is the newest file under [`signoff/reports/`](../signoff/reports/).
Where this file and either of those disagree, they win.

## Where it stands

**Spec.** Ratified 2026-07-31 (DR-0003) and amended by DR-0007 (Q2 as a 4x unit-PNP array, R2 rescaled; ratified
2026-10-02). The area row carries the `< 0.066 mm²` interim ceiling of DR-0006, whose own status in
[`spec/README.md`](../spec/README.md) is still `proposed`. Three rows are still TBD by ratification itself: PSRR
load condition, output-noise threshold and the load row.

**Schematic, post-DR-0007.** The array ratio was measured (#208), R2/R1 retuned (#209) and the embedded benches
synchronized (#210). The final-DUT evidence run is indexed in
[`sim/suite/fleet-evidence-239.md`](../sim/suite/fleet-evidence-239.md): TC, mismatch Monte Carlo (N=300), PSRR,
line regulation, startup and Iq all have records, the combined two-legged accuracy verdict passes 81/81 corners,
and the roll-up `sim/suite/summaries/20261016-015258-1c4f2a2.md` reports all 6 indexed spec lines passing. It is
**not** a final schematic signoff, for two reasons:

- **`par_r` model risk.** The resistor-mismatch x2 sensitivity case puts 3 of 27 corners outside the window at
  125 C. [DR-0008](../spec/decision-records/0008-par-r-mismatch-model-risk-successor.md) (merged 2026-11-23, PR
  #387, status `proposed`, both review keys posted) qualifies that result: three treatments of the measured
  variance excess give a first crossing between k = 1.68 and k = 2.18, one of them with no crossing at x2. It
  accepts nothing as validated. [`sim/par-r-validation-plan.md`](../sim/par-r-validation-plan.md) is the plan; no
  step of it has been run.
- **Diagnostic benches.** The six benches that embed the core have not been re-run on the final DUT
  ([`sim/diagnostic-bench-fleet-plan.md`](../sim/diagnostic-bench-fleet-plan.md), #362).

**Layout.** The committed `layout/bandgap_top/bandgap_top.gds` (`sha256:e2004ef6…`) predates DR-0007. It is
DRC-clean and LVS-matched in the `20261117-*` reports, which name that hash as their input and are the ones
[`signoff/block-manifest.json`](../signoff/block-manifest.json) cites for items 3 and 4. Their provenance records
a klt 0.9.3 development build; the pinned klt 0.8.0 `klt signoff` grades both items met on them. Its ERC supply
and tie run is clean with a committed tie negative control (reports `20261120-*`, klt 0.8.0,
[`layout/erc/README.md`](../layout/erc/README.md)). The `20261028-*` DRC and LVS reports name an earlier GDS
(`sha256:97944732…`) and do not describe the committed file. None of these reports certifies the amended
schematic. The last extracted-netlist comparison,
[`sim/postlayout-delta.md`](../sim/postlayout-delta.md), pairs August records and shows the output-reference and
TC rows failing post-layout. The drawn area is 0.06492 mm² ([`layout/bandgap_top/AREA.md`](../layout/bandgap_top/AREA.md)).

**T1 sim-validated, graded.** `signoff/reports/20261120-210546-e0893ec.signoff.json` (klt 0.8.0) is still the
newest report: **5 of 11 items met**.

| Item | State | What moves it |
|---|---|---|
| 1 Design sources | unmet, no evidence | #393, after #204 |
| 2 Layout | unmet, no evidence | #394, after #204 |
| 3 DRC clean | met | re-cut by #204 |
| 4 LVS clean | met | re-cut by #204 |
| 5 Corner verification | unmet, no evidence | #395, after #239 and #204; needs the TBD rows ratified |
| 6 Monte Carlo | unmet, no evidence | #396, after #239 |
| 7 Post-layout | unmet, no evidence | #357 (`klt pex` report), after #204 |
| 8 Characterization report | unmet, no evidence | #397, after #395 |
| 9 Testbenches shipped | met | |
| 10 Repo hygiene | met | |
| 11 Power delivery | met (against the pre-DR-0007 layout) | re-cut by #204 (#358 step 3) |

The tracking epic is #94; the DR-0007 chain is #202 (phase A #203, phase B #204).

**Since the 2026-11-13 roadmap.** All four items it listed under Now landed: DR-0008 merged as proposed, the
`signoff/README.md` disclosures and the Chipalooza proposal were re-cited on 2026-11-13 against the `20261028-*`
reports the manifest cited then, and the ERC tie run was recorded and then cited as item 11. The re-citation is
stale again. The GDS was regenerated on 2026-11-17 (#504) and the manifest moved to the `20261117-*` reports,
but both documents still point readers to the October DRC and LVS reports, and the proposal still calls
`sha256:97944732…` the current GDS. Re-citing them is filed as #663 (triage). The rest of the period's merges
hardened the harness and the lint gates (shared fleet-ingest paths, one corner-id grammar, fail-closed checks, a
via-landing guard on the GDS, the README layout preview). None of it moved the T1 grade, and none could: every
remaining item sits behind #239.

## Now

**The tracker has no Builder-ready issue** ([`WORK_PLAN.md`](../WORK_PLAN.md): Ready, none). The head of the
queue is three operator decisions, not agent work. They are listed under
[Open direction questions](#open-direction-questions):

1. **Ratify or reject DR-0008** and record the final `par_r` risk disposition on #239. The operator reserved
   both when releasing PR #387 for merge (2026-11-23), and kept `loom:operator` on #239 for it (2026-10-24).
2. **Authorize, or decline, steps of the `par_r` validation plan.** Each step needs its own authorization
   (`sim/par-r-validation-plan.md`).
3. **Authorize, or decline, the diagnostic-bench adapters and reruns.** The 2026-10-19 ruling on #239 approved
   the plan (#362) only, and keeps that evidence a dependency of #239 and #211.

## Next

In dependency order once #239 moves.

- **Close phase A** (#211, then #203). Done when the final schematic records and the required
  diagnostic/reference reruns are cross-linked and #203's acceptance list is met without touching a ratified
  limit.
- **Item 6, #396** (`klt yield` report with a negative control). It depends on #239 only, so it can proceed once
  #239 clears and does not wait on the layout regeneration.
- **Phase B, #204**: regenerate the GDS and LVS reference from the final sizing, re-run DRC and both LVS engines
  on the pinned toolchain, re-extract, and run the extracted PVT suite. Follows #203. Done when new reports
  and records exist for the regenerated layout and the manifest pins move with them. This is also what answers
  #87.
- **After #204, in any order:** #393 (attest item 1), #394 (item 2 envelope), #357 (item 7 `klt pex` report),
  #358 (re-cite item 11 on the regenerated GDS), and PR #313 / #308 (CI check that the committed GDS equals
  `generate.py` output).
- **After #239 and #204:** #395 (item 5 as `klt sim` envelopes). #397 (item 8 generic envelope) follows #395.

## Later

Direction, each with the question that has to be answered first.

- **The three TBD spec rows.** The evidence and one ranked question per row are in
  [`spec/tbd-row-evidence.md`](../spec/tbd-row-evidence.md); its follow-up map lists the decision records and
  benches that follow each answer. Item 5 cannot grade `met` until these rows are ratified and covered.
- **Post-layout accuracy and TC.** Question: does the DR-0007 array and the regenerated layout close the
  extracted Vref/TC failure recorded in `sim/postlayout-delta.md`? Only #204's extracted run answers it.
- **Area.** Question: what does the regenerated layout measure against the DR-0006 interim ceiling, and what
  limits it? Re-measure in `layout/bandgap_top/AREA.md` after #204.
- **Amplifier slot.** The block keeps its in-tree `bandgap_amp`; `reuse.lock.json` carries the sibling
  `2AMLogic/gf180-opamp` at status `evaluate`, and
  [`design/amplifier-allocation-answers.md`](../design/amplifier-allocation-answers.md) states the offset
  allocation any amplifier in the slot must meet. No issue here proposes a swap.
- **Silicon.** `measurements/` is empty and no tapeout is scheduled. The block is proposed as a Chipalooza
  Challenge #5 catalog entry ([`docs/chipalooza/challenge-5-proposal.md`](chipalooza/challenge-5-proposal.md)).

## Blocked and waiting

- **#239** (`loom:operator`, `loom:blocked`): final execution and signoff wait on the independent `par_r` risk
  disposition and on the diagnostic/reference reruns. #211, #203, #204 and every T1 item issue wait on it.
- **#94, #202**: tracking epics, parked on #203 and on their open children.
- **#87**: answered only by #204's regenerated layout.
- **#353**: removing `layout/netlist/verify_mim_routing.py` is parked; the coverage audit found no replacement
  for its negative checks, and the choice between a GDS-fixture test and keeping it on demand is the operator's.
- **PR #313** (closes #308): held until #204 lands; it carries `loom:changes-requested` and a CI failure.
- **PR #198** (Renovate config): open since 2026-09-21 with no review label.
- **#214**: no Python interpreter in the auditor runtime; a host capability request, not repository work.

## Not planned

- Relaxing a ratified limit to make a result pass (`CLAUDE.md`; spec changes go through a decision record).
- Local multi-point simulation grids on shared workers (refused by the harness since PR #429,
  [`sim/harness/README.md`](../sim/harness/README.md)) and evidence minted by CI (README, Continuous
  integration).
- Editing or deleting existing evidence records; `sim/` and `signoff/reports/` are append-only.
- Accepting another process's coefficient, or a larger N, as `par_r` validation by itself
  (`sim/par-r-validation-plan.md`, citing DR-0008 Decision 2).
- Long-term drift: not specified for this block (README spec table).
- A 5 V flavor in wave 1 (DR-0002; it stays a stretch row in the README table).

## Open direction questions

For the operator. The repository does not answer these, and the first three hold every remaining T1 item.

1. Is DR-0008 ratified or rejected as written, and what is the final `par_r` risk disposition on #239: accept the
   risk as bounded, which clears the resistor-model hold only, or require validation evidence first? Either way,
   schematic signoff still needs the diagnostic/reference reruns or an explicit change to their scope (question
   3). The 2026-10-19 rulings on #239 keep the two decisions separate.
2. Which steps of `sim/par-r-validation-plan.md` are authorized: the no-spend reading steps S1 and S2, the vendor
   question S3, the new simulation S4?
3. Are the adapters and fleet reruns for the six diagnostic benches (#362) authorized, or is that evidence
   waived or narrowed as a dependency of #239 and #211?
4. For the three TBD spec rows, is the output buffered or explicitly unbuffered, at what load is PSRR graded, and
   what is the noise threshold (`spec/tbd-row-evidence.md`)? Should these be decided now, in parallel with #239,
   or after phase B?
5. Once T1 grades 11 of 11, is measured silicon a goal for this block (the README names a path "from spec to
   measured silicon" and proposes a Chipalooza entry, yet no tapeout is scheduled), or does the block stop at
   T1?
