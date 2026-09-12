# Optional Statcast ingestion

T09 adds two optional Baseball Savant lanes without changing the MLB or MiLB universal
tables delivered by T07/T08. An unavailable, denied, empty, or uncovered tracking lane
therefore leaves schedules, counts, populations, and plate appearances usable.

## Admitted routes

- MLB uses only the admitted `baseball_savant_mlb/statcast_csv` HTTPS endpoint and its
  registry throttle, retry, redirect, and 50 MiB response ceiling. Runs require explicit
  seasons and date bounds. A response-size failure, HTTP 413, malformed CSV quoting, or
  incomplete field count causes deterministic date bisection. A valid row-delimited response
  at the application's conservative 40,000-row safety bound is also split; this is a local
  guard, not a claim about an undocumented provider maximum. Canonical expected pitch/PA
  totals are the stronger cardinality proof. The transport separately
  rejects a body shorter than its declared `Content-Length`. An incomplete
  one-day response fails rather than being reported as a smaller complete dataset.
- MiLB remains a manual-file import because T02 did not admit a stable minor-league detail
  CSV endpoint. The CSV must be paired with a version `1.0.0` import manifest whose hash,
  export timestamp, filters, dates, level, venues, and documented coverage basis validate.
  Accepted bases are FSL from 2021, PCL or Charlotte home games in 2022, and all AAA from
  2023. Technical admission does not establish a new network endpoint. Each imported game
  must also match T08 canonical game and season-specific team evidence: exact date, both
  teams' actual level, the named league/team basis where relevant, and an actual-game source
  venue ID. The schema is `schemas/statcast_milb_import_manifest.json`.

Example bounded commands:

```bash
baseball ingest statcast mlb --seasons 2025 --start-date 2025-07-10 --end-date 2025-07-10 --canonical-games /path/to/game.parquet --expected-game-ids 777001 --expected-totals /path/to/expected-totals.json --root var/mlb-platform
baseball ingest statcast milb --input /path/to/export.csv --import-manifest /path/to/export.manifest.json --canonical-games /path/to/game.parquet --canonical-teams /path/to/team.parquet --root var/mlb-platform
```

`--offline` on the MLB command requires the exact request URL to have a verified immutable
cache artifact. `--refresh` archives a new revision and cannot be combined with offline mode.

## Keys, reconciliation, and quarantine

The source key is `(game_pk, at_bat_number, pitch_number)`. `sv_id` is retained only as a
nonunique source value. Missing or invalid game, PA, or pitch components are quarantined;
no row index or synthetic identifier is substituted. Exact rows returned through multiple
club filters collapse to one pitch and retain every raw lineage. Conflicting rows with the
same source key are removed from the admitted lane and quarantined.

`game_pk` joins the StatsAPI canonical game namespace. Savant `at_bat_number` is stored as
`savant:<number>` and is not assumed to equal StatsAPI `atBatIndex`. When canonical game and
PA artifacts are supplied, a crosswalk is written only if complete-game PA counts, a
one-to-one numbering offset, and available batter/pitcher identities all corroborate it.
Optional expected pitch/PA totals produce explicit mismatch reports.

Completeness is scoped explicitly. An unfiltered MLB request can derive expected games from
the canonical game rows inside its dates. A team-filtered pitcher search selects pitches
thrown by that club, so `--team-codes TEX` does not mean Texas batting. Team-filtered runs
must provide `--expected-game-ids` to claim that zero-observation games were checked; without
it, their completeness basis is recorded as observed-only. Any unresolved expected total in
a one-day request fails rather than publishing a smaller complete snapshot.

Canonical game, PA, team, and expected-total inputs are content-hashed with their roles and
row counts. Their content participates in snapshot identity and is stored in the manifest,
so changing canonical proof changes the immutable snapshot even when source CSV bytes do not.

MiLB caller labels never certify coverage. Both game teams must belong to the manifested
level in that season. FSL and PCL bases require matching canonical league names; the 2022
Charlotte basis requires Charlotte as the canonical home club. `all_aaa_since_2023` requires
actual AAA membership. If ordinary Savant CSV omits `venue_id`, the adapter may derive it only
from canonical actual-game `source_venue_id`; it does not compare a numeric Savant venue to an
internal venue UUID or substitute a club's usual park. Missing corroboration rejects the
import. No real MiLB validation is claimed until such an export and canonical evidence exist.

## Partitions, schema, and field coverage

Raw bytes remain content-addressed and immutable. Immutable raw-partition indices are stored
under `raw_partitions/<source>/season=<season>/level=<level>/game_date=<from>_to_<to>/`.
Normalized pitch, observation, and coverage Parquet files are stored under
`tracking/snapshots/<id>/source=<source>/season=<season>/level=<level>/game_date=<date>/`.
The manifest hashes every artifact and records raw sidecars, source header versions,
normalization version, request scope, schema eras, quarantine, and reconciliation.

Each field observation keeps the provider's raw value and documented unit. Coverage rows
record eligible, observed, missing, structurally unavailable, not-applicable, explicitly
measured, provider-estimated, and reported-without-measurement-status counts. A non-null exit
velocity or launch angle is `reported_unspecified` unless the export supplies a recognized
estimate flag; it is never automatically called measured. Missing bat speed/swing length is
null, never zero. Genuine numeric zero remains distinct from missing.

The field normalization contract is `savant-fields-1.0.0`; each distinct ordered CSV header
also receives a content-derived `savant-csv-header:<digest>` source-schema version. Raw units
are not converted in this lane.

## 2026 measurement boundary and feature safety

Rows through 2025 carry `statcast-through-2025`, `front_of_home_plate`, and `operator_set`.
Rows from 2026 carry `statcast-2026-abs`, `middle_of_home_plate`, and `abs_definition`.
Every row and coverage partition stores the era, so incompatible coordinate/zone definitions
cannot be silently pooled.

The source-controlled prohibited catalog is
`config/prohibited_forward_looking_features.json`. It includes both batter and pitcher
days-until-next-game plus post-event score and expectancy fields. Those columns are reported
as seen but exist only in immutable raw bytes; normalized feature fields are mechanically
checked not to contain them.

## Handoff limits

This task establishes bounded adapters and evidence, not the T11 all-organization snapshot,
T18 feature materialization, T28/T29 tracking challenger evaluation, or T46 historical
backfill. A bounded real run proves the admitted path and stored contracts only; it does not
establish continuous historical completeness or model value.
