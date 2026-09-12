# Point-in-time training datasets

T18 builds immutable feature and label datasets from universal MLB and affiliated MiLB
history. The acquisition plan is `config/sources.t18.v1.yaml`. It references the admitted
`config/sources.yaml` registry and does not replace that registry. Acquisition is an explicit
operator action. Tests, feature builders, readiness checks, and evidence verification remain
offline.

The requested window is 2010–2025. Each MLB and MiLB lane is checkpointed by calendar month,
then deduplicated into an annual rollup. A year is complete only after all twelve requested
months have validated, including validated empty off-season months. The 2020 affiliated MiLB
season is a documented structural absence. Postseason games remain in source snapshots for
descriptive use, while annual training targets select regular-season game type `R`.

Historical sport 15 is available only through the explicit
`config/identity_mappings.t18.v1.json` mapping. The ordinary five-class MiLB path remains
unchanged. The historical file is a complete identity-ingestion configuration bound to the
accepted base mapping hash; its only classification extension is `ShortSeasonA`. Its path and
hash enter every opted-in MiLB snapshot scope and digest.

Feature observations require event time at or before the cutoff. Known source availability
must also be at or before the cutoff. Historical records without issue-time proof remain
`retrospective`; later retrieval does not turn them into strict as-issued evidence. Feature
rows retain maximum event time, maximum known availability time, archive retrieval time,
source snapshot hashes, counts/exposures, role and level context, and coverage. Preprocessing
state is fitted separately inside each training fold.

Populations are selected from history available at the issue cutoff. A completed follow-up
with no appearance produces observed workload zero. Missing or incomplete follow-up produces
an unknown censored label. Rehab and option assignments do not become prospect first-arrival
events, and veterans with an MLB debut stay in a distinct return path.

The rich readiness manifest accounts for every frozen T17 specification with requested and
observed windows, maturity, row counts, provenance, and gaps. It references the accepted T17
handoff and preregistration hashes without modifying either file. A separate compatibility
payload contains exactly the frozen T17 `ReadinessEvidence` fields. T34-owned strict pregame
specifications remain deferred until archived event-relative issuance evidence exists.

The first real acquisition, `mlb-2010-2010-6d5263454a351955`, proves the admitted MLB route
with 11 games and 830 plate appearances on 2010-07-01. The sport-15 probe
`milb-2010-2010-d81bc0f01e63d2a8` proves historical route availability but carries unresolved
affiliation quarantines. Neither one-day probe establishes annual or universal readiness.

The exploratory `t18-mlb-batting-2010-07-01-partial-v1` feature artifact retained 146
person-cutoff rows because it treated scheduled first pitch as the effective time of completed
player-game totals; evening games crossing midnight UTC were excluded. Its bytes remain
immutable. Version v2 conservatively uses the end of the official game date when a completion
timestamp is unavailable. It contains 270 source observations for 270 distinct people and
therefore 270 person-cutoff feature rows for this one-day slice. The v2 manifest names v1 as
superseded. Both remain partial pipeline evidence and cannot unlock readiness.

Version v3 additionally namespaces primitive counts by batting or pitching stat kind so a
two-way player's batting hits and pitching hits allowed cannot be combined. Its declared grain
is person-cutoff-stat-kind and it supersedes v2 without changing either earlier artifact.
