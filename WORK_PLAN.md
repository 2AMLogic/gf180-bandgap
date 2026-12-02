# Work Plan

This roadmap is generated from the current GitHub label state by the Loom Guide role.

<!-- guide:plan-body:start -->
_Generated: 2026-12-02T05:50:33Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

- **#594**: chore(loom): resync installed Loom to v0.20.69 *(held: champion merge-risk hold)*
- **#595**: Bump Repo Skills 0.26.1 -> 0.27.3 *(held: champion merge-risk hold)*

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

_None._

## Important

`loom:important`; taken before unlabelled work.

- **#203**: DR-0007 phase A: measure array ratio and finalize schematic PVT evidence
- **#204**: DR-0007 phase B: regenerate layout and record pinned extracted verification *(held)*
- **#239**: DR-0007: execute final-DUT fleet suite and mismatch evidence run *(held)*

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

_None._

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

_None._

## In Progress

Issues currently being built (`loom:building`).

- **#597**: Share fleet request-builder helpers in fleet_common and drop dead read_waveform

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

_None._

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides).

- **#594**: chore(loom): resync installed Loom to v0.20.69 *(held: champion merge-risk hold)*
- **#595**: Bump Repo Skills 0.26.1 -> 0.27.3 *(held: champion merge-risk hold)*

## Proposed

Issues carrying `loom:curated`.

- **#87**: Layout's 4x unit-PNP array for core.Q2 gives an effective dVBE ratio of 4.03, not the schematic's 3.63 — floorplan 4.1 asserts the opposite *(curated)* *(held)*
- **#203**: DR-0007 phase A: measure array ratio and finalize schematic PVT evidence *(curated)*
- **#239**: DR-0007: execute final-DUT fleet suite and mismatch evidence run *(curated)* *(held)*
- **#308**: ci: fail when committed bandgap_top.gds differs from generate.py output *(curated)* *(held)*
- **#358**: T1 item 11: declare ERC well/substrate ties now that klayout-tools#2169 is fixed, then cite item 11 *(curated)* *(held)*

## Proposed (Architect / Hermit)

- **#540**: Draw bandgap device rows once and reuse their terminal positions *(hermit)* *(held)*
- **#564**: Remove the default PNP emitter area from extracted DUT generation *(hermit)* *(held)*

## Epics

- **#94**: Track the gap to T1 sim-validated (klayout-tools design-evidence tiers) *(held)*
- **#202**: Q2 array (DR-0007): corner-covered PVT re-run, R1 re-null, extracted re-run on pinned klt *(held)*
- **#203**: DR-0007 phase A: measure array ratio and finalize schematic PVT evidence

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 2 |
| Very important | 0 |
| Important | 3 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 0 |
| In Progress (`loom:building`) | 1 |
| Held, no other bucket | 11 |
| PRs awaiting review | 0 |
| Approved PRs awaiting merge | 2 |
| Curated | 5 |
| Architect / Hermit proposals | 2 |
| Active epics | 3 |
<!-- guide:plan-body:end -->
