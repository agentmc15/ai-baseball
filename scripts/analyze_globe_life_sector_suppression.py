#!/usr/bin/env python3
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PROCESSED = ROOT / "data" / "processed"
REPORTS = ROOT / "reports"

INPUT = RAW / "savant_statcast_globe_life_all_batters_2022_2026.csv"

# Baseball Savant Gameday coordinate origin for home plate.
HOME_X = 125.42
HOME_Y = 198.27

SECTOR_ORDER = ["LF", "LCF", "CF", "RCF", "RF"]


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


def load_carry_candidates() -> pd.DataFrame:
    df = pd.read_csv(INPUT, low_memory=False)
    numeric(df, ["game_year", "hc_x", "hc_y", "launch_speed", "launch_angle", "hit_distance_sc"])

    df = df.dropna(
        subset=["game_year", "hc_x", "hc_y", "launch_speed", "launch_angle", "hit_distance_sc"]
    ).copy()
    df["spray_angle"] = np.degrees(np.arctan2(df["hc_x"] - HOME_X, HOME_Y - df["hc_y"]))
    df = df[df["spray_angle"].between(-55, 55)].copy()
    df["sector"] = df["spray_angle"].map(sector_from_angle)
    df["bat_team"] = df["home_team"].where(df["inning_topbot"].eq("Bot"), df["away_team"])
    df["bat_group"] = df["bat_team"].where(df["bat_team"].eq("TEX"), "Visitors").replace({"TEX": "Rangers"})

    # Carry candidates: airborne-ish balls where projected distance is meaningful.
    df = df[
        df["launch_speed"].between(80, 115)
        & df["launch_angle"].between(8, 40)
        & (df["hit_distance_sc"] >= 150)
    ].copy()
    df["period"] = np.select(
        [
            df["game_year"].between(2022, 2023),
            df["game_year"].eq(2024),
            df["game_year"].between(2025, 2026),
        ],
        ["baseline_2022_23", "transition_2024", "recent_2025_26"],
        default="other",
    )
    df = df[df["period"].ne("other")].copy()
    return df


def summarize_periods(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (sector, period), grp in df.groupby(["sector", "period"], dropna=False):
        rows.append(
            {
                "sector": sector,
                "period": period,
                "n": len(grp),
                "avg_distance": grp["hit_distance_sc"].mean(),
                "median_distance": grp["hit_distance_sc"].median(),
                "avg_ev": grp["launch_speed"].mean(),
                "avg_launch_angle": grp["launch_angle"].mean(),
                "avg_spray_angle": grp["spray_angle"].mean(),
                "home_runs": int((grp["events"] == "home_run").sum()),
                "hr_per_bbe": (grp["events"] == "home_run").mean(),
                "rangers_bbe": int((grp["bat_group"] == "Rangers").sum()),
                "visitors_bbe": int((grp["bat_group"] == "Visitors").sum()),
            }
        )
    out = pd.DataFrame(rows)
    out["sector"] = pd.Categorical(out["sector"], SECTOR_ORDER, ordered=True)
    out["period"] = pd.Categorical(
        out["period"],
        ["baseline_2022_23", "transition_2024", "recent_2025_26"],
        ordered=True,
    )
    return out.sort_values(["sector", "period"]).reset_index(drop=True)


def matched_bin_suppression(
    df: pd.DataFrame,
    baseline_period: str,
    recent_period: str = "recent_2025_26",
    min_baseline: int = 4,
    min_recent: int = 2,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    work = df[df["period"].isin([baseline_period, recent_period])].copy()
    work["ev_bin"] = (np.round(work["launch_speed"] / 2) * 2).astype(int)
    work["la_bin"] = (np.round(work["launch_angle"] / 2) * 2).astype(int)
    grouped = (
        work.groupby(["sector", "ev_bin", "la_bin", "period"], observed=True)
        .agg(
            n=("hit_distance_sc", "size"),
            avg_distance=("hit_distance_sc", "mean"),
            avg_ev=("launch_speed", "mean"),
            avg_launch_angle=("launch_angle", "mean"),
        )
        .reset_index()
    )
    pivot = grouped.pivot(index=["sector", "ev_bin", "la_bin"], columns="period")
    pivot.columns = ["_".join([str(part) for part in col if part]) for col in pivot.columns]
    pivot = pivot.reset_index()

    for col in [f"n_{baseline_period}", f"n_{recent_period}"]:
        pivot[col] = pivot[col].fillna(0)

    matched = pivot[
        (pivot[f"n_{baseline_period}"] >= min_baseline)
        & (pivot[f"n_{recent_period}"] >= min_recent)
    ].copy()
    matched["distance_change_ft"] = (
        matched[f"avg_distance_{recent_period}"] - matched[f"avg_distance_{baseline_period}"]
    )
    matched["recent_weight"] = matched[f"n_{recent_period}"]
    matched["baseline_period"] = baseline_period
    matched["recent_period"] = recent_period

    rows = []
    for sector, grp in matched.groupby("sector", observed=True):
        rows.append(
            {
                "sector": sector,
                "baseline_period": baseline_period,
                "recent_period": recent_period,
                "matched_bins": len(grp),
                "matched_recent_bbe": int(grp["recent_weight"].sum()),
                "weighted_distance_change_ft": np.average(
                    grp["distance_change_ft"],
                    weights=grp["recent_weight"],
                ),
                "median_bin_distance_change_ft": grp["distance_change_ft"].median(),
                "pct_bins_shorter": (grp["distance_change_ft"] < 0).mean(),
            }
        )
    summary = pd.DataFrame(rows)
    summary["sector"] = pd.Categorical(summary["sector"], SECTOR_ORDER, ordered=True)
    return summary.sort_values("sector").reset_index(drop=True), matched


def poly2_design(ev: np.ndarray, launch_angle: np.ndarray) -> np.ndarray:
    return np.column_stack(
        [
            np.ones_like(ev),
            ev,
            launch_angle,
            ev * ev,
            ev * launch_angle,
            launch_angle * launch_angle,
        ]
    )


def ridge_poly2_predict(grp: pd.DataFrame, ev: float = 100.0, launch_angle: float = 22.0, alpha: float = 20.0) -> float:
    x = poly2_design(
        grp["launch_speed"].to_numpy(dtype=float),
        grp["launch_angle"].to_numpy(dtype=float),
    )
    y = grp["hit_distance_sc"].to_numpy(dtype=float)
    penalty = np.eye(x.shape[1]) * alpha
    penalty[0, 0] = 0.0
    beta = np.linalg.solve(x.T @ x + penalty, x.T @ y)
    pred = poly2_design(np.array([ev], dtype=float), np.array([launch_angle], dtype=float))
    return float((pred @ beta)[0])


def local_100_22_estimates(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    local = df[
        df["launch_speed"].between(98, 102)
        & df["launch_angle"].between(19, 25)
        & df["period"].isin(["baseline_2022_23", "recent_2025_26"])
    ].copy()
    for sector in SECTOR_ORDER:
        for period in ["baseline_2022_23", "recent_2025_26"]:
            grp = local[(local["sector"] == sector) & (local["period"] == period)]
            rows.append(
                {
                    "sector": sector,
                    "period": period,
                    "method": "observed_window_ev98_102_la19_25",
                    "n": len(grp),
                    "estimated_distance_ft": grp["hit_distance_sc"].mean(),
                    "avg_ev": grp["launch_speed"].mean(),
                    "avg_launch_angle": grp["launch_angle"].mean(),
                }
            )

    # Smooth estimate using all carry candidates in the two periods, fit separately by sector/period.
    for sector in SECTOR_ORDER:
        for period in ["baseline_2022_23", "recent_2025_26"]:
            grp = df[(df["sector"] == sector) & (df["period"] == period)]
            rows.append(
                {
                    "sector": sector,
                    "period": period,
                    "method": "ridge_poly2_ev100_la22",
                    "n": len(grp),
                    "estimated_distance_ft": ridge_poly2_predict(grp),
                    "avg_ev": 100.0,
                    "avg_launch_angle": 22.0,
                }
            )

    out = pd.DataFrame(rows)
    out["sector"] = pd.Categorical(out["sector"], SECTOR_ORDER, ordered=True)
    return out.sort_values(["method", "sector", "period"]).reset_index(drop=True)


def estimates_wide(estimates: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (method, sector), grp in estimates.groupby(["method", "sector"], observed=True):
        base = grp[grp["period"].eq("baseline_2022_23")].iloc[0]
        recent = grp[grp["period"].eq("recent_2025_26")].iloc[0]
        rows.append(
            {
                "method": method,
                "sector": sector,
                "baseline_n": int(base["n"]),
                "recent_n": int(recent["n"]),
                "baseline_distance_ft": base["estimated_distance_ft"],
                "recent_distance_ft": recent["estimated_distance_ft"],
                "distance_change_ft": recent["estimated_distance_ft"] - base["estimated_distance_ft"],
                "baseline_avg_ev": base["avg_ev"],
                "recent_avg_ev": recent["avg_ev"],
                "baseline_avg_launch_angle": base["avg_launch_angle"],
                "recent_avg_launch_angle": recent["avg_launch_angle"],
            }
        )
    out = pd.DataFrame(rows)
    out["sector"] = pd.Categorical(out["sector"], SECTOR_ORDER, ordered=True)
    return out.sort_values(["method", "sector"]).reset_index(drop=True)


def write_report(
    period_summary: pd.DataFrame,
    matched_22_23: pd.DataFrame,
    matched_22_24: pd.DataFrame,
    estimate_wide: pd.DataFrame,
) -> None:
    observed = estimate_wide[estimate_wide["method"].eq("observed_window_ev98_102_la19_25")].copy()
    model = estimate_wide[estimate_wide["method"].eq("ridge_poly2_ev100_la22")].copy()

    def fmt(x: float, places: int = 1) -> str:
        if pd.isna(x):
            return ""
        return f"{x:.{places}f}"

    def direction_text(value: float) -> str:
        if value < 0:
            return f"down {abs(value):.0f} ft"
        if value > 0:
            return f"up {value:.0f} ft"
        return "unchanged"

    lines = [
        "# Globe Life Field Sector Suppression",
        "",
        "Method: Baseball Savant batted-ball rows at Globe Life Field only. I computed spray angle from `hc_x/hc_y`, split fair outfield into LF, LCF, CF, RCF, and RF, then focused on carry candidates: 80-115 mph EV, 8-40 degree launch angle, and projected distance of at least 150 feet.",
        "",
        "Main comparison: 2025-2026 to date versus 2022-2023. I leave 2024 out of the baseline because park-factor work already showed 2024 as a transition/suppression year.",
        "",
        "## Sector Result",
        "",
        "The broad matched-bin view says the most consistent carry loss has been center/left-center, with right-center also down. Left field is less affected, and right field is mixed overall but looks meaningfully down for the specific 100 mph / 22 degree shape.",
        "",
        "| Sector | Matched Bins | Recent BBE In Matched Bins | Avg Controlled Change vs 2022-23 | Median Bin Change | Share of Bins Shorter |",
        "|:---|---:|---:|---:|---:|---:|",
    ]
    for row in matched_22_23.itertuples(index=False):
        lines.append(
            f"| {row.sector} | {row.matched_bins} | {row.matched_recent_bbe} | {fmt(row.weighted_distance_change_ft)} ft | {fmt(row.median_bin_distance_change_ft)} ft | {fmt(100 * row.pct_bins_shorter, 0)}% |"
        )

    lines += [
        "",
        "## 100 mph / 22 degree Shape",
        "",
        "This is the closest version of your example. The observed window is actual batted balls from 98-102 mph and 19-25 degrees. The model row is a smoothed estimate at exactly 100 mph / 22 degrees using all carry candidates in that sector and period.",
        "",
        "| Sector | Observed 2022-23 | Observed 2025-26 | Observed Change | Obs. Recent N | Model 2022-23 | Model 2025-26 | Model Change |",
        "|:---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for sector in SECTOR_ORDER:
        obs = observed[observed["sector"].eq(sector)].iloc[0]
        mod = model[model["sector"].eq(sector)].iloc[0]
        lines.append(
            f"| {sector} | {fmt(obs.baseline_distance_ft)} | {fmt(obs.recent_distance_ft)} | {fmt(obs.distance_change_ft)} ft | {obs.recent_n} | {fmt(mod.baseline_distance_ft)} | {fmt(mod.recent_distance_ft)} | {fmt(mod.distance_change_ft)} ft |"
        )

    lines += [
        "",
        "The eye-catcher: balls around 100 mph / 22 degrees to CF, RCF, and RF are the ones most clearly shorter in the recent sample. "
        + "In the tight observed window, "
        + ", ".join(
            f"{sector} is {direction_text(float(observed[observed['sector'].eq(sector)].iloc[0]['distance_change_ft']))}"
            for sector in SECTOR_ORDER
        )
        + ".",
        "",
        "The smoothed model is more conservative: "
        + ", ".join(
            f"{sector} {direction_text(float(model[model['sector'].eq(sector)].iloc[0]['distance_change_ft']))}"
            for sector in SECTOR_ORDER
        )
        + ". The observed windows remain noisy because each recent sector sample contains only "
        + f"{int(observed['recent_n'].min())}-{int(observed['recent_n'].max())} balls; use the model as conservative context.",
        "",
        "## Transition-Year Check",
        "",
        "If 2024 is included in the baseline, the controlled changes shrink because 2024 was already a lower-carry year:",
        "",
        "| Sector | Avg Controlled Change vs 2022-24 | Median Bin Change |",
        "|:---|---:|---:|",
    ]
    for row in matched_22_24.itertuples(index=False):
        lines.append(
            f"| {row.sector} | {fmt(row.weighted_distance_change_ft)} ft | {fmt(row.median_bin_distance_change_ft)} ft |"
        )

    lines += [
        "",
        "## Output Files",
        "",
        "- `data/processed/globe_life_sector_carry_by_period_2022_2026.csv`",
        "- `data/processed/globe_life_sector_matched_bins_2025_26_vs_2022_23.csv`",
        "- `data/processed/globe_life_sector_matched_summary_2025_26_vs_2022_23.csv`",
        "- `data/processed/globe_life_sector_ev100_la22_estimates.csv`",
        "- `data/processed/globe_life_sector_ev100_la22_wide.csv`",
    ]
    (REPORTS / "globe_life_sector_suppression.md").write_text("\n".join(lines) + "\n")


def main() -> None:
    PROCESSED.mkdir(parents=True, exist_ok=True)
    REPORTS.mkdir(parents=True, exist_ok=True)

    df = load_carry_candidates()
    df.to_csv(PROCESSED / "globe_life_carry_candidates_with_sectors_2022_2026.csv", index=False)

    period_summary = summarize_periods(df)
    period_summary.to_csv(PROCESSED / "globe_life_sector_carry_by_period_2022_2026.csv", index=False)

    matched_22_23_summary, matched_22_23_bins = matched_bin_suppression(df, "baseline_2022_23")
    matched_22_23_summary.to_csv(
        PROCESSED / "globe_life_sector_matched_summary_2025_26_vs_2022_23.csv",
        index=False,
    )
    matched_22_23_bins.to_csv(
        PROCESSED / "globe_life_sector_matched_bins_2025_26_vs_2022_23.csv",
        index=False,
    )

    df_22_24 = df.copy()
    df_22_24["period"] = np.where(
        df_22_24["game_year"].between(2022, 2024),
        "baseline_2022_24",
        df_22_24["period"],
    )
    matched_22_24_summary, matched_22_24_bins = matched_bin_suppression(df_22_24, "baseline_2022_24")
    matched_22_24_summary.to_csv(
        PROCESSED / "globe_life_sector_matched_summary_2025_26_vs_2022_24.csv",
        index=False,
    )
    matched_22_24_bins.to_csv(
        PROCESSED / "globe_life_sector_matched_bins_2025_26_vs_2022_24.csv",
        index=False,
    )

    estimates = local_100_22_estimates(df)
    estimates.to_csv(PROCESSED / "globe_life_sector_ev100_la22_estimates.csv", index=False)
    wide = estimates_wide(estimates)
    wide.to_csv(PROCESSED / "globe_life_sector_ev100_la22_wide.csv", index=False)

    write_report(period_summary, matched_22_23_summary, matched_22_24_summary, wide)
    print("Wrote reports/globe_life_sector_suppression.md")


if __name__ == "__main__":
    main()
