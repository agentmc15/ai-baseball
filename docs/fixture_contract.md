# Independent baseball fixture contract

Contract version: 1.0.1. Frozen: 2026-09-05. These fixtures are offline test
evidence, not proof of real-source completeness or model validity.

## Location, provenance and immutability

`tests/fixtures/baseball/manifest.json` is the entry point. It lists every payload,
its provenance, and the SHA-256 digest of its exact bytes. The manifest excludes itself
from the hash list to avoid a circular digest. Dependent tasks must verify the hashes
before use and treat listed files as immutable evidence. If a later contract needs a new
case, add a new versioned fixture and manifest entry; do not rewrite these expected values.

The two fixture classes are deliberately separated:

- `synthetic/` contains fictional adversarial events authored independently for T03.
  They may test behavior but may never satisfy a `--require-real` evidence gate.
- `source_samples/` contains only three tiny, attributed excerpts copied from T02's
  bounded probe metadata in `tests/fixtures/sources/probe_evidence.json`. The recorded
  response digests identify the original responses; the small copied file's own digest
  identifies the bytes used here. The samples demonstrate shapes and era differences,
  not continuous coverage, publication time, or permission to redistribute raw payloads.

All consistency tests read local JSON only. The repository test harness denies network
access, and the manifest declares `network_required: false`.

## Hand-calculated baseball totals

The fixture has two fictional organizations, Mesa and Harbor. Their River Cats and Pine
Foxes affiliates swap organizations at the 2021 boundary; Pine Foxes also changes from
Class A-Advanced to High-A in the 2021 reclassification. The people records retain two
different `person_id` values for players both named Jordan Lee, one two-way player, two
switch hitters, a traded pitcher with a rehab assignment and return, a player who is
released and later signs elsewhere, and players without MLB debuts.

The four canonical games include both games of a July 10 doubleheader, one game suspended
on July 11 and resumed on July 13, and one ordinary switch-hitting example. Each game is
present in two team-oriented fetches. Deduplication therefore reduces eight raw game
references to four games and sixteen raw batting-event references to eight events. Game
date and teams alone are not a valid key.

Primitive addition over the eight canonical batting events gives:

| Count | Expected |
|---|---:|
| PA | 8 |
| AB | 5 |
| H | 3 |
| HR | 1 |
| BB | 2 |
| SO | 1 |
| SF | 1 |
| TB | 7 |
| RBI | 3 |

The three pitching lines are `5.2`, `1.0`, and `1.1` in provider-style display notation.
Independent conversion is `whole innings * 3 + remaining outs`, producing 17, 3, and 4
outs, or 24 total. Canonical workload is always the integer `outs`; a numeric decimal
`innings_pitched` field is forbidden because 5.2 innings is not 5.2 mathematical innings.

Switch-hitting events store the actual side, not merely the player's roster attribute:
a switch hitter bats left against a right-handed pitcher and right against a left-handed
pitcher in these fixtures. The two-way person appears in both batting events and a pitching
line without being split into multiple identities.

## Exact time eligibility

The feature and fit cutoff is the UTC instant `2026-07-01T12:00:00Z`. Eligibility is
calculated with direct timestamp comparisons, independently of production code. A feature
requires both `event_at <= cutoff` and known `available_at <= cutoff`.

| Observation | Event state | Availability state | Eligible | Reason |
|---|---|---|---|---|
| `feature-original` | before cutoff | before cutoff | yes | eligible |
| `feature-late-revision` | before cutoff | after cutoff | no | available after cutoff |
| `feature-future-poison` | after cutoff | before cutoff | no | event after cutoff |
| `feature-unknown-publication` | before cutoff | unknown | no | availability unknown |

The late revision corrects an event that occurred before cutoff, but it cannot replace the
as-issued value. The future-poison row shows that an anomalous early availability timestamp
does not make a future event eligible.

A label is mature only when its entire target interval ends by the fit cutoff and recorded
follow-up reaches that target end. The mature labels are `label-mature-one-year`,
`label-nondebut-zero`, and `label-reentry-observed`. The three-year label ending in 2027
crosses the fit cutoff and is immature. `label-incomplete-followup` has a target ending
January 1, 2026, before the fit cutoff, but follow-up stops October 1, 2025; it therefore
remains immature and null even though enough calendar time has elapsed. A non-debutant's
completed twelve-month window is a genuine observed zero, which is not interchangeable
with either null label.

The nonzero mature MLB workload belongs to a player who debuts April 2, 2024, inside the
January 1, 2024 through January 1, 2025 target window. A debut need not precede the window
to permit workload after debut, but positive workload is inconsistent when the player has
no debut or debuts at or after the target end.

## Coverage and era expectations

The tracking fixture distinguishes four conditions:

- The 2020 affiliated MiLB season is structurally unavailable: zero eligible and zero
  observed games is not evidence of player decline.
- A 2021 Single-A row represents the post-reorganization classification and explicitly
  records partial park coverage.
- An uncovered player's exit velocity is null with state `uncovered`.
- An observed count of zero ABS challenges is numeric zero with state `measured_zero`.

Plate-location observations through 2025 use the front-of-plate reference and operator-set
strike-zone bounds. The 2026 era uses the middle-of-plate reference and ABS-defined bounds.
Consumers must join on `measurement_era` and must not silently pool these meanings.

## Negative controls and dependent-task handoff

`tests/contracts/test_fixture_integrity.py` first checks byte hashes and then derives counts,
outs, eligibility, and maturity with plain sets, sums, and UTC comparisons. It validates
mutated in-memory copies and proves rejection of:

- a duplicate canonical event ID;
- a decimal innings field, non-string innings notation, or an outs/notation disagreement;
- a post-cutoff publication marked eligible;
- a future event marked eligible; and
- a multi-year label whose target interval crosses the fit cutoff marked mature;
- positive MLB workload when the player has not debuted by the target end; and
- an elapsed target with incomplete follow-up relabeled as a mature observed zero.

T04 and later owners may consume the manifest and payloads as frozen inputs. They own the
mapping from these neutral JSON records into production schemas and must preserve each
distinction: stable identity, game grain, integer outs, revision availability, label
maturity, missingness, and measurement era. Production calculations are intentionally
absent from this task, so later implementations cannot make these expected outcomes pass
by redefining their own oracle.
