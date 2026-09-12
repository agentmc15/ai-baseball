# Phase 2 bounded real-data pilot

T11 publishes an independently audited, retrospective pilot rather than a broad historical
backfill. The immutable inputs are:

- identity `identity-2026-a9c6071dc64e4fd8`;
- league-scope MLB `mlb-2025-2025-7f6669fb4b372a57` for 2025-07-07 through 2025-07-13;
- all-team MiLB `milb-2025-2025-1eef96adedc510d4` for the 2025-07-10 schedule window,
  evaluated under the last-completed-season cutoff of 2025-12-31 so later reschedule
  revisions are not falsely treated as known on July 10;
- Texas/Chicago 2019 MLB history `mlb-2019-2019-ac714ec9d0dffb4a`;
- unfiltered 2025-07-12 MLB tracking `tracking-mlb-2025-33e247839a688371`.

The Chicago White Sox are the contrasting organization because Charlotte has explicitly
documented 2022 MiLB Savant coverage and its affiliate/park context differs from Texas.
This selection supports a coverage-path test, not a causal park-effect claim.

Run the offline audit with explicit immutable inputs:

```bash
.venv/bin/python -m baseball_app audit data-pilot \
  --root var/mlb-platform --source-registry config/sources.yaml \
  --identity-manifest var/mlb-platform/identity/snapshots/identity-2026-a9c6071dc64e4fd8/manifest.json \
  --mlb-manifest var/mlb-platform/mlb/snapshots/mlb-2025-2025-7f6669fb4b372a57/manifest.json \
  --milb-manifest var/mlb-platform/milb/snapshots/milb-2025-2025-1eef96adedc510d4/manifest.json \
  --historical-manifest var/mlb-platform/mlb/snapshots/mlb-2019-2019-ac714ec9d0dffb4a/manifest.json \
  --tracking-manifest var/mlb-platform/tracking/snapshots/tracking-mlb-2025-33e247839a688371/manifest.json \
  --mlb-cutoff-probe-manifest var/mlb-platform/mlb/snapshots/mlb-2025-2025-22c762da7a1d6e5e/manifest.json \
  --milb-cutoff-probe-manifest var/mlb-platform/milb/snapshots/milb-2025-2025-107f50b1bb3e893b/manifest.json
```

The generated `reports/audits/phase02.json` enumerates every one of 30 organizations and
all six MiLB level denominators. It separately records partial universal rows, tracking
crosswalk gaps, unavailable MiLB tracking, unresolved forecast identities, and the lack
of a real Retrosheet backfill. None of those states is silently converted to observed zero
or complete history. T46 owns larger admitted historical loading.

The repaired pilot normalizes 95 MLB games and 111 MiLB games with no open universal
reconciliation findings. Separate July 10 cutoff probes preserve the later-game schedule
context while excluding its outcomes before live-feed or boxscore retrieval. The original
failed candidates and quarantined publication pointers remain available as regression evidence.

The gate hashes normalized artifacts, raw metadata, compressed payloads, and current audit
and ingestion contracts. The audit independently verifies decoded raw checksums and the
tracking-to-canonical input mapping. A code change or altered input requires a recomputed
report; historical data do not expire simply because the wall clock advances. Four non-pilot
tracking PA crosswalk gaps remain explicitly unavailable, while both deep-pilot games match.
