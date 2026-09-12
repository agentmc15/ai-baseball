# T18 no-play producer and completion-collector integration verification

Date: 2026-09-07  
Kit task: `mlb-no-play-shells` / `T02`  
Role: independent verification; report-only ownership

## Outcome

PASS for the final bounded integration gate and inspected correction paths.
Two fresh final-source executions of the complete exact gate each exited 0:
473 passed, 0 failed, and 0 skipped in 42.05 seconds, then the same counts in
43.66 seconds. Both nonempty-report checks passed. The optional immutable
game-786622 regression therefore ran twice and did not take its missing-evidence
skip.

Only this integration report was edited by this verifier. No source, collector,
test, other report, kit status, kit notes, or `var` content was edited. No
network request, source acquisition, collector execution, delegation, or annual
replay was performed.

## Exact verification

Run from the repository root:

```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_no_play_shells.py tests/ingest/test_milb_completion_history.py tests/ingest/test_milb_completion_probe.py tests/ingest/test_milb_forfeit_outcome.py tests/ingest/test_milb_lifecycle_repair.py tests/ingest/test_milb_canonical_levels.py tests/features/test_milb_annual_assembly.py tests/features/test_milb_level_recovery_contract.py tests/features/test_milb_ordinary_completion.py tests/features/test_milb_replay_compatibility.py tests/audits/test_training_readiness.py
test -s docs/evidence/t18_no_play_collector_integration.md
```

Observed final-source pytest result:

```text
473 passed in 42.05s
473 passed in 43.66s
```

Counts for each run: 473 passed, 0 failed, 0 skipped. The final command checks
this report's presence and nonzero size; it does not add a test case to the
pytest count. It succeeded after each pytest execution.

Supplemental focused execution independently confirmed the corrected source
paths. The new `-k root_teams_containers` selection exited 0 with 15 passed and
209 deselected in 0.78 seconds; `-k malformed_containers` exited 0 with 59
passed and 165 deselected in 0.90 seconds; and `-k all_game_stat_conflicts`
exited 0 with 124 passed and 100 deselected in 0.51 seconds. These focused
executions are subsets of, and do not increase, the 473-test integration count.

## Retained historical verification

Before the first positive-counter source correction, this report recorded two
successful 256-test runs (`47.69s` and `43.63s`) with no failures or skips. That
verification authenticated game 786622 and the collector correction, but it is
historical rather than final evidence for the changed producer. At that point,
the producer source, producer regression, and producer handoff hashes were,
respectively,
`67d94e63201e1af083c50403acd09b3698b68b523b8c193541893a4e9c1b5cbc`,
`721d563d1fe7b12026d40515cbd7e303b38f65a8f0089fa6228ac1962c612bc2`,
and `9c894fbcc70b8b702ce8af38c4ccc72806cedde1218bb281adecd6ff169dc848`.

After that first correction, this report recorded two successful 265-test runs
(`39.49s` and `38.95s`) with no failures or skips. Their producer source,
regression, and handoff hashes were
`890a386d087d8d888023d66cdb0df6ee82f1f65c3df5338c02a7cdbd37cbdd5c`,
`6975dfdc4fa7fceb17b950682d466d5133b86b1a90ccbe0e83d5d0f1959310a3`,
and `25fb406e6d762f58631c21b7553f49f422afb99092979a609ddf390eb0223617`.
That candidate was later rejected because five recognized primitives and other
unexported nonzero game-stat fields could evade its output-field whitelist.
Both historical runs are retained as chronology, not acceptance evidence for
the final producer.

After systematic all-game-stat scanning was added, this report recorded two
successful 399-test runs (`45.98s` and `45.17s`) with no failures or skips. The
producer source, regression, and handoff hashes for that candidate were
`dcba96c5d44446f6b695a719de1e3a77d579d53c984bb001c6a67701e4e816ff`,
`6c8ff56db8c2db115d3b82429246e80e14571780056200edbd3312b1bb05e928`,
and `2bcf5a3b26ee85e671a31c48446c041bc88e114ace623cf7bad7ba983a75c989`.
That candidate was later rejected because present non-mapping enclosing
containers could be coerced to empty objects or skipped before contradiction
detection. Its runs are retained as history rather than final evidence. The
collector script, regression, and handoff hashes have not changed across any of
these runs.

After nested malformed-container checks were added, this report recorded two
successful 458-test runs (`44.65s` and `44.34s`) with no failures or skips. The
producer source, regression, and handoff hashes for that candidate were
`2d7e2b8174ad1e2dad0f0c2aba4f01aac633003c6dba356d04001d88c85015c3`,
`fec6b650017a5c8527baf1670d7c9960eb1984ba31e422f2d0605ec7161f2a1c`,
and `c1c2d80fcddd7f514d1301919b49540223906e343fdc5cb798b346d11671c7a0`.
That candidate was later rejected because a present non-mapping root
`boxscore.teams` value was coerced to an empty mapping before the nested
inspector. Its runs are retained as history rather than final evidence. The
collector script, regression, and handoff hashes remained unchanged.

## Corrected producer path inspection

`src/milb_engine/statsapi_milb.py` derives no-play state from the existing
cancelled/postponed detailed-status classification. Before suppressing a
no-play box, `_no_play_performance_conflicts` iterates every field in game-scoped
team and player batting/pitching statistics rather than an exported-output
whitelist. It intentionally does not traverse `seasonStats`, fielding, or
unrelated metadata. Any nonzero, malformed, nonfinite, nonscalar, or otherwise
unsupported value becomes explicit conflict detail unless it is one of the
source-scoped shell markers authenticated from game 786622: zero/missing/known
empty placeholders, the exact player zero summaries, player-batting
`gamesPlayed == 1`, or the named positive team carryover rates (`avg`, `obp`,
`ops`, `slg`, `era`, and `whip`). These exceptions do not infer a played result.

The nested boundary correction inspects presence and type before coercion or
discard at the away/home side box, `teamStats`, `players`, each player entry,
player `stats`, and team/player `batting` or `pitching` groups. A present
non-mapping value is recorded as one explicit conflict at its boundary and is
not recursively searched for embedded statistics. Missing optional or empty
statless shapes remain suppressible.

The final root-boundary correction performs the same check on a present
`boxscore.teams` value before `normalize_game` can coerce it to an empty
mapping. A non-mapping root is retained as one conflict with `side: null`,
`source_scope: boxscore`, and `source_field: teams`; its contents are not
traversed. The normalizer retains the canonical no-play schedule row and raw
binding, emits no box-derived team, player, or participation rows, and
quarantines both schedule-team coverage dimensions. A missing `teams` key and
a valid empty mapping remain intentional statless no-play shapes.

For a genuine zero/statless shell, `normalize_game` retains the canonical
`game` row and authenticated `team_game` rows, then stops before emitting player
batting, pitching, or `game_result` population observations. For contradictory
positive primitives, it instead retains only the canonical no-play game and
raw binding, sets `performance_status: conflicting_source_evidence`, emits one
`contradictory_no_play_performance` quarantine row for each team dimension, and
returns no accepted box-derived team, player, or participation rows. It neither
marks the game played nor converts missing performance to verified zeroes.

The required `test_all_game_stat_conflicts` regression contributes 124
parameterized cases: Cancelled and Postponed, team and player scope, all 18
repository-recognized batting primitives, all 12 recognized pitching
primitives, and an unexported batting counter. It therefore includes the five
review counterexamples (`hitByPitch`, `groundIntoDoublePlay`, `hitBatsmen`,
`wildPitches`, and `balks`) without depending on today's output maps. Additional
fresh cases cover seven malformed/nonfinite/nonscalar forms, both no-play
statuses with the authenticated carryover markers, and an unexported-field
ingestion-boundary proof. Together these 134 additions explain the integration
count increase from the rejected 265-test candidate to 399. The boundary proof
preserves raw lineage, emits two quarantine rows, leaves both coverage cells
partial, and publishes no accepted performance. Zero-shell,
ordinary-completed, partial, and narrowly typed administrative-forfeit controls
retain their appropriate observations and completion flags. Annual assembly
proves a cancelled zero shell neither changes a valid played-game aggregate nor
creates a phantom shell-only season.

The required malformed-container selection contributes 59 cases: a 36-case
Cancelled/Postponed by away/home by nine-boundary fail-closed matrix, 22
absent/empty controls, and one raw-preserving ingestion-gap proof. Every
malformed case retains the canonical no-play schedule row, publishes no
box-derived performance or participation, emits quarantine for both coverage
dimensions, and does not interpret its hidden `hits: 1`. The ingestion proof
retains the untouched malformed value and source lineage while both coverage
cells remain partial. These additions explain the integration count increase
from the rejected 399-test candidate to 458.

The required root-`teams` selection contributes 15 cases: ten
Cancelled/Postponed cases over present `null`, list-with-hidden-`hits: 1`,
string, boolean, and numeric roots; four missing/empty controls; and one
raw-preserving ingestion-gap proof. These additions explain the integration
count increase from the rejected 458-test candidate to 473.

The real-backed case authenticated the preserved 2025 manifest, all eight
relevant Parquet artifacts, schedule and boxscore raw bindings, and then replayed
game 786622 through the current normalizer. Its canonical game and two team rows
matched the preserved snapshot while its player batting, player pitching,
game-result population, and quarantine outputs were empty.

## Unchanged collector review-correction inspection

The collector script, regression, and handoff hashes match the prior independent
T02 inspection. Following the kit's refresh guardrail, that inspection was
reused and the unchanged paths were spot-checked rather than reanalyzed without
a new inconsistency. The refreshed exact suite exercised them successfully.
The three external review findings remain represented in production code and
portable regression coverage:

1. **Interruption recovery without duplicate fetch.** Before the shared raw
   store advances, `_AcquisitionStore.put` content-addresses the exact response
   bytes plus selected-game, request, manifest, parent, checkpoint ordinal, and
   implementation context. Its immutable writer flushes and `fsync`s the file
   and containing directory, and a pending recovery pin is printed with
   flushing. Local persistence errors stop transport retries. Explicit recovery
   authenticates that pin and context, rebuilds or reuses the same raw artifact,
   applies normal feed validation and the production chronology consumer, and
   accounts for one recovered response with zero new fetches. Fault-injection
   covers interruption during raw persistence, immediately after fetch, during
   validation, and before checkpoint publication, plus missing-sidecar recovery
   and preserved earlier failures.
2. **Request/artifact/source correlation.** Checkpoint replay validates source,
   endpoint, URL, mode, network/cache flags, transport-attempt bounds, selected
   game, immutable raw metadata, acquisition response fields, source entry, and
   source-index/consumer state. The attacks recompute content-addresses after
   semantic mutations, including a wrong-game artifact and a different valid
   same-game revision, so their rejection is not merely a stale-hash check.
3. **Contradictory no-play accounting.** Snapshot authentication scans both
   canonical player-performance tables and the team-performance rows. A no-play
   row is excluded only when its result fields agree, no player observation
   exists (including populated zero-stat rows), and no nonzero or complete team
   performance is present. Otherwise it becomes the explicit
   `contradictory_no_play_performance_or_result` unsupported gap. Parameterized
   tests cover zero/positive batting, zero pitching, team counts, and conflicting
   complete/partial/performance/result/reason/terminal fields; valid no-play,
   completed, partial, and forfeit handling remains separately gated.

## Current correction-file hashes

These SHA-256 values were computed from the final files inspected by this
verification:

| Role | Path | SHA-256 |
|---|---|---|
| producer source | `src/milb_engine/statsapi_milb.py` | `0e6aa1c9450a2ca244d307021476bd685ff5f535b97503e220a237624402743e` |
| collector script | `scripts/acquire_milb_completion_history.py` | `2ecfbcd1d4e5a2880d4a84e798c2a2eb85002e8f815bcbc9ba5987210de46f61` |
| producer regression | `tests/ingest/test_milb_no_play_shells.py` | `be48b7878da6990945709f6af80393bee9b3273fdcc856a86a575b56cf476e32` |
| collector regression | `tests/ingest/test_milb_completion_history.py` | `20e78ee453beb48fd1dcf536cdee68b4cb982c45c03781bf3b124a518a322ab5` |
| producer handoff | `docs/evidence/t18_no_play_shell_repair.md` | `9d4cbe0754eab9822191976963d8af23a04e082cb1f083fde8c8492cb89157b3` |
| collector handoff | `docs/t18_completion_history_handoff.md` | `70f48ef2d921ed05a3fb58023f7ec3a8d6090210fa66be4a6622202c0aa92cbc` |

## Immutable game-786622 evidence preservation

The original failed snapshot remains at
`var/mlb-platform/milb/snapshots/milb-2025-2025-7739fa586423c8a2`. Its
`manifest.json` SHA-256 is still
`bd3186f1b6a6a926239562ef4d07b1af9778a9cbf4b0a22e25bd5dc5fd9065bc`.
The declared artifact bytes independently rehashed as follows:

| Table | SHA-256 |
|---|---|
| `team` | `44ef04f3c8c98b239c711a4d0432eb6089e0e0e723d7110c6e750c33ce3f919f` |
| `game` | `5bbc61118b4922b74f41ce0a617bcf876817f8b25fbcfdcd290b841fc3258c23` |
| `team_game` | `030cd36142a868e8fcdb2286b3f882da4ed58c77ab3fbdfeec6349d1bb7c8fdd` |
| `player_game_batting` | `6e6a9aba3463b08e58c2df8cfda607e3d3156aef1f215edb327e9c0c6e7ddac3` |
| `player_game_pitching` | `b3e9d4249df463bf2a0b70a154487dbb3c799d232b194c0a9d1695eb80626713` |
| `player_season_batting` | `f50b87a7867e506bc0f3e65603f07fc3472194dde57241680f8097686ad42ac8` |
| `player_season_pitching` | `26d8fc0702ec4811fc25a4e0d51fad2a5aaf32f5b19a229d4c99237427c7a79d` |
| `population` | `936c0ead7e95111f1acb14a139a39ba4179be099da3a23a16d100a3f8e5ff713` |

The August sport-14 schedule sidecar and compressed payload remain
`a7a8bfa71061a6a0ea879944f7e7329a825e1d04dcae62ba1ce6571994d6e5fd`
and `c15499953309ce901cc222027e1227c4ccd239261b7395b08f593c14eef00a93`.
The game-786622 boxscore sidecar and compressed payload remain
`ea5d6478705174de0a3c2430b50a285460753cebd86b7a2483e70b8d1c0ca756`
and `05ae9f1197f0edb32a9de3a02876fcbf50238d0194d2cbf33f383e8e5d8a8483`.
Loading those immutable bindings also verified the decompressed schedule and
boxscore payload hashes
`c057c5bc2c477e122e61393b7ae5edb8c6e0085a4fc063ee1fedb682458e0147`
and `fdeaefe2e425b33a4d8605b7cec744d087069f9cb4e7dd87f7a147ae762538b3`.

Before T01/T02 worker execution, parent orchestration—not either worker—copied
the complete data root to
`var/mlb-platform-before-no-play-replay-20260907` and renamed only the live 2025
annual wrapper alias to
`var/mlb-platform/training/annual/milb/2025/manifest.pre-no-play-shell-repair.01eab64ef273868c.json`.
This verifier independently confirmed that the renamed alias and archived
`training/annual/milb/2025/manifest.json` are both present with full SHA-256
`01eab64ef273868cca4dee9b3eaf5bf30c88edd9f24a612bd165973677258708`,
and that the live `manifest.json` alias is intentionally absent. This is
verification of the separately attributed parent preservation operation, not a
claim that the phase made no `var` changes.

The original canonical snapshot and raw bytes were not rewritten by that alias
maintenance. The snapshot intentionally still contains the 20 batting and 2
pitching shell observations and their poisoned annual rows. That is preserved
before-state evidence, not an accepted current result.

## Limits and unresolved state

There were no unresolved failures or skips in the exact automated gate and no
inspection finding requiring return to either correction owner.

One bounded source-validation limitation remains explicit: the six named team
carryover-rate locations accept any finite positive numeric value without
range validation. The actual immutable 786622 box authenticates positive season
carryover values in exactly those locations, and all unknown nonzero fields and
all unsupported game-stat values, malformed or nonfinite values, and present
malformed enclosing containers fail closed. The gate does not establish a
separate plausibility policy for the magnitude of those known carryover rates.

Portable validation used temporary fixture roots and controlled simulated
transport. The game-786622 check used existing authenticated local artifacts.
No live `--run` acquisition was attempted, so provider availability, operational
network behavior, and a real collector resume remain untested here.

The source correction is not retroactive. The preserved 2025 annual output is
still unaccepted and requires a new versioned replay through the corrected
normalizer, followed by independent verification. This report does not claim a
new annual result, collector completion, T18 readiness, training readiness,
phase review, or final acceptance.
