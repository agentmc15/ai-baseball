# Globe Life Field Sector Suppression

Method: Baseball Savant batted-ball rows at Globe Life Field only. I computed spray angle from `hc_x/hc_y`, split fair outfield into LF, LCF, CF, RCF, and RF, then focused on carry candidates: 80-115 mph EV, 8-40 degree launch angle, and projected distance of at least 150 feet.

Main comparison: 2025-2026 to date versus 2022-2023. I leave 2024 out of the baseline because park-factor work already showed 2024 as a transition/suppression year.

## Sector Result

The broad matched-bin view says the most consistent carry loss has been center/left-center, with right-center also down. Left field is less affected, and right field is mixed overall but looks meaningfully down for the specific 100 mph / 22 degree shape.

| Sector | Matched Bins | Recent BBE In Matched Bins | Avg Controlled Change vs 2022-23 | Median Bin Change | Share of Bins Shorter |
|:---|---:|---:|---:|---:|---:|
| LF | 37 | 149 | -3.4 ft | -1.1 ft | 57% |
| LCF | 47 | 170 | -4.6 ft | -5.6 ft | 77% |
| CF | 54 | 246 | -6.2 ft | -6.2 ft | 70% |
| RCF | 42 | 178 | -3.8 ft | -5.4 ft | 69% |
| RF | 35 | 113 | -5.6 ft | -4.2 ft | 54% |

## 100 mph / 22 degree Shape

This is the closest version of your example. The observed window is actual batted balls from 98-102 mph and 19-25 degrees. The model row is a smoothed estimate at exactly 100 mph / 22 degrees using all carry candidates in that sector and period.

| Sector | Observed 2022-23 | Observed 2025-26 | Observed Change | Obs. Recent N | Model 2022-23 | Model 2025-26 | Model Change |
|:---|---:|---:|---:|---:|---:|---:|---:|
| LF | 343.9 | 341.3 | -2.6 ft | 20 | 336.1 | 329.5 | -6.6 ft |
| LCF | 354.4 | 363.9 | 9.6 ft | 18 | 359.1 | 352.5 | -6.6 ft |
| CF | 378.8 | 363.8 | -15.0 ft | 33 | 367.6 | 360.8 | -6.8 ft |
| RCF | 364.8 | 353.8 | -11.0 ft | 25 | 356.3 | 349.6 | -6.7 ft |
| RF | 345.7 | 322.9 | -22.7 ft | 15 | 332.1 | 329.6 | -2.5 ft |

The eye-catcher: balls around 100 mph / 22 degrees to CF, RCF, and RF are the ones most clearly shorter in the recent sample. In the tight observed window, LF is down 3 ft, LCF is up 10 ft, CF is down 15 ft, RCF is down 11 ft, RF is down 23 ft.

The smoothed model is more conservative: LF down 7 ft, LCF down 7 ft, CF down 7 ft, RCF down 7 ft, RF down 3 ft. The observed windows remain noisy because each recent sector sample contains only 15-33 balls; use the model as conservative context.

## Transition-Year Check

If 2024 is included in the baseline, the controlled changes shrink because 2024 was already a lower-carry year:

| Sector | Avg Controlled Change vs 2022-24 | Median Bin Change |
|:---|---:|---:|
| LF | -2.7 ft | -0.9 ft |
| LCF | -4.4 ft | -6.5 ft |
| CF | -4.4 ft | -4.5 ft |
| RCF | -3.3 ft | -4.9 ft |
| RF | -1.7 ft | 3.2 ft |

## Output Files

- `data/processed/globe_life_sector_carry_by_period_2022_2026.csv`
- `data/processed/globe_life_sector_matched_bins_2025_26_vs_2022_23.csv`
- `data/processed/globe_life_sector_matched_summary_2025_26_vs_2022_23.csv`
- `data/processed/globe_life_sector_ev100_la22_estimates.csv`
- `data/processed/globe_life_sector_ev100_la22_wide.csv`
