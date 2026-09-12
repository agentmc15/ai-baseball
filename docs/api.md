# Snapshot-consistent analysis API

`baseball_app.api:create_app` serves a read-only `/api/v1` interface over
`var/mlb-platform`. Run it locally with
`uvicorn baseball_app.api:app --host 127.0.0.1 --port 8000`. The application
does not fetch, train, publish, or write canonical data.

The default publication is `publications/phase02`. Every request resolves one
release, verifies its audit plus the identity, MLB, MiLB, historical, and
tracking source manifests and their artifacts, and reads only those pinned
files. Diagnostic cutoff-probe manifests are excluded. An unavailable exact
`snapshot_id` or `as_of`, a broken pointer, and missing or corrupt evidence
return `404 snapshot_unavailable`; none silently falls forward.

## Endpoints and filters

| Endpoint | Purpose | Main filters |
| --- | --- | --- |
| `GET /api/v1/organizations` | Effective organizations | `season`, `effective_on` |
| `GET /api/v1/organizations/{id}/affiliates` | Effective affiliate teams | `season`, `effective_on` |
| `GET /api/v1/players` | Search and drill through the effective roster | `q`, `team_id`, `organization_id`, `level`, `effective_on` |
| `GET /api/v1/players/{id}/timeline` | Roster history | `effective_on` |
| `GET /api/v1/leaderboards` | Aggregated count or rate rankings | `metric`, `discipline`, `season`, `level`, `team_id`, date range, `historical` |
| `GET /api/v1/splits` | One-player batting, pitching, or running summary | player, season, level, team, date range, home/away, batter/pitcher hand |
| `GET /api/v1/comparisons` | Bounded side-by-side split summaries | two to ten players and the same split filters |
| `GET /api/v1/parks` | Verified T13 park configuration state | pagination |
| `GET /api/v1/data-health` | Source and reconciliation availability | pagination |
| `GET /api/v1/exports/{resource}` | JSON or CSV view of the same query | the resource's filters plus pagination |

All list responses use the stable envelope `data`, `pagination`, and
`metadata`. Pagination reports `limit`, `offset`, `total`, and `next_offset`.
Metadata reports release identity, durable pointer publication time, the
separate audit evidence-freeze time, observed data windows, source paths and
SHA-256 hashes, coverage, units, and temporal meaning. Identity queries without
an explicit `effective_on` use the verified MLB window end from the audit; an
absent or ambiguous window is an error rather than a guessed calendar date. Split
rows keep the same `counts`, `rates`, `coverage`, `scope`, unavailable-family,
and disclaimer fields across MLB and MiLB batting, pitching, and running
queries. Zero denominators produce null rates.

IDs are bounded safe identifiers. Dates use ISO `YYYY-MM-DD`; levels, hands,
disciplines, resources, and export formats are enumerated. Seasons and dates
outside the published slice are rejected. Count leaderboards rank high to low.
Rate direction is metric-specific: for example, batting average ranks high to
low and ERA ranks low to high. SQL reads use parameters for user values.

## Published pilot limits

The current release is `data-pilot-2026-09-05-86a856ec09ee`. Its current MLB
observations span 2025-07-07 through 2025-07-13; the MiLB aggregate slice is
2025-07-10; and the explicitly separate historical MLB slice spans 2019-07-08
through 2019-07-14. These are bounded pilot windows, not full seasons or career
records. MLB and MiLB absence are reported independently rather than treated as
equivalent coverage.

Every result is retrospective. A 2025 game date does not prove that the value
was available before that game. The selected release pointer was published at
`2026-09-05T05:30:27.394096Z`; its evidence was frozen earlier at
`2026-09-05T05:02:47.018198Z`. Response metadata exposes both instants and keeps
them separate from the observed source window.

JSON exports preserve the endpoint envelope exactly. CSV exports begin with a
`# metadata=` JSON record containing both metadata and pagination, followed by
the selected rows. Nested count, rate, sample, and coverage fields are encoded
as JSON cells. Exports apply the same filters and limits as their API endpoint.
