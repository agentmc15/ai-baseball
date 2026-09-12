# Identity registry and timeline handoff

Provider-neutral identity, affiliation, and timeline contracts live in
`baseball_core.identity`. MLB adapters import that shared module; the
`mlb_engine.identity` module remains a compatibility re-export for existing callers.
The shared core has no MLB or MiLB adapter dependency.

T06 establishes stable provider-namespaced internal IDs, not name-based identity.
Modern people prefer the MLBAM crosswalk while retaining the provider ID, validity,
match method, confidence, source revision, and review state. A person can hold both
hitter and pitcher roles; a role or trade never creates a second person.

Organization, franchise, playing team, level, league, venue, and affiliation are
separate entities. Affiliations are effective-dated by season and queried at the
historical date, so a current parent organization cannot overwrite a prior one.
Source sport IDs, expected organization count, and transaction vocabulary live in
`config/identity_mappings.json`; there are no organization-specific Python branches.

Full-season roster snapshots establish participants across every fetched season and
team. Downstream result ingestion must union its batter/pitcher participants with this
set via `historical_participant_ids`; current roster membership is never the sampling
frame. Unresolved IDs and conflicting provider identities stay in quarantine, reported
by organization, level, season, and reason.

Roster events explicitly distinguish organization-changing trades from playing-team
movement. Rehab and option assignments are temporary assignment kinds and cannot be
labeled first prospect progression. Releases close an interval; later signings create
a new interval rather than filling the absence.

`build_roster_intervals` returns a sequence-compatible `TimelineBuildResult`. Its
`intervals` tuple is the publishable roster history, while its `quarantine` tuple and
`quarantine_counts()` report timeline ambiguity separately from identity-crosswalk
quarantine. Exact repeated events collapse by semantic content. Events for one person
at one timestamp are reconciled only when their explicit from/to fields support a single
terminal state. The fold emits no intermediate interval inside that timestamp. If the
terminal state remains ambiguous, the known prior interval closes at the timestamp and
the entire group is quarantined with its event IDs and source revisions. A later event
reopens history only when it supplies a destination; the system never guesses sub-day
ordering or leaves an unresolved assignment open.

Run a bounded admitted ingestion from the repository root:

```bash
.venv/bin/python -m baseball_app ingest identities --season 2026 --history-from 2025
```

Every HTTP response passes through the admitted policy transport and immutable raw
store. The command writes a content-addressed manifest and canonical JSON tables below
`identity/snapshots/<snapshot-id>/` under the selected platform root. Tests are offline
and never trigger this command. T07/T08 should consume the manifest, preserve the IDs,
and add game/result participants to the historical population rather than refetching by
organization.

The T06 real handoff intentionally covers 2025 through the 2026 retrieval cutoff. It is
not the full 2010 historical backfill assigned to later ingestion/release tasks. Records
whose transactions mention a person seen in the admitted roster population but cannot be
attached to an enumerated affiliated team remain in quarantine; they are not silently
treated as affiliate movement.
