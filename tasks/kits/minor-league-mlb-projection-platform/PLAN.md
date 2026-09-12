# Minor League to MLB Projection Platform

## Goal

Expand the Rangers-focused hitting repository into a reproducible position-player projection platform that:

1. ingests every public minor-league observation available for a player as of a historical or current date;
2. predicts MLB arrival probability, time to debut, and conditional MLB offensive performance;
3. reports calibrated uncertainty and explains which evidence drove a projection;
4. proves the approach on the Texas Rangers organization;
5. onboards a deliberately different second organization without code forks; and
6. scales the same contracts, pipelines, and global models to all 30 MLB organizations.

This kit plans the work only. Execution tasks implement the system.

## Definition of Done

The program is done when all of the following are true:

- A canonical MLBAM-ID player timeline represents roster, affiliate, level, organization, transaction, and promotion history without point-in-time leakage.
- The Rangers organization includes Round Rock (Triple-A), Frisco (Double-A), Hub City (High-A), Hickory (Single-A), ACL Rangers, and both DSL Rangers clubs, with effective-dated affiliation metadata rather than hard-coded current names.
- Historical universal features exist for all covered position players; tracking-enhanced features exist only where public tracking coverage is real and measured.
- Public Minor League Statcast coverage limitations are first-class data, not silently imputed: all Triple-A from 2023 onward, selected 2022 coverage, and Florida State League from 2021 onward according to Baseball Savant.
- Training labels are point-in-time safe and include: MLB debut within 12/24/36 months, censored time to debut, and conditional first-200/first-600 MLB plate-appearance performance.
- Deterministic age/level/league/park-adjusted translations provide a baseline that learned models must beat in temporal backtests.
- A universal model scores every eligible player; a tracking-enhanced model is used only when coverage and sample thresholds are met.
- Rolling-origin backtests, player-grouped folds, organization holdouts, calibration plots, uncertainty coverage, and model cards are generated automatically.
- A Rangers dashboard exposes affiliate, player, projection, uncertainty, coverage, comparable-player, and model-explanation views.
- A second organization is onboarded through configuration and source data only. Any portability defect is fixed in shared code.
- All 30 organizations can be incrementally ingested and scored from one registry, with no per-team source fork.
- CI verifies contracts, point-in-time behavior, idempotency, model reproducibility, API contracts, and a small end-to-end fixture pipeline.
- Raw production-scale datasets and model binaries are not committed to Git. Git contains code, schemas, fixtures, reports, and manifests only.

## Product Questions

The first release answers these questions for position players:

- What is the probability this player reaches MLB within 12, 24, or 36 months?
- What is the expected time to MLB debut, including right-censored players?
- Conditional on reaching MLB, what are the expected wRC+ and wOBA over the first 200 and 600 plate appearances?
- What is the 50% and 80% prediction interval?
- Which features, translations, levels, parks, and recent changes drive the estimate?
- Is the player being scored by the universal model or the tracking-enhanced model, and why?
- How has the projection changed over time and after promotions?
- Which historical players are comparable using only information available at the same development stage?

## Explicit Scope Fence

### In scope

- Position players and offensive MLB outcomes.
- Public data from MLB StatsAPI, Baseball Savant Minor League Statcast, FanGraphs Minor League Leaderboards where terms and stability permit, and derived league/park context.
- Rangers pilot, one contrasting second organization, then all 30 organizations.
- Historical training cohorts and current-season incremental scoring.
- Internal analyst-facing API and dashboard.

### Out of scope for this kit

- Pitcher projections. A separate architecture brief is produced after the hitter platform passes audit.
- Injury prediction, medical inference, biomechanics, private TrackMan/Hawkeye feeds, and private scouting reports.
- Paywalled scouting grades as training labels or required features.
- Defensive WAR projection beyond coarse position/age context.
- Roster optimization, trade valuation, betting, salary arbitration, and transaction recommendations.
- A polished consumer product or native mobile application.
- Treating prospect-list rank as truth. Public prospect lists may be used only for qualitative sanity checks.

## Evidence and Data Constraints

- Official Rangers affiliates are discoverable from the Rangers affiliate page: https://www.mlb.com/rangers/prospects/stats/affiliates
- The current full-season ladder is Hickory, Hub City, Frisco, and Round Rock, with ACL and DSL clubs below it: https://www.mlb.com/rangers/news/featured/visit-lp-frans-stadium-home-of-the-hickory-crawdads
- Baseball Savant states that public Minor League Statcast tracking is available for all Triple-A games beginning in 2023, Pacific Coast League and Charlotte home games in 2022, and Florida State League games beginning in 2021: https://baseballsavant.mlb.com/statcast-search-minors
- FanGraphs provides organization- and level-filterable Minor League Leaderboards, but source stability and permitted automated use must be audited before making it a hard dependency: https://www.fangraphs.com/leaders/minor-league

The coverage consequence is fundamental: Round Rock receives public tracking coverage from 2023 onward, while Frisco, Hub City, and Hickory generally need universal non-tracking features. The system must never encode missing tracking rows as zero-quality contact.

## Architecture Decisions

### 1. Global platform, organization configuration

Do not clone the current Rangers scripts 30 times. Organization identity, affiliate history, venue, league, level, and source identifiers live in effective-dated configuration and canonical tables. Shared pipeline code accepts `organization_id`, season, and as-of date.

### 2. Python package instead of script collection

Move reusable code into `src/prospect_projection/` with modules for configuration, ingestion, contracts, storage, identity, features, labels, models, evaluation, service, and reporting. Keep thin commands in a Typer CLI named `prospectctl`.

### 3. Bronze, silver, and gold lakehouse

- Bronze: immutable source payloads plus request metadata, checksums, and retrieval timestamps.
- Silver: normalized Parquet tables with canonical IDs and typed contracts.
- Gold: point-in-time feature snapshots, labels, projections, explanations, and evaluation outputs.
- DuckDB: local catalog and analytical query engine over Parquet.
- S3-compatible storage through `fsspec`: production-scale backing store in the all-team phase.

Partition by source, season, organization, level, and date where appropriate. Never use filenames as the only lineage mechanism.

### 4. MLBAM ID is the canonical identity

Use MLBAM person ID as the primary key. Maintain source crosswalks, effective-dated organization assignments, name history, and unresolved-identity quarantine. Team IDs and affiliate relationships are also effective-dated because affiliations and classifications change.

### 5. Two feature/model lanes

- Universal lane: age relative to level, PA, K%, BB%, ISO, BABIP, batted-ball outcomes where available, handedness, position, league strength, park factors, promotion velocity, rolling trends, and translated performance.
- Tracking lane: EV distribution, launch-angle distribution, hard-hit/barrel/sweet-spot rates, bat speed where present, swing/whiff/contact/chase, pitch-type performance, directional contact, and coverage quality.

The tracking model estimates uplift over the universal model on overlapping cohorts. A deterministic routing policy chooses the model and emits a coverage badge.

### 6. Point-in-time snapshots

Every feature row has `as_of_date`, source cutoff, and lineage. Historical training snapshots are monthly plus promotion/transaction dates; current scoring uses the latest completed date. No feature may use a game, roster move, prospect grade, or MLB outcome after the snapshot.

### 7. Hurdle and survival formulation

Avoid survivorship bias by separating:

1. reach-MLB probability and censored time to debut;
2. conditional MLB performance after arrival.

Do not train one regression only on players who reached MLB and present it as an unconditional projection. Published outputs combine the stages explicitly.

### 8. Global models with context features

Train global cross-organization models with level, league, park, era, and organization context rather than 30 small team models. Team-specific displays are views over global projections. Organization holdouts test whether the model learned baseball relationships instead of team quirks.

### 9. Conservative model stack

- Baseline: empirical translations with hierarchical shrinkage plus regularized linear/logistic models.
- Learned tabular models: gradient-boosted trees for arrival and conditional performance.
- Survival: right-censor-aware time-to-debut model.
- Calibration: isotonic or Platt calibration selected only on validation folds.
- Uncertainty: quantile or conformal intervals evaluated on untouched temporal cohorts.

No deep-learning model is introduced unless the tabular stack reaches a documented ceiling and the added complexity wins out-of-time tests.

### 10. Thin service and analyst UI

Expose projections through a FastAPI query layer and a Streamlit analyst dashboard. Both use shared service functions and gold tables; neither reads ad hoc raw CSVs. This keeps presentation replaceable without coupling it to ingestion or training.

### 11. Reproducible artifacts

Each model release stores training cutoff, feature schema hash, code commit, data manifest IDs, hyperparameters, metrics, calibration object, uncertainty object, and routing policy. Re-running the same fixture inputs and seed must reproduce predictions within tolerance.

## Evaluation Contract

### Splits

- Rolling-origin seasons; never random row splits.
- Group by player so the same player cannot cross train and test within a fold.
- Hold out at least one complete organization during portability testing.
- Preserve a final untouched recent cohort for release decisions.

### Metrics

- Arrival: ROC-AUC, PR-AUC, log loss, Brier score, calibration intercept/slope, reliability by probability decile.
- Time to debut: concordance, integrated Brier score, calibration at 12/24/36 months.
- Conditional performance: MAE, RMSE, rank correlation, bias by level/age/position, and top-k precision.
- Intervals: empirical coverage and average width for 50% and 80% intervals.
- Product: projection freshness, identity resolution rate, feature coverage, and scoring latency.

### Release gates

- Learned arrival models must beat the deterministic baseline on Brier score in at least three of four completed temporal folds and cannot materially worsen calibration.
- Conditional performance models must beat the translated baseline on MAE in the aggregate and avoid a material regression in any well-sampled level cohort.
- Tracking-enhanced routing ships only if it produces measurable out-of-time uplift over the universal model on covered players.
- The second organization must run without organization-specific Python branches.
- No all-team release with unresolved identity rate above 0.5%, feature contract failures, or point-in-time leakage failures.

## Second-Organization Strategy

Do not preselect the second team by preference. Score candidate organizations after the Rangers pilot using:

- contrasting affiliate leagues and park environments;
- public tracking coverage overlap;
- historical MLB graduates for label maturity;
- identity and affiliation complexity;
- data completeness and source stability.

Select the organization that maximizes portability stress while retaining enough data to evaluate. Record the choice in an architecture decision record. Onboarding must be configuration-only before portability fixes; fixes then belong in shared code.

## All-Team Scaling Strategy

- Build an effective-dated registry for every organization, affiliate, league, level, and venue.
- Incrementally fetch only dates and entities beyond source watermarks.
- Keep immutable bronze payloads in object storage and compact normalized Parquet partitions.
- Train one global champion per target family, with organization holdouts and context features.
- Score current players by organization in parallel, then publish one versioned snapshot.
- Monitor source freshness, schema drift, population drift, calibration drift, coverage routing, and prediction stability.

## Risks and Tripwires

| Risk | Mitigation | Tripwire |
|---|---|---|
| Public tracking coverage is sparse | Universal and tracking lanes; explicit coverage table | Any uncovered player receives zero-filled tracking features |
| Source endpoints are undocumented or unstable | Bronze payloads, fixtures, adapters, retry/rate policies | Parser change without a schema/fixture test |
| Player identity errors | MLBAM primary key, quarantine, effective dates | Unresolved or conflicting identity rate >0.5% |
| Survivorship and right censoring | Hurdle plus survival formulation | Performance model is presented without reach probability |
| Point-in-time leakage | As-of joins and adversarial leakage tests | Future game or transaction appears in a snapshot |
| Park/league context distorts stats | Shrunk leave-one-out factors and translations | Raw league totals used as directly comparable features |
| Small samples create false precision | Minimum samples, shrinkage, intervals | Projection shown without sample/coverage badge |
| Organization overfit | Global model and organization holdout | Second-team performance collapses or needs a code fork |
| Git repository becomes a data store | Ignore lake/artifacts; commit fixtures/manifests only | Production raw data or model binary enters Git |
| Prospect rankings contaminate labels | Keep scouting ranks out of training | Public ranking used as outcome truth |

## Expected Repository Shape

```text
config/
  organizations/
  sources/
docs/
  architecture/
  model_cards/
src/prospect_projection/
  cli/
  config/
  contracts/
  ingest/
  storage/
  identity/
  context/
  features/
  labels/
  models/
  evaluation/
  service/
  reporting/
app/
  streamlit_app.py
tests/
  fixtures/
  contracts/
  ingestion/
  features/
  labels/
  models/
  api/
data/                 # small committed fixtures only
var/                  # ignored local DuckDB, lake, models, caches
```

## Model-Pin Economics

Pins use tier words so dispatch survives model-ID corrections. The pricing roster was read from `pricing.codex.json` on 2026-07-11. At the engine's default 80% cache-hit assumption:

| Profile / pin | Resolved model | API estimate | Use |
|---|---|---:|---|
| S / cheap | gpt-5.6-luna | $0.0352 | Mechanical selection/document task |
| M / mid | gpt-5.6-terra | $0.3300 | Moderate implementation |
| L / mid | gpt-5.6-terra | $0.8800 | Default multi-file lane |
| M / strong | gpt-5.6-sol | $0.6600 | Focused hard design/review |
| L / strong | gpt-5.6-sol | $1.7600 | Data contracts and complex features |
| XL / strong | gpt-5.6-sol | $5.1000 | Long model/data pipeline work |
| L / frontier | gpt-5.6-sol | $1.7600 | Independent leakage/portability audit |
| XL / frontier | gpt-5.6-sol | $5.1000 | Final model validation and all-team release |

Subscription runs are usage-limited rather than token-billed; the dollar figures are API-equivalent relative-burn estimates, not subscription bills.
