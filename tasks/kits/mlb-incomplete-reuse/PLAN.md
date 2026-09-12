# MiLB incomplete-attempt reuse repair

This bounded support kit belongs to T18 of `mlb-analysis-platform`. Astra owns
decomposition, routing, integration, and final acceptance. Sol implements the
source-integrity repair and a separate Sol review verifies it. Astra does not
perform implementation or routine verification. Astra recovery is available
only after a recorded Sol failure that cannot be corrected at the worker tier.

The real 2024-05 MiLB acquisition produced immutable snapshot
`milb-2024-2024-6cb569b23273690e`, manifest SHA
`90370d0536f1197d08281f6e1017a4dc5faafcb60ee262590dbe8a57acea1f9b`.
The inner ingest command exited 0, but the driver correctly classified the
snapshot as `incomplete_requires_review`: four box scores timed out and eleven
lifecycle successors remain outside the monthly window. The first run stopped.
On restart, `execute_batch` reused that incomplete `CURRENT.json` and advanced
to June because the reuse branch checks record/manifest agreement but does not
require the same admissible outcomes as the fresh-run branch.

Implement the smallest parity correction in
`scripts/acquire_milb_training_history.py`. A current attempt may be reused only
when its verified outcome is `acquired` or `acquired_pending_lifecycle` and all
existing record, manifest, scope, and pending-inventory checks pass. An
`incomplete_requires_review`, `invalid_evidence`, failed, malformed, or
contradictory current attempt must never be reused or published as the flat
annual-rollup record. Preserve the incomplete snapshot and both interrupted
acquisition attempts as evidence. Do not change source policies, acquisition
semantics, raw data, snapshots, frozen T17 files, feature/model code, or any
previous evidence report.

Add focused regression coverage to
`tests/ingest/test_training_history_driver.py` or
`tests/ingest/test_milb_pending_acquisition.py`. Prove that an exact verified
incomplete current attempt is rerun rather than returned, while a verified
`acquired_pending_lifecycle` attempt remains reusable and never claims source
completeness. Also preserve annual and invalid-evidence fail-closed behavior.

Current profile-M pricing resolves `strong` to `gpt-5.6-sol`: subscription burn
17.7x Luna and $0.4680 API-equivalent proxy per profile-M request, not a bill.
Record planned, dispatched, and observed model/role facts separately.

After implementation, the parent will rerun the 2024 collector with authorized
network access. The collector must revisit May and fetch the four missing box
scores before June can proceed. This kit does not claim May, 2024, T18, or
training readiness.

## Independent-review correction

The first Sol implementation correctly added the admissible-outcome guard, but
independent Sol review found that the reuse branch still fails to authenticate
the checkpoint record's own `snapshot_id`, `lane`, and `batch` against the
verified manifest and current invocation. A contradictory checkpoint could be
returned even though the manifest itself is valid. Preserve T01 and its review
record. T02 is a same-tier Sol correction: require exact checkpoint identity
agreement and add focused tests for each contradictory field, using genuine
manifest digests and scope verification where practical. Do not broaden the
repair or invoke Astra recovery unless T02 fails its exact verification and Sol
cannot correct it.
