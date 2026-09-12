# T03 — historical team-WHIP no-stat placeholder

## Scope and authenticated evidence

This isolated working-copy correction changes only the original no-play source
normalizer, a new T03 regression module, and this report. It does not acquire
data, make network calls, write `var`, alter the original repository, or modify
an existing test, report, snapshot, raw payload, manifest, task status, or
`NOTES.md`.

The real historical evidence was authenticated locally before adding the
exception:

- `var/mlb-platform/milb/snapshots/milb-2024-2024-cd2b14ebcfd502b0/manifest.json`
  has SHA-256
  `8abc87617cf3387d7f4b66aa39fd4350cfc65552c319aa52e56ba34e7f9274fe`.
  It identifies the real 2024 snapshot as `incomplete` with two quarantines.
- Its pinned boxscore lineage for game `752417` is
  `raw/mlb_statsapi/2026/09/06/80/804e6ff2fe9f1a53fb1af23801b7cc7e8ab905a7e2de98c4d6e76b1b2fa259f7.af0655aa9b3784f2a871.json`.
  The metadata SHA-256 is
  `b3390fc2b9cfa50c84c69939cd78caada86483139005e2bc1bb837fb23d512da`; its
  compressed payload SHA-256 is
  `b336ac1bf611becda27cb34da937434d7ed8dfc3a551a80218973db4f699060d`; and
  its decoded payload SHA-256 is
  `804e6ff2fe9f1a53fb1af23801b7cc7e8ab905a7e2de98c4d6e76b1b2fa259f7`.
  Its request URL is exactly
  `https://statsapi.mlb.com/api/v1/game/752417/boxscore`.
- The pinned schedule lineage is
  `raw/mlb_statsapi/2026/09/06/ec/ec20ffa3f7d2457a29aff6ffcbebbe9f2d1e595fc06b618f136eba181d9409c1.13351ffe5570c769f4d4.json`.
  Its metadata, compressed-payload, and decoded-payload SHA-256 values are,
  respectively,
  `56221eb547630f8d2d0b099a57023d11c50fb2874567bb4e432ab9bff723c7bd`,
  `d8a73a0b290a83b6f6a0c3f57d17073dfa87dd78ef01292da4c110ea7cae445e`, and
  `ec20ffa3f7d2457a29aff6ffcbebbe9f2d1e595fc06b618f136eba181d9409c1`.

The authenticated schedule is game `752417`, a `Cancelled` 2024-03-29 game
between source teams `445` and `1960`, with reason `Wet Grounds`. Both actual
team pitching lines are otherwise zero/statless: `inningsPitched` is `"0.0"`,
the workload and counting fields are zero, `era` is `"-.--"`, and only `whip`
is the literal string `"-"`.

Before this change, a read-only replay of those exact inputs produced one
no-play game, zero `team_game` rows, and two
`contradictory_no_play_performance` quarantines. The only reported conflicts
were the away and home `team` / `pitching` / `whip` values of `"-"`.

## Source behavior

`_is_no_play_shell_stat` now accepts the **untrimmed literal** `"-"` only when
the source is a team `pitching` stat and its field is `whip`. It remains inside
the existing cancelled/postponed no-play inspection path. A dash in a workload
counter, player line, unknown field, or summary still falls through to the
existing conflict/quarantine boundary. Padded dashes, negative WHIP values, and
non-finite WHIP values also remain conflicts.

The earlier all-field counter scan and malformed-container checks are unchanged:
the exception does not inspect containers differently, accept nonzero numeric
counters, infer that a game was played, or emit accepted player participation.
The existing finite positive team carryover-rate policy is also unchanged; its
previously documented lack of magnitude validation is a residual limitation,
not a new allowance in this task.

## Regressions

`tests/ingest/test_milb_no_play_rate_placeholder.py` adds:

- portable `Cancelled` and `Postponed` controls proving a team pitching
  `whip: "-"` remains statless schedule/team evidence with no player rows or
  quarantine;
- counter, negative-counter, player-WHIP, unknown-field, and summary-dash
  counterexamples, each proving the normal conflict/quarantine route is kept;
- padded-dash, negative, and string/float non-finite WHIP counterexamples; and
- an optional authenticated replay that verifies every manifest/metadata/raw
  pin above, loads the real schedule and boxscore through `ImmutableRawStore`,
  verifies the real zero/statless shape, and confirms no performance or
  quarantine rows after normalization.

The focused new module passed with `27 passed in 0.84s`.

The assigned gate was run from this working-copy root with the required source
path selection:

```bash
set -eu
PYTHONPATH="$PWD/src" PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_no_play_rate_placeholder.py tests/ingest/test_milb_no_play_shells.py tests/ingest/test_milb_forfeit_outcome.py tests/ingest/test_milb_lifecycle_repair.py tests/ingest/test_milb_canonical_levels.py tests/features/test_milb_annual_assembly.py tests/features/test_milb_level_recovery_contract.py tests/features/test_milb_ordinary_completion.py
```

It exited `0`: `360 passed in 5.82s`.

The post-change source SHA-256 is
`d18b635a2581d57b154b5c9063400bf78a1656921905dfff855e1142dd779659`; the
new regression module SHA-256 is
`5c4a47f669c3a4bcd6ff0ad88ed5198714f767a1f9fa0e3a68cf03f1e240af74`.

## Preservation and replay limitation

This code change is non-retroactive. The pinned 2024 March snapshot remains the
immutable failed/incomplete historical evidence until it is replayed under a
new versioned producer/snapshot identity and independently verified. March 2024
and later historical outputs require that replay; a new producer hash may also
require replay through the historical-driver cache. This report does not claim a
new snapshot, annual output, completion result, or training-ready result.

The previously accepted 2025 snapshot remains immutable as well. Its separate
no-play source repair still requires its own versioned replay and independent
verification; this T03 unit/regression evidence neither rewrites nor accepts
that output.

## Changed files

- `src/milb_engine/statsapi_milb.py` — exact team/pitching/WHIP literal-dash
  recognition in the existing no-play validator.
- `tests/ingest/test_milb_no_play_rate_placeholder.py` — new portable and
  authenticated historical regressions.
- `docs/evidence/t18_no_play_rate_placeholder.md` — this evidence and replay
  record.
