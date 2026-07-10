#!/usr/bin/env python3
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PROCESSED = ROOT / "data" / "processed"
REPORTS = ROOT / "reports"


def fmt(value: float, places: int = 3) -> str:
    if pd.isna(value):
        return ""
    return f"{value:.{places}f}"


def pct(value: float, places: int = 1) -> str:
    if pd.isna(value):
        return ""
    return f"{100 * value:.{places}f}%"


def ordinal(value: int) -> str:
    if 10 <= value % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(value % 10, "th")
    return f"{value}{suffix}"


def row_for(df: pd.DataFrame, season: int, split_col: str, split: str) -> pd.Series:
    return df[(df["Season"] == season) & (df[split_col] == split)].iloc[0]


def main() -> None:
    fg = pd.read_csv(PROCESSED / "fangraphs_rangers_team_batting_2022_2026.csv")
    statcast = pd.read_csv(PROCESSED / "savant_rangers_statcast_home_road_2022_2026.csv")
    visitors = pd.read_csv(PROCESSED / "savant_globe_life_rangers_vs_visitors_2022_2026.csv")
    park = pd.read_csv(PROCESSED / "savant_globe_life_park_factors_2022_2026.csv")
    distance = pd.read_csv(PROCESSED / "savant_globe_life_distance_environment_2022_2026.csv")
    manifest = json.loads((PROCESSED / "manifest.json").read_text())

    game_dates = pd.read_csv(RAW / "savant_statcast_rangers_batting_2026.csv", usecols=["game_date"])
    latest_game = pd.to_datetime(game_dates["game_date"]).max()
    latest_label = f"{latest_game.strftime('%B')} {latest_game.day}, {latest_game.year}"

    home_2026 = row_for(fg, 2026, "split", "home")
    away_2026 = row_for(fg, 2026, "split", "away")
    home_sc_2026 = row_for(statcast, 2026, "split", "home")
    away_sc_2026 = row_for(statcast, 2026, "split", "away")
    rangers_glf_2026 = row_for(visitors, 2026, "group", "Rangers")
    visitors_glf_2026 = row_for(visitors, 2026, "group", "Visitors")
    park_2026 = park[park["key_year"] == 2026].iloc[0]

    lines = [
        "# Texas Rangers Hitting, 2022-Present",
        "",
        f"Data refreshed through Baseball Savant games dated {latest_label}. {manifest['created_at_local_note']}",
        "",
        "## Bottom Line",
        "",
        f"Texas still has a meaningful 2026 home/road offensive split, but the home offense has improved from the very early-season snapshot. FanGraphs has the Rangers at {home_2026['wRC+']:.0f} home wRC+ ({ordinal(int(home_2026['wRC+_rank']))} in MLB) versus {away_2026['wRC+']:.0f} on the road ({ordinal(int(away_2026['wRC+_rank']))}). Home OPS is {fmt(home_2026['OPS'])}, compared with {fmt(away_2026['OPS'])} away.",
        "",
        f"The venue signal has also moderated. Baseball Savant's 2026 Globe Life factors are {int(park_2026['index_runs'])} for runs and {int(park_2026['index_hr'])} for home runs. That still indicates run suppression, but the HR factor is now near neutral rather than the severe early-season reading.",
        "",
        f"Visitors are experiencing some of the same results pressure: at Globe Life in 2026, Texas has a {fmt(rangers_glf_2026['woba'])} wOBA and visitors have a {fmt(visitors_glf_2026['woba'])} wOBA. But visitors own the stronger expected contact profile ({fmt(visitors_glf_2026['xwoba_approx'])} approximate xwOBA versus {fmt(rangers_glf_2026['xwoba_approx'])} for Texas), so the Rangers still have a lineup/contact-quality component beyond the park itself.",
        "",
        "## FanGraphs Team Splits",
        "",
        "| Season | Split | wRC+ | MLB Rank | AVG | OBP | SLG | OPS | ISO | HR |",
        "|---:|:---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]

    fg_table = fg[fg["split"].isin(["home", "away"])].sort_values(["Season", "split"])
    for _, row in fg_table.iterrows():
        lines.append(
            f"| {int(row['Season'])} | {row['split'].title()} | {row['wRC+']:.0f} | "
            f"{ordinal(int(row['wRC+_rank']))} | {fmt(row['AVG'])} | {fmt(row['OBP'])} | "
            f"{fmt(row['SLG'])} | {fmt(row['OPS'])} | {fmt(row['ISO'])} | {int(row['HR'])} |"
        )

    lines.extend(
        [
            "",
            "## Statcast Contact",
            "",
            f"In 2026, the Rangers' road contact is stronger than their home contact: {fmt(away_sc_2026['xwoba_approx'])} versus {fmt(home_sc_2026['xwoba_approx'])} approximate xwOBA, with a {pct(away_sc_2026['hard_hit_rate'])} road hard-hit rate versus {pct(home_sc_2026['hard_hit_rate'])} at home.",
            "",
            "| Season | Split | wOBA | approx xwOBA | Avg EV | HardHit% | Barrel/BBE | xwOBAcon | xSLGcon |",
            "|---:|:---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    sc_table = statcast[statcast["Season"] >= 2023].sort_values(["Season", "split"])
    for row in sc_table.itertuples(index=False):
        lines.append(
            f"| {int(row.Season)} | {row.split.title()} | {fmt(row.woba)} | {fmt(row.xwoba_approx)} | "
            f"{row.avg_ev:.1f} | {pct(row.hard_hit_rate)} | {pct(row.barrel_rate_bbe)} | "
            f"{fmt(row.xwoba_contact)} | {fmt(row.xslg_contact)} |"
        )

    lines.extend(
        [
            "",
            "## Globe Life Park Factors",
            "",
            "| Season | Runs | wOBA | HR | xwOBAcon | Extra Distance | Environment Extra Distance |",
            "|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    distance_by_year = distance.set_index("year")
    for row in park.sort_values("key_year").itertuples(index=False):
        dist = distance_by_year.loc[int(row.key_year)]
        lines.append(
            f"| {int(row.key_year)} | {int(row.index_runs)} | {int(row.index_woba)} | "
            f"{int(row.index_hr)} | {int(row.index_xwobacon)} | {dist['extra_distance']:.1f} ft | "
            f"{dist['environment_extra_distance']:.1f} ft |"
        )

    lines.extend(
        [
            "",
            "## Rangers vs Visitors at Globe Life",
            "",
            "| Season | Group | wOBA | approx xwOBA | HR | HR/PA | Avg EV | HardHit% | Barrel/BBE | xwOBAcon | xSLGcon |",
            "|---:|:---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for row in visitors.sort_values(["Season", "group"]).itertuples(index=False):
        lines.append(
            f"| {int(row.Season)} | {row.group} | {fmt(row.woba)} | {fmt(row.xwoba_approx)} | "
            f"{int(row.hr)} | {pct(row.hr_per_pa)} | {row.avg_ev:.1f} | {pct(row.hard_hit_rate)} | "
            f"{pct(row.barrel_rate_bbe)} | {fmt(row.xwoba_contact)} | {fmt(row.xslg_contact)} |"
        )

    lines.extend(
        [
            "",
            "## Interpretation",
            "",
            "1. The 2026 home offense remains below the road offense, especially in expected contact and hard-hit rate.",
            "2. Globe Life still suppresses total runs, but its 2026 home-run factor has moved close to neutral as the sample has grown.",
            "3. Visitors have nearly the same actual 2026 wOBA at Globe Life as Texas, confirming a shared park effect.",
            "4. Visitors' stronger expected contact metrics show that the Rangers' home problem is not purely environmental.",
            "5. The sector analysis remains the better tool for the carry question because it controls for EV, launch angle, and spray direction.",
            "",
            "## Main Files",
            "",
            "- `data/processed/rangers_hitting_combined_summary_2022_2026.csv`",
            "- `data/processed/savant_globe_life_rangers_vs_visitors_2022_2026.csv`",
            "- `data/processed/savant_globe_life_park_factors_2022_2026.csv`",
            "- `reports/globe_life_sector_suppression.md`",
            "- `reports/globe_life_ev_la_countermeasures.md`",
        ]
    )

    REPORTS.mkdir(parents=True, exist_ok=True)
    (REPORTS / "rangers_hitting_2022_present.md").write_text("\n".join(lines) + "\n")
    print("Wrote reports/rangers_hitting_2022_present.md")


if __name__ == "__main__":
    main()
