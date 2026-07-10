#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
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
REPORTS = ROOT / "reports"

SEASONS = [2024, 2025, 2026]
SPLITS = {"overall": 0, "road": 16}
CURRENT_END_DATE = (date.today() + timedelta(days=1)).isoformat()
FG_LEADERS_URL = "https://www.fangraphs.com/api/leaders/major-league/data"
MLB_SCHEDULE_URL = "https://statsapi.mlb.com/api/v1/schedule"


def fg_leaders_params(season: int, split_code: int) -> dict[str, object]:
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
        "team": "0,ts",
        "pageitems": 60,
        "pagenum": 1,
        "ind": 0,
        "rost": 0,
        "players": "",
        "type": 8,
        "postseason": "",
        "sortdir": "default",
        "sortstat": "WAR",
    }


def get_json(url: str, params: dict[str, object], timeout: int = 180) -> object:
    request = Request(
        f"{url}?{urlencode(params)}",
        headers={"User-Agent": "Mozilla/5.0 (compatible; RangersAnalysis/1.0)"},
    )
    for attempt in range(5):
        try:
            with urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError) as exc:
            retryable = not isinstance(exc, HTTPError) or exc.code == 429 or exc.code >= 500
            if attempt == 4 or not retryable:
                raise
            delay = 2 ** (attempt + 1)
            print(f"Retrying {request.full_url} in {delay}s after {exc}")
            time.sleep(delay)
    raise RuntimeError("HTTP retry loop exited unexpectedly")


def load_or_fetch_fangraphs(force: bool = False) -> pd.DataFrame:
    frames = []
    for season in SEASONS:
        for split_name, split_code in SPLITS.items():
            local_split = "total" if split_name == "overall" else "away"
            path = RAW / f"fangraphs_team_batting_{season}_{local_split}.json"
            if path.exists() and not force:
                payload = json.loads(path.read_text())
            else:
                payload = get_json(FG_LEADERS_URL, fg_leaders_params(season, split_code))
                path.write_text(json.dumps(payload, indent=2, sort_keys=True))
                time.sleep(0.25)
            df = pd.DataFrame(payload.get("data", []))
            if df.empty:
                continue
            df["Season"] = season
            df["rank_split"] = split_name
            frames.append(df)
    return pd.concat(frames, ignore_index=True)


def numeric(df: pd.DataFrame, cols: list[str]) -> None:
    for col in cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")


def aggregate_batting(fg: pd.DataFrame) -> pd.DataFrame:
    work = fg.copy()
    numeric(work, ["G", "R", "AB", "H", "BB", "HBP", "SF", "1B", "2B", "3B", "HR"])
    work["TB"] = work["1B"] + 2 * work["2B"] + 3 * work["3B"] + 4 * work["HR"]

    grouped = (
        work.groupby(["rank_split", "TeamNameAbb", "TeamName"], as_index=False)
        .agg(
            games=("G", "sum"),
            runs=("R", "sum"),
            ab=("AB", "sum"),
            hits=("H", "sum"),
            walks=("BB", "sum"),
            hbp=("HBP", "sum"),
            sf=("SF", "sum"),
            tb=("TB", "sum"),
        )
    )
    grouped["ba"] = grouped["hits"] / grouped["ab"]
    grouped["obp"] = (grouped["hits"] + grouped["walks"] + grouped["hbp"]) / (
        grouped["ab"] + grouped["walks"] + grouped["hbp"] + grouped["sf"]
    )
    grouped["slg"] = grouped["tb"] / grouped["ab"]
    return grouped


def load_or_fetch_schedule(force: bool = False) -> pd.DataFrame:
    path = RAW / "mlb_schedule_regular_season_2024_2026_to_date.json"
    use_cache = path.exists() and not force
    if use_cache:
        payload = json.loads(path.read_text())
        metadata = payload.get("_query_metadata", {})
        use_cache = metadata.get("seasons") == SEASONS and metadata.get("end_date") == CURRENT_END_DATE

    if not use_cache:
        date_blocks = []
        for season in SEASONS:
            season_end = CURRENT_END_DATE if season == 2026 else f"{season}-11-30"
            season_payload = get_json(
                MLB_SCHEDULE_URL,
                {
                    "sportId": 1,
                    "startDate": f"{season}-03-01",
                    "endDate": season_end,
                    "gameType": "R",
                    "hydrate": "team",
                },
                timeout=240,
            )
            date_blocks.extend(season_payload.get("dates", []))
            time.sleep(0.25)
        payload = {
            "_query_metadata": {"seasons": SEASONS, "end_date": CURRENT_END_DATE},
            "dates": sorted(date_blocks, key=lambda block: block.get("date", "")),
        }
        path.write_text(json.dumps(payload, indent=2, sort_keys=True))

    rows = []
    for date_block in payload.get("dates", []):
        for game in date_block.get("games", []):
            status = game.get("status", {})
            if status.get("codedGameState") != "F":
                continue
            teams = game.get("teams", {})
            away = teams["away"]
            home = teams["home"]
            away_team = away["team"]
            home_team = home["team"]
            away_score = away.get("score")
            home_score = home.get("score")
            if away_score is None or home_score is None:
                continue
            rows.append(
                {
                    "game_pk": game["gamePk"],
                    "game_date": game.get("gameDate", "")[:10],
                    "away_id": away_team["id"],
                    "away_abbr": away_team.get("abbreviation"),
                    "away_name": away_team.get("name"),
                    "away_score": away_score,
                    "home_id": home_team["id"],
                    "home_abbr": home_team.get("abbreviation"),
                    "home_name": home_team.get("name"),
                    "home_score": home_score,
                    "away_win": away_score > home_score,
                    "home_win": home_score > away_score,
                }
            )
    return pd.DataFrame(rows)


def aggregate_records(schedule: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for _, game in schedule.iterrows():
        rows.append(
            {
                "team_abbr": game["away_abbr"],
                "team_name": game["away_name"],
                "rank_split": "road",
                "wins": int(game["away_win"]),
                "losses": int(not game["away_win"]),
            }
        )
        rows.append(
            {
                "team_abbr": game["away_abbr"],
                "team_name": game["away_name"],
                "rank_split": "overall",
                "wins": int(game["away_win"]),
                "losses": int(not game["away_win"]),
            }
        )
        rows.append(
            {
                "team_abbr": game["home_abbr"],
                "team_name": game["home_name"],
                "rank_split": "overall",
                "wins": int(game["home_win"]),
                "losses": int(not game["home_win"]),
            }
        )
    out = (
        pd.DataFrame(rows)
        .groupby(["rank_split", "team_abbr", "team_name"], as_index=False)
        .agg(wins=("wins", "sum"), losses=("losses", "sum"))
    )
    out["win_pct"] = out["wins"] / (out["wins"] + out["losses"])
    return out


def ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def add_ranks(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for split, idx in out.groupby("rank_split").groups.items():
        split_idx = list(idx)
        for col, rank_col in [
            ("runs", "runs_rank"),
            ("ba", "ba_rank"),
            ("obp", "obp_rank"),
            ("slg", "slg_rank"),
            ("win_pct", "win_pct_rank"),
        ]:
            out.loc[split_idx, rank_col] = out.loc[split_idx, col].rank(
                method="min",
                ascending=False,
            )
    return out


def build_rankings(force: bool = False) -> pd.DataFrame:
    fg = load_or_fetch_fangraphs(force=force)
    batting = aggregate_batting(fg)
    schedule = load_or_fetch_schedule(force=force)
    records = aggregate_records(schedule)
    merged = batting.merge(
        records,
        left_on=["rank_split", "TeamNameAbb"],
        right_on=["rank_split", "team_abbr"],
        how="left",
    )
    merged["games"] = merged["wins"] + merged["losses"]
    ranked = add_ranks(merged)
    ranked.to_csv(PROCESSED / "rangers_since_2024_road_overall_rankings_all_teams.csv", index=False)
    rangers = ranked[ranked["TeamNameAbb"].eq("TEX")].copy()
    rangers.to_csv(PROCESSED / "rangers_since_2024_road_overall_rankings.csv", index=False)
    return ranked


def write_report(ranked: pd.DataFrame) -> None:
    tex = ranked[ranked["TeamNameAbb"].eq("TEX")].set_index("rank_split")
    cutoff = date.fromisoformat(CURRENT_END_DATE)
    cutoff_label = f"{cutoff.strftime('%B')} {cutoff.day}, {cutoff.year}"
    lines = [
        "# Rangers Rankings Since 2024",
        "",
        f"Window: 2024 regular season through completed 2026 regular-season games available before {cutoff_label}. Batting ranks use FanGraphs team batting splits aggregated from raw counts. W-L% uses completed MLB StatsAPI regular-season games.",
        "",
        "| Split | Games | Runs | BA | OBP | SLG | W-L% |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for split in ["road", "overall"]:
        row = tex.loc[split]
        lines.append(
            f"| {split.title()} | {int(row['games'])} | "
            f"{int(row['runs'])} ({ordinal(int(row['runs_rank']))}) | "
            f"{row['ba']:.3f} ({ordinal(int(row['ba_rank']))}) | "
            f"{row['obp']:.3f} ({ordinal(int(row['obp_rank']))}) | "
            f"{row['slg']:.3f} ({ordinal(int(row['slg_rank']))}) | "
            f"{row['win_pct']:.3f} ({ordinal(int(row['win_pct_rank']))}) |"
        )

    lines.extend(
        [
            "",
            "Plain ranks only:",
            "",
        ]
    )
    for split in ["road", "overall"]:
        row = tex.loc[split]
        lines.extend(
            [
                f"## {split.title()}",
                f"- Runs: {ordinal(int(row['runs_rank']))}",
                f"- BA: {ordinal(int(row['ba_rank']))}",
                f"- OBP: {ordinal(int(row['obp_rank']))}",
                f"- SLG: {ordinal(int(row['slg_rank']))}",
                f"- W-L%: {ordinal(int(row['win_pct_rank']))}",
                "",
            ]
        )
    (REPORTS / "rangers_since_2024_road_overall_rankings.md").write_text("\n".join(lines))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="Refresh source files from FanGraphs and MLB StatsAPI.")
    args = parser.parse_args()
    RAW.mkdir(parents=True, exist_ok=True)
    PROCESSED.mkdir(parents=True, exist_ok=True)
    REPORTS.mkdir(parents=True, exist_ok=True)
    ranked = build_rankings(force=args.force)
    write_report(ranked)
    print("Wrote rankings report and CSV")


if __name__ == "__main__":
    main()
