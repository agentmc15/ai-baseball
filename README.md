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

The latest local refresh used 2026 Statcast queries through `game_date_lt=2026-06-08`; the newest returned Baseball Savant game dates were `2026-06-06`.

Run the main refresh with:

```bash
python3 scripts/fetch_and_analyze_rangers.py
```

Some scripts expect common data-science packages such as `pandas`, `numpy`, and `matplotlib`.
