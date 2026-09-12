# Texas Rangers / Globe Life Field Analysis

Local analysis project for studying Texas Rangers hitting performance from 2022 through 2026, with a focus on Globe Life Field carry suppression, home/road splits, visitor comparisons, and hitter profiles that may be less exposed to the park's current batted-ball environment.

## Contents

- `scripts/`: data refresh and analysis scripts.
- `data/raw/`: downloaded source snapshots from FanGraphs, Baseball Savant/Statcast, MLB StatsAPI, and Baseball Reference.
- `data/processed/`: derived tables used by the reports.
- `reports/`: Markdown analysis reports and the Globe Life Field dead-zone visual.

## Main Outputs

- `reports/rangers_hitting_2022_present.md`
- `reports/globe_life_sector_suppression.md`
- `reports/globe_life_ev_la_countermeasures.md`
- `reports/globe_life_value_hitter_targets.md`
- `reports/rangers_2023_hr_2026_environment_estimate.md`
- `reports/globe_life_dead_zone_spray_chart.png`

## Refresh Notes

The 2026 query endpoint is calculated dynamically at runtime. The exact exclusive Statcast cutoff used by the latest refresh is recorded in `data/processed/manifest.json`.

Run the complete refresh in this order:

```bash
python3 scripts/fetch_and_analyze_rangers.py
python3 scripts/compare_globe_life_visitors.py --force
python3 scripts/analyze_globe_life_sector_suppression.py
python3 scripts/analyze_globe_life_ev_la_and_hitter_impact.py
python3 scripts/estimate_2023_rangers_hr_2026_globe_life.py
python3 scripts/screen_globe_life_value_hitters.py --force
python3 scripts/rangers_since_2024_rankings.py --force
python3 scripts/generate_rangers_overview_report.py
python3 scripts/create_globe_life_dead_zone_visual.py
```

The scripts expect common data-science packages including `pandas`, `numpy`, and `matplotlib`. External fetch helpers retry transient HTTP 429 and 5xx responses automatically.

## Local explorer

The Streamlit explorer reads the already-published local snapshot only. It does not
ingest data, train models, call a hosted account, or make an HTTP loopback request.
With the project environment installed and a published root at `var/mlb-platform`, run:

```bash
.venv/bin/streamlit run src/baseball_app/streamlit_app.py --server.address 127.0.0.1 --server.port 8501
```

Open the displayed local URL. To point at another local published artifact root, set
`BASEBALL_APP_ROOT=/absolute/path/to/root` before the command. The sidebar defaults to
`CURRENT`, resolves it once to an explicit release ID, and pins that ID for every page
request. Older accepted releases can be selected explicitly. The Rangers MLB team is the
default workspace; organization, actual canonical level labels, and team/affiliate form
one shared scope for league, organization, player, and comparison pages.

Every page separately labels the observed data windows (the current pilot contains 2025
observations) and the release publication/evidence times (recorded in September 2026).
Those timestamps come from snapshot metadata rather than the computer clock. A table's
CSV export contains exactly its displayed page and repeats its snapshot and filter metadata.
The park page is a generic verified configuration catalogue: it says explicitly that the
organization/team/level scope does not apply and does not present configuration as fitted
or observed park effects.

Watchlists are the only interactive write: they are saved to
`<root>/analyst-state/watchlist.json`, separate from immutable publications and canonical
observations. The UI provides explicit unavailable/no-data states when a requested slice,
metric, or park result is not supported by the loaded snapshot.
