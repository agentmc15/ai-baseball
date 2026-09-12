# Independent history and optional-file imports

`baseball ingest history` is intentionally local-file-only. It never scrapes or fetches
a provider. Its JSON-compatible manifest records the provider/source, `snapshot_at`,
optional verified `issue_at`, permitted-use statement, payload SHA-256, provider metric
namespace and provider definition. Imported provider metrics are attributed values, never
replacements for local canonical metrics.

Retrosheet requires `artifact_type: historical_reconstruction` and explicit
`reconstruction_flags`; its plays retain those flags. It is independent evidence: count
disagreements are reports/quarantine records and cannot mutate StatsAPI observations.

The admitted Retrosheet input is the annual `events/{season}eve.zip`. Archive member count,
expanded sizes, compression ratio, and paths are checked before publication; event, season
`TEAM`, and roster members are required. Quoted CSV fields, game information, lineups,
substitutions, adjustments, comments, raw event codes, source rows, and `#`/`?` uncertainty
are persisted in immutable normalized artifacts. `htbf` records that the home team batted
first and does not imply reconstruction.

Only recognized batter-result families produce derived counts. `NP`, foul-error markers,
and runner-only plays do not produce plate appearances. Unsupported events are quarantined,
and runs, RBI, and outs remain unsupported because this adapter is not a complete scorer.
The same person may legitimately start at pitcher and designated hitter.

Reconciliation maps games through a versioned, season-specific team crosswalk plus official
date, home club, away club, and explicit single/doubleheader evidence. It never equates raw
provider IDs or guesses team names. Missing counts and provider games, ambiguous duplicates,
and disagreements are retained without replacing canonical StatsAPI observations.

`projection_snapshot` is the sole artifact eligible for an as-issued benchmark, and it
requires a timezone-aware `issue_at`. Crosswalks, Lahman summaries, unvintaged
projections, scouting and provider metrics are retrospective artifacts. The namespace
registry rejects a provider-definition collision. Disabled, deferred and excluded sources
(including MLB Pipeline and Sports Reference) fail before their bytes are archived; no
optional file is needed for the baseline pipeline.
