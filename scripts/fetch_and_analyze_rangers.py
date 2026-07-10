#!/usr/bin/env python3
from __future__ import annotations

import csv
import io
import json
import math
import re
import time
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PROCESSED = ROOT / "data" / "processed"

SEASONS = [2022, 2023, 2024, 2025, 2026]
CURRENT_END_DATE = (date.today() + timedelta(days=1)).isoformat()
RANGERS_FG_TEAM_ID = 13
RANGERS_MLB_TEAM_ID = 140

FG_LEADERS_URL = "https://www.fangraphs.com/api/leaders/major-league/data"
FG_GUTS_URL = "https://www.fangraphs.com/api/tools/guts/data"
SAVANT_STATCAST_URL = "https://baseballsavant.mlb.com/statcast_search/csv"
SAVANT_PARK_URL = "https://baseballsavant.mlb.com/leaderboard/statcast-park-factors"
MLB_ROSTER_URL = f"https://statsapi.mlb.com/api/v1/teams/{RANGERS_MLB_TEAM_ID}/roster"

SPLITS = {
    "total": 0,
    "home": 15,
    "away": 16,
}

CORE_FG_COLUMNS = [
    "Season",
    "split",
    "TeamNameAbb",
    "TeamName",
    "teamid",
    "PA",
    "AVG",
    "OBP",
    "SLG",
    "OPS",
    "ISO",
    "BABIP",
    "wOBA",
    "wRC+",
    "WAR",
    "HR",
    "BB%",
    "K%",
    "GB%",
    "FB%",
    "LD%",
    "HR/FB",
    "O-Swing%",
    "Z-Contact%",
    "Contact%",
    "SwStr%",
    "Pull%",
    "Cent%",
    "Oppo%",
    "Soft%",
    "Med%",
    "Hard%",
    "EV",
    "LA",
    "Barrels",
    "Barrel%",
    "HardHit%",
    "xwOBA",
    "xAVG",
    "xSLG",
    "AvgBatSpeed",
    "SwingLength",
    "SquaredUpContact%",
    "IdealAttackAngle%",
]

PLAYER_FG_COLUMNS = ["PlayerName", "playerid", "Pos"] + CORE_FG_COLUMNS


def url_with_params(url: str, params: dict[str, object] | None = None) -> str:
    if not params:
        return url
    return f"{url}?{urlencode(params)}"


def get_text(url: str, params: dict[str, object] | None = None, timeout: int = 180) -> str:
    request = Request(
        url_with_params(url, params),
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


def get_json(url: str, params: dict[str, object] | None = None) -> object:
    return json.loads(get_text(url, params=params, timeout=120))


def write_json(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, indent=2, sort_keys=True))


def fg_leaders_params(season: int, split_code: int, team: str | int, pageitems: int) -> dict[str, object]:
    return {
        "age": "",
        "pos": "all",
        "stats": "bat",
        "lg": "all",
        "qual": 0,
        "season": season,
        "season1": season,
        "startdate": "",
        "enddate": "",
        "month": split_code,
        "hand": "",
        "team": team,
        "pageitems": pageitems,
        "pagenum": 1,
        "ind": 0,
        "rost": 0,
        "players": "",
        "type": 8,
        "postseason": "",
        "sortdir": "default",
        "sortstat": "WAR",
    }


def fetch_fangraphs() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    team_rows: list[pd.DataFrame] = []
    player_rows: list[pd.DataFrame] = []

    for season in SEASONS:
        for split, split_code in SPLITS.items():
            team_payload = get_json(
                FG_LEADERS_URL,
                fg_leaders_params(season, split_code, "0,ts", 60),
            )
            write_json(RAW / f"fangraphs_team_batting_{season}_{split}.json", team_payload)
            team_df = pd.DataFrame(team_payload.get("data", []))
            if not team_df.empty:
                team_df["split"] = split
                team_rows.append(team_df)

            player_payload = get_json(
                FG_LEADERS_URL,
                fg_leaders_params(season, split_code, RANGERS_FG_TEAM_ID, 300),
            )
            write_json(RAW / f"fangraphs_rangers_player_batting_{season}_{split}.json", player_payload)
            player_df = pd.DataFrame(player_payload.get("data", []))
            if not player_df.empty:
                player_df["split"] = split
                player_rows.append(player_df)

            time.sleep(0.25)

    team_all = pd.concat(team_rows, ignore_index=True)
    player_all = pd.concat(player_rows, ignore_index=True)

    team_all.to_csv(RAW / "fangraphs_team_batting_2022_2026_all_splits.csv", index=False)
    player_all.to_csv(RAW / "fangraphs_rangers_player_batting_2022_2026_all_splits.csv", index=False)

    pf_rows = []
    for season in SEASONS:
        payload = get_json(FG_GUTS_URL, {"season": season, "type": "pf", "teamid": 0})
        write_json(RAW / f"fangraphs_park_factors_{season}.json", payload)
        pf_rows.extend(payload)
        time.sleep(0.15)

    pf_df = pd.DataFrame(pf_rows)
    pf_df.to_csv(RAW / "fangraphs_park_factors_2022_2026.csv", index=False)

    return team_all, player_all, pf_df


def parse_savant_data_array(html: str) -> list[dict[str, object]]:
    marker = "var data = "
    start = html.find(marker)
    if start == -1:
        raise ValueError("Could not locate Baseball Savant data array")
    start += len(marker)

    level = 0
    in_string = False
    escaped = False
    for idx, char in enumerate(html[start:], start):
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        else:
            if char == '"':
                in_string = True
            elif char == "[":
                level += 1
            elif char == "]":
                level -= 1
                if level == 0:
                    return json.loads(html[start : idx + 1])
    raise ValueError("Could not parse Baseball Savant data array")


def fetch_savant_park_factors() -> tuple[pd.DataFrame, pd.DataFrame]:
    yearly_rows = []
    distance_rows = []

    for season in SEASONS:
        yearly_html = get_text(
            SAVANT_PARK_URL,
            {
                "type": "year",
                "year": season,
                "batSide": "",
                "stat": "index_wOBA",
                "condition": "All",
                "rolling": 1,
                "parks": "mlb",
            },
            timeout=120,
        )
        (RAW / f"savant_park_factors_year_{season}.html").write_text(yearly_html)
        yearly_rows.extend(parse_savant_data_array(yearly_html))

        distance_html = get_text(
            SAVANT_PARK_URL,
            {
                "type": "distance",
                "year": season,
                "batSide": "",
                "stat": "index_hardhit",
                "condition": "All",
                "rolling": 1,
                "parks": "mlb",
            },
            timeout=120,
        )
        (RAW / f"savant_park_factors_distance_{season}.html").write_text(distance_html)
        distance_rows.extend(parse_savant_data_array(distance_html))
        time.sleep(0.25)

    yearly_df = pd.DataFrame(yearly_rows)
    distance_df = pd.DataFrame(distance_rows)

    yearly_df.to_csv(RAW / "savant_park_factors_year_2022_2026.csv", index=False)
    distance_df.to_csv(RAW / "savant_park_factors_distance_2022_2026.csv", index=False)

    return yearly_df, distance_df


def fetch_rosters() -> None:
    for roster_type, label in [("active", "active"), ("40Man", "40man")]:
        payload = get_json(MLB_ROSTER_URL, {"rosterType": roster_type, "season": 2026})
        write_json(RAW / f"mlb_statsapi_rangers_{label}_roster_2026.json", payload)
        time.sleep(0.15)


def statcast_date_bounds(season: int) -> tuple[str, str]:
    start = f"{season}-03-01"
    if season == 2026:
        end = CURRENT_END_DATE
    else:
        end = f"{season}-12-31"
    return start, end


def fetch_statcast() -> pd.DataFrame:
    frames = []
    for season in SEASONS:
        start, end = statcast_date_bounds(season)
        params = {
            "all": "true",
            "hfGT": "R|",
            "hfSea": f"{season}|",
            "player_type": "batter",
            "game_date_gt": start,
            "game_date_lt": end,
            "team": "TEX",
            "home_road": "",
            "type": "details",
        }
        csv_text = get_text(SAVANT_STATCAST_URL, params, timeout=300)
        raw_path = RAW / f"savant_statcast_rangers_batting_{season}.csv"
        raw_path.write_text(csv_text)
        df = pd.read_csv(io.StringIO(csv_text), low_memory=False)
        df["season_query"] = season
        frames.append(df)
        time.sleep(0.75)

    all_df = pd.concat(frames, ignore_index=True)
    all_df.to_csv(RAW / "savant_statcast_rangers_batting_2022_2026.csv", index=False)
    return all_df


def numeric(df: pd.DataFrame, cols: Iterable[str]) -> None:
    for col in cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")


def pick_columns(df: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    present = [col for col in cols if col in df.columns]
    return df[present].copy()


def add_team_ranks(team_df: pd.DataFrame) -> pd.DataFrame:
    numeric(team_df, ["PA", "wRC+", "wOBA", "SLG", "OPS", "ISO", "HR", "WAR", "xwOBA", "xSLG"])
    out = pick_columns(team_df, CORE_FG_COLUMNS)
    out = out.sort_values(["Season", "split", "TeamNameAbb"]).copy()
    for metric in ["wRC+", "wOBA", "SLG", "OPS", "ISO", "HR", "xwOBA", "xSLG"]:
        if metric in out.columns:
            out[f"{metric}_rank"] = out.groupby(["Season", "split"])[metric].rank(
                method="min",
                ascending=False,
            )
    return out


def statcast_home_road(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    sc = df.copy()
    numeric(
        sc,
        [
            "woba_value",
            "woba_denom",
            "estimated_woba_using_speedangle",
            "estimated_ba_using_speedangle",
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
    sc["split"] = sc.apply(
        lambda row: "home" if row.get("home_team") == "TEX" else ("away" if row.get("away_team") == "TEX" else "other"),
        axis=1,
    )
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

    group_cols = ["game_year", "split"]
    rows = []
    for keys, grp in sc.groupby(group_cols, dropna=False):
        season, split = keys
        pa = grp.loc[grp["is_pa"], "woba_denom"].sum()
        bbe = int(grp["is_bbe"].sum())
        row = {
            "Season": int(season),
            "split": split,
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
        }
        for bb_type in ["ground_ball", "line_drive", "fly_ball", "popup"]:
            row[f"{bb_type}_rate"] = safe_div((grp["bb_type"] == bb_type).sum(), bbe)
        rows.append(row)

    split_summary = pd.DataFrame(rows).sort_values(["Season", "split"])

    player_rows = []
    for keys, grp in sc.groupby(["game_year", "split", "player_name", "batter"], dropna=False):
        season, split, player_name, batter = keys
        pa = grp.loc[grp["is_pa"], "woba_denom"].sum()
        if pa < 25:
            continue
        bbe = int(grp["is_bbe"].sum())
        player_rows.append(
            {
                "Season": int(season),
                "split": split,
                "player_name": player_name,
                "batter": batter,
                "pa_woba_denom": pa,
                "bbe": bbe,
                "woba": safe_div(grp.loc[grp["is_pa"], "woba_value"].sum(), pa),
                "xwoba_approx": safe_div(grp.loc[grp["is_pa"], "xwoba_component"].sum(), pa),
                "xwoba_minus_woba": safe_div(grp.loc[grp["is_pa"], "xwoba_component"].sum(), pa)
                - safe_div(grp.loc[grp["is_pa"], "woba_value"].sum(), pa),
                "avg_ev": grp.loc[grp["is_bbe"], "launch_speed"].mean(),
                "hard_hit_rate": safe_div(grp["is_hardhit"].sum(), bbe),
                "barrel_rate_bbe": safe_div(grp["is_barrel"].sum(), bbe),
            }
        )

    player_summary = pd.DataFrame(player_rows).sort_values(
        ["Season", "split", "pa_woba_denom"],
        ascending=[True, True, False],
    )
    return split_summary, player_summary


def safe_div(num: float, denom: float) -> float:
    if denom is None or pd.isna(denom) or denom == 0:
        return float("nan")
    return float(num) / float(denom)


def make_summary_files(
    fg_team: pd.DataFrame,
    fg_players: pd.DataFrame,
    fg_pf: pd.DataFrame,
    savant_pf: pd.DataFrame,
    savant_distance: pd.DataFrame,
    statcast: pd.DataFrame,
) -> None:
    ranked = add_team_ranks(fg_team)
    ranked.to_csv(PROCESSED / "fangraphs_team_batting_ranked_2022_2026.csv", index=False)

    rangers_team = ranked[ranked["TeamNameAbb"].eq("TEX")].copy()
    rangers_team.to_csv(PROCESSED / "fangraphs_rangers_team_batting_2022_2026.csv", index=False)

    player_core = pick_columns(fg_players, PLAYER_FG_COLUMNS)
    numeric(player_core, ["PA", "wRC+", "wOBA", "xwOBA", "SLG", "xSLG", "HR", "WAR", "HardHit%", "Barrel%"])
    player_core.to_csv(PROCESSED / "fangraphs_rangers_player_batting_2022_2026.csv", index=False)

    sc_split, sc_players = statcast_home_road(statcast)
    sc_split.to_csv(PROCESSED / "savant_rangers_statcast_home_road_2022_2026.csv", index=False)
    sc_players.to_csv(PROCESSED / "savant_rangers_statcast_players_2022_2026.csv", index=False)

    fg_rangers_pf = fg_pf[fg_pf["Team"].eq("Rangers")].copy()
    fg_rangers_pf.to_csv(PROCESSED / "fangraphs_rangers_park_factors_2022_2026.csv", index=False)

    savant_rangers_pf = savant_pf[
        (savant_pf["main_team_id"].astype(str) == str(RANGERS_MLB_TEAM_ID))
        | savant_pf["name_display_club"].eq("Rangers")
    ].copy()
    savant_rangers_pf.to_csv(PROCESSED / "savant_globe_life_park_factors_2022_2026.csv", index=False)

    savant_rangers_distance = savant_distance[
        (savant_distance["main_team_id"].astype(str) == str(RANGERS_MLB_TEAM_ID))
        | savant_distance["name_display_club"].eq("Rangers")
    ].copy()
    savant_rangers_distance.to_csv(PROCESSED / "savant_globe_life_distance_environment_2022_2026.csv", index=False)

    merged = rangers_team.merge(
        sc_split,
        on=["Season", "split"],
        how="left",
        suffixes=("_fg", "_savant"),
    )
    merged.to_csv(PROCESSED / "rangers_hitting_combined_summary_2022_2026.csv", index=False)


def main() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    PROCESSED.mkdir(parents=True, exist_ok=True)

    print("Fetching FanGraphs team/player batting and park factors...")
    fg_team, fg_players, fg_pf = fetch_fangraphs()

    print("Fetching Baseball Savant park factors and distance/environment tables...")
    savant_pf, savant_distance = fetch_savant_park_factors()

    print("Fetching Baseball Savant Statcast pitch-level Rangers batting CSVs...")
    statcast = fetch_statcast()

    print("Fetching MLB StatsAPI Rangers roster snapshots...")
    fetch_rosters()

    print("Writing processed summaries...")
    make_summary_files(fg_team, fg_players, fg_pf, savant_pf, savant_distance, statcast)

    manifest = {
        "created_at_local_note": (
            f"Run on local machine; 2026 Statcast through game_date_lt={CURRENT_END_DATE}."
        ),
        "seasons": SEASONS,
        "sources": {
            "fangraphs_leaders": FG_LEADERS_URL,
            "fangraphs_park_factors": FG_GUTS_URL,
            "baseball_savant_statcast_search": SAVANT_STATCAST_URL,
            "baseball_savant_park_factors": SAVANT_PARK_URL,
            "mlb_statsapi_rosters": MLB_ROSTER_URL,
        },
    }
    write_json(PROCESSED / "manifest.json", manifest)
    print("Done.")


if __name__ == "__main__":
    main()
