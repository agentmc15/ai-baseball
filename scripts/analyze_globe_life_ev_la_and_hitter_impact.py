#!/usr/bin/env python3
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PROCESSED = ROOT / "data" / "processed"
REPORTS = ROOT / "reports"

STATCAST_INPUT = RAW / "savant_statcast_globe_life_all_batters_2022_2026.csv"
ROSTER_INPUT = RAW / "mlb_statsapi_rangers_40man_roster_2026.json"
MATCHED_BINS_INPUT = PROCESSED / "globe_life_sector_matched_bins_2025_26_vs_2022_23.csv"

HOME_X = 125.42
HOME_Y = 198.27
SECTOR_ORDER = ["LF", "LCF", "CF", "RCF", "RF"]
EV_BANDS = [85, 90, 95, 100, 105, 110, 116]
EV_LABELS = ["85-89", "90-94", "95-99", "100-104", "105-109", "110+"]
LA_BANDS = [8, 14, 20, 26, 32, 38, 41]
LA_LABELS = ["8-13", "14-19", "20-25", "26-31", "32-37", "38-40"]


def numeric(df: pd.DataFrame, cols: list[str]) -> None:
    for col in cols:
        df[col] = pd.to_numeric(df[col], errors="coerce")


def sector_from_angle(angle: float) -> str:
    if angle < -27:
        return "LF"
    if angle < -9:
        return "LCF"
    if angle <= 9:
        return "CF"
    if angle <= 27:
        return "RCF"
    return "RF"


def load_roster() -> pd.DataFrame:
    data = json.loads(ROSTER_INPUT.read_text())
    rows = []
    for entry in data.get("roster", []):
        position = entry.get("position", {})
        if position.get("type") == "Pitcher":
            continue
        rows.append(
            {
                "batter": entry["person"]["id"],
                "roster_name": entry["person"]["fullName"],
                "roster_position": position.get("abbreviation"),
                "roster_status": entry.get("status", {}).get("description"),
            }
        )
    return pd.DataFrame(rows)


def load_batted_balls() -> pd.DataFrame:
    df = pd.read_csv(STATCAST_INPUT, low_memory=False)
    numeric(
        df,
        [
            "batter",
            "game_year",
            "hc_x",
            "hc_y",
            "launch_speed",
            "launch_angle",
            "hit_distance_sc",
            "woba_value",
            "woba_denom",
        ],
    )
    df = df.dropna(
        subset=["game_year", "hc_x", "hc_y", "launch_speed", "launch_angle", "hit_distance_sc"]
    ).copy()
    df["spray_angle"] = np.degrees(np.arctan2(df["hc_x"] - HOME_X, HOME_Y - df["hc_y"]))
    df = df[df["spray_angle"].between(-55, 55)].copy()
    df["sector"] = df["spray_angle"].map(sector_from_angle)
    df["bat_team"] = df["home_team"].where(df["inning_topbot"].eq("Bot"), df["away_team"])
    df["bat_group"] = df["bat_team"].where(df["bat_team"].eq("TEX"), "Visitors").replace({"TEX": "Rangers"})
    df["period"] = np.select(
        [
            df["game_year"].between(2022, 2023),
            df["game_year"].eq(2024),
            df["game_year"].between(2025, 2026),
        ],
        ["baseline_2022_23", "transition_2024", "recent_2025_26"],
        default="other",
    )
    df["ev_band"] = pd.cut(df["launch_speed"], EV_BANDS, labels=EV_LABELS, right=False)
    df["la_band"] = pd.cut(df["launch_angle"], LA_BANDS, labels=LA_LABELS, right=False)
    return df[df["period"].ne("other")].copy()


def outcome_grid(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    work = df[
        df["launch_speed"].between(85, 115)
        & df["launch_angle"].between(8, 40)
        & (df["hit_distance_sc"] >= 100)
    ].copy()
    grouped = (
        work.groupby(["period", "sector", "ev_band", "la_band"], observed=True)
        .agg(
            n=("hit_distance_sc", "size"),
            avg_distance=("hit_distance_sc", "mean"),
            median_distance=("hit_distance_sc", "median"),
            avg_ev=("launch_speed", "mean"),
            avg_launch_angle=("launch_angle", "mean"),
            home_runs=("events", lambda s: int((s == "home_run").sum())),
            woba_batted_ball=("woba_value", "mean"),
        )
        .reset_index()
    )
    grouped["hr_rate"] = grouped["home_runs"] / grouped["n"]
    grouped["sector"] = pd.Categorical(grouped["sector"], SECTOR_ORDER, ordered=True)
    grouped.to_csv(PROCESSED / "globe_life_ev_la_sector_outcomes_2022_2026.csv", index=False)

    base_recent = grouped[grouped["period"].isin(["baseline_2022_23", "recent_2025_26"])].copy()
    pivot = base_recent.pivot(index=["sector", "ev_band", "la_band"], columns="period")
    pivot.columns = ["_".join([str(part) for part in col if part]) for col in pivot.columns]
    pivot = pivot.reset_index()
    pivot["distance_change_ft"] = (
        pivot["avg_distance_recent_2025_26"] - pivot["avg_distance_baseline_2022_23"]
    )
    pivot["hr_rate_change"] = pivot["hr_rate_recent_2025_26"] - pivot["hr_rate_baseline_2022_23"]
    pivot["woba_change"] = (
        pivot["woba_batted_ball_recent_2025_26"] - pivot["woba_batted_ball_baseline_2022_23"]
    )
    pivot.to_csv(PROCESSED / "globe_life_ev_la_sector_change_2025_26_vs_2022_23.csv", index=False)

    recent = grouped[grouped["period"].eq("recent_2025_26") & (grouped["n"] >= 5)].copy()
    rows = []
    for (sector, ev_band), grp in recent.groupby(["sector", "ev_band"], observed=True):
        if grp.empty:
            continue
        best_hr = grp.sort_values(["hr_rate", "woba_batted_ball", "n"], ascending=False).iloc[0]
        best_woba = grp.sort_values(["woba_batted_ball", "hr_rate", "n"], ascending=False).iloc[0]
        rows.append(
            {
                "sector": sector,
                "ev_band": ev_band,
                "best_hr_la_band": best_hr["la_band"],
                "best_hr_rate": best_hr["hr_rate"],
                "best_hr_home_runs": int(best_hr["home_runs"]),
                "best_hr_n": int(best_hr["n"]),
                "best_hr_avg_distance": best_hr["avg_distance"],
                "best_woba_la_band": best_woba["la_band"],
                "best_woba": best_woba["woba_batted_ball"],
                "best_woba_n": int(best_woba["n"]),
                "best_woba_avg_distance": best_woba["avg_distance"],
            }
        )
    optimal = pd.DataFrame(rows)
    optimal["sector"] = pd.Categorical(optimal["sector"], SECTOR_ORDER, ordered=True)
    optimal.to_csv(PROCESSED / "globe_life_recent_optimal_ev_la_by_sector.csv", index=False)
    return grouped, pivot, optimal


def hitter_impact(df: pd.DataFrame) -> pd.DataFrame:
    roster = load_roster()
    matched = pd.read_csv(MATCHED_BINS_INPUT)
    matched = matched[
        [
            "sector",
            "ev_bin",
            "la_bin",
            "n_baseline_2022_23",
            "avg_distance_baseline_2022_23",
            "n_recent_2025_26",
            "avg_distance_recent_2025_26",
            "distance_change_ft",
        ]
    ].copy()

    work = df[
        df["game_year"].between(2025, 2026)
        & df["bat_group"].eq("Rangers")
        & df["launch_speed"].between(80, 115)
        & df["launch_angle"].between(8, 40)
        & (df["hit_distance_sc"] >= 150)
    ].copy()
    work["ev_bin"] = (np.round(work["launch_speed"] / 2) * 2).astype(int)
    work["la_bin"] = (np.round(work["launch_angle"] / 2) * 2).astype(int)
    work = work.merge(matched, on=["sector", "ev_bin", "la_bin"], how="left")
    work["matched_bin"] = work["distance_change_ft"].notna()
    work["controlled_loss_ft"] = (-work["distance_change_ft"]).clip(lower=0)
    work["suppressed_bbe"] = work["controlled_loss_ft"] > 0
    work["severe_suppressed_bbe"] = work["controlled_loss_ft"] >= 8
    work["center_lane_bbe"] = work["sector"].isin(["LCF", "CF", "RCF"])
    work["power_air_bbe"] = work["launch_speed"].ge(95) & work["launch_angle"].between(20, 37)
    work["dead_zone_bbe"] = (
        work["sector"].isin(["CF", "RCF", "RF"])
        & work["launch_speed"].between(98, 109)
        & work["launch_angle"].between(20, 31)
    )

    grouped = (
        work.groupby(["batter", "player_name"], dropna=False)
        .agg(
            recent_glf_carry_bbe=("hit_distance_sc", "size"),
            matched_bbe=("matched_bin", "sum"),
            avg_ev=("launch_speed", "mean"),
            avg_launch_angle=("launch_angle", "mean"),
            avg_distance=("hit_distance_sc", "mean"),
            total_controlled_loss_ft=("controlled_loss_ft", "sum"),
            avg_controlled_loss_per_matched_bbe=("controlled_loss_ft", lambda s: s[work.loc[s.index, "matched_bin"]].mean()),
            suppressed_bbe=("suppressed_bbe", "sum"),
            severe_suppressed_bbe=("severe_suppressed_bbe", "sum"),
            power_air_bbe=("power_air_bbe", "sum"),
            dead_zone_bbe=("dead_zone_bbe", "sum"),
            center_lane_bbe=("center_lane_bbe", "sum"),
            home_runs=("events", lambda s: int((s == "home_run").sum())),
        )
        .reset_index()
    )
    grouped["matched_coverage"] = grouped["matched_bbe"] / grouped["recent_glf_carry_bbe"]
    grouped["suppressed_rate_matched"] = grouped["suppressed_bbe"] / grouped["matched_bbe"].replace(0, np.nan)
    grouped["severe_rate_matched"] = grouped["severe_suppressed_bbe"] / grouped["matched_bbe"].replace(0, np.nan)
    grouped["power_air_rate"] = grouped["power_air_bbe"] / grouped["recent_glf_carry_bbe"]
    grouped["dead_zone_rate"] = grouped["dead_zone_bbe"] / grouped["recent_glf_carry_bbe"]
    grouped["center_lane_rate"] = grouped["center_lane_bbe"] / grouped["recent_glf_carry_bbe"]

    grouped = roster.merge(grouped, on="batter", how="left")
    count_cols = [
        "recent_glf_carry_bbe",
        "matched_bbe",
        "total_controlled_loss_ft",
        "suppressed_bbe",
        "severe_suppressed_bbe",
        "power_air_bbe",
        "dead_zone_bbe",
        "center_lane_bbe",
        "home_runs",
    ]
    for col in count_cols:
        grouped[col] = grouped[col].fillna(0)
    grouped["hurt_rank_volume"] = grouped["total_controlled_loss_ft"].rank(method="min", ascending=False)
    grouped["hurt_rank_per_bbe"] = grouped["avg_controlled_loss_per_matched_bbe"].rank(
        method="min",
        ascending=False,
    )
    grouped = grouped.sort_values(
        ["total_controlled_loss_ft", "avg_controlled_loss_per_matched_bbe"],
        ascending=False,
    )
    grouped.to_csv(PROCESSED / "rangers_current_roster_globe_life_suppression_impact.csv", index=False)

    player_bins = (
        work.groupby(["batter", "player_name", "sector", "ev_bin", "la_bin"], observed=True)
        .agg(
            bbe=("hit_distance_sc", "size"),
            avg_distance=("hit_distance_sc", "mean"),
            avg_loss_ft=("controlled_loss_ft", "mean"),
            total_loss_ft=("controlled_loss_ft", "sum"),
            home_runs=("events", lambda s: int((s == "home_run").sum())),
        )
        .reset_index()
        .sort_values(["total_loss_ft", "bbe"], ascending=False)
    )
    player_bins.to_csv(PROCESSED / "rangers_recent_globe_life_player_suppressed_bins.csv", index=False)
    return grouped


def write_report(optimal: pd.DataFrame, hitter_summary: pd.DataFrame) -> None:
    change = pd.read_csv(PROCESSED / "globe_life_ev_la_sector_change_2025_26_vs_2022_23.csv")
    all_recent = pd.read_csv(PROCESSED / "globe_life_ev_la_sector_outcomes_2022_2026.csv")
    all_recent = all_recent[all_recent["period"].eq("recent_2025_26")]

    ev100 = all_recent[all_recent["ev_band"].isin(["100-104", "105-109"])]
    ev100_summary = (
        ev100.groupby("la_band", observed=True)
        .agg(
            n=("n", "sum"),
            avg_distance=("avg_distance", lambda s: np.average(s, weights=ev100.loc[s.index, "n"])),
            hr=("home_runs", "sum"),
            woba=("woba_batted_ball", lambda s: np.average(s, weights=ev100.loc[s.index, "n"])),
        )
        .reset_index()
    )
    ev100_summary["hr_rate"] = ev100_summary["hr"] / ev100_summary["n"]
    ev100_summary["la_band"] = pd.Categorical(ev100_summary["la_band"], LA_LABELS, ordered=True)
    ev100_summary = ev100_summary.sort_values("la_band")

    all_outcomes = pd.read_csv(PROCESSED / "globe_life_ev_la_sector_outcomes_2022_2026.csv")

    def weighted_by_la(frame: pd.DataFrame) -> pd.DataFrame:
        rows = []
        for la_band, grp in frame.groupby("la_band", observed=True):
            rows.append(
                {
                    "la_band": la_band,
                    "n": grp["n"].sum(),
                    "avg_distance": np.average(grp["avg_distance"], weights=grp["n"]),
                    "hr": grp["home_runs"].sum(),
                    "woba": np.average(grp["woba_batted_ball"], weights=grp["n"]),
                }
            )
        out = pd.DataFrame(rows)
        out["hr_rate"] = out["hr"] / out["n"]
        return out

    ev100_base = weighted_by_la(
        all_outcomes[
            all_outcomes["period"].eq("baseline_2022_23")
            & all_outcomes["ev_band"].isin(["100-104", "105-109"])
        ]
    )
    ev100_recent = weighted_by_la(
        all_outcomes[
            all_outcomes["period"].eq("recent_2025_26")
            & all_outcomes["ev_band"].isin(["100-104", "105-109"])
        ]
    )
    ev100_change = ev100_base.merge(
        ev100_recent,
        on="la_band",
        suffixes=("_baseline", "_recent"),
    )
    ev100_change["distance_change_ft"] = (
        ev100_change["avg_distance_recent"] - ev100_change["avg_distance_baseline"]
    )
    ev100_change["hr_rate_change"] = ev100_change["hr_rate_recent"] - ev100_change["hr_rate_baseline"]
    ev100_change["woba_change"] = ev100_change["woba_recent"] - ev100_change["woba_baseline"]
    ev100_change["la_band"] = pd.Categorical(ev100_change["la_band"], LA_LABELS, ordered=True)
    ev100_change = ev100_change.sort_values("la_band")

    def fmt(x: float, places: int = 1) -> str:
        if pd.isna(x):
            return ""
        return f"{x:.{places}f}"

    impact = hitter_summary[hitter_summary["recent_glf_carry_bbe"] >= 5].copy()
    top_volume = impact.sort_values("total_controlled_loss_ft", ascending=False).head(12)
    top_per_bbe = impact[impact["matched_bbe"] >= 10].sort_values(
        "avg_controlled_loss_per_matched_bbe",
        ascending=False,
    ).head(8)

    lines = [
        "# Globe Life EV/LA Countermeasures and Rangers Hitter Impact",
        "",
        "Data: Baseball Savant batted balls at Globe Life Field. Recent period is 2025-2026 to date; baseline is 2022-2023. Current roster hitters come from MLB StatsAPI 40-man roster data saved locally.",
        "",
        "## Practical Answer",
        "",
        "For overall batting value, hard low line drives still play. They are not a home-run solution, but they are the least dependent on carry.",
        "",
        "For home-run/power value, the recent park is asking for more than the old low-fly/line-drive shape. At 100+ mph, the best power window is generally 26-31 degrees, not 20-25 degrees. The 20-25 degree band used to be very dangerous at Globe Life, but it has lost a lot of HR conversion in 2025-2026.",
        "",
        "Straight center field is the danger zone. Even at 100-109 mph, recent CF batted balls in the 20-31 degree range have produced weak outcomes compared with the corners and alleys. Pull-side or alley contact with 100+ EV and 26-31 degrees is the better way to counteract the suppression.",
        "",
        "## Recent EV/LA Shape, 100-109 mph",
        "",
        "| LA Band | Recent BBE | Avg Distance | HR Rate | Batted-Ball wOBA |",
        "|:---|---:|---:|---:|---:|",
    ]
    for row in ev100_summary.itertuples(index=False):
        lines.append(
            f"| {row.la_band} | {row.n} | {fmt(row.avg_distance)} ft | {fmt(100 * row.hr_rate, 1)}% | {fmt(row.woba, 3)} |"
        )

    lines += [
        "",
        "Compared with 2022-2023, the 100-109 mph band is down hard in the traditional carry bands. The line-drive bands, especially 8-19 degrees, still work for hits but do not create HR damage.",
        "",
        "| LA Band | Distance Change | HR Rate 2022-23 | HR Rate 2025-26 | wOBA Change |",
        "|:---|---:|---:|---:|---:|",
    ]
    for row in ev100_change.itertuples(index=False):
        lines.append(
            f"| {row.la_band} | {fmt(row.distance_change_ft)} ft | {fmt(100 * row.hr_rate_baseline, 1)}% | {fmt(100 * row.hr_rate_recent, 1)}% | {fmt(row.woba_change, 3)} |"
        )

    lines += [
        "",
        "Read plainly: low line drives are not getting knocked down the most. The biggest damage loss is in balls that need carry: 20-25 degrees, 26-31 degrees, and especially 32-37 degrees. To chase power, getting slightly more under the ball can help if it means moving from 20-25 into 26-31 degrees, but getting too high into 32-37 has been a poor tradeoff unless the ball is pulled hard enough or hit 110+.",
        "",
        "## Recent Best LA Band by Sector and EV",
        "",
        "Best HR launch-angle band, requiring at least five recent batted balls in the sector/EV cell:",
        "",
        "| Sector | EV 95-99 | EV 100-104 | EV 105-109 | EV 110+ |",
        "|:---|:---|:---|:---|:---|",
    ]
    for sector in SECTOR_ORDER:
        cells = []
        for ev in ["95-99", "100-104", "105-109", "110+"]:
            row = optimal[(optimal["sector"].astype(str) == sector) & (optimal["ev_band"].astype(str) == ev)]
            if row.empty:
                cells.append("")
            else:
                r = row.iloc[0]
                if r.best_hr_home_runs == 0:
                    cells.append("No HRs")
                else:
                    cells.append(f"{r.best_hr_la_band} ({100*r.best_hr_rate:.0f}% HR)")
        lines.append(f"| {sector} | " + " | ".join(cells) + " |")

    lines += [
        "",
        "## Current Rangers Most Exposed",
        "",
        "This ranks current 40-man hitters by estimated controlled carry loss on their 2025-2026 Globe Life carry-contact. It is a style/volume metric, not a full hitter-quality ranking.",
        "",
        "| Hitter | Status | BBE | Matched BBE | Total Loss | Loss/Matched BBE | Severe Rate | Dead-Zone Rate |",
        "|:---|:---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in top_volume.itertuples(index=False):
        lines.append(
            f"| {row.roster_name} | {row.roster_status} | {int(row.recent_glf_carry_bbe)} | {int(row.matched_bbe)} | {fmt(row.total_controlled_loss_ft)} ft | {fmt(row.avg_controlled_loss_per_matched_bbe)} ft | {fmt(100 * row.severe_rate_matched, 0)}% | {fmt(100 * row.dead_zone_rate, 0)}% |"
        )

    lines += [
        "",
        "Highest loss per matched batted ball, minimum 10 matched BBE:",
        "",
        "| Hitter | Status | Matched BBE | Loss/Matched BBE | Severe Rate |",
        "|:---|:---|---:|---:|---:|",
    ]
    for row in top_per_bbe.itertuples(index=False):
        lines.append(
            f"| {row.roster_name} | {row.roster_status} | {int(row.matched_bbe)} | {fmt(row.avg_controlled_loss_per_matched_bbe)} ft | {fmt(100 * row.severe_rate_matched, 0)}% |"
        )

    lines += [
        "",
        "## Read on Individual Hitters",
        "",
        "The hitters most exposed are the ones with volume in the suppressed air-contact lanes: medium-high launch, 95+ EV, and especially CF/RCF/RF or center-lane contact. In this dataset, Josh Jung is the clearest volume case. Josh Smith, Wyatt Langford, Joc Pederson, and Jake Burger also rate as meaningfully exposed. Langford has the highest loss per matched batted ball among current 40-man hitters with at least 10 matched balls, but his recent Globe Life volume is lower because of status/injury.",
        "",
        "## Files",
        "",
        "- `data/processed/globe_life_ev_la_sector_outcomes_2022_2026.csv`",
        "- `data/processed/globe_life_ev_la_sector_change_2025_26_vs_2022_23.csv`",
        "- `data/processed/globe_life_recent_optimal_ev_la_by_sector.csv`",
        "- `data/processed/rangers_current_roster_globe_life_suppression_impact.csv`",
        "- `data/processed/rangers_recent_globe_life_player_suppressed_bins.csv`",
    ]
    (REPORTS / "globe_life_ev_la_countermeasures.md").write_text("\n".join(lines) + "\n")


def main() -> None:
    PROCESSED.mkdir(parents=True, exist_ok=True)
    REPORTS.mkdir(parents=True, exist_ok=True)
    df = load_batted_balls()
    _, _, optimal = outcome_grid(df)
    hitter_summary = hitter_impact(df)
    write_report(optimal, hitter_summary)
    print("Wrote reports/globe_life_ev_la_countermeasures.md")


if __name__ == "__main__":
    main()
