# MiLB incomplete-attempt reuse repair tasks

All commands run from `/Users/michaelcave/Developer/reposV2/rangers-ai`.

## Phase 1 — Make restart behavior fail closed

### T01 — Reject incomplete current attempts during reuse

- id: T01
- title: Reject incomplete current attempts during reuse
- status: done
- model: strong
- depends: (none)
- independent: yes

**Model rationale.** Restart correctness is a source-integrity boundary, so the
implementation and its independent verification are assigned to Sol.

**Brief.** Follow PLAN.md exactly. Apply the fresh-run admissible-outcome rule to
the reuse branch without weakening any existing manifest, scope, lifecycle, or
annual checks. Add focused tests proving incomplete current evidence is rerun
and accepted pending-lifecycle evidence remains reusable. Do not make network
calls, restart acquisition, edit source policies, mutate evidence/data, or work
on later T18 tasks. Do not use nested agents.

**Acceptance.** A verified `incomplete_requires_review` current record cannot be
returned as reused; execution reaches a fresh attempt. Verified `acquired` and
`acquired_pending_lifecycle` records retain existing reuse behavior. Failed,
invalid, or contradictory records remain fail closed. No unrelated files change.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/ingest/test_training_history_driver.py tests/ingest/test_milb_pending_acquisition.py -q
```

### T02 — Authenticate checkpoint identity before reuse

- id: T02
- title: Authenticate checkpoint identity before reuse
- status: done
- model: strong
- depends: T01
- independent: yes

**Model rationale.** This corrects a source-integrity finding and remains with
Sol for implementation and separate Sol verification.

**Brief.** Follow PLAN.md's independent-review correction. Preserve T01's
outcome allowlist. Before returning a current record, require its `lane` and
`batch` to equal the current invocation and its `snapshot_id` to equal the
verified manifest's snapshot id. Add focused regression tests proving each
contradiction forces a fresh attempt, while a fully matching acquired or
pending-lifecycle checkpoint remains reusable. Exercise real digest and command
scope checks where practical. No network, acquisition, source policy, data,
snapshot, frozen T17, or unrelated edits. Do not use nested agents.

**Acceptance.** No checkpoint with contradictory lane, batch, or snapshot
identity is returned as reused. Existing admissible outcomes and strict
manifest/scope/pending checks remain intact. All focused driver tests pass.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/ingest/test_training_history_driver.py tests/ingest/test_milb_pending_acquisition.py -q
```
