# Bounded completion-source probe tasks

All commands run from `/Users/michaelcave/Developer/reposV2/rangers-ai`. Read PLAN.md. This support kit never marks parent T18 done.

## Phase 1 — Prepare and independently review the bounded collector

### T01 — Prepare three-game historical completion probe

- id: T01
- title: Prepare three-game historical completion probe
- status: done
- model: mid
- depends: (none)
- independent: yes

**Model rationale.** Sol completed the difficult transport/gap corrections. The subsequent real response exposes a precisely specified field-location error; route that bounded fix to Terra/medium and independently review with Sol. Preserve prior actual assignments and failed-run evidence; no Astra recovery.

**Brief.** Read this kit PLAN.md and implement only scripts/probe_milb_completion_history.py, tests/ingest/test_milb_completion_probe.py and docs/t18_completion_probe_handoff.md. Reuse scripts/acquire_milb_chronology_supplement.py, the existing policy transport/raw store and explicit chronology index format. Authenticate the exact three source snapshot selections in PLAN.md, derive the two historical game IDs deterministically, and print a dry-run plan showing game, season, sport, canonical manifest and raw source bindings. Provide an explicit --run path limited to three feed requests, an offline cache replay, both existing acquisition locks, immutable strict source index and separate provenance receipt. Tests remain offline and cover tampered canonical bindings, wrong season/sport or missing game, the request cap, no-network default/offline paths, rejected malformed source responses and immutable replay. Do not perform actual network acquisition, edit production modules/source policies, change T17, run model fitting, or touch another worker's files. Document exact commands and missing evidence. The orchestrator will separately serialize actual acquisition after independent review.

Current correction: read PLAN.md's Bounded live-response field correction. Fix the invented game.sportId assumption using the dated nested team evidence in the exact archived game275381 response. Preserve wrong-identity rejection and the accepted transport/gap/replay behavior. Run the real archived payload through the actual parser and consumer without changing its fields, add a portable actual-shape regression, and report the outcome and actual worker model. Implement directly on the selected Terra worker; no additional agents or network requests are needed.

**Acceptance.** Offline tests pass; the real-cache dry-run prints exactly three authenticated game selections without fetching or producing a training-ready claim. The default script is safe to inspect and does not change source state. No source-policy or production-code changes.

The first two independent reviews failed. Apply PLAN.md's explicit manifest pins, incomplete-feed gaps, unavailable-fetch receipt handling and real consumer tests. Preserve both reviews and actual Terra attempts in the records; the current correction is Sol, with no Astra recovery invoked.

**Verify.**
```bash
set -eu
.venv/bin/python -m pytest tests/ingest/test_milb_completion_probe.py -q
.venv/bin/python scripts/probe_milb_completion_history.py
```
