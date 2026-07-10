# 2023 Rangers Home Runs In The 2026 Globe Life Environment

Question answered here: 2023 regular-season Rangers home runs at Globe Life Field only, estimated under the recent suppressed Globe Life carry environment.

Method: start with each 2023 Rangers home HR at Globe Life, estimate fence distance from spray angle using Globe Life dimensions, then subtract the matched EV/LA/sector distance change from the 2025-2026 Globe Life suppression model. If a HR did not have an exact matched EV/LA/sector bin, I used that sector's average distance change.

## Result

- Rangers 2023 HR, all parks: 233
- Rangers 2023 HR at Globe Life: 143
- Modeled Globe Life HR with complete distance/coordinate data: 142
- Unmodeled HR because distance/coordinate data was incomplete: 1
- Exact matched EV/LA/sector bins: 61 of 142
- Main estimate, exact bins plus sector fills: 15 HR would no longer clear the estimated fence
- Conservative sector-average-only estimate: 5 HR
- Exact-bin-only lost count among covered HR: 13 HR

So the practical answer is: about 13, with a conservative floor around 6. I would not treat the gap between 6 and 13 as precision; it is the uncertainty from using small EV/LA/spray bins.

## Lost HR By Player

| Player | Estimated Lost HR |
|---|---:|
| Jung, Josh | 3 |
| Lowe, Nathaniel | 3 |
| Seager, Corey | 3 |
| García, Adolis | 2 |
| Taveras, Leody | 2 |
| Carter, Evan | 1 |
| Semien, Marcus | 1 |

## Lost HR By Sector

| Sector | 2023 HR | Lost Main | Lost Sector-Only | Avg Original Margin | Avg Change Used |
|---|---:|---:|---:|---:|---:|
| CF | 14 | 1 | 1 | 24.0 | -7.7 |
| LCF | 32 | 2 | 1 | 32.7 | -9.3 |
| LF | 30 | 0 | 0 | 48.2 | -2.8 |
| RCF | 41 | 9 | 2 | 24.2 | -7.1 |
| RF | 25 | 3 | 1 | 30.7 | -8.5 |

## Main-Model Lost HR

| Date | Player | Sector | EV | LA | Distance | Original Margin | Change Used | New Margin | Model |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| 2023-05-16 | García, Adolis | RF | 101.5 | 24 | 365 | 5.8 | -28.6 | -22.8 | matched_ev_la_sector_bin |
| 2023-04-05 | Jung, Josh | RF | 100.5 | 33 | 378 | 4.4 | -24.2 | -19.7 | matched_ev_la_sector_bin |
| 2023-08-05 | Seager, Corey | RCF | 97.3 | 31 | 392 | 14.3 | -24.7 | -10.4 | matched_ev_la_sector_bin |
| 2023-06-30 | Jung, Josh | RCF | 102.5 | 23 | 392 | 15.2 | -24.3 | -9.0 | matched_ev_la_sector_bin |
| 2023-06-28 | Jung, Josh | RCF | 102.7 | 27 | 396 | 13.7 | -18.6 | -4.9 | matched_ev_la_sector_bin |
| 2023-04-22 | García, Adolis | LCF | 99.8 | 33 | 401 | 17.0 | -21.7 | -4.6 | matched_ev_la_sector_bin |
| 2023-06-18 | Taveras, Leody | RCF | 103.5 | 21 | 398 | 15.5 | -19.6 | -4.1 | matched_ev_la_sector_bin |
| 2023-07-19 | Taveras, Leody | RF | 99.8 | 33 | 377 | 20.1 | -24.2 | -4.0 | matched_ev_la_sector_bin |
| 2023-07-14 | Lowe, Nathaniel | RCF | 101.5 | 25 | 415 | 21.1 | -24.3 | -3.2 | matched_ev_la_sector_bin |
| 2023-08-15 | Seager, Corey | LCF | 101.4 | 32 | 384 | 2.1 | -4.9 | -2.7 | matched_ev_la_sector_bin |
| 2023-07-14 | Seager, Corey | RCF | 101.6 | 25 | 411 | 22.4 | -24.3 | -1.9 | matched_ev_la_sector_bin |
| 2023-06-03 | Lowe, Nathaniel | RCF | 109.1 | 19 | 387 | 2.0 | -3.8 | -1.8 | sector_average_fill |
| 2023-08-06 | Lowe, Nathaniel | RCF | 99.8 | 34 | 387 | 2.5 | -3.8 | -1.4 | sector_average_fill |
| 2023-09-22 | Carter, Evan | RCF | 103.6 | 20 | 400 | 19.3 | -19.6 | -0.3 | matched_ev_la_sector_bin |
| 2023-09-24 | Semien, Marcus | CF | 102.2 | 26 | 411 | 5.7 | -5.7 | -0.0 | matched_ev_la_sector_bin |

Output CSV:

- `data/processed/rangers_2023_home_hr_2026_environment_estimate.csv`
