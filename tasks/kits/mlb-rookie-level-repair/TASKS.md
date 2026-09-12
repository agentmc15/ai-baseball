# Canonical minor-league level repair

## Phase 1 — Correct level and affiliation integration

### T01 — Preserve Complex and DSL levels in normalized results

- id: T01
- title: Preserve Complex and DSL levels in normalized results
- status: done
- model: strong
- depends: (none)
- independent: yes

**Brief.** Follow PLAN.md. Correct the canonical level override without losing
dated organization or legitimate level transitions. Own only the listed files.
Do not use nested agents, change existing immutable evidence, or start ingestion.

**Acceptance.** Real-backed Complex/DSL normalization retains distinct levels
across relevant result and population rows. Complete annual result aggregates
join canonical coverage dimensions. Ambiguous evidence fails closed; dated
affiliation and other level changes still work. Focused and existing regressions
pass, and the evidence report states old published snapshots require replay.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/ingest/test_milb_canonical_levels.py tests/ingest/test_milb_lifecycle_repair.py tests/features/test_milb_annual_assembly.py -q
.venv/bin/python -m pytest tests/features/test_milb_dated_coverage_integration.py -q
.venv/bin/python -m pytest tests/features/test_milb_level_recovery_contract.py -q
```

### T02 — Document and test the authenticated affiliation boundary

- id: T02
- title: Document and test the authenticated affiliation boundary
- status: done
- model: strong
- depends: T01
- independent: no

**Brief.** Follow the final acceptance scope section of PLAN.md. Own only its
three T02 files. Clarify that the current source authenticates full-season
affiliations and that dated transitions are lower-layer mechanics, with real
split-season identity support unresolved in T18. Add a negative test through
the existing authenticated production fixture showing unsupported date splits
are rejected. Preserve all current assertions and do not change implementation.

**Acceptance.** Evidence and documentation make no unsupported authenticated
transition claim. A production-source-authentication negative case rejects
invented dates; all independent gate cases remain green.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/features/test_milb_level_recovery_contract.py -q
```
