# No-play source repair

## Phase 1 — Correct no-play performance normalization

### T01 — Exclude no-play player shells from performance

- id: T01
- title: Exclude no-play player shells from performance
- status: done
- model: mid
- depends: (none)
- independent: yes

**Brief.** Follow the final root teams correction in PLAN.md. Own source/tests/report only; close the demonstrated root-container coercion gap and add required root_teams_containers regressions. Preserve all prior assertions. No acquisition or delegation.

**Acceptance.** Cancelled/postponed shells create no player performance or game-participation claims and cannot poison annual completeness. Actual played/partial/forfeit results and no-play schedule/team evidence remain correct. Old data preserved and replay requirement explicit.

**Verify.**
```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_no_play_shells.py -k root_teams_containers
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_no_play_shells.py -k malformed_containers
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_no_play_shells.py -k all_game_stat_conflicts
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_no_play_shells.py tests/ingest/test_milb_forfeit_outcome.py tests/ingest/test_milb_lifecycle_repair.py tests/ingest/test_milb_canonical_levels.py tests/features/test_milb_annual_assembly.py tests/features/test_milb_level_recovery_contract.py tests/features/test_milb_ordinary_completion.py
```

### T02 — Verify producer and collector integration independently

- id: T02
- title: Verify producer and collector integration independently
- status: done
- model: strong
- depends: T01
- independent: no

**Brief.** Act as independent verification worker under T02 in PLAN.md. Own only the new integration report. Run exact checks and inspect the corrected paths; no source edits or delegation. Do not dispatch until external collector correction is complete.

**Acceptance.** Final source/collector tests pass with truthful counts and immutable-source preservation. Report distinguishes actual verification, unresolved failures and untested live acquisition. No repairs by verifier.

**Verify.**
```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_no_play_shells.py tests/ingest/test_milb_completion_history.py tests/ingest/test_milb_completion_probe.py tests/ingest/test_milb_forfeit_outcome.py tests/ingest/test_milb_lifecycle_repair.py tests/ingest/test_milb_canonical_levels.py tests/features/test_milb_annual_assembly.py tests/features/test_milb_level_recovery_contract.py tests/features/test_milb_ordinary_completion.py tests/features/test_milb_replay_compatibility.py tests/audits/test_training_readiness.py
test -s docs/evidence/t18_no_play_collector_integration.md
```

## Phase 2 — Admit authenticated historical WHIP placeholder

### T03 — Support historical no-stat team WHIP marker

- id: T03
- title: Support historical no-stat team WHIP marker
- status: done
- model: cheap
- depends: T02
- independent: no

**Brief.** Follow Main T03 mechanical-promotion PLAN.md. Copy exact completed Terra files after pin/conflict checks, then run main gate. No new implementation or delegation.

**Acceptance.** Real752417 no-playrateplaceholder handled withoutweakeningcounter/containervalidation; oldtestsunchanged, replaylimitationexplicit.

**Verify.**
```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_no_play_rate_placeholder.py tests/ingest/test_milb_no_play_shells.py tests/ingest/test_milb_forfeit_outcome.py tests/ingest/test_milb_lifecycle_repair.py tests/ingest/test_milb_canonical_levels.py tests/features/test_milb_annual_assembly.py tests/features/test_milb_level_recovery_contract.py tests/features/test_milb_ordinary_completion.py
```

### T04 — Verify promoted source and collector integration

- id: T04
- title: Verify promoted source and collector integration
- status: done
- model: strong
- depends: T03
- independent: no

**Brief.** Follow T04 PLAN.md. Independent verification owns only its new report; no implementation, acquisition or delegation.

**Acceptance.** Main-repository regressions and integrated collector tests pass with current hashes, immutable input preservation and explicit historical-data limitations.

**Verify.**
```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/ingest/test_milb_no_play_rate_placeholder.py tests/ingest/test_milb_no_play_shells.py tests/ingest/test_milb_completion_history.py tests/ingest/test_milb_completion_probe.py tests/ingest/test_milb_forfeit_outcome.py tests/ingest/test_milb_lifecycle_repair.py tests/ingest/test_milb_canonical_levels.py tests/features/test_milb_annual_assembly.py tests/features/test_milb_level_recovery_contract.py tests/features/test_milb_ordinary_completion.py tests/features/test_milb_replay_compatibility.py tests/audits/test_training_readiness.py
test -s docs/evidence/t18_no_play_rate_placeholder_verification.md
```
