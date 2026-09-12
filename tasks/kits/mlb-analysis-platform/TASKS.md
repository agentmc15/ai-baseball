# mlb-analysis-platform — TASKS

Target repository: `/Users/michaelcave/Developer/reposV2/rangers-ai`.
Specification: `tasks/kits/mlb-analysis-platform/PLAN.md`. Task status fields track execution.
Verification outcomes and independent acceptance decisions are recorded in `NOTES.md`.

## Dispatch contract

- Read PLAN.md before each task. Its D1–D6 and C1–C9 contracts are binding inputs, not design questions to restart. Each brief below specifies its responsible specialist, owned outputs, acceptance and handoff.
- Native execute dispatches a bounded task with its pinned tier. Specialist responsibility is inside **Brief** because the current driver does not dispatch custom role metadata. No new `codex/prompts/` aliases or guessed `--role` names.
- Fresh-context independent test-author and red-team tasks must be separate from implementers. Return implementation defects to the owner; never weaken a gate or have the same context approve its own repair.
- Tasks run sequentially in the listed dependency order. Only T01 is independent; all other dependencies are explicit. Role count does not imply simultaneous agents.
- All shell verification runs from the target repo root with `.venv/bin/python`. T01 creates the environment. `set -eu` is intentional: the inspected driver runs a shell, not necessarily bash. No verifier invokes Codex, fetches, or retrains.
- Network is limited to dependency setup, bounded source admission/adapter probes, explicit ingestion/backfill, and authoritative source/rule research named in the brief. All tests and verification commands are offline. Runtime fetches use admitted source-policy adapters.
- Real-data tasks perform their explicit data/model work before their offline verifiers inspect saved evidence. Missing evidence, empty cohorts and skipped required cases fail. `--require-real` rejects fixture/synthetic substitutions. Gates validate artifacts and invariants, not a self-declared pass flag.
- Every task owns its named tests and documentation; tests assert independent expected behavior and negative cases, not implementation text. Add substantive edge cases to the independent fixture contract rather than loosening it.
- Preserve legacy scripts/reports/data and the older untracked kit; no other repository writes, commits/pushes, history changes or provider purchases. Shared config/schema changes are serialized.
- Verification paths/CLI gate implementations are deliverables of the corresponding task. Their absence now is expected for a plan and is not a claim of passing application tests. `evidence check` is established in T05 and each later gate extends its schema/tests.
- Handoff each task with affected interfaces, exact commands run, data/model manifest IDs where applicable, verification evidence and unresolved limits. Only the execute workflow writes NOTES.md; this architect kit does not create it.

## Phase 1 — Foundation, source admission and independent contracts

### T01 — Preserve the research project and establish the package

- id: T01
- title: Preserve the research project and establish the package
- status: done
- model: mid
- depends: (none)
- independent: yes

**Model rationale.** Packaging and a preservation inventory are bounded once the layer contract is fixed.

**Brief.** Act as the **Platform engineer**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Create pyproject.toml, an exact dependency lock, a local .venv, the six packages baseball_core/mlb_engine/milb_engine/development_bridge/baseball_forecast/baseball_app, and the baseball plus python -m baseball_app CLI entry points. Use a supported local Python and document it. Pin compatible numerical, Parquet/DuckDB, validation, API, Streamlit, test and CLI dependencies. Establish tests/conftest.py network denial and temporary storage. Inventory current scripts/reports/data into docs/legacy_inventory.json with hashes, tracked status and manifest cutoffs; record the existing old kit without replacing it. Ignore new var/, models/caches/venv artifacts; do not remove tracked legacy data. Create a legacy-manifest check CLI. Add tests that reject forbidden layer imports and wrong package roots using deliberately invalid examples. Document the 14 responsibility roles from PLAN; do not create harness configuration or deprecated prompt aliases. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Editable install and CLI help work. Inventory covers every current legacy file and the prior plan; check detects a changed file. All six package roots resolve inside this repo. Layer checker rejects an injected cycle and cross-repo import. No legacy files, git identity/history, or other repos changed.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/test_scaffold.py tests/test_layering.py tests/test_legacy_inventory.py -q
.venv/bin/python -m baseball_app --help
.venv/bin/python -m baseball_app legacy check --manifest docs/legacy_inventory.json
```

### T02 — Admit sources and measure the available historical coverage

- id: T02
- title: Admit sources and measure the available historical coverage
- status: done
- model: strong
- depends: T01
- independent: no

**Model rationale.** Coverage, permitted access and historical timestamps determine what can be claimed scientifically.

**Brief.** Act as the **Data-source scout**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Create config/sources.yaml, schemas/source_registry.json and docs/data_sources.md for every source family in PLAN. Distinguish admitted baseline sources, optional allowed imports, deferred licensing candidates and exclusions. Record evidence URLs/check dates, data granularity, exact endpoint/export path, host/redirect policy, revision semantics, throttle/retry ceilings, permissible usage/redistribution, earliest/latest tested season/level, publication-time reliability and fallback. Do a small bounded probe only for admissible sources, saving request/response metadata and permitted tiny fixtures; do not bulk backfill. Required MLB and MiLB universals must have a feasible route. Quantify missing mature history for each 1–5 year target. Audit Savant 2026 coordinate/ABS changes and minors coverage. Evaluate additional sites by unique information and access rather than number of sites. No subscriptions or credential provisioning. Implement source-registry validation in the CLI. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Every planned source has an explicit decision and evidence or unverified status. Required providers have actual probe evidence and admitted paths; absent primary coverage is a documented blocker, not simulated success. Optional denied sources are disabled with fallback. Source checks reject missing policy, unlimited retries, unsupported coverage and falsely asserted issue timestamps. Attribution is retained.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/contracts/test_source_registry.py -q
.venv/bin/python -m baseball_app sources validate --registry config/sources.yaml --require-probe-evidence
```

### T03 — Author independent baseball and temporal fixtures

- id: T03
- title: Author independent baseball and temporal fixtures
- status: done
- model: strong
- depends: T01, T02
- independent: no

**Model rationale.** Independent expected outcomes and adversarial cases prevent every downstream task from testing its own assumptions.

**Brief.** Act as the **Independent test author**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Before domain implementation, create tests/fixtures/baseball and a manifest of hand-calculated expected outcomes, fixture provenance and checksums. Cover two organizations, historic affiliate changes, duplicate games fetched from both teams, doubleheaders, a suspended/resumed game, trades/rehab assignments, a non-debutant, incomplete follow-up, release/re-entry, same-name players, a two-way player, switch hitting, integer pitching outs, uncovered tracking, 2020 MiLB absence, 2021 reclassification and 2026 tracking semantics. Include event-time-before/available-time-after-cutoff revisions, future feature poison, and a multi-year label crossing the fit cutoff. Separate tiny permitted source samples from synthetic adversarial events. Validate fixture consistency using simple independent arithmetic, not production calculations. Publish docs/fixture_contract.md with expected totals and time eligibility. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Fixture manifest hashes match. Expected counts, outs and eligible rows are independently derived and inspectable. Validator catches a duplicate event, decimal-innings mistake, future publication and immature label. Fixtures include absent-data versus genuine-zero labels and never require network.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/contracts/test_fixture_integrity.py -q
```

### T04 — Implement storage, transport and time contracts

- id: T04
- title: Implement storage, transport and time contracts
- status: done
- model: strong
- depends: T02, T03
- independent: no

**Model rationale.** Atomic storage, revision history and eligibility are cross-cutting failure points.

**Brief.** Act as the **Platform engineer**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Implement baseball_core contracts C1–C4 and D2: canonical schemas, immutable raw payload/hash sidecars, Parquet normalization interface, DuckDB read snapshots, SQLite job ledger, source-policy transport with injectable network/clock, bounded retries and response-size checks, effective/available/retrieved clocks, revisions and as-of selectors. Preserve source precedence and units. Implement local writer locks and atomic release pointers; allow readers to keep old snapshots during candidate writes. Path resolution is explicit --root over environment over var/mlb-platform; a scratch root cannot overwrite another root's reports. Only admitted endpoints can fetch, cache verification detects corruption, and redirects are policy checked. Implement offline mode that cannot fall through to the network. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Independent fixtures exercise schemas and time rules. Interrupted writes and checksum failures preserve the last-good publication. Concurrent readers see one complete snapshot. New revisions do not overwrite old as-issued inputs. Tests catch future-available observations, traversal/root mixups, retries after denied access, truncation and network calls in offline mode.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/core/test_contracts.py tests/core/test_temporal.py tests/core/test_transport.py tests/core/test_storage.py tests/core/test_publication.py -q
```

### T05 — Audit the foundation and establish evidence verification

- id: T05
- title: Audit the foundation and establish evidence verification
- status: done
- model: strong
- depends: T04
- independent: no

**Model rationale.** An independent check of timestamps and atomic publication prevents a compromised foundation from propagating.

**Brief.** Act as the **Independent red team**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. In a fresh reviewer context, audit T01–T04 against D1–D3/C1–C4 and the independently authored fixtures. Add regression attacks rather than changing production implementations. Establish baseball_app evidence check: a generic offline gate verifier with typed evidence manifests, referenced artifact hashes, dataset/model IDs, execution commands, provenance (synthetic/real), required metrics/counts, and pass/fail/insufficient-evidence verdicts. It must recompute checks from referenced evidence, not trust a handwritten pass flag. Add the foundation gate and reports/audits/phase01.json and .md. Findings that need fixes go to owning roles before re-review. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Foundation audit is reproducible and all hard findings resolved. Evidence verifier rejects missing/altered artifacts, synthetic evidence under --require-real, zero evaluated rows and a false pass declaration. It never fetches, trains or dispatches Codex. Legacy inventory and full available offline suite pass.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/audits/test_phase01.py tests/audits/test_evidence_verifier.py -q
.venv/bin/python -m baseball_app evidence check --gate foundation --root var/mlb-platform --offline
```

## Phase 2 — MLB and MiLB identities, ingestion and coverage

### T06 — Build historical identities, affiliations and roster timelines

- id: T06
- title: Build historical identities, affiliations and roster timelines
- status: done
- model: strong
- depends: T05
- independent: no

**Model rationale.** Trades, affiliate changes and unresolved identities require careful temporal modeling.

**Brief.** Act as the **Identity steward**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Implement registry/identity ingestion through admitted source adapters. Enumerate target-season MLB organizations and their historical affiliates/levels/venues; populate people, source crosswalks and roster/transaction intervals using stable internal IDs with MLBAM preference. Use historical participants, not only current rosters, when establishing training populations. Distinguish playing team from organization, trades from promotions, rehab/option assignments from first prospect progression and two-way roles from duplicate people. Chadwick revisions are optional corroboration. Preserve unresolved/conflicting IDs in quarantine with counts by org/level/season. Source-specific identifiers and affiliation changes live in data/config, not per-team Python branches. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Current registry includes every MLB organization returned for the season (expected 30) or fails the completeness gate. Fixture identities/timelines resolve exactly; ambiguous names remain quarantined. No person is duplicated by role or trade. Historical queries do not return current affiliations retroactively.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/identity/test_crosswalks.py tests/identity/test_affiliations.py tests/identity/test_roster_timeline.py -q
```

### T07 — Ingest league-wide MLB games, counts and play events

- id: T07
- title: Ingest league-wide MLB games, counts and play events
- status: done
- model: mid
- depends: T06
- independent: no

**Model rationale.** The source and canonical contracts constrain a bounded MLB adapter implementation.

**Brief.** Act as the **Data engineer**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Implement MLB schedule, boxscore and play-event adapters in mlb_engine, storing primitive team/player counts and canonical game/PA records. Use the T02 windows and source policy, record cancellations/suspensions/resumptions and game type, paginate/chunk deterministically, and resume with source-aware watermarks. Deduplicate a game retrieved by each team and verify payload completeness rather than accepting an HTTP 200 as a complete dataset. Preserve unavailable fields and source corrections. Build ingest mlb CLI with explicit seasons/cutoff and no train side effects; source fixtures drive tests. Do only bounded live validation here; full historical/all-team data work is T11/T46. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Two organizations and all exceptional fixture games normalize and reconcile with boxscore totals. Duplicate refresh is idempotent; revised responses add revisions. Interrupted page/batch work resumes without skipping data. Team and player aggregates have traceable lineage and explicit mismatch reports.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/ingest/test_mlb.py tests/ingest/test_mlb_reconciliation.py -q
```

### T08 — Ingest affiliated minor-league populations and results

- id: T08
- title: Ingest affiliated minor-league populations and results
- status: done
- model: strong
- depends: T06
- independent: no

**Model rationale.** Sparse lower-level history, roster selection and league changes need more than an MLB adapter copy.

**Brief.** Act as the **Data engineer**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Implement milb_engine aggregate/game/roster ingestion across discoverable AAA, AA, High-A, Single-A, complex and DSL clubs, plus historical classifications admitted in T02. Enumerate historical players from results and rosters, including released/non-debuting players. Honor effective affiliation mappings and partial seasons, avoid confusing veteran rehab stints with prospect arrival labels, and publish data coverage by level/season/organization. Missing seasons or incomplete outcomes are not zero performance. Track team/game denominators and evidence for no-play periods, including 2020 league absence. Provide ingest milb with resumable requests and explicit admitted windows. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Fixture leagues and affiliation eras normalize correctly; every known participant is included or quarantined explicitly. No present-roster-only sampling. Missing follow-up cannot be labeled zero MLB workload. Retry/idempotence/revision tests pass and source coverage supports downstream label eligibility decisions.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/ingest/test_milb.py tests/ingest/test_milb_population.py -q
```

### T09 — Add MLB and covered MiLB Statcast lanes

- id: T09
- title: Add MLB and covered MiLB Statcast lanes
- status: done
- model: strong
- depends: T07, T08
- independent: no

**Model rationale.** Tracking completeness, schema eras and duplicate pitch keys are central to valid enhancements.

**Brief.** Act as the **Data engineer**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Implement admitted Savant ingestion for MLB and covered minor venues using source/season/level/date partitions and unique game/PA/pitch keys. Split large requests adaptively when response limits/truncation are detected; verify totals against canonical games where possible. Save per-field coverage, measured/estimated flags where provided, raw units, and schema version. Handle absent PA/pitch numbering or source anomalies through quarantine, not made-up IDs. Preserve 2026 plate/zone definition changes and missing bat tracking. Add source-versioned field normalization and a prohibited-forward-looking feature catalog (including days-until-next-game). Universal tables do not depend on successful tracking ingestion. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** A game fetched by two clubs yields one pitch sequence. Uncovered MiLB players retain valid universal observations. Tests reject truncated data, absent-key merges, incompatible coordinate eras and zero-filled missing tracking. Coverage denominators and excluded poison columns are mechanically checked.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/ingest/test_statcast.py tests/ingest/test_tracking_coverage.py tests/contracts/test_measurement_eras.py -q
```

### T10 — Add independent history and optional enrichment imports

- id: T10
- title: Add independent history and optional enrichment imports
- status: done
- model: mid
- depends: T07, T08
- independent: no

**Model rationale.** Versioned imports and source reconciliation follow the established adapter interface.

**Brief.** Act as the **Data engineer**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Implement admitted Retrosheet bulk history plus permitted versioned imports for crosswalks, historical summaries and optional provider projections/scouting/metrics. T02 decides which of FanGraphs, Lahman, Pipeline and other candidates is allowed; do not scrape disallowed sites or require a paid provider. Define a common licensed-file import seam with provider, snapshot/issue time, permitted-use metadata, hash and metric namespace. Reconcile independent MLB events/counts without replacing authoritative data silently. Historical reconstruction and issue-time-verified projection snapshots are different artifact types. Preserve reconstruction flags and provider definitions. A disabled optional source must leave baseline operation intact. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** At least the admitted independent MLB history path is exercised against fixtures. Provider metric namespaces cannot collide; imported forecasts lacking vintage cannot enter an as-issued benchmark. Duplicate IDs, count disagreements and prohibited sources fail/quarantine explicitly. Optional-source absence passes the baseline fixture pipeline.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/ingest/test_historical_imports.py tests/ingest/test_optional_sources.py tests/ingest/test_cross_source_reconciliation.py -q
```

### T11 — Publish the first all-organization data snapshot and audit it

- id: T11
- title: Publish the first all-organization data snapshot and audit it
- status: done
- model: strong
- depends: T09, T10
- independent: no

**Model rationale.** Real coverage and reconciliation must be verified independently of adapter authors.

**Brief.** Act as the **Independent red team**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Coordinate bounded real acquisition through the implemented CLIs: all-organization current/last-completed-season MLB and MiLB aggregate windows admitted by T02, plus deep Rangers and a contrasting organization for a limited historical/tracking slice. The contrasting organization is selected from affiliate/park/coverage differences and recorded. In a fresh reviewer context audit canonical uniqueness, historical populations, source permissions, cutoff precision, reconciliation, quarantine and coverage. Register the data-pilot evidence gate with denominators for every expected org and explicit level/source gaps. Save real manifests in var/mlb-platform and compact reports/audits/phase02.*. Larger historical loading remains T46. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Every current MLB organization has a accounted-for aggregate snapshot; no omitted team can masquerade as all-league success. Required universals reconcile, unresolved forecast identities are excluded visibly, optional data gaps have fallback states, and both deep pilot organizations work through shared code. Gate rejects fixture-only or stale/missing required evidence and duplicated events.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/audits/test_phase02.py -q
.venv/bin/python -m baseball_app evidence check --gate data-pilot --root var/mlb-platform --require-real --offline
```

## Phase 3 — League-wide analysis and the first usable application

### T12 — Implement baseball statistics and comparable analysis

- id: T12
- title: Implement baseball statistics and comparable analysis
- status: done
- model: strong
- depends: T11
- independent: no

**Model rationale.** Correct baseball denominators and provider metric boundaries are more important than superficial numerical agreement.

**Brief.** Act as the **Baseball analyst**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Implement shared count/exposure primitives and MLB/MiLB descriptive services for batting, pitching, fielding/catching and running where admitted coverage permits. Cover career/season/date windows, home/away, handedness, level, position and role splits, and opponent context. Encode integer-outs innings conversion and null denominators, full PA outcome handling and weighted aggregation. Keep provider WAR/wRC+/xStats and custom normalized metrics separately labeled; compute local wOBA only with named, vintage-safe weights. Add comparable-player search using only eligible historical features; show sample/coverage and reference population. No predictive or causal claims in descriptive endpoints. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Independent fixture totals and rates match exact hand calculations. Aggregating split counts recovers whole-season statistics without averaging rates. Outs 17 render as 5.2 but arithmetic uses 17. Uncovered defense/tracking renders missing. Comparison indices cannot include future player outcomes.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/analysis/test_metrics.py tests/analysis/test_splits.py tests/analysis/test_comparables.py -q
```

### T13 — Generalize park and era analysis while preserving Rangers outputs

- id: T13
- title: Generalize park and era analysis while preserving Rangers outputs
- status: done
- model: strong
- depends: T12
- independent: no

**Model rationale.** Context neutralization and compatibility require careful interpretation of existing research methods.

**Brief.** Act as the **Baseball analyst**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Extract reusable EV/LA/direction, home/road, visitor comparison and park-fit calculations from current scripts into documented shared analysis interfaces. Generalize to any venue/team with effective park configurations and roster dates. Implement shrunk context estimation with fit cutoffs and leave-out/opponent corrections, but preserve legacy raw-method output as an explicit legacy mode. Record differences between old unadjusted comparisons and new context methods; never silently force old numeric conclusions to persist. Add optional forecast-issued weather and roof scenario interfaces, without making them a prerequisite. Use small cached/synthetic fixtures for regression and annotate the stored July cutoff correctly. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Rangers legacy-mode fixture outputs reproduce within documented numerical tolerance and existing files remain unchanged. A second park runs without copied team branches. Future-season context cannot alter prior snapshots; park-neutral and park-adjusted transforms do not double-apply correction. Descriptive reports distinguish association from causal park effects.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/analysis/test_park_context.py tests/analysis/test_legacy_regression.py tests/analysis/test_era_context.py -q
```

### T14 — Expose a snapshot-consistent query service and API

- id: T14
- title: Expose a snapshot-consistent query service and API
- status: done
- model: mid
- depends: T12, T13
- independent: no

**Model rationale.** Read-only query endpoints are bounded by canonical contracts and existing analytical services.

**Brief.** Act as the **Product engineer**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Implement baseball_app read service and versioned FastAPI endpoints for organizations/affiliates, player search/timeline, leaderboards/splits, comparisons, parks and data health. Validate filters/cutoffs, use parameterized queries, return pagination plus units/coverage/source/snapshot metadata, and keep all requests on one published snapshot. Add source-aware CSV/JSON export through the same service. API reads never fetch/train or mutate canonical tables; a user requesting a nonexistent as-of snapshot receives an explicit availability response rather than silent latest data. Bind local service by default. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Contract tests prove stable response schemas, pagination, invalid IDs/dates, null metrics, lineage and stale/empty states. Joining independent requests under the same snapshot produces coherent totals. Injection/path attempts fail and no API test performs network or writes source data.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/api/test_analysis.py tests/api/test_snapshot_consistency.py tests/api/test_exports.py -q
```

### T15 — Deliver the league, organization and player explorer

- id: T15
- title: Deliver the league, organization and player explorer
- status: done
- model: mid
- depends: T14
- independent: no

**Model rationale.** A focused analyst UI can be implemented on the already-tested service contracts.

**Brief.** Act as the **Product engineer**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Build Streamlit app pages for league overview, organization/affiliate explorer, searchable player dossiers, comparisons and park analysis using the shared service. Include team/level/as-of filters, accessible sortable tables, distributions/plots only where supported, source and sample badges, explicit missing states and a Rangers default workspace. Show the actual loaded snapshot date, not the computer date. Save local watchlists separately from canonical observations. Add reproducible local launch instructions. App interactions must not trigger ingestion or depend on a hosted account. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Streamlit AppTest journeys select a non-Rangers organization, drill through an affiliate to a player, compare two players, view a park and export matching rows. No fabricated/demo values appear in real-data mode. No-data/stale/unsupported-filter states work and changing cutoff updates every page consistently.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/app/test_explorer.py tests/app/test_saved_state.py -q
```

### T16 — Independently accept the league-explorer milestone

- id: T16
- title: Independently accept the league-explorer milestone
- status: done
- model: strong
- depends: T15
- independent: no

**Model rationale.** The first complete data-to-product path needs independent numerical and user-journey checks.

**Brief.** Act as the **Independent red team**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Review M1 in a fresh context. Exercise the real snapshot from T11 in the app and API; trace displayed counts to source evidence and verify Rangers legacy comparisons. Add audit tests for cross-page cutoff consistency, all-organization filters, missing metrics, source attribution and provider namespace separation. Register explorer gate and reports/audits/phase03.* with exact launch and reproduction steps. Resolve hard issues through owning roles and rerun; do not change model scope or start forecasting here. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** All supported M1 questions are usable with real data and no numeric lineage gaps. The gate rejects a mislabeled stale snapshot, synthetic data presented as real, incorrect denominator and omitted organization. Legacy-preservation check and complete available offline suite pass.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/audits/test_phase03.py -q
.venv/bin/python -m baseball_app evidence check --gate explorer --root var/mlb-platform --require-real --offline
```

## Phase 4 — Point-in-time evaluation and annual player baselines

### T17 — Preregister the forecast evaluation harness

- id: T17
- title: Preregister the forecast evaluation harness
- status: done
- model: strong
- depends: T16
- independent: no

**Model rationale.** Evaluation populations, maturity and test isolation must precede model selection.

**Brief.** Act as the **Independent test author**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Create evaluation specification schemas/config and baseball_forecast evaluation infrastructure for count/rate, arrival/survival, game and career targets. Pin temporal folds from real T11/T02 coverage; declare future historical prerequisites for longer horizons. Store metrics, practical margins, minimum support, cluster resampling method and calibration tolerances in a versioned preregistration before challenger training. Distinguish as-issued from retrospective evaluation, returning-player from player-disjoint and org-holdout regimes. Freeze a final eligible holdout for each target and purge immature/overlapping labels. Implement evaluation artifact schema, comparative score calculation and promotion policy; no model is needed to test it with independent hand-specified predictions. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Toy predictions have exact independently computed proper scores. Future labels/overlap and holdout-based tuning are rejected. Winner/tie/loss/insufficient-support examples return preregistered decisions. Empty cohorts, mismatched benchmark populations, unsupported horizons and fabricated available_at fail. Preregistration hash is required by later model artifacts.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/evaluation/test_splits.py tests/evaluation/test_scores.py tests/evaluation/test_promotion_policy.py tests/evaluation/test_preregistration.py -q
```

### T18 — Build point-in-time feature and label datasets

- id: T18
- title: Build point-in-time feature and label datasets
- status: in-progress
- model: strong
- depends: T17
- independent: no

**Model rationale.** Feature eligibility and target maturity are the main scientific integrity boundary.

**Brief.** Act as the **Platform engineer**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Before feature construction, explicitly run the existing admitted ingestion CLIs in bounded, restartable batches to materialize the universal MLB/MiLB aggregate and MLB event history required by the frozen T17 model-family cohorts. Register the training-readiness evidence gate and store a cohort-readiness manifest with requested/observed windows, maturity, source permissions, provenance and gaps; historical all-organization training cohorts must be ready before model tasks claim real evaluation. This acquisition is an explicit task action, never a test or verifier side effect. Full optional tracking backfills remain staged and T46 completes the broader admitted historical archive. Then implement versioned feature/label builders over canonical snapshots for preseason/remaining-season and development windows. Features include recency counts/exposures, age/level/role, training-only context and coverage; track maximum input-available time and fit cutoffs. Derive calendar-window workload including verified zeros, conditional rate/count outcomes and arrival/censoring labels. Exclude missing follow-up from zero labels. Fit all preprocessing within fold boundaries. Keep veteran rehab/option paths distinct from prospect-first-arrival populations. Materialize feature/label manifests separately so observed targets cannot leak through feature joins. Register explicit prohibited columns and test adversarial poisoning. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** A real cohort-readiness manifest accounts for every preregistered universal target; required annual baseline cohorts are nonempty and mature, while infeasible longer-horizon windows are marked unsupported before modeling. Appending future games, transactions, identity revisions or immature long-horizon labels leaves eligible prior features unchanged. All feature lineage timestamps meet cutoff. Zero-workload and unknown-outcome examples remain distinct. Repeated-player and cold-start folds use the intended populations, and source retrospective metrics are excluded from strict features.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/features/test_asof.py tests/features/test_preprocessing.py tests/labels/test_calendar_outcomes.py tests/labels/test_censoring.py tests/labels/test_population.py tests/features/test_cohort_readiness.py -q
.venv/bin/python -m baseball_app evidence check --gate training-readiness --root var/mlb-platform --require-real --offline
```

### T19 — Establish participation, role and workload baselines

- id: T19
- title: Establish participation, role and workload baselines
- status: pending
- model: strong
- depends: T18
- independent: no

**Model rationale.** Volume and no-play probability must be separated from conditional ability for both player types.

**Brief.** Act as the **Development modeler**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Implement versioned baseline MLB participation/PA and pitcher appearances/starts/outs/BF distributions using age, eligible prior workload, public status and role priors. Include zero MLB opportunity, starter/reliever mixtures, bench/regular roles and two-way capacity constraints. Do not infer private injury diagnoses. Use historical status only where issue-time evidence permits; otherwise rely on snapshot-safe history and label limitations. Fit recency/pooled baselines within T17 folds, publish workload scores and intervals, and provide a stable typed sampler consumed by hitting/pitching models. Fixed user scenario workload is explicitly separate from forecast workload. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** All draws have nonnegative integral exposures, starts do not exceed appearances, roles sum to one and workload-zero mass is preserved. Same seed reproduces samples. Mature real cohort evaluations compare against simple last-season/age-role priors; absent status data does not disable universal predictions.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/models/test_workload.py tests/models/test_participation.py tests/models/test_role_priors.py -q
```

### T20 — Ship MLB hitter skill and annual projection baselines

- id: T20
- title: Ship MLB hitter skill and annual projection baselines
- status: pending
- model: strong
- depends: T19
- independent: no

**Model rationale.** Joint batting outcomes and workload-conditioned rates need consistent probabilistic construction.

**Brief.** Act as the **Hitting modeler**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Implement a recency/age/empirical-Bayes MLB hitter baseline using train-only league context and multinomial or compatible hierarchical event rates. Combine with T19 workload draws to emit primitive counts and derived AVG/OBP/SLG/wOBA, including uncertainty and zero-workload handling. Separate neutral skill, remaining-season and whole-season projections, preserving actual-to-date counts. Treat RBI/runs and detailed baserunning as context-dependent or unavailable until their simulator exists. Produce model card, reproducibility manifest and temporal baseline evaluation from T17/T18. Publish via shared service and add an initial hitter forecast panel to the existing dossier; keep UI calculation-free. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Batting counts, event probabilities and exposures reconcile on every fixture draw. Rates are null at zero exposure; averages of rates do not replace aggregate counts. Future data mutation does not change prior projections. Real evaluation has valid cohort counts/cutoffs and all stated outputs have sample/coverage/model lineage.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/models/test_hitter_baseline.py tests/models/test_hitter_coherence.py tests/app/test_hitter_forecast.py -q
```

### T21 — Ship MLB pitcher skill and annual projection baselines

- id: T21
- title: Ship MLB pitcher skill and annual projection baselines
- status: pending
- model: strong
- depends: T19
- independent: no

**Model rationale.** Pitcher roles, outs and run outcomes require a distinct formulation from hitter projections.

**Brief.** Act as the **Pitching modeler**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Implement pitcher conditional K/BB/HR/contact skill baselines with training-era shrinkage, starter/reliever effects and T19 workload mixture. Generate coherent appearances/starts/outs/BF and compatible primitive pitching counts; version any approximations coupling outs and BF. Project ER/ERA with a documented baseline separate from a fielding-independent metric; do not rename one as the other or clone provider xERA. Wins/saves remain unavailable or labeled role scenarios before game/season simulation. Add cards/evaluation artifacts and a pitcher dossier projection panel through the shared service. Keep two-way players one identity with separate workload/stat families. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Integer-outs arithmetic and BF/out/count constraints hold on every sample, including no appearances and role changes. Conditional rates are not confused with annual counts. Temporal real-data baseline evaluation is generated, reproducible and coverage-labeled. Missing tracking never blocks a basic pitcher projection.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/models/test_pitcher_baseline.py tests/models/test_pitcher_coherence.py tests/app/test_pitcher_forecast.py -q
```

### T22 — Validate and release annual baseline forecasts

- id: T22
- title: Validate and release annual baseline forecasts
- status: pending
- model: strong
- depends: T20, T21
- independent: no

**Model rationale.** A fresh audit must verify real temporal evidence and user-facing forecast semantics.

**Brief.** Act as the **Independent red team**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Audit T17–T21 independently. Verify T18 training-readiness evidence before reproducing any metric; missing required historical inputs are a prerequisite failure returned to the data owner, not data first acquired after a purported completed model evaluation. Reproduce hitter/pitcher/workload baseline backtests and compare populations. Attack post-cutoff rows, final-season weights, immature targets and zero-PA/outs interpretations. Register annual-baselines gate, verify model/service/UI lineage, and save reports/audits/phase04.*. Champion baseline can release without a learned challenger, but evidence must actually support its stated target/horizon. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Both hitter and pitcher annual/remaining-season forecast families have mature, nonempty evaluation evidence or explicitly unsupported target states. Supported baseline models reproduce; hard leakage/coherence findings are fixed. Gate rejects an unevaluated model labeled validated, an incomplete year labeled complete and synthetic-only evidence.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/audits/test_phase04.py -q
.venv/bin/python -m baseball_app evidence check --gate annual-baselines --root var/mlb-platform --require-real --offline
```

## Phase 5 — Minor-to-major development for hitters and pitchers

### T23 — Estimate age, level, league and park translations

- id: T23
- title: Estimate age, level, league and park translations
- status: pending
- model: strong
- depends: T22
- independent: no

**Model rationale.** Cross-level translation must address selected movers and changing environments without leakage.

**Brief.** Act as the **Development modeler**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Implement development_bridge translations for hitter/pitcher primitive rate families using eligible historical level transitions, age, exposure and league/park/era context. Fit hierarchical shrinkage and quantify selection of players who move levels; publish source-population and mover-population coverage separately. Distinguish age-on-cutoff from provider season-age conventions and handle rehab/returning-MLB appearances. Compare translations with simple age/level pooled priors in held-out transitions. Sparse lower levels use pooled uncertainty rather than fabricated precise equivalencies. Refit translation parameters inside every evaluator fold and emit typed prior artifacts. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Known synthetic transitions recover expected direction with uncertainty; future promotions do not affect earlier fits. All contexts/weights have fit lineage, sparse levels route to documented priors, and rehab veterans do not contaminate first-arrival comparisons. Real transition evaluation reports selected-population limitations.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/development/test_translations.py tests/development/test_transition_population.py -q
```

### T24 — Model arrival, censoring and development transitions

- id: T24
- title: Model arrival, censoring and development transitions
- status: pending
- model: strong
- depends: T23
- independent: no

**Model rationale.** Time-to-arrival and incomplete careers require explicit censor-aware targets.

**Brief.** Act as the **Development modeler**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Implement arrival baselines and a censor-aware discrete-time hazard/transition model for first MLB participation by 12/24/36 months. Build the eligible MiLB population from historical participants, including non-debutants and release/re-entry. Treat permanent exit as unknown unless supported; temporary release/inactivity is not automatically terminal. Estimate level/role transition probabilities with era/exposure context and no future affiliation information. Evaluate calibration, Brier/log loss and censor-aware survival metrics using T17 protocols. Connect arrival distributions and reason/coverage states to player/affiliate services. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Censored players are not negative completed labels, arrival CDF is monotone, verified prior debutants cannot become first-arrival prospects, and release/re-entry is represented. Independent toy survival expectations pass. Real horizon-specific scores report maturity and support; unsupported horizons cannot claim validation.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/development/test_arrival.py tests/development/test_survival.py tests/development/test_reentry.py -q
```

### T25 — Connect minor-league hitters to MLB production forecasts

- id: T25
- title: Connect minor-league hitters to MLB production forecasts
- status: pending
- model: strong
- depends: T24, T20
- independent: no

**Model rationale.** Combining arrival, translated ability and uncertain opportunity must avoid survivor-only projections.

**Brief.** Act as the **Hitting modeler**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Combine T23 translations, T24 arrival/transition and T19 opportunity into typed hitter development priors for baseball_forecast. Emit calendar-window MLB PA/count distributions with explicit zero-participation mass and conditional MLB skill, plus optional first-N-PA diagnostics with attainment probability and censor labels. Evaluate prospect contributions against age/level and no-bridge MLB-prior baselines on mature cold-player and organization-held-out cohorts. Add a minor-hitter dossier view explaining translation inputs and the uncertainty/coverage lane. Existing MLB veterans use their eligible MLB evidence rather than a second independent copy of the same minor history. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Mixture workload/count expectations match independently calculated cases. Never-debut and debut-but-low-PA players remain in primary evaluation. No double-counting of prior evidence; unsupported tracking is optional. Real paired bridge comparisons use identical cohorts and can return no-gain without blocking baseline output.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/development/test_hitter_bridge.py tests/development/test_hitter_selection.py tests/app/test_hitter_development.py -q
```

### T26 — Connect minor-league pitchers and role transitions to MLB forecasts

- id: T26
- title: Connect minor-league pitchers and role transitions to MLB forecasts
- status: pending
- model: strong
- depends: T24, T21
- independent: no

**Model rationale.** Pitcher promotion, starter-to-reliever conversion and workload create a distinct development problem.

**Brief.** Act as the **Pitching modeler**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Implement pitcher development priors combining translations, arrival and starter/reliever transition uncertainty. Generate calendar-window MLB appearances/starts/outs/BF and conditional K/BB/HR/contact outcomes, carrying broad uncertainty for sparse levels and no-play mass. Model first MLB opportunity separately from durable MLB role; distinguish rehab veterans and two-way players. Evaluate against age/level role priors and no-bridge baseline with mature outcome windows. Add pitcher development dossier evidence without implying medical recovery timelines. All bridge artifacts use the same versioned schema as hitter priors but retain target-specific semantics. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Role-change fixtures preserve legal exposures and demonstrate distinct starter/reliever workload outcomes. Censored/non-arrival/low-BF subjects remain correctly represented. Mature real paired comparisons report counts and uncertain/no-gain findings without manufacturing model wins.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/development/test_pitcher_bridge.py tests/development/test_pitcher_roles.py tests/app/test_pitcher_development.py -q
```

### T27 — Audit prospect selection, translations and organizational portability

- id: T27
- title: Audit prospect selection, translations and organizational portability
- status: pending
- model: strong
- depends: T25, T26
- independent: no

**Model rationale.** Prospect models can appear accurate solely through survival or organizational selection.

**Brief.** Act as the **Independent red team**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Independently reproduce development evaluations and audit participant enumeration, identity coverage, rehab filtering, release/re-entry, first-N exposure selection, as-of promotions, fitted translations and horizon maturity. Require T18 historical cohort-readiness before accepting model results; missing required inputs return to the data owner for prerequisite repair before modeling/evaluation is rerun, with gap accounting. Do not first acquire purportedly already-evaluated cohorts during acceptance. Verify universal coverage and held-out-organization behavior on both hitter and pitcher families. Register development gate and phase05 audit with supported/research/unavailable states by level/horizon. Add adversarial tests that demonstrate a survivor-only model would fail the gate. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Primary outcome populations include verified zero MLB contribution and distinguish unknown follow-up. No current-roster selection or holdout-fitted translations. Both organizations run without special code. Mature real evidence exists for each claimed validated target; missing coverage prevents that claim but does not erase listed players.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/audits/test_phase05.py -q
.venv/bin/python -m baseball_app evidence check --gate development --root var/mlb-platform --require-real --offline
```

## Phase 6 — Tracking challengers, roster opportunity and multi-year careers

### T28 — Evaluate tracking-enhanced hitter skill models

- id: T28
- title: Evaluate tracking-enhanced hitter skill models
- status: pending
- model: strong
- depends: T27
- independent: no

**Model rationale.** Added tracking must demonstrate incremental predictive information under uneven coverage.

**Brief.** Act as the **Hitting modeler**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Before fitting, materialize the frozen evaluation cohort's missing admitted tracking partitions through the existing ingest CLI in bounded batches, and save a tracking-readiness manifest; an unavailable optional lane stays unsupported, never fabricated. Implement a regularized/tabular hitter challenger using eligible EV/LA/direction distributions, discipline/contact, pitch-family response and bat-tracking fields where actually covered. Keep the universal champion and model the enhancement on comparable covered cohorts. Avoid current provider xStats as leakage-prone historical targets/features unless vintage-safe; do not train on retrospectively available bat speed for earlier snapshots. Fit feature transforms and coverage routing in training/validation only; freeze before final evaluation. Publish ablations, calibration and interval results and feature explanations that are descriptive rather than causal. Expose candidate/champion distinction through the service. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Disabling tracking returns the same universal prediction. Coverage masks cannot turn missing data into weak ability. If admitted tracking has sufficient preregistered support, paired real ablations use identical cohorts/cutoffs; promotion follows T17 policy and preserves a losing challenger as research. If optional tracking is denied, unavailable or insufficiently supported, the task can complete by recording a disabled/insufficient-support decision and proving unchanged universal fallback; it cannot claim a measured challenger result. Field/era schema tests and deterministic fixture inference pass.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/models/test_hitter_tracking.py tests/models/test_hitter_routing.py tests/evaluation/test_hitter_ablation.py -q
```

### T29 — Evaluate tracking-enhanced pitcher skill and arsenal models

- id: T29
- title: Evaluate tracking-enhanced pitcher skill and arsenal models
- status: pending
- model: strong
- depends: T27
- independent: no

**Model rationale.** Arsenal, measurement eras and role selection can create misleading pitcher model gains.

**Brief.** Act as the **Pitching modeler**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Before fitting, verify or complete the frozen cohort's admitted tracking partitions with the existing bounded ingestion CLI and a readiness manifest; reuse T28 snapshots rather than refetching. An infeasible optional lane remains unsupported with the universal champion retained. Implement a pitcher challenger using eligible velocity/movement/spin/release, pitch-mix, command/location proxies and contact/discipline where supported. Normalize units and measurement eras without asserting proprietary Stuff+/Pitching+ equivalence. Model starter/reliever context and out-of-distribution pitch families, with universal fallback. Compare on matched covered cohorts, fitting all preprocessing, calibration and routing inside eligible folds. Provide arsenal views and a stable pitcher conditional-skill interface for matchup work. Keep provider retrospective run values and future pitch selections out of pregame features. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Missing/shifted tracking cannot bypass universal fallback. 2026 coordinate and zone changes pass explicit compatibility tests. For an admitted, sufficiently supported tracking lane, real matched-cohort ablations and role subgroup scores determine promotion; no forced gain. Otherwise record a disabled/insufficient-support decision with evidence and test unchanged universal fallback; that is a valid task completion, not a validated challenger. Forecasts remain reproducible with model/feature/coverage lineage.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/models/test_pitcher_tracking.py tests/models/test_pitcher_routing.py tests/evaluation/test_pitcher_ablation.py -q
```

### T30 — Model roster opportunity, availability and constrained workload

- id: T30
- title: Model roster opportunity, availability and constrained workload
- status: pending
- model: strong
- depends: T28, T29
- independent: no

**Model rationale.** Talent projections must translate into feasible role and opportunity distributions across a roster.

**Brief.** Act as the **Development modeler**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Extend T19 workload with roster competition, positions/roles, public availability timelines, promotion uncertainty and replacement opportunity. Allocate team-season PA, starts and outs coherently, distinguishing current known roster from forecast retention/replacement. Use historically issued statuses where available and label retrospective reconstructions; never derive diagnosis or private medical facts. Support user-specified role/availability scenarios in separate scenario records. Two-way players share capacity, traded players cannot consume full opportunity on two teams, and unknown future roster slots receive explicit anonymous replacement mass. Evaluate workload forecasts independently from skill gains. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Roster allocations conserve configured team opportunity within each draw, role assignments are legal, and no player is duplicated across active team assignments. Future roster/status mutations do not change historical predictions. Missing public statuses use documented priors. Real workload comparisons report added-value uncertainty separately from hitter/pitcher skill.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/models/test_roster_workload.py tests/models/test_availability.py tests/models/test_replacement_allocation.py -q
```

### T31 — Generate joint one-to-five-year player trajectories

- id: T31
- title: Generate joint one-to-five-year player trajectories
- status: pending
- model: strong
- depends: T30
- independent: no

**Model rationale.** Multi-year forecasts require correlated development, role and attrition paths and mature validation.

**Brief.** Act as the **Development modeler**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Implement baseball_forecast career simulation using hitter/pitcher champions, development priors and T30 opportunity/role paths. Draw correlated latent player skill, aging/development, participation/attrition/re-entry and workload across horizons 1–5; never apply one fixed annual multiplier or assume an unchanged future club. Preserve team-neutral skill and scenario-specific production separately. Derive annual/cumulative count quantiles from joint paths; conditional rates remain undefined at no exposure. Compare with simple age/recency and static-role baselines on each mature horizon using T17 preregistration. Unsupported horizons remain explicit experimental scenarios. Add trajectory/distribution panels and downloadable sample summaries. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Seeded trajectories reproduce, reflect persistent player effects and legal roles/exposures, and accumulate counts from the same joint draws. Tests catch summing marginal quantiles and using immature five-year labels. Every validated horizon has its own nonempty real evaluation; uncertainty/assumptions are visible in UI and exports.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/forecast/test_career_paths.py tests/forecast/test_career_aggregation.py tests/app/test_career_outlook.py -q
```

### T32 — Audit tracking uplift and long-horizon forecast claims

- id: T32
- title: Audit tracking uplift and long-horizon forecast claims
- status: pending
- model: strong
- depends: T31
- independent: no

**Model rationale.** Enhanced models and multi-year targets create separate coverage and label-maturity traps.

**Brief.** Act as the **Independent red team**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. In fresh context audit tracking comparability, routing thresholds, preprocessing fit cutoffs, cohort/era support, status availability and joint career trajectories. Reproduce registered real evaluations from frozen artifacts and verify T18/T28/T29 readiness; missing required inputs return for prerequisite repair and re-evaluation rather than first acquiring a claimed evaluated cohort during audit. Disabled optional challengers need documented admission/support decisions and tested baseline fallback, not nonexistent ablations. Verify no horizon is called validated without mature evidence, and each career projection exposes its role/retention assumptions and no-play probability. Register career gate and reports/audits/phase06.*. Evaluate calibration and sharpness at each horizon without forcing monotonic intervals on individual players. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Promotion/retention decisions follow preregistration, sample/support reports are complete, and universal fallback always works. Gate rejects missing long-horizon evidence, retrospective data mislabeled as-issued, duplicate roster opportunity and independently summed percentile totals. Supported forecasts remain useful when every tracking challenger loses.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/audits/test_phase06.py -q
.venv/bin/python -m baseball_app evidence check --gate career --root var/mlb-platform --require-real --offline
```

## Phase 7 — Platoons, pregame information and game prediction

### T33 — Estimate shrunk platoon and pitch-family matchup effects

- id: T33
- title: Estimate shrunk platoon and pitch-family matchup effects
- status: pending
- model: strong
- depends: T32
- independent: no

**Model rationale.** Small split samples and manager selection make raw matchup averages unreliable.

**Brief.** Act as the **Baseball analyst**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Implement pooled/hierarchical handedness, switch-hitter side and pitch-family matchup effects from eligible observations, with count/exposure priors and uncertainty. Direct batter-versus-pitcher records are descriptive by default; any optional residual effect must be strongly regularized and separately validated. Address unequal opponent exposure and selection into historical lineups; report observational limits and do not call a scenario difference a proven causal improvement. Separate neutral hitter/pitcher strength from handedness and park adjustments to avoid double counting. Publish reusable rate-adjustment artifacts for the PA model plus interpretable split tables. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Zero/tiny head-to-head samples shrink toward pooled estimates rather than extremes. Switch-hitter fixtures use eligible batting side. Repeated park/hand adjustments are detected and rejected. Real temporal held-out comparisons include a no-matchup-effect baseline, support counts and uncertainty.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/matchup/test_platoon.py tests/matchup/test_pitch_family.py tests/matchup/test_small_samples.py -q
```

### T34 — Freeze pregame lineups, bullpen and environmental information

- id: T34
- title: Freeze pregame lineups, bullpen and environmental information
- status: pending
- model: strong
- depends: T33
- independent: no

**Model rationale.** A pregame forecast is invalid if it uses final lineups, postgame weather or later status revisions.

**Brief.** Act as the **Data engineer**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Before downstream matchup fitting, assemble a model-family readiness manifest for the frozen event and pregame evaluation windows, using explicit bounded acquisition through existing admitted adapters. Mark historical contexts with no issuance proof retrospective or unsupported before any backtest. Add timestamped probable/confirmed lineup and starter snapshots, eligible bench/roster roles, bullpen prior workload/rest, venue/roof status and optional issued weather forecasts via admitted adapters. T02 policy must cover each new exact source path before use. Historical weather must prove issuance before the prediction cutoff (individual model runs or equivalent); stitched historical weather alone is not sufficient. Build explicit day-ahead and confirmed-lineup input bundles. Unknown lineups/starters use a roster/usage-derived mixture, missing roof/weather use labeled scenarios, and postponed games do not produce stale scheduled-game forecasts. Save corrections immutably. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Historical fixtures with late lineup changes or weather revisions show only eligible information at each cutoff. Unknown inputs route to explicit mixtures, not realized starters. Bullpen rest uses only past games. Tests reject unsupported forecast issue times and preserve separate day-ahead/confirmed-lineup evaluation populations.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/matchup/test_pregame_snapshots.py tests/matchup/test_lineup_uncertainty.py tests/matchup/test_weather_vintages.py -q
```

### T35 — Build coherent plate-appearance matchup probabilities

- id: T35
- title: Build coherent plate-appearance matchup probabilities
- status: pending
- model: strong
- depends: T34
- independent: no

**Model rationale.** Combining two-sided skill, context and event probabilities requires probabilistic consistency.

**Brief.** Act as the **Simulation engineer**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Implement PA outcome prediction from hitter/pitcher champions, T33 effects and T34 information bundles. Start with a regularized neutral event model with trained interaction/context adjustments; keep official event categories mutually exclusive and complete, including strikeouts, walks/HBP, hits, batted-ball outs/errors/fielder choices, sacrifices and interference under the versioned scoring definitions. Separate events that do not count as an official PA from ordinary PA completion; do not force every reached-base event into a hit or walk. Estimate opponent arsenal before the PA rather than using the pitch sequence that actually follows. Return event distributions and uncertainty with fallback lanes. Evaluate proper scores/calibration versus pooled skill/no-interaction baselines on temporally held-out PA/game blocks; aggregate repeated observations appropriately. Do not force pitcher and hitter estimates together by arbitrary multiplication. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Outcome probabilities are finite, bounded and sum to one; unsupported matchup inputs fall back safely. Empty head-to-head does not prevent forecasts. Future pitch selection has no effect on earlier predictions. Real comparisons isolate added interaction value and contain game-clustered uncertainty.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/matchup/test_pa_probabilities.py tests/matchup/test_skill_blending.py tests/evaluation/test_pa_backtest.py -q
```

### T36 — Implement the game-state and player-stat simulator

- id: T36
- title: Implement the game-state and player-stat simulator
- status: pending
- model: strong
- depends: T35
- independent: no

**Model rationale.** Base/out transitions, legal substitutions and reconciled player totals demand concentrated implementation and review.

**Brief.** Act as the **Simulation engineer**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Build the baseball_forecast PA/base-out game simulator using T35 distributions and T34 pregame uncertainty. Version season/game-type rules from authoritative implementation-time sources: innings/endings, walk-offs, extra innings, DH/two-way and substitution/bullpen constraints. Include starter exposure/role, times-through-order, bullpen availability, base advancement, defensive/catching/running effects where measured, and clearly documented fallbacks. Handle postponed/suspended/doubleheader context explicitly. Derive runs, player batting/pitching counts, innings and game win distributions from the same event ledger, with seeded draws and common-random-number comparison support. Persist forecasts before outcomes are known. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Independent fixture games cover walk-offs, shutouts, extra innings, a two-way lineup, substitutions, errors/unearned runs, inherited runners and suspended-game handling. Runs and offensive/defensive counts reconcile; pitcher outs equal defensive outs; games terminate legally and no final tie is silently forced by a simulation cap. Unsupported rare rules produce explicit errors. Repeated seed/snapshot reproduces output.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/simulation/test_game_state.py tests/simulation/test_base_advancement.py tests/simulation/test_game_rules.py tests/simulation/test_stat_reconciliation.py -q
```

### T37 — Independently validate matchup and game forecasts

- id: T37
- title: Independently validate matchup and game forecasts
- status: pending
- model: strong
- depends: T36
- independent: no

**Model rationale.** A plausible simulation is not evidence of calibrated pregame predictive performance.

**Brief.** Act as the **Independent red team**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Audit all C8 invariants and independently replay fixture ledgers. Run the preregistered historical pregame evaluation with day-ahead and confirmed-lineup populations kept separate, respecting actually archived information. Reconstructed-lineup experiments are labeled retrospective, not strict forecasts. Compare win/run/player distributions to simple home/strength and player baselines; report calibration, interval width/coverage and interaction ablations. Require T34 readiness for every claimed evaluation population; absent required inputs return for prerequisite repair before model/evaluation rework, rather than filling a purported completed backtest after the fact. Register matchup gate and phase07 report with unsupported-context reasons and tested rule versions. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Every simulation invariant and cutoff poison test passes; real evaluation is nonempty and exposes available information. A losing matchup challenger retains the simpler champion. Gate rejects future lineups/weather, omitted postponed games mis-scored as losses and model results without baseline or calibration evidence.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/audits/test_phase07.py -q
.venv/bin/python -m baseball_app evidence check --gate matchup --root var/mlb-platform --require-real --offline
```

## Phase 8 — Season simulation and organizational scenarios

### T38 — Simulate remaining and next MLB seasons

- id: T38
- title: Simulate remaining and next MLB seasons
- status: pending
- model: strong
- depends: T37
- independent: no

**Model rationale.** Team/player opportunity, real schedules and postseason rules must remain coherent across repeated games.

**Brief.** Act as the **Simulation engineer**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Implement season simulation with completed results fixed at cutoff and remaining eligible games from the official schedule. Share player skill/availability and team latent draws across games, rotate/rest pitching roles, and reconcile counts/opportunity across teams. Use effective-dated standings/tiebreak/postseason rules checked against authoritative sources during this task. For unpublished next-season schedules, use a named schedule scenario, never fabricated official fixtures. Produce win distributions, standings and postseason probabilities with Monte Carlo error and model uncertainty. Backtest preseason and in-season forecasts separately versus simple strength/record baselines. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** League wins equal league losses per completed simulated game, no game is played twice and completed outcomes remain unchanged. Player/team workloads reconcile and scheduled/postponed cases are explicit. Fixture standings/tiebreaks match independent examples. Real mature season evaluations exist for every validated product label.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/simulation/test_season.py tests/simulation/test_standings_rules.py tests/simulation/test_season_workload.py tests/evaluation/test_season_backtest.py -q
```

### T39 — Build the feasible lineup and platoon scenario optimizer

- id: T39
- title: Build the feasible lineup and platoon scenario optimizer
- status: pending
- model: strong
- depends: T37, T30
- independent: no

**Model rationale.** An optimizer can exploit uncertain estimates and illegal rosters unless feasibility and uncertainty are explicit.

**Brief.** Act as the **Simulation engineer**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Implement an analyst-controlled scenario optimizer for lineup order, left/right platoon pairs, bench choices and starter/bullpen assumptions under roster, position, DH/two-way, workload and applicable substitution constraints. Use common random draws within the scenario search, then freeze the chosen lineup and evaluate its reported advantage against the reference on fresh paired draws independent of the search stream. Report Monte Carlo error separately from model uncertainty; do not use the selection sample to claim a reliable advantage. Show expected differences, intervals, exposure assumptions and coverage. Do not call historical manager-selection associations causal. Prevent tiny-sample split exploitation through the frozen shrinkage/routing policy. Provide deterministic exhaustive enumeration for a small fixture roster to validate any larger search heuristic, and expose objective/constraint reasons rather than a black-box best lineup. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Every output lineup is legal under its explicit scenario and no player occupies incompatible roles. Small-roster optimizer matches brute-force objective within stated simulation tolerance. Identical scenarios have zero paired difference; uncertain differences are shown as uncertain. Separate seeded search/report streams are enforced, and an exchangeable no-skill-difference fixture cannot acquire a claimed reliable advantage merely by searching many lineups. Current source rosters are never mutated by analyst changes.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/scenarios/test_lineup_constraints.py tests/scenarios/test_optimizer_oracle.py tests/scenarios/test_paired_comparisons.py -q
```

### T40 — Connect organizational pipelines to multi-year team scenarios

- id: T40
- title: Connect organizational pipelines to multi-year team scenarios
- status: pending
- model: strong
- depends: T38, T39, T31
- independent: no

**Model rationale.** Long-term team outlooks must expose unknown roster and schedule assumptions instead of promising future transactions.

**Brief.** Act as the **Development modeler**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Combine joint player/development trajectories, T30 replacement/retention allocation and season simulation into organizational scenarios over horizons 1–5. Expose current-roster retention, prospect arrival/role opportunity, anonymous replacement and user-specified additions/removals as assumptions. Preserve shared uncertainty and resource limits across roster slots and years; do not double count traded or two-way players. Show team-neutral farm contribution and scenario-conditioned production separately. Use a labeled schedule/league-strength model when future schedules or opponent rosters are unknown. Evaluate a fixed historical scenario policy where possible, without using realized later transactions to score a purported historical forecast. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Team totals derive from coherent shared trajectories and include replacement for unassigned opportunity. Scenario edits leave actual source rosters immutable. Every multi-year result names roster/schedule policy and validation status. Tests catch future-transaction leakage and duplicated prospects/opportunity.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/scenarios/test_organization_outlook.py tests/scenarios/test_retention_replacement.py tests/scenarios/test_future_rosters.py -q
```

### T41 — Audit season, platoon and organizational scenario claims

- id: T41
- title: Audit season, platoon and organizational scenario claims
- status: pending
- model: strong
- depends: T40
- independent: no

**Model rationale.** Optimization and multi-year aggregation require independent feasibility and honest scenario labeling.

**Brief.** Act as the **Independent red team**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Review T38–T40 independently with the brute-force fixture oracle, count conservation and issued-cutoff attacks. Reproduce season evaluations and inspect roster/schedule assumptions. Verify full-season versus rest-of-season labeling, incomplete-year handling, Monte Carlo error, model uncertainty and consistency across player/team projections. Register team-scenarios gate and phase08 report. Scenario functionality can pass with explicit research/insufficient-support labels, but those labels cannot satisfy validated forecast claims. Missing official future schedules must remain visible. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Impossible lineups/workloads and fabricated-official schedules are blocked. Aggregate season results and individual forecasts reconcile from common draws. Real completed-season evaluations support claimed model status; paired scenario intervals and observational limitations remain visible. No current-season partial result is scored as a final season.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/audits/test_phase08.py -q
.venv/bin/python -m baseball_app evidence check --gate team-scenarios --root var/mlb-platform --require-real --offline
```

## Phase 9 — Complete analyst workflows and evidence surfaces

### T42 — Complete forecast, scenario and evidence API contracts

- id: T42
- title: Complete forecast, scenario and evidence API contracts
- status: pending
- model: mid
- depends: T41
- independent: no

**Model rationale.** The modeling interfaces are now fixed; this work exposes them consistently without new scientific logic.

**Brief.** Act as the **Product engineer**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Extend the shared service/FastAPI layer with player/year trajectories, development/arrival, pregame/game, season, platoon/scenario CRUD and evaluation/model/source-health endpoints. Enforce C5 forecast schema, cutoff/target/snapshot IDs and distinction between observed, conditional, projected and hypothetical results. Version scenario inputs, reject incompatible model/data versions and protect source tables. Add bounded asynchronous local job submission/status for explicitly requested refresh or heavy scenario work; ordinary page reads must not train/fetch. Paginate/summarize large draws and export reproducible artifact links/metadata. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** API contract tests cover every forecast family, unsupported horizon, stale model, invalid scenario, cancelled/failed jobs and backward-compatible response schemas. Exported summaries equal service results. Corrupt lineage, foreign-root paths and accidental source writes fail; requests do not trigger hidden external traffic.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/api/test_forecasts.py tests/api/test_scenarios.py tests/api/test_jobs.py tests/api/test_evidence.py -q
```

### T43 — Complete the interactive forecasting and matchup workspaces

- id: T43
- title: Complete the interactive forecasting and matchup workspaces
- status: pending
- model: mid
- depends: T42
- independent: no

**Model rationale.** The UI presents tested numerical services and explicit analyst choices.

**Brief.** Act as the **Product engineer**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Extend Streamlit with annual/career player outlooks, organization development boards, projected rosters, matchup/arsenal/platoon lab and team-season scenarios. Link filters and selected entities from the existing explorer. Add chart/table comparisons of observed and forecast distributions, explanation of baseline versus challenger, probability of no MLB workload and conditional rates. Let users adjust feasible roster/lineup/role/weather scenarios, reset to baseline and save locally. Provide keyboard-friendly inputs, readable tables, plot alternatives and clear loading/error/empty states. No unsupported ranks, invented commentary or deterministic five-year promises. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** AppTest journeys compare MLB and minor hitters/pitchers, switch handedness/lineups, save/reload a scenario, compare annual and multi-year outlooks, and navigate from team to prospect evidence. Every view honors the selected cutoff/snapshot; unknown data and uncertain lineup benefits are visible. Actual rosters and published forecasts stay immutable.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/app/test_forecast_workspaces.py tests/app/test_matchup_lab.py tests/app/test_scenario_workflows.py -q
```

### T44 — Add model evidence, coverage health and reproducible exports

- id: T44
- title: Add model evidence, coverage health and reproducible exports
- status: pending
- model: mid
- depends: T43
- independent: no

**Model rationale.** Users need readable evidence and exports rather than new modeling methods.

**Brief.** Act as the **Product engineer**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Build model/evaluation and data-health pages showing champion/baseline/challenger decisions, real cohort support, calibration/error/interval plots, horizon and coverage gaps, source freshness and failed jobs. Link any player/game projection to its card, assumptions and source/model manifest. Implement CSV/JSON and printable HTML exports carrying filters, snapshot/cutoff, model/scenario and metric definitions; honor source redistribution flags and avoid embedding bulk restricted data. Add saved analyst reports/watchlists with clear refresh context. Provide concise field/tooltips explaining probability, interval and conditionality in plain baseball language. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Exports regenerate the same values for a pinned snapshot, distinguish experimental scenarios and contain required provenance. A failed challenger and unavailable minor tracking remain visible. Pages cannot suppress losing metrics or replace missing values with zero. Restricted source payloads are not exposed by export endpoints.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/app/test_model_evidence.py tests/app/test_data_health.py tests/exports/test_reproducibility.py tests/exports/test_source_permissions.py -q
```

### T45 — Independently test the complete analyst application

- id: T45
- title: Independently test the complete analyst application
- status: pending
- model: strong
- depends: T44
- independent: no

**Model rationale.** End-to-end usability and numeric consistency need review beyond component tests.

**Brief.** Act as the **Independent red team**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Launch the local application and independently exercise M1–M4 user journeys in the available browser using its skill, plus automated Streamlit/service tests. Verify league-to-affiliate-to-player navigation, hitter/pitcher comparison, forecast changes, platoon constraints, season scenarios, source health and export consistency on the real snapshot. Capture review evidence for normal, empty/stale, missing-tracking and failure states; check keyboard navigation, readable labels and absence of clipped critical tables. Register application gate and phase09 audit; send implementation fixes to product/owning roles rather than approving self-fixes. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** All principal journeys work locally and visible numbers match service/source/model evidence. No future information or cutoff mixing enters pages; experimental/conditional labels survive exports. Automated coverage and documented actual browser inspection are both required, not screenshot-only acceptance.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/audits/test_phase09.py tests/app tests/api tests/exports -q
.venv/bin/python -m baseball_app evidence check --gate application --root var/mlb-platform --require-real --offline
```

## Phase 10 — Historical scale, operations and independent release

### T46 — Complete admitted historical backfills and all-team forecast publication

- id: T46
- title: Complete admitted historical backfills and all-team forecast publication
- status: pending
- model: strong
- depends: T45
- independent: no

**Model rationale.** Production-scale coverage must be reconciled across organizations, eras and horizons without hiding incomplete history.

**Brief.** Act as the **Data engineer**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Run resumable admitted backfills for the T02 realized windows: target MLB/MiLB aggregate history from 2010 where available, MLB tracking from 2015 and MiLB tracking only admitted covered seasons/parks. Use bounded batches and measured resource limits; reuse source snapshots and do not refetch by each organization. Generate all-organization universal forecasts, coverage-routed enhancements and supported horizon artifacts from frozen champion releases. Do not call incomplete current-season outcomes final labels. Save per-partition/source/org/level coverage, counts, watermark and quarantine reports, with exact requested-versus-observed windows. Missing optional/private fields never trigger unauthorized scraping; missing required history blocks the affected release claim. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** All expected current organizations and known affiliated players appear in publication with forecast or reason; shared game events are unique. Backfill can resume after interruption without data loss or duplicates. --require-real gate detects missing required partitions, false complete states and absent empirical support; observed gaps are explicit.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/operations/test_backfill.py tests/operations/test_all_organizations.py -q
.venv/bin/python -m baseball_app evidence check --gate all-team-data --root var/mlb-platform --require-real --offline
```

### T47 — Harden incremental refresh, publication and recovery

- id: T47
- title: Harden incremental refresh, publication and recovery
- status: pending
- model: strong
- depends: T46
- independent: no

**Model rationale.** Daily operation must recover from source changes and interrupted writes without corrupting published forecasts.

**Brief.** Act as the **Release engineer**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Implement a restartable local refresh DAG over ingest, normalization, quality, scoring and publication with source watermarks/revision lookback, writer locks, job statuses and atomic release pointers. Retraining is explicit/versioned or scheduled by documented policy, never on every page read. Add freshness/schema/population/forecast drift monitors, storage compaction, backups/restore and rollback to last-good snapshot. Measure cold/warm refresh elapsed time, memory/disk growth and representative query latency on the actual laptop, document the measured envelope and enforce configurable ceilings. Provide scheduling-ready command/runbook but do not install a recurring automation in the architect/build without a scheduling request. Optional object-store support is justified only by a measured need. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Failure-injection tests during every publish stage preserve readable old output. Duplicate job runs are serialized/idempotent; corrupt caches and schema drift stop affected updates visibly. A real scratch restore reproduces manifests/query totals and verified predictions. Measured resource report uses real runs, not estimates disguised as benchmarks.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/operations/test_refresh.py tests/operations/test_recovery.py tests/operations/test_monitoring.py -q
.venv/bin/python -m baseball_app evidence check --gate operations --root var/mlb-platform --require-real --offline
```

### T48 — Reproduce final empirical evaluations and freeze the release registry

- id: T48
- title: Reproduce final empirical evaluations and freeze the release registry
- status: pending
- model: strong
- depends: T47
- independent: no

**Model rationale.** Final model status must be determined independently on preregistered mature data.

**Brief.** Act as the **Independent test author**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Using T17 preregistration and the final T46 data manifest, independently reproduce all claimed hitter/pitcher/workload/development/career/PA/game/season evaluations. Validate untouched holdout eligibility, row counts, vintage class, subgroup support, baseline comparison and interval/calibration evidence. Record champion/retained-baseline/research/unsupported decisions for every target/horizon/coverage lane, with artifact hashes and fit cutoffs. A failed challenger remains recorded. If a final holdout was previously inspected, do not silently call it untouched: freeze the prior decision, document reuse and reserve new eligible evidence for future promotion. Register final-evaluation gate and reports/release/model_registry.*. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Every model exposed as validated has nonempty mature real evidence and the correct preregistration/lineage. Independent scoring reproduces reported metrics within numerical tolerance. Poisoned future-label and altered-data controls fail. The registry accepts honest baseline wins and insufficient-support states but rejects unsupported predictive claims.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/evaluation/test_release_registry.py tests/audits/test_final_evaluations.py -q
.venv/bin/python -m baseball_app evidence check --gate final-evaluation --root var/mlb-platform --require-real --offline
```

### T49 — Finish documentation, local installation and offline CI

- id: T49
- title: Finish documentation, local installation and offline CI
- status: pending
- model: mid
- depends: T48
- independent: no

**Model rationale.** Documentation and CI consolidate established workflows without new modeling decisions.

**Brief.** Act as the **Release engineer**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. Update README for rangers-ai league-wide scope and delivered milestones; document local installation/launch, source admissions/attribution, backfill/refresh/train/evaluate commands, model limitations, target definitions, scenario semantics and recovery. Preserve legacy usage and the historical report cutoff. Configure CI for locked install, layer/contracts/unit/integration/AppTest/exports and small offline end-to-end fixtures, without production datasets or credentials. Add runnable smoke/demo command using clearly labeled fixtures and a separate real-data startup command. Document measured resource requirements and exact model release status. Keep unsupported/paid-source enhancements and deferred scope separate from delivered functionality. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** Clean temporary install runs the documented fixture pipeline and all offline checks with network disabled after dependency setup. Documentation links resolve and commands parse. Fixture/demo mode is visibly labeled and cannot pass real-data release gates. Git changes contain code/docs/small allowed fixtures, not new raw lakes, model binaries or secrets.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/operations/test_install_smoke.py tests/operations/test_documented_cli.py tests/operations/test_artifact_hygiene.py -q
```

### T50 — Perform the independent end-to-end release decision

- id: T50
- title: Perform the independent end-to-end release decision
- status: pending
- model: strong
- depends: T49
- independent: no

**Model rationale.** Final acceptance must connect operational data, numerical correctness, empirical support and actual user journeys.

**Brief.** Act as the **Independent red team**. Work in this repository and use the prerequisites listed above plus PLAN.md as inputs. In a fresh reviewer context audit all PLAN definition-of-done items and every milestone evidence gate. Independently rerun offline checks, real-manifest/forecast/evaluation verification, restored snapshot queries and principal app journeys. Confirm all-org scope, both player families, minors coverage, annual/career/platoon/team products, honest unsupported statuses, rule/version/time contracts and preserved legacy files. Record reports/release/acceptance.json and .md with itemized evidence paths, hard findings, limitations and supported release surfaces. Do not declare scientific superiority or complete empirical coverage where the source audit found missing data; distinguish delivered functionality from target-level research support. Register final-release gate and return unresolved defects to owning roles. Handoff the owned code/docs/tests and immutable evidence to the next dependent task; do not implement later tasks.

**Acceptance.** All hard correctness/lineage/coherence/operational gates pass, all current organizations are accounted for and at least the real baseline products are supported. Each claimed validated target has mature evaluation; every unsupported horizon/source has an explicit visible limitation. All legacy hashes match, no other repo/history is changed, and final report can be independently reproduced from the saved manifests. No task is marked done solely because a pass JSON exists.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests -q
.venv/bin/python -m baseball_app legacy check --manifest docs/legacy_inventory.json
.venv/bin/python -m baseball_app evidence check --gate final-release --root var/mlb-platform --require-real --offline
```

## Model pins and role handoffs at a glance

Pins resolve from the installed Codex pricing file at execution time. Current `strong` resolves upward to Sol; `mid` resolves to Terra. Astra was used for planning, not silently priced as either tier.

| Task | Responsible role | Pin | Rationale |
|---|---|---|---|
| T01 | Platform engineer | mid | Packaging and a preservation inventory are bounded once the layer contract is fixed. |
| T02 | Data-source scout | strong | Coverage, permitted access and historical timestamps determine what can be claimed scientifically. |
| T03 | Independent test author | strong | Independent expected outcomes and adversarial cases prevent every downstream task from testing its own assumptions. |
| T04 | Platform engineer | strong | Atomic storage, revision history and eligibility are cross-cutting failure points. |
| T05 | Independent red team | strong | An independent check of timestamps and atomic publication prevents a compromised foundation from propagating. |
| T06 | Identity steward | strong | Trades, affiliate changes and unresolved identities require careful temporal modeling. |
| T07 | Data engineer | mid | The source and canonical contracts constrain a bounded MLB adapter implementation. |
| T08 | Data engineer | strong | Sparse lower-level history, roster selection and league changes need more than an MLB adapter copy. |
| T09 | Data engineer | strong | Tracking completeness, schema eras and duplicate pitch keys are central to valid enhancements. |
| T10 | Data engineer | mid | Versioned imports and source reconciliation follow the established adapter interface. |
| T11 | Independent red team | strong | Real coverage and reconciliation must be verified independently of adapter authors. |
| T12 | Baseball analyst | strong | Correct baseball denominators and provider metric boundaries are more important than superficial numerical agreement. |
| T13 | Baseball analyst | strong | Context neutralization and compatibility require careful interpretation of existing research methods. |
| T14 | Product engineer | mid | Read-only query endpoints are bounded by canonical contracts and existing analytical services. |
| T15 | Product engineer | mid | A focused analyst UI can be implemented on the already-tested service contracts. |
| T16 | Independent red team | strong | The first complete data-to-product path needs independent numerical and user-journey checks. |
| T17 | Independent test author | strong | Evaluation populations, maturity and test isolation must precede model selection. |
| T18 | Platform engineer | strong | Feature eligibility and target maturity are the main scientific integrity boundary. |
| T19 | Development modeler | strong | Volume and no-play probability must be separated from conditional ability for both player types. |
| T20 | Hitting modeler | strong | Joint batting outcomes and workload-conditioned rates need consistent probabilistic construction. |
| T21 | Pitching modeler | strong | Pitcher roles, outs and run outcomes require a distinct formulation from hitter projections. |
| T22 | Independent red team | strong | A fresh audit must verify real temporal evidence and user-facing forecast semantics. |
| T23 | Development modeler | strong | Cross-level translation must address selected movers and changing environments without leakage. |
| T24 | Development modeler | strong | Time-to-arrival and incomplete careers require explicit censor-aware targets. |
| T25 | Hitting modeler | strong | Combining arrival, translated ability and uncertain opportunity must avoid survivor-only projections. |
| T26 | Pitching modeler | strong | Pitcher promotion, starter-to-reliever conversion and workload create a distinct development problem. |
| T27 | Independent red team | strong | Prospect models can appear accurate solely through survival or organizational selection. |
| T28 | Hitting modeler | strong | Added tracking must demonstrate incremental predictive information under uneven coverage. |
| T29 | Pitching modeler | strong | Arsenal, measurement eras and role selection can create misleading pitcher model gains. |
| T30 | Development modeler | strong | Talent projections must translate into feasible role and opportunity distributions across a roster. |
| T31 | Development modeler | strong | Multi-year forecasts require correlated development, role and attrition paths and mature validation. |
| T32 | Independent red team | strong | Enhanced models and multi-year targets create separate coverage and label-maturity traps. |
| T33 | Baseball analyst | strong | Small split samples and manager selection make raw matchup averages unreliable. |
| T34 | Data engineer | strong | A pregame forecast is invalid if it uses final lineups, postgame weather or later status revisions. |
| T35 | Simulation engineer | strong | Combining two-sided skill, context and event probabilities requires probabilistic consistency. |
| T36 | Simulation engineer | strong | Base/out transitions, legal substitutions and reconciled player totals demand concentrated implementation and review. |
| T37 | Independent red team | strong | A plausible simulation is not evidence of calibrated pregame predictive performance. |
| T38 | Simulation engineer | strong | Team/player opportunity, real schedules and postseason rules must remain coherent across repeated games. |
| T39 | Simulation engineer | strong | An optimizer can exploit uncertain estimates and illegal rosters unless feasibility and uncertainty are explicit. |
| T40 | Development modeler | strong | Long-term team outlooks must expose unknown roster and schedule assumptions instead of promising future transactions. |
| T41 | Independent red team | strong | Optimization and multi-year aggregation require independent feasibility and honest scenario labeling. |
| T42 | Product engineer | mid | The modeling interfaces are now fixed; this work exposes them consistently without new scientific logic. |
| T43 | Product engineer | mid | The UI presents tested numerical services and explicit analyst choices. |
| T44 | Product engineer | mid | Users need readable evidence and exports rather than new modeling methods. |
| T45 | Independent red team | strong | End-to-end usability and numeric consistency need review beyond component tests. |
| T46 | Data engineer | strong | Production-scale coverage must be reconciled across organizations, eras and horizons without hiding incomplete history. |
| T47 | Release engineer | strong | Daily operation must recover from source changes and interrupted writes without corrupting published forecasts. |
| T48 | Independent test author | strong | Final model status must be determined independently on preregistered mature data. |
| T49 | Release engineer | mid | Documentation and CI consolidate established workflows without new modeling decisions. |
| T50 | Independent red team | strong | Final acceptance must connect operational data, numerical correctness, empirical support and actual user journeys. |
