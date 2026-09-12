"""Safety boundary for the opt-in MiLB period-aggregate acquisition plan."""
from __future__ import annotations

from datetime import date, datetime, timezone
import json
from pathlib import Path
import runpy

import pytest

from baseball_core.storage import ImmutableRawStore


SCRIPT = Path(__file__).resolve().parents[2] / "scripts/acquire_milb_period_aggregates.py"


def _module() -> dict:
    return runpy.run_path(str(SCRIPT))


def _catalog(
    root: Path, *, season: int, sport: int, team_ids: tuple[int, ...],
    url: str | None = None, rows: list[dict] | None = None,
) -> dict:
    payload_rows = rows if rows is not None else [
        {"id": team, "season": season, "sport": {"id": sport}} for team in team_ids
    ]
    payload = json.dumps({"teams": payload_rows}, sort_keys=True).encode()
    request_url = url or (
        f"https://statsapi.mlb.com/api/v1/teams?sportId={sport}&season={season}"
    )
    artifact = ImmutableRawStore(root).put(
        source_id="mlb_statsapi", payload=payload,
        retrieved_at=datetime(2026, 9, 5, tzinfo=timezone.utc),
        source_revision=f"catalog-{season}-{sport}", request_url=request_url,
        content_type="application/json",
    )
    return {
        "validated": True,
        "request_scope": {"kind": "teams", "season": season, "sport_id": sport},
        "metadata_path": artifact.metadata_path,
        "payload_sha256": artifact.payload_sha256,
        "row_count": len(payload_rows),
    }


def _root_with_catalogs(root: Path, *, season: int, sports: tuple[int, ...]) -> Path:
    requests = {
        f"teams:{season}:{sport}": _catalog(
            root, season=season, sport=sport, team_ids=(sport * 100 + 1, sport * 100 + 2)
        )
        for sport in sports
    }
    state = root / "ingest/milb/state.json"
    state.parent.mkdir(parents=True)
    state.write_text(json.dumps({"requests": requests}))
    return root


def test_full_official_catalog_plan_is_universal_but_team_filter_never_is(tmp_path: Path) -> None:
    build = _module()["build_plan"]
    sports = (11, 12, 13, 14, 16)
    root = _root_with_catalogs(tmp_path, season=2025, sports=sports)
    universal = build(root, 2025, date(2025, 4, 1), date(2025, 4, 30), sports)
    assert universal["universal_scope"] is True
    assert len(universal["teams"]) == 10
    assert universal["team_group_periods"] == 20
    assert universal["training_ready"] is False
    assert "separate" in universal["population_proof"]
    team = universal["teams"][0]["team_id"]
    filtered = build(root, 2025, date(2025, 4, 1), date(2025, 4, 30), sports, (team,))
    assert filtered["universal_scope"] is False
    assert [row["team_id"] for row in filtered["teams"]] == [team]


@pytest.mark.parametrize("query", ["teamId=451", "teamId=", "leagueIds="])
def test_catalog_url_cannot_hide_a_team_or_blank_filter(tmp_path: Path, query: str) -> None:
    sport = 11
    item = _catalog(
        tmp_path, season=2025, sport=sport, team_ids=(451,),
        url=f"https://statsapi.mlb.com/api/v1/teams?sportId=11&season=2025&{query}",
    )
    state = tmp_path / "ingest/milb/state.json"
    state.parent.mkdir(parents=True)
    state.write_text(json.dumps({"requests": {"teams:2025:11": item}}))
    with pytest.raises(ValueError, match="filtered or outside scope"):
        _module()["verified_teams"](tmp_path, 2025, (11,))


def test_missing_catalog_and_tampered_raw_bytes_are_denied(tmp_path: Path) -> None:
    verified = _module()["verified_teams"]
    state = tmp_path / "ingest/milb/state.json"
    state.parent.mkdir(parents=True)
    state.write_text(json.dumps({"requests": {}}))
    with pytest.raises(KeyError):
        verified(tmp_path, 2025, (11,))

    item = _catalog(tmp_path, season=2025, sport=11, team_ids=(451,))
    state.write_text(json.dumps({"requests": {"teams:2025:11": item}}))
    artifact = ImmutableRawStore(tmp_path).load(item["metadata_path"])
    (tmp_path / artifact.payload_path).write_bytes(b"tampered")
    with pytest.raises(Exception, match="raw payload|decode|corrupt"):
        verified(tmp_path, 2025, (11,))


@pytest.mark.parametrize(
    "rows",
    [
        [{"id": 451, "season": 2024, "sport": {"id": 11}}],
        [{"id": 451, "season": 2025, "sport": {"id": 12}}],
        [
            {"id": 451, "season": 2025, "sport": {"id": 11}},
            {"id": 451, "season": 2025, "sport": {"id": 11}},
        ],
    ],
)
def test_wrong_season_sport_and_duplicate_catalog_rows_are_denied(
    tmp_path: Path, rows: list[dict]
) -> None:
    item = _catalog(tmp_path, season=2025, sport=11, team_ids=(), rows=rows)
    state = tmp_path / "ingest/milb/state.json"
    state.parent.mkdir(parents=True)
    state.write_text(json.dumps({"requests": {"teams:2025:11": item}}))
    with pytest.raises(ValueError, match="duplicate or wrong-scope"):
        _module()["verified_teams"](tmp_path, 2025, (11,))


def test_2020_is_refused_and_sport_15_remains_historical_only(tmp_path: Path) -> None:
    build = _module()["build_plan"]
    with pytest.raises(ValueError, match="non-2020"):
        build(tmp_path, 2020, date(2020, 1, 1), date(2020, 12, 31), (11, 15))
    with pytest.raises(ValueError, match="historical sport"):
        build(tmp_path, 2021, date(2021, 1, 1), date(2021, 1, 31), (15,))

    sports = (11, 12, 13, 14, 15, 16)
    root = _root_with_catalogs(tmp_path, season=2010, sports=sports)
    full = build(root, 2010, date(2010, 6, 1), date(2010, 6, 30), sports)
    assert full["universal_scope"] is True
    short_only = build(root, 2010, date(2010, 6, 1), date(2010, 6, 30), (15,))
    assert short_only["universal_scope"] is False


def test_default_dry_run_reads_archived_catalogs_without_loading_adapter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sports = (11, 12, 13, 14, 16)
    _root_with_catalogs(tmp_path, season=2025, sports=sports)
    module = _module()
    assert "PeriodAggregateClient" not in module
    monkeypatch.setattr(
        "sys.argv",
        [str(SCRIPT), "--root", str(tmp_path), "--season", "2025",
         "--start-date", "2025-04-01", "--end-date", "2025-04-30"],
    )
    module["main"]()
    plan = json.loads(capsys.readouterr().out)
    assert plan["universal_scope"] is True
    assert plan["training_ready"] is False
    assert not (tmp_path / "locks").exists()
