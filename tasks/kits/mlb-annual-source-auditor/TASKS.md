# Annual MiLB source auditor

## Phase 1 — Implement and verify reusable source audit

### T01 — Build deterministic read-only annual audit

- id: T01
- title: Build deterministic read-only annual audit
- status: pending
- model: strong
- depends: (none)
- independent: yes

**Brief.** Follow PLAN.md. Own only three new auditor/test/handoff files. No ingestion/data changes or delegation.

**Acceptance.** Explicitly pinned annual artifacts, raw provenance and annual semantic claims are independently checked with honest limits and meaningful corruption/semantic regression tests.

**Verify.**
```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/audits/test_milb_annual_history_audit.py
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/audit_milb_annual_history.py --help
test -s docs/t18_milb_annual_audit_handoff.md
```

### T02 — Independently verify annual audit

- id: T02
- title: Independently verify annual audit
- status: pending
- model: strong
- depends: T01
- independent: no

**Brief.** Follow T02 PLAN.md. Own only new independent report; no repairs or delegation.

**Acceptance.** Fixture tests and explicitly pinned accepted2025 run support all claims with current hashes, read-only behavior and retained reproducible results.

**Verify.**
```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/audits/test_milb_annual_history_audit.py
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/audit_milb_annual_history.py --root var/mlb-platform --annual-manifest training/annual/milb/2025/manifest.accepted-no-play.a9a071ed088bdc65.json --annual-sha256 a9a071ed088bdc65b9da7409d673da4cb6dd7f28ab76774bab3fe3c9f84264a1 --snapshot-sha256 fa098c069c28d9b3b26dad26997d98aead72aa288241efb9a4a040845b690161
test -s docs/evidence/t18_milb_annual_auditor_verification.md
```
