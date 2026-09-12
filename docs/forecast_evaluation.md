# Forecast evaluation preregistration

T17 freezes the evaluation rules before any challenger is trained. The machine-readable
contract is `config/evaluation/forecast_preregistration.v1.json`; later model and evaluation
artifacts must embed its canonical SHA-256. Changing a threshold, cohort, horizon, metric,
or holdout creates a new version and hash rather than rewriting this file.

The admitted T11 evidence is deliberately narrow: MLB games from July 7–13, 2025, one
MiLB schedule day on July 10, 2025, and six historical MLB games from July 8–14, 2019.
It is useful for pipeline tests only. It is retrospective, not proof of full-season,
mature-career, or strict as-issued forecast readiness.

The preregistration contains one spec for each concrete horizon, and each spec owns exactly
one tuning development fold and one untouched final fold. The final outcomes all end in
2025: 12 months/year 1 uses 2025; 24 months/year 2 uses 2024–2025; 36 months/year 3 uses
2023–2025; year 4 uses 2022–2025; and year 5 uses 2021–2025. Their corresponding development
outcomes are 2020, 2019–2020, 2018–2020, 2017–2020, and 2016–2020. This freezes the shared
selection recipe before the earliest final outcome in 2021. Later horizon-specific fits are
automatic preregistered refits; prior final outcomes cannot be used to retune the recipe.

The preregistration requests universal annual MLB/MiLB cohorts from 2010–2025 where the
admitted sources actually provide them. T18 must acquire those cohorts, publish a readiness
manifest with requested and observed windows, and leave gaps explicit. The 2025 annual
holdout cannot be scored until its complete-season follow-up is present. Arrival and career
cohorts use earlier entry years so 36-month and five-year labels can mature. T34 separately
owns issued pregame history. Unknown publication times may support labeled retrospective
research but can never be backdated into strict as-issued evidence.

The 2020 MiLB season is a structural absence. T18 must describe the population and support
gap from prior roster/participant evidence and must not fabricate new 2020 MiLB entrants.
A particular cohort may remain unsupported after acquisition; readiness is an evidence
finding, not a promise that every requested lane will become usable.

`pending_prerequisite` is conditional: a separately hashed, independently verified T18
readiness manifest unlocks only the named spec IDs and observed row counts while the
preregistration hash stays unchanged. The readiness-manifest hash and preregistration hash
identify different artifacts and are never substituted for one another.

Model fit time and forecast issuance time are separate. Annual remaining-season and game
forecasts use event-relative issuance semantics while their model fit remains bound to the
exact final fold. Every release artifact must match its spec, fold, concrete horizon, model-fit
cutoff, source snapshot hash, cohort bytes, and canonical replay-input bytes. The public builder
accepts typed training and evaluation rows, runs the temporal/vintage/population split guard,
aligns outcomes and predictions to those rows, and derives the dependency cluster from player,
game, season, or organization identity. Callers cannot supply cluster IDs. Every eligible row
must carry every subgroup field, using an explicit `unknown` category where needed, and the
artifact retains per-category support and score evidence. The public loader repeats the guards,
recomputes the full artifact from those inputs, and rejects altered summaries.

All comparisons are paired on identical ordered row IDs. Resampling uses the dependency
unit fixed per spec: player for player/career outcomes, game for game outcomes, and season
or organization only when declared. Positive normalized improvement means the challenger
has lower loss than the baseline. Promotion requires the full confidence interval to clear
the practical margin, acceptable calibration, and no material supported-subgroup regression.
Sparse evidence returns `insufficient_support`; a tie or loss retains the baseline.
Nonadditive statistics are recomputed inside every sampled cluster block: absolute bias is
`abs(mean(predicted - actual))`, while exposure-weighted MAE recomputes both weighted
numerator and denominator. It is invalid to average per-row surrogates for either metric.

Calibration uses fixed probability bins and whole-cluster bootstrap 95% intervals. A bin
passes only when its entire interval lies inside the frozen tolerance, regresses when the
interval lies entirely outside, and is otherwise insufficient support. Survival uses the same
policy on IPCW contributions while retaining known early censoring rows in the denominator.
Continuous interval calibration derives central 50/80/95 bands from predictive samples and
compares observed coverage with attainable empirical interval mass, so discrete count ties are
not falsely judged against unattainable nominal mass. Coverage, width, support, cluster counts,
differences, and direct whole-cluster bootstrap intervals for observed coverage, predicted mass,
and mean width are retained in the artifact evidence. These intervals are nullable when frozen
support is insufficient; they are never reconstructed from the calibration-residual interval.

Career `year_k` is the cumulative outcome over exactly k consecutive seasons ending with
the frozen 2025 season; annual component scores remain separate. Thus year 5 covers
2021–2025, not six calendar years and not the sum of marginal quantiles.

Log loss preserves its proper boundary behavior, including infinite loss for a certain
wrong prediction. Empirical CRPS uses the exact empirical-distribution identity. Survival
Brier scoring is IPCW: actual identified training follow-up rows must exactly match the validated
training population and are hash-bound in the cohort manifest. The public builder fits the
Kaplan–Meier curve internally; no supplied curve or row-level censor weight is authoritative.
The curve is bound to the fold, fit cutoff, typed horizon, time unit, and training population
hash. The same per-row contributions and denominator are used overall, within
subgroups, and in cluster resampling. The method assumes independent censoring and rejects
horizons beyond training censoring support. At horizon `tau`, the frozen half-open convention is
`Y(tau) = I(T >= tau)`: events strictly before `tau` use `G(T-)`, while events or known censoring
at or after `tau` contribute the survivor loss using `G(tau-)`. Only censoring strictly before
`tau` is early censoring. A censoring curve may reach zero after `tau`; evaluation rejects it only
when a required `G(T-)` or `G(tau-)` lookup is zero. Censored
subjects are not silently relabeled as non-events. Interval diagnostics always report
50%, 80%, and 95% coverage and width.

Each training follow-up record carries an exact UTC origin and observed end. Its duration is
derived internally in the spec's physical time unit, its origin must equal the validated training target
start, and its observed end cannot exceed either that row's observable interval or the fit cutoff.
Evaluation event/censor durations likewise cannot exceed the typed holdout interval. Missing or
unknown follow-up remains ineligible rather than becoming a negative event.
Every non-game holdout row must use the target window's exact start and end, and its feature cutoff
cannot follow the frozen issuance cutoff. Game rows instead use their actual event interval inside
the declared season window and carry a typed scheduled-first-pitch timestamp. The day-ahead lane
requires the feature cutoff to equal exactly 24 hours before that timestamp. The confirmed-lineup
lane also carries the publication timestamp and requires the cutoff to equal it. T34 owns the exact
archived source proof for these timestamps.
Historical training labels retain the same calendar anchors and seasonal span as their selected
window. Survival follow-up ends are separate observations: they may end before or after the label
window, but must begin at the bound row origin and cannot pass the model-fit cutoff. Evaluation may
run only after the selected window's maturity time, with cohort follow-up complete through it.
The displayed 12/24/36-month lanes use exact calendar windows, while survival scoring uses their
preregistered day lengths (365, 731, and 1,096 days for these final windows, including the 2024
leap day). Windows are half-open `[target_start, mature_at)`; `target_end` is the final represented
instant. No artificial follow-up is added to make a row reach a nominal month count.

Method references: [Gneiting and Raftery (2007)](https://sites.stat.washington.edu/people/raftery/Research/PDF/Gneiting2007jasa.pdf) for proper scoring rules and [scikit-survival Brier score documentation](https://scikit-survival.readthedocs.io/en/stable/api/generated/sksurv.metrics.brier_score.html) for IPCW survival-score requirements.
