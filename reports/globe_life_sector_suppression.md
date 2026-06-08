# Globe Life Field Sector Suppression

Method: Baseball Savant batted-ball rows at Globe Life Field only. I computed spray angle from `hc_x/hc_y`, split fair outfield into LF, LCF, CF, RCF, and RF, then focused on carry candidates: 80-115 mph EV, 8-40 degree launch angle, and projected distance of at least 150 feet.

Main comparison: 2025-2026 to date versus 2022-2023. I leave 2024 out of the baseline because park-factor work already showed 2024 as a transition/suppression year.

## Sector Result

The broad matched-bin view says the most consistent carry loss has been center/left-center, with right-center also down. Left field is less affected, and right field is mixed overall but looks meaningfully down for the specific 100 mph / 22 degree shape.

| Sector | Matched Bins | Recent BBE In Matched Bins | Avg Controlled Change vs 2022-23 | Median Bin Change | Share of Bins Shorter |
|:---|---:|---:|---:|---:|---:|
| LF | 36 | 133 | -3.8 ft | -1.6 ft | 56% |
| LCF | 44 | 150 | -6.0 ft | -7.4 ft | 77% |
| CF | 52 | 221 | -7.2 ft | -7.0 ft | 75% |
| RCF | 41 | 166 | -4.5 ft | -7.1 ft | 71% |
| RF | 31 | 95 | -5.8 ft | -5.0 ft | 61% |

## 100 mph / 22 degree Shape

This is the closest version of your example. The observed window is actual batted balls from 98-102 mph and 19-25 degrees. The model row is a smoothed estimate at exactly 100 mph / 22 degrees using all carry candidates in that sector and period.

| Sector | Observed 2022-23 | Observed 2025-26 | Observed Change | Obs. Recent N | Model 2022-23 | Model 2025-26 | Model Change |
|:---|---:|---:|---:|---:|---:|---:|---:|
| LF | 343.9 | 341.5 | -2.4 ft | 19 | 336.1 | 328.9 | -7.2 ft |
| LCF | 354.4 | 362.7 | 8.3 ft | 17 | 359.1 | 351.6 | -7.5 ft |
| CF | 378.8 | 362.8 | -16.0 ft | 30 | 367.6 | 359.8 | -7.8 ft |
| RCF | 364.8 | 354.0 | -10.8 ft | 24 | 356.3 | 349.0 | -7.3 ft |
| RF | 345.7 | 320.0 | -25.7 ft | 13 | 332.1 | 329.0 | -3.1 ft |

The eye-catcher: balls around 100 mph / 22 degrees to CF, RCF, and RF are the ones most clearly shorter in the recent sample. In the tight observed window, CF is down about 16 ft, RCF about 13 ft, and RF about 26 ft. LF is only slightly down, and LCF is not down in that exact local window.

The smoothed model is more conservative, putting the 100/22 change around -7 to -9 ft for LF/LCF/CF/RCF and roughly flat in RF. That RF disagreement is a sample-size warning: the observed RF window has only 13 recent balls, but the actual comparable balls were notably short.

## Transition-Year Check

If 2024 is included in the baseline, the controlled changes shrink because 2024 was already a lower-carry year:

| Sector | Avg Controlled Change vs 2022-24 | Median Bin Change |
|:---|---:|---:|
| LF | -3.6 ft | -0.9 ft |
| LCF | -5.2 ft | -6.9 ft |
| CF | -5.4 ft | -4.7 ft |
| RCF | -4.1 ft | -5.2 ft |
| RF | -1.5 ft | 1.9 ft |

## Output Files

- `data/processed/globe_life_sector_carry_by_period_2022_2026.csv`
- `data/processed/globe_life_sector_matched_bins_2025_26_vs_2022_23.csv`
- `data/processed/globe_life_sector_matched_summary_2025_26_vs_2022_23.csv`
- `data/processed/globe_life_sector_ev100_la22_estimates.csv`
- `data/processed/globe_life_sector_ev100_la22_wide.csv`
