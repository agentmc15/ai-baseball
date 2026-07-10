# Globe Life EV/LA Countermeasures and Rangers Hitter Impact

Data: Baseball Savant batted balls at Globe Life Field. Recent period is 2025-2026 to date; baseline is 2022-2023. Current roster hitters come from MLB StatsAPI 40-man roster data saved locally.

## Practical Answer

For overall batting value, hard low line drives still play. They are not a home-run solution, but they are the least dependent on carry.

For home-run/power value, the recent park is asking for more than the old low-fly/line-drive shape. At 100+ mph, the best power window is generally 26-31 degrees, not 20-25 degrees. The 20-25 degree band used to be very dangerous at Globe Life, but it has lost a lot of HR conversion in 2025-2026.

Straight center field is the danger zone. Even at 100-109 mph, recent CF batted balls in the 20-31 degree range have produced weak outcomes compared with the corners and alleys. Pull-side or alley contact with 100+ EV and 26-31 degrees is the better way to counteract the suppression.

## Recent EV/LA Shape, 100-109 mph

| LA Band | Recent BBE | Avg Distance | HR Rate | Batted-Ball wOBA |
|:---|---:|---:|---:|---:|
| 8-13 | 203 | 209.1 ft | 0.0% | 0.808 |
| 14-19 | 202 | 313.9 ft | 1.0% | 0.606 |
| 20-25 | 194 | 374.6 ft | 28.4% | 0.935 |
| 26-31 | 127 | 398.9 ft | 55.9% | 1.160 |
| 32-37 | 84 | 387.3 ft | 41.7% | 0.848 |
| 38-40 | 20 | 371.2 ft | 45.0% | 0.900 |

Compared with 2022-2023, the 100-109 mph band is down hard in the traditional carry bands. The line-drive bands, especially 8-19 degrees, still work for hits but do not create HR damage.

| LA Band | Distance Change | HR Rate 2022-23 | HR Rate 2025-26 | wOBA Change |
|:---|---:|---:|---:|---:|
| 8-13 | -7.1 ft | 0.3% | 0.0% | -0.033 |
| 14-19 | -6.5 ft | 1.3% | 1.0% | -0.091 |
| 20-25 | -10.7 ft | 43.5% | 28.4% | -0.303 |
| 26-31 | -6.3 ft | 74.5% | 55.9% | -0.404 |
| 32-37 | -11.4 ft | 65.5% | 41.7% | -0.473 |
| 38-40 | -5.6 ft | 31.0% | 45.0% | 0.279 |

Read plainly: low line drives are not getting knocked down the most. The biggest damage loss is in balls that need carry: 20-25 degrees, 26-31 degrees, and especially 32-37 degrees. To chase power, getting slightly more under the ball can help if it means moving from 20-25 into 26-31 degrees, but getting too high into 32-37 has been a poor tradeoff unless the ball is pulled hard enough or hit 110+.

## Recent Best LA Band by Sector and EV

Best HR launch-angle band, requiring at least five recent batted balls in the sector/EV cell:

| Sector | EV 95-99 | EV 100-104 | EV 105-109 | EV 110+ |
|:---|:---|:---|:---|:---|
| LF | 26-31 (31% HR) | 32-37 (89% HR) | 26-31 (100% HR) | 20-25 (86% HR) |
| LCF | 32-37 (10% HR) | 26-31 (53% HR) | 26-31 (89% HR) |  |
| CF | No HRs | 26-31 (10% HR) | 26-31 (43% HR) | 20-25 (83% HR) |
| RCF | 26-31 (10% HR) | 26-31 (45% HR) | 26-31 (80% HR) | 26-31 (100% HR) |
| RF | 32-37 (55% HR) | 26-31 (100% HR) | 26-31 (100% HR) |  |

## Current Rangers Most Exposed

This ranks current 40-man hitters by estimated controlled carry loss on their 2025-2026 Globe Life carry-contact. It is a style/volume metric, not a full hitter-quality ranking.

| Hitter | Status | BBE | Matched BBE | Total Loss | Loss/Matched BBE | Severe Rate | Dead-Zone Rate |
|:---|:---|---:|---:|---:|---:|---:|---:|
| Josh Jung | Active | 117 | 56 | 511.4 ft | 9.1 ft | 41% | 15% |
| Wyatt Langford | Active | 80 | 19 | 350.2 ft | 18.4 ft | 68% | 9% |
| Josh Smith | Reassigned to Minors | 70 | 31 | 323.6 ft | 10.4 ft | 45% | 19% |
| Joc Pederson | Active | 70 | 32 | 307.0 ft | 9.6 ft | 50% | 13% |
| Jake Burger | Active | 80 | 32 | 304.9 ft | 9.5 ft | 41% | 14% |
| Kyle Higashioka | Active | 62 | 23 | 190.6 ft | 8.3 ft | 35% | 8% |
| Corey Seager | Injured 10-Day | 85 | 24 | 155.5 ft | 6.5 ft | 38% | 11% |
| Brandon Nimmo | Active | 50 | 21 | 144.0 ft | 6.9 ft | 33% | 16% |
| Alejandro Osuna | Active | 42 | 15 | 122.2 ft | 8.1 ft | 40% | 12% |
| Ezequiel Duran | Active | 54 | 18 | 92.6 ft | 5.1 ft | 33% | 6% |
| Evan Carter | Active | 30 | 15 | 84.0 ft | 5.6 ft | 27% | 10% |
| Cody Freeman | Injured 10-Day | 17 | 8 | 64.2 ft | 8.0 ft | 38% | 0% |

Highest loss per matched batted ball, minimum 10 matched BBE:

| Hitter | Status | Matched BBE | Loss/Matched BBE | Severe Rate |
|:---|:---|---:|---:|---:|
| Wyatt Langford | Active | 19 | 18.4 ft | 68% |
| Josh Smith | Reassigned to Minors | 31 | 10.4 ft | 45% |
| Joc Pederson | Active | 32 | 9.6 ft | 50% |
| Jake Burger | Active | 32 | 9.5 ft | 41% |
| Josh Jung | Active | 56 | 9.1 ft | 41% |
| Kyle Higashioka | Active | 23 | 8.3 ft | 35% |
| Alejandro Osuna | Active | 15 | 8.1 ft | 40% |
| Brandon Nimmo | Active | 21 | 6.9 ft | 33% |

## Read on Individual Hitters

The hitters most exposed are the ones with volume in the suppressed air-contact lanes: medium-high launch, 95+ EV, and especially CF/RCF/RF or center-lane contact. In this dataset, Josh Jung is the clearest volume case. Josh Smith, Wyatt Langford, Joc Pederson, and Jake Burger also rate as meaningfully exposed. Langford has the highest loss per matched batted ball among current 40-man hitters with at least 10 matched balls, but his recent Globe Life volume is lower because of status/injury.

## Files

- `data/processed/globe_life_ev_la_sector_outcomes_2022_2026.csv`
- `data/processed/globe_life_ev_la_sector_change_2025_26_vs_2022_23.csv`
- `data/processed/globe_life_recent_optimal_ev_la_by_sector.csv`
- `data/processed/rangers_current_roster_globe_life_suppression_impact.csv`
- `data/processed/rangers_recent_globe_life_player_suppressed_bins.csv`
