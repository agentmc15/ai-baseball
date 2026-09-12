# Independent recovery regression gate

## Phase 1 — Encode independently reproduced failures

### T01 — Add production regression assertions for level integration

- id: T01
- title: Add production regression assertions for level integration
- status: done
- model: strong
- depends: (none)
- independent: yes

**Brief.** Follow PLAN.md. Own only the new regression file and evidence report.
Independently translate the actual reviewer findings into production consumer
tests. Run them and report initial failures; do not fix implementation or mask
failures. Completion is test-gate creation, not a passing application.

**Acceptance.** Tests collect, exercise the named real production boundaries,
and record reproducible initial outcomes without modifying implementation.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/features/test_milb_level_recovery_contract.py --collect-only -q
```
