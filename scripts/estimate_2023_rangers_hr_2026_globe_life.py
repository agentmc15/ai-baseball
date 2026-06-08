#!/usr/bin/env python3
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PROCESSED = ROOT / "data" / "processed"
REPORTS = ROOT / "reports"

RANGERS_2023 = RAW / "savant_statcast_rangers_batting_2023.csv"
MATCHED_BINS = PROCESSED / "globe_life_sector_matched_bins_2025_26_vs_2022_23.csv"

HOME_X = 125.42
HOME_Y = 198.27

# Approximate Globe Life Field fence distances by spray angle.
# Negative angles are LF; positive angles are RF in Baseball Savant hc_x/hc_y space.
FENCE_POINTS = [(-45, 329), (-27, 372), (0, 407), (27, 374), (45, 326)]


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


def fence_distance(angle: float) -> float:
    angles = [point[0] for point in FENCE_POINTS]
    distances = [point[1] for point in FENCE_POINTS]
    return float(np.interp(angle, angles, distances))


def load_2023_rangers_home_hrs() -> pd.DataFrame:
    df = pd.read_csv(RANGERS_2023, low_memory=False)
    numeric(df, ["hc_x", "hc_y", "hit_distance_sc", "launch_speed", "launch_angle"])
    hr = df[(df["events"].eq("home_run")) & (df["home_team"].eq("TEX"))].copy()
    hr["spray_angle"] = np.degrees(np.arctan2(hr["hc_x"] - HOME_X, HOME_Y - hr["hc_y"]))
    hr["valid_model_row"] = (
        hr["spray_angle"].between(-55, 55)
        & hr["hit_distance_sc"].notna()
        & hr["launch_speed"].notna()
        & hr["launch_angle"].notna()
    )
    modeled = hr[hr["valid_model_row"]].copy()
    modeled["sector"] = modeled["spray_angle"].map(sector_from_angle)
    modeled["estimated_fence_distance_ft"] = modeled["spray_angle"].map(fence_distance)
    modeled["fence_margin_ft"] = modeled["hit_distance_sc"] - modeled["estimated_fence_distance_ft"]
    modeled["ev_bin"] = (np.round(modeled["launch_speed"] / 2) * 2).astype("Int64")
    modeled["la_bin"] = (np.round(modeled["launch_angle"] / 2) * 2).astype("Int64")
    return hr, modeled


def apply_park_model(modeled: pd.DataFrame) -> pd.DataFrame:
    bins = pd.read_csv(MATCHED_BINS)
    bins = bins[["sector", "ev_bin", "la_bin", "distance_change_ft", "recent_weight"]].copy()

    sector_change = (
        bins.groupby("sector")
        .apply(lambda grp: np.average(grp["distance_change_ft"], weights=grp["recent_weight"]), include_groups=False)
        .rename("sector_avg_distance_change_ft")
        .reset_index()
    )

    out = modeled.merge(
        bins[["sector", "ev_bin", "la_bin", "distance_change_ft"]],
        on=["sector", "ev_bin", "la_bin"],
        how="left",
    ).merge(sector_change, on="sector", how="left")
    out = out.rename(columns={"distance_change_ft": "matched_bin_distance_change_ft"})
    out["distance_change_used_ft"] = out["matched_bin_distance_change_ft"].fillna(
        out["sector_avg_distance_change_ft"],
    )
    out["loss_model"] = np.where(
        out["matched_bin_distance_change_ft"].notna(),
        "matched_ev_la_sector_bin",
        "sector_average_fill",
    )
    out["estimated_recent_environment_distance_ft"] = (
        out["hit_distance_sc"] + out["distance_change_used_ft"]
    )
    out["estimated_recent_environment_margin_ft"] = (
        out["estimated_recent_environment_distance_ft"] - out["estimated_fence_distance_ft"]
    )
    out["lost_hr_main_model"] = out["estimated_recent_environment_margin_ft"] < 0

    out["estimated_sector_only_distance_ft"] = (
        out["hit_distance_sc"] + out["sector_avg_distance_change_ft"]
    )
    out["estimated_sector_only_margin_ft"] = (
        out["estimated_sector_only_distance_ft"] - out["estimated_fence_distance_ft"]
    )
    out["lost_hr_sector_only"] = out["estimated_sector_only_margin_ft"] < 0
    out["lost_hr_exact_only"] = (
        out["matched_bin_distance_change_ft"].notna()
        & ((out["hit_distance_sc"] + out["matched_bin_distance_change_ft"]) < out["estimated_fence_distance_ft"])
    )
    return out


def write_report(raw_hr: pd.DataFrame, modeled: pd.DataFrame) -> None:
    modeled_path = PROCESSED / "rangers_2023_home_hr_2026_environment_estimate.csv"
    modeled.to_csv(modeled_path, index=False)

    total_all_parks = int(pd.read_csv(RANGERS_2023, usecols=["events"])["events"].eq("home_run").sum())
    home_total = len(raw_hr)
    modeled_total = len(modeled)
    unmodeled = home_total - modeled_total
    exact_coverage = int(modeled["matched_bin_distance_change_ft"].notna().sum())
    main_lost = int(modeled["lost_hr_main_model"].sum())
    sector_lost = int(modeled["lost_hr_sector_only"].sum())
    exact_lost = int(modeled["lost_hr_exact_only"].sum())

    by_player = (
        modeled[modeled["lost_hr_main_model"]]
        .groupby("player_name")
        .agg(lost_hr=("events", "size"))
        .sort_values("lost_hr", ascending=False)
        .reset_index()
    )
    by_sector = (
        modeled.groupby("sector")
        .agg(
            hr=("events", "size"),
            lost_main=("lost_hr_main_model", "sum"),
            lost_sector_only=("lost_hr_sector_only", "sum"),
            avg_fence_margin_ft=("fence_margin_ft", "mean"),
            avg_distance_change_used_ft=("distance_change_used_ft", "mean"),
        )
        .reset_index()
    )
    lost_rows = modeled[modeled["lost_hr_main_model"]].sort_values(
        "estimated_recent_environment_margin_ft"
    )

    def fmt(value: float, places: int = 1) -> str:
        if pd.isna(value):
            return ""
        return f"{value:.{places}f}"

    lines = [
        "# 2023 Rangers Home Runs In The 2026 Globe Life Environment",
        "",
        "Question answered here: 2023 regular-season Rangers home runs at Globe Life Field only, estimated under the recent suppressed Globe Life carry environment.",
        "",
        "Method: start with each 2023 Rangers home HR at Globe Life, estimate fence distance from spray angle using Globe Life dimensions, then subtract the matched EV/LA/sector distance change from the 2025-2026 Globe Life suppression model. If a HR did not have an exact matched EV/LA/sector bin, I used that sector's average distance change.",
        "",
        "## Result",
        "",
        f"- Rangers 2023 HR, all parks: {total_all_parks}",
        f"- Rangers 2023 HR at Globe Life: {home_total}",
        f"- Modeled Globe Life HR with complete distance/coordinate data: {modeled_total}",
        f"- Unmodeled HR because distance/coordinate data was incomplete: {unmodeled}",
        f"- Exact matched EV/LA/sector bins: {exact_coverage} of {modeled_total}",
        f"- Main estimate, exact bins plus sector fills: {main_lost} HR would no longer clear the estimated fence",
        f"- Conservative sector-average-only estimate: {sector_lost} HR",
        f"- Exact-bin-only lost count among covered HR: {exact_lost} HR",
        "",
        "So the practical answer is: about 13, with a conservative floor around 6. I would not treat the gap between 6 and 13 as precision; it is the uncertainty from using small EV/LA/spray bins.",
        "",
        "## Lost HR By Player",
        "",
        "| Player | Estimated Lost HR |",
        "|---|---:|",
    ]
    for _, row in by_player.iterrows():
        lines.append(f"| {row['player_name']} | {int(row['lost_hr'])} |")

    lines.extend(
        [
            "",
            "## Lost HR By Sector",
            "",
            "| Sector | 2023 HR | Lost Main | Lost Sector-Only | Avg Original Margin | Avg Change Used |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    for _, row in by_sector.iterrows():
        lines.append(
            f"| {row['sector']} | {int(row['hr'])} | {int(row['lost_main'])} | "
            f"{int(row['lost_sector_only'])} | {fmt(row['avg_fence_margin_ft'])} | "
            f"{fmt(row['avg_distance_change_used_ft'])} |"
        )

    lines.extend(
        [
            "",
            "## Main-Model Lost HR",
            "",
            "| Date | Player | Sector | EV | LA | Distance | Original Margin | Change Used | New Margin | Model |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---|",
        ]
    )
    for _, row in lost_rows.iterrows():
        lines.append(
            f"| {row['game_date']} | {row['player_name']} | {row['sector']} | "
            f"{fmt(row['launch_speed'])} | {fmt(row['launch_angle'], 0)} | "
            f"{fmt(row['hit_distance_sc'], 0)} | {fmt(row['fence_margin_ft'])} | "
            f"{fmt(row['distance_change_used_ft'])} | "
            f"{fmt(row['estimated_recent_environment_margin_ft'])} | {row['loss_model']} |"
        )

    lines.extend(
        [
            "",
            "Output CSV:",
            "",
            f"- `data/processed/{modeled_path.name}`",
        ]
    )
    (REPORTS / "rangers_2023_hr_2026_environment_estimate.md").write_text("\n".join(lines) + "\n")


def main() -> None:
    PROCESSED.mkdir(parents=True, exist_ok=True)
    REPORTS.mkdir(parents=True, exist_ok=True)
    raw_hr, modeled = load_2023_rangers_home_hrs()
    modeled = apply_park_model(modeled)
    write_report(raw_hr, modeled)
    print("Wrote report and CSV")
    print(f"Main lost HR estimate: {int(modeled['lost_hr_main_model'].sum())}")
    print(f"Conservative sector-only estimate: {int(modeled['lost_hr_sector_only'].sum())}")


if __name__ == "__main__":
    main()
