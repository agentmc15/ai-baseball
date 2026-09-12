# MiLB self-referential lifecycle repair tasks

All commands run from `/Users/michaelcave/Developer/reposV2/rangers-ai`.

## Phase 1 — Resolve authenticated no-op lifecycle fields

### T01 — Coalesce terminal self-referential lifecycle aliases

- id: T01
- title: Coalesce terminal self-referential lifecycle aliases
- status: done
- model: strong
- depends: (none)
- independent: yes

**Model rationale.** This changes a source-integrity boundary and requires real
raw-source regression evidence, so implementation and independent verification
are assigned to Sol.

**Brief.** Follow PLAN.md exactly. Inspect the authenticated 2024 source rows
for game 774353. Implement the smallest fail-closed treatment of lifecycle
fields that point to their own row timestamp, allowing only an otherwise strict
and equivalent terminal final-state alias. Retain every source reference and
add real-source plus adversarial tests. Do not change acquisition records,
snapshots, source policy, annual output, or unrelated files. Do not use network
access or nested agents.

**Acceptance.** The authenticated 2024 rows for game 774353 resolve as one
timing-free, permutation-stable final-state alias backed by both sources.
Distinct-time reverse links, nonterminal states, inconsistent results,
identity conflicts, branches, cycles, malformed timestamps, and missing
successors remain hard failures. Focused and related ingest tests pass.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/ingest/test_milb_lifecycle_repair.py tests/ingest/test_milb_forfeit_outcome.py tests/features/test_milb_annual_assembly.py -q
```
