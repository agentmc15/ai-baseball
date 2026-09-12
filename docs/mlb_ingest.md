# MLB ingest (T07)

`baseball ingest mlb` ingests only the admitted MLB StatsAPI schedule, live-feed and
boxscore routes. It accepts explicit seasons within T02's tested 2010--2025 window and
an inclusive cutoff; it neither trains models nor silently launches a backfill.

```bash
baseball ingest mlb --seasons 2024,2025 --cutoff 2025-12-31 --root var/mlb-platform
```

For a bounded admission or repair run, restrict both the schedule range and optional
game IDs. The range must fall inside the explicitly requested seasons:

```bash
baseball ingest mlb --seasons 2025 --cutoff 2025-09-19 \
  --start-date 2025-09-19 --end-date 2025-09-19 \
  --team-ids 140,146 --root var/mlb-platform --refresh
```

Omit `--team-ids` to retrieve a league schedule once per deterministic calendar-month
window. Supplying IDs is useful for bounded two-organization validation; overlapping
team schedules are deduplicated by the source game ID, never date and teams.

Every validated schedule window has a source-aware watermark pointing at its immutable
raw response. Validation checks the response totals and requested date/team scope before
the watermark advances. A restart reloads that response before proceeding. A game is only
normalized when schedule ID, live-feed ID, home/away IDs, required non-cancelled plays,
and both boxscore sides corroborate one another. Incomplete responses go to the snapshot's
`incomplete_games.json`; player/team disagreements go to `mismatch_reports.json`.
Responses remain immutable, so a refresh creates a new source revision and a new
content-addressed normalized snapshot rather than overwriting history. StatsAPI timestamps
are revision hints, not historical publication times.

Canonical game, team-game, player-game and plate-appearance datasets are immutable
Parquet files. The JSON manifest hashes each Parquet dataset plus the reconciliation and
incomplete-game reports. Its request scope records seasons, cutoff, dates, teams and game
selection. Each game's raw lineage contains only schedule responses that actually named
that game, followed by the exact live-feed and boxscore revisions used to normalize it.
When original postponed and played entries both name a game, all schedule lineage is
retained and the terminal entry supplies canonical schedule fields.

The cutoff is also an outcome boundary. A response can include a game whose official
or known resumption/reschedule date falls after that boundary; the adapter records the
dated schedule evidence as incomplete and excludes it before retrieving live or boxscore
outcomes. A known resumption after cutoff is reported as unknown at cutoff rather than
assigned to a guessed UTC day. This is distinct from the requested schedule bucket: a
retrospective run may select a wider bounded window, but canonical results must remain
at or before its stated outcome cutoff.

`completeness_status` is `complete` only when at least one scheduled game normalized,
every normalized game has an explicit terminal `is_complete` status, and both incomplete
and reconciliation reports are empty. Partial games retain their observed completed plate
appearances but also receive an incomplete-game report. Empty selections, missing selected
games and truncated schedules likewise remain explicit incomplete candidates.
Offline mode is an access constraint: replaying the same archived responses produces the
same snapshot ID, manifest and source provenance as the online acquisition.

Completed play records use runner movement context. Pickoffs, caught-stealing variants,
and an `other_out` whose out belongs to a runner other than the matchup batter create no
PA, AB, or BF. A trailing unfinished `game_advisory` in a terminal final feed remains raw
evidence without becoming a PA; an unfinished batting outcome in a final feed still makes
the game incomplete.
