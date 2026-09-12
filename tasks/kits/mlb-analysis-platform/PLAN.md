# MLB analysis and player development platform

Architected 2026-09-04. Repository: `/Users/michaelcave/Developer/reposV2/rangers-ai`.
Planning includes a dedicated Astra architecture review, as requested. This is a build
specification and execution kit, not an implemented or empirically validated application.

## Goal and product boundary

Turn the Rangers research project into an all-organization baseball analysis application:
MLB and affiliated minor leagues, hitters and pitchers, historical analysis, development,
next-season and multi-year performance forecasts, matchups, platoons, and team outlooks.
Rangers and Globe Life Field remain the default saved workspace and a regression case;
they are not a training-data restriction. Keep the repository name `rangers-ai`.

The product should answer:

- What changed in a player's results, underlying skills, usage, opponents, and park context?
- Which players fit a park, a roster need, or a left/right platoon, and how uncertain is that fit?
- What production and playing time should we expect this season, next season, and over
  the next five seasons? How much of that outcome depends on role and availability?
- Which minor leaguers are likely to arrive, when, and with what distribution of MLB
  workload and performance? How do promotions and new evidence change that assessment?
- How does a lineup match a starter's arsenal and the available bullpen? What happens
  if the lineup, starter, park, or player role changes?
- What are a team's remaining-season and next-season win distributions and postseason
  chances? How does its organizational pipeline alter longer-term roster scenarios?
- Has each forecast method actually beaten its baseline on unseen, eligible data?

Default interpretation: a personal, local analyst application; numerical/statistical
models; no mandatory paid data or LLM runtime. This kit includes a usable application,
not just scripts and reports. A broad scope is delivered in increments, not an unlimited
promise to ingest every website or predict every baseball outcome.

## Existing evidence and migration constraints

Inspection found nine Python analysis scripts, Rangers/Globe Life reports, approximately
414 MB of raw snapshots and 6.7 MB of processed data, and 105 tracked data files. There is
no packaged application, dependency lock, test suite, or service in the current checkout.
The stored manifest records a Statcast exclusive cutoff of `2026-07-10`; it is not a
September 4 refresh. Existing fetches have Rangers identifiers and ad hoc source/cache
logic, and analysis scripts share functions through the script collection.

The unfinished `tasks/kits/minor-league-mlb-projection-platform/PLAN.md` is preserved as
prior work. This new kit supersedes its scope: pitchers, mature MLB players, matchups,
platoons, and a usable application are included. Do not execute both kits. Do not reuse
its stale pricing table or its requirement that learned models must win to finish.

Read-only references inspected:

- `../cowboys-ai/README.md`, `pyproject.toml`, and `tasks/kits/cowboys-platform/PLAN.md`:
  league-wide engine, layered dependencies, reproducible forecasts, independent evaluation.
- `../mavericks-ai/README.md` and `pyproject.toml`: shared substrate, professional/minor
  analogue domains plus a bridge, derived rates, and explicit reports of baseline losses.

Transfer those engineering principles, not football/basketball formulas, model results,
old agent instructions, betting features, or dependency versions. Neither reference repo
may be changed or imported at runtime. Preserve legacy scripts/reports/data and user work;
add an opt-in compatibility path before changing any legacy refresh behavior. Ignore new
lake/model artifacts, but do not rewrite history or silently remove already tracked data.

## Definition of done and staged delivery

Each milestone is independently useful. Later work must not hide an earlier working release.

| Milestone | Phases | User-visible result |
|---|---|---|
| M1: League explorer | 1–3 | All MLB organizations, affiliate/player timelines, sortable analysis, park/split reports, source and coverage badges; Rangers regression comparison |
| M2: Honest annual projections | 4 | MLB hitter/pitcher skill and workload baselines, rest-of-season and next-season output, held-out evaluation |
| M3: Development and career outlook | 5–6 | MiLB arrival and translations for both player types, 1–5 year distributions, coverage-gated tracking challengers |
| M4: Matchup and roster lab | 7–8 | Pregame player/team distributions, platoon comparisons, lineup scenarios, season simulation, longer-term organizational scenarios |
| M5: Supported local application | 9–10 | Integrated app, reproducible exports, all-organization backfills and incremental refresh, independent release evidence, recovery/runbooks |

Completion requires:

1. Effective-dated identity/organization/affiliate/venue registries cover the MLB
   organizations discovered for the target season and their discoverable affiliated levels.
   The expected current league scope is 30 organizations; missing organization ingestion
   is a failed all-league release, not an empty team silently omitted.
2. MLB baseline results are available for every eligible hitter and pitcher. Every known
   minor leaguer is listed with either a forecast or an explicit evidence/eligibility reason.
   Complex/DSL and other sparse records remain visible with broad priors or no estimate.
3. MLB annual and 1–5 year player forecasts include skill, playing time, probability of no
   MLB workload, uncertainty, cutoff, model/version, and evaluation status. Under this
   planning date, 2026 means incomplete-season/remaining-season and 2027 means next season;
   actual execution derives seasons from its explicit cutoff and season registry.
4. Arrival forecasts at 12/24/36 months, role transitions, development evidence and
   calendar-window MLB outcomes are evaluated with censoring and selection handled.
5. Matchup/platoon output uses shrunk handedness and arsenal effects, explicit lineup and
   bullpen assumptions, and game-state-coherent simulation. Direct batter/pitcher history
   alone never drives a confident recommendation.
6. All published numbers trace to source manifests or a versioned model/scenario. Missing
   means missing; model estimates, observed results, and hypothetical scenarios are distinct.
7. Temporal evaluations, baseline comparisons, calibration/interval diagnostics, cohort
   counts, leakage tests, and frozen release decisions are generated from stored artifacts.
   A valid baseline remains the champion when a challenger fails or evidence is insufficient.
8. The local UI supports team/affiliate/player search, comparisons, forecasts, development,
   park and matchup/platoon analysis, scenario editing, evidence, exports, and data health.
9. Offline tests prove identity, time, counts, storage, APIs, simulator invariants, and app
   behavior. Real-data validation is separately required; passing synthetic tests alone
   cannot label a model validated or declare all-team ingestion complete.
10. A restartable all-organization refresh publishes an atomic snapshot; interrupted runs
    cannot replace the last good release. Backup/restore and clean local setup are verified.

## Architecture decisions

### D1. A local modular monolith with tested boundaries

Use one Python distribution with these import packages:

```text
baseball_core       contracts, identities, time, storage, transport, metrics primitives
mlb_engine          MLB ingestion and descriptive domain analysis; imports core only
milb_engine         MiLB ingestion and descriptive domain analysis; imports core only
development_bridge  cross-level translations and arrival priors; imports core/mlb/milb
baseball_forecast   player, career, matchup and season models; may consume bridge artifacts
baseball_app        CLI, query service, FastAPI and Streamlit; orchestrates lower layers
```

No lower layer imports the app; core imports no domain; mlb/milb do not import one another
or the bridge. Forecast depends on typed, versioned bridge priors rather than invoking a
training job while serving a prediction. Enforce the import graph in tests. Use a `baseball`
CLI and equivalent `python -m baseball_app` entry point. Independent model artifacts and
domain interfaces permit later extraction without starting with microservices.

### D2. Immutable source history and published analytical snapshots

Use immutable compressed source responses with metadata; normalized Parquet datasets;
DuckDB for analytical queries; and a small SQLite job/manifest ledger. One writer owns
each catalog. Streamlit/FastAPI readers open immutable published snapshots read-only.
An atomic release pointer selects the complete data/model snapshot; failed candidate
builds leave that pointer untouched. Avoid concurrent writes to a shared DuckDB file.

Raw partitions follow source/season/level/game-date, not organization: a game includes
two teams and traded players move. Deduplicate game/PA/pitch keys before organizational
views. Add S3-compatible storage through a storage interface only after local semantics
and a measured storage need are demonstrated. Local filesystem remains the required path.
No mandatory cloud account, distributed scheduler, GPU, or model-tracking service.

### D3. A real analyst application, progressively delivered

Choose Streamlit for the local interactive analyst UI and FastAPI for stable query/export
interfaces. The UI and HTTP layer use the same typed read service; the UI does not make
HTTP loopback calls for internal calculations. Filtering never triggers raw ingestion or
retraining. Background jobs have progress, last-good results, and explicit failure states.

Use sortable tables, linked player histories, rate/sample/coverage displays, spray/park
charts, distributions, comparisons and editable roster scenarios. Every page carries the
same as-of/snapshot context. Saved watchlists and scenarios are local analyst state, not
edits to source tables. A custom consumer frontend/public hosting is a later product choice.

### D4. Shared statistical foundations, distinct target families

Use count/exposure-aware empirical Bayes and recency/age baselines first, then regularized
models and gradient boosting as challengers. Dependencies are pinned and locked at
implementation time; do not copy unrelated repositories' versions. Keep computation CPU
capable and reproducible. An LLM is not responsible for projections, arithmetic, or labels.

Feature families: count-based results; skill and contact/discipline; pitch arsenal and
command proxies; age/development; level/league/park/era; role and workload; public roster
availability; rest/travel; defense/catching/running where covered. Universal features are
required, tracking/scouting/weather are optional enhancements with explicit coverage.

### D5. Training population precedes the Rangers demonstration

Build league-wide identity and MLB/MiLB aggregate ingestion early. Pilot physical pipelines
on Rangers plus a contrasting organization selected from affiliation/coverage evidence,
but fit scientific models on cross-organization cohorts. Do not claim a Rangers-trained
projection generalizes to MLB. Scale pitch backfills incrementally after aggregate utility.
Historical targets: aim for MLB event/summary history from 2010, MLB tracking from 2015,
and MiLB aggregate history from 2010 where actually available. These are requested windows,
not established source guarantees. Source audit pins realized windows and gaps by dataset.
T18 materializes the preregistered universal training cohorts before baseline/development
modeling. T28/T29 and T34 establish tracking and pregame cohort readiness before their
dependent fits. T46 completes the broader historical archive; it is not the first chance
to acquire data that earlier tasks already need for genuine model evaluation.

### D6. Baseline retention is the scientific release policy

A model with valid contracts can be published as research even when it loses. The user
application defaults to the verified champion, including a simple baseline. Never tune
on a final holdout, lower a gate to make work pass, or guarantee predictive superiority.
Architecture/test completion and measured forecast usefulness are separate verdicts.

## Data acquisition portfolio

Evidence checked during planning on 2026-09-04. A website's visible data is not evidence
of a stable bulk API, archived issue-time history, or redistribution rights. T02 records
each adapter's exact endpoints, access method, source policy, tested coverage and fallback.
No access purchase, credential setup, subscription, or broad historical download occurs
in this planning turn. Source discovery is continuous but admission is deliberate:
unique information, identity/time quality, permission, reproducibility, and measured uplift.

| Source family | Intended contribution | Admission and limitations | Evidence |
|---|---|---|---|
| MLB StatsAPI / official MLB and MiLB | People, teams/leagues, schedules, box scores, play events, roster/transaction history, public availability | Primary candidate; accessible first-party endpoints but not a promised public SLA. Probe season/level/history and issue-time support; archive corrections | [Sports registry endpoint](https://statsapi.mlb.com/api/v1/sports) |
| Baseball Savant MLB | Pitches, contact, arsenal, tracking, fielding/running, park context | Primary tracking candidate; feature/season schema drift and tracked-vs-estimated observations recorded | [CSV data dictionary](https://baseballsavant.mlb.com/csv-docs) |
| Baseball Savant MiLB | Covered minor-league pitches/contact and opponent context | Public listing: all AAA from 2023, PCL and Charlotte home games in 2022, FSL from 2021. Audit each park/season; never infer full-minors coverage | [Minor League search](https://baseballsavant.mlb.com/statcast-search-minors) |
| Retrosheet | Historical MLB play-by-play, substitutions, lineups, schedules and independent reconciliation | Versioned bulk files, source attribution/use notice and missing/reconstructed-event flags; not a live MiLB feed | [Event files](https://www.retrosheet.org/game.htm) |
| Chadwick register | MLBAM/FanGraphs/Retrosheet/Baseball-Reference crosswalks | Pin revision; public updates can lag; use durable UUID, never assume short key is immutable | [Register and license](https://github.com/chadwickbureau/register/blob/master/README.md) |
| FanGraphs leaders / THE BOARD / projections | Advanced totals, splits, park/league context, prospect/scouting and projection benchmarks | Optional permitted exports/licensed adapter; do not make existing undocumented endpoint calls a guaranteed platform dependency; keep provider methodology separate | [FanGraphs](https://www.fangraphs.com/), [minor-league feature description](https://blogs.fangraphs.com/instagraphs/weve-added-stat-filters-to-the-minor-league-leaderboards/) |
| SABR/Lahman | Long historical season totals and identity sanity checks | Optional versioned historical baseline; validate current dataset license/coverage, no substitute for recent MiLB detail | [Dataset](https://sabr.org/lahman-database/) |
| MLB Pipeline | Published prospect context | Optional dated context, not outcome truth | [Prospects](https://www.mlb.com/milb/prospects) |
| Baseball America | Prospect grades and potentially broader lower-minors tracking | Candidate licensed enhancement; broader advertised information does not establish machine-readable export rights or availability | [Grades/risk definition](https://www.baseballamerica.com/stories/explaining-baseball-americas-updated-mlb-prospect-grades-risk-system/), [broader tracking example](https://www.baseballamerica.com/stories/roboscouts-top-fantasy-prospects-at-every-level-on-may-11-2025/) |
| Baseball Prospectus / other projection providers | Optional independent forecast benchmark and development context | Research candidate only; confirm product, historical vintages, machine-use rights and coverage in source audit before proposing integration | Unverified during this planning pass; no access assumption |
| Sports Reference / Stathead | Possible historical comparison via licensed data | Exclude automated site scraping as a dependency; use only an explicitly permitted data path | [Data-use policy](https://www.sports-reference.com/data_use.html) |
| Open-Meteo / first-party venue information | Issued forecast weather, park geometry and roof scenarios | Use issued-run archives for pregame tests, not stitched historical weather; roof state unknown until evidence available | [Historical vs issued-run distinctions](https://open-meteo.com/en/docs/historical-forecast-api) |
| Licensed vendor feed, e.g. Sportradar | Optional stable delivery, status/lineups/change feeds | Evaluate only if public stack has a demonstrated gap; validate MiLB scope rather than inferring it from MLB roster coverage | [MLB full-roster scope](https://developer.sportradar.com/sportradar-updates/changelog/mlb-api-full-roster-endpoint) |

An endpoint-specific policy record governs throttle, bounded retry/backoff, Retry-After,
redirect validation, payload limits, cache/revision behavior, and stop-on-denial. Do not
rotate identities or bypass access controls. Optional unavailable sources disable their
features and show gaps; they do not block the baseline stack. If required history cannot
be obtained permissibly, the affected empirical release is incomplete with a concrete gap
report; fixtures do not substitute for production evidence.

## Canonical contracts

### C1. Identity and grain

Use internal stable `person_id`; MLBAM is the preferred external identity for modern
MLB/MiLB, not a prerequisite that drops historic/unresolved people. Crosswalk rows carry
provider, external ID, validity range, match method/confidence, source revision, and review
state. No name-only automatic merges. Preserve names/diacritics; quarantine conflicts.
Two-way players retain one person with multiple roles. Organization, playing team,
affiliate, level, league, venue, and franchise are separate effective-dated entities.

Tables specify grain and uniqueness: `person`, `external_id`, `team_affiliation`,
`roster_event`, `game`, `team_game`, `player_game_batting`, `player_game_pitching`,
`plate_appearance`, `pitch`, `tracking_observation`, `coverage`, `source_snapshot`,
`feature_snapshot`, `label`, `model_release`, `forecast`, `scenario`, `evaluation`.
Use source game IDs plus explicit crosswalks; do not deduplicate games by date/team alone
(doubleheaders and suspended games). Preserve official start, segment/resumption times,
scheduled time, completion, game type and timezone.

### C2. Time and evidence eligibility

Every observation includes event/effective time, source-published/available time when
known, retrieved time, revision/hash, and availability provenance. UTC decision cutoffs
are exact instants. Event time <= cutoff is necessary, not sufficient for features:
available_at must also be <= cutoff. Unknown publication time is not backdated to game
time. Immutable forecasts store precisely which inputs were eligible at issuance.

Distinguish strict as-issued forecasts/evaluations from retrospective historical
reconstructions. Older final box scores may support labeled retrospective skill research;
they do not prove knowledge of pregame lineups/injuries/weather or unrevised statistics.
Forecast publication freezes model weights and their fit/calibration cutoffs too.
Reject future labels, postgame win/run values, days-until-next-game, final-season context
or opponent future usage from pregame features. Treat published xStats/projections with
unknown historical fit windows as retrospective descriptors unless safe vintage is proved.

### C3. Counts, units and definitions

Store primitive counts and exposures; derive rates with explicit zero-denominator nulls.
Store pitching workload as integer outs, not decimal innings (`5.2` means 17 outs).
Pitch counts, swing counts, batted-ball counts and PA are different denominators. Align
intentional walks, sacrifices, interference and other PA outcomes to versioned definitions.
Retain reported provider metrics as attributed values, not canonical interchangeable WAR,
wRC+, xERA or Stuff+. A local normalized metric gets its own method/version label.

Map coordinate conventions and units explicitly. Savant currently documents 2026 changes
from front-of-plate to middle-of-plate location and ABS strike-zone definitions; tests
must prevent silently blending those with prior-season definitions. A measurement-era
dimension also handles tracking-system, ball, rules and classification changes.

### C4. Missingness and coverage

Missing, structurally unavailable, denied, delayed, not applicable, and measured zero are
distinct. Track eligible and observed denominators by source/season/park/level/metric,
plus measured versus provider-estimated tracking where distinguishable. Enabling a
tracking lane requires a versioned coverage/sample rule and overlapping-cohort evidence.
Never fill absent spin/bat speed/EV with zero, pool sparse DSL metrics with AAA percentiles,
or rank unobserved players as worst. Every score reports the lane used and its reason.

### C5. Forecast schema and meanings

All forecasts identify person/team/game, cutoff, target interval, horizon, exposure,
conditionality, probability distribution or sampled artifact, quantiles, model, lineage,
assumptions/scenario, freshness, and validation state. Separate actual-to-date, remaining,
and projected full-season totals. Conditional rate quantiles are null when workload is
zero, while count draws include the zero-workload mass.

Primary MLB hitter outputs: PA and primitive batting counts, K/BB and contact-outcome
rates, AVG/OBP/SLG/wOBA with named weights/context, counting outcomes including HR and
running contribution where supported. Primary pitcher outputs: role probabilities,
appearances/starts, outs/BF, K/BB/HR/H/ER, rate distributions and a defined fielding-
independent benchmark. Saves, wins and RBI/runs are team/usage-dependent simulation
outputs, not pure talent predictions. Defensive/catching/running analysis is included
where evidence exists; no unsupported total-WAR promise.

Primary MiLB outputs: arrival by 12/24/36 months, time-to-arrival distribution with
censoring, probability of calendar-window MLB participation, workload including zero,
and conditional skill. First-200/600 PA or first-N BF outcomes are optional diagnostics
with attainment/selection labels; they cannot be the primary unconditional performance
claim. Released/inactive status is not assumed to be permanent career exit.

### C6. Park, league, role and development

Fit shrunk league/level/park/era adjustments on training data only; account for
opponent quality and schedule mix. Broad park effects and per-event weather corrections
must not double-count the same effect. Carry suppression is an association conditional
on observed EV/LA/direction/opponent mix, not proof a roof/park caused a hitter's decline.
Track park configurations, renovations, relocations, neutral venues and roof uncertainty.

Use age as of cutoff, exposure, level transitions, repeated levels, prospect maturation,
and role transitions. Historical MiLB gaps, the canceled 2020 affiliated season, 2021
reorganization and later rule/measurement changes are explicit era features/coverage
states; never infer a player's decline from absence of a league's games.

### C7. Skill, workload and trajectories

Separate latent skill from participation/availability, workload, role and context.
Project hitters and pitchers with distinct likelihoods and aging curves. Starter/reliever,
two-way and position/defensive transitions are possible paths. Public injury-list status
can inform availability; the product does not diagnose injuries or infer private medicine.

Generate correlated 1–5 year paths with player effects, aging/development uncertainty,
attrition/re-entry and role/workload uncertainty, not a fixed yearly multiplier. Show
team-neutral player skill separately from team-context production. Multi-year totals
come from joint paths, not sums of independently selected percentiles.

### C8. Matchups, platoons and simulation

Start with pooled player skill plus shrunk batter/pitcher handedness effects, estimated
opponent arsenal, park and measured pregame information. Use direct head-to-head history
only as a small, regularized optional effect; display its sample size. Switch hitters use
actual eligible batting side. Fit matchup effects on historical opportunity sets, with
clear observational limits: a suggested lineup's causal improvement is not established
by a better fit to the manager's chosen historical lineups.

Model full PA outcome probabilities and base/out transitions. Games include starter
workload, times-through-order, bullpen availability and substitutions, defensive lineup,
home/walk-off logic, postponed/suspended games and season/game-type rules. Unsupported
rare event/rule cases fail with an explicit reason. Opponent batting/pitching events
and team/player totals reconcile within each simulated game.

Freeze probable/confirmed lineup and weather issuance timestamps. When unavailable,
use a roster/usage-derived mixture and a labeled weather/roof scenario. A confirmed-lineup
forecast is a different evaluation product from a day-ahead lineup-unknown forecast.
Lineup/platoon comparisons enforce roster, position, bench, DH, two-way, workload and
applicable substitution constraints; they are hypothetical scenarios unless causal
evidence is separately established. Use common random numbers for paired comparisons.
Select lineups using a search simulation stream, then freeze the selected scenario and
estimate its reported advantage on fresh paired draws independent of that search. Report
Monte Carlo error separately from model uncertainty; selecting the luckiest simulation
result cannot justify a claimed lineup improvement.

### C9. Team aggregation and seasons

Allocate coherent team PA/outs/starts and roles, with anonymous replacement opportunity
for unknown future roster members. Aggregate probabilities from shared player/team draws;
do not sum independent player point forecasts into impossible workloads. Remaining-season
simulations fix completed results and simulate only the remaining eligible schedule.
Season formats, tie-breaks and postseason brackets are effective-dated configuration
verified against authoritative rules during implementation, not copied from memory.

If a future schedule is unpublished, next-season simulations use a labeled schedule
scenario; they never display invented fixtures as official. Years 2–5 team output is
roster/development/league-strength scenarios with explicit retention/replacement and
schedule assumptions. It is not a confident forecast of unspecified future acquisitions.

## Evaluation and release contract

T17 preregisters datasets, cutoffs, metric definitions, practical margins, minimum cohort
sizes and uncertainty procedures before fitting challengers. Define targets separately
for preseason, remaining-season, day-ahead and confirmed-lineup forecasts.

- Use expanding/rolling temporal folds and mature labels. For horizon H, every training
  row's entire target or censoring interval must be observable by the fit cutoff; purge
  overlap. Reserve the most recent fully mature eligible holdout, not incomplete 2026
  season outcomes or unobserved 5-year futures.
- In the realistic production evaluation, returning players may occur in earlier training
  years and later test years without future features/labels. Separately run player-disjoint
  cold-start/prospect evaluation and organization holdouts. Do not conflate these questions.
- Tune preprocessing, park/league translations, calibration and interval methods only on
  training/validation. Never use final holdout to choose routes, thresholds or features.
- Compare against league/age/level priors, recency/shrinkage skill baselines, simple workload
  baselines, and a team/game strength baseline. External published projections are optional
  benchmarks only with archived issuance and permissions; never require unavailable feeds.
- Workload/counts: MAE, bias, proper distribution scores and interval coverage/sharpness;
  rates: exposure-weighted and player-weighted errors; games/arrival: log loss, Brier,
  calibration with bin counts and uncertainty. Survival requires censor-aware scores and
  competing/temporary status treatment. Career scores report each horizon separately.
- Assess outcomes by age, level, era, handedness, role, workload and tracking availability.
  Cluster resampling at the correct dependency unit (player for career, game or season
  blocks for team/event evaluation); report uncertainty of metric differences.
- A challenger becomes champion only if its preregistered paired improvement clears
  uncertainty/practical margins, calibration is acceptable and supported subgroups avoid
  material regression. Otherwise retain baseline. Sparse groups are `insufficient_evidence`,
  never waived, silently excluded or declared winners.
- Interval validation includes nominal 50/80/95% bands and empirical coverage/width with
  sample uncertainty. Validate multi-year trajectory and aggregate-season coherence.
  Do not mechanically force every individual long-horizon interval to widen.

Hard release blockers: time leakage; conflicting identity attached to a forecast;
duplicate counting; false source/model lineage; impossible simulation totals; unsupported
data presented as observed; invalid as-issued claim; failed atomic publication/recovery.
Data gates enumerate failures and their denominators per organization/level/year rather
than hiding them in an aggregate completeness percentage. Optional-feature absence alone
is not a blocker if fallback behavior is tested and visible.

## Specialist roles and execution rules

There are **14 responsibility roles**, not 14 always-running agents. Team packages, model
tiers and agent roles are different concepts. Role instructions are embedded in each
self-contained task brief; the executor must not collapse all work into one implementer
and self-review it. Astra owns this planning review; implementation uses the task pins.

| Role | Owns | Required handoff |
|---|---|---|
| Architect (Astra planning) | Scope, boundaries, cross-domain decisions | This plan, task graph, resolved architecture findings |
| Data-source scout | Endpoint/rights/coverage admission and paid-data value | Source registry, evidence, gaps and allowed fallback |
| Platform engineer | Packaging, storage/time contracts, layer boundaries | Tested substrate and stable interfaces |
| Data engineer | Adapters, backfills, revisions, reconciliation | Reproducible source/normalized snapshots |
| Identity steward | People/teams/affiliates and roster histories | Dated crosswalks, quarantine, resolution evidence |
| Baseball analyst | Count semantics, parks/leagues/eras and legacy regression | Reconciled descriptive metrics and context methods |
| Hitting modeler | Hitter skill and tracking challengers | Models, feature definitions and held-out results |
| Pitching modeler | Pitcher skill, workload/roles and arsenal challengers | Models with outs/BF semantics and role diagnostics |
| Development modeler | Translations, arrival, career and multi-year paths | Censor-safe labels, priors and development evaluations |
| Simulation engineer | PA/game/season/lineup/roster scenarios | Coherent distributions, rule invariants and validation |
| Product engineer | Shared query service, API and analyst UX | Tested user journeys, uncertainty/evidence surfaces |
| Independent test author | Frozen fixtures, adversarial cases and preregistered evaluation | Independent expected outcomes, negative-control evidence |
| Independent red team | Phase/release audits and scientific claim review | Reproductions, severity, release verdict and regression tests |
| Release engineer | Orchestration, CI, backup/recovery and runbooks | Repeatable refresh/release and measured local footprint |

Audit tasks run in a fresh context separate from the relevant implementer. Reviewers may
add failing regression cases but must not weaken acceptance or fix production code while
approving their own fix; return fixes to the owning role and re-audit. The independent
test author establishes hand-calculated fixtures before core/model implementations.

Dispatch tasks sequentially by default, respecting `depends`. `independent: yes` means
no prerequisites, not a license to ignore other dependency lines. Optional parallel work
requires satisfied dependencies and disjoint ownership; shared schema/lockfile changes
remain serialized. Use available runtime slots, not the number of responsibility roles.
The current local runtime has four agent slots, so it cannot run all roles concurrently.

The installed driver was inspected: it parses task model/status/dependencies and the
first bash fence after `**Verify.**`, and dispatches sequentially. It does not automatically
interpret a custom specialist `role` field. Therefore every role and handoff is in the
**Brief** that it does pass. Use the native execute skill's documented task workflow;
do not invent custom `--role data-engineer` support or create deprecated prompt aliases.
Its internal legacy preamble loader is a compatibility detail, not a new workflow source.

Verification commands in TASKS.md are for execution after the task creates their targets;
they have not been run against this currently unbuilt application. Verifiers run offline,
never invoke Codex, never train/fetch implicitly, and must fail on missing required inputs,
empty evaluations or absent tests. Code tests use temporary stores. Explicit data runs
save manifests and evidence separately; verifiers inspect these with `--require-real`.

## Model routing record

ChatGPT authentication was observed locally (no credential contents exposed). This is a
usage-limited subscription run. Pricing came from the installed plugin's
`data/pricing.codex.json`, cached 2026-08-11, via `codex_pricing.py models --profile XL`.

| Candidate | Relative burn index | XL API-equivalent proxy, not a bill | Planning/build use |
|---|---:|---:|---|
| Luna / cheap | 1.0x | $0.2040 | Mechanical work only; not suitable for the scientific architecture |
| Terra / mid | 10.0x | $2.0400 | Bounded implementation after interfaces/acceptance are fixed |
| Sol / strong or frontier resolution | 25.0x | $5.1000 | Cross-cutting data/model work and independent audits |
| Astra / user-requested planning | Unavailable | Unavailable | Dedicated planning review used through the app's supported Astra runtime |

These are one hypothetical XL-profile call, not a total build estimate, wall-time forecast
or conversion to subscription quota. Cache/token assumptions and actual task sizes vary.
The installed pricing roster has no Astra entry; do not substitute Sol's rate for it or
edit shared pricing to make an estimate appear. The app's available model metadata,
not a remembered price/model mapping, supplied the Astra planning dispatch identifier.

The corresponding one-shot planning command is:

```bash
codex exec "Read the architect skill and inspect rangers-ai; produce only the MLB analysis execution kit." --model gpt-6-astra --sandbox workspace-write
```

This is a reproducible equivalent, not an instruction to launch a duplicate planning run.
Planning used the app's Astra subagent. Build tasks pin `mid` or `strong`; the current
pricing roster resolves an unpopulated strong tier upward to Sol. Each task records why
its pin is needed. Re-run native route with the then-current pricing data before execution;
if a model is unavailable, resolve through the supported roster instead of guessing.
The skill's tier format is intentionally independent of the number of specialist roles.

## Scope fence and risks

Included: MLB plus affiliated domestic/complex/DSL minors where evidence permits;
public transaction/availability context; hitters, pitchers, defense/catching/running
analysis; development; forecasting; lineup/platoon scenarios; local analyst application.

Deferred: NCAA/high-school scouting pipelines, NPB/KBO/independent-league modeling beyond
identity placeholders, private biomechanics/medical inference, video/computer-vision
ingestion, betting/bankroll/live trading, financial contract/trade valuation, pitch-by-pitch
live prediction, hosted multi-user operations, and natural-language generative assistants.
These can be future kits; none is a hidden prerequisite for the requested baseball product.

| Risk | Tripwire | Response |
|---|---|---|
| Scope becomes endless | New source/model lacks a defined product question or evaluation | Put it in backlog; finish the current milestone |
| Public MiLB history insufficient | No mature labels for a target/level/horizon | Publish gap and broad baseline/research status, not invented accuracy |
| Tracking provenance drifts | Measurement definition changes without schema/era change | Quarantine new feature lane and preserve universal forecasts |
| Selection/leakage | Final roster, future PA attainment, or post-cutoff labels enter training | Block release, repair upstream contract, rerun affected evaluations |
| Duplicate/different-provider totals | All-team fetch multiplies events or provider metrics silently mix | Reconcile on canonical grain, record disagreements and source precedence |
| Optimizer exploits uncertainty | Best lineup depends on tiny splits or infeasible roles | Shrink effects, enforce constraints, show paired uncertainty and observational limits |
| False long-term precision | Future team/role/playing time silently held fixed | Expose explicit scenarios and joint trajectory distributions |
| Laptop cannot sustain full refresh | Measured resource budget exceeded or partial publication | Resume bounded partitions, compact data, retain last-good snapshot |
| Model misses baseline | Held-out comparison is tied/lost | Keep baseline champion; report challenger result honestly |

No commits, pushes, history rewrites, external repo changes, provider purchases, or
deployment are part of the architect output. The two new kit files are the deliverable.
