# T18 completion checkpoint correction independent verification

Current refresh: 2026-09-08 UTC (`2026-09-08-648e`; 2026-09-07 CDT)  
Kit task: `mlb-chronology-backfill` / `T02`  
Responsibility: independent verification with report-only ownership

## Current outcome — validation-metadata correction

PASS. The current collector reconstructs each successful attempt's complete
validation record from its authenticated raw artifact, deterministic selected
game, strict source index, and the real
`resolve_milb_feature_chronology` result. Publication preflight and public
checkpoint replay independently require the supplied seven-field record to
match that reconstruction exactly. Empty, missing, extra, malformed, false
clock-state, wrong timestamp/digest/resolution/consumer, and wrong compatibility
metadata reject even after the attempt and checkpoint content addresses are
recomputed. A valid unchanged chain resumes without fetching its prior success,
and a gap cannot carry success validation metadata.

The cancellation-transition and offline-cache checkpoint corrections remain
effective, as do the earlier exact-byte recovery, semantic
request/artifact/source correlation, and truthful no-play accounting fixes. The
current exact T02 gate and all focused retained selectors passed with no failure
or skip. No verification defect was found and no implementation repair was
made.

Only this report was refreshed by this T02 run. No source, collector, test,
other report, kit status, kit notes, snapshot, raw artifact, `var` content, or
frozen T17 file was edited. No network request, collector start, live
acquisition, delegation, or model training was performed.

## Exact verification — current refresh

The exact T02 command was run from the repository root as specified:

```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_completion_history.py -k validation_metadata_reconciliation
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_completion_history.py tests/ingest/test_milb_completion_probe.py tests/features/test_milb_replay_compatibility.py tests/ingest/test_milb_no_play_shells.py tests/features/test_milb_ordinary_completion.py
test -s docs/evidence/t18_completion_checkpoint_verification.md
```

Observed result from the final post-refresh run: exit `0`. The required metadata
selector reported `14 passed, 73 deselected in 6.86s`; the integrated pytest
command reported `380 passed in 47.49s`; and the nonempty-report check exited
`0`. There were zero failures and
zero skips. The 73 deselections are intentional selector behavior, not skips.

The retained acceptance-correction selectors were also rerun independently:

```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_completion_history.py -k cancellation_success_transition_resume
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_completion_history.py -k offline_cache_failure_resume
```

Observed result: exit `0`; cancellation reported `6 passed, 81 deselected in
13.62s`, and offline-cache failure/resume reported `2 passed, 85 deselected in
4.16s`. There were zero failures and zero skips.

A focused retained-three-fixes gate was run as additional evidence:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_completion_history.py -k 'interrupted_acquisition_recovers_exact_bytes_without_fetch or rehashed_attempt_semantic_correlation_rejects or contradictory_no_play_is_an_explicit_gap'
```

Observed result: exit `0`; `23 passed, 64 deselected in 6.87s`, with zero
failures and zero skips.

## Validation-metadata correction inspection

`SUCCESS_VALIDATION_FIELDS` is a closed seven-field schema containing the
production consumer name, chronology result digest, resolution, eligibility and
terminal timestamps, nonmonotone-clock flag, and optional legacy compatibility
manifest digest. `_derive_success_validation` does not trust the stored record:
it authenticates the source-entry shape and immutable raw artifact, reparses the
bound game feed, requires the completion shape, runs the production feed
reconciliation and schedule lower-bound checks, and compares the selected
game's public chronology boundary with that raw reconciliation. It then derives
the authoritative validation record and complete consumer summary.

`_reconcile_success_validation` first requires the exact field set, derives the
record again, and compares canonical bytes. It is called in both required trust
boundaries:

- `_validate_checkpoint_transition` invokes it before either the attempt or
  checkpoint is content-addressed, after independently checking the selected
  game, artifact/source correlation, complete candidate source set, strict
  source-index contents, and collector/policy bindings. The reconstructed
  consumer summary must also equal the candidate state before publication.
- `_load_checkpoint_chain`, reached by the public plan/resume path, invokes it
  for every successful node after authenticating and replaying the immutable
  attempt, source index, and predecessor state. The reconstructed summary must
  equal the checkpoint summary, and the final index is run through the
  production chronology consumer once more.

Gap preflight and replay require `source_entry` and `validation` to be null, a
real gap mapping to be present, and the entire validated state to remain equal
to its predecessor. Thus unsupported or retryable gaps retain their distinct
reason/evidence semantics without borrowing success metadata.

The required regression exercises the real execution boundary and public
resume, not a helper-only path. Its 12 attacks cover an empty record, a missing
field, an extra field, wrong consumer, wrong chronology digest, wrong
resolution, wrong eligibility, malformed timestamp, malformed boolean, wrong
terminal timestamp, wrong nonmonotone flag, and wrong compatibility digest.
Each attack rejects before durable preflight publication and again after both
immutable nodes are rehashed. The two remaining selected tests prove unchanged
success resumes without refetching game 101 and that a rehashed gap cannot claim
success validation.

## Retained checkpoint corrections

1. **Cancellation-consistent transitions.** Execution holds a complete
   `committed_state` and builds a separate `candidate_state`. A success adopts
   the candidate only after successful validation; a caught cancellation after
   raw acquisition records a retryable gap against the unchanged predecessor.
   Preflight validates the whole transition before publication. Six regression
   stages span candidate-index construction, success assignment, attempt and
   checkpoint publication, and checkpoint-event emission. Every persisted
   checkpoint replays, exact acquired bytes are recovered without another
   fetch, prior successes survive, and descendants contain no phantom state.
2. **Offline-cache failure checkpoints.** Unauthenticated missing or corrupt
   explicitly bound sidecars raise `OfflineCacheAuthenticationError` before the
   attempt/checkpoint path. The prior chain remains byte-for-byte usable and the
   same game is immediately retryable. Artifact-free attempts are admitted only
   for bounded pre-response network gaps, so a fully rehashed forged offline
   gap rejects during public replay.
3. **Interruption-safe exact-byte recovery.** `_AcquisitionStore` durably binds
   exact response bytes and request/game/manifest/parent/ordinal/implementation
   context before downstream raw storage and validation. Four fault-injection
   stages prove explicit-pin recovery reuses the bound bytes with zero new
   transport calls and then passes real chronology validation.
4. **Semantic request/artifact/source correlation.** Attempt replay validates
   source, endpoint, URL, mode, cache/network flags, attempt bounds, selected
   game, raw artifact, acquisition context, successful source entry, source
   index, and public consumer result. Nine rehashed semantic attacks remain
   rejected, including another game's valid artifact and a different valid
   revision of the same game.
5. **Truthful no-play accounting.** Ten contradiction forms—including populated
   zero-stat player rows, nonzero team counts, and inconsistent result
   semantics—remain explicit
   `contradictory_no_play_performance_or_result` gaps. Only internally
   consistent statless no-play rows are excluded as no-performance evidence.

## Accepted pins, frozen T17, and read-only plan

The local immutable inputs rehashed to their recorded pins:

| Evidence | SHA-256 |
|---|---|
| 2010 canonical manifest | `01db3a4f7928396b4752dc42f3364766be546a21b486f69b1c822c73ac588f14` |
| 2019 canonical manifest | `98f2e98de1d5c0d4cdb18dc93893484e2670b834c6322823313b83b50ab559eb` |
| April 2025 canonical manifest | `235a866a2803764caa56aec72ac820cb9b5d96265fdf1089ab84f62e98b2547f` |
| accepted nine-feed chronology index | `04cee5cf97e932abd5ed9f39640ee0b985fcf48e6b45ecd1a20ce452a66edc88` |
| accepted chronology acquisition receipt | `93d352812d05cccab8d596d11150c0f97aa095fb582bdf9e26c8d00f2567a26a` |
| archived acquisition program bound by the index | `eb3f4a7c3c71f2643716a7cf4da2efa419486c36f7d212d71951326f04272377` |
| admitted source policy bound by the index | `b29fa2c7d7bf337e2ac59d13942b1867e2e5b7650bacfd0fff45a004bdf580a4` |
| archived producer for accepted 2025 evidence | `0e6aa1c9450a2ca244d307021476bd685ff5f535b97503e220a237624402743e` |

The accepted index remains exactly
`milb_feature_chronology_sources_v1`, `provenance=real`,
`source_vintage=retrospective_archived_retrieval`, and
`training_ready=false`. It contains nine 2025 `live_feed_chronology` sources,
binds the archived acquisition program and unchanged admitted policy above, and
is itself hash-bound by the receipt. The receipt still binds its accepted
predecessor plus the unchanged storage and transport hashes. The current main
normalizer promotion does not relabel the accepted 2025 data: the archived
producer at the recorded `0e6aa1...` path independently rehashed to that value.

`docs/evidence/t17_forecast_evaluation_handoff.json` rehashed to
`0135909b53b6343f0364851ac46b808556bea33333149c51c85f6dd69d8580b6`.
All 17 listed `owned_files` were independently rehashed: 17 matched and zero
mismatched. No frozen T17 artifact was changed.

A fresh default-mode invocation used the explicit April manifest, accepted
parent, and limit 25. It exited `0` and reported `mode=read_only_plan`,
`network=false`, `writes=false`, and `training_ready=false`. It reproduced 1,410
canonical games, 1,405 performance games, five explicit no-performance
exclusions, nine already validated sources, 1,396 unresolved games, 25 selected,
1,371 remaining, and zero unsupported gaps. The selection fingerprint remained
`8087939eb194cebaa1498a59199db639d6f02a7b446d6c6bb93ec9f1384b57f1`;
the current implementation-bound plan fingerprint is
`a5e26451cae27961a9c5c1f8a869cf38645f9840e5abb24fb814d4b5e499721d`.
The production consumer accepted the nine-feed parent with current result
SHA-256 `86ace1b5002c33d517711b8a8918ad88b8215bc112225f06c9f398605822527d`,
1,410 games, six actual completion instants, three conservative boundaries,
and 1,401 source-date conventions.

The plan emitted four sandbox-only Arrow CPU-cache discovery warnings because
`sysctlbyname` was not permitted. They did not change the JSON result or exit
status. The current result digest is intentionally distinct from the older
dated-history observation because the chronology contract includes the current
normalizer digest; the plan-authorized normalizer promotion changed that binding
while the accepted source index and its archived producer remained unchanged.

## Current reviewed file hashes

| Role | Path | SHA-256 |
|---|---|---|
| collector | `scripts/acquire_milb_completion_history.py` | `b0b37f7909fea1c942e9caab883dc1ba3894c16f2779818c510aa041ee129fb7` |
| collector regression | `tests/ingest/test_milb_completion_history.py` | `cef4afa9b2f59d6bf1e452c6e176263107df5a143a22a655622bbdd1d562bb1e` |
| collector handoff | `docs/t18_completion_history_handoff.md` | `b98f2b49c3fa5c1277cbdfb2b11ac204988b2ef2f33cb38d58003550b489b954` |
| source policy | `config/sources.yaml` | `b29fa2c7d7bf337e2ac59d13942b1867e2e5b7650bacfd0fff45a004bdf580a4` |
| immutable storage | `src/baseball_core/storage.py` | `5eea35354aa60ce5fcc99f2e0fdbf031004ffc0a2b3ab10b1304ffde1515ddc0` |
| policy transport | `src/baseball_core/transport.py` | `f12009605e1935f0a48e7e111bac2f9a44cb22509699211f2c53af33135e6020` |
| current promoted normalizer | `src/milb_engine/statsapi_milb.py` | `d18b635a2581d57b154b5c9063400bf78a1656921905dfff855e1142dd779659` |
| current WHIP-placeholder regression | `tests/ingest/test_milb_no_play_rate_placeholder.py` | `5c4a47f669c3a4bcd6ff0ad88ed5198714f767a1f9fa0e3a68cf03f1e240af74` |
| archived accepted-2025 producer | `var/mlb-platform/training/producer-code/0e6aa1c9450a2ca244d307021476bd685ff5f535b97503e220a237624402743e/statsapi_milb.py` | `0e6aa1c9450a2ca244d307021476bd685ff5f535b97503e220a237624402743e` |
| production chronology | `src/baseball_forecast/chronology.py` | `c79c82ad50f3f28e3004f93110ccb99799355ea0f8eee1fdf82e77703a230c5f` |
| legacy compatibility | `src/baseball_core/milb_replay_compatibility.py` | `075c8c35e5f510528f08a7a7de74449402eec01012219fe855b6c7a9a3604fd5` |
| accepted no-play regression | `tests/ingest/test_milb_no_play_shells.py` | `be48b7878da6990945709f6af80393bee9b3273fdcc856a86a575b56cf476e32` |
| accepted no-play report | `docs/evidence/t18_no_play_shell_repair.md` | `9d4cbe0754eab9822191976963d8af23a04e082cb1f083fde8c8492cb89157b3` |
| ordinary-completion regression | `tests/features/test_milb_ordinary_completion.py` | `5611c4f46f819d7cc8df350ba1070dc89eba507598fe4c5fb8aa94bd420035d9` |
| ordinary-completion report | `docs/evidence/t18_ordinary_completion_repair.md` | `9b33025baa7e7361b74a43288ec63c4fe859b49fa6108c478149053170dcc29c` |

The T01 files above are the final validation-metadata candidate. The current
normalizer and WHIP-placeholder test exactly match the separately sanctioned
input hashes in the T02 dispatch clarification. Immediately before this refresh,
the prior T02 report rehashed to
`84ff33914c6f3ce5d358919787c53f1d6d52ad0a1321fd3e6a699e14a67d6126`;
it is retained below as dated history.

## Current limitations

All write-path tests used temporary fixture roots and controlled transport; pin
checks and the default plan read existing local immutable evidence. No live
`--run` invocation or network request was authorized or attempted. This
verification does not establish current provider availability, actual HTTP
retry behavior, behavior under a real concurrent source writer, recovery after
an operating-system crash, or completion of the historical backfill.
Retrospective retrieval does not prove historical public availability.

The repository's relevant implementation and evidence files are largely
untracked, so Git cannot establish historical authorship or a complete
repository-wide ownership diff. Current hashes, immutable pins, the report-only
before/after check, source inspection, and executed gates establish the bounded
reviewed surface; they do not replace phase review or final orchestration
acceptance. This report makes no T18 readiness, training-readiness,
model-quality, source-availability, or source-completeness claim.

# Dated history — 2026-09-07 cancellation-transition verification

The remainder is the prior T02 report retained as required history. Its test
counts, implementation hashes, plan fingerprint, and consumer digest describe
that earlier candidate and are superseded where the current refresh above gives
new values.

Date: 2026-09-07  
Kit task: `mlb-chronology-backfill` / `T02`  
Responsibility: independent verification with report-only ownership

## Outcome

PASS. The final cancellation-transition correction keeps the last committed
validated-source state separate from a prepared success. Cancellation during
validation or candidate-index publication can therefore persist only a gap with
the exact predecessor state; cancellation before or during attempt/checkpoint
publication propagates without relabeling a partly published success. Every
checkpoint that reached immutable fixture storage replayed, recovery reused the
exact acquired bytes without a second fetch, and a later descendant retained all
prior successes without a phantom success or gap.

The preceding offline-cache acceptance correction also remains effective.
Missing, corrupt, or otherwise unauthenticated explicitly bound cache metadata
cannot publish an artifact-free attempt or checkpoint. The prior authenticated
checkpoint stays usable, the same deterministic game remains immediately
retryable from corrected evidence, and a later descendant replays through the
production chronology consumer. A recomputed content-addressed checkpoint
containing the former artifact-free offline-gap shape still rejects.

The earlier three independent-review corrections also remain present: acquired
response bytes can be recovered across the post-fetch/pre-checkpoint interruption
window without another fetch; request, acquisition, raw artifact, selected game,
successful source, and source-index state are semantically correlated during
publication and replay; and contradictory no-play observations are explicit gaps
rather than silent no-performance exclusions.

Only this report was refreshed by T02. No source, collector, test, other report,
kit status, kit notes, snapshot, raw artifact, or `var` content was edited. No
network request, collector start, live acquisition, delegation, or model training
was performed.

## Exact verification

The T02 command was run from the repository root exactly as specified:

```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_completion_history.py tests/ingest/test_milb_completion_probe.py tests/features/test_milb_replay_compatibility.py tests/ingest/test_milb_no_play_shells.py tests/features/test_milb_ordinary_completion.py
test -s docs/evidence/t18_completion_checkpoint_verification.md
```

Observed result: exit `0`; pytest reported `366 passed in 33.31s`, `0 failed`, and `0
skipped`. The nonempty-report check also exited `0`. Because no skip was taken,
the locally available immutable legacy-snapshot and no-play replay cases executed
as positive tests rather than being substituted by portable coverage.

Both acceptance-correction selectors were also run independently:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_completion_history.py -k cancellation_success_transition_resume
```

Observed result: exit `0`; `6 passed, 67 deselected in 8.44s`.

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_completion_history.py -k offline_cache_failure_resume
```

Observed result: exit `0`; `2 passed, 71 deselected in 3.01s`. Deselection is
intentional selector behavior, not a skip.

## Cancellation-transition correction inspection

`execute` reconstructs one `committed_state` from the authenticated parent and
checkpoint chain. A prospective source, strict source index, and real production
consumer result are copied into a separate `candidate_state`; the predecessor is
not mutated. `next_state` selects that candidate only after the outcome is
`validated_success`. A `KeyboardInterrupt` caught during feed validation or
candidate-index publication instead records a retryable
`cancelled_after_raw_acquisition` gap and selects the unchanged committed state.
Interruptions raised by attempt/checkpoint persistence occur outside that catch,
so a prepared success is not converted into a contradictory gap.

Before writing either content-addressed node,
`_persist_attempt_and_checkpoint` calls `_validate_checkpoint_transition`. A
success must add exactly the selected game's artifact-bound source to the
predecessor, and its strict index and consumer result are re-read and revalidated.
A gap must have no success fields and its complete next state must equal its
predecessor. Replay independently applies the same source-index and consumer
invariants to every node in the chain.

The six-case portable regression interrupts after candidate-index publication,
before the success outcome assignment, before attempt publication, after attempt
publication, after checkpoint publication, and after the emitted checkpoint
event. It starts with a real prior success, uses the production transition,
immutable persistence, replay loader, raw store, transport facade, and chronology
consumer, and verifies that:

- every checkpoint file that reached fixture storage is independently replayable;
- prior source state is unchanged on uncommitted branches;
- the documented acquisition recovery path consumes the exact captured bytes
  with zero additional transport calls;
- an emitted success is resumed normally rather than recovered or fetched again;
  and
- a subsequent successful descendant contains exactly the three expected games,
  with no phantom success or gap inherited from an abandoned branch.

## Offline-cache correction inspection

`OfflineCacheAuthenticationError` is a typed, retryable transport failure that
records the selected game, the explicit cache binding, and the prior checkpoint
binding. In offline mode, a failure before `PolicyTransport.fetch` returns an
authenticated artifact is converted to this error and re-raised before the
common attempt/checkpoint persistence path. Therefore it cannot increment the
ordinal, alter the prior source index, or create a descendant that replay later
rejects.

The persistence boundary is independently fail-closed. Before an attempt is
written, `_persist_attempt_and_checkpoint` calls `_verify_attempt_artifact`.
Artifact-free attempts are permitted only for a bounded pre-response network
gap; an offline-cache replay without an artifact rejects with `checkpoint request
lacks its acquired artifact`. The same validation is applied while loading each
checkpoint node, so recomputing both content addresses after semantic mutation
does not make the old invalid shape acceptable.

The focused portable test establishes a prior validated success using the real
`PolicyTransport`, `ImmutableRawStore`, checkpoint loader, and public
`resolve_milb_feature_chronology` consumer. For both missing and corrupt
sidecars it verifies:

- the typed retryable rejection and preserved prior checkpoint binding;
- byte-for-byte unchanged attempt, checkpoint, and receipt histories;
- replay of the preserved success and deterministic reselection of the failed
  game;
- successful retry from corrected authenticated bytes;
- replay of that checkpoint and a later descendant through the production
  chronology consumer; and
- rejection of a semantically forged, fully rehashed artifact-free offline
  attempt/checkpoint chain.

## Prior three corrections

1. **Interruption-safe exact-byte recovery.** `_AcquisitionStore.put` first
   writes and durably flushes a content-addressed acquisition record containing
   the exact response bytes and request, selected-game, manifest, parent,
   ordinal, prior-checkpoint, and implementation context. It emits the binding
   before delegating to the unchanged raw store. Explicit recovery authenticates
   that external pin and context, rebuilds or reuses the exact raw artifact,
   performs normal feed validation and public-consumer validation, and records
   zero new fetches. Portable fault injection covers raw storage, immediately
   after fetch, during validation, and before checkpoint publication.
2. **Semantic request/artifact/source correlation.** Replay validates source,
   endpoint, URL, mode, network/cache flags, transport-attempt bounds, selected
   game, actual immutable raw metadata, acquisition response fields, successful
   source entry, source index, and consumer result. Parameterized attacks replace
   request fields, bind another game's artifact, or bind a different valid
   revision of the same game, then recompute attempt and checkpoint addresses;
   all reject semantically.
3. **Truthful no-play accounting.** Snapshot authentication treats populated
   player rows, including all-zero observations, nonzero or complete team rows,
   and contradictory result fields as
   `contradictory_no_play_performance_or_result` gaps. Only internally consistent
   statless no-play rows become explicit no-performance exclusions. Completed,
   partial, forfeit, and other unsupported result shapes retain their separate
   handling.

## Accepted source pins and read-only plan

The following local immutable inputs rehashed to their externally recorded pins:

| Evidence | SHA-256 |
|---|---|
| April 2025 canonical manifest | `235a866a2803764caa56aec72ac820cb9b5d96265fdf1089ab84f62e98b2547f` |
| accepted nine-feed chronology index | `04cee5cf97e932abd5ed9f39640ee0b985fcf48e6b45ecd1a20ce452a66edc88` |
| accepted chronology acquisition receipt | `93d352812d05cccab8d596d11150c0f97aa095fb582bdf9e26c8d00f2567a26a` |
| archived acquisition program bound by that index | `eb3f4a7c3c71f2643716a7cf4da2efa419486c36f7d212d71951326f04272377` |
| admitted source policy bound by that index | `b29fa2c7d7bf337e2ac59d13942b1867e2e5b7650bacfd0fff45a004bdf580a4` |

The source index retains the strict `milb_feature_chronology_sources_v1` shape,
`provenance=real`, `source_vintage=retrospective_archived_retrieval`, nine
game-specific `live_feed_chronology` sources, and `training_ready=false`. Its
source-policy binding matches the current file. The receipt binds that exact
index and its accepted predecessor.

The three explicitly supported legacy manifests also match the fixed
compatibility pins:

| Snapshot | SHA-256 |
|---|---|
| `milb-2010-2010-9a8b0bc1c36e292e` | `01db3a4f7928396b4752dc42f3364766be546a21b486f69b1c822c73ac588f14` |
| `milb-2019-2019-e4e385911ca7f2ba` | `98f2e98de1d5c0d4cdb18dc93893484e2670b834c6322823313b83b50ab559eb` |
| `milb-2025-2025-4e934fbfbaba9e63` | `235a866a2803764caa56aec72ac820cb9b5d96265fdf1089ab84f62e98b2547f` |

A fresh default-mode invocation against the explicit April manifest and
accepted parent exited `0` and reported `mode=read_only_plan`, `network=false`,
`writes=false`, and `training_ready=false`. It reproduced 1,410 canonical
games, 1,405 supported performance games, five explicit no-performance
exclusions, nine already validated sources, 1,396 unresolved games, 25 selected
under the explicit cap, 1,371 remaining, and zero unsupported gaps. Its
selection fingerprint was
`8087939eb194cebaa1498a59199db639d6f02a7b446d6c6bb93ec9f1384b57f1`;
the current implementation-bound plan fingerprint was
`12668a4d7306c8dd493fe452a859c183a14c058a43db3b53e5baa6a8de3bb281`.
The real production consumer accepted the nine-feed parent and returned result
SHA-256 `c45d4e1dcf9c64f4fe81177043df2c82a0db4bf06a6322f22a9548aacafecceb`.

## Frozen T17 preservation

`docs/evidence/t17_forecast_evaluation_handoff.json` rehashed to
`0135909b53b6343f0364851ac46b808556bea33333149c51c85f6dd69d8580b6`.
Each of its 17 `owned_files` was independently rehashed against the recorded
digest: 17 matched and zero mismatched. No frozen preregistration, schema,
evaluation source, documentation, or evaluation test was edited.

## Final reviewed file hashes

The T01 correction changed only its original three-file surface relative to the
prior integration report. The current final SHA-256 values are:

| Role | Path | SHA-256 |
|---|---|---|
| collector | `scripts/acquire_milb_completion_history.py` | `3b0e1919499dcff3adfe141d0f863f3894f4a21b103f0f69274e95699db74f61` |
| collector regression | `tests/ingest/test_milb_completion_history.py` | `b29a4c027cfe63c006b9dfad63b88fcceab5c8676eaf869db96d27a61323f820` |
| collector handoff | `docs/t18_completion_history_handoff.md` | `ce8695c4b7d37a3b318d27148bbc6e171fa57f52574d10017d953125f6b154e0` |
| source policy | `config/sources.yaml` | `b29fa2c7d7bf337e2ac59d13942b1867e2e5b7650bacfd0fff45a004bdf580a4` |
| immutable storage | `src/baseball_core/storage.py` | `5eea35354aa60ce5fcc99f2e0fdbf031004ffc0a2b3ab10b1304ffde1515ddc0` |
| policy transport | `src/baseball_core/transport.py` | `f12009605e1935f0a48e7e111bac2f9a44cb22509699211f2c53af33135e6020` |
| accepted no-play normalizer | `src/milb_engine/statsapi_milb.py` | `0e6aa1c9450a2ca244d307021476bd685ff5f535b97503e220a237624402743e` |
| production chronology | `src/baseball_forecast/chronology.py` | `c79c82ad50f3f28e3004f93110ccb99799355ea0f8eee1fdf82e77703a230c5f` |
| legacy compatibility | `src/baseball_core/milb_replay_compatibility.py` | `075c8c35e5f510528f08a7a7de74449402eec01012219fe855b6c7a9a3604fd5` |
| accepted no-play regression | `tests/ingest/test_milb_no_play_shells.py` | `be48b7878da6990945709f6af80393bee9b3273fdcc856a86a575b56cf476e32` |
| accepted no-play report | `docs/evidence/t18_no_play_shell_repair.md` | `9d4cbe0754eab9822191976963d8af23a04e082cb1f083fde8c8492cb89157b3` |
| ordinary-completion regression | `tests/features/test_milb_ordinary_completion.py` | `5611c4f46f819d7cc8df350ba1070dc89eba507598fe4c5fb8aa94bd420035d9` |
| ordinary-completion report | `docs/evidence/t18_ordinary_completion_repair.md` | `9b33025baa7e7361b74a43288ec63c4fe859b49fa6108c478149053170dcc29c` |

The unchanged source-policy, storage, transport, no-play, chronology,
compatibility, and ordinary-completion hashes match the superseded T02 report.
That report rehashed to
`aaeac5a119f597b3ab1834ea00c2c19763f9d1692c8c3e5f69bac7f7fe035e8f`
before this refresh. Its post-offline-cache, pre-cancellation-correction
collector/test/handoff candidate hashes were
`3946540707886c62dea04d385622af651f040e5abdfc9dfdb34b600584e58c80`,
`e0274d7b750746356bd00f7123160bbbde849db9877d74664510cd480a2dc136`,
and `482b8dd7a2860b15ea0ac6b2f943ce30c067901b65691a258bde3114b354795e`.
That 360-test candidate is retained only as rejected history because subsequent
acceptance found the cancellation-transition defect.

The still earlier pre-offline-cache-correction candidate hashes were
`2ecfbcd1d4e5a2880d4a84e798c2a2eb85002e8f815bcbc9ba5987210de46f61`,
`20e78ee453beb48fd1dcf536cdee68b4cb982c45c03781bf3b124a518a322ab5`,
and `70f48ef2d921ed05a3fb58023f7ec3a8d6090210fa66be4a6622202c0aa92cbc`,
respectively. They are likewise history, not accepted final hashes.

## Limitations

All write-path tests used temporary fixture roots and controlled transport; the
pin checks and plan used existing local immutable evidence. No live `--run`
invocation was authorized or attempted. This verification therefore does not
establish current provider availability, actual HTTP retry behavior, behavior
under a real concurrent source worker, recovery after an operating-system crash,
or completion of the historical backfill. Retrospective retrieval still does
not prove historical public availability.

The repository's relevant implementation and evidence files are largely
untracked, so Git cannot establish historical authorship or a complete
repository-wide ownership diff. Current hashes, prior evidence hashes, the
T02-only before/after checks, and the exact gate establish the bounded reviewed
surface; they do not replace final orchestration acceptance. This report makes
no T18 readiness, training-readiness, model-quality, or source-completeness
claim.
