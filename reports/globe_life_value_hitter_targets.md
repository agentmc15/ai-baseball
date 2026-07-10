# Globe Life Field Value Hitter Screen

Goal: find non-Rangers hitters whose recent batted-ball shape should be less exposed to the 2025-2026 Globe Life carry suppression, without simply returning the best hitters in baseball.

Data pulled: Baseball Savant Statcast batted balls for all MLB hitters in 2025 and 2026 to date, FanGraphs all-player batting leader data for 2025 and 2026, and Baseball-Reference standard batting tables for OPS+. The park-impact layer reuses the Globe Life matched EV/LA/sector bins from the earlier suppression analysis.

Eligibility filter: non-Rangers, at least 90 recent Statcast batted balls, at least 150 FanGraphs PA across 2025-2026, 85-125 weighted wRC+, and at least one playable contact-quality marker: 32% hard-hit rate, .350 xwOBA on contact, or 24% line-drive rate. I also added a value screen to remove obvious star-tier targets: no more than 3.5 FanGraphs WAR, no more than 30 HR, and either no more than 115 wRC+ or fewer than 525 PA.

Score weighting: low projected Globe Life carry loss per 100 BBE, low dead-zone rate, low severe-loss rate, hard low-line-drive rate, pull-side hard-air rate, xwOBA on contact, and a small wRC+ floor. This is a park-fit screen, not a contract, health, defense, or trade-cost model.

## Top 50 Park-Fit Targets

| Rk | Player | Team | Bats | PA | OPS+ | wRC+ | Score | Loss/100 BBE | Dead-zone | Hard low-line | Pull hard-air | xwOBAcon | Fit note |
|---:|---|---:|:---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | Rob Refsnyder | SEA | R | 328 | 93 | 90 | 80.2 | 57 | 3.4% | 11.7% | 7.8% | 0.369 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 2 | Gary Sánchez | MIL | R | 271 | 115 | 119 | 79.8 | 91 | 1.2% | 11.8% | 9.4% | 0.388 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 3 | Samuel Basallo | BAL | L | 403 | 98 | 97 | 79.7 | 48 | 2.3% | 11.4% | 4.9% | 0.400 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 4 | Brandon Valenzuela | TOR | S | 180 | 99 | 107 | 79.5 | 67 | 3.5% | 11.3% | 7.0% | 0.387 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 5 | Carter Jensen | KC | L | 401 | 121 | 114 | 73.5 | 79 | 3.5% | 12.2% | 5.5% | 0.393 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact; hard low-line contact |
| 6 | Bryce Eldridge | SF | L | 237 | 115 | 114 | 72.0 | 64 | 3.5% | 12.0% | 2.8% | 0.454 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 7 | Alex Jackson | MIN | R | 153 | 111 | 113 | 71.4 | 56 | 3.3% | 10.0% | 8.9% | 0.343 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 8 | Agustín Ramírez | MIA | R | 714 | 92 | 89 | 70.9 | 47 | 3.5% | 10.7% | 4.7% | 0.371 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 9 | CJ Kayfus | CLE | L | 163 | 93 | 94 | 69.3 | 101 | 1.0% | 10.9% | 7.9% | 0.406 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 10 | Joey Loperfido | HOU | L | 224 | 108 | 113 | 69.0 | 84 | 3.5% | 11.9% | 4.9% | 0.373 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 11 | Davis Schneider | TOR | R | 345 | 97 | 107 | 69.0 | 75 | 2.1% | 9.5% | 7.4% | 0.350 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 12 | Jorge Soler | LAA | R | 607 | 93 | 91 | 68.5 | 74 | 2.8% | 9.8% | 7.0% | 0.382 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 13 | Heriberto Hernández | MIA | R | 506 | 119 | 116 | 66.2 | 79 | 4.7% | 10.9% | 5.0% | 0.427 | low projected carry penalty |
| 14 | Nathaniel Lowe | CIN | L | 829 | 98 | 96 | 66.0 | 72 | 4.1% | 10.9% | 4.7% | 0.384 | low projected carry penalty |
| 15 | Tyler O'Neill | BAL | R | 375 | 86 | 87 | 65.9 | 62 | 4.7% | 9.5% | 7.8% | 0.413 | low projected carry penalty; has 26-31 degree power shape |
| 16 | Wilmer Flores | SF | R | 463 | 96 | 95 | 65.9 | 38 | 1.2% | 6.6% | 5.4% | 0.304 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 17 | Rhys Hoskins | CLE | R | 587 | 101 | 104 | 65.9 | 95 | 3.1% | 10.7% | 8.9% | 0.361 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 18 | Tommy Edman | LAD | S | 444 | 93 | 92 | 65.6 | 64 | 3.6% | 10.7% | 4.2% | 0.364 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 19 | Mitch Garver | SEA | R | 414 | 85 | 89 | 65.5 | 63 | 3.7% | 10.3% | 5.4% | 0.363 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 20 | Brooks Baldwin | CWS | S | 328 | 93 | 92 | 65.2 | 78 | 6.4% | 11.4% | 7.3% | 0.389 | low projected carry penalty |
| 21 | José Tena | WSH | L | 351 | 92 | 90 | 65.0 | 81 | 3.1% | 11.6% | 3.1% | 0.379 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 22 | José Fermín | STL | R | 232 | 111 | 111 | 64.7 | 84 | 0.6% | 6.7% | 7.3% | 0.306 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 23 | Jesús Sánchez | TOR | L | 731 | 97 | 98 | 64.5 | 78 | 3.1% | 11.0% | 4.1% | 0.389 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 24 | Dominic Smith | ATL | L | 447 | 104 | 101 | 63.9 | 74 | 4.7% | 11.5% | 5.6% | 0.341 | low projected carry penalty |
| 25 | Yoán Moncada | LAA | L | 419 | 104 | 104 | 63.7 | 87 | 4.2% | 11.3% | 6.7% | 0.368 | low projected carry penalty |
| 26 | Will Wagner | SD | L | 194 | 77 | 86 | 63.7 | 54 | 1.6% | 10.1% | 0.8% | 0.326 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 27 | TJ Rumfield | COL | L | 368 | 123 | 123 | 63.5 | 73 | 3.7% | 9.3% | 5.9% | 0.324 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 28 | Coby Mayo | BAL | R | 535 | 87 | 89 | 62.6 | 82 | 2.2% | 9.7% | 5.7% | 0.370 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 29 | Trevor Story | BOS | R | 830 | 95 | 89 | 62.3 | 87 | 3.1% | 11.2% | 4.8% | 0.391 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 30 | Luke Keaschall | MIN | R | 549 | 108 | 112 | 62.3 | 70 | 1.7% | 8.2% | 4.2% | 0.304 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 31 | Kristian Campbell | BOS | R | 263 | 88 | 86 | 62.3 | 33 | 3.2% | 10.3% | 1.9% | 0.347 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 32 | Romy Gonzalez | BOS | R | 369 | 132 | 124 | 61.8 | 96 | 4.7% | 15.6% | 4.3% | 0.432 | low projected carry penalty; hard low-line contact |
| 33 | Ryan Vilade | TB | R | 166 | 105 | 104 | 61.6 | 65 | 1.8% | 7.1% | 5.3% | 0.354 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 34 | Owen Caissie | MIA | L | 273 | 105 | 96 | 61.2 | 97 | 6.2% | 11.8% | 6.9% | 0.464 | low projected carry penalty |
| 35 | Javier Sanoja | MIA | R | 574 | 96 | 92 | 61.2 | 59 | 1.1% | 10.1% | 2.5% | 0.287 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 36 | Mark Vientos | NYM | R | 716 | 89 | 89 | 60.9 | 106 | 2.9% | 12.8% | 5.9% | 0.391 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact; hard low-line contact |
| 37 | Gavin Lux | CIN | L | 503 | 99 | 102 | 60.8 | 50 | 3.6% | 9.3% | 3.6% | 0.335 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 38 | Jordan Walker | STL | R | 776 | 106 | 104 | 60.5 | 84 | 3.9% | 10.6% | 5.7% | 0.423 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 39 | Noelvi Marte | CIN | R | 485 | 95 | 94 | 60.3 | 52 | 2.7% | 6.9% | 5.1% | 0.369 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 40 | Jac Caglianone | KC | L | 565 | 90 | 86 | 59.8 | 90 | 3.6% | 14.9% | 4.4% | 0.438 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact; hard low-line contact |
| 41 | Kyle Karros | COL | R | 462 | 92 | 90 | 59.7 | 81 | 2.7% | 10.5% | 4.4% | 0.351 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 42 | Miguel Rojas | LAD | R | 470 | 102 | 101 | 59.6 | 66 | 2.4% | 8.9% | 4.1% | 0.319 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 43 | J.T. Realmuto | PHI | R | 796 | 83 | 87 | 59.5 | 91 | 4.1% | 12.5% | 4.8% | 0.370 | low projected carry penalty; hard low-line contact |
| 44 | Brett Baty | NYM | L | 744 | 93 | 95 | 59.4 | 89 | 4.4% | 11.9% | 4.4% | 0.397 | low projected carry penalty |
| 45 | Joey Bart | ATL | R | 423 | 92 | 97 | 58.6 | 55 | 5.2% | 9.1% | 4.4% | 0.378 | low projected carry penalty |
| 46 | Masataka Yoshida | BOS | L | 396 | 96 | 90 | 58.5 | 61 | 3.2% | 10.5% | 3.2% | 0.316 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 47 | Edmundo Sosa | PHI | R | 419 | 93 | 95 | 58.4 | 87 | 2.9% | 10.1% | 5.2% | 0.374 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 48 | Lawrence Butler | ATH | L | 889 | 85 | 88 | 58.3 | 91 | 2.0% | 13.3% | 2.2% | 0.381 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact; hard low-line contact |
| 49 | Austin Martin | MIN | R | 450 | 100 | 106 | 58.1 | 79 | 1.0% | 9.1% | 3.9% | 0.334 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 50 | Harrison Bader | SF | R | 612 | 106 | 109 | 58.0 | 115 | 2.6% | 11.9% | 7.0% | 0.364 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |

## Quick Read

The names at the top are not all the same type of hitter. Some avoid the problem by staying off the high, center-lane carry band; others add value because their damage tends to be hard line drives or pull-side air rather than middle-field carry that dies at the warning track.

My first-pass shortlist from the screen:
- Rob Refsnyder (SEA): low projected carry penalty; avoids CF/RCF/RF dead-zone contact; 93 OPS+, 90 wRC+, 57 projected lost ft per 100 BBE.
- Gary Sánchez (MIL): low projected carry penalty; avoids CF/RCF/RF dead-zone contact; 115 OPS+, 119 wRC+, 91 projected lost ft per 100 BBE.
- Samuel Basallo (BAL): low projected carry penalty; avoids CF/RCF/RF dead-zone contact; 98 OPS+, 97 wRC+, 48 projected lost ft per 100 BBE.
- Brandon Valenzuela (TOR): low projected carry penalty; avoids CF/RCF/RF dead-zone contact; 99 OPS+, 107 wRC+, 67 projected lost ft per 100 BBE.
- Carter Jensen (KC): low projected carry penalty; avoids CF/RCF/RF dead-zone contact; hard low-line contact; 121 OPS+, 114 wRC+, 79 projected lost ft per 100 BBE.

## Output Files

- `data/processed/globe_life_value_hitter_screen_top20.csv`
- `data/processed/globe_life_value_hitter_screen_top50.csv`
- `data/processed/globe_life_value_hitter_screen_all.csv`
- `data/raw/savant_statcast_all_batters_bbe_2025_2026.csv`
- `data/raw/fangraphs_all_player_batting_2025_2026.csv`
- `data/raw/baseball_reference_player_batting_ops_plus_2025_2026.csv`
