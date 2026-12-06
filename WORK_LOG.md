# Work Log

Chronological record of recently merged pull requests and closed issues, maintained by the Loom Guide role. Newest entries appear first.

## Archives

- [2026-10](work_log/WORK_LOG_2026-10.md)
- [2026-09](work_log/WORK_LOG_2026-09.md)

## Entries

### 2026-12-06

- **PR #636**: feat: publish a rolling layout preview and show it in the README

### 2026-12-05

- **PR #637**: chore(loom): resync installed Loom to v0.20.92
- **PR #635**: Bump Repo Skills 0.27.4 -> 0.27.8

### 2026-12-04

- **PR #633**: chore(loom): resync installed Loom to v0.20.87
- **PR #630**: Bump Repo Skills 0.27.3 -> 0.27.4
- **PR #628**: refactor: place bandgap_top rows once, reusing terminal positions
- **Issue #540** (closed): Draw bandgap device rows once and reuse their terminal positions
- **PR #625**: chore(loom): resync installed Loom to v0.20.84

### 2026-12-03

- **PR #622**: test: move fixed-bench fleet failure tests out of Fails
- **Issue #621** (closed): Run the five fixed-bench fleet failure tests only once
- **PR #620**: refactor(sim): share one measurement-line parser between runner, suite and fleet ingest
- **Issue #619** (closed): Share ngspice scalar parsing between the PVT runner and suite replay

### 2026-12-02

- **PR #613**: fix: require measured emitter area for each extracted PNP
- **PR #611**: test: isolate fleet ingest failures by bench
- **Issue #564** (closed): Remove the default PNP emitter area from extracted DUT generation
- **Issue #609** (closed): Remove the generator that interrupts fleet subtests after the first failure
- **PR #603**: fix: import fleet_common under one module name in the klt request tools
- **PR #595**: Bump Repo Skills 0.26.1 -> 0.27.3
- **Issue #600** (closed): fleet_common is loaded twice (fleet_common + tools.fleet_common) in one process
- **PR #599**: refactor: share klt request-builder boilerplate in fleet_common
- **Issue #597** (closed): Share fleet request-builder helpers in fleet_common and drop dead read_waveform

### 2026-11-30

- **PR #585**: chore(loom): resync installed Loom to v0.20.59
- **PR #588**: refactor: share request collection and record tails in fleet_common
- **Issue #586** (closed): Share per-request report collection and record footer formatting in fleet_common
- **Issue #589** (closed): Guide docs tick emits a WORK_PLAN receipt that fails the #15220 gate (wrong hash span + trailing prose)

### 2026-11-28

- **PR #574**: chore(loom): resync installed Loom with config tier fixes
- **Issue #568** (closed): create-pr.sh exits 126: config resolver passes the private defaults tier as one jq argument

### 2026-11-26

- **Issue #578** (closed): Share the pair statistics loop in the MOS and PNP mismatch benches
- **PR #579**: refactor: share the mismatch pair-statistics loop in harness.stats
- **Issue #575** (closed): Reuse validated Q2 corner IDs when writing logs so incomplete reports are saved
- **PR #576**: fix: write Q2 corner logs from validated report rows
- **Issue #570** (closed): Unify waveform readers so a malformed row yields an incomplete fleet verdict
- **PR #572**: fix: isolate malformed fleet waveforms to their corners
- **Issue #566** (closed): Use one corner log filename parser for evidence lint and suite analysis
- **PR #567**: fix(sim): use one corner-id grammar for evidence lint and suite

### 2026-11-25

- **Issue #561** (closed): Pass Monte Carlo record metadata per run and remove the mutable RUN_CONTEXT
- **PR #562**: sim: pass MC record metadata per run, drop the mutable RUN_CONTEXT

### 2026-11-24

- **Issue #559** (closed): test_block_netlists pins literal lint step numbers (== 6/11), the brittleness that broke test_lint_args
- **PR #560**: test: anchor lint block-netlists step extraction on step name
- **Issue #475** (closed): Refresh the GF180 block netlists and lint all four against bandgap_top.spice
- **PR #558**: Refresh stale block netlists and lint all four against bandgap_top.spice

### 2026-11-23

- **Issue #535** (closed): Reuse the suite evaluator for post-layout deltas so missing measurements cannot pass
- **PR #536**: fix(sim): judge post-layout deltas with the suite evaluator so missing measurements read NO DATA
- **Issue #477** (closed): Deduplicate the startup ramp deck: 183 lines declared byte-identical across sim/startup and sim/startup-slow-ramp, with nothing enforcing it
- **PR #557**: feat: hash-enforce byte-identity of the fast/slow startup ramp decks
- **Issue #527** (closed): Share the Monte Carlo sample-grouping loop used by the combined accuracy report
- **Issue #533** (closed): Consolidate suite report writers to preserve same-second reruns
- **PR #542**: fix: keep same-second markdown report reruns via an exclusive writer
- **Issue #531** (closed): Reuse fleet corner validation in the Q2 PNP array bench
- **PR #538**: refactor: collect Q2 array corners with the shared fleet collector
- **Issue #539** (closed): Remove the empty-index fallback from artifact manifest validation
- **PR #541**: fix: fail artifact-manifest check on git inventory errors
- **Issue #386** (closed): Prepare the revised par_r resistor-mismatch model-risk assessment and validation plan (part of #239)
- **PR #387**: docs: propose DR-0008 par_r model-risk successor and validation plan

### 2026-11-22

- **Issue #555** (closed): tc_ingest: --dut-label overrides the provenance class it is classified from
- **PR #556**: fix: classify tc_ingest provenance from the --dut path, not the record label
- **Issue #553** (closed): Derive DUT Netlist provenance through one function across harness and fleet ingestors
- **PR #554**: fix: derive DUT netlist provenance through one shared classifier
- **Issue #551** (closed): Consolidate fleet plan hash checks and remove the empty-decks fallback
- **PR #552**: fix: fleet ingest fails closed on missing decks via one shared hash check
- **Issue #548** (closed): Consolidate layout klt runner boilerplate and fail closed on --format text errors
- **PR #549**: fix: fail closed on klt --format text errors via shared klt_runner helper
- **Issue #547** (closed): bandgap_error_budget.md states the amplifier systematic offset reserve in two different domains (§2.3 input-referred vs §2.7b at VREF)
- **PR #550**: docs: state the systematic offset reserve's Vref domain in the error budget
- **Issue #528** (closed): Compile the amplifier offset, noise and common-mode allocation answers (Q4 to Q6) requested by gf180-opamp DR-0007
- **PR #534**: docs(design): add amplifier allocation answers (Q4-Q6) for gf180-opamp DR-0007
- **Issue #545** (closed): Read each output-noise waveform once during fleet ingest
- **PR #546**: perf: read each output-noise waveform once during fleet ingest
- **Issue #529** (closed): daemon account-ranking state (.loom/account-ranking.*) is unignored: check-main-clean false-positives for every builder
- **PR #544**: fix: ignore .loom/account-ranking.* to keep check-main-clean.sh clean
- **Issue #537** (closed): Require checked ERC coverage for every declared tie in the item-11 supply-clean run
- **PR #543**: fix: fail erc supply-clean gate when a declared tie check is omitted or skipped

### 2026-11-21

- **Issue #526** (closed): T1 item 11: cite the ERC supply-and-tie run on the committed layout now, with a tie negative control (carve-out of #358; re-mint after #204)
- **PR #532**: feat(signoff): cite T1 item 11 from the ERC supply+tie run, with a tie negative control
- **Issue #530** (closed): EE-key ratification verdict on PR #387 was posted truncated — remediation list lost

### 2026-11-20

- **Issue #525** (closed): Release PR #387 to Judge: its "Part of #239" link phrase inherits #239's operator hold

### 2026-11-18

- **Issue #522** (closed): test_lint_args.sh case 3 says "both gates" but observes only one
- **PR #523**: docs: narrow test_lint_args.sh case 3 wording to the gate it observes
- **PR #521**: fix: fail closed on an empty --base-ref value in lint.sh
- **Issue #518** (closed): lint.sh: an empty --base-ref value is silently dropped instead of failing closed
- **PR #517**: ci: report on merge-queue trial merges via merge_group and an explicit base
- **Issue #516** (closed): Merge queue: add the merge_group trigger to the required-check workflow(s)
- **PR #513**: chore: remove generated flat extracted netlist, unwrap DUT at copy time
- **Issue #508** (closed): Remove generated flat extracted netlist duplicate (and mk_extracted_dut --flat)

### 2026-11-17

- **PR #510**: test: guard via landing in bandgap_top.gds (every cut covered by metal above and below)
- **Issue #507** (closed): Add an automated via-landing regression guard (every cut covered by the metal above and below)
- **PR #506**: fix: drop vestigial Via2/Metal2/Via1 hop from the MiM cap fb down-hop
- **Issue #504** (closed): bandgap_top has a dangling Via1 at (62870,134020): Metal2 above, no Metal1 below (metal1.enclosing.via1.1)
- **PR #501**: chore(loom): resync installed Loom to v0.19.1306

### 2026-11-16

- **PR #496**: chore(loom): resync installed Loom to v0.19.1302

### 2026-11-15

- **PR #494**: fix: fleet render states the spread-floor waiver instead of a silent below-floor figure
- **Issue #492** (closed): fleet_ingest waives the min_spread floor at one valid corner without reporting the skip
- **PR #491**: fix: skip min_spread_pct floors on single-sample grids, reported not silent
- **Issue #486** (closed): sim/selftest.sh --quick can never pass: single-point grid cannot satisfy min_spread_pct checks
- **PR #489**: test: catch the SNAPSHOT_DIR constant form in the snapshot-path guard
- **PR #487**: build: wire dotted-invocation guard into check:ci, add test:dotted alias
- **Issue #484** (closed): Snapshot drift guard misses a hand-rolled copy written with the SNAPSHOT_DIR constant
- **Issue #483** (closed): Wire test_dotted_invocation.sh into package.json check:ci for local reachability

### 2026-11-14

- **PR #482**: ci: guard the own-directory sys.path.insert idiom under python3 -m
- **PR #481**: refactor: route all six netlist-snapshot writes through one append-only writer
- **Issue #480** (closed): Deduplicate the netlist-snapshot write: six hand-rolled copies, four different append-only behaviours, beside an existing shared helper
- **Issue #479** (closed): Comment the sys.path.insert(0, <own dir>) idiom: it is load-bearing for the documented 'python3 -m <dotted>' invocation
- **Issue #478** (closed): Remove 19 redundant sys.path.insert lines: each inserts a directory Python already supplies

### 2026-11-13

- **Issue #468** (closed): Remove six never-read function parameters from the sim ingest and spec-check tools
- **PR #473**: refactor: drop six never-read parameters from sim ingest/spec-check signatures
- **Issue #470** (closed): Remove the dangling worktree:return npm script: its target script no longer exists
- **PR #472**: chore: drop the dangling worktree:return npm script entry
- **Issue #469** (closed): Remove three unused imports and two never-read routing_budget constants
- **PR #474**: chore: drop three unused imports and two never-read PRE_REWRITE constants
- **Issue #461** (closed): Remove _ChildNetMap: dict subclass whose .get override duplicates the default both callers already pass
- **PR #465**: refactor(layout): resolve child nets with a plain dict, drop _ChildNetMap
- **Issue #459** (closed): bug: postlayout_delta exits 1 after a successful write when -o is outside the repo
- **PR #464**: fix(sim): keep postlayout_delta's exit status off its confirmation print
- **Issue #463** (closed): Remove the never-read LineOutcome.detail and RecordPair.matched fields from the spec-line suite
- **PR #467**: refactor(suite): drop the unread LineOutcome.detail and RecordPair.matched fields
- **Issue #457** (closed): Remove the never-read sub_rows and top_pins fields from the layout planner
- **PR #462**: refactor(layout): drop the unread sub_rows and top_pins planner fields
- **Issue #454** (closed): Read Netlist provenance through one function: postlayout_delta's copy rejects fleet-ingested records
- **PR #460**: refactor(sim): read Netlist provenance through provenance_of_path only
- **Issue #453** (closed): Remove dead fleet_common.corner_key and the duplicate klt_version() in the fleet request builders
- **PR #456**: refactor(sim/tools): drop dead fleet_common.corner_key, single-source klt_version()
- **Issue #450** (closed): Remove the never-read is_mos attribute from the five layout plan item classes
- **PR #455**: refactor(layout): drop the never-read is_mos flag from plan item classes
- **Issue #445** (closed): docs(signoff): two quoting inaccuracies in signoff/README.md (August body_verification, unmodeled_rules groups)
- **PR #452**: docs(signoff): requote the August body_verification and the unmodeled_rules groups
- **Issue #447** (closed): Follow-on: Work identified in PR #442
- **PR #449**: docs: requote the DRC/LVS results table and the A6/PSRR summary notes from current evidence
- **Issue #446** (closed): Remove five never-read module constants (SWEEP_POINTS, VREF_NOMINAL_V, NWELL_CLEAR, MC_SUPPLY_SAMPLE, ARTIFACT_URI_PREFIX)
- **PR #448**: refactor: drop five never-read module constants
- **Issue #440** (closed): docs/chipalooza: refresh the Challenge #5 proposal against current decision records and evidence
- **PR #444**: docs: re-cite the Challenge #5 proposal against DR-0006/DR-0007 and current evidence
- **Issue #441** (closed): ERC: record whether pinned klt computes erc.missing_tie with ties[] declared (part of #358)
- **PR #443**: evidence: record that pinned klt 0.8.0 computes erc.missing_tie
- **Issue #439** (closed): signoff/README.md: item 3, 4 and 5 disclosures describe superseded evidence
- **PR #442**: docs(signoff): requote item 3/4/5 disclosures from the currently cited evidence
- **PR #438**: docs: roadmap as of 2026-11-13

### 2026-11-12

- **PR #436**: Bump Repo Skills 0.25.10 -> 0.26.1

### 2026-11-07

- **PR #432**: Bump Repo Skills 0.25.1 -> 0.25.10

### 2026-11-06

- **PR #429**: feat(sim): refuse local multi-point grids on fleet backends; default jobs to 2
- **PR #428**: feat(sim): build fleet requests from tb.json and ingest reports to PointResult
- **PR #427**: docs: describe klt as pinned in layout README
- **Issue #219** (closed): sim harness: share the batch-backend guard and cap default local --jobs
- **Issue #424** (closed): sim harness: dispatch additional analyses to the batch fleet (split from #219)
- **Issue #425** (closed): layout/README: remove the stale "no version pin" klt claims now that klt is pinned
- **PR #421**: docs: point sim/suite README at the fleet evidence roll-up tool
- **Issue #418** (closed): Remove orphaned sim/tools/fleet_suite_summary.py (only its own test references it)

### 2026-11-01

- **PR #417**: Bump Repo Skills 0.24.7 -> 0.25.1

### 2026-10-30

- **PR #415**: ci: run layout tests with klayout/klt in signoff job and fail on skips
- **Issue #306** (closed): ci: run klayout/klt-gated layout tests in the signoff job and fail on skips
- **PR #413**: fix: re-measure AREA.md headline vs regenerated GDS; test_layout.sh continues past failures
- **Issue #326** (closed): layout/bandgap_top: routing-budget S1 area disagrees with committed GDS bbox (klayout-gated test fails on main)

### 2026-10-28

- **PR #410**: fix: make bandgap_top DRC-clean under klt 0.8.0
- **Issue #408** (closed): bandgap_top.gds fails pinned klt 0.8.0 DRC (grid/contact width); T1 item 3 cannot be re-pinned

### 2026-10-27

- **PR #407**: refactor: emit tie-aware LVS reference from make_reference.py, drop tie_reference.py
- **Issue #403** (closed): Collapse the two LVS reference netlists: fold tie_reference.py into make_reference.py
- **PR #405**: docs: point klt install hints at the PyPI pin instead of the git URL
- **Issue #400** (closed): Doctor: update before push
- **PR #399**: chore(signoff): pin klayout-tools to PyPI 0.8.0 and regenerate record
- **Issue #398** (closed): Bump klayout-tools pin 67e684ed9b2b → 0.8.0

### 2026-10-25

- **PR #390**: docs(layout): condense resolved friction list, mark klayout-tools#2169/#2179 closed
- **PR #340**: fix(signoff): default re-grade uses the repo klt pin via uvx
- **Issue #389** (closed): Condense resolved entries in layout/README.md 'Friction filed' and fix stale 'Still open' claims
- **Issue #328** (closed): signoff: use the repository klt pin for default local re-grading

### 2026-10-24

- **PR #383**: chore: remove stale tracked .loom/manifest.json.tmp install leftover
- **Issue #380** (closed): Remove tracked stale .loom/manifest.json.tmp (gitignored install leftover)
- **PR #379**: docs(lvs): root-cause unreproducible item-4 LVS match; add tie-aware reference and envelope
- **Issue #378** (closed): LVS: pinned klt cannot reproduce item 4's match on the unchanged baseline GDS (10 net.merged)

### 2026-10-23

- **PR #376**: feat(sim): store new raw run output in the artifact store, commit only manifests
- **Issue #373** (closed): Adopt the common artifact store for sim evidence (manifests in git, bytes via klt artifact)

### 2026-10-22

- **PR #364**: docs(sim): add fleet rerun preparation plan for six diagnostic benches
- **Issue #362** (closed): Prepare the six diagnostic-bench fleet adapter and rerun plan (part of #239)

### 2026-10-21

- **PR #369**: ci: pin test job to ubuntu-24.04 for the py3.9 leg
- **Issue #368** (closed): ci: py3.9 harness self-test fails on ubuntu-latest (26.04 has no Python 3.9)
- **PR #366**: Bump Repo Skills 0.24.3 -> 0.24.7

### 2026-10-17

- **PR #359**: feat(signoff): attest T1 items 9 and 10 with klt --attest
- **Issue #356** (closed): T1 items 9 and 10: bump the klt pin and attest with tool-produced envelopes (items 1 and 2 after #204)

### 2026-10-16

- **PR #346**: sim: ingest iq fleet runs into a gated record via fleet_ingest
- **PR #345**: sim: final-DUT fleet evidence for TC, MC, PSRR, line regulation and startup; iq pending
- **PR #343**: Bump Repo Skills 0.24.1 -> 0.24.3
- **Issue #344** (closed): sim: add an iq fleet ingestion adapter (record + verdict) for the batch-fleet iq run

### 2026-10-15

- **PR #337**: Bump Repo Skills 0.19.5 -> 0.24.1

### 2026-10-14

- **PR #244**: docs: remove stale hard-coded harness unit-test count
- **Issue #243** (closed): docs: remove stale hard-coded harness unit-test count (40 vs 256)

### 2026-10-10

- **PR #327**: layout: parse m2m3 probe resistors by model and position, not R$ prefix (#303)
- **PR #325**: sim: validate interpolation series shape and reject backward sweep axes
- **PR #323**: sim: reject ambiguous duplicate DC table columns
- **PR #321**: sim: reserve device evidence IDs and prevent artifact overwrite
- **PR #320**: sim: reject non-finite DC-sweep data and interpolation inputs
- **PR #316**: ci: test the documented Python 3.9 floor and pin volare (#309)
- **PR #318**: tests: unit-cover mk_extracted_dut.py (#315)
- **Issue #329** (closed): Guard telemetry: unresolved worktree variables block scoped evidence writes
- **Issue #303** (closed): Build/runtime failure on main: m2m3_stack_probe netlist test depends on klt netlist device-line format
- **Issue #324** (closed): sim: validate interpolation series shape and reject backward sweep axes
- **Issue #322** (closed): sim: reject ambiguous duplicate DC table columns
- **Issue #319** (closed): sim: reserve device evidence IDs and prevent artifact overwrite
- **Issue #317** (closed): sim: reject non-finite DC-sweep data and interpolation inputs
- **Issue #309** (closed): ci: test the documented Python 3.9 floor and pin volare in sim-pdk.yml
- **Issue #315** (closed): tests: unit-cover mk_extracted_dut.py (post-layout netlist transforms have no tests)
- **PR #312**: sim: reject duplicate waveform columns before deriving verdicts
- **PR #311**: sim: validate Monte Carlo process and mismatch seed components (#291)
- **PR #310**: docs: guard-compatible evidence copies and assignment-chain reproduction
- **PR #307**: sim: classify reduced corner-set suite runs as diagnostic subsets
- **PR #305**: sim tools: consolidate evidence-minting scaffolding into fleet_common
- **PR #304**: ci: make check:ci match the CI gate (manifest check in lint.sh) (#302)
- **PR #299**: sim: validate standalone TC outer corner identity (#298)
- **Issue #294** (closed): sim: reject duplicate waveform columns before deriving verdicts
- **Issue #291** (closed): sim: validate Monte Carlo process and mismatch seed components
- **Issue #281** (closed): docs: document guard-compatible evidence copies and assignment-chain reproduction
- **Issue #288** (closed): sim: classify reduced corner-set suite runs as diagnostic subsets
- **Issue #301** (closed): sim tools: consolidate duplicated evidence-minting scaffolding into fleet_common
- **Issue #302** (closed): ci: make npm run check:ci actually match the CI gate (manifest check, duplicate script)
- **Issue #298** (closed): sim: validate standalone TC outer temperature before corner aggregation
- **PR #297**: sim: validate the complete PSRR AC frequency axis before accepting fleet evidence
- **PR #295**: sim: bind returned fleet reports to frozen deck identities (#293)
- **PR #292**: sim: reject ambiguous duplicate measurement names in fleet reports
- **PR #289**: sim: refuse rejected fleet provenance from becoming suite-valid logs (#284)
- **PR #287**: sim: fail closed on corner status and error diagnostics in fleet ingest (#283)
- **PR #286**: sim: verify frozen request JSON hashes during fleet ingestion (#282)
- **Issue #296** (closed): sim: validate the complete PSRR frequency axis before accepting fleet evidence
- **Issue #293** (closed): sim: bind returned fleet reports to frozen deck identities
- **Issue #290** (closed): sim: reject ambiguous duplicate measurement names in fleet reports
- **Issue #284** (closed): sim: prevent rejected fleet provenance from becoming suite-valid logs
- **Issue #283** (closed): sim: validate fleet corner execution status and error diagnostics
- **Issue #282** (closed): sim: verify frozen request JSON hashes during fleet ingestion

### 2026-10-10

- **PR #280**: sim: fleet request + ingestion for output-noise (#268)
- **Issue #268** (closed): sim: add fleet request and ingestion support for output-noise

### 2026-10-09

- **PR #278**: sim: fix output-noise unit contract (#252)
- **Issue #252** (closed): sim/output-noise: verify ngspice noise units (possible double square-root in recorded uVrms and nV/rtHz)

- **PR #276**: sim: reject non-finite scalar measurements before evidence grading
- **Issue #274** (closed): sim: reject non-finite scalar measurements before evidence grading

- **PR #273**: feat(sim): characterization-only output-load sensitivity bench with fleet request and ingestion
- **PR #272**: sim: extract run_device_experiment and record_stamp (#267)
- **PR #271**: DR-0007: #239 fleet evidence run BLOCKED (runner klt version mismatch)
- **Issue #269** (closed): sim: characterize current-DUT output-load sensitivity before A7 ratification
- **Issue #267** (closed): sim device benches: extract the shared main() driver and record_stamp() helper

- **PR #266**: lint: check spec.py limits against README spec table
- **PR #265**: spec: lint decision records (status vocabulary, index, ratified immutability)
- **PR #263**: DR-0007: fleet Monte Carlo mismatch request and ingestion for untrimmed accuracy (#238)
- **PR #260**: test(signoff): exercise signoff validator rejection paths without klt or PDK
- **PR #259**: feat(lint): enforce append-only on signoff/reports (#257)
- **PR #256**: test(sim): unit-cover klt request builders and measure_lumped_r1
- **PR #255**: test(sim): unit tests for device bench extract/build_record
- **PR #254**: test(sim): unit-test dctable/fmt; stop interp_at silently clamping (#249)
- **PR #253**: docs(spec): evidence packet and operator questions for the TBD rows
- **PR #248**: test(sim): unit tests for postlayout_delta
- **PR #247**: feat(sim): fleet adapters + ingestion for psrr-dc, line-regulation, startup
- **PR #246**: ci: run the layout/ unit tests in CI (#245)
- **PR #240**: docs: trim README Status to durable facts
- **Issue #264** (closed): Guard telemetry: retain shared-stash creation protection
- **Issue #262** (closed): lint: check sim/suite/spec.py limits against the ratified README spec table
- **Issue #261** (closed): spec: lint decision records (status vocabulary, index consistency, ratified-record immutability)
- **Issue #258** (closed): tests: exercise signoff validator rejection paths without klt or PDK
- **Issue #257** (closed): signoff: enforce append-only history for committed verdict reports
- **Issue #251** (closed): tests: unit-cover klt request builders and measure_lumped_r1 (request/expected-points invariant)
- **Issue #250** (closed): tests: unit-cover extract/build_record in the five device-* bench run scripts
- **Issue #249** (closed): sim/harness: unit-test dctable/fmt and stop interp_at silently clamping out-of-range sweeps
- **Issue #245** (closed): ci: run the layout/ unit tests in CI (currently only sim/tests run)
- **Issue #242** (closed): sim: add unit tests for postlayout_delta (verdict-bearing, currently untested)
- **Issue #238** (closed): DR-0007: fleet Monte Carlo mismatch request and ingestion for untrimmed accuracy
- **Issue #237** (closed): DR-0007: fleet request and ingestion adapters for startup, PSRR and line regulation
- **Issue #235** (closed): docs: trim README Status paragraph to durable facts; point at signoff/ and WORK_PLAN.md for live state
- **Issue #234** (closed): spec: prepare evidence and ranked operator questions for the three TBD rows

- **Issue #210** (closed): DR-0007: synchronize active embedded benches with final core sizing

- **PR #233**: test: unit tests for mk_dut convert/validate
- **Issue #231** (closed): Add unit tests for sim/tools/mk_dut.py convert and validate
- **PR #232**: sim: sync embedded startup-bench cores to DR-0007 final core (#228)
- **Issue #228** (closed): DR-0007: synchronize embedded startup experiment cores
- **PR #230**: sim: sync embedded diagnostic cores to the DR-0007 final core (#227)
- **Issue #227** (closed): DR-0007: synchronize embedded loop and sensitivity diagnostic cores

### 2026-10-08

- **PR #224**: tests: unit-cover pure helpers in run_mc_untrimmed.py
- **Issue #223** (closed): tests: unit-cover the pure netlist/parse helpers in sim/mc-untrimmed/run_mc_untrimmed.py
- **PR #222**: DR-0007: retune canonical R2/R1 from measured array evidence (#209)
- **Issue #209** (closed): DR-0007: retune canonical R2 and R1 from measured array evidence
- **PR #218**: sim/harness: reject simulator errors even when every PVT measurement parsed
- **Issue #216** (closed): Reject simulator error diagnostics even when all PVT measurements are present
- **PR #217**: Suite completion must require all benches and complete gated measurements
- **Issue #215** (closed): Suite completion must require all benches and complete gated measurements
- **PR #213**: sim: record equal-Ie Q2 array ratio on the gf180 fleet (DR-0007 item 1)
- **Issue #208** (closed): DR-0007: record equal-Ie Q2 array ratio on the gf180 fleet

