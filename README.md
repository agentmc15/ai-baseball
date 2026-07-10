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
