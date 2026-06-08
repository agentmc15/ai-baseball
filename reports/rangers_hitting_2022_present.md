# Texas Rangers Hitting, 2022-Present

Data pulled on May 25, 2026 CDT. The 2026 rows are partial-season data; Baseball Savant raw pitch data was pulled with `game_date_lt=2026-05-26`.

## Bottom Line

The home-hitting problem is not a 2022-present constant. It is mostly a 2025-2026 problem.

From 2022-2024, Texas was either neutral or better at Globe Life Field than on the road by FanGraphs wRC+. In 2023, the home offense was elite: 133.5 home wRC+, 1st in MLB, with 143 home HR. The collapse starts in 2025 and continues into early 2026: 86.8 home wRC+ in 2025, 28th in MLB, and 80.0 home wRC+ through the 2026 pull, 27th in MLB.

The biggest baseball reason is power conversion at home. The home ISO path goes .222 in 2023, .154 in 2024, .137 in 2025, and .112 in early 2026. Home HR fell from 143 in 2023 to 90 in 2024, 78 in 2025, and 13 so far in 2026.

The environment question is real. Baseball Savant and FanGraphs both show Globe Life Field flipping from a hitter/HR-friendly run environment in 2023 to a run-suppressing park in 2024-2026. Savant has Globe Life at 112 runs / 133 HR in 2023, then 90 / 105 in 2024, 83 / 80 in 2025, and 74 / 70 in early 2026. FanGraphs 1-year basic park factor similarly moves from 108.5 in 2023 to 92.7 in 2024 and 91.0 in 2025.

## FanGraphs Team Splits

| Season | Split | wRC+ | MLB Rank | OPS | SLG | ISO | HR |
|---:|:---|---:|---:|---:|---:|---:|---:|
| 2022 | Home | 101 | 17 | .709 | .403 | .162 | 101 |
| 2022 | Away | 94 | 20 | .684 | .388 | .152 | 97 |
| 2023 | Home | 134 | 1 | .844 | .495 | .222 | 143 |
| 2023 | Away | 103 | 9 | .737 | .411 | .159 | 90 |
| 2024 | Home | 102 | 14 | .703 | .393 | .154 | 90 |
| 2024 | Away | 91 | 22 | .669 | .368 | .131 | 86 |
| 2025 | Home | 87 | 28 | .660 | .363 | .137 | 78 |
| 2025 | Away | 97 | 17 | .706 | .399 | .156 | 97 |
| 2026 | Home | 80 | 27 | .621 | .329 | .112 | 13 |
| 2026 | Away | 109 | 5 | .735 | .405 | .159 | 37 |

## Statcast Contact Read

The 2025 home offense had better underlying contact than the results suggest. At home, Texas had a .301 Statcast wOBA but an approximate .313 xwOBA, with 41.5% hard-hit and 9.3% barrels per batted ball. That profile is not great, but it does not look like a bottom-three offense on contact alone.

Early 2026 is different. Home contact quality has actually dropped: approximate xwOBA .297, barrel rate 6.9%, and xSLG on contact .484. The road side is much stronger: .332 approximate xwOBA, 9.0% barrel rate, and .570 xSLG on contact.

| Season | Split | wOBA | approx xwOBA | Avg EV | HardHit% | Barrel/BBE | xwOBAcon | xSLGcon |
|---:|:---|---:|---:|---:|---:|---:|---:|---:|
| 2023 | Home | .372 | .345 | 90.0 | 42.9% | 10.2% | .403 | .619 |
| 2024 | Home | .315 | .314 | 88.6 | 40.0% | 7.9% | .364 | .534 |
| 2025 | Home | .301 | .313 | 88.9 | 41.5% | 9.3% | .368 | .549 |
| 2026 | Home | .287 | .297 | 89.4 | 41.1% | 6.9% | .339 | .484 |

## Hitter-Level Notes

In 2025 at home, the lineup had too many volume spots below average:

| Player | Home PA | Home wRC+ | Home SLG | Statcast approx xwOBA - wOBA |
|:---|---:|---:|---:|---:|
| Josh Jung | 270 | 75 | .337 | +.007 |
| Adolis Garcia | 267 | 86 | .406 | +.017 |
| Marcus Semien | 261 | 78 | .314 | +.040 |
| Jonah Heim | 200 | 57 | .282 | +.004 |
| Jake Burger | 184 | 82 | .386 | +.036 |
| Joc Pederson | 149 | 62 | .313 | +.042 |

Corey Seager, Josh Smith, and Wyatt Langford carried the useful home production in 2025. The broader issue was that the middle/lower half did not turn hard contact into enough bases.

## Globe Life Field Environment

Baseball Savant park factors show a clear shift:

| Season | Runs | wOBA | HR | xwOBAcon | Notes |
|---:|---:|---:|---:|---:|:---|
| 2022 | 104 | 102 | 113 | 101 | Slightly hitter-friendly |
| 2023 | 112 | 106 | 133 | 102 | Very hitter/HR-friendly |
| 2024 | 90 | 95 | 105 | 99 | Runs suppressed, HR roughly neutral-to-positive |
| 2025 | 83 | 91 | 80 | 99 | Strong run and HR suppression |
| 2026 | 74 | 86 | 70 | 93 | Early sample, very pitcher-friendly |

Savant's distance/environment table also changed. Extra distance at Globe Life was +7.7 feet in 2022 and +5.2 in 2023, then -0.1 in 2024 and -0.9 in 2025. The residual "environment extra distance" moved from +3.9 and +1.8 in 2022-2023 to -4.1 and -4.9 in 2024-2025. That suggests something about the venue conditions was less favorable for ball carry in 2024-2025, though 2026's early distance data has bounced positive while run/HR park factors remain low.

Official Rangers game notes also show roof status matters. Through Sept. 8, 2025, only 57 of 426 regular-season games at Globe Life Field had started with the roof open. Rangers and opponents combined for a higher offensive environment when open: 10.04 runs/game and 2.74 HR/game with the roof open versus 8.60 runs/game and 2.37 HR/game closed.

## Rangers vs Visitors at Globe Life

I also pulled all Baseball Savant pitch-level rows at Globe Life Field, then split batters by inning half: Rangers in the bottom half, visitors in the top half. This is the direct same-park comparison.

| Season | Group | wOBA | approx xwOBA | HR | HR/PA | Avg EV | HardHit% | Barrel/BBE | xwOBAcon | xSLGcon |
|---:|:---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2022 | Rangers | .317 | .307 | 101 | 3.4% | 88.4 | 38.0% | 8.2% | .364 | .538 |
| 2022 | Visitors | .331 | .326 | 97 | 3.1% | 88.6 | 39.4% | 8.4% | .376 | .553 |
| 2023 | Rangers | .372 | .345 | 143 | 4.6% | 90.0 | 42.9% | 10.2% | .403 | .619 |
| 2023 | Visitors | .326 | .311 | 113 | 3.7% | 88.8 | 40.0% | 8.7% | .365 | .550 |
| 2024 | Rangers | .315 | .314 | 90 | 3.1% | 88.6 | 40.0% | 7.9% | .364 | .534 |
| 2024 | Visitors | .294 | .307 | 94 | 3.1% | 88.6 | 39.6% | 8.0% | .369 | .541 |
| 2025 | Rangers | .301 | .313 | 78 | 2.7% | 88.9 | 41.5% | 9.3% | .368 | .549 |
| 2025 | Visitors | .282 | .306 | 72 | 2.4% | 88.5 | 40.4% | 8.7% | .363 | .543 |
| 2026 | Rangers | .287 | .297 | 13 | 1.8% | 89.4 | 41.1% | 6.9% | .339 | .484 |
| 2026 | Visitors | .273 | .307 | 19 | 2.5% | 89.4 | 42.3% | 8.0% | .365 | .532 |

Visitors do appear to have the same park-results issue in 2024-2026. Their actual wOBA at Globe Life fell from .326 in 2023 to .294 in 2024, .282 in 2025, and .273 in early 2026. Their expected contact did not collapse nearly as much, especially in 2025-2026, which is another clue that the park has been suppressing outcomes.

But the Rangers have an additional 2026 home-specific issue. Visitors have a better early-2026 expected profile at Globe Life than Texas: .307 approx xwOBA vs .297, 8.0% barrels per BBE vs 6.9%, .365 xwOBAcon vs .339, and .532 xSLGcon vs .484. So: yes, visitors are also being suppressed by the venue, but the Rangers' early-2026 home contact/power profile is weaker than the visitors' profile in the same park.

## Interpretation

The Rangers' home underperformance is probably a combined effect:

1. Lineup regression from the 2023 peak. The 2023 team was not merely "good at home"; it was the best home offense in baseball by wRC+.
2. Home power collapse. The fall in ISO and HR is the most visible difference, especially 2025-2026.
3. Park shift. Globe Life's measured environment became materially less friendly after 2023 by both FanGraphs and Savant.
4. Visitor suppression. Visiting teams at Globe Life also saw poor actual results in 2024-2026, especially in 2025-2026, so this is not purely a Rangers-only phenomenon.
5. 2025 contact/results gap. The 2025 home contact was mediocre-to-decent, but results lagged expected quality, which points to park conversion, batted-ball distribution, defense/luck, and sequencing.
6. 2026 contact gap. Early 2026 is not just bad luck at home; the Rangers' power contact itself is worse than both their road profile and the visitors' Globe Life profile.

## Files

Raw extracts:
- `data/raw/fangraphs_team_batting_2022_2026_all_splits.csv`
- `data/raw/fangraphs_rangers_player_batting_2022_2026_all_splits.csv`
- `data/raw/savant_statcast_rangers_batting_2022_2026.csv`
- `data/raw/savant_park_factors_year_2022_2026.csv`
- `data/raw/savant_park_factors_distance_2022_2026.csv`

Processed summaries:
- `data/processed/rangers_hitting_combined_summary_2022_2026.csv`
- `data/processed/fangraphs_rangers_team_batting_2022_2026.csv`
- `data/processed/savant_rangers_statcast_home_road_2022_2026.csv`
- `data/processed/savant_globe_life_rangers_vs_visitors_2022_2026.csv`
- `data/processed/savant_globe_life_park_factors_2022_2026.csv`
- `data/processed/savant_globe_life_distance_environment_2022_2026.csv`

Sources:
- FanGraphs Major League Leaderboards: https://www.fangraphs.com/leaders/major-league
- FanGraphs Guts Park Factors: https://www.fangraphs.com/tools/guts?type=pf
- Baseball Savant Statcast Search: https://baseballsavant.mlb.com/statcast_search
- Baseball Savant Statcast Park Factors: https://baseballsavant.mlb.com/leaderboard/statcast-park-factors
- Rangers game notes, Sept. 8, 2025: https://img.mlbstatic.com/mlb-images/image/upload/mlb/axgtruayle51bowz7ggh.pdf
