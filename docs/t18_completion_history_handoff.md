# T18 completion-history collector handoff

Status: collector implementation and portable validation only. No live source
acquisition was performed by this kit, and no result described here establishes
T18 training readiness.

## Bound input and observed plan

The April 2025 chronology input is the explicit canonical manifest below. Never
replace either path with a glob or derive the expected digest from the file at
execution time.

```text
manifest: milb/snapshots/milb-2025-2025-4e934fbfbaba9e63/manifest.json
manifest SHA256: 235a866a2803764caa56aec72ac820cb9b5d96265fdf1089ab84f62e98b2547f
```

The accepted nine-feed chronology index can be supplied as an explicit parent,
so those successes are validated by the production consumer and are not
requested again:

```text
parent: training/chronology/sources/04cee5cf97e932abd5ed9f39640ee0b985fcf48e6b45ecd1a20ce452a66edc88.json
parent SHA256: 04cee5cf97e932abd5ed9f39640ee0b985fcf48e6b45ecd1a20ce452a66edc88
```

A read-only plan made before the review corrections against those exact inputs reported 1,410 canonical
games: 1,405 on-field performance games, five explicit no-performance
exclusions, nine already validated feeds, and 1,396 unresolved performance
games. The plan made no persistent write and no network request. These numbers
describe this pinned April snapshot only; every operational invocation
re-authenticates and recounts the inputs.

The selection policy includes every supported canonical on-field performance
game in `(official_date, game_pk)` order. Nonregular game types are included and
identified in the plan and receipt. A canonical no-play row is excluded with an
explicit reason only when its result flags agree and it contains no canonical
player observations (including zero-stat rows) or nonzero team performance.
Contradictions are `contradictory_no_play_performance_or_result` gaps. Partial
games and administrative forfeits remain unsupported result gaps. Any other performance/result shape is an unsupported gap; it
is not treated as evidence of completeness.

## Exact commands

Run all commands from the repository root. `--limit` is mandatory and caps the
number of unresolved games selected in that invocation.

Set the immutable bindings once:

```bash
set -eu
T18_PLATFORM_ROOT=var/mlb-platform
T18_COMPLETION_MANIFEST=milb/snapshots/milb-2025-2025-4e934fbfbaba9e63/manifest.json
T18_COMPLETION_MANIFEST_SHA=235a866a2803764caa56aec72ac820cb9b5d96265fdf1089ab84f62e98b2547f
T18_COMPLETION_PARENT=training/chronology/sources/04cee5cf97e932abd5ed9f39640ee0b985fcf48e6b45ecd1a20ce452a66edc88.json
T18_COMPLETION_PARENT_SHA=04cee5cf97e932abd5ed9f39640ee0b985fcf48e6b45ecd1a20ce452a66edc88
T18_COMPLETION_LIMIT=25
```

Read-only plan:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/acquire_milb_completion_history.py \
  --root "$T18_PLATFORM_ROOT" \
  --snapshot-manifest "$T18_COMPLETION_MANIFEST" \
  --snapshot-sha256 "$T18_COMPLETION_MANIFEST_SHA" \
  --parent-source-index "$T18_COMPLETION_PARENT" \
  --parent-source-sha256 "$T18_COMPLETION_PARENT_SHA" \
  --limit "$T18_COMPLETION_LIMIT"
```

Bounded network run, only after the parent orchestrator has stopped or completed
the other source worker and accepted this task:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/acquire_milb_completion_history.py \
  --root "$T18_PLATFORM_ROOT" \
  --snapshot-manifest "$T18_COMPLETION_MANIFEST" \
  --snapshot-sha256 "$T18_COMPLETION_MANIFEST_SHA" \
  --parent-source-index "$T18_COMPLETION_PARENT" \
  --parent-source-sha256 "$T18_COMPLETION_PARENT_SHA" \
  --limit "$T18_COMPLETION_LIMIT" \
  --run | tee /private/tmp/t18_completion_history_run.jsonl
```

Offline replay uses one explicitly identified immutable raw metadata sidecar per
game selected by the plan. It never searches a cache and it rejects extra,
missing, or wrong-game bindings. For a one-game plan whose selected game is
`779882`, the exact command form is:

```bash
T18_CACHE_779882=raw/mlb_statsapi/YYYY/MM/DD/PP/PAYLOAD_SHA256.SNAPSHOT_ID.json
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/acquire_milb_completion_history.py \
  --root "$T18_PLATFORM_ROOT" \
  --snapshot-manifest "$T18_COMPLETION_MANIFEST" \
  --snapshot-sha256 "$T18_COMPLETION_MANIFEST_SHA" \
  --parent-source-index "$T18_COMPLETION_PARENT" \
  --parent-source-sha256 "$T18_COMPLETION_PARENT_SHA" \
  --limit 1 \
  --offline \
  --cache-metadata "779882=$T18_CACHE_779882"
```

Replace the sidecar value only with a known immutable metadata path already
bound to that exact admitted feed URL. For a larger limit, repeat
`--cache-metadata GAME_PK=PATH` exactly once for every selected game shown by
the immediately preceding plan. A missing, malformed, corrupt, or unreadable
sidecar is rejected as `offline_cache_authentication_failed` before an attempt
or checkpoint is published. The error identifies the selected game, supplied
cache binding, retryability, and preserved prior checkpoint path and SHA256.
Correct the explicit binding and repeat the same offline command with that
checkpoint (or without resume arguments when no checkpoint existed). Do not
invent an artifact-free attempt or advance the ordinal. By contrast, a sidecar
that authenticates successfully but contains a response that fails feed
validation is preserved as an authenticated retryable gap.

Every completed attempt prints its content-addressed attempt and checkpoint
bindings before the collector advances. The following ordinary resume command
applies when the last acquired response has a completed attempt/checkpoint and
does not need raw recovery. If interruption left an acquired response without a
checkpoint, or a `cancelled_after_raw_acquisition` gap, use the recovery commands
below first. Otherwise a plain network resume can request that unresolved game
again. Take the last complete checkpoint object printed in the JSON-lines log:

```bash
jq -s '[.[] | select(.checkpoint != null)] | last | .checkpoint' \
  /private/tmp/t18_completion_history_run.jsonl
```

Set the two returned values without recomputing them, then resume with the same
manifest and original parent:

```bash
T18_COMPLETION_CHECKPOINT=training/chronology/completion-history/checkpoints/CHECKPOINT_SHA256.json
T18_COMPLETION_CHECKPOINT_SHA=CHECKPOINT_SHA256
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/acquire_milb_completion_history.py \
  --root "$T18_PLATFORM_ROOT" \
  --snapshot-manifest "$T18_COMPLETION_MANIFEST" \
  --snapshot-sha256 "$T18_COMPLETION_MANIFEST_SHA" \
  --parent-source-index "$T18_COMPLETION_PARENT" \
  --parent-source-sha256 "$T18_COMPLETION_PARENT_SHA" \
  --resume-checkpoint "$T18_COMPLETION_CHECKPOINT" \
  --resume-sha256 "$T18_COMPLETION_CHECKPOINT_SHA" \
  --limit "$T18_COMPLETION_LIMIT" \
  --run | tee /private/tmp/t18_completion_history_resume.jsonl
```

An offline resume uses the same resume arguments, replaces `--run` with
`--offline`, and supplies exact cache bindings for the newly selected unresolved
games. A validated success in the checkpoint is replayed through the production
chronology consumer and is never selected for another request. Failed attempts
remain in the checkpoint chain and receipt, but remain retryable; a past failure
does not claim that the source is permanently unavailable.

### Recover an interrupted acquisition before requesting more games

Before calling the existing raw store, the collector durably writes a
content-addressed acquisition record containing the exact response bytes,
retrieval/revision metadata, selected game, source/endpoint/URL, original
checkpoint/ordinal, manifest, parent, and archived code/policy bindings. It
flushes a `validation_state=pending` event with the acquisition path and SHA256
before raw persistence. This covers interruption inside raw storage, immediately
after fetch, during validation, or before checkpoint publication. It also allows
the original raw sidecar to be completed from the exact captured bytes without
fetching. The acquisition record is not a validated source or completion claim.

Keep the complete JSON-lines log. Select the interrupted game's pending event,
and the last completed checkpoint, if any. For the most recent acquisition in
the original run log these commands copy the emitted pins; they never recompute
an expected hash from a local artifact:

```bash
T18_RECOVERY_LOG=/private/tmp/t18_completion_history_run.jsonl
T18_COMPLETION_ACQUISITION=$(jq -rs '[.[] | select(.validation_state == "pending")] | last | .recovery_acquisition.path' "$T18_RECOVERY_LOG")
T18_COMPLETION_ACQUISITION_SHA=$(jq -rs '[.[] | select(.validation_state == "pending")] | last | .recovery_acquisition.sha256' "$T18_RECOVERY_LOG")
T18_COMPLETION_CHECKPOINT=$(jq -rs '(([.[] | select(.checkpoint != null)] | last | .checkpoint) // ([.[] | select(.validation_state == "pending")] | last | .previous_checkpoint)) | .path // empty' "$T18_RECOVERY_LOG")
T18_COMPLETION_CHECKPOINT_SHA=$(jq -rs '(([.[] | select(.checkpoint != null)] | last | .checkpoint) // ([.[] | select(.validation_state == "pending")] | last | .previous_checkpoint)) | .sha256 // empty' "$T18_RECOVERY_LOG")
T18_RESUME_ARGS=()
if [ -n "$T18_COMPLETION_CHECKPOINT" ]; then
  T18_RESUME_ARGS=(--resume-checkpoint "$T18_COMPLETION_CHECKPOINT" --resume-sha256 "$T18_COMPLETION_CHECKPOINT_SHA")
fi
```

When the interrupted invocation was itself a resume and printed no newer
checkpoint, these commands retain the supplied checkpoint from the pending
event's `previous_checkpoint` binding.
When a cancellation checkpoint exists, use it so the failed attempt remains in
the history. If the acquisition already has a validated-success checkpoint, use
ordinary resume; recovery of an already validated game rejects.

The validated-source transition has one durable boundary. Candidate sources,
their strict source index, and the production-consumer result are prepared as a
separate state; the prior validated state is not mutated. Before either the
attempt or checkpoint is written, the collector preflights the complete
success-or-gap transition against the prior state, actual raw artifact, strict
source index, archived code/policy bindings, and production chronology result.
For a success, that preflight reconstructs the complete per-attempt validation
record from the exact artifact-bound feed and the public production chronology
over the candidate source index. It does not trust timestamps, chronology
digest, resolution/clock state, consumer name, or legacy-compatibility metadata
supplied in the proposed attempt. Missing, extra, malformed, or unequal fields
reject before the attempt or checkpoint is durable. A gap must carry
`validation=null` and cannot claim success metadata.
A cancellation during validation or candidate-index publication may therefore
publish only a gap checkpoint whose source state is byte-for-byte equivalent to
its predecessor. A cancellation before or during attempt/checkpoint publication
propagates without converting the prepared success into a gap. The acquisition
pin and last checkpoint event in the JSON-lines log remain the recovery inputs;
an immutable candidate index, attempt, or checkpoint that was written but whose
event was not emitted is never discovered or selected implicitly. Any checkpoint
file that did reach immutable storage was preflighted and is independently
replayable. Once a validated-success checkpoint event was emitted, use that pin
for ordinary resume rather than recovery, so the successful game is not fetched
or counted again.

Read-only recovery plan (Bash or Zsh):

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/acquire_milb_completion_history.py \
  --root "$T18_PLATFORM_ROOT" \
  --snapshot-manifest "$T18_COMPLETION_MANIFEST" \
  --snapshot-sha256 "$T18_COMPLETION_MANIFEST_SHA" \
  --parent-source-index "$T18_COMPLETION_PARENT" \
  --parent-source-sha256 "$T18_COMPLETION_PARENT_SHA" \
  "${T18_RESUME_ARGS[@]}" \
  --recover-acquisition "$T18_COMPLETION_ACQUISITION" \
  --recover-sha256 "$T18_COMPLETION_ACQUISITION_SHA" \
  --limit 1
```

Perform just that recovery with no network or cache search:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/acquire_milb_completion_history.py \
  --root "$T18_PLATFORM_ROOT" \
  --snapshot-manifest "$T18_COMPLETION_MANIFEST" \
  --snapshot-sha256 "$T18_COMPLETION_MANIFEST_SHA" \
  --parent-source-index "$T18_COMPLETION_PARENT" \
  --parent-source-sha256 "$T18_COMPLETION_PARENT_SHA" \
  "${T18_RESUME_ARGS[@]}" \
  --recover-acquisition "$T18_COMPLETION_ACQUISITION" \
  --recover-sha256 "$T18_COMPLETION_ACQUISITION_SHA" \
  --limit 1 --offline | tee /private/tmp/t18_completion_history_recovery.jsonl
```

Then use the new checkpoint's emitted pin for ordinary resume. One explicitly
pinned acquisition is recovered per invocation, ahead of other unresolved games,
including earlier failures. This priority is part of the plan fingerprint and
reported `invocation_ordering`. For larger offline limits, supply exact cache
bindings for every other selected game. A recovery combined with `--run` still
uses zero fetch calls for the recovered game, then requests only the other
selected games. Recovery authenticates the original context and uses both the
normal feed validation and the real production chronology consumer.

## Request and gap accounting

`--limit N` caps distinct unresolved game fetch operations selected for the
invocation. In `--run` mode each selected game causes at most one call to
`PolicyTransport.fetch`; the admitted source policy can perform its already
bounded per-game retries. The collector does not raise the policy throttle,
retry count, elapsed-time bound, or response-size limit. In `--offline` mode the
network-game count is zero. The recovered game consumes one selected-game slot
and no transport fetch or network request; `recovered_raw_responses` counts it
separately from `offline_cache_replays` and `new_network_game_requests`.

The plan reports these disjoint or intentionally overlapping views:

- `already_validated`: parent/checkpoint successes, excluded from selection;
- `unresolved`: all supported performance games still lacking a validated feed;
- `selected`: at most `N` unresolved games, with an explicit recovery first;
- `remaining`: unresolved games not selected because of the invocation cap;
- `excluded_no_performance`: canonical no-play rows with explicit reasons; and
- `gaps`: unsupported canonical performance/result types that cannot be called
  complete.

`recovery_pending_game_count` is separate from the existing counts object. A
read-only recovery plan still reports the captured game as unresolved and never
counts raw acquisition alone as already validated.

The versioned receipt records the request cap, selected count, network-game or
offline-cache count, total validated successes, unresolved count after the run,
no-performance exclusions, unsupported gaps, and every failed attempt. A failed
selected game remains in the unresolved count. Prior failures later repaired by
a validated success remain in `failed_attempt_history` with
`current_state=resolved_by_later_validated_success`. Rejected unauthenticated
offline input creates no receipt, does not increment the attempt ordinal or
`offline_cache_replays`, and does not change the prior checkpoint's validated or
unresolved accounting. Its typed exception is the failure record for that
invocation; retry only after correcting the explicit sidecar binding.

Response failures are kept distinct: empty/missing, corrupt JSON/shape,
nonterminal, missing play history, incomplete or untimed play history,
mismatching identity/counts, invalid completion timing, HTTP error, and other
source unavailability. Raw bytes from an HTTP success are stored by
`ImmutableRawStore` before validation. A validation failure references that raw
artifact rather than discarding it.

## Immutable output contracts

Successful sources are published in the existing strict
`milb_feature_chronology_sources_v1` shape under
`training/chronology/sources/<sha256>.json`. The only top-level fields are:

```text
schema_version, provenance, source_vintage, training_ready,
source_policy, acquisition_code, sources
```

`sources` contains only feeds accepted through the production reconciliation
and public `resolve_milb_feature_chronology` consumer. The index remains
`training_ready=false`.

Additional acquisition state is separate:

```text
training/chronology/completion-history/attempts/<sha256>.json
  schema: milb_completion_history_attempt_v2

training/chronology/completion-history/acquisitions/<sha256>.json
  schema: milb_completion_history_acquisition_v1

training/chronology/completion-history/checkpoints/<sha256>.json
  schema: milb_completion_history_checkpoint_v1

training/chronology/completion-history/receipts/<sha256>.json
  schema: milb_completion_history_receipt_v1
```

Each checkpoint binds one attempt, its predecessor, the canonical manifest,
original parent index, deterministic selection fingerprint, validated and
unresolved game IDs, current strict source index, production consumer result,
and archived implementation state. The receipt hash-binds the final strict
source index and checkpoint and carries selection, gap, provenance, and request
accounting. Same-name different-content writes fail as immutable collisions.
Checkpoint publication is preceded by transition preflight: a success must add
exactly its selected, artifact-bound source and match the real consumer result;
a gap must retain exactly the predecessor's validated sources, source index, and
consumer result. Thus cancellation cannot publish a gap that silently contains
part of a success transition.
Attempts now bind their acquisition record when applicable. Replay checks
source, endpoint, URL, mode, cache identity, attempt counts, raw artifact,
selected game, and successful source-entry equality. For every successful node,
replay reruns the public chronology consumer against that node's exact strict
source index, re-reconciles the selected raw feed, derives the seven supported
validation fields, and requires semantic equality with the stored mapping. This
includes the chronology result SHA256, resolution, eligibility and terminal-play
timestamps, nonmonotone-clock state, consumer identity, and per-game legacy
compatibility binding. Empty mappings, unsupported fields, false values, and
rehashed semantic changes are rejected in addition to ordinary hash tampering.
Validated games from an unchanged accepted checkpoint remain excluded from
selection and are not fetched again. The producer applies this same replay
authentication before publishing an attempt, and artifact-free offline attempts
reject even when an attacker recomputes both attempt and checkpoint content
addresses. Only a bounded network failure before any response artifact may use
the authenticated artifact-free network-gap shape.
The unaccepted v1 attempt format is not silently upgraded or treated as
equivalent evidence.

The collector archives and verifies its script, source policy, storage,
transport, normalizer, chronology resolver, and legacy compatibility code under
`training/chronology/source-code/`. A resume rejects a changed archive, current
code/policy hash, manifest, parent index, source index, attempt, checkpoint, or
raw sidecar. Current-schema snapshots use their exact authenticated game-backed
shape. Legacy schema is accepted only through the existing compatibility
authenticator for the three built-in manifest pins; no generic legacy profile is
created.

## Locking and limitations

Both `--run` and `--offline` acquire `t18_acquisition` and then `mlb_ingest`
writer locks before any archive write, raw write, or fetch. Lock acquisition is
immediate and locks are never stolen. A collision stops the invocation. The
default plan takes no writer lock because it performs no write or fetch.

Acquisition records duplicate response bytes as Base64 to provide an atomic
write-ahead record without changing shared storage or transport. They remain
bounded by the admitted per-response size cap. Preserve the externally captured
record pin: recovery intentionally does not scan for caches or infer a pin from
mutable files. A failure before a record is durably captured cannot prove a
response was preserved; an HTTP failure without a response artifact remains a
retryable request gap. Persistence errors stop transport retries after capture.
If fetch was interrupted before returning its transport result, the original
HTTP retry count is unknown; recovery records zero new fetches without
inventing that earlier count.
An abrupt process kill can leave existing writer locks; this collector does not
remove or steal them, so existing source-owner lock recovery is required before
another write invocation.

All completion feeds are retrospective retrievals. Their archived retrieval
times and provider revision tokens do not prove when the same historical data
first became public. Completion evidence does not fill missing period,
population, MLB, organization, level, or season coverage. It does not alter the
issue cutoff, frozen T17 data, existing snapshots, source policy, or production
consumer, and it does not authorize model training.

## Acceptance-correction verification

The required focused regressions and exact T01 gate were run from the repository
root after the final validation-metadata reconciliation correction:

```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_completion_history.py -k validation_metadata_reconciliation
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_completion_history.py -k cancellation_success_transition_resume
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_completion_history.py -k offline_cache_failure_resume
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_completion_history.py tests/ingest/test_milb_completion_probe.py tests/features/test_milb_replay_compatibility.py
```

Outcome: all four commands exited 0. The validation-metadata selector reported
`14 passed, 73 deselected in 6.85s`; the cancellation selector reported `6
passed, 81 deselected in 11.89s`; the offline-cache selector reported `2 passed,
85 deselected in 3.97s`; and the exact gate reported `136 passed in 46.89s`.
Existing collector assertions were preserved. The new required regression
injects empty, missing, extra, malformed, wrong timestamp/digest/resolution,
false clock-state, consumer, and compatibility metadata before publication and
again in attempts/checkpoints whose content addresses are recomputed. It proves
public resume rejects each forged chain, a gap cannot carry success validation,
and a valid unchanged chain resumes without fetching its prior success.

The retained cancellation regression
injects cancellation after candidate-index publication, immediately before the
success outcome, before attempt publication, after attempt publication, after
checkpoint publication, and after the checkpoint event. It proves every
persisted checkpoint replays, earlier validated sources survive, documented
acquisition recovery reuses the exact bytes without a transport call, an emitted
success uses ordinary resume, subsequent descendants replay, and no phantom
success or gap enters the selected chain.

The retained offline-cache cases cover missing and corrupt sidecars after a
prior validated success, unchanged attempt and checkpoint history on rejection,
retry from corrected authenticated bytes, replay of the generated checkpoint
and its descendant, production chronology consumption, and a rehashed
artifact-free offline-attempt attack. Earlier cases continue to cover
raw-storage, post-fetch, validation and pre-checkpoint interruption; exact byte
reuse without a transport fetch; missing-sidecar reconstruction through the
acquisition-recovery CLI; preserved earlier failures; semantic mutations with
recomputed attempt/checkpoint hashes; recovery-record pin/context attacks;
zero-stat no-play contradictions; both writer locks; and ordinary retries after
an HTTP failure. This evidence uses temporary fixtures and the existing optional
immutable legacy pins; no live acquisition, source-policy change, or T18
readiness claim was made.
