# Affiliated MiLB universal ingestion

`baseball ingest milb` ingests only the T02-admitted official StatsAPI team,
schedule, full-season roster and game-boxscore paths. It does not fetch Statcast,
train a model, or claim that a bounded run is a complete historical backfill.

The admitted calendar window is 2010–2025. Callers must provide `--seasons` and
`--cutoff`; optional date, sport, team and game filters make validation runs small.
The five admitted sport IDs are 11 (AAA), 12 (AA), 13 (High-A), 14 (Single-A),
and 16 (rookie). Sport 16 is split into Complex and DSL from effective league/team
names. Pre-2021 `Class A Advanced`, `Class A`, Arizona/Gulf Coast, and Dominican
labels retain their source label and era while mapping to comparable canonical levels.

```bash
baseball ingest milb --seasons 2024,2025 --cutoff 2025-12-31 \
  --root var/mlb-platform --source-registry config/sources.yaml
```

For effective affiliation ownership, pass the accepted identity artifact rather than
using current affiliations retroactively:

```bash
baseball ingest milb --seasons 2025 --cutoff 2025-07-10 \
  --start-date 2025-07-10 --end-date 2025-07-10 \
  --sport-ids 11,12,13,14,16 --team-ids 422,4124,2498,524,407,615 \
  --affiliations var/mlb-platform/identity/snapshots/identity-2026-a9c6071dc64e4fd8/affiliations.json \
  --organizations var/mlb-platform/identity/snapshots/identity-2026-a9c6071dc64e4fd8/organizations.json \
  --root var/mlb-platform
```

The paired identity files are resolved to absolute paths and their content hashes and
byte counts are recorded in the request scope. A source `parentOrgId` is accepted only
when it resolves to an organization in that supplied registry. Unknown, shared, or
non-affiliated parent contexts remain unresolved and quarantined; source discovery does
not promote them to an additional MLB organization.

## Affiliation source boundary

The currently admitted identity source authenticates full-calendar-year, full-season
affiliation rows. It does not authenticate an affiliation date split inferred from schedules,
rosters, results, or a later discovery record. Dated-transition handling in the
normalizer and its fixtures establishes lower-layer mechanics only; it is not evidence
that a real historical midseason affiliation transition is authenticated. Such splits
are rejected unless a separately admitted dated identity source supplies the raw
affiliation evidence. Real split-season identity support remains unresolved in T18.

Every validated request advances an exact request-key checkpoint in
`ingest/milb/state.json`. A repeated command reuses archived responses; `--offline`
requires them and `--refresh` creates new immutable retrieval envelopes. The snapshot
identity includes normalized rows, scope, gaps, and source lineage. Games selected by
one club retain the opponent team and roster because both are part of the game grain.

The requested start and end dates select source schedule buckets. `--cutoff` is the
separate outcome cutoff. A postponed or rescheduled game can be returned in an earlier
bucket with a later `officialDate`. Its dated schedule context remains in coverage, but
the workflow excludes its outcome before any boxscore request when that date is after
the cutoff. A retrospective run may select July 10 with a December 31 cutoff and include
a game officially played July 12; a July 10 outcome cutoff cannot include it. Missing
or invalid official dates are handled conservatively, without a retrieval-time UTC guess.

## Population and outcome meaning

The population is the union of full-season roster entries and boxscore participants.
It therefore retains released, inactive, non-debuting, result-only, and roster-only
players. Presence in a minor-league game is not itself a prospect-arrival label.
Known prior MLB debuts and roster rehab/option statuses are explicitly ineligible;
unknown debut/follow-up remains null pending a timeline join. Release is not permanent
career exit.

Player-season aggregates contain observed primitive counts and game denominators.
`aggregation_scope=partial_requested_window` and `season_outcome_complete=false` prevent
a bounded run from masquerading as a final season. Missing source counts remain null.
No row is manufactured for an absent player-season, so missing follow-up cannot become
zero MLB or MiLB performance.

Three completeness statements remain separate. `outcome_complete` describes only the
normalized games actually observed for a player. `season_outcome_complete` additionally
requires a full calendar request and complete schedule, boxscore, roster, and identity
evidence for that organization/level. Arrival and follow-up maturity remains nullable
until the later MLB timeline proves the requested horizon. None implies either of the
others.

`coverage.json` is grouped by organization, season, and canonical level. It reports
discovered teams, scheduled/completed/partial games, expected and observed team-games,
roster requests, quarantine counts, and the exact requested date bounds. In 2020 the
team/affiliation denominator may be observed, but game eligibility and observation are
both zero with `structurally_unavailable/cancelled_affiliated_season` and the official
MiLB cancellation evidence. That state is not player decline, a performance zero, or
proof of later follow-up.

Expected team-game counts come from validated schedule responses before boxscore fetches.
A failed or invalid final boxscore therefore stays in the denominator while its observed
count is missing. Missing requested teams or levels, failed rosters, partial/suspended
games, and population or identity quarantines make the affected coverage incomplete.
Games excluded by the outcome cutoff remain in expected schedule context with an
explicit `schedule_outcome_exclusion`; they are not observed games or evidence of a
complete window.

Team-game rows retain `team_pitching_earned_runs`, while pitcher-game rows retain each
pitcher's `earned_runs`. [Official Baseball Rule 9.16(i)](https://img.mlbstatic.com/mlb-images/image/upload/mlb/wqn5ah4c3qtivwx3jatm.pdf)
permits these separately named source facts to be non-additive after fielding-error reconstruction. Outs, batters
faced, hits, runs, walks, strikeouts, and home runs still reconcile strictly.

## Bounded T08 evidence and limits

The immutable handoff is [t08_milb_ingest_handoff.json](evidence/t08_milb_ingest_handoff.json).
Its 2025 run covers one selected club per admitted level bucket plus opponents on one
date, not every organization-season. Its 2019 discovery demonstrates historical source
labels and its 2020 snapshot demonstrates no-play coverage. T11 owns the phase-wide data
pilot and T46 owns full admitted historical backfills.
