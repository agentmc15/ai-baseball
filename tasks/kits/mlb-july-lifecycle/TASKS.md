# July lifecycle support tasks

All commands run from `/Users/michaelcave/Developer/reposV2/rangers-ai`. Read this kit PLAN.md. Parent T18 remains in progress regardless of this support-kit result.

## Phase 1 — Diagnose and repair the July source conflict

### T01 — Resolve game 807472 from authenticated lifecycle evidence

- id: T01
- title: Resolve game 807472 from authenticated lifecycle evidence
- status: done
- model: cheap
- depends: (none)
- independent: yes

**Model rationale.** Complex integration was completed under Sol with nested Terra implementation and separate Sol checks. The remaining exact GUID-presence guard and tests are mechanical: route directly to Luna/low, then Sol review. Preserve actual prior model records.

**Brief.** Follow PLAN.md's bounded ownership and preserved evidence. Reproduce July game807472 failure from the five exact cached July2025 schedule references; authenticate raw scope/hash. Determine whether the source shows a valid lifecycle not represented by the current resolver or a genuinely unresolved conflict. Implement the smallest source-backed correction only if evidence warrants it. Add regression and adversarial graph/identity controls to the existing lifecycle tests and an additive report containing exact raw bindings, prior/current source hashes, actual before/after behavior, commands and remaining source gaps. Never choose a branch by sort order, silently drop variants, mark pending as final, weaken producer fingerprints or edit unrelated modules. No network calls or restart of the historical collector. If source evidence is insufficient, report that concrete blocker with the missing link instead of manufacturing a passing repair.

Follow-up: read PLAN.md's final-state alias integration question and the preserved v1 blocked report. Investigate the fact that both variants have official date July19. Resolve only a rigorously equivalent final-state alias with all raw timing retained, or report the remaining conflict. Write the follow-up report as v2; do not overwrite v1. Record any actual nested worker model separately from this task's planned strong pin.

Current correction supersedes further broad investigation: implement PLAN.md's Final bounded review correction directly on the selected Luna worker, without additional agents. Add only the nonempty-string GUID guard to the alias branch and missing/empty/invalid GUID regressions, preserve the current successful real807472 behavior, and write additive v3 evidence with actual commands/results/hashes. Do not overwrite v1/v2 or change unrelated code. No source acquisition, model fitting or Astra recovery.

**Acceptance.** Existing source regressions and adversarial cases pass and the actual source lifecycle is rigorously resolved. If source evidence remains insufficient, this task remains blocked. The additive report must contain `resolution_status` equal to `resolved` only when actual replay proves it. Any correction is independently reviewable and leaves old raw/canonical/evidence artifacts intact. No July completeness or training-readiness claim.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/ingest/test_milb_lifecycle_repair.py tests/ingest/test_milb_pilot_repairs.py tests/ingest/test_milb_pending_acquisition.py -q
.venv/bin/python -c 'import json; from pathlib import Path; r=json.loads(Path("docs/evidence/t18_milb_july_lifecycle_repair.v4.json").read_text()); assert r["resolution_status"] == "resolved"'
```

Latest instruction: PLAN.md Evidence-only final correction supersedes the completed guard implementation. Produce additive v4 only; preserve all previous evidence.
