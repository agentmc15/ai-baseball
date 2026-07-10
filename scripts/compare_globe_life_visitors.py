#!/usr/bin/env python3
from __future__ import annotations

import argparse
import io
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PROCESSED = ROOT / "data" / "processed"

SEASONS = [2022, 2023, 2024, 2025, 2026]
CURRENT_END_DATE = (date.today() + timedelta(days=1)).isoformat()
GLOBE_LIFE_FIELD_ID = "5325"
SAVANT_STATCAST_URL = "https://baseballsavant.mlb.com/statcast_search/csv"


def statcast_date_bounds(season: int) -> tuple[str, str]:
    start = f"{season}-03-01"
    end = CURRENT_END_DATE if season == 2026 else f"{season}-12-31"
    return start, end


def get_text(url: str, params: dict[str, object], timeout: int = 300) -> str:
    request = Request(
        f"{url}?{urlencode(params)}",
        headers={"User-Agent": "Mozilla/5.0 (compatible; RangersAnalysis/1.0)"},
    )
    for attempt in range(5):
        try:
            with urlopen(request, timeout=timeout) as response:
                return response.read().decode("utf-8")
        except (HTTPError, URLError) as exc:
            retryable = not isinstance(exc, HTTPError) or exc.code == 429 or exc.code >= 500
            if attempt == 4 or not retryable:
                raise
            delay = 2 ** (attempt + 1)
            print(f"Retrying {request.full_url} in {delay}s after {exc}")
            time.sleep(delay)
    raise RuntimeError("HTTP retry loop exited unexpectedly")


def fetch_globe_life_statcast(refresh: bool = False) -> pd.DataFrame:
    frames = []
    for season in SEASONS:
        raw_path = RAW / f"savant_statcast_globe_life_all_batters_{season}.csv"
        if refresh or not raw_path.exists():
            start, end = statcast_date_bounds(season)
            params = {
                "all": "true",
                "hfGT": "R|",
                "hfSea": f"{season}|",
                "hfStadium": f"{GLOBE_LIFE_FIELD_ID}|",
                "player_type": "batter",
                "game_date_gt": start,
                "game_date_lt": end,
                "type": "details",
            }
            csv_text = get_text(SAVANT_STATCAST_URL, params)
            raw_path.write_text(csv_text)
            time.sleep(0.75)
        frames.append(pd.read_csv(raw_path, low_memory=False))
    df = pd.concat(frames, ignore_index=True)
    df.to_csv(RAW / "savant_statcast_globe_life_all_batters_2022_2026.csv", index=False)
    return df


def numeric(df: pd.DataFrame, cols: list[str]) -> None:
    for col in cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")


def safe_div(num: float, denom: float) -> float:
    if denom is None or pd.isna(denom) or denom == 0:
        return float("nan")
    return float(num) / float(denom)


def summarize_globe_life(df: pd.DataFrame) -> pd.DataFrame:
    sc = df.copy()
    numeric(
        sc,
        [
            "woba_value",
            "woba_denom",
            "estimated_woba_using_speedangle",
            "estimated_slg_using_speedangle",
            "launch_speed",
            "launch_angle",
            "launch_speed_angle",
            "hit_distance_sc",
            "bat_speed",
            "swing_length",
            "game_year",
        ],
    )

    sc["bat_team"] = sc["home_team"].where(sc["inning_topbot"].eq("Bot"), sc["away_team"])
    sc["group"] = sc["bat_team"].where(sc["bat_team"].eq("TEX"), "Visitors")
    sc["group"] = sc["group"].replace({"TEX": "Rangers"})
    sc["is_pa"] = sc["woba_denom"].fillna(0) > 0
    sc["is_bbe"] = (
        sc["bb_type"].isin(["ground_ball", "line_drive", "fly_ball", "popup"])
        & sc["launch_speed"].notna()
        & sc["launch_angle"].notna()
    )
    sc["is_hardhit"] = sc["is_bbe"] & (sc["launch_speed"] >= 95)
    sc["is_barrel"] = sc["is_bbe"] & (sc["launch_speed_angle"] == 6)
    sc["is_sweetspot"] = sc["is_bbe"] & sc["launch_angle"].between(8, 32, inclusive="both")
    sc["xwoba_component"] = sc["estimated_woba_using_speedangle"].where(
        sc["estimated_woba_using_speedangle"].notna(),
        sc["woba_value"],
    )

    rows = []
    for (season, group), grp in sc.groupby(["game_year", "group"], dropna=False):
        pa = grp.loc[grp["is_pa"], "woba_denom"].sum()
        bbe = int(grp["is_bbe"].sum())
        events = grp.loc[grp["events"].notna(), "events"]
        row = {
            "Season": int(season),
            "group": group,
            "pitches": len(grp),
            "pa_woba_denom": pa,
            "bbe": bbe,
            "woba": safe_div(grp.loc[grp["is_pa"], "woba_value"].sum(), pa),
            "xwoba_approx": safe_div(grp.loc[grp["is_pa"], "xwoba_component"].sum(), pa),
            "xwoba_minus_woba": safe_div(grp.loc[grp["is_pa"], "xwoba_component"].sum(), pa)
            - safe_div(grp.loc[grp["is_pa"], "woba_value"].sum(), pa),
            "avg_ev": grp.loc[grp["is_bbe"], "launch_speed"].mean(),
            "avg_la": grp.loc[grp["is_bbe"], "launch_angle"].mean(),
            "hard_hit_rate": safe_div(grp["is_hardhit"].sum(), bbe),
            "barrel_rate_bbe": safe_div(grp["is_barrel"].sum(), bbe),
            "barrel_rate_pa": safe_div(grp["is_barrel"].sum(), pa),
            "sweet_spot_rate": safe_div(grp["is_sweetspot"].sum(), bbe),
            "xwoba_contact": grp.loc[grp["is_bbe"], "estimated_woba_using_speedangle"].mean(),
            "xslg_contact": grp.loc[grp["is_bbe"], "estimated_slg_using_speedangle"].mean(),
            "avg_distance": grp.loc[grp["is_bbe"], "hit_distance_sc"].mean(),
            "avg_bat_speed": grp["bat_speed"].mean(),
            "avg_swing_length": grp["swing_length"].mean(),
            "hr": int((events == "home_run").sum()),
            "hr_per_pa": safe_div((events == "home_run").sum(), pa),
            "strikeout_rate": safe_div((events == "strikeout").sum(), pa),
            "walk_rate": safe_div((events == "walk").sum(), pa),
        }
        for bb_type in ["ground_ball", "line_drive", "fly_ball", "popup"]:
            row[f"{bb_type}_rate"] = safe_div((grp["bb_type"] == bb_type).sum(), bbe)
        rows.append(row)

    summary = pd.DataFrame(rows).sort_values(["Season", "group"])
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="Refresh stadium Statcast source files.")
    args = parser.parse_args()

    RAW.mkdir(parents=True, exist_ok=True)
    PROCESSED.mkdir(parents=True, exist_ok=True)
    statcast = fetch_globe_life_statcast(refresh=args.force)
    summary = summarize_globe_life(statcast)
    summary.to_csv(
        PROCESSED / "savant_globe_life_rangers_vs_visitors_2022_2026.csv",
        index=False,
    )
    print("Wrote data/processed/savant_globe_life_rangers_vs_visitors_2022_2026.csv")


if __name__ == "__main__":
    main()
