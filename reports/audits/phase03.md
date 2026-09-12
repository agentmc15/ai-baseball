# Phase 3 league-explorer audit

Verdict: **PASS** on the immutable real-data release `data-pilot-2026-09-05-86a856ec09ee`.

The fresh audit matched Texas and Chicago hits, at-bats, total bases and home runs across decoded archived boxscores, canonical player-game rows, the read service and API, including 56 per-player AVG/SLG exposure checks. It exercised all 30 organization filters and verified 43 analytical source members. The two cutoff probes remain diagnostic evidence and are excluded from analysis responses.

Reproduce from the repository root:

```bash
.venv/bin/python -m pytest tests/audits/test_phase03.py -q
.venv/bin/python -m baseball_app evidence check --gate explorer --root var/mlb-platform --require-real --offline
.venv/bin/python -m baseball_app legacy check --manifest docs/legacy_inventory.json
```

Limits: bounded retrospective MLB July 7–13, 2025; MiLB July 10, 2025; historical MLB July 8–14, 2019. Publication and evidence freeze on September 5, 2026 are separate timestamps. No forecasts are audited.
