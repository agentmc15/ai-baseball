# MiLB self-referential lifecycle repair

This bounded support kit belongs to T18 of `mlb-analysis-platform`. Astra owns
planning, routing, coordination, integration decisions, and final acceptance.
Sol implements the source-integrity repair and a separate Sol review verifies
it. Astra does not perform implementation or routine verification. Astra
recovery is available only after a recorded Sol failure that cannot be
corrected at the worker tier.

The complete 2024 monthly MiLB acquisition is checkpointed, but its offline
annual replay failed with `schedule game 774353 lifecycle link is not
chronological`. Authenticated StatsAPI schedule rows for that game have the
same identity, official date, terminal Final result, and identical
`gameDate=2024-08-05T14:00:00Z`. The July source row contains a self-referential
`resumeDate` equal to its own `gameDate`; the August source row contains a
self-referential `resumedFrom` equal to its own `gameDate`. Their volatile
league-record and series-number fields differ, while the existing strict final
result projection agrees. The current resolver treats the two no-op fields as
a bidirectional resume link, then rejects the equal timestamps.

Implement the smallest fail-closed correction in
`src/milb_engine/statsapi_milb.py`. A lifecycle field that points exactly to
the same row's typed `gameDate` may be ignored only as a self-reference when
evaluating links and the strict final-state alias. This must not permit a
nonterminal row, result conflict, identity conflict, distinct-timestamp reverse
link, branch, cycle, missing successor, malformed timestamp, or any other
previously rejected ambiguity. Preserve all raw source references in selected
evidence and record the timing-free final-state alias rather than choosing a
monthly row.

Add focused regression coverage in
`tests/ingest/test_milb_lifecycle_repair.py`. Bind the real preserved July and
August 2024 raw metadata and compressed payload hashes for game 774353, prove
the resolution is permutation-stable and retains both source references, and
prove hostile variants still fail closed. Do not mutate raw data, snapshots,
monthly records, source policies, frozen T17 files, or unrelated code. Do not
make network calls or use nested agents.

Current profile-M pricing resolves `strong` to `gpt-5.6-sol`: subscription burn
17.7x Luna and $0.4680 API-equivalent proxy per profile-M request, not a bill.
The estimate assumes the pricing engine's default request size with an 80%
cache hit. Record planned, dispatched, and observed model/role facts
separately.

After independent review and Astra acceptance, the parent will rerun only the
restartable 2024 driver. It must reuse all complete monthly checkpoints and
rerun the offline annual batch. This kit does not claim 2024, T18, or training
readiness.
