# T18 MiLB period aggregates: conditional additive design

Status: design candidate, not source admission or training readiness. Preserve the running acquisition, frozen T17, accepted T18 contracts, prior snapshots and acceptance reports. This proposal changes the source representation only if it proves equivalent support for the required cohorts; it retains MLB event history and the requested 2010–2025 MLB/MiLB scope.

## Evidence and remaining decision

The isolated 20-request probe in `var/mlb-platform/probes/aggregate-feasibility-c2db4d7dfe72483ebf310e14f583bab0` returned season statistics for sampled AAA, historical Short-A and Rookie seasons. The July 1, 2010 Short-A `byDateRange` responses exactly match the cached 11-game snapshot: 210 batting rows, 74 pitching rows, 22 teams and 3,742 primitive comparisons. January 1 is empty. The first two AAA pages are disjoint with consistent reported totals. Independent reproduction: `/private/tmp/t18_aggregate_probe_review.py`.

A second independently reviewed probe established complete, nonoverlapping pages for 2025 AAA (920 hitters, 1,264 pitchers) and 2010 Short-A (466 hitters, 509 pitchers). Global rows collapse multi-team stints; team-filtered queries preserve team-specific counts. The 2019 Short-A one-day totals match cached boxes exactly. The 2025 AAA sample also matches totals but omits 12 zero-stat batting rows. April 3 team totals combine two games, including one postponed from April 2. These results require per-team fanout, independent population evidence and separate lifecycle records. They do not prove every historical sport-year, arbitrary cutoff boundaries or independent season completeness. See `docs/evidence/t18_aggregate_feasibility_probe.v2.json`.

## Source and canonical contract

Add an explicitly admitted, opt-in period-statistics route through a new versioned T18 source configuration. Preserve the frozen base registry; bind its hash and the new route's scope, query semantics, tested coverage, source policy and probe evidence. Use the existing single acquisition lease, source throttle, immutable raw storage and restartable checkpoints.

Publish separate `player_period_batting` and `player_period_pitching` artifacts. Their contract contains player, team/organization when proved, level/league, season, regular-season scope, requested period, source period semantics, primitive counts, missingness, completeness and raw page references. Keep source age, position and derived rates separate from additive primitives. Validate pitching outs directly; decimal-looking innings are not decimal arithmetic.

Every manifest binds all requests/pages and terminal pagination evidence, source-returned total, unique split keys, hashes, retrieval timestamps, observed team/level dimensions, admitted config and producing code. A combined multi-team total cannot be assigned to one team, counted beside its component splits, or used as proof of the latest affiliation. Reject contradictory or ambiguous splits rather than choosing a convenient team.

Never emit fabricated player-game rows, game IDs, completion instants or observed-game counts. Schedule-backed game inventory remains separate from performance observations. Source-reported appearances may be stored with their own meaning; they do not prove a list of canonical game IDs. Existing `player_season_*` game-derived completeness fields must not be reused with a new meaning.

## Exact feature windows and dated context

The existing default feature window is **1095 elapsed days**, with `cutoff - timedelta(days=1095) <= event_at <= cutoff`. It is not three calendar seasons. Preserve that selection, including leap years, development/final fold dates, and the July remaining-season issue date.

Build a deterministic plan of nonoverlapping source periods whose supported observations exactly cover each requested window. Reuse complete interior months or seasons only when their entire support lies inside the window; request exact boundary periods separately. An annual total crossing a boundary cannot be prorated, relabeled, or included whole. Record the selected partition and prevent overlap with cached game observations, other periods, or combined-team totals.

Date-only source filters require proved mapping to the accepted MiLB event chronology. They do not establish intraday availability or actual completion timestamps. For a boundary that a date-only response cannot express exactly, use existing dated game evidence or declare that input unsupported. Suspended/resumed games require an explicit tested date-allocation rule; official-date totals must not silently replace completion-based observations. Retrospective retrieval remains retrospective, with historical `available_at` unknown. T34 strict-issued support is unchanged.

Keep dated level/role evidence independent of performance aggregation. Latest level/role must come from an eligible dated observation or status/transaction record, with deterministic conflict handling. A season's team/position field does not establish when that player occupied it. If necessary, retain narrowly acquired player game logs or boxes for chronology; absence of such proof stays unknown. Preserve batting/pitching separation and two-way players.

## Population, labels and annual readiness

Retain monthly schedule enumeration across all admitted sports, historical identity/affiliation mappings, roster and transaction evidence, released/non-debuting players, and all 30 organizations. Union independently established population with result participants; a positive-statistics leaderboard cannot define eligibility. Keep rehab/option paths distinct from first arrival. Aggregate result absence is neither verified zero MLB workload nor evidence of survival follow-up.

Retain annual source coverage and lifecycle resolution, including explicit pending months and the 2020 MiLB structural gap. Audit schedule game denominators from schedule evidence and performance completeness from independently enumerated aggregate pages/team totals; do not manufacture game-performance reconciliation. Reconcile aggregate periods against source team totals and available boxes, and verify all required primitives and stint accounting. Publish actual READY only after the source-specific proof and the unchanged frozen cohort/maturity requirements both pass.

## Minimum implementation ownership

One source owner adds a period client/normalizer and immutable manifest module under `src/milb_engine/`, plus additive admission/config evidence and an opt-in collector mode. One dataset owner adds a typed period input adapter under `src/baseball_forecast/`, exact-window planning and dated-context integration. Touch existing pipeline/dataset/readiness entry points only to dispatch the explicit new version; preserve the game-backed path. The real auditor gains a separate raw-period-to-canonical replay branch and exact source/period/population bindings. Independent verification owns new tests and an additive acceptance report. Do not modify T17 or rewrite old reports to reference new code.

Use new manifest, feature and dataset contract versions/IDs. Public build, persistence, reload and readiness must all reconstruct the same period selection and source proof. No caller-supplied count or completeness flag can bypass replay. Missing actual materialization remains incomplete.

## Required integration acceptance

- Complete paging: no truncation, overlapping pages, missing offsets, conflicting revisions or unexplained total changes; ties cannot be ordered solely by rank.
- Multi-team/stint and two-way cases: source totals equal the intended sum once; no invented team attribution; lowest-exposure and roster-only participants remain represented appropriately.
- Exact windows: 1095-day leap boundaries, midyear cutoff, adjacent periods, doubleheaders, suspended/resumed dates, duplicate periods and partial-day boundaries. Compare feature outputs with cached game-derived oracles where semantics match.
- Tampering: altered primitives with consistently refreshed canonical hashes, omitted raw pages, wrong sport/year/team/date scope, fabricated empty periods, future context and swapped dated affiliation all reject.
- Public positive path: source pages plus dated population/context build, persist, reload and reach the auditor with identical hashes and actual row-derived readiness. Prove a legitimate supported case, not just rejection tests.
- Regression: preserve existing MLB/MiLB game paths, annual wrapper and frozen T17 gates. Actual aggregate admission requires measured source evidence; synthetic fixtures do not certify history.

## If only team-filtered periods are reliable

This remains potentially useful: enumerate every dated admitted team first, fetch each team's complete period splits, and bind that expected team-period matrix. Team filtering is deliberate partitioning here, never evidence of universal coverage by itself. Reconcile transfers and combined totals; retain players with multiple teams and identity-era changes. More requests and more stint accounting reduce the benefit, but may still beat one box per game.

Measure the actual request count before switching. If team-period pagination, chronology queries and fallback boxes eliminate the savings—or if completeness cannot be proved—retain the existing collector. Do not weaken readiness to justify the optimization.
