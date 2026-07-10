#!/usr/bin/env python3
from __future__ import annotations

import argparse
import io
import json
import re
import time
import unicodedata
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PROCESSED = ROOT / "data" / "processed"
REPORTS = ROOT / "reports"

SEASONS = [2025, 2026]
CURRENT_END_DATE = (date.today() + timedelta(days=1)).isoformat()

SAVANT_STATCAST_URL = "https://baseballsavant.mlb.com/statcast_search/csv"
FG_LEADERS_URL = "https://www.fangraphs.com/api/leaders/major-league/data"
BREF_STANDARD_BATTING_URL = "https://www.baseball-reference.com/leagues/majors/{season}-standard-batting.shtml"
MATCHED_BINS_INPUT = PROCESSED / "globe_life_sector_matched_bins_2025_26_vs_2022_23.csv"

HOME_X = 125.42
HOME_Y = 198.27
SECTOR_ORDER = ["LF", "LCF", "CF", "RCF", "RF"]

STATCAST_USECOLS = [
    "game_date",
    "player_name",
    "batter",
    "events",
    "description",
    "game_type",
    "stand",
    "home_team",
    "away_team",
    "bb_type",
    "game_year",
    "inning_topbot",
    "hc_x",
    "hc_y",
    "hit_distance_sc",
    "launch_speed",
    "launch_angle",
    "estimated_ba_using_speedangle",
    "estimated_woba_using_speedangle",
    "estimated_slg_using_speedangle",
    "woba_value",
    "launch_speed_angle",
    "bat_speed",
    "swing_length",
]

FG_COLUMNS = [
    "Season",
    "PlayerName",
    "playerid",
    "TeamNameAbb",
    "TeamName",
    "PA",
    "wRC+",
    "wOBA",
    "xwOBA",
    "ISO",
    "SLG",
    "xSLG",
    "WAR",
    "HR",
    "BB%",
    "K%",
    "EV",
    "LA",
    "Barrel%",
    "HardHit%",
]


def numeric(df: pd.DataFrame, cols: Iterable[str]) -> None:
    for col in cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")


def safe_div(num: float, denom: float) -> float:
    if denom is None or pd.isna(denom) or denom == 0:
        return float("nan")
    return float(num) / float(denom)


def weighted_mean(values: pd.Series, weights: pd.Series) -> float:
    mask = values.notna() & weights.notna() & weights.gt(0)
    if not mask.any():
        return float("nan")
    return float(np.average(values[mask], weights=weights[mask]))


def normalize_name(name: object) -> str:
    if pd.isna(name):
        return ""
    text = unicodedata.normalize("NFKD", str(name))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower()
    text = text.replace(".", "")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def savant_display_name(name: object) -> str:
    if pd.isna(name):
        return ""
    text = str(name).strip()
    if "," not in text:
        return text
    last, first = text.split(",", 1)
    return f"{first.strip()} {last.strip()}".strip()


def clean_bref_player_name(name: object) -> str:
    if pd.isna(name):
        return ""
    text = str(name).replace("*", "").replace("#", "").strip()
    if "Ã" in text:
        try:
            text = text.encode("latin1").decode("utf-8")
        except UnicodeError:
            pass
    text = re.sub(r"\s+", " ", text)
    return text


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


def statcast_date_bounds(season: int) -> tuple[str, str]:
    start = f"{season}-03-01"
    end = CURRENT_END_DATE if season == 2026 else f"{season}-12-31"
    return start, end


def statcast_date_windows(season: int, days: int = 14) -> list[tuple[str, str]]:
    start_text, end_text = statcast_date_bounds(season)
    start = date.fromisoformat(start_text)
    end = date.fromisoformat(end_text)
    windows = []
    cursor = start
    while cursor < end:
        next_end = min(cursor + timedelta(days=days), end)
        windows.append((cursor.isoformat(), next_end.isoformat()))
        if next_end == end:
            break
        cursor = next_end - timedelta(days=1)
    return windows


def url_with_params(url: str, params: dict[str, object] | None = None) -> str:
    if not params:
        return url
    return f"{url}?{urlencode(params)}"


def get_text(
    url: str,
    params: dict[str, object] | None = None,
    timeout: int = 180,
    headers: dict[str, str] | None = None,
) -> str:
    request = Request(
        url_with_params(url, params),
        headers=headers or {"User-Agent": "Mozilla/5.0 (compatible; RangersAnalysis/1.0)"},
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


def download_file(url: str, params: dict[str, object], path: Path, force: bool = False) -> None:
    if path.exists() and path.stat().st_size > 1000 and not force:
        print(f"Using existing {path.name}")
        return

    tmp_path = path.with_suffix(path.suffix + ".tmp")
    print(f"Downloading {path.name}...")
    request = Request(
        url_with_params(url, params),
        headers={"User-Agent": "Mozilla/5.0 (compatible; RangersAnalysis/1.0)"},
    )
    with urlopen(request, timeout=900) as response:
        with tmp_path.open("wb") as handle:
            while chunk := response.read(1024 * 1024):
                if chunk:
                    handle.write(chunk)
    tmp_path.replace(path)
    print(f"Saved {path.name} ({path.stat().st_size / 1024 / 1024:.1f} MB)")


def read_statcast_csv(csv_text: str) -> pd.DataFrame:
    if not csv_text.strip():
        return pd.DataFrame()
    df = pd.read_csv(
        io.StringIO(csv_text),
        usecols=lambda col: col.lstrip("\ufeff") in STATCAST_USECOLS,
        encoding="utf-8-sig",
        low_memory=False,
    )
    df.columns = [col.lstrip("\ufeff") for col in df.columns]
    return df


def download_statcast_bbe_season(season: int, path: Path) -> pd.DataFrame:
    chunks = []
    for start, end in statcast_date_windows(season):
        params = {
            "all": "true",
            "hfGT": "R|",
            "hfSea": f"{season}|",
            "game_date_gt": start,
            "game_date_lt": end,
            "player_type": "batter",
            "hfBBT": r"fly\.\.ball|line\.\.drive|ground\.\.ball|popup|",
            "type": "details",
        }
        print(f"Downloading {path.name} window {start} to {end}...")
        csv_text = get_text(SAVANT_STATCAST_URL, params=params, timeout=900)
        chunk = read_statcast_csv(csv_text)
        if not chunk.empty:
            if len(chunk) >= 24900:
                print(f"WARNING: {path.name} window {start} to {end} returned {len(chunk)} rows")
            chunks.append(chunk)
        time.sleep(0.25)

    if not chunks:
        season_df = pd.DataFrame(columns=STATCAST_USECOLS)
    else:
        season_df = pd.concat(chunks, ignore_index=True).drop_duplicates()
    season_df.to_csv(path, index=False)
    print(f"Saved {path.name} ({len(season_df)} rows)")
    return season_df


def fetch_statcast_bbe(force: bool = False) -> pd.DataFrame:
    frames = []
    for season in SEASONS:
        path = RAW / f"savant_statcast_all_batters_bbe_{season}.csv"
        if force or not path.exists() or path.stat().st_size <= 1000:
            df = download_statcast_bbe_season(season, path)
        else:
            print(f"Using existing {path.name}")
            df = pd.read_csv(
                path,
                usecols=lambda col: col.lstrip("\ufeff") in STATCAST_USECOLS,
                encoding="utf-8-sig",
                low_memory=False,
            )
            df.columns = [col.lstrip("\ufeff") for col in df.columns]
        df["season_query"] = season
        frames.append(df)
        time.sleep(0.25)

    out = pd.concat(frames, ignore_index=True)
    out.to_csv(RAW / "savant_statcast_all_batters_bbe_2025_2026.csv", index=False)
    return out


def fg_leaders_params(season: int) -> dict[str, object]:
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
        "month": 0,
        "hand": "",
        "team": 0,
        "pageitems": 2500,
        "pagenum": 1,
        "ind": 0,
        "rost": 0,
        "players": "",
        "type": 8,
        "postseason": "",
        "sortdir": "default",
        "sortstat": "WAR",
    }


def get_json(url: str, params: dict[str, object]) -> object:
    return json.loads(get_text(url, params=params, timeout=180))


def fetch_fangraphs_hitters(force: bool = False) -> pd.DataFrame:
    rows = []
    for season in SEASONS:
        path = RAW / f"fangraphs_all_player_batting_{season}.json"
        if path.exists() and path.stat().st_size > 1000 and not force:
            payload = json.loads(path.read_text())
            print(f"Using existing {path.name}")
        else:
            print(f"Downloading {path.name}...")
            payload = get_json(FG_LEADERS_URL, fg_leaders_params(season))
            path.write_text(json.dumps(payload, indent=2, sort_keys=True))
            time.sleep(0.25)

        df = pd.DataFrame(payload.get("data", []))
        if df.empty:
            continue
        if "Season" not in df.columns:
            df["Season"] = season
        rows.append(df)

    fg = pd.concat(rows, ignore_index=True)
    fg.to_csv(RAW / "fangraphs_all_player_batting_2025_2026.csv", index=False)
    return fg


def fetch_baseball_reference_ops_plus(force: bool = False) -> pd.DataFrame:
    rows = []
    for season in SEASONS:
        path = RAW / f"baseball_reference_standard_batting_{season}.html"
        if path.exists() and path.stat().st_size > 1000 and not force:
            print(f"Using existing {path.name}")
        else:
            print(f"Downloading {path.name}...")
            html = get_text(
                BREF_STANDARD_BATTING_URL.format(season=season),
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125 Safari/537.36"
                    )
                },
                timeout=180,
            )
            path.write_text(html)
            time.sleep(3.5)

        tables = pd.read_html(path)
        player_tables = [
            table
            for table in tables
            if {"Player", "PA", "OPS+"}.issubset(set(str(col) for col in table.columns))
        ]
        if not player_tables:
            raise ValueError(f"Could not locate Baseball-Reference player batting table for {season}")
        table = player_tables[0].copy()
        table["Season"] = season
        rows.append(table)

    out = pd.concat(rows, ignore_index=True)
    out.to_csv(RAW / "baseball_reference_player_batting_ops_plus_2025_2026.csv", index=False)
    return out


def summarize_fangraphs(fg: pd.DataFrame) -> pd.DataFrame:
    present = [col for col in FG_COLUMNS if col in fg.columns]
    work = fg[present].copy()
    numeric(
        work,
        [
            "Season",
            "PA",
            "wRC+",
            "wOBA",
            "xwOBA",
            "ISO",
            "SLG",
            "xSLG",
            "WAR",
            "HR",
            "EV",
            "LA",
            "Barrel%",
            "HardHit%",
        ],
    )
    work["fg_name_key"] = work["PlayerName"].map(normalize_name)
    work = work[work["PA"].fillna(0) > 0].copy()

    rows = []
    for key, grp in work.groupby("fg_name_key", dropna=False):
        latest = grp.sort_values(["Season", "PA"], ascending=[False, False]).iloc[0]
        pa = grp["PA"].sum()
        rows.append(
            {
                "name_key": key,
                "fangraphs_name": latest.get("PlayerName"),
                "fangraphs_playerid": latest.get("playerid"),
                "fg_team_latest": latest.get("TeamNameAbb"),
                "fg_pa_2025_26": pa,
                "fg_wrc_plus": weighted_mean(grp["wRC+"], grp["PA"]),
                "fg_woba": weighted_mean(grp["wOBA"], grp["PA"]),
                "fg_xwoba": weighted_mean(grp["xwOBA"], grp["PA"]) if "xwOBA" in grp else float("nan"),
                "fg_iso": weighted_mean(grp["ISO"], grp["PA"]),
                "fg_slg": weighted_mean(grp["SLG"], grp["PA"]) if "SLG" in grp else float("nan"),
                "fg_xslg": weighted_mean(grp["xSLG"], grp["PA"]) if "xSLG" in grp else float("nan"),
                "fg_war": grp["WAR"].sum(min_count=1),
                "fg_hr": grp["HR"].sum(min_count=1),
                "fg_avg_ev": weighted_mean(grp["EV"], grp["PA"]) if "EV" in grp else float("nan"),
                "fg_avg_la": weighted_mean(grp["LA"], grp["PA"]) if "LA" in grp else float("nan"),
                "fg_barrel_pct": weighted_mean(grp["Barrel%"], grp["PA"]) if "Barrel%" in grp else float("nan"),
                "fg_hardhit_pct": weighted_mean(grp["HardHit%"], grp["PA"]) if "HardHit%" in grp else float("nan"),
            }
        )
    return pd.DataFrame(rows)


def summarize_baseball_reference(bref: pd.DataFrame) -> pd.DataFrame:
    work = bref.copy()
    work = work[work["Player"].ne("Player")].copy()
    work = work[work["Player"].ne("MLB Average")].copy()
    work["bref_player_name"] = work["Player"].map(clean_bref_player_name)
    work["name_key"] = work["bref_player_name"].map(normalize_name)
    numeric(work, ["Season", "PA", "OPS+", "OPS", "WAR"])
    work = work[work["PA"].fillna(0) > 0].copy()

    # Baseball-Reference includes aggregate rows like 2TM plus individual team rows.
    # Keep the aggregate row so traded players are not double-counted.
    keep_indices = []
    for (_season, key), grp in work.groupby(["Season", "name_key"], dropna=False):
        team = grp["Team"].astype(str)
        aggregate = grp[team.str.fullmatch(r"\d+TM", na=False)]
        if not aggregate.empty:
            keep_indices.extend(aggregate.index.tolist())
        else:
            keep_indices.extend(grp.index.tolist())
    work = work.loc[keep_indices].copy()

    rows = []
    for key, grp in work.groupby("name_key", dropna=False):
        latest = grp.sort_values(["Season", "PA"], ascending=[False, False]).iloc[0]
        rows.append(
            {
                "name_key": key,
                "bref_name": latest["bref_player_name"],
                "bref_team_latest": latest.get("Team"),
                "bref_pa_2025_26": grp["PA"].sum(),
                "bref_ops_plus": weighted_mean(grp["OPS+"], grp["PA"]),
                "bref_ops": weighted_mean(grp["OPS"], grp["PA"]),
                "bref_war": grp["WAR"].sum(min_count=1) if "WAR" in grp else float("nan"),
            }
        )
    return pd.DataFrame(rows)


def add_batted_ball_flags(df: pd.DataFrame) -> pd.DataFrame:
    work = df.copy()
    numeric(
        work,
        [
            "batter",
            "game_year",
            "hc_x",
            "hc_y",
            "hit_distance_sc",
            "launch_speed",
            "launch_angle",
            "estimated_ba_using_speedangle",
            "estimated_woba_using_speedangle",
            "estimated_slg_using_speedangle",
            "woba_value",
            "launch_speed_angle",
            "bat_speed",
            "swing_length",
        ],
    )
    work["display_name"] = work["player_name"].map(savant_display_name)
    work["name_key"] = work["display_name"].map(normalize_name)
    work["game_date"] = pd.to_datetime(work["game_date"], errors="coerce")
    work["bat_team"] = work["home_team"].where(work["inning_topbot"].eq("Bot"), work["away_team"])
    work["is_bbe"] = work["bb_type"].isin(["ground_ball", "line_drive", "fly_ball", "popup"])
    work = work[work["is_bbe"] & work["launch_speed"].notna() & work["launch_angle"].notna()].copy()

    work["is_hardhit"] = work["launch_speed"].ge(95)
    work["is_barrel"] = work["launch_speed_angle"].eq(6)
    work["is_sweetspot"] = work["launch_angle"].between(8, 32, inclusive="both")
    work["is_ground_ball"] = work["bb_type"].eq("ground_ball")
    work["is_line_drive"] = work["bb_type"].eq("line_drive")
    work["is_fly_ball"] = work["bb_type"].eq("fly_ball")
    work["is_popup"] = work["bb_type"].eq("popup")

    work["spray_angle"] = np.degrees(np.arctan2(work["hc_x"] - HOME_X, HOME_Y - work["hc_y"]))
    work["has_fair_sector"] = (
        work["hc_x"].notna()
        & work["hc_y"].notna()
        & work["spray_angle"].between(-55, 55)
    )
    work.loc[work["has_fair_sector"], "sector"] = work.loc[work["has_fair_sector"], "spray_angle"].map(
        sector_from_angle,
    )

    pull_rhb = work["stand"].eq("R") & work["sector"].isin(["LF", "LCF"])
    pull_lhb = work["stand"].eq("L") & work["sector"].isin(["RCF", "RF"])
    work["pull_sector"] = work["has_fair_sector"] & (pull_rhb | pull_lhb)
    work["center_or_gap_sector"] = work["sector"].isin(["LCF", "CF", "RCF"])
    work["dead_zone_bbe"] = (
        work["has_fair_sector"]
        & work["sector"].isin(["CF", "RCF", "RF"])
        & work["launch_speed"].between(98, 109, inclusive="both")
        & work["launch_angle"].between(20, 31, inclusive="both")
    )
    work["hard_low_line_bbe"] = (
        work["has_fair_sector"]
        & work["launch_speed"].ge(95)
        & work["launch_angle"].between(8, 19, inclusive="both")
    )
    work["pulled_hard_air_bbe"] = (
        work["pull_sector"]
        & work["launch_speed"].ge(95)
        & work["launch_angle"].between(20, 37, inclusive="both")
    )
    work["optimal_power_air_bbe"] = (
        work["has_fair_sector"]
        & work["launch_speed"].ge(100)
        & work["launch_angle"].between(26, 31, inclusive="both")
    )
    work["carry_candidate"] = (
        work["has_fair_sector"]
        & work["launch_speed"].between(80, 115, inclusive="both")
        & work["launch_angle"].between(8, 40, inclusive="both")
        & work["hit_distance_sc"].ge(150)
    )
    work["ev_bin"] = (np.round(work["launch_speed"] / 2) * 2).astype("Int64")
    work["la_bin"] = (np.round(work["launch_angle"] / 2) * 2).astype("Int64")
    return work


def add_suppression_loss(work: pd.DataFrame) -> pd.DataFrame:
    matched = pd.read_csv(MATCHED_BINS_INPUT)
    matched = matched[["sector", "ev_bin", "la_bin", "distance_change_ft"]].copy()
    matched["controlled_loss_ft"] = (-matched["distance_change_ft"]).clip(lower=0)
    merged = work.merge(matched, on=["sector", "ev_bin", "la_bin"], how="left")
    merged["matched_suppression_bin"] = merged["carry_candidate"] & merged["distance_change_ft"].notna()
    merged.loc[~merged["matched_suppression_bin"], "controlled_loss_ft"] = 0.0
    merged["severe_suppression_bbe"] = merged["matched_suppression_bin"] & merged["controlled_loss_ft"].ge(8)
    merged["suppressed_bbe"] = merged["matched_suppression_bin"] & merged["controlled_loss_ft"].gt(0)
    return merged


def stand_label(grp: pd.DataFrame) -> str:
    counts = grp["stand"].dropna().value_counts(normalize=True)
    if counts.empty:
        return ""
    if len(counts) > 1 and counts.max() < 0.8:
        return "S"
    return str(counts.idxmax())


def summarize_statcast(work: pd.DataFrame) -> pd.DataFrame:
    bool_cols = [
        "is_hardhit",
        "is_barrel",
        "is_sweetspot",
        "is_ground_ball",
        "is_line_drive",
        "is_fly_ball",
        "is_popup",
        "has_fair_sector",
        "carry_candidate",
        "matched_suppression_bin",
        "suppressed_bbe",
        "severe_suppression_bbe",
        "dead_zone_bbe",
        "hard_low_line_bbe",
        "pulled_hard_air_bbe",
        "optimal_power_air_bbe",
        "center_or_gap_sector",
    ]
    for col in bool_cols:
        work[col] = work[col].fillna(False).astype(bool)

    rows = []
    for (batter, name_key), grp in work.groupby(["batter", "name_key"], dropna=False):
        bbe = len(grp)
        latest = grp.sort_values("game_date").iloc[-1]
        matched = grp["matched_suppression_bin"].sum()
        total_loss = grp["controlled_loss_ft"].sum()
        rows.append(
            {
                "batter": int(batter) if not pd.isna(batter) else np.nan,
                "name_key": name_key,
                "player_name": latest["display_name"],
                "latest_team": latest["bat_team"],
                "bats": stand_label(grp),
                "recent_bbe": bbe,
                "avg_ev": grp["launch_speed"].mean(),
                "avg_launch_angle": grp["launch_angle"].mean(),
                "avg_distance": grp["hit_distance_sc"].mean(),
                "hard_hit_rate": safe_div(grp["is_hardhit"].sum(), bbe),
                "barrel_rate": safe_div(grp["is_barrel"].sum(), bbe),
                "sweet_spot_rate": safe_div(grp["is_sweetspot"].sum(), bbe),
                "ground_ball_rate": safe_div(grp["is_ground_ball"].sum(), bbe),
                "line_drive_rate": safe_div(grp["is_line_drive"].sum(), bbe),
                "fly_ball_rate": safe_div(grp["is_fly_ball"].sum(), bbe),
                "popup_rate": safe_div(grp["is_popup"].sum(), bbe),
                "xwoba_contact": grp["estimated_woba_using_speedangle"].mean(),
                "xba_contact": grp["estimated_ba_using_speedangle"].mean(),
                "xslg_contact": grp["estimated_slg_using_speedangle"].mean(),
                "woba_bbe": grp["woba_value"].mean(),
                "avg_bat_speed": grp["bat_speed"].mean(),
                "avg_swing_length": grp["swing_length"].mean(),
                "fair_sector_bbe": grp["has_fair_sector"].sum(),
                "carry_candidate_bbe": grp["carry_candidate"].sum(),
                "matched_carry_bbe": matched,
                "matched_coverage": safe_div(matched, grp["carry_candidate"].sum()),
                "total_controlled_loss_ft": total_loss,
                "loss_per_100_bbe": safe_div(total_loss, bbe) * 100,
                "avg_loss_per_matched_carry_bbe": safe_div(total_loss, matched),
                "suppressed_rate_matched": safe_div(grp["suppressed_bbe"].sum(), matched),
                "severe_rate_matched": safe_div(grp["severe_suppression_bbe"].sum(), matched),
                "dead_zone_rate": safe_div(grp["dead_zone_bbe"].sum(), bbe),
                "hard_low_line_rate": safe_div(grp["hard_low_line_bbe"].sum(), bbe),
                "pulled_hard_air_rate": safe_div(grp["pulled_hard_air_bbe"].sum(), bbe),
                "optimal_power_air_rate": safe_div(grp["optimal_power_air_bbe"].sum(), bbe),
                "center_gap_sector_rate": safe_div(grp["center_or_gap_sector"].sum(), bbe),
            }
        )
    return pd.DataFrame(rows)


def pct_rank(series: pd.Series, higher_is_better: bool = True) -> pd.Series:
    if higher_is_better:
        return series.rank(pct=True, ascending=True)
    return series.rank(pct=True, ascending=False)


def build_screen(
    statcast_summary: pd.DataFrame,
    fg_summary: pd.DataFrame,
    bref_summary: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    out = statcast_summary.merge(fg_summary, on="name_key", how="left")
    out = out.merge(bref_summary, on="name_key", how="left")

    not_obvious_star = (
        out["fg_war"].le(3.5)
        & out["fg_hr"].le(30)
        & (out["fg_wrc_plus"].le(115) | out["fg_pa_2025_26"].lt(525))
    )

    out["candidate_pool"] = (
        out["latest_team"].ne("TEX")
        & out["recent_bbe"].ge(90)
        & out["fg_pa_2025_26"].ge(150)
        & out["fg_wrc_plus"].between(85, 125, inclusive="both")
        & not_obvious_star
        & (
            out["hard_hit_rate"].ge(0.32)
            | out["xwoba_contact"].ge(0.350)
            | out["line_drive_rate"].ge(0.24)
        )
    )
    candidates = out[out["candidate_pool"]].copy()

    score_inputs = {
        "low_loss": ("loss_per_100_bbe", False, 0.28),
        "low_dead_zone": ("dead_zone_rate", False, 0.17),
        "low_severe": ("severe_rate_matched", False, 0.12),
        "hard_low_line": ("hard_low_line_rate", True, 0.16),
        "pulled_hard_air": ("pulled_hard_air_rate", True, 0.14),
        "contact_quality": ("xwoba_contact", True, 0.08),
        "offense_floor": ("fg_wrc_plus", True, 0.05),
    }
    for score_col, (source_col, higher, _weight) in score_inputs.items():
        candidates[f"{score_col}_pct"] = pct_rank(candidates[source_col].fillna(candidates[source_col].median()), higher)

    candidates["globe_life_fit_score"] = 0.0
    for score_col, (_source_col, _higher, weight) in score_inputs.items():
        candidates["globe_life_fit_score"] += candidates[f"{score_col}_pct"] * weight * 100

    candidates = candidates.sort_values(
        [
            "globe_life_fit_score",
            "loss_per_100_bbe",
            "fg_wrc_plus",
        ],
        ascending=[False, True, False],
    ).reset_index(drop=True)
    candidates["screen_rank"] = np.arange(1, len(candidates) + 1)

    out = out.merge(
        candidates[["batter", "screen_rank", "globe_life_fit_score"]],
        on="batter",
        how="left",
        suffixes=("", "_candidate"),
    )
    return out, candidates


def profile_note(row: pd.Series) -> str:
    notes = []
    if row["loss_per_100_bbe"] <= 175:
        notes.append("low projected carry penalty")
    if row["dead_zone_rate"] <= 0.04:
        notes.append("avoids CF/RCF/RF dead-zone contact")
    if row["hard_low_line_rate"] >= 0.12:
        notes.append("hard low-line contact")
    if row["pulled_hard_air_rate"] >= 0.10:
        notes.append("pull-side hard air")
    if row["optimal_power_air_rate"] >= 0.06:
        notes.append("has 26-31 degree power shape")
    if not notes:
        notes.append("balanced low-risk batted-ball mix")
    return "; ".join(notes[:3])


def fmt_pct(value: float) -> str:
    if pd.isna(value):
        return ""
    return f"{value * 100:.1f}%"


def fmt_num(value: float, places: int = 1) -> str:
    if pd.isna(value):
        return ""
    return f"{value:.{places}f}"


def write_report(candidates: pd.DataFrame) -> None:
    top = candidates.head(50).copy()
    top["fit_note"] = top.apply(profile_note, axis=1)

    lines = [
        "# Globe Life Field Value Hitter Screen",
        "",
        "Goal: find non-Rangers hitters whose recent batted-ball shape should be less exposed to the 2025-2026 Globe Life carry suppression, without simply returning the best hitters in baseball.",
        "",
        "Data pulled: Baseball Savant Statcast batted balls for all MLB hitters in 2025 and 2026 to date, FanGraphs all-player batting leader data for 2025 and 2026, and Baseball-Reference standard batting tables for OPS+. The park-impact layer reuses the Globe Life matched EV/LA/sector bins from the earlier suppression analysis.",
        "",
        "Eligibility filter: non-Rangers, at least 90 recent Statcast batted balls, at least 150 FanGraphs PA across 2025-2026, 85-125 weighted wRC+, and at least one playable contact-quality marker: 32% hard-hit rate, .350 xwOBA on contact, or 24% line-drive rate. I also added a value screen to remove obvious star-tier targets: no more than 3.5 FanGraphs WAR, no more than 30 HR, and either no more than 115 wRC+ or fewer than 525 PA.",
        "",
        "Score weighting: low projected Globe Life carry loss per 100 BBE, low dead-zone rate, low severe-loss rate, hard low-line-drive rate, pull-side hard-air rate, xwOBA on contact, and a small wRC+ floor. This is a park-fit screen, not a contract, health, defense, or trade-cost model.",
        "",
        "## Top 50 Park-Fit Targets",
        "",
        "| Rk | Player | Team | Bats | PA | OPS+ | wRC+ | Score | Loss/100 BBE | Dead-zone | Hard low-line | Pull hard-air | xwOBAcon | Fit note |",
        "|---:|---|---:|:---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for _, row in top.iterrows():
        lines.append(
            "| "
            + " | ".join(
                [
                    str(int(row["screen_rank"])),
                    str(row["player_name"]),
                    str(row["latest_team"]),
                    str(row["bats"]),
                    str(int(row["fg_pa_2025_26"])),
                    fmt_num(row["bref_ops_plus"], 0),
                    fmt_num(row["fg_wrc_plus"], 0),
                    fmt_num(row["globe_life_fit_score"], 1),
                    fmt_num(row["loss_per_100_bbe"], 0),
                    fmt_pct(row["dead_zone_rate"]),
                    fmt_pct(row["hard_low_line_rate"]),
                    fmt_pct(row["pulled_hard_air_rate"]),
                    fmt_num(row["xwoba_contact"], 3),
                    str(row["fit_note"]),
                ]
            )
            + " |"
        )

    best = top.head(5)
    lines.extend(
        [
            "",
            "## Quick Read",
            "",
            "The names at the top are not all the same type of hitter. Some avoid the problem by staying off the high, center-lane carry band; others add value because their damage tends to be hard line drives or pull-side air rather than middle-field carry that dies at the warning track.",
            "",
            "My first-pass shortlist from the screen:",
        ]
    )
    for _, row in best.iterrows():
        lines.append(
            f"- {row['player_name']} ({row['latest_team']}): {row['fit_note']}; "
            f"{fmt_num(row['bref_ops_plus'], 0)} OPS+, {fmt_num(row['fg_wrc_plus'], 0)} wRC+, "
            f"{fmt_num(row['loss_per_100_bbe'], 0)} projected lost ft per 100 BBE."
        )

    lines.extend(
        [
            "",
            "## Output Files",
            "",
            "- `data/processed/globe_life_value_hitter_screen_top20.csv`",
            "- `data/processed/globe_life_value_hitter_screen_top50.csv`",
            "- `data/processed/globe_life_value_hitter_screen_all.csv`",
            "- `data/raw/savant_statcast_all_batters_bbe_2025_2026.csv`",
            "- `data/raw/fangraphs_all_player_batting_2025_2026.csv`",
            "- `data/raw/baseball_reference_player_batting_ops_plus_2025_2026.csv`",
        ]
    )

    REPORTS.mkdir(parents=True, exist_ok=True)
    (REPORTS / "globe_life_value_hitter_targets.md").write_text("\n".join(lines) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="Re-download source files even if present.")
    args = parser.parse_args()

    RAW.mkdir(parents=True, exist_ok=True)
    PROCESSED.mkdir(parents=True, exist_ok=True)
    REPORTS.mkdir(parents=True, exist_ok=True)

    statcast_raw = fetch_statcast_bbe(force=args.force)
    fg_raw = fetch_fangraphs_hitters(force=args.force)
    bref_raw = fetch_baseball_reference_ops_plus(force=args.force)

    statcast = add_suppression_loss(add_batted_ball_flags(statcast_raw))
    statcast_summary = summarize_statcast(statcast)
    fg_summary = summarize_fangraphs(fg_raw)
    bref_summary = summarize_baseball_reference(bref_raw)

    all_screen, candidates = build_screen(statcast_summary, fg_summary, bref_summary)
    all_screen = all_screen.sort_values(
        ["globe_life_fit_score", "recent_bbe"],
        ascending=[False, False],
        na_position="last",
    )
    top20 = candidates.head(20).copy()
    top50 = candidates.head(50).copy()
    top20["fit_note"] = top20.apply(profile_note, axis=1)
    top50["fit_note"] = top50.apply(profile_note, axis=1)

    all_screen.to_csv(PROCESSED / "globe_life_value_hitter_screen_all.csv", index=False)
    top20.to_csv(PROCESSED / "globe_life_value_hitter_screen_top20.csv", index=False)
    top50.to_csv(PROCESSED / "globe_life_value_hitter_screen_top50.csv", index=False)
    candidates.to_csv(PROCESSED / "globe_life_value_hitter_screen_candidates.csv", index=False)
    write_report(candidates)

    print(f"Candidate pool: {len(candidates)} hitters")
    print(f"Wrote {PROCESSED / 'globe_life_value_hitter_screen_top20.csv'}")
    print(f"Wrote {PROCESSED / 'globe_life_value_hitter_screen_top50.csv'}")
    print(f"Wrote {REPORTS / 'globe_life_value_hitter_targets.md'}")


if __name__ == "__main__":
    main()
