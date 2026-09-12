# MiLB administrative-forfeit outcome tasks

All commands run from `/Users/michaelcave/Developer/reposV2/rangers-ai`. Read PLAN.md and preserve all evidence/source fences.

## Phase 1 — Represent completed performance with an administrative forfeit

### T01 — Repair game 812068 without changing its official forfeit result

- id: T01
- title: Repair game 812068 without changing its official forfeit result
- status: done
- model: strong
- depends: (none)
- independent: yes

**Model rationale.** This is difficult source-to-canonical integration involving separate performance and official-result semantics, assigned directly to Sol with independent Sol review.

**Brief.** Follow PLAN.md exactly. Authenticate and replay the two cached source payloads for game 812068. Implement the smallest fail-closed representation that admits its complete, reconciled on-field performance while retaining the terminal administrative-forfeit status and never substituting an invented official score or winner. Require typed terminal Final evidence for the narrow forfeit case. Add positive real-cache regression plus adversarial non-final, missing-box, partial, incoherent, identity, ordinary-final, no-play, and lifecycle controls. Write the additive v1 evidence report with exact hashes and actual verification outcomes. No network, acquisition restart, model work, source-policy relaxation, old-artifact mutation, unrelated edits, or nested agents.

**Acceptance.** The exact cached game normalizes as completed on-field performance with administrative-forfeit provenance; all mandatory player/team statistics reconcile. Unsupported or incomplete forfeits reject or remain incomplete. Existing ordinary Final and no-play behavior is unchanged. The failed July snapshot remains immutable. Evidence does not call July or T18 ready.

**Verify.**
```bash
set -eu
.venv/bin/python -c 'import hashlib,json; from pathlib import Path; r=json.loads(Path("docs/evidence/t18_milb_forfeit_outcome.v4.json").read_text()); assert r["resolution_status"] == "resolved" and r["training_ready"] is False; root=Path("."); [(_ for _ in ()).throw(AssertionError(x["path"])) for x in r["verified_files"] if hashlib.sha256((root/x["path"]).read_bytes()).hexdigest()!=x["sha256"]]; lines=Path("tasks/kits/mlb-forfeit-outcome/TASKS.md").read_bytes().splitlines(keepends=True); hits=[i for i,x in enumerate(lines) if x.strip() in (b"- status: in-progress",b"- status: done")]; assert len(hits)==1; lines[hits[0]]=lines[hits[0]].replace(b"in-progress",b"done"); assert hashlib.sha256(b"".join(lines)).hexdigest()==r["task_guardrail"]["expected_completed_sha256"]'
```

Latest instruction: PLAN.md's final Sol evidence correction supersedes implementation work. Create v4 only. Preserve production code, tests, v1/v2/v3, and all source artifacts. Astra recovery is allowed only if this Sol verification fails.
