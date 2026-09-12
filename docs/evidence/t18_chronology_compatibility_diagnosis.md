# T18 immutable chronology replay compatibility diagnosis

## Scope and conclusion

This is a diagnosis only. It does not modify production code, tests, canonical
snapshots, raw evidence, collector state, or T17 contracts. It does not establish
T18 acceptance, authorize acquisition, or make any training-readiness claim.

The three scoped failures have one production compatibility cause: the immutable
2010, 2019, and 2025 MiLB `game.parquet` artifacts predate three fields now emitted
by `milb_engine.statsapi_milb.normalize_game`:

- `performance_status`
- `official_result_basis`
- `official_result_reason`

The replay consumers compare current normalized rows to legacy canonical rows as
if both had the current schema. All shared values match in the examined cases. The
immediate comparisons fail because current ordinary-final rows contain
`performance_status="completed_on_field"` and
`official_result_basis="on_field"`, while a lookup of those absent legacy fields
returns `None`. `official_result_reason` is also absent from the legacy schema, but
its current value is `None`, so it is not itself the value mismatch that raises.

The smallest rigorous repair is a narrow, authenticated schema-compatibility
profile at the two replay comparison boundaries. It must recognize only the exact
legacy schema/profile, compare every shared field, validate the exact derived
ordinary-final values above, and project only those three absent fields for that
profile. Current normalization must remain unchanged. A new immutable derived
snapshot version is the stronger longer-term alternative.

## Reproduction

Observed on 2026-09-06 from repository root with Python 3.12.7, pytest 8.3.4,
and pyarrow 17.0.0 from `.venv`. Bytecode and pytest cache writes were disabled.

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/features/test_milb_feature_chronology.py
```

Result: exit 1, `4 failed, 4 passed in 3.13s`. The failures were:

- `test_actual_781382_attack_rejects_all_86_pa_until_terminal_play`
- `test_ordinary_date_convention_cannot_precede_known_utc_start`
- `test_all_nine_resumed_controls_have_supported_conservative_boundaries`
- `test_partial_three_feed_binding_preserves_six_unresolved_intervals`

All four fail while resolving the first bound canonical game encountered,
game `779873`, before their chronology assertions run. The exception is:

```text
ValueError: chronology live feed game counts conflict with canonical snapshot
```

It is raised at `src/baseball_forecast/chronology.py:397`.

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_completion_probe.py
```

Result: exit 1, `1 failed, 20 passed in 1.50s`. The only failure was
`test_archived_2010_payload_passes_parser_and_actual_consumer`, at the same
`_reconcile_feed` comparison and with the same exception. The archived payload
passes immutable-store loading, its pinned payload SHA-256 assertion, the
historical feed-shape assertion, and `_parse_feed` before reconciliation fails
(`tests/ingest/test_milb_completion_probe.py:302-320`).

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/audits/test_training_readiness.py::test_actual_2010_milb_bounded_probe_replays_but_cannot_claim_a_month
```

Result: exit 1, `1 failed in 1.95s`. The test first successfully proves that the
one-day probe cannot claim an exact full calendar month. It then authenticates the
manifest artifacts, raw lineages, and dated identity and reaches replay. Replay
fails at `src/baseball_app/training_readiness_audit.py:403` with:

```text
TrainingReadinessAuditError: canonical game differs from raw-source normalization replay
```

The Arrow `sysctlbyname` warnings in the pytest output are sandbox capability
warnings and are unrelated to the assertions.

## Exact evidence and field-level cause

The completion probe already independently pins the three canonical manifests at
`scripts/probe_milb_completion_history.py:35-39`. Read-only inspection reproduced
those exact hashes:

| Snapshot | Manifest SHA-256 | Manifest schema | `game.parquet` columns |
|---|---|---:|---:|
| `milb-2010-2010-9a8b0bc1c36e292e` | `01db3a4f7928396b4752dc42f3364766be546a21b486f69b1c822c73ac588f14` | `1.0.0` | 14 |
| `milb-2019-2019-e4e385911ca7f2ba` | `98f2e98de1d5c0d4cdb18dc93893484e2670b834c6322823313b83b50ab559eb` | `1.0.0` | 14 |
| `milb-2025-2025-4e934fbfbaba9e63` | `235a866a2803764caa56aec72ac820cb9b5d96265fdf1089ab84f62e98b2547f` | `1.0.0` | 14 |

All three canonical game schemas contain:

```text
source_id, source_game_id, game_id, season, official_date, game_type,
source_status, completion_status, is_complete, is_partial, is_no_play,
away_team_id, home_team_id, raw_artifact
```

Current normalization emits the same fields plus the three result-semantics fields
at `src/milb_engine/statsapi_milb.py:688-696`.

The full pinned chronology source index
`var/mlb-platform/training/chronology/sources/04cee5cf97e932abd5ed9f39640ee0b985fcf48e6b45ecd1a20ce452a66edc88.json`
has SHA-256 equal to its content-addressed filename and binds nine feeds. For all
nine games (`779873`, `781382`, `782094`, `782577`, `784555`, `784683`,
`784947`, `785407`, `788366`), read-only re-normalization found:

```json
{
  "official_result_basis": "on_field",
  "official_result_reason": null,
  "performance_status": "completed_on_field"
}
```

Those are the only replay-only keys, and every shared game field matches. The
three-feed index
`95220a17d29e71414ad1591e99c4118957ed800781267c18b1586cc1c1ef12b9.json`
has the same content-addressed property and exposes the same mismatch for its
bound games.

For the pinned 2010 snapshot, replay produces 11 game rows. Every shared game
field matches; all 11 replay-only triplets have the same values shown above. Once
that exact legacy triplet is excluded diagnostically, the existing audit comparison
matches for these published/replayed row counts:

| Table | Rows |
|---|---:|
| `team` | 22 |
| `game` | 11 |
| `team_game` | 22 |
| `player_game_batting` | 210 |
| `player_game_pitching` | 74 |
| `player_season_batting` | 210 |
| `player_season_pitching` | 74 |
| `population` | 963 |

`population` separately relies on the audit's already-existing, tightly gated
legacy projection for an all-false `has_primitive_result`
(`src/baseball_app/training_readiness_audit.py:391-400`). That precedent does not
cover the game fields and should not be generalized into arbitrary field removal.

### Counterfactual isolation, not a proposed patch

To determine whether later semantic assertions also fail, clean Python processes
temporarily replaced only the in-memory comparison projection for the two
chronology suites, and temporarily removed exactly the three replay-only game
keys from the audit's in-memory normalized result. No repository or `var` file was
written. Results were:

- chronology suite: `8 passed in 24.05s`
- completion-probe suite: `21 passed in 0.83s`
- bounded 2010 audit case: `1 passed in 1.45s`

Therefore no independent downstream chronology, play-clock, row-count, identity,
or one-day-scope assertion fails in the scoped cases after isolating this schema
difference. This counterfactual is causal evidence only. Unconditional or global
field stripping would be an unacceptable implementation.

## Consumer trace

### Chronology resolver and dataset path

`resolve_milb_feature_chronology` authenticates schedule raw artifacts and their
StatsAPI scope at `src/baseball_forecast/chronology.py:211-249`. It authenticates
each supplied completion-source index hash, provenance, bound acquisition/policy
code, raw sidecar mapping, URL, game identity, and season at lines 265-325.

`_reconcile_feed` then verifies terminal status, official date, dated team identity,
and current normalization against canonical tables at lines 347-397. Only after
that comparison does it verify contiguous completed plays, terminal-play identity,
timestamps, and retrieval ordering at lines 398-421. The schema mismatch at line
397 therefore prevents otherwise valid completion evidence from reaching its
clock checks.

The exact defect is at lines 393-397: comparison keys come from the current
produced row. `_project` uses `row.get` for the legacy canonical row, so absent
fields become `None`. This is schema-asymmetric equality, and the error text
incorrectly characterizes the result as a count conflict.

The production dataset path calls `verify_snapshot` first, which authenticates all
manifest-declared artifact hashes and row counts
(`src/baseball_forecast/pipeline.py:109-132`), and then invokes chronology
resolution (`src/baseball_forecast/pipeline.py:351-380`). The standalone chronology
resolver itself does not accept an expected canonical manifest digest; it relies on
that caller boundary or on a specialized caller such as the completion probe.

### Completion probe

`authenticated_selections` independently checks the exact manifest pins, each
canonical game artifact hash, canonical boxscore raw URL, schedule raw binding,
and sport scope (`scripts/probe_milb_completion_history.py:81-181`). `_parse_feed`
then requires feed game/season and both dated team sport identities at lines
184-217. `execute` delegates final semantic reconciliation to the chronology
consumer at lines 446-455. The archived 2010 failure is consequently downstream
of source authentication and feed parsing, not a historical `game.sportId` issue.

### Training-readiness audit

The audit verifies expected file digests through `_Context.add`
(`src/baseball_app/training_readiness_audit.py:194-224`), validates every raw
sidecar field and decompressed immutable payload through `_verify_raw_lineage`
(lines 272-303), and checks canonical artifact hashes/row counts in `_read_table`
(lines 306-317). `_replay_milb` rebuilds the tables from authenticated enumerations,
rosters, schedules, and boxscores at lines 620-770. Its generic exact comparator
has only the older population compatibility rule, so current game rows fail at
lines 375-403.

The focused audit test passes `_sha(manifest_path)` calculated from the same local
file (`tests/audits/test_training_readiness.py:677-685`), rather than an external
literal pin. The identical 2010 manifest is independently pinned by the completion
probe, but a repair should make that trust boundary explicit instead of treating a
self-computed digest as an independent pin.

## Fixture classification

The current temporary consumer fixtures are not stale. `_consumer_fixtures`
normalizes source-shaped input with the current `normalize_game` and writes that
current result to temporary Parquet (`tests/ingest/test_milb_completion_probe.py:133-193`).
Those reconciliation and tamper tests pass.

The three 14-column artifacts are immutable canonical historical snapshots whose
bytes match their existing independent pins. Rewriting or "refreshing" them would
destroy the evidence identity the tests are intended to exercise. They are not
ordinary mutable test fixtures. The compatibility gap is in production consumers
that assume current and historical normalization schemas are identical.

The 2019 snapshot has the same exposed legacy schema, but no scoped archived 2019
feed consumer test ran in this investigation. No claim is made that every 2019 row
otherwise replays identically.

## Smallest source-authentication-preserving correction

Proposed repair behavior:

1. Define one shared MiLB game replay compatibility profile for the exact legacy
   14-column schema. Because old and new manifests both say `schema_version=1.0.0`,
   that field alone is not a safe discriminator. Bind the profile to the exact
   canonical schema fingerprint and independently authenticated manifest digest(s),
   preferably through a small immutable compatibility descriptor rather than
   scattered filename checks.
2. At chronology `_reconcile_feed` and audit `_compare_replayed_tables`, compare
   every canonical/shared field exactly. Reject partial presence of the result
   triplet, any unexpected replay-only field, any missing legacy field, or any
   shared-field difference.
3. For this legacy profile only, require the canonical row to say
   `completion_status="terminal_final"`, `is_complete=true`, and
   `is_no_play=false`, and require authenticated replay to derive exactly
   `performance_status="completed_on_field"`,
   `official_result_basis="on_field"`, and `official_result_reason=null`. Only
   then project the absent triplet for equality. Fail closed for forfeits,
   non-null reasons, no-play games, partial games, or any other value combination
   until a separately specified compatibility profile exists.
4. Leave `normalize_game` and all current-schema comparisons unchanged. Retain the
   current raw, URL/scope, identity, table-count, play ordering, completion-time,
   and retrieval-time checks. Improve the chronology exception to distinguish an
   unsupported schema delta from a real canonical count/value conflict.
5. Record the compatibility profile/implementation digest alongside the normalizer
   and resolver in produced chronology/readiness evidence. The current chronology
   binding hashes `chronology.py` but not the imported normalizer, so a versioned
   replay claim should bind both.

This correction does not assert that the old Parquet bytes contained the new
facts. It asserts a source-authenticated semantic replay under an explicitly bound
compatibility profile and should report that distinction.

### Stronger versioned alternative

Publish a new immutable derived snapshot version rather than mutate the old one.
Its manifest should bind the parent manifest SHA-256, every original raw lineage
and artifact hash, the normalizer hash/version, and the compatibility transform
hash, and should materialize the three new fields. Consumers could then use exact
same-schema comparison. The original snapshots and raw payloads remain unchanged
and replayable. This is more work than the narrow comparison repair, but it is the
preferred route if these snapshots will support claims beyond the bounded
chronology probe.

### Required authentication invariants

Any repair or versioned replay must continue to authenticate:

- the exact canonical manifest through an expected digest, then every declared
  Parquet/JSON artifact hash and row count;
- raw sidecar identity/path, all `RawArtifact` fields, gzip payload byte count, and
  payload SHA-256 (`src/baseball_core/storage.py:174-227`);
- provider, exact request URL, request scope, season, sport, game, and date window;
- canonical/raw game identity, official date, dated teams, and all shared boxscore
  totals and player/team workload fields;
- terminal status, contiguous completed play identity, play end times, current
  terminal play, and completion not later than authenticated retrieval;
- the normalizer, compatibility profile, and consumer code versions used to derive
  the result.

## Proposed ownership and regression

| Owner | Responsibility |
|---|---|
| MiLB normalization/schema owner | Specify the exact legacy game compatibility profile and derivation invariants; do not change current `normalize_game` output. |
| Forecast chronology owner | Apply the profile only inside `_reconcile_feed`, preserve raw/play-clock authentication, and bind the compatibility/normalizer code in chronology evidence. |
| Training-readiness audit owner | Apply the same profile in `_compare_replayed_tables`, retain exact comparison elsewhere, and report compatible legacy replay distinctly from byte-identical replay. |
| Test/evidence owner | Add positive pinned legacy coverage plus negative partial-schema, unexpected-field, forfeit/reason, tampered-manifest, tampered-raw, identity, count, and timestamp cases. |

Minimum regression commands for a subsequent repair, from repository root:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/features/test_milb_feature_chronology.py
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_completion_probe.py
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/audits/test_training_readiness.py::test_actual_2010_milb_bounded_probe_replays_but_cannot_claim_a_month
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/features/test_asof.py
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_forfeit_outcome.py::test_ordinary_final_behavior_remains_on_field_and_does_not_require_new_box_identity tests/ingest/test_milb_forfeit_outcome.py::test_no_play_behavior_remains_not_played_without_box_performance
```

The first three must pass without changing any pinned snapshot/raw hash. The
existing chronology tamper cases at
`tests/features/test_milb_feature_chronology.py:149-164` and completion-probe
identity/count mutations at `tests/ingest/test_milb_completion_probe.py:323-349`
must remain rejecting. A new portable administrative-forfeit negative case should
also prove the legacy ordinary-final profile cannot erase
`official_result_basis="administrative_forfeit"` or a non-null reason.

## Residual risk and non-claims

- No repair was implemented; the three baseline commands remain failing as
  recorded above.
- The in-memory counterfactual proves causality only for the nine pinned 2025
  feeds and the bounded 2010 case. It does not authorize compatibility for unknown
  snapshots, historical forfeits, or arbitrary future schema additions.
- Manifest `schema_version=1.0.0` is insufficient to identify normalization
  capabilities. A repair gated only on that string could hide real regressions.
- Direct callers of `resolve_milb_feature_chronology` do not currently supply an
  expected snapshot manifest digest. The normal production pipeline verifies
  snapshot artifacts first, but an explicit compatibility descriptor/digest is
  needed for a self-contained standalone replay claim.
- No network source, active collector state, acquisition lock, or file under
  `var` was touched during this diagnosis.
