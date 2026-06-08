# Globe Life Field Value Hitter Screen

Goal: find non-Rangers hitters whose recent batted-ball shape should be less exposed to the 2025-2026 Globe Life carry suppression, without simply returning the best hitters in baseball.

Data pulled: Baseball Savant Statcast batted balls for all MLB hitters in 2025 and 2026 to date, FanGraphs all-player batting leader data for 2025 and 2026, and Baseball-Reference standard batting tables for OPS+. The park-impact layer reuses the Globe Life matched EV/LA/sector bins from the earlier suppression analysis.

Eligibility filter: non-Rangers, at least 90 recent Statcast batted balls, at least 150 FanGraphs PA across 2025-2026, 85-125 weighted wRC+, and at least one playable contact-quality marker: 32% hard-hit rate, .350 xwOBA on contact, or 24% line-drive rate. I also added a value screen to remove obvious star-tier targets: no more than 3.5 FanGraphs WAR, no more than 30 HR, and either no more than 115 wRC+ or fewer than 525 PA.

Score weighting: low projected Globe Life carry loss per 100 BBE, low dead-zone rate, low severe-loss rate, hard low-line-drive rate, pull-side hard-air rate, xwOBA on contact, and a small wRC+ floor. This is a park-fit screen, not a contract, health, defense, or trade-cost model.

## Top 50 Park-Fit Targets

| Rk | Player | Team | Bats | PA | OPS+ | wRC+ | Score | Loss/100 BBE | Dead-zone | Hard low-line | Pull hard-air | xwOBAcon | Fit note |
|---:|---|---:|:---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | Rob Refsnyder | SEA | R | 301 | 102 | 99 | 79.9 | 55 | 3.7% | 11.2% | 8.6% | 0.385 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 2 | Samuel Basallo | BAL | L | 311 | 104 | 101 | 78.1 | 67 | 1.5% | 12.7% | 4.4% | 0.413 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact; hard low-line contact |
| 3 | Richie Palacios | TB | L | 197 | 104 | 109 | 75.7 | 50 | 0.8% | 11.7% | 3.1% | 0.330 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 4 | Weston Wilson | BAL | R | 171 | 82 | 87 | 72.1 | 41 | 2.9% | 6.7% | 7.6% | 0.388 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 5 | Agustín Ramírez | MIA | R | 714 | 92 | 90 | 71.1 | 38 | 3.5% | 10.7% | 4.7% | 0.371 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 6 | Tristan Gray | MIN | L | 206 | 94 | 93 | 70.3 | 73 | 5.1% | 15.3% | 7.3% | 0.418 | low projected carry penalty; hard low-line contact |
| 7 | Carson Benge | NYM | L | 238 | 94 | 97 | 70.0 | 88 | 4.8% | 12.7% | 6.0% | 0.406 | low projected carry penalty; hard low-line contact |
| 8 | Davis Schneider | TOR | R | 316 | 97 | 107 | 69.6 | 75 | 1.8% | 10.0% | 7.6% | 0.351 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 9 | Gary Sánchez | MIL | R | 222 | 107 | 111 | 68.2 | 99 | 1.5% | 10.4% | 8.9% | 0.372 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 10 | Carter Jensen | KC | L | 289 | 105 | 100 | 68.1 | 43 | 3.4% | 8.4% | 5.0% | 0.382 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 11 | Harrison Bader | SF | R | 612 | 107 | 109 | 68.1 | 101 | 2.6% | 11.9% | 7.0% | 0.364 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 12 | Luis Robert Jr. | NYM | R | 529 | 86 | 86 | 67.9 | 58 | 2.6% | 9.4% | 4.7% | 0.387 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 13 | Mark Vientos | NYM | R | 665 | 89 | 90 | 67.7 | 98 | 3.0% | 13.0% | 5.4% | 0.392 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact; hard low-line contact |
| 14 | Yoán Moncada | LAA | L | 419 | 104 | 104 | 67.6 | 86 | 4.2% | 11.3% | 6.7% | 0.368 | low projected carry penalty |
| 15 | Jesús Sánchez | TOR | L | 692 | 98 | 98 | 67.0 | 84 | 3.1% | 11.1% | 4.1% | 0.393 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 16 | Trevor Story | BOS | R | 830 | 96 | 89 | 66.3 | 89 | 3.1% | 11.2% | 4.8% | 0.391 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 17 | Brooks Baldwin | CWS | S | 328 | 93 | 92 | 65.8 | 82 | 6.4% | 11.4% | 7.3% | 0.389 | low projected carry penalty |
| 18 | Wilmer Flores | SF | R | 463 | 97 | 95 | 65.8 | 40 | 1.2% | 6.6% | 5.4% | 0.304 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 19 | Dominic Smith | ATL | L | 374 | 123 | 118 | 65.7 | 84 | 5.3% | 11.7% | 6.4% | 0.365 | low projected carry penalty |
| 20 | CJ Kayfus | CLE | L | 163 | 93 | 94 | 65.7 | 112 | 1.0% | 10.9% | 7.9% | 0.406 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 21 | Brett Baty | NYM | L | 646 | 100 | 102 | 65.6 | 79 | 4.8% | 11.4% | 4.5% | 0.403 | low projected carry penalty |
| 22 | Jorge Soler | LAA | R | 558 | 93 | 91 | 65.1 | 76 | 2.7% | 9.4% | 6.7% | 0.384 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 23 | Nolan Arenado | AZ | R | 658 | 96 | 95 | 64.2 | 75 | 1.4% | 8.9% | 6.1% | 0.317 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 24 | Romy Gonzalez | BOS | R | 341 | 131 | 123 | 63.4 | 99 | 4.6% | 15.5% | 4.6% | 0.432 | low projected carry penalty; hard low-line contact |
| 25 | Nathaniel Lowe | CIN | L | 762 | 100 | 98 | 63.3 | 85 | 4.4% | 10.9% | 5.0% | 0.387 | low projected carry penalty |
| 26 | Kristian Campbell | BOS | R | 263 | 89 | 86 | 62.4 | 37 | 3.2% | 10.3% | 1.9% | 0.347 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 27 | Colt Keith | DET | L | 655 | 100 | 101 | 61.8 | 93 | 4.9% | 14.0% | 4.9% | 0.385 | low projected carry penalty; hard low-line contact |
| 28 | Jordan Walker | STL | R | 656 | 103 | 103 | 60.7 | 77 | 3.7% | 9.8% | 5.4% | 0.415 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 29 | Carson Kelly | CHC | R | 592 | 116 | 113 | 60.6 | 88 | 3.8% | 10.3% | 5.3% | 0.346 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 30 | Trevor Larnach | MIN | L | 755 | 102 | 105 | 60.6 | 89 | 4.3% | 10.6% | 6.1% | 0.357 | low projected carry penalty |
| 31 | Dylan Beavers | BAL | L | 256 | 110 | 114 | 60.6 | 73 | 5.9% | 6.6% | 7.9% | 0.369 | low projected carry penalty |
| 32 | Heriberto Hernández | MIA | R | 418 | 110 | 109 | 60.5 | 94 | 3.4% | 11.0% | 4.6% | 0.414 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 33 | Mitch Garver | SEA | R | 385 | 83 | 87 | 59.9 | 73 | 3.9% | 10.1% | 4.8% | 0.352 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 34 | Miles Mastrobuoni | SEA | L | 175 | 81 | 85 | 59.7 | 92 | 2.3% | 13.3% | 1.6% | 0.347 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact; hard low-line contact |
| 35 | Gavin Lux | CIN | L | 503 | 98 | 102 | 59.4 | 65 | 3.6% | 9.3% | 3.6% | 0.335 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 36 | Luke Keaschall | MIN | R | 452 | 100 | 103 | 58.6 | 79 | 1.8% | 8.1% | 3.9% | 0.304 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 37 | Masataka Yoshida | BOS | L | 343 | 97 | 91 | 58.6 | 53 | 2.9% | 10.7% | 2.9% | 0.314 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 38 | Austin Riley | ATL | R | 712 | 98 | 96 | 58.3 | 96 | 4.6% | 12.8% | 4.2% | 0.419 | low projected carry penalty; hard low-line contact |
| 39 | Nick Gonzales | PIT | R | 646 | 93 | 94 | 58.3 | 75 | 3.1% | 10.2% | 2.9% | 0.349 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 40 | Matt Wallner | MIN | L | 527 | 96 | 100 | 57.8 | 73 | 5.9% | 7.9% | 9.0% | 0.403 | low projected carry penalty |
| 41 | Colby Thomas | ATH | R | 183 | 85 | 87 | 57.5 | 110 | 2.7% | 9.1% | 10.9% | 0.424 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact; pull-side hard air |
| 42 | Jordan Westburg | BAL | R | 352 | 114 | 115 | 56.7 | 91 | 3.6% | 9.6% | 6.4% | 0.398 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 43 | Brayan Rocchio | CLE | S | 618 | 92 | 94 | 56.6 | 70 | 2.4% | 8.4% | 5.5% | 0.325 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 44 | Jasson Domínguez | NYY | S | 461 | 99 | 101 | 56.6 | 66 | 4.4% | 9.1% | 3.0% | 0.374 | low projected carry penalty |
| 45 | Chase DeLauter | CLE | L | 251 | 108 | 109 | 56.4 | 111 | 4.2% | 14.7% | 4.2% | 0.354 | low projected carry penalty; hard low-line contact |
| 46 | Isaac Collins | KC | S | 651 | 107 | 112 | 56.0 | 87 | 3.7% | 9.6% | 4.2% | 0.341 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 47 | Jahmai Jones | DET | R | 236 | 113 | 115 | 55.8 | 173 | 2.7% | 14.9% | 7.4% | 0.453 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact; hard low-line contact |
| 48 | Andrew Vaughn | MIL | R | 532 | 105 | 106 | 55.6 | 101 | 5.2% | 11.5% | 4.8% | 0.388 | low projected carry penalty |
| 49 | Luis Arraez | SF | L | 948 | 109 | 109 | 55.2 | 82 | 1.2% | 6.0% | 3.2% | 0.292 | low projected carry penalty; avoids CF/RCF/RF dead-zone contact |
| 50 | Victor Caratini | MIN | L | 564 | 92 | 95 | 54.9 | 91 | 7.2% | 10.4% | 6.5% | 0.361 | low projected carry penalty |

## Quick Read

The names at the top are not all the same type of hitter. Some avoid the problem by staying off the high, center-lane carry band; others add value because their damage tends to be hard line drives or pull-side air rather than middle-field carry that dies at the warning track.

My first-pass shortlist from the screen:
- Rob Refsnyder (SEA): low projected carry penalty; avoids CF/RCF/RF dead-zone contact; 102 OPS+, 99 wRC+, 55 projected lost ft per 100 BBE.
- Samuel Basallo (BAL): low projected carry penalty; avoids CF/RCF/RF dead-zone contact; hard low-line contact; 104 OPS+, 101 wRC+, 67 projected lost ft per 100 BBE.
- Richie Palacios (TB): low projected carry penalty; avoids CF/RCF/RF dead-zone contact; 104 OPS+, 109 wRC+, 50 projected lost ft per 100 BBE.
- Weston Wilson (BAL): low projected carry penalty; avoids CF/RCF/RF dead-zone contact; 82 OPS+, 87 wRC+, 41 projected lost ft per 100 BBE.
- Agustín Ramírez (MIA): low projected carry penalty; avoids CF/RCF/RF dead-zone contact; 92 OPS+, 90 wRC+, 38 projected lost ft per 100 BBE.

## Output Files

- `data/processed/globe_life_value_hitter_screen_top50.csv`
- `data/processed/globe_life_value_hitter_screen_all.csv`
- `data/raw/savant_statcast_all_batters_bbe_2025_2026.csv`
- `data/raw/fangraphs_all_player_batting_2025_2026.csv`
- `data/raw/baseball_reference_player_batting_ops_plus_2025_2026.csv`
