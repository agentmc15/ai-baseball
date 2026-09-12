# T18 bounded MiLB completion-history probe handoff

`scripts/probe_milb_completion_history.py` prepares exactly three potential
live-feed lookups. It is not a backfill, does not modify ingestion policy, and
never claims that its output is training-ready.

The default command authenticates the pinned canonical snapshots against these
independent manifest SHA-256 pins before trusting any declared artifact hash:
`01db3a4f7928396b4752dc42f3364766be546a21b486f69b1c822c73ac588f14`
(2010), `98f2e98de1d5c0d4cdb18dc93893484e2670b834c6322823313b83b50ab559eb`
(2019), and `235a866a2803764caa56aec72ac820cb9b5d96265fdf1089ab84f62e98b2547f`
(2025). It then verifies the game Parquet artifact hashes, selected-game raw
sidecars, and each selected game's schedule sport binding. It prints no request
result, makes no network call, and writes nothing:

```bash
.venv/bin/python scripts/probe_milb_completion_history.py
```

Its deterministic plan is:

| Snapshot | Selection rule | Game | Season | Sport |
| --- | --- | ---: | ---: | ---: |
| `milb-2010-2010-9a8b0bc1c36e292e` | smallest real canonical game ID | 275381 | 2010 | 15 |
| `milb-2019-2019-e4e385911ca7f2ba` | smallest real canonical game ID | 578203 | 2019 | 15 |
| `milb-2025-2025-4e934fbfbaba9e63` | explicitly pinned | 780034 | 2025 | 11 |

The printed plan includes each game, season, sport, canonical manifest and
artifact hash, canonical raw sidecar binding, and admitted feed URL. Any altered
or rehashed manifest/artifact, wrong season/sport, missing/duplicated selected
game, non-StatsAPI raw binding, or ambiguous schedule sport fails closed.

For independent review, run:

```bash
set -eu
.venv/bin/python -m pytest tests/ingest/test_milb_completion_probe.py -q
.venv/bin/python scripts/probe_milb_completion_history.py
```

An orchestrator may later perform acquisition only after that review, with the
explicit command below. It takes both `t18_acquisition` and `mlb_ingest` locks
and has at most three distinct `PolicyTransport.fetch` calls—one per listed
game, with no paging or fanout:

```bash
.venv/bin/python scripts/probe_milb_completion_history.py --run
```

The runner archives immutable copies of the source policy, collector script,
transport, and raw-storage implementations. It accepts a strict source-index
entry only when the existing chronology reconciler verifies matching canonical
game/team identity, terminal Final status, and a complete, ordered, timed play
history. It writes the strict
`milb_feature_chronology_sources_v1` index with no probe-only fields, plus a
separate immutable `milb_completion_probe_receipt_v1` receipt containing the
canonical-selection and implementation bindings. The receipt also retains raw
bindings and explicit gaps for Live/non-final or incomplete-play responses;
such responses never enter the strict index. If transport raises before it can
return and store an artifact, the collector continues within the same
three-request cap and records the authenticated selection, request ordinal and
URL, error type/message, HTTP status when one is present in the exception
chain, and `artifact: null`. It does not manufacture response bytes or a raw
sidecar. Both the index and receipt retain `training_ready: false`.

To replay previously acquired feeds without any network access, provide exactly
three explicit immutable raw metadata sidecars in deterministic selection
order:

```bash
.venv/bin/python scripts/probe_milb_completion_history.py --offline \
  --cache-metadata raw/mlb_statsapi/...first.json \
  --cache-metadata raw/mlb_statsapi/...second.json \
  --cache-metadata raw/mlb_statsapi/...third.json
```

Offline replay verifies that each sidecar is immutable and matches its admitted
URL; malformed JSON or feeds with a different game, season, or sport are
rejected. It does not substitute missing cache entries and never reaches the
network.

For historical feeds that omit `gameData.game.sportId`, scope authentication
uses both dated `gameData.teams.away` and `.home` records. Each must report the
selected season and `sport.id`; missing or conflicting evidence is rejected.
The archived 2010 game `275381` response has this shape (both teams say season
2010 and sport 15) and is exercised unchanged through the parser and the
existing chronology consumer by the offline regression. It is preserved
evidence from the failed authorized attempt, not a new acquisition or a
training-ready claim.

A content-addressed receipt from an earlier `--run` attempt may supply archived
transport-failure evidence. Pass that receipt plus raw sidecars for the
remaining selections, still in deterministic selection order after skipping
the receipt's failed games:

```bash
.venv/bin/python scripts/probe_milb_completion_history.py --offline \
  --failure-receipt training/chronology/receipts/<sha256>.json \
  --cache-metadata raw/mlb_statsapi/...remaining-first.json \
  --cache-metadata raw/mlb_statsapi/...remaining-second.json
```

The replay authenticates the receipt by its content-addressed filename, its
bound strict source index, the exact current three-game plan, and each recorded
request. Its new receipt keeps `reason: transport_failure`, changes the evidence
basis to `archived_failed_attempt`, and records availability at replay as
`not_observed`; replay therefore preserves the historical failed attempt
without asserting that the endpoint is still unavailable. If all three earlier
requests failed, omit all `--cache-metadata` arguments. A failure receipt is
offline-only.

Missing evidence remains material: the preserved authorized response for 2010
game `275381` is only one of the three selections, and its prior parser failure
means the bounded run did not complete. No conclusion about the remaining
feeds' availability or a historical public publication time is established;
even a successful later response remains retrospective archived retrieval, not
proof of availability at a past decision cutoff. Incomplete/unavailable
responses must remain gaps rather than being converted to successful chronology
evidence. No transport-failure receipt from a real acquisition exists yet, so
the archived-failure replay command above is specified and tested only with
offline fixtures.
