# Globe Life EV/LA Countermeasures and Rangers Hitter Impact

Data: Baseball Savant batted balls at Globe Life Field. Recent period is 2025-2026 to date; baseline is 2022-2023. Current roster hitters come from MLB StatsAPI 40-man roster data saved locally.

## Practical Answer

For overall batting value, hard low line drives still play. They are not a home-run solution, but they are the least dependent on carry.

For home-run/power value, the recent park is asking for more than the old low-fly/line-drive shape. At 100+ mph, the best power window is generally 26-31 degrees, not 20-25 degrees. The 20-25 degree band used to be very dangerous at Globe Life, but it has lost a lot of HR conversion in 2025-2026.

Straight center field is the danger zone. Even at 100-109 mph, recent CF batted balls in the 20-31 degree range have produced weak outcomes compared with the corners and alleys. Pull-side or alley contact with 100+ EV and 26-31 degrees is the better way to counteract the suppression.

## Recent EV/LA Shape, 100-109 mph

| LA Band | Recent BBE | Avg Distance | HR Rate | Batted-Ball wOBA |
|:---|---:|---:|---:|---:|
| 8-13 | 177 | 207.4 ft | 0.0% | 0.794 |
| 14-19 | 184 | 315.0 ft | 1.1% | 0.605 |
| 20-25 | 178 | 374.4 ft | 27.0% | 0.906 |
| 26-31 | 116 | 398.0 ft | 52.6% | 1.098 |
| 32-37 | 72 | 385.6 ft | 37.5% | 0.767 |
| 38-40 | 19 | 371.2 ft | 47.4% | 0.947 |

Compared with 2022-2023, the 100-109 mph band is down hard in the traditional carry bands. The line-drive bands, especially 8-19 degrees, still work for hits but do not create HR damage.

| LA Band | Distance Change | HR Rate 2022-23 | HR Rate 2025-26 | wOBA Change |
|:---|---:|---:|---:|---:|
| 8-13 | -8.8 ft | 0.3% | 0.0% | -0.047 |
| 14-19 | -5.4 ft | 1.3% | 1.1% | -0.092 |
| 20-25 | -11.0 ft | 43.5% | 27.0% | -0.332 |
| 26-31 | -7.3 ft | 74.5% | 52.6% | -0.467 |
| 32-37 | -13.1 ft | 65.5% | 37.5% | -0.554 |
| 38-40 | -5.5 ft | 31.0% | 47.4% | 0.327 |

Read plainly: low line drives are not getting knocked down the most. The biggest damage loss is in balls that need carry: 20-25 degrees, 26-31 degrees, and especially 32-37 degrees. To chase power, getting slightly more under the ball can help if it means moving from 20-25 into 26-31 degrees, but getting too high into 32-37 has been a poor tradeoff unless the ball is pulled hard enough or hit 110+.

## Recent Best LA Band by Sector and EV

Best HR launch-angle band, requiring at least five recent batted balls in the sector/EV cell:

| Sector | EV 95-99 | EV 100-104 | EV 105-109 | EV 110+ |
|:---|:---|:---|:---|:---|
| LF | 32-37 (29% HR) | 32-37 (88% HR) | 26-31 (100% HR) | 20-25 (83% HR) |
| LCF | 26-31 (6% HR) | 26-31 (53% HR) | 26-31 (88% HR) |  |
| CF | No HRs | 26-31 (4% HR) | 26-31 (43% HR) | 20-25 (83% HR) |
| RCF | 26-31 (10% HR) | 26-31 (40% HR) | 26-31 (80% HR) | 26-31 (100% HR) |
| RF | 32-37 (44% HR) | 26-31 (100% HR) | 26-31 (100% HR) |  |

## Current Rangers Most Exposed

This ranks current 40-man hitters by estimated controlled carry loss on their 2025-2026 Globe Life carry-contact. It is a style/volume metric, not a full hitter-quality ranking.

| Hitter | Status | BBE | Matched BBE | Total Loss | Loss/Matched BBE | Severe Rate | Dead-Zone Rate |
|:---|:---|---:|---:|---:|---:|---:|---:|
| Josh Jung | Active | 103 | 48 | 530.0 ft | 11.0 ft | 52% | 15% |
| Wyatt Langford | Active | 72 | 17 | 323.1 ft | 19.0 ft | 71% | 10% |
| Josh Smith | Injured 10-Day | 63 | 28 | 308.0 ft | 11.0 ft | 46% | 19% |
| Joc Pederson | Active | 62 | 25 | 294.6 ft | 11.8 ft | 56% | 13% |
| Jake Burger | Active | 70 | 30 | 261.2 ft | 8.7 ft | 40% | 16% |
| Kyle Higashioka | Active | 58 | 22 | 212.7 ft | 9.7 ft | 41% | 9% |
| Corey Seager | Active | 85 | 24 | 159.3 ft | 6.6 ft | 42% | 11% |
| Alejandro Osuna | Reassigned to Minors | 32 | 12 | 92.4 ft | 7.7 ft | 33% | 12% |
| Evan Carter | Active | 27 | 14 | 91.6 ft | 6.5 ft | 29% | 7% |
| Ezequiel Duran | Active | 40 | 15 | 88.3 ft | 5.9 ft | 40% | 5% |
| Brandon Nimmo | Active | 36 | 15 | 74.4 ft | 5.0 ft | 27% | 14% |
| Cody Freeman | Reassigned to Minors | 16 | 8 | 64.2 ft | 8.0 ft | 38% | 0% |

Highest loss per matched batted ball, minimum 10 matched BBE:

| Hitter | Status | Matched BBE | Loss/Matched BBE | Severe Rate |
|:---|:---|---:|---:|---:|
| Wyatt Langford | Active | 17 | 19.0 ft | 71% |
| Joc Pederson | Active | 25 | 11.8 ft | 56% |
| Josh Jung | Active | 48 | 11.0 ft | 52% |
| Josh Smith | Injured 10-Day | 28 | 11.0 ft | 46% |
| Kyle Higashioka | Active | 22 | 9.7 ft | 41% |
| Jake Burger | Active | 30 | 8.7 ft | 40% |
| Alejandro Osuna | Reassigned to Minors | 12 | 7.7 ft | 33% |
| Corey Seager | Active | 24 | 6.6 ft | 42% |

## Read on Individual Hitters

The hitters most exposed are the ones with volume in the suppressed air-contact lanes: medium-high launch, 95+ EV, and especially CF/RCF/RF or center-lane contact. In this dataset, Josh Jung is the clearest volume case. Josh Smith, Wyatt Langford, Joc Pederson, and Jake Burger also rate as meaningfully exposed. Langford has the highest loss per matched batted ball among current 40-man hitters with at least 10 matched balls, but his recent Globe Life volume is lower because of status/injury.

## Files

- `data/processed/globe_life_ev_la_sector_outcomes_2022_2026.csv`
- `data/processed/globe_life_ev_la_sector_change_2025_26_vs_2022_23.csv`
- `data/processed/globe_life_recent_optimal_ev_la_by_sector.csv`
- `data/processed/rangers_current_roster_globe_life_suppression_impact.csv`
- `data/processed/rangers_recent_globe_life_player_suppressed_bins.csv`
