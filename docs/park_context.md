# Park and era descriptive analysis

T13 moves the reusable parts of the Rangers research into
`baseball_core.park`. The original scripts, reports, and data files remain
byte-for-byte unchanged. The shared interface has no Rangers or Globe Life
branch: callers supply an effective `ParkConfiguration`, team and opponent
identifiers, dated roster memberships, and cutoff-eligible observations.

## Interfaces and units

- `ParkRegistry.resolve(venue_id, played_on)` selects a non-overlapping,
  effective-dated configuration. `config/parks.json` includes the preserved
  Globe Life geometry; the tests construct a different second park through the
  same public interface. Renovations must be new dated
  configurations, not edits applied backward.
- `ParkConfiguration.spray_angle`, `.sector`, and `.fence_distance` expose the
  coordinate, direction, and geometry calculations formerly embedded in
  scripts. Distances are feet, EV is mph, launch/spray angles are degrees.
- `summarize_contacts(..., group_by=...)` provides EV/LA/value summaries for
  `home_away`, `home_visitor`, `direction`, venue, batting team, opponent, or
  era. Direction is geometric `left`/`center`/`right`; pull/opposite is not
  inferred without batter handedness. Missing direction or home-team context
  is omitted, not guessed.
- `summarize_home_club_visitors` extracts the former visitor comparison for any
  requested home club. It retains primitive PA and BBE denominators, HR/K/BB,
  hard-hit/barrel/sweet-spot and contact xStats. Source coverage counts travel
  with every result. Missing numerators yield null in the shared method rather
  than silently becoming zero; its explicit `legacy_missing_as_zero` option is
  reserved for comparison with the preserved script. HR/K/BB totals and rates
  require a terminal event for every known PA and a denominator for every
  terminal event; numerator, denominator, and missing-denominator coverage are
  reported explicitly. Rows from games whose
  home team is outside the requested scope reject.
- `roster_on` resolves a player against effective membership dates. Current
  roster status is never applied to an earlier observation.
- `estimate_park_fit` applies supplied EV/LA/direction-bin effects to any
  player. Results always expose matched contacts and coverage.

Every output is descriptive. Carry or outcome differences are associations
conditional on observed contact shape, opponents, schedule, and coverage; they
are not proof that a venue, roof, or weather caused a player outcome.

## New context method

`estimate_park_context` uses only observations with both `event_at` and known
`available_at` at or before the explicit UTC `fit_cutoff`. It:

1. limits target-venue observations to the selected effective configuration
   and optional measurement era;
2. constructs its reference only from other venues (leave-venue-out);
3. matches target observations to leave-venue-out references from the same
   era, opponent, two-mph EV bin, two-degree launch-angle bin, and geometric
   field sector; unmatched shapes do not enter the estimate;
4. shrinks that corrected difference toward zero by
   `park_n / (park_n + prior_samples)`; and
5. returns raw, opponent-corrected, and shrunk values with both support counts.

The default cutoffs are deliberately not hidden. Duplicate observation IDs,
unknown availability, post-cutoff rows, insufficient park/reference support,
and pre-configuration fits reject. Era and future-season rows cannot change an
already fitted prior snapshot.

`observed_context_value` binds a value to the complete fitted estimate identity,
including cutoff, samples, fitted values and shrinkage. `neutralize` and
`apply_park_context` accept only these typed values. Bare floats, repeated
neutralization/application, and a different fit or vintage reject at the real
public call boundary. Per-event weather adjustment is not performed here and
must not be layered on top of a broad park effect without a separately defined
decomposition.

## Explicit legacy compatibility and observed differences

`legacy_matched_bins` is available only under the named mode
`legacy_raw_v1`. It reproduces the old two-mph EV, two-degree LA, five-sector
raw mean comparison and its 4-baseline/2-recent default support cutoffs. Carry
candidates preserve the source filters: EV 80–115 mph and launch angle 8–40
degrees inclusive, distance at least 150 feet, fair angle -55–55 inclusive,
and asymmetric sector edges (`< -27`, `< -9`, `<= 9`, `<= 27`).
`summarize_legacy_bins` weights sector changes by recent BBE count.
`estimate_park_fit(..., method="legacy_raw_v1")` also preserves the old screen's
zero contribution for an unmatched or non-carry player contact. Its controlled
loss is `max(-distance_change_ft, 0)`, with total loss in feet, loss per 100 of
all observed BBE, and average loss per matched carry BBE reported separately
from the signed distance-change association. The new `shrunk_leave_out_v1`
mode accepts only `ShrunkBinEstimate`, validates configuration/cutoff/feet,
never calls unmatched observations zero, and requires complete supplied effects
for a numeric player fit. Raw legacy means cannot be advertised as shrunk.

The stored legacy Globe Life comparison remains exactly as published: recent
minus 2022–23 matched-bin distance was -3.385 LF, -4.575 LCF, -6.182 CF,
-3.846 RCF, and -5.588 RF feet. Those are venue-only, unshrunk associations;
the preserved input cannot independently identify a leave-venue-out or
opponent-corrected estimate. No replacement number is fabricated.

The regression uses the preserved Python functions and cached real sector-bin
outputs as independent oracles, including exact edge behavior and the five
recent-count-weighted sector results. The small frozen regression also
illustrates the intentional numerical difference.
Its old raw comparison is -11.0 feet. A separate context fixture has raw and
opponent-corrected differences of +4.0 units; with four target observations and
four prior samples the published shrunk difference is +2.0. These are different
populations and methods, not an attempt to force the old conclusion to persist.
Exact fixture values and tolerances are in
`tests/fixtures/baseball/synthetic/park_context.json`.

## Weather and roof scenarios

`ForecastWeather` is optional and becomes eligible only with an issuance time
at or before the decision cutoff and non-empty issuance proof. A stitched
historical observation without proof is not treated as an issued forecast.
`RoofScenario` supports explicit open/closed/unknown probability mixtures that
must sum to one. `environmental_scenarios` returns `optional_unavailable` when
neither exists; descriptive park analysis continues normally.

## Stored July cutoff

The legacy Statcast request used the **exclusive** bound
`game_date_lt=2026-07-10`; it is not a September 2026 refresh and does not imply
games on July 10 were observed. The latest observed game date in that stored
Statcast material is July 8, 2026. This distinction is pinned in
`docs/legacy_inventory.json` and the T13 regression fixture.

## Limitations

The accepted T11 real snapshot is a bounded retrospective pilot. The legacy
venue-only files can validate compatibility but cannot support the new
leave-out estimator. Optional issued weather/roof inputs are contracts only in
this task; no weather source is required or newly admitted, and no causal or
forecast claim is made.
