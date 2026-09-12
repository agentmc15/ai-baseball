# Preserve canonical minor-league levels through dated affiliations

T18 acceptance of the 2023 annual acquisition was rejected. Actual Astra
acceptance found a concrete integration defect after independent Sol review
missed it. Astra has not implemented anything. Route the bounded correction to
Sol because canonical levels, temporal affiliation, and completeness interact.
Use no nested agents. The historical collector was interrupted cleanly with
exit 130; no source writer should be launched by this task.

Evidence: immutable snapshot milb-2023-2023-6d61021b88bfdd55 under
var/mlb-platform/milb/snapshots has 4,616 team-game rows labeled Rookie whose
teams are Complex (1,780) or DSL (2,836). As a result 2,111 batting and 2,432
pitching season aggregates have observed_games_complete=true but
season_outcome_complete=false because they do not join the coverage level.
The source normalizer at src/milb_engine/statsapi_milb.py around line 619
overwrites the resolved canonical level with affiliation_registry.level_id.
The identity registry uses broad Rookie classification. Inspect all other
uses of this temporal override, including population/roster observations.

Ownership: src/milb_engine/statsapi_milb.py, src/milb_engine/ingest.py only if
needed, a new focused tests/ingest/test_milb_canonical_levels.py, and
docs/evidence/t18_milb_canonical_level_repair.v1.json. You are not alone in the
repository; preserve all unrelated work. Do not change source policy, identity
data, archived raw data, snapshots, frozen T17 files, prior evidence reports,
or application/model code. Do not download data or launch acquisition.

Choose the smallest evidence-backed correction preserving dated organization
membership and legitimate dated level changes. Refine a generic Rookie level
using corroborated team/league/season classification; do not blindly ignore
dated affiliation levels or silently turn unknown/conflicting levels into a
known one. Preserve fail-closed behavior for ambiguous evidence. Test actual
production normalization and annual completeness joins, both Complex and DSL,
batting/pitching/population, ordinary level changes, and conflicting/unknown
classification. Use immutable real 2023 evidence for a bounded corroboration
and fixtures for portable adversarial coverage. Do not replay an entire season.

Record changed source hashes, commands/results, real source references, and
limits in the new evidence report. Old snapshots remain unchanged and invalid
for final acceptance; parent will replay cached history under new fingerprints
only after independent Sol review and Astra acceptance. No training readiness
claim or T19 progression. No Astra recovery unless a documented Sol correction
cannot resolve the failure.

## Independent verification correction

The first independent Sol review found an unfulfilled temporal completeness
contract. Discovery records end-of-run organization/level, games use dated
affiliations, and _coverage currently assigns games by team ID to the discovery
dimension. A July DSL game preceding a move to AA in another organization is
therefore counted under post-transition AA while the correct pre-transition
DSL batting and pitching aggregates remain partial. See the full independent
reproduction in /private/tmp/t18_rookie_level_review.log. Preserve existing
successful subtype correction. Fix coverage to account for the relevant dated
organization/level dimensions and expected game denominators, with unknown or
unresolved coverage failing closed. Do not infer completeness solely from
observed result rows or blindly mark every dimension complete. Add a production
flow test spanning both sides of the transition and a missing-game negative
case. Existing ownership includes ingest.py and the focused test; use those
files. Update the owned repair evidence truthfully and rerun the exact verify
plus relevant coverage regressions. No network or collector restart.

## Second independent verification: integration scope correction

Read /private/tmp/t18_rookie_level_review2.log for all three concrete failures.
1. Source-parent affiliation conflicts are quarantined at Rookie while refined
Complex/DSL coverage ignores them. Bind quarantine impact by authenticated
team and dated dimension, ensuring conflicts cannot yield observed coverage.
2. With a supplied affiliation registry and no entry on the game/roster date,
do not emit later discovery-time identity as if it applied historically.
Retain missing/unknown evidence explicitly or quarantine/fail the normalization
closed through existing contracts; do not fabricate organization or level.
3. Annual assembly and raw-replay readiness audit still expect one discovery
dimension and/or recompute without the registry. They must agree with the
dated producer using authenticated inputs, while preserving complete expected
coverage, strict equality, and source/code hashes.

Expand ownership ONLY as needed to src/baseball_forecast/annual_rollup.py,
src/baseball_app/training_readiness_audit.py, and new focused integration tests
tests/features/test_milb_dated_coverage_integration.py in addition to the prior
owned files. All old snapshots, frozen T17 contracts, and prior evidence remain
immutable. This is an explicit Astra integration decision expanding the Sol
worker fence; no Astra implementation recovery has been used. Do not touch
unrelated chronology compatibility code in this correction.

Add genuine integration tests proving (a) conflicts block affected coverage,
(b) registry timeline gaps cannot publish falsely attributed game/player/
population/roster observations, (c) legitimate dated transitions pass annual
assembly and authenticated readiness coverage reconstruction, and (d) missing
games and tampered affiliation evidence still fail. Exercise actual production
consumers, not just helpers with hand-matched inputs. Keep the correction
bounded; report any further scope conflict instead of silently omitting it.

## Executable recovery gate after third failed independent review

Independent gate: tests/features/test_milb_level_recovery_contract.py.
Initial run is 1 passed / 7 failed, exit 1. Read
docs/evidence/t18_milb_level_recovery_regressions.v1.json and
/private/tmp/t18_rookie_level_review3.log. Fix all remaining documented source
failures: broad Rookie subtype refinement must be consistent in annual assembly
and readiness; supplied registry gaps must fail closed for both roster and game
paths regardless of discovery basis; annual validation must reject each new
nonzero mismatch counter. Correct the stale no-application-change report claim.

The independent readiness test has a fixture limitation: upstream source graph
validation blocks its downstream denominator assertion. Never weaken source
authentication or replay validation to make an invalid fixture pass. You may
extend fixture setup in tests/features/test_milb_level_recovery_contract.py and
add tests/features/milb_level_recovery_fixture.py solely to construct an actually
valid 12-month source graph. Preserve existing behavioral assertions and all
negative cases; explain any setup change in the evidence report for independent
review. This narrowly expands test-fixture ownership, not production policy.
Do not edit the independent initial-outcome evidence report.

Driver verification now includes the independent gate. If the assigned worker
cannot resolve it, report the precise failure and let the central driver open
its bounded Astra recovery path. No direct frontier dispatch or nested agents.
After any recovery, subsequent implementation returns to worker tiers.

## Remaining independent edge-case finding

Latest review /private/tmp/t18_level_recovery_review.log finds only the supplied
registry team-omission bypass: _has_dated_affiliation_gap returns false for
AffiliationRegistry([]) when discovery uses verified_source_parent_org. An
explicitly supplied registry with no entry for this team/date must quarantine
roster and game observations and prevent observed coverage. Distinguish this
from the legitimate no-registry-supplied source-discovery path; do not conflate
an internally constructed empty default registry with an explicitly supplied
empty registry. Trace the production call sites and preserve that distinction
explicitly if needed. Add regression cases for both missing-team-in-nonempty
registry and explicitly empty registry, through roster/game/coverage paths.
Extend the independent gate without weakening any assertion. Fix only this
bounded remaining case and refresh owned evidence and verification results.

## Final acceptance scope: authenticated source capability

Astra acceptance in /private/tmp/t18_level_final_acceptance.log establishes that
the currently admitted identity normalizer authenticates full-calendar-year
affiliation rows. It cannot authenticate synthetic midseason splits. Earlier
language requiring authenticated split-season success exceeded this source
capability. This section explicitly supersedes that success requirement, without
relaxing source authentication or any frozen T17 contract.

The bounded repair is acceptable only for authenticated full-season identity
inputs with source-corroborated Complex/DSL refinement, all existing negative
coverage cases, and explicit rejection of date splits unsupported by raw
identity evidence. Lower-level dated-transition tests establish mechanics only,
not authenticated historical split support. T18 must continue to report that
source capability as unsupported until a separately admitted dated source path
exists. Do not fabricate dated raw identity evidence, weaken equality, alter
canonical producer dates, or claim T18 complete. The original real 2023 registry
has full-season rows, so this limitation does not prevent a correctly labeled
cached replay of its acquired observations.

T02 owns documentation/evidence clarification and one negative integration
test only: docs/evidence/t18_milb_canonical_level_repair.v1.json,
docs/milb_ingest.md, and tests/features/test_milb_level_recovery_contract.py.
Use existing production-consumer fixtures to prove that a split affiliation
invented from full-year raw identity input is rejected. Preserve all existing
assertions and source code. Clarify any apparent broad transition-success claim
in the owned report. No other artifacts may be changed and no nested agents.

T02 independent failure /private/tmp/t18_boundary_review.log: the first Terra
attempt asserted only hash inequality. Replace that inadequate test with an
actual invocation of the identity authentication boundary in
training_readiness_audit.py around lines 561-598. Reuse the admitted full source
fixture. Prove the unchanged fixture succeeds, then introduce a date-only split
with internally consistent artifact/manifest hashes and assert the real raw
normalization comparison rejects it. Do not just compare digests or rely on an
unrelated upstream mismatch. Keep production code untouched. Refresh the owned
report to describe only behavior actually tested. This task is escalated to
Sol after the concrete Terra test-authoring failure; no Astra recovery.

## Final medium findings: roster attribution and evidence binding

Read /private/tmp/t18_boundary_review2.log. The production authentication test
is now substantive. Two findings remain: roster_responses tracks only team/year,
so year-end roster evidence is credited to every prior dated dimension; and
the report's test-file hash is stale while docs/milb_ingest.md is absent from
the inventory. T01 is reopened for a minimal correction within its existing
ingest/test/report scope. Credit roster completeness only to the dimension
actually supported by its observation date/normalized rows, not all historical
memberships of the team. Earlier unsupported dimensions must remain partial
rather than manufacture earlier roster observations. Update the transition
test that currently expects all such dimensions observed; preserve game
denominators and the full-year authenticated case. Full authenticated split
support remains unsupported, as already documented, not newly claimed.

Refresh all owned report hashes after the final test edits and include the
already changed T02 documentation in its inventory. No documentation content
change is required unless a directly contradictory roster claim must be
clarified; that narrow docs/milb_ingest.md clarification is authorized. Rerun
the exact task suite and related coverage regression tests. No other source
scope, immutable data, or frozen evaluation contract changes are permitted.
