# Phase 1 foundation audit

Audit ID: `phase01-foundation-2026-09-05`  
Role: Independent red team  
Verdict: **pass for the Phase 1 foundation scope**

## Scope and result

T01–T04 were reviewed against D1–D3 and C1–C4 using the frozen T03 fixtures.
All 94 prerequisite tests passed. The package graph and local entry points satisfy D1;
immutable source history, root containment, read-only snapshots, writer exclusion and
atomic last-good publication satisfy the Phase 1 portion of D2; the CLI foundation and
no-ingestion-on-read boundary satisfy the Phase 1 portion of D3. Identity/grain, point-in-
time eligibility, integer-outs/unit rules, and missingness/coverage distinctions are
represented and exercised for C1–C4.

The audit initially found four evidence-boundary defects: member files behind hash-list
summaries were not checked, execution failures were ignored, top-level provenance could
contradict artifact provenance, and Python's boolean/numeric equality plus an ambiguous
zero-count rule could produce false acceptance. The repaired regression attacks cover
each defect. They also retain the earlier late-revision, future-effective poison, symlink
traversal, publication-tampering and offline checks. All four findings are resolved and
no hard finding remains open.

## Reproduction

```bash
.venv/bin/python -m pytest tests/audits/test_phase01.py tests/audits/test_evidence_verifier.py -q
.venv/bin/python -m baseball_app evidence check --gate foundation --root var/mlb-platform --offline
```

The second command loads the typed manifest from `config/evidence_gates/foundation.json`,
recomputes every referenced SHA-256, follows declared nested hash manifests to all 122
legacy files, five frozen fixture payloads and 17 core artifacts, validates structured
execution results, and recomputes every required metric/count before emitting its verdict.
The report's `declared_verdict` is informational and cannot make the gate pass.

## Limits

This is synthetic, offline contract evidence. It does not claim real historical coverage,
an empirically validated model, or completion of the later FastAPI/Streamlit analyst UI.
