# Historical completion collector

## Phase 1 — Admit ordinary completion evidence

### T00 — Extend strict chronology to ordinary games

- id: T00
- title: Extend strict chronology to ordinary games
- status: done
- model: strong
- depends: (none)
- independent: yes

**Brief.** Follow the T00 prerequisite in PLAN.md. Extend the existing public chronology resolver to reconcile bound ordinary-game completion feeds with all source/timing checks retained. Own only the three T00 files; no acquisition or delegation.

**Acceptance.** Real public resolver accepts valid ordinary-game completion evidence and derives its strict boundary; malformed, unbound, wrong-game and timing evidence rejects. Schedule-only ordinary and resumed behavior remains unchanged; original source pins and frozen T17 are preserved.

**Verify.**
```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/features/test_milb_ordinary_completion.py tests/features/test_milb_feature_chronology.py tests/ingest/test_milb_completion_probe.py tests/features/test_milb_replay_compatibility.py tests/audits/test_training_readiness.py
```

## Phase 2 — Prepare bounded acquisition

### T01 — Build restartable completion-evidence collector

- id: T01
- title: Build restartable completion-evidence collector
- status: done
- model: strong
- depends: T00
- independent: no

**Brief.** Follow the final validation-metadata acceptance correction in PLAN.md. Own original collector/tests/handoff files, preserve all prior fixes, add required transition-resume regression. No acquisition, unrelated edits or delegation.

**Acceptance.** Portable tests prove authenticated planning, bounded acquisition, immutable restart, single-writer exclusion, honest gap reporting and actual production chronology consumption. Default plan is read-only. Existing source contracts and frozen data remain unchanged. Handoff is operationally concrete and makes no training-readiness claim.

**Verify.**
```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_completion_history.py -k validation_metadata_reconciliation
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_completion_history.py -k cancellation_success_transition_resume
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_completion_history.py -k offline_cache_failure_resume
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_completion_history.py tests/ingest/test_milb_completion_probe.py tests/features/test_milb_replay_compatibility.py
```

### T02 — Independently verify offline checkpoint correction

- id: T02
- title: Independently verify offline checkpoint correction
- status: done
- model: strong
- depends: T01
- independent: no

**Brief.** Follow T02 in PLAN.md. Own only the new verification report; no implementation or delegation.

**Acceptance.** Exact checks pass, checkpoint repair and preserved source contracts independently verified with honest limits and hashes.

**Verify.**
```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_completion_history.py -k validation_metadata_reconciliation
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_completion_history.py tests/ingest/test_milb_completion_probe.py tests/features/test_milb_replay_compatibility.py tests/ingest/test_milb_no_play_shells.py tests/features/test_milb_ordinary_completion.py
test -s docs/evidence/t18_completion_checkpoint_verification.md
```
