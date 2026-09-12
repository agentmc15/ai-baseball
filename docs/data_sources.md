# Data-source admission and coverage audit

Audit date: 2026-09-05. Registry: `config/sources.yaml`. Machine contract:
`schemas/source_registry.json`. Immutable bounded-probe metadata and tiny attributed
samples: `tests/fixtures/sources/probe_evidence.json`.

The `.yaml` file deliberately uses JSON syntax, which is valid YAML 1.2, so the offline
foundation needs no second parser. The CLI validates both its JSON Schema and stricter
admission rules. This audit establishes feasible routes and sampled bounds, not continuous
completeness, a public SLA, or permission beyond the uses stated below.

The user confirmed on 2026-09-04 that this project may continue using the sources
already used by its legacy analysis, plus Baseball Savant. That project-specific
authorization is the access basis for the existing MLB, Savant and FanGraphs paths;
the public MLB terms page is not treated as proof that automated access is generally
licensed. The confirmation does not authorize raw redistribution, purchases,
credentials, access-control bypass, or unrelated products from the same providers.

## Decisions

| Source family | Decision | Enabled path | Unique value and fallback |
|---|---|---|---|
| MLB StatsAPI / official MLB and MiLB | admitted baseline | bounded HTTPS GET | Only verified common route for modern MLB and affiliated MiLB universals. If absent, the affected release is blocked; Retrosheet covers MLB history only. |
| Baseball Savant MLB | optional allowed import | bounded detail CSV | Tracking enhancement. Missing/denied data routes to StatsAPI universals, never zero-filled tracking. |
| Baseball Savant MiLB | optional allowed import | user-created search export only | Limited covered-park tracking. Every other venue/level remains explicitly uncovered. |
| Retrosheet | admitted baseline | annual versioned ZIP | Independent MLB history/reconciliation. StatsAPI remains the modern authority. |
| Chadwick register | optional allowed import | commit-pinned CSV shards | Cross-provider identity corroboration. Without it, unresolved links remain quarantined. |
| FanGraphs | optional allowed import | previously used MLB leaders and GUTS endpoints | User-confirmed continuation of the legacy metric/constant paths. Fresh adapter queries still need a bounded technical probe; scouting and projection products remain outside this admission. |
| SABR/Lahman | optional allowed import | manually downloaded named release | Long MLB history sanity check. It does not replace recent MiLB detail. |
| MLB Pipeline | optional allowed import, disabled | permitted dated snapshot only | Dated prospect context, not outcome truth. No machine-readable adapter admitted. |
| Baseball America | deferred licensing | none | Potential lower-minors/scouting breadth; advertised content is not an export license. |
| Baseball Prospectus/other projections | deferred licensing | none | Potential benchmark; product, vintage history and machine-use rights remain unverified. |
| Sports Reference/Stathead | excluded | none | Automated scraping is not a dependency. Use Retrosheet/StatsAPI/Lahman instead. |
| Open-Meteo plus first-party venue facts | optional allowed import | exact single-run API | Issued weather scenarios. Missing weather/roof state becomes a labeled scenario or omission. |
| Licensed vendor (for example Sportradar) | deferred licensing | none | Potential SLA/status feed, evaluated only after a measured public-stack gap. |

“Optional allowed import” never means required, generally redistributable, or safe for an
as-issued backtest. The registry records the narrower rule for each provider. MLB/Savant raw
payloads stay local; Retrosheet retains its exact required notice; Chadwick retains ODC-By
attribution; Open-Meteo displays its CC BY 4.0 credit. Optional providers cannot collide with
canonical metrics and must retain their provider namespace.

## Required universal routes

The bounded StatsAPI probe found MLB and sport IDs for AAA, AA, High-A, Single-A and Rookie,
then returned nonempty schedules on 2010-07-10 and 2025-07-10 for every ID. An MLB 2010 game
and AAA 2010 game each returned a live-feed play list and box score. A 2025 team query returned
202 affiliated team records; a one-day MLB transaction query and Rangers full-season roster
also returned records. Exact request URLs, byte counts and complete-response hashes are in the
probe evidence.

This is a feasible baseline path for `mlb_universal` and `milb_universal`, with important
limits: samples do not prove every intervening date; sport ID 16 must be decomposed into its
actual complex/DSL leagues and teams; 2020 MiLB play is structurally absent; corrections are
mutable; and server `Date` or feed `metaData.timeStamp` is not a historical public issue time.
T06-T08 must enumerate denominators and fail visibly for missing team/level/season partitions.

## Historical maturity and 1–5 year targets

The requested origin window is 2010-2025 and 2025 is the latest completed tested season. A
target of horizon *h* is calendar-mature only through origin `2025-h`; that upper bound does
not establish observed data availability, and no 2026 outcome is treated as complete. The
final column removes 2020 both when the target window crosses it and when 2020 itself is the
origin season. These calendar counts precede player eligibility, censoring and source coverage:

| Horizon | Mature origin seasons | Count | Origins missing maturity (through 2025) | MiLB mature windows crossing absent 2020 | Fully continuous MiLB windows |
|---:|---|---:|---|---:|---:|
| 1 year | 2010-2024 | 15 | 2025 (1) | 2019 (1) | 13 |
| 2 years | 2010-2023 | 14 | 2024-2025 (2) | 2018-2019 (2) | 11 |
| 3 years | 2010-2022 | 13 | 2023-2025 (3) | 2017-2019 (3) | 9 |
| 4 years | 2010-2021 | 12 | 2022-2025 (4) | 2016-2019 (4) | 7 |
| 5 years | 2010-2020 | 11 | 2021-2025 (5) | 2015-2019 (5) | 5 |

“Crossing absent 2020” means the MiLB input/outcome window is discontinuous; a 2020 origin
also lacks an affiliated MiLB championship season. Neither condition means that MLB workload
labels are automatically unusable. Later cohort construction must distinguish no
MiLB season, missing follow-up and genuine zero MLB workload. StatsAPI’s sampled 2010 route
makes the requested universal history feasible, but T11/T18/T46 must measure continuous real
coverage before any mature cohort is called ready.

Strict historical pregame weather is much shorter: the tested Open-Meteo single-run GFS path
begins within the documented post-2026-04-02 archive; documentation says ECMWF IFS HRES runs
extend to 2024-03-14. Therefore 2010-2023 strict issued-weather history is missing, and most
models cannot cover 2024-2025. Stitched historical forecasts and reanalysis are retrospective
descriptors, not substitutes for issued runs.

## Savant 2026 and MiLB audit

The official CSV dictionary states that `plate_x` and `plate_z` represent front-of-plate
location through 2025 and middle-of-plate location from 2026 to align with ABS. It also changes
`sz_top` and `sz_bot` from operator-set bounds through 2025 to ABS-defined strike-zone bounds
from 2026. These eras must never be silently pooled. The 2026-07-10 detail probe returned 4,006
rows with `plate_x`, `plate_z` and `zone`; it exposed no column whose name contained `abs` or
`challenge`. That is evidence about this export only, not evidence that no ABS event data exists.
T09 must version the coordinate and strike-zone-bound definitions at 2026, retain raw values,
and quarantine incompatible merges.

The official minor-league search page says tracking is available for:

- Florida State League (Single-A) games from 2021;
- Pacific Coast League games and Charlotte home games in 2022; and
- all Triple-A games from 2023.

It does not support a claim of full AA, High-A, other Single-A, complex or DSL tracking. The
page exposes ABS challenge filters, but this audit found no distinct stable detail-CSV contract:
a guessed minors `/csv` path returned the MLB sample byte-for-byte and was rejected. The
admitted route is therefore a permitted user-created export whose filters and coverage are
manifested. MiLB tracking remains optional and venue-season denominators are mandatory.

## Publication and revision rules

Every retrieval stores request parameters, response bytes/hash, retrieval UTC time and provider
revision hints without overwriting an earlier response. Unknown publication time is never
backdated to event time. StatsAPI feed timestamps are revision hints; Savant rows are known no
earlier than an archived retrieval; Retrosheet/Lahman/Chadwick release dates do not prove
pregame knowledge; current third-party exports do not prove old projection vintages.

Open-Meteo’s `run` is model initialization, not public availability. Documentation gives a
typical 4-6 hour delay for global models and 1-3 hours for regional models, so an adapter must
apply the model-specific update schedule or use a contemporaneous archived retrieval. Provider
corrections always create a new immutable revision.

## Bounded access policy and handoff

Endpoint-specific ceilings live in the registry. Active network sources use host allowlists,
deny redirects by default, cap responses, honor `Retry-After`, use at most four attempts, and
stop on denial, throttling, invalid query, missing resource or oversized response. No identity
rotation, access-control bypass, credentials, subscription, bulk backfill or guessed endpoint
is allowed.

T03 may copy the tiny attributed fixtures while keeping synthetic adversarial fixtures separate.
T04 should consume endpoint policies directly for transport enforcement. T06-T10 should treat
coverage bounds as probe evidence rather than completeness guarantees, store immutable revisions,
and retain the fallbacks above. Any later new endpoint requires a registry decision and evidence
before use.
