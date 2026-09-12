# T18 chronology compatibility repair

## Scope and outcome

T02 implements only the approved legacy ordinary-final replay boundary. It does
not rewrite a historical snapshot or raw artifact, change the MiLB producer,
restart acquisition, complete T18, or authorize T19.

The six failures recorded by the T01 diagnosis now pass through production
chronology/readiness consumers. The repair is not a general field-stripping
rule. Both consumers call the same compatibility implementation, and all normal
current-schema comparisons retain their strict value checks.

## Authenticated compatibility profile

`src/baseball_core/milb_replay_compatibility.py` defines one profile,
`milb_legacy_ordinary_final_v1`, with three independent manifest pins:

| Snapshot | Manifest SHA-256 |
|---|---|
| `milb-2010-2010-9a8b0bc1c36e292e` | `01db3a4f7928396b4752dc42f3364766be546a21b486f69b1c822c73ac588f14` |
| `milb-2019-2019-e4e385911ca7f2ba` | `98f2e98de1d5c0d4cdb18dc93893484e2670b834c6322823313b83b50ab559eb` |
| `milb-2025-2025-4e934fbfbaba9e63` | `235a866a2803764caa56aec72ac820cb9b5d96265fdf1089ab84f62e98b2547f` |

Activation requires all of the following:

- the canonical game Arrow schema is exactly the pinned 14 fields, in order,
  with the pinned types, nullability, and no schema/field metadata;
- the current replay has exactly those 14 fields plus
  `performance_status`, `official_result_basis`, and
  `official_result_reason`, with no partial or additional delta;
- the snapshot directory identity and manifest bytes match one of the literal
  pins, and the manifest retains real StatsAPI provenance and schema `1.0.0`;
- every manifest-declared Parquet/JSON artifact remains inside that snapshot,
  has its declared SHA-256, and has its declared row count;
- every row presented for compatibility projection must be an ordinary terminal
  final (`terminal_final`, complete, not partial, not no-play); the full
  snapshot need not contain only such rows. The pinned 2025 snapshot includes
  five `not_played` games (`780330`, `780776`, `781003`, `781006`, and
  `781380`), which cannot receive this ordinary-final projection; and
- replay derives exactly `completed_on_field`, `on_field`, and a null official
  result reason.

Only after those checks does the helper project the three absent derived fields.
The consumers still compare every shared field; chronology continues to exclude
only `raw_artifact` from its feed-versus-boxscore value comparison, as before.
Unknown/rehashed manifests, partial/unexpected schemas, administrative forfeits,
non-null reasons, no-play games, partial games, row-count changes, and shared
semantic changes reject.

## Consumer and evidence bindings

- `src/baseball_forecast/chronology.py` applies the shared profile at the game
  reconciliation boundary. A newly resolved chronology and its dataset-contract
  binding now carry the resolver, MiLB normalizer, and compatibility-code
  digests, plus the exact legacy manifest digests for profiles actually used.
- `src/baseball_app/training_readiness_audit.py` applies the same profile only
  for raw-to-canonical MiLB game replay. New readiness input indexes must bind
  the shared compatibility source in `producing_code`; the emitted audit check
  records both the normalizer and compatibility digests. Chronology contracts
  are rejected if either code digest differs or an activated compatibility
  manifest is absent from the contract's authenticated canonical sources.

Final implementation digests used by the verification run were:

| File | SHA-256 |
|---|---|
| `src/baseball_core/milb_replay_compatibility.py` | `075c8c35e5f510528f08a7a7de74449402eec01012219fe855b6c7a9a3604fd5` |
| `src/milb_engine/statsapi_milb.py` | `b3316714b1c01889132b8c3bd5ef75c5b6707a82e5ba75ad64497a601458be8d` |
| `src/baseball_forecast/chronology.py` | `5f47bd489cc9494e98b185f183cf46696a07f2c972ae561769ceb6cb53710912` |
| `src/baseball_app/training_readiness_audit.py` | `1b001a5a9c42d231cbdbe52e18d7fe60906e6a99f57e499bb11bd8ed056ab7ef` |

## Regression coverage and verification

### T04 portable coverage

The portable suite creates its own temporary `milb/snapshots` layout with the
exact legacy Arrow schema, one ordinary-final game row, and a declared
non-game JSON artifact. Before any attack, the fixture records the pristine
manifest SHA-256 as one temporary, test-local trusted pin. It does not change
the production pins or validator implementation, and it never refreshes that
pin after an attack.

The `portable`-named tests call the production compatibility helper directly
for the synthetic positive, result-triplet semantics, partial/additional
schema, rehashed-manifest, non-game-artifact, and declared-row-count cases.
They call the production readiness replay comparator for a shared-field
mismatch, so the successful authenticated projection is followed by its normal
strict row comparison. No reconciliation or authentication function is
monkeypatched.

The clean-checkout-independent command run from the repository root was:

```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/features/test_milb_replay_compatibility.py -k portable
```

Final result: exit `0`, `16 passed, 12 deselected in 1.23s`. The selected
portable subset had zero skips and reads no `var` fixture data.

The complete compatibility test module was then run from the repository root:

```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/features/test_milb_replay_compatibility.py
```

Final result: exit `0`, `28 passed in 1.16s`.

### Retained actual pinned-source coverage

The original actual-source tests remain separate from the portable subset.
When the local pinned snapshots are present, they authenticate all three
literal production manifest pins and every declared artifact, and retain the
actual semantic, rehashed-manifest, and altered-non-game-artifact assertions.
They are historical-evidence coverage rather than a portable-fixture claim.
Existing companion tests retain the source-index, raw-lineage, identity,
count, timestamp, current-schema, ordinary-final, no-play, and level-recovery
assertions.

### Historical T02 verification

The following broader T02 command remains the recorded implementation
verification rather than a claim about the T04 fixture correction:

```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/features/test_milb_replay_compatibility.py tests/features/test_milb_feature_chronology.py tests/ingest/test_milb_completion_probe.py tests/audits/test_training_readiness.py tests/features/test_asof.py tests/ingest/test_milb_forfeit_outcome.py tests/features/test_milb_level_recovery_contract.py
```

Final result: exit `0`, `118 passed in 50.57s`.

This includes all six originally failing cases: the four chronology cases, the
archived 2010 completion-probe consumer case, and the bounded 2010 readiness
replay case. No production reconciliation was monkeypatched for those cases.

## Immutable-source preservation

Post-repair SHA-256 recomputation returned the same three manifest pins recorded
above and in the T01 diagnosis. The positive profile tests additionally rehashed
every artifact declared by all three manifests and checked every declared row
count. Neither T02 nor T04 edited `var`, source policy, acquisition scripts,
or the frozen T17 contract, and neither used the network or collector. For T04,
the four production-file SHA-256 values in the preceding table were recomputed
and still match; the authorized changes are this report and the compatibility
test module.

## Changed files

- `src/baseball_core/milb_replay_compatibility.py` (new shared profile)
- `src/baseball_forecast/chronology.py`
- `src/baseball_app/training_readiness_audit.py`
- `tests/features/test_milb_replay_compatibility.py` (new adversarial suite)
- `tests/features/test_milb_feature_chronology.py`
- `tests/audits/test_training_readiness.py`
- `docs/evidence/t18_chronology_compatibility_repair.md` (this report)

T04 changes are limited to `tests/features/test_milb_replay_compatibility.py`
and this report. The test-only snapshot lives under pytest temporary storage;
it does not create or alter a repository `var` artifact.

## Remaining limits

- Compatibility is limited to the three literal manifests and the one ordinary
  on-field result triplet. A new manifest, schema, or result basis requires a new
  reviewed profile; rehashing an old manifest does not extend trust.
- The 2010 and 2025 sources have end-to-end consumer replay coverage. The 2019
  snapshot has actual pinned schema/artifact authentication and positive profile
  projection coverage, but this repair does not claim a separately archived
  2019 live-feed chronology replay.
- Portable synthetic coverage proves the authentication and rejection paths
  without local historical data; it is not a substitute for the retained
  actual-source evidence. In a checkout without ignored `var` snapshots, only
  the actual-source tests may skip, never the `-k portable` subset.
- Current-schema bounded files may encode an all-null optional string as Arrow
  `null`. They are recognized by the exact current field set and remain subject
  to the existing strict row-value comparison; the exceptional legacy schema is
  the only path with a type/nullability/metadata pin and projection.
- This repair establishes replay compatibility, not full-period historical
  completeness, readiness acceptance, model quality, or permission to train.
