# T18 ordinary-game completion admission repair

Date: 2026-09-07  
Kit task: `mlb-chronology-backfill` / `T00`

## Outcome

The public `resolve_milb_feature_chronology` path now admits an explicitly
hash-bound, complete StatsAPI live feed for an ordinary final performance game.
It reconciles that feed through the same `_reconcile_feed` path used for a
resumed game and derives either:

- `actual_completion_instant` when the complete ordered play clocks are
  monotone and the terminal play owns the latest clock; or
- `source_supported_conservative_boundary` at the latest authenticated play
  end when the complete play history contains a clock anomaly.

For ordinary games, the known schedule `gameDate` is the completion lower
bound. For resumed games, the explicit resumption time remains the lower bound.
Both the derived completion and the terminal-play end must meet that lower
bound. The existing feed-artifact retrieval time remains the upper bound. The
complete terminal `currentPlay` must identify the final ordered `allPlays`
record and report the same end timestamp; a disagreement between those two
representations is rejected rather than treated as a clock anomaly.

## Retained rejection boundaries

The change does not bypass or replace any source reconciliation. The public
resolver still authenticates and rejects discrepancies in:

- source-index content hash, schema, provenance, source vintage and
  `training_ready: false` declaration;
- pinned source-policy and acquisition-code bytes;
- immutable raw sidecar identity, payload hash and byte content;
- exact live-feed request kind, integer game/season scope, StatsAPI provider and
  game-specific URL;
- feed game and season identity;
- canonical schedule game, season, type, official date, teams, terminal state
  and raw identity;
- feed terminal state, official/raw date, canonical teams, normalized game,
  team and player counts, and legacy replay projection where applicable;
- nonempty, contiguous, ordered, complete and timed play history plus a
  matching complete current terminal play with the same end timestamp;
- completion before the known schedule/resumption lower bound or after the
  authenticated feed retrieval, including a terminal `currentPlay` after
  retrieval; and
- supplied feeds unused by any canonical game.

No-play games still reject final-play completion feeds. No-feed ordinary games
retain the source-date-convention interval, and no-feed resumed games retain an
unresolved completion interval. The resolver does not infer resumption or
rewrite an official date.

## Compatibility effect

The public function signature, chronology schema, boundary resolution values,
source-index schema and dataset/reload interfaces are unchanged. Existing
resumed-feed semantics and schedule-only semantics are unchanged. The resolver
source digest changes with the implementation and continues to be recorded in
chronology contract bindings; the normalizer and replay-compatibility bindings
remain intact.

No source-policy pin, acquisition program, existing test assertion, frozen T17
contract, snapshot, raw artifact or historical evidence was edited. The work
made no network request, persistent `var` write, collection run or model-training
claim.

## Portable proof

`tests/features/test_milb_ordinary_completion.py` constructs only temporary,
immutable-store-backed fixtures and consumes them through the real public
resolver and source-index loader. Its cases cover ordinary before/at-cutoff
admission, conservative nonmonotone timing, wrong scope/game/date/team/count,
malformed and incomplete play evidence, schedule/retrieval timing violations,
terminal `currentPlay` timestamps after retrieval or divergent from their
same-index `allPlays` record, unused sources, hash/raw/policy pin attacks,
unchanged no-feed behavior, and unchanged resumed-feed timing. The genuine
nonmonotone control remains accepted because its two terminal-play
representations agree while an earlier play owns the maximum clock.

The task verification command was run from the repository root exactly as
specified:

```bash
set -eu
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider -q tests/features/test_milb_ordinary_completion.py tests/features/test_milb_feature_chronology.py tests/ingest/test_milb_completion_probe.py tests/features/test_milb_replay_compatibility.py tests/audits/test_training_readiness.py
```

Result: `103 passed in 43.32s`; exit `0`.

## Limitation

This repair admits correctly bound completion evidence; it does not acquire
that evidence, prove universal historical availability, close remaining
population/period/MLB gaps, or establish T18 training readiness. Retrospective
retrieval remains labeled as such. Operational collection and independent
acceptance remain separate work.
