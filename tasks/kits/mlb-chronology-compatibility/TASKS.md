# Chronology compatibility support

## Phase 1 — Diagnose historical compatibility

### T01 — Diagnose immutable chronology replay failures

- id: T01
- title: Diagnose immutable chronology replay failures
- status: done
- model: strong
- depends: (none)
- independent: yes

**Brief.** Follow PLAN.md. Produce only the bounded diagnosis document. Run existing focused tests and inspect production consumers without editing them. No nested delegation or acquisition.

**Acceptance.** Document gives reproducible failures, precise causes, source-authentication-preserving correction options, proposed ownership and meaningful regression commands. No unsupported completion claims.

**Verify.**
```bash
test -s docs/evidence/t18_chronology_compatibility_diagnosis.md
```

### T02 — Authenticate legacy game schema replay

- id: T02
- title: Authenticate legacy game schema replay
- status: done
- model: strong
- depends: T01
- independent: no

**Brief.** Follow the T02 ownership and invariants in PLAN.md. Correct only the pinned legacy ordinary-final schema compatibility boundary in chronology and readiness consumers, add adversarial tests and a repair report. No acquisition or nested agents.

**Acceptance.** Six original failures pass without altering immutable evidence or weakening assertions. Both consumers share a strictly pinned authenticated compatibility rule and reject unsupported schemas and semantic changes. Current-schema replay and source/timing tamper checks remain strict.

**Verify.**
```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/features/test_milb_replay_compatibility.py tests/features/test_milb_feature_chronology.py tests/ingest/test_milb_completion_probe.py tests/audits/test_training_readiness.py tests/features/test_asof.py tests/ingest/test_milb_forfeit_outcome.py tests/features/test_milb_level_recovery_contract.py
```

### T03 — Correct the report's row-level scope

- id: T03
- title: Correct the report's row-level scope
- status: done
- model: cheap
- depends: T02
- independent: no

**Brief.** Follow T03 in PLAN.md. Make the single documentation correction identified by review. Own only the repair report; do not edit implementation or delegate.

**Acceptance.** The report accurately states that every row presented for compatibility projection must be ordinary-final, without implying the full snapshot contains only such games.

**Verify.**
```bash
test -s docs/evidence/t18_chronology_compatibility_repair.md
```

### T04 — Make compatibility attacks portable

- id: T04
- title: Make compatibility attacks portable
- status: done
- model: mid
- depends: T03
- independent: no

**Brief.** Follow T04 in PLAN.md. Add self-contained portable fixtures and attack tests using production validators, preserve real-data coverage, and accurately update the repair report. Only two owned files; no nested agents.

**Acceptance.** Portable attack suite runs with zero skips and no dependency on var. Real pinned-source tests remain intact and production source hashes remain unchanged.

**Verify.**
```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/features/test_milb_replay_compatibility.py -k portable
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/features/test_milb_replay_compatibility.py
```
