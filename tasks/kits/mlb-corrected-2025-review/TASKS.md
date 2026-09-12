# Corrected annual acquisition

## Phase 1 — Verify corrected 2025 evidence

### T01 — Rebuild corrected 2025 annual history

- id: T01
- title: Rebuild corrected 2025 annual history
- status: done
- model: strong
- depends: (none)
- independent: yes

**Brief.** Historical record of the completed operational collector, not a new implementation assignment. Independently review immutable2025 evidence under PLAN.md. Make no changes and do not delegate or acquire sources.

**Acceptance.** Report verified annual evidence integrity, level/coverage semantics, lifecycle resolution and limitations. No T18 readiness claim.

**Verify.**
```bash
test -f var/mlb-platform/milb/snapshots/milb-2025-2025-7739fa586423c8a2/manifest.json
```

## Phase 2 — Verify no-play-corrected annual data

### T02 — Audit rebuilt 2025 annual data

- id: T02
- title: Audit rebuilt 2025 annual data
- status: done
- model: strong
- depends: (none)
- independent: yes

**Brief.** Follow Phase2 in PLAN.md; independently audit pinned newannualdata, ownonly newreport. Noimplementation/delegation/acquisition.

**Acceptance.** Truthful verification of pins, all-teamcoverage, lifecycle resolution, no-play cleanup and preserved playedtotals; noT18readinessclaim. Report concrete failures withoutrepair.

**Verify.**
```bash
set -eu
test -f var/mlb-platform/milb/snapshots/milb-2025-2025-bd9cb1795fc2cec1/manifest.json
test -s docs/evidence/t18_corrected_2025_no_play_review.md
```

### T03 — Package executed annual audit evidence

- id: T03
- title: Package executed annual audit evidence
- status: done
- model: cheap
- depends: T02
- independent: no

**Brief.** Follow T03 PLAN.md. Mechanically extract actual readonly audit programs and outputs from the exact correlated rollout, bind hashes, add runner and correct report wording. No invented audit logic or delegation.

**Acceptance.** Broad data claims link to retained rerunnable checks and actual output evidence; report respects separate final acceptance and attribution limits.

**Verify.**
```bash
set -eu
test -s docs/evidence/t18_corrected_2025_no_play_audit/manifest.json
test -s docs/evidence/t18_corrected_2025_no_play_audit/run_audit.py
test -s docs/evidence/t18_corrected_2025_no_play_review.md
```

### T04 — Reproduce retained annual audit independently

- id: T04
- title: Reproduce retained annual audit independently
- status: done
- model: strong
- depends: T03
- independent: no

**Brief.** Follow T04 PLAN.md; own only new reproduction report, run retained checks and confirm substantive results. No repairs or delegation.

**Acceptance.** All claimed data invariants reproduce with literal pins and retained evidence, honest limits and no final-acceptance claim.

**Verify.**
```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python docs/evidence/t18_corrected_2025_no_play_audit/run_audit.py
test -s docs/evidence/t18_corrected_2025_no_play_reproduction.md
```

### T05 — Supplement missing audit checks

- id: T05
- title: Supplement missing audit checks
- status: done
- model: mid
- depends: T04
- independent: no

**Brief.** Follow T05 PLAN.md. Own supplementary program/manifest and review report only; preserve original evidence.

**Acceptance.** Failed input artifacts/archive pins authenticate and all monthly no-play numeric performance fields are checked with reproducible results; no historical verification claim rewritten.

**Verify.**
```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python docs/evidence/t18_corrected_2025_no_play_audit/verify_supplement.py
test -s docs/evidence/t18_corrected_2025_no_play_audit/supplemental_manifest.json
```

### T06 — Verify supplemental audit independently

- id: T06
- title: Verify supplemental audit independently
- status: done
- model: strong
- depends: T05
- independent: no

**Brief.** Follow T06 PLAN.md; independent verification owns only new report, no repairs or delegation.

**Acceptance.** Both concrete T04 gaps close with authenticated inputs and substantive numeric checks; original evidence remains intact.

**Verify.**
```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python docs/evidence/t18_corrected_2025_no_play_audit/verify_supplement.py
test -s docs/evidence/t18_corrected_2025_no_play_supplement_verification.md
```
