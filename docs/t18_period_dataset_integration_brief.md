# T18: integrate MiLB period inputs without changing the evaluation contract

Status: period dataset integration deferred by Astra integration decision on 2026-09-06 UTC. The chronology prerequisite below remains active. Source adapter acceptance is recorded in `docs/evidence/t18_period_aggregate_source_review.v1.json`; its acquisition-only manifests remain `training_ready=false`. Preserve the accepted adapter and this conditional design, but do not implement the second dataset route without a renewed efficiency case.

Reason: independent Sol review found that strict ordinary-game timing requires per-game completion evidence; the April snapshot alone has 1,396 unresolved ordinary performance intervals for the frozen July cutoff. The period route would add team/group pagination and a second feature representation while retaining those game requests plus schedule and population obligations. Detailed feeds already contain both completion-clock evidence and game box/player lines. Prefer planning a bounded feed-backed extension of the existing game path, with independent raw-to-canonical reconciliation, rather than implementing the period wrapper below. This is a source-representation decision, not permission to relax chronology, skip requested historical cohorts, or claim training readiness. No expanded feed acquisition has yet been dispatched under this decision.

Implementation owner and independent verification: Platform engineer, `gpt-5.6-sol`, reasoning `high`. Astra is reserved for orchestration, integration, and final acceptance; Astra is a recovery path only after a documented worker failure. One implementation owner coordinates shared files; no parallel edits to those files. No network acquisition, model fitting, T17 edits or execution-kit status changes are part of this brief. Actual acquisition stays with the existing single source worker. This policy update supersedes the stale Astra reviewer label without rewriting historical assignments.

## Blocking first step: source-backed chronology repair

Complete and independently accept this prerequisite before period integration or real cohort acceptance. The cached April snapshot `4e934fbfbaba9e63` supplies 19 batting observations and 86 PA for game 781382 at April 4, 2025 23:59:59Z. The raw schedule says it resumed April 6 at 16:15Z. The current loader admits all 19 observations at an April 5 23:59:59Z cutoff. This is an actual future-outcome leak.

Bounded owner brief: add a versioned MiLB feature chronology resolver over the source manifest's authenticated raw schedule/lifecycle evidence, joined by source game ID. Reuse the accepted lifecycle resolver and raw-store verification. Preserve canonical official dates and raw snapshots. Bind the chronology result, source hashes and resolver code in new dataset contracts; both initial build and reload must use it. Integrate first with `snapshot_inputs.py` and the population timing in `pipeline.py`, then reuse it in the period branch. If needed, add one small chronology module and focused tests. No new source policy, model, generic time framework or frozen T17 change is needed.

Distinguish an actual completion instant, a source-supported completion-date convention, and an unresolved completion interval. Known resume/start times establish that final performance cannot precede those times; they are not completion times. Do not fix the bug by replacing official-date midnight with `resumeDate` or an invented end-of-day completion. Obtain supported completion evidence from already bound artifacts where possible. Any additional source acquisition belongs to the existing worker and source-owner procedure. If only a lower bound is known, a cutoff before it rejects; a cutoff within unresolved timing cannot admit final performance. A later authenticated retrieval is an upper bound on final availability, not proof of the historical completion date. Record the uncertainty explicitly and require fallback evidence for affected historic cutoffs.

The same timing rule must govern count eligibility, participant facts derived from games, and latest-level/role evidence. A performance row must not disappear silently while a feature is marked complete: either resolve its allocation, mark the affected feature window incomplete/unsupported, or prevent that cohort's real readiness claim. Unaffected ordinary games retain the accepted behavior. If changed code requires new dependent evidence, write a chronology addendum and new contract IDs; do not overwrite old snapshots or retroactively revise the old acceptance report.

Independent acceptance: reproduce the exact 781382 April 5 attack and reject its 86 PA; cover 779873 across April 22/23; test that merely supplying a resume time cannot claim completed counts at that instant; prove a genuinely resolved completion case becomes eligible after its supported boundary. Reject rehashed false chronology, unbound schedule evidence and conflicting game identity. Verify public build and reload agree, ordinary-game controls remain supported, and readiness cannot bypass an unresolved boundary. This is the prerequisite gate; missing completion evidence is a concrete data gap, not permission to invent timestamps.

Integration clarification after independent review, 2026-09-06 UTC: legacy v4 compatibility must not disable chronology safety for affected MiLB inputs. Preserve valid ordinary/MLB replay where supported, but reject an affected legacy contract rather than reproduce the known leak. This supersedes the unconditional “Keep old v4 dataset replay unchanged” sentence below. Also compare authenticated schedule game ID, canonical away/home teams, season and game type; internal consistency alone does not bind source evidence to canonical rows. An unresolved completion interval can overlap the lookback even when its official date precedes the lookback. Finally, game 780034 starts after its old official-date EOD proxy: a later start-date EOD can remain an explicitly labeled date-grain convention, but is not a proven completion upper bound. Strict UTC readiness requires supported timing; no arbitrary overnight-duration assumption or cutoff reinterpretation is authorized.

## Objective and minimum architecture

Add **one immutable MiLB period-backed year wrapper** and a typed feature-input branch to the current public build → persist → reload → readiness → real-audit path. Keep MLB labels and event history on the accepted game-backed route. Do not build a generic source framework or a second modeling pipeline.

Read the T18 brief in `tasks/kits/mlb-analysis-platform/TASKS.md`, D5 of its PLAN, the frozen preregistration, the source review, `docs/t18_milb_period_aggregate_design.md`, and the current pipeline, datasets, features, snapshot inputs, annual rollup, readiness and real auditor before implementation.

Current constraints that determine the implementation:

- `_canonical_sources` currently calls `load_player_game_observations` for every snapshot. Period wrappers need explicit dispatch, not empty or invented player-game files.
- `_derive_semantics` currently derives labels from MLB target observations and verifies MLB target coverage. MiLB period performance must not become MLB arrival or workload events.
- `FeatureObservation.event_at` and `observation_count` describe dated observations. Do not pack a month into a synthetic event at month end or call the number of aggregate rows a game count.
- Existing population facts do not carry DOB/level/role, and the public builder rejects caller-supplied context. The accepted route may leave context unknown. Add only independently source-backed context in the new version; do not silently fill it from `CohortExample`.

## Wrapper: references plus separate evidence

Use an explicit schema/assembly identifier such as `milb_period_year_v1` and a new content-addressed namespace. A wrapper binds:

1. Season, admitted era sports, regular-season scope, retrospective vintage, source/config/code hashes and dated identity manifests.
2. The complete expected source team × group × calendar-month matrix, derived from raw season/sport team catalogs. Each cell references an authenticated persisted period collection. Preserve source-empty cells as source-empty, not zero workload or no scheduled games.
3. Twelve monthly raw schedule inventories for each sport, their exact request windows and fixed December 31 outcome cutoff; lifecycle resolution across months; schedule-derived game/team/org/level denominators and explicit unresolved/no-play states. This inventory may contain real source game IDs but no fabricated player-game performance.
4. Separately bound roster/transaction/participant evidence, dated affiliations and context evidence. Store the provider's actual observation/effective dates and source fields. A team catalog alone is not a player population.
5. Optional exact-boundary period collections and narrowly required game evidence. Mark these as alternative query supports, not extra observations to add to the base monthly totals.

Store no redundant fake `game.parquet` solely to satisfy the old loader. Preserve existing wrappers and accepted reports. A new wrapper version with additional boundary references gets a new immutable identity; contracts continue to bind the exact version used.

## Exact cutoff selection

For each actual train/evaluation row, use its frozen feature cutoff `C` and the existing interval **[C − 1095 elapsed days, C]**. Enumerate these windows from frozen folds and materialized cohort inputs, not a new arbitrary calendar. Do not substitute three calendar years, annual totals or final-fold dates for development rows. Labels retain their existing inclusive target endpoints and frozen maturity/follow-up conventions.

Add a deterministic period-selection plan keyed by window, team, group and source revision. Select complete interior months and exact boundary periods; selected supports must be disjoint and cover the intended source-date support exactly. Base months and overlapping supplements must never both contribute. Missing a boundary is incomplete, not an instruction to round outward or prorate. Mixed cached game/period inputs must have an explicit nonoverlapping allocation, with conflicts rejected.

The new feature aggregation branch sums whitelisted primitives directly from typed period rows, preserving batting/pitching namespaces, nulls and exposure semantics. It also records the selected period-plan digest and period support bounds. Reuse fold-bound preprocessing and public contract persistence. Use a new feature/dataset version so period-count metadata is not mislabeled as the old observation count. Where a field cannot retain its old meaning, add an explicit period-specific field or leave it unavailable; do not fabricate a last event time.

### Official date versus completion

The admitted period API filters inclusive **official dates**, not actual completion instants. For ordinary full-date windows this may match the accepted MiLB date proxy, but must be proved, not inferred from HTTP success. Inspect schedule lifecycle evidence for postponed/resumed/suspended games and any game whose official date and supported event/completion date straddle a boundary.

For an affected boundary, carve the affected official-date support out of period selection, then use authenticated dated game observations for that support. This avoids adding both aggregate and box counts or attributing an unfinished game to the cutoff. A narrow one-day aggregate plus verified arithmetic subtraction is acceptable only with an explicit conservation proof; carving out support is the simpler default. If the necessary timing or game evidence is absent, block the affected feature window. Do not claim an intraday or strict-issued capability from date-only data. `available_at` remains unknown for retrospectively retrieved totals; T34 is unchanged.

This exception is already observed, not hypothetical: cached game 781382 has official date April 4, 2025 and a resume/start value on April 6 at 16:15Z; game 779873 has official date April 22 and a resume value on April 23 at 22:30Z. Candidate inventory: `/private/tmp/t18_milb_suspended_candidates.json`. The current MiLB game normalizer retains only the official date, and its feature loader falls back to that date at 23:59:59. Therefore replay agreement with that old proxy is insufficient: copying it would backdate final performance before known resumption. A box fallback must recover usable chronology from bound source evidence; the existing box-derived canonical row alone does not solve this case. A resume/start instant is not a proven completion instant. Preserve a completion interval or explicit documented date convention only where supported; block any cutoff intersecting unresolved timing. If actual game-backed cohorts use these affected rows, return a bounded additive chronology prerequisite to the source/data owner before accepting those cohorts. Preserve old raw data and acceptance reports; record the correction and dependent evidence separately.

## Population and context

Construct the eligible cohort from independent source-dated population evidence, then join performance. Preserve released/non-debuting, roster-only, low-exposure and two-way players. The July 2025 probe demonstrated that positive-stat totals omit some zero-stat batting participants; therefore period results alone cannot enumerate all participants.

A complete period preceding issue time may prove that a positive-stat player participated sometime within that interval. If used, represent that as a new typed interval evidence kind, with its true bounds, rather than `prior_player_game` at an invented instant. It does not prove current organization, precise latest level/role or no prior MLB debut. Keep the unknown/false/true debut distinction and rehab/option evidence.

Add a small independently verified context record only where needed: player, optional DOB, optional level/role, actual effective/observation interval, semantic kind and source hashes. Resolve organization through dated team affiliation. Period-level position is not a dated latest-role fact; multi-team order is not encoded by sort order. Use valid dated status or narrow game evidence to establish latest context, otherwise retain unknown. Do not introduce caller overrides or train preprocessing on validation/holdout context.

## Public integration and readiness

Keep the public builder's existing inputs. `snapshots` may additionally contain the explicitly typed year wrapper; reject unknown formats. A new period module authenticates wrapper members, selects periods for each cutoff and supplies typed counts/population/context. Route this through the same semantic derivation function used by contract reload. Keep old v4 dataset replay unchanged; new IDs/versions bind the period plan and complete source graph.

MiLB period rows feed feature history and independently qualified population evidence only. Existing MLB game observations still provide MLB workload, rate, first-arrival and censoring outcomes. Do not turn MiLB aggregate absence into zero MLB workload or mature follow-up.

Extend annual readiness with a distinct `milb_period_year_v1` verification branch. Check the complete catalog-derived team/group/month matrix, full raw schedule scope, lifecycle resolution, dated identities/population and source-period reconciliation independently of positive row counts. Retain all requested 2010–2025 years and required organizations/levels; reuse the accepted 2020 structural path. Coverage of one lane cannot repair another. Missing materialization remains explicitly incomplete, and every required annual spec still must satisfy frozen readiness thresholds.

The real auditor replays catalog and period raw bytes through the accepted source normalizer, verifies exact selected support and all wrapper members, and checks schedule/population/context proof. Source enumeration and result completeness are separate checks. Require primitive reconciliation against independently collected team totals or equivalent complete source proof, plus cached box oracles; do not certify universal statistics merely because every requested page returned. Bind new producing/validating code and overlay hashes additively. Existing MLB and MiLB game replay branches remain supported.

## Owned files and acceptance

Prefer one new `src/baseball_forecast/period_inputs.py` for wrapper models, verification, selection and typed context. Limit existing-file edits to explicit dispatch in `pipeline.py`/`snapshot_inputs.py`, versioned aggregation support in `features.py`, new contract replay fields/version in `datasets.py`, and the period-specific branches in `annual_rollup.py`, `readiness.py`, and `training_readiness_audit.py`. Reuse source adapter validation; do not duplicate it. Add narrowly scoped tests and an additive integration evidence report. Any source-adapter change requires its owner's independent source gate again.

Reviewer acceptance must include:

- A supported source-backed positive fixture through public build, persist, reload and readiness/audit. Keep features and labels separate; prove identical replay hashes. Actual missing annual history is reported separately from fixture success.
- Exact 1095-day leap and midyear boundaries, development versus final folds, alternative overlapping supplements, duplicate inputs, and a resumed game crossing a cutoff. Unsupported timing must fail closed.
- Cached box/aggregate primitive agreement for a supported window; unchanged MLB labels for identical eligible rows; no fake player-game artifacts or fabricated completion times.
- A roster-only participant, a zero-stat participant, two-way player, trade, rehab/option case, unknown debut and conflicting dated context. No participant disappears merely because no positive-stat row exists.
- Rehashed wrong counts, omitted page/team/group/month, source-empty during unproved activity, filtered catalog, changed affiliation, future context, mixed-lane coverage and stale source/code bindings all reject.
- Existing game-backed T18 tests, source/driver tests and frozen T17 hashes/gates pass. No accepted artifact is overwritten and no synthetic test claims actual historical READY.

Implement only this bounded route and its proof. If complete dated population/context or source performance coverage cannot be demonstrated economically, retain targeted game acquisition for those obligations rather than expanding the framework or weakening the requirements.
