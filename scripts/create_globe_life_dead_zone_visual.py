#!/usr/bin/env python3
from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib import colors
from matplotlib.patches import Polygon


ROOT = Path(__file__).resolve().parents[1]
PROCESSED = ROOT / "data" / "processed"
REPORTS = ROOT / "reports"

SECTOR_SUMMARY = PROCESSED / "globe_life_sector_matched_summary_2025_26_vs_2022_23.csv"
EV100_WIDE = PROCESSED / "globe_life_sector_ev100_la22_wide.csv"
HR_LOSS = PROCESSED / "rangers_2023_home_hr_2026_environment_estimate.csv"
OUTPUT = REPORTS / "globe_life_dead_zone_spray_chart.png"

SECTOR_BOUNDS = {
    "LF": (-45, -27),
    "LCF": (-27, -9),
    "CF": (-9, 9),
    "RCF": (9, 27),
    "RF": (27, 45),
}

# Approximate Globe Life Field outfield dimensions by spray angle.
FENCE_POINTS = [(-45, 329), (-27, 372), (0, 407), (27, 374), (45, 326)]


def fence_distance(angle_deg: float | np.ndarray) -> float | np.ndarray:
    angles = np.array([p[0] for p in FENCE_POINTS], dtype=float)
    distances = np.array([p[1] for p in FENCE_POINTS], dtype=float)
    return np.interp(angle_deg, angles, distances)


def xy(distance: np.ndarray | float, angle_deg: np.ndarray | float) -> tuple[np.ndarray, np.ndarray]:
    angle = np.radians(angle_deg)
    return distance * np.sin(angle), distance * np.cos(angle)


def sector_polygon(angle_min: float, angle_max: float, inner: float = 125) -> np.ndarray:
    outer_angles = np.linspace(angle_min, angle_max, 36)
    inner_angles = np.linspace(angle_max, angle_min, 20)
    outer_dist = fence_distance(outer_angles)
    inner_dist = np.full_like(inner_angles, inner)
    x_outer, y_outer = xy(outer_dist, outer_angles)
    x_inner, y_inner = xy(inner_dist, inner_angles)
    return np.column_stack([np.r_[x_outer, x_inner], np.r_[y_outer, y_inner]])


def ring_segment(angle_min: float, angle_max: float, inner: float = 300, outer_pad: float = -3) -> np.ndarray:
    outer_angles = np.linspace(angle_min, angle_max, 48)
    inner_angles = np.linspace(angle_max, angle_min, 32)
    outer_dist = fence_distance(outer_angles) + outer_pad
    inner_dist = np.full_like(inner_angles, inner)
    x_outer, y_outer = xy(outer_dist, outer_angles)
    x_inner, y_inner = xy(inner_dist, inner_angles)
    return np.column_stack([np.r_[x_outer, x_inner], np.r_[y_outer, y_inner]])


def fmt_change(value: float) -> str:
    sign = "+" if value > 0 else ""
    return f"{sign}{value:.1f} ft"


def main() -> None:
    REPORTS.mkdir(parents=True, exist_ok=True)

    sector_summary = pd.read_csv(SECTOR_SUMMARY).set_index("sector")
    ev100 = pd.read_csv(EV100_WIDE)
    ev100_obs = ev100[ev100["method"].eq("observed_window_ev98_102_la19_25")].set_index("sector")
    hr_loss = pd.read_csv(HR_LOSS)
    hr_by_sector = (
        hr_loss.groupby("sector")
        .agg(hr=("events", "size"), lost=("lost_hr_main_model", "sum"))
        .reindex(SECTOR_BOUNDS.keys())
        .fillna(0)
    )

    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "figure.facecolor": "#f7f5ef",
            "axes.facecolor": "#f7f5ef",
            "axes.edgecolor": "#d7d0c4",
            "axes.titleweight": "bold",
            "axes.labelcolor": "#2f2f2f",
            "xtick.color": "#4a4a4a",
            "ytick.color": "#4a4a4a",
        }
    )

    fig = plt.figure(figsize=(15.5, 10.5), dpi=180)
    grid = fig.add_gridspec(2, 3, height_ratios=[3.3, 1.45], width_ratios=[1.25, 1, 1])
    ax = fig.add_subplot(grid[:, :2])
    ax_bar = fig.add_subplot(grid[0, 2])
    ax_local = fig.add_subplot(grid[1, 2])

    cmap = colors.LinearSegmentedColormap.from_list(
        "carry_loss",
        ["#fff5cc", "#f9be62", "#df5b43", "#8b1d2c"],
    )
    norm = colors.Normalize(vmin=-10, vmax=0)

    # Infield and foul territory.
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_xlim(-330, 330)
    ax.set_ylim(-35, 455)
    ax.set_title(
        "Globe Life Field Carry Suppression Map",
        fontsize=21,
        loc="left",
        pad=14,
        color="#222222",
    )
    ax.text(
        -326,
        424,
        "2025-26 batted-ball carry vs 2022-23 baseline, matched by EV / LA / spray sector",
        fontsize=10.5,
        color="#545454",
    )

    # Grass background wedge.
    for sector, (a0, a1) in SECTOR_BOUNDS.items():
        change = sector_summary.loc[sector, "weighted_distance_change_ft"]
        poly = Polygon(
            sector_polygon(a0, a1),
            closed=True,
            facecolor=cmap(norm(change)),
            edgecolor="#ffffff",
            linewidth=1.3,
            alpha=0.9,
        )
        ax.add_patch(poly)

    # Dead-zone overlays: hard, low carry balls into CF/RCF/RF.
    dead_poly = Polygon(
        ring_segment(-6, 45, inner=302),
        closed=True,
        facecolor="#7d1424",
        edgecolor="#4d0914",
        linewidth=2.0,
        hatch="////",
        alpha=0.25,
    )
    ax.add_patch(dead_poly)

    # Fence and foul lines.
    fence_angles = np.linspace(-45, 45, 220)
    fence_x, fence_y = xy(fence_distance(fence_angles), fence_angles)
    ax.plot(fence_x, fence_y, color="#2b2b2b", linewidth=2.3)
    for angle in [-45, 45]:
        x_line, y_line = xy(fence_distance(angle), angle)
        ax.plot([0, x_line], [0, y_line], color="#2b2b2b", linewidth=1.35)

    # Warning track guide.
    track_x, track_y = xy(fence_distance(fence_angles) - 25, fence_angles)
    ax.plot(track_x, track_y, color="#94795d", linewidth=1.1, linestyle="--", alpha=0.8)

    # Home plate and sector boundary rays.
    ax.scatter([0], [0], s=95, marker="p", color="#ffffff", edgecolor="#2b2b2b", zorder=5)
    for angle in [-27, -9, 9, 27]:
        x_line, y_line = xy(fence_distance(angle) - 8, angle)
        ax.plot([0, x_line], [0, y_line], color="#ffffff", linewidth=1.0, alpha=0.75)

    # Distance rings.
    for radius in [300, 350, 400]:
        angles = np.linspace(-44, 44, 160)
        x_ring, y_ring = xy(radius, angles)
        ax.plot(x_ring, y_ring, color="#ffffff", linewidth=0.8, alpha=0.55)
        ax.text(
            *xy(radius, -45.5),
            f"{radius}",
            fontsize=8,
            color="#6b6258",
            ha="right",
            va="center",
        )

    # Sector labels.
    for sector, (a0, a1) in SECTOR_BOUNDS.items():
        mid = (a0 + a1) / 2
        change = sector_summary.loc[sector, "weighted_distance_change_ft"]
        shorter = sector_summary.loc[sector, "pct_bins_shorter"] * 100
        x_lab, y_lab = xy(260, mid)
        ax.text(
            x_lab,
            y_lab,
            f"{sector}\n{fmt_change(change)}\n{shorter:.0f}% bins shorter",
            ha="center",
            va="center",
            fontsize=10,
            fontweight="bold",
            color="#2a1d18",
            bbox=dict(boxstyle="round,pad=0.35", facecolor="#fffdf4", edgecolor="#d6c8b5", alpha=0.9),
        )

    # Local 100/22 dead-zone callouts.
    observed_change = ev100_obs["distance_change_ft"].to_dict()
    observed_n = ev100_obs["recent_n"].to_dict()
    total_lost_hr = int(hr_by_sector["lost"].sum())
    callouts = {
        "CF": (0, 364, f"100 EV / 22 LA\nCF: {observed_change['CF']:+.0f} ft"),
        "RCF": (
            20,
            360,
            f"RCF: {observed_change['RCF']:+.0f} ft\n{int(hr_by_sector.loc['RCF', 'lost'])} of {total_lost_hr} lost HR",
        ),
        "RF": (37, 316, f"RF: {observed_change['RF']:+.0f} ft\nrecent sample: {int(observed_n['RF'])}"),
    }
    for sector, (angle, distance, text) in callouts.items():
        x0, y0 = xy(distance, angle)
        ax.scatter([x0], [y0], s=240, color="#9a0f22", alpha=0.9, edgecolor="#fff4e4", linewidth=1.4)
        ax.text(
            x0,
            y0 + 28,
            text,
            ha="center",
            va="bottom",
            fontsize=9.4,
            color="#7d1424",
            fontweight="bold",
            bbox=dict(boxstyle="round,pad=0.32", facecolor="#fff1e6", edgecolor="#a83335", alpha=0.94),
        )

    ax.text(
        -318,
        24,
        "Dead zone = outer CF / RCF / RF lane where 98-102 mph, 19-25° contact\nhas shown the sharpest observed distance loss in the recent sample.",
        fontsize=9.4,
        color="#3e3e3e",
        ha="left",
        va="bottom",
        bbox=dict(boxstyle="round,pad=0.45", facecolor="#fefaf1", edgecolor="#d8cbb8", alpha=0.95),
    )

    # Broad sector bar chart.
    sector_order = list(SECTOR_BOUNDS.keys())
    broad_vals = [sector_summary.loc[s, "weighted_distance_change_ft"] for s in sector_order]
    bar_colors = [cmap(norm(v)) for v in broad_vals]
    ax_bar.barh(sector_order, broad_vals, color=bar_colors, edgecolor="#6e3c32", linewidth=0.8)
    ax_bar.axvline(0, color="#333333", linewidth=1)
    ax_bar.set_title("Broad Carry Change\nMatched EV/LA Bins", fontsize=12.5)
    ax_bar.set_xlabel("Feet vs 2022-23")
    ax_bar.set_xlim(-11, 2)
    ax_bar.grid(axis="x", color="#d8d0c4", alpha=0.7)
    ax_bar.invert_yaxis()
    for y, v in enumerate(broad_vals):
        ax_bar.text(v - 0.25 if v < 0 else v + 0.25, y, fmt_change(v), va="center", ha="right" if v < 0 else "left", fontsize=9)

    # Tight 100/22 observed-window bar chart.
    local_vals = [ev100_obs.loc[s, "distance_change_ft"] for s in sector_order]
    local_colors = ["#d9e8b4" if v > 0 else cmap(norm(max(v, -10))) for v in local_vals]
    ax_local.barh(sector_order, local_vals, color=local_colors, edgecolor="#6e3c32", linewidth=0.8)
    ax_local.axvline(0, color="#333333", linewidth=1)
    ax_local.set_title("Observed 98-102 mph,\n19-25° Window", fontsize=12.5)
    ax_local.set_xlabel("Feet vs 2022-23")
    ax_local.set_xlim(-29, 8)
    ax_local.grid(axis="x", color="#d8d0c4", alpha=0.7)
    ax_local.invert_yaxis()
    for y, v in enumerate(local_vals):
        if v < -8:
            label_x = v + 0.8
            label_ha = "left"
        else:
            label_x = v - 0.7 if v < 0 else v + 0.7
            label_ha = "right" if v < 0 else "left"
        ax_local.text(label_x, y, fmt_change(v), va="center", ha=label_ha, fontsize=9)

    fig.text(
        0.055,
        0.035,
        "Sources: Baseball Savant batted balls at Globe Life Field; sectors from hc_x/hc_y spray angle. "
        "Broad map compares 2025-26 to 2022-23 matched EV/LA/sector bins. "
        "Dead-zone labels use the tighter 98-102 mph, 19-25° observed window and the 2023 Rangers HR replay estimate.",
        fontsize=8.7,
        color="#5b5650",
    )

    fig.tight_layout(rect=[0.02, 0.06, 0.99, 0.98])
    fig.savefig(OUTPUT, bbox_inches="tight")
    print(OUTPUT)


if __name__ == "__main__":
    main()
