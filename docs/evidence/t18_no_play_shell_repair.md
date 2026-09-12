# T18 no-play player-shell normalization repair

Date: 2026-09-07  
Kit task: `mlb-no-play-shells` / `T01`

## Outcome

Canonical MiLB normalization now treats zero/statless player objects in a
cancelled or postponed boxscore as non-performance lineup shells. It still
emits the scheduled game and one `team_game` row for each authenticated team,
with the source no-play classification and raw-artifact reference intact. It
emits no `player_game_batting`, `player_game_pitching`, or
`population_source: game_result` claim from that shell boxscore.

A no-play box that instead contains nonzero, malformed, nonfinite, or otherwise
unsupported evidence in a game-scoped batting/pitching field, a present
non-mapping root `boxscore.teams` value, or a present non-mapping nested stats
container, now fails closed as
`contradictory_no_play_performance`, except for the narrowly scoped carryover
markers authenticated below. Normalization retains the canonical no-play `game`
row and immutable raw binding, marks
`performance_status: conflicting_source_evidence`, emits a quarantine row for
each game side, and emits no box-derived `team_game`, player performance, or
game-result population. Both teams' coverage cells therefore remain incomplete,
and a downstream collector that requires `performance_status: not_played` cannot
mistake the conflict for a clean no-performance exclusion. The schedule remains
`completion_status: not_played` and `is_no_play: true`; it is not reinterpreted
as played, and the conflicting source counts are not admitted as performance or
silently erased.

The correction is deliberately at the source normalization boundary. Annual
aggregation is unchanged, no incomplete real game is ignored there, no missing
stat is converted to a verified zero, and no no-play row is relabeled complete.
Independently sourced full-season roster population remains a separate input
and is unaffected.

## Preserved defect evidence

The failed 2025 snapshot remains immutable at
`var/mlb-platform/milb/snapshots/milb-2025-2025-7739fa586423c8a2`.
Its manifest still has SHA-256
`bd3186f1b6a6a926239562ef4d07b1af9778a9cbf4b0a22e25bd5dc5fd9065bc`.
The optional real-backed regression authenticates that manifest and directly
rehashes the eight relevant declared Parquet artifacts:

| Table | Rows | SHA-256 |
|---|---:|---|
| `team` | 202 | `44ef04f3c8c98b239c711a4d0432eb6089e0e0e723d7110c6e750c33ce3f919f` |
| `game` | 10,725 | `5bbc61118b4922b74f41ce0a617bcf876817f8b25fbcfdcd290b841fc3258c23` |
| `team_game` | 21,450 | `030cd36142a868e8fcdb2286b3f882da4ed58c77ab3fbdfeec6349d1bb7c8fdd` |
| `player_game_batting` | 200,516 | `6e6a9aba3463b08e58c2df8cfda607e3d3156aef1f215edb327e9c0c6e7ddac3` |
| `player_game_pitching` | 84,183 | `b3e9d4249df463bf2a0b70a154487dbb3c799d232b194c0a9d1695eb80626713` |
| `player_season_batting` | 5,274 | `f50b87a7867e506bc0f3e65603f07fc3472194dde57241680f8097686ad42ac8` |
| `player_season_pitching` | 6,914 | `26d8fc0702ec4811fc25a4e0d51fad2a5aaf32f5b19a229d4c99237427c7a79d` |
| `population` | 12,068 | `936c0ead7e95111f1acb14a139a39ba4179be099da3a23a16d100a3f8e5ff713` |

The pinned August sport-14 schedule payload has SHA-256
`c057c5bc2c477e122e61393b7ae5edb8c6e0085a4fc063ee1fedb682458e0147`;
its sidecar and compressed bytes rehash to
`a7a8bfa71061a6a0ea879944f7e7329a825e1d04dcae62ba1ce6571994d6e5fd`
and `c15499953309ce901cc222027e1227c4ccd239261b7395b08f593c14eef00a93`.
The game-786622 boxscore payload has SHA-256
`fdeaefe2e425b33a4d8605b7cec744d087069f9cb4e7dd87f7a147ae762538b3`;
its sidecar and compressed bytes rehash to
`ea5d6478705174de0a3c2430b50a285460753cebd86b7a2483e70b8d1c0ca756`
and `05ae9f1197f0edb32a9de3a02876fcbf50238d0194d2cbf33f383e8e5d8a8483`.
Both raw bindings are also checked against the manifest lineage, request scope,
URL, retrieval time, payload path, and source revision.

That authenticated schedule identifies game 786622 as `Cancelled` for rain,
with `abstractGameState: Final` but cancellation-specific coded/status fields.
The raw populated box contains 20 nonempty zero batting lines and 2 nonempty
zero pitching lines. The preserved failed snapshot contains those same 22
player-game rows with `outcome_complete: false`; all 22 corresponding annual
rows have `observed_games_complete`, `outcome_complete`, and
`season_outcome_complete` false. This is retained before-state evidence, not an
accepted annual result.

## Before and after semantics

Before the repair, `normalize_game` always traversed a boxscore's `players`
mapping after creating `team_game`. For a no-play box with populated zero-stat
shells, every nonempty batting or pitching mapping became a player-game
observation and every valid player identifier became game-result population.
Those incomplete observations then made otherwise complete annual player
aggregates incomplete.

After the repair, a consistent zero/statless no-play box creates the same
canonical `game` and `team_game` evidence and stops interpreting player objects
when `is_no_play` is true. A real replay test proves the repaired `game` row and
two `team_game` rows are byte-value-equivalent at the row level to the preserved
snapshot while all three player-derived outputs are empty. Portable fixtures
prove the same rule for both `Cancelled` and `Postponed` populated boxes,
including nonempty zero-stat mappings and a statless lineup object.

Before that suppression, the normalizer inspects every item in both
`teamStats.{batting,pitching}` and each player's
`stats.{batting,pitching}`; it does not reuse the exported player-game field
map. Thus all repository-recognized aggregate primitives and an arbitrary new
game-stat field can reach the same conflict boundary. A conflict retains the
no-play game and raw reference, gives the game an explicit conflicting
performance status, quarantines both team dimensions, and returns no
box-derived team or player performance.

The final boundary repair applies that same fail-closed result before a present
container can be coerced to `{}` or silently skipped. The root-to-field scan
starts at `boxscore.teams`: a present non-mapping root is recorded with
`source_scope: boxscore`, `side: null`, and `source_field: teams` before any
coercion. It then covers each `away` or `home` side box, `teamStats`, `players`,
player entry, player `stats`, and `batting`/`pitching` group. Every present
non-mapping boundary becomes one explicit conflict at its own boundary. The
detector records the untouched unsupported value but does not recursively
interpret its embedded `hits` or other values. A missing root `teams` key and a
valid empty root mapping, along with missing nested keys and empty mappings,
remain intentionally statless shell shapes and preserve the schedule/team
no-play behavior. Present root or nested `null`, list, string, boolean, number,
or other non-mapping values do not receive that empty-shell treatment.

The source scan intentionally excludes `seasonStats`, fielding, and unrelated
metadata. Direct inspection of the authenticated 786622 raw box found ten
batting shells per side with exactly `gamesPlayed: 1` and `summary: "0-0"`, one
zero-pitching summary per side, team batting carryover values in `avg`, `obp`,
`ops`, and `slg`, and team pitching carryover values in `era` and `whip`.
Every recognized game workload/count primitive other than that documented
`gamesPlayed` carryover marker was zero. The detector therefore allows zero,
missing, the standard empty placeholders, those named team-rate locations, the
exact player-batting `gamesPlayed == 1`, and the two exact zero-summary strings.
They are suppressible shell metadata, not performance or participation proof.

This exception is field- and source-scope-specific, but the detector does not
range-validate finite values in the six named team-rate locations. A
positive value there is treated as carryover metadata regardless of magnitude.
The fresh tests prove malformed/nonfinite values, player/team scope changes,
all recognized primitive counters, an unexported nonzero field, and malformed
enclosing containers fail closed; they do not establish a separate validation
policy for rate magnitudes. That remains an explicit residual limitation for
independent review rather than a silent test exception.

No-play takes its existing classification from normalized
`status.detailedState` containing `cancel` or `postpon`. Thus game 786622's
abstract final value cannot invent a played result over its detailed
`Cancelled` state. A typed administrative forfeit remains distinct: it is
complete only when the existing exact terminal status, reason, and single
winner proof succeeds, including `detailedState: Forfeit`. Ordinary final and
partial games continue to emit their observed player lines with their existing
complete/incomplete flags. The portable controls and the existing authenticated
forfeit suite exercise all three paths.

## Exact regression coverage

`tests/ingest/test_milb_no_play_shells.py` adds these production-normalizer
tests without monkeypatching normalization:

- `test_populated_no_play_box_preserves_schedule_teams_without_player_claims`
  for `Cancelled` and `Postponed`;
- `test_no_play_positive_primitives_are_quarantined_without_accepted_performance`
  for cancelled/postponed player batting, player pitching, team-only batting,
  and team-only pitching contradictions;
- `test_all_game_stat_conflicts`, a 124-case systematic table over both
  Cancelled/Postponed statuses and team/player sources. It covers every
  `HITTING_PRIMITIVES` and `PITCHING_PRIMITIVES` field from
  `period_aggregates.py`, including the prior omissions `hitByPitch`,
  `groundIntoDoublePlay`, `hitBatsmen`, `wildPitches`, and `balks`, plus the
  unexported `unexportedGameCounter` field. The authenticated player-batting
  `gamesPlayed == 1` exception is exercised outside the conflict value table;
  the table probes `gamesPlayed == 2` instead;
- `test_no_play_shell_accepts_pinned_carryover_markers` and
  `test_no_play_nonzero_malformed_or_nonfinite_game_stats_are_quarantined`,
  which cover the pinned zero/carryover markers, missing/placeholder values,
  excluded `seasonStats`, a nonzero numeric string, malformed strings,
  nonfinite strings/floats, and a non-scalar field value;
- `test_no_play_conflict_reaches_ingest_quarantine_and_preserves_raw`, which
  runs the real ingest boundary against a portable transport and proves the
  stored raw binding and lineage remain available, both coverage cells are
  partial, the canonical performance status exposes the conflict, and no
  box-derived performance is published;
- `test_unexported_game_stat_conflict_reaches_ingest_gap`, which proves the new
  unexported counter reaches the same raw-preserving quarantine and partial
  coverage boundary rather than publishing a clean snapshot;
- `test_no_play_malformed_containers`, a 36-case matrix across
  Cancelled/Postponed, away/home, and every specified side-box, team/player
  container, and batting/pitching-group boundary. Each case hides `hits: 1`
  behind a non-mapping container and proves the detector reports that boundary
  rather than recursively accepting the embedded statistic;
- `test_no_play_malformed_containers_preserve_absent_or_empty_controls`, which
  keeps absent and empty side, team-stat, player, player-stat, and stat-group
  shell shapes suppressible; and
- `test_no_play_malformed_containers_reach_ingest_gap`, which preserves the raw
  malformed `teamStats` value, emits two quarantines, and leaves both coverage
  cells partial instead of publishing a clean no-play result;
- `test_no_play_root_teams_containers`, a 10-case matrix across
  Cancelled/Postponed and present `null`, list, string, boolean, and numeric
  root `teams` values. The list carries hidden `hits: 1`; all cases prove the
  root boundary is reported without recursively accepting that statistic;
- `test_no_play_root_teams_containers_preserve_missing_or_empty_controls`, which
  keeps a missing root `teams` key and a valid empty root mapping intentionally
  statless; and
- `test_no_play_root_teams_containers_reach_ingest_gap`, which preserves the raw
  list-valued root `teams` artifact, emits two quarantines, and keeps both
  coverage cells partial instead of publishing clean no-play evidence;
- `test_performance_games_keep_player_observations` for ordinary completed,
  partial, and exact typed administrative-forfeit results;
- `test_cancelled_shell_cannot_poison_complete_annual_aggregation`, for both
  batting and pitching aggregation, proving the valid player's totals and
  completeness are unchanged and shell-only people receive no phantom season;
  and
- `test_authenticated_786622_replay_excludes_the_preserved_no_play_shells`,
  which performs the pinned manifest/artifact/raw authentication and real
  replay when those immutable local inputs are present.

Historical pre-systematic runs of this module (`16 passed`), the original
cross-suite gate (`125 passed`), and the prior 150-test module result are
retained as evidence for earlier corrections only. They predate the final
root-`teams` boundary regression and cannot accept this continuation.

The task's exact verification command was run from the repository root:

```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_no_play_shells.py -k root_teams_containers
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_no_play_shells.py -k malformed_containers
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_no_play_shells.py -k all_game_stat_conflicts
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_no_play_shells.py tests/ingest/test_milb_forfeit_outcome.py tests/ingest/test_milb_lifecycle_repair.py tests/ingest/test_milb_canonical_levels.py tests/features/test_milb_annual_assembly.py tests/features/test_milb_level_recovery_contract.py tests/features/test_milb_ordinary_completion.py
```

Current exact result: exit `0`.

```text
test_milb_no_play_shells.py -k root_teams_containers
15 passed, 209 deselected in 0.84s

test_milb_no_play_shells.py -k malformed_containers
59 passed, 165 deselected in 0.74s

test_milb_no_play_shells.py -k all_game_stat_conflicts
124 passed, 100 deselected in 0.46s

combined T01 regression gate
333 passed in 6.21s
```

All three required selectors are present and ran; the combined output contains no
failure or skip. No concrete source failure surfaced under the final required
coverage. The finite named-team-rate limitation documented above remains a
review limitation, not a claim that rate values are validated.

## Immutable-source preservation and replay requirement

The original bounded T01 implementation and this final boundary continuation
ran no live acquisition or external network operation. This continuation changed
only `src/milb_engine/statsapi_milb.py`,
`tests/ingest/test_milb_no_play_shells.py`, and this source report. It did not
modify a raw sidecar or payload, an existing snapshot or manifest, an accepted
report, a collector, a frozen existing test, task status, or `NOTES.md`.
The portable transport is an in-memory fixture; it made no live network request
or acquisition. No `var`, raw, snapshot, manifest, collector, status, or
`NOTES.md` content was changed by this continuation.

Separately, before this correction, parent orchestration performed the
user-authorized preservation operation recorded in the kit: it copied the full
`var/mlb-platform` root to
`var/mlb-platform-before-no-play-replay-20260907`, whose original annual wrapper
is
`var/mlb-platform-before-no-play-replay-20260907/training/annual/milb/2025/manifest.json`,
then renamed only the live wrapper alias from
`var/mlb-platform/training/annual/milb/2025/manifest.json` to
`var/mlb-platform/training/annual/milb/2025/manifest.pre-no-play-shell-repair.01eab64ef273868c.json`.
The archived wrapper and renamed live alias both have SHA-256
`01eab64ef273868cca4dee9b3eaf5bf30c88edd9f24a612bd165973677258708`.
Those were parent operations, not implementation-worker writes; this report
does not claim phase-wide absence of `var` changes.

No original canonical snapshot or raw bytes were rewritten or deleted. The
failed publication remains at
`var/mlb-platform/milb/snapshots/milb-2025-2025-7739fa586423c8a2`, and its
canonical manifest still has SHA-256
`bd3186f1b6a6a926239562ef4d07b1af9778a9cbf4b0a22e25bd5dc5fd9065bc`.

The code correction is not retroactive. The existing 2025 snapshot still
contains the 22 false player-game observations and the 22 poisoned annual
aggregates, so it remains unaccepted and must not be used as training-ready
evidence. Acceptance requires a new versioned replay from the preserved raw
inputs through the corrected normalizer, publication under a new immutable
snapshot/manifest identity, and independent verification of that replay. These
unit and regression tests do not claim a new 2025 annual output, T18
completion, training readiness, or authorization for later model work.

## Changed files

- `src/milb_engine/statsapi_milb.py` — fail-closed root-to-field detection for
  present malformed no-play containers, including `boxscore.teams`, without
  recursive parsing.
- `tests/ingest/test_milb_no_play_shells.py` — parameterized root and nested
  malformed-boundary plus absent/empty controls, with raw-preserving
  ingestion-gap regressions.
- `docs/evidence/t18_no_play_shell_repair.md` — refreshed source behavior,
  evidence, exact verification, preservation, and replay record.
