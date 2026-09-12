# T04 — promoted no-play WHIP correction verification

Run: `2026-09-08-ac28`  
Kit task: `mlb-no-play-shells` / `T04`  
Responsibility: independent verification with report-only ownership

## Outcome

PASS for the promoted producer and current completion-collector integration.
The fresh focused T03 regression passed all 27 tests with no failures or skips,
and a fresh execution of the integrated pytest selection passed all 522 tests
with no failures or skips. The authenticated game-752417 regression ran against
the existing immutable local evidence; it did not take its missing-evidence
skip.

This verifier created only this report. No implementation, source, script,
test, existing report, kit status, `NOTES.md`, snapshot, raw artifact, manifest,
or other `var` content was changed. No acquisition, network request, live
collector run, replay, or delegation was performed.

## Fresh main-repository verification

The new regression module was first run independently from the repository root:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_no_play_rate_placeholder.py
```

It exited `0` with `27 passed in 0.63s`: 27 passed, 0 failed, and
0 skipped.

The integrated pytest command from the assigned T04 gate was then run from the
repository root before creating this report. It exited `0` with
`522 passed in 71.92s (0:01:11)`: 522 passed, 0 failed, and 0 skipped.

Supplemental focused executions proved that the earlier no-play counter and
container boundaries and the collector's retained transition corrections were
actually selected:

| Selection | Result |
|---|---|
| `test_milb_no_play_shells.py -k root_teams_containers` | 15 passed, 209 deselected |
| `test_milb_no_play_shells.py -k malformed_containers` | 59 passed, 165 deselected |
| `test_milb_no_play_shells.py -k all_game_stat_conflicts` | 124 passed, 100 deselected |
| `test_milb_completion_history.py -k validation_metadata_reconciliation` | 14 passed, 73 deselected |
| `test_milb_completion_history.py -k cancellation_success_transition_resume` | 6 passed, 81 deselected |
| `test_milb_completion_history.py -k offline_cache_failure_resume` | 2 passed, 85 deselected |

All six focused commands exited `0`; none reported a skip. They are subsets of
the integrated suite and do not increase its 522-test count.

After this report was created, the complete assigned command was repeated
verbatim:

```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_no_play_rate_placeholder.py tests/ingest/test_milb_no_play_shells.py tests/ingest/test_milb_completion_history.py tests/ingest/test_milb_completion_probe.py tests/ingest/test_milb_forfeit_outcome.py tests/ingest/test_milb_lifecycle_repair.py tests/ingest/test_milb_canonical_levels.py tests/features/test_milb_annual_assembly.py tests/features/test_milb_level_recovery_contract.py tests/features/test_milb_ordinary_completion.py tests/features/test_milb_replay_compatibility.py tests/audits/test_training_readiness.py
test -s docs/evidence/t18_no_play_rate_placeholder_verification.md
```

The complete command exited `0`. Pytest reported
`522 passed in 69.00s (0:01:09)`: 522 passed, 0 failed, and 0 skipped. The
following `test -s` check also exited `0`.

The `test -s` command validates this report's presence and nonzero size; it does
not add a pytest case.

## Promotion and source-delta inspection

The retained pre-promotion producer archive is
`var/mlb-platform/training/producer-code/0e6aa1c9450a2ca244d307021476bd685ff5f535b97503e220a237624402743e/statsapi_milb.py`.
It hashes to the directory's literal pin,
`0e6aa1c9450a2ca244d307021476bd685ff5f535b97503e220a237624402743e`.

A direct unified diff between that archive and the current producer found only:

- a docstring change from the game-786622-specific description to
  authenticated historical shell markers; and
- one branch in `_is_no_play_shell_stat` that returns statless only when
  `source_scope == "team"`, `stat_group == "pitching"`, `field == "whip"`,
  and the original untrimmed value is exactly `"-"`, plus the explanatory
  comment for that branch.

The comparison found no other source change. The branch precedes whitespace
trimming, so `" - "` does not receive the exception. It remains inside the
existing no-play game-stat inspection path; it neither classifies a game as
played nor changes the all-field conflict scan or any root/nested-container
boundary.

Direct byte comparisons (`cmp`) also established that all three promoted main
files equal the completed staged Terra outputs under
`/private/tmp/rangers-whip-placeholder-20260907`:

| Promoted path | Current/staged SHA-256 |
|---|---|
| `src/milb_engine/statsapi_milb.py` | `d18b635a2581d57b154b5c9063400bf78a1656921905dfff855e1142dd779659` |
| `tests/ingest/test_milb_no_play_rate_placeholder.py` | `5c4a47f669c3a4bcd6ff0ad88ed5198714f767a1f9fa0e3a68cf03f1e240af74` |
| `docs/evidence/t18_no_play_rate_placeholder.md` | `92a12fd4a47e2199bc3838c83d1a8938fac47e1fac730a4dde0c3c557e44607f` |

The staged report's `27 passed` focused result and `360 passed` isolated gate
are retained historical staging evidence, not claims from this verifier or from
the main-repository run. The 27- and 522-test results above are the fresh main
verification.

## Narrow behavior and regression inspection

The portable cases cover both `Cancelled` and `Postponed` states. An exact
team/pitching/WHIP dash retains one canonical no-play game and its two
non-complete team schedule rows, while emitting no player batting, player
pitching, population/participation, or quarantine rows.

The exception is not generalized. Counterexamples keep the existing
conflict/quarantine route for a dash in a team counter, a negative counter, a
player WHIP, an unknown field, or a summary; padded dashes, negative values, and
string or numeric nonfinite WHIP values also remain conflicts. The unchanged
`test_milb_no_play_shells.py` hash and the focused 15/59/124-pass selections
bind the previously accepted root-container, nested-container, and all-game-stat
counter checks to this promoted source. The full integrated gate also retains
played, partial, forfeit, lifecycle, annual-assembly, level-recovery, ordinary
completion, replay-compatibility, and training-readiness regressions.

The current collector modules passed in the same 522-test process. The focused
collector selections independently retained validation-metadata reconciliation,
cancellation-consistent success transitions, and offline-cache failure/resume
coverage. Detailed independent collector acceptance remains the separate
collector kit's responsibility; this report makes only the observed integrated
compatibility claim.

## Original 2024 evidence authentication and preservation

The failed historical snapshot remains at
`var/mlb-platform/milb/snapshots/milb-2024-2024-cd2b14ebcfd502b0`.
Its `manifest.json` still hashes to
`8abc87617cf3387d7f4b66aa39fd4350cfc65552c319aa52e56ba34e7f9274fe`.
The manifest identifies real provenance, snapshot
`milb-2024-2024-cd2b14ebcfd502b0`, `completeness_status: "incomplete"`, and
two quarantine rows. Both rows remain
`contradictory_no_play_performance` evidence for game 752417, one per team,
with the two team/pitching/WHIP `"-"` conflicts preserved in each row.

The manifest's exact game-752417 raw lineages and independently recomputed
hashes are:

| Evidence | Metadata SHA-256 | Compressed payload SHA-256 | Decoded payload SHA-256 |
|---|---|---|---|
| sport-11 March 2024 schedule | `56221eb547630f8d2d0b099a57023d11c50fb2874567bb4e432ab9bff723c7bd` | `d8a73a0b290a83b6f6a0c3f57d17073dfa87dd78ef01292da4c110ea7cae445e` | `ec20ffa3f7d2457a29aff6ffcbebbe9f2d1e595fc06b618f136eba181d9409c1` |
| game-752417 boxscore | `b3390fc2b9cfa50c84c69939cd78caada86483139005e2bc1bb837fb23d512da` | `b336ac1bf611becda27cb34da937434d7ed8dfc3a551a80218973db4f699060d` | `804e6ff2fe9f1a53fb1af23801b7cc7e8ab905a7e2de98c4d6e76b1b2fa259f7` |

The boxscore request URL remains exactly
`https://statsapi.mlb.com/api/v1/game/752417/boxscore`. The schedule payload
contains exactly one matching game: 2024-03-29, `Cancelled`, reason
`Wet Grounds`, source teams 445 and 1960. Both team pitching objects have
`whip: "-"`, `era: "-.--"`, `inningsPitched: "0.0"`, and zero workload and
exported counting fields. The raw payload therefore supports the narrow
no-stat interpretation; it does not support a played-game inference.

The hashes were taken before and are checked again after the test executions.
No pinned snapshot, metadata, or payload byte was rewritten to make the new
regression pass.

## Current integration hashes

These are the SHA-256 values of the correction and integration paths used by
the fresh 522-test run:

| Role | Path | SHA-256 |
|---|---|---|
| promoted producer | `src/milb_engine/statsapi_milb.py` | `d18b635a2581d57b154b5c9063400bf78a1656921905dfff855e1142dd779659` |
| WHIP regression | `tests/ingest/test_milb_no_play_rate_placeholder.py` | `5c4a47f669c3a4bcd6ff0ad88ed5198714f767a1f9fa0e3a68cf03f1e240af74` |
| staged implementation handoff | `docs/evidence/t18_no_play_rate_placeholder.md` | `92a12fd4a47e2199bc3838c83d1a8938fac47e1fac730a4dde0c3c557e44607f` |
| retained no-play regression | `tests/ingest/test_milb_no_play_shells.py` | `be48b7878da6990945709f6af80393bee9b3273fdcc856a86a575b56cf476e32` |
| completion collector | `scripts/acquire_milb_completion_history.py` | `b0b37f7909fea1c942e9caab883dc1ba3894c16f2779818c510aa041ee129fb7` |
| completion collector regression | `tests/ingest/test_milb_completion_history.py` | `cef4afa9b2f59d6bf1e452c6e176263107df5a143a22a655622bbdd1d562bb1e` |
| completion collector handoff | `docs/t18_completion_history_handoff.md` | `b98f2b49c3fa5c1277cbdfb2b11ac204988b2ef2f33cb38d58003550b489b954` |
| completion probe | `scripts/probe_milb_completion_history.py` | `cbd56a4c7966df129ef860d1a4c15634a7420c605fb6b6965fdd1ec9b8faab25` |
| completion probe regression | `tests/ingest/test_milb_completion_probe.py` | `ebfd4736fb32e49aadb59da3bbf89ae86dc4cffa9048fb2999ad19bf583203a8` |

## Historical binding and limitations

This verification is non-retroactive. The original 2024 snapshot remains an
immutable failed/incomplete result. March 2024 and later history still requires
a new versioned replay under the promoted producer, followed by independent
data verification; the changed producer hash may also require historical-driver
cache replay. Unit and integration tests do not create or accept that result.

The accepted corrected-2025 evidence is separately and immutably bound to its
prior producer. Its current annual wrapper remains SHA-256
`a9a071ed088bdc65b9da7409d673da4cb6dd7f28ab76774bab3fe3c9f84264a1`,
its full-season snapshot manifest remains
`fa098c069c28d9b3b26dad26997d98aead72aa288241efb9a4a040845b690161`,
and the wrapper's `producing_code` entry for `statsapi_milb.py` remains
`0e6aa1c9450a2ca244d307021476bd685ff5f535b97503e220a237624402743e`.
That exact producer is retained in the archive inspected above. The staged T03
report predates this later annual acceptance, so its historical wording is not
treated as current main-repository status.

Promotion to producer
`d18b635a2581d57b154b5c9063400bf78a1656921905dfff855e1142dd779659`
does not relabel the accepted 2025 evidence or the failed 2024 evidence. Any new
collection must explicitly bind the promoted producer; nothing here grants
automatic retroactive data acceptance.

No live acquisition, real provider/network behavior, completion-collector
resume, or versioned historical replay was tested. The source's previously
documented six positive team carryover-rate locations and their lack of
magnitude validation are unchanged by this exact-dash correction. Relevant
implementation paths are untracked in the current Git worktree, so Git history
cannot prove the historical promotion write set; direct archive diff, staged
byte comparison, literal hashes, and fresh execution provide this task's
evidence instead.

There is no observed test failure or inspection finding requiring a repair.
Final phase review and acceptance remain separate from this T04 report.

## Changed file

- `docs/evidence/t18_no_play_rate_placeholder_verification.md` — this new
  independent verification report.
