# Baseball descriptive analysis

T12 adds count-first descriptive analysis without changing the accepted T11
snapshots. `baseball_core.metrics` owns shared arithmetic,
`baseball_core.analysis` owns evidence-aware split aggregation, and
`baseball_core.comparables` owns cutoff-safe historical similarity. The domain
entry points are `mlb_engine.analysis.MlbAnalysisService` and
`milb_engine.analysis.MilbAnalysisService`.

## Count and metric contract

- Pitching workload is stored and added as integer outs. `outs_to_innings(17)`
  renders `5.2`; the rendered value is never used in arithmetic.
- Primitive counts are added before AVG, OBP, SLG, ERA, K%, BB%, HR%, fielding
  percentage, caught-stealing rate, or stolen-base success rate is calculated.
  Zero and missing denominators return null.
- Completed plate appearances distinguish hits, walks and intentional walks,
  HBP, strikeouts, sacrifices, interference, reached-on-error and other batter
  outs. Runner-only events are rejected as PA outcomes.
- `WobaWeights` must have a non-empty name and source, admitted season range,
  timezone-aware publication, availability, and `fit_through` timestamps
  vintage. A caller must provide an explicit UTC-comparable cutoff. Weights
  published or available after it, fit with later evidence, or outside the
  season range are rejected. Missing HBP or IBB makes local wOBA null. No
  default weights are embedded because the accepted source registry does not
  yet provide an attributed, issue-time-safe vintage of linear weights. The
  formula follows the named FanGraphs wOBA terms (uBB, HBP, 1B, 2B, 3B, HR;
  denominator AB + BB - IBB + HBP + SF).
- `LabeledMetric(namespace="provider", source=...)` retains provider WAR,
  wRC+ and xStat identity. Locally normalized metrics instead require a
  `method_version`; the namespaces cannot be exchanged.

## Splits and coverage

`SplitSpec` admits career (no season constraint), one or more seasons, inclusive
date windows, home/away, actual batter and pitcher hand, level, effective game
position, pitching/fielding role, and opponent. Counts from complementary
splits recover the unsplit line. Rates must never be averaged across splits.

The snapshot services derive official dates, home/away and opponents from
canonical games. Event timestamps remain separate cutoff evidence and never
replace the game's official date in date splits. Exact canonical-grain rows
repeated across overlapping snapshots are counted once; conflicting rows at
the same grain raise instead of selecting a revision. MLB hand splits use
completed PA rows and actual `bat_side` / `pitch_hand`.
MiLB hand splits remain unavailable without an admitted MiLB PA lane. A roster
position is not treated as evidence that a player fielded that position in a
game. The accepted T11 pilot has no canonical fielding/catching opportunity
tables, so those families return `structurally_unavailable`; running uses
observed SB and CS. Its success rate is null when either count is missing, with
partial coverage based on rows carrying both counts; a measured zero remains
valid when attempts are positive, while zero attempts produce a null rate.
Future admitted game-level fielding/catching tables can use
the count-based service paths directly.

Missing tables and players with no canonical observations return an explicit
unavailable summary. Partially covered split context reports partial coverage;
it is not presented as a measured zero. The accepted aggregate batting tables do not contain HBP or IBB. Consequently
their OBP and local wOBA are null. MLB PA-based hand analysis can recover those
outcomes, and a caller may supply named cutoff-valid weights. PA rows do not
carry runs, RBI, stolen bases, or caught stealing, so those counts remain null
in PA-derived summaries. Absence is not converted to zero.

## Comparable players

`find_comparables` uses only observations whose event and known availability
times are at or before the requested UTC cutoff. Values must be finite and each
observation must retain a positive sample size, valid coverage, and source.
Labels, targets, forecasts and future-outcome roles are rejected. Distance is the root-mean-square of
population-standardized differences over shared requested features. Results
include explicitly named feature overlap plus each match's per-feature sample sizes,
minimum source coverage and source IDs. Query evidence is reported by the same
sample, coverage and provenance fields. The eligible reference population,
included/excluded observation counts, and exclusion reasons remain visible.
This is historical feature similarity only, not a forecast or causal estimate.

## T11 pilot limitations

The current real data is a bounded retrospective pilot rather than career or
full-season coverage. Four non-pilot tracking crosswalk gaps and the absence of
a real MiLB tracking export remain visible upstream. Provider advanced metrics
have no operationally admitted, issue-time-safe import in the published pilot.
These limitations do not invalidate primitive result analysis, but they prevent
unsupported defense, xStat, WAR, wRC+ or full-history claims.
