from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from baseball_core.storage import RawArtifact
from baseball_core.tracking import TruncatedStatcastPayload
import mlb_engine.statcast as mlb_statcast
from mlb_engine.statcast import fetch_statcast_adaptively, run_mlb_statcast_ingest
from milb_engine.statcast import run_milb_statcast_import


HEADER = "game_pk,game_date,at_bat_number,pitch_number,pitcher,batter,type,description,events,plate_x\n"


def _csv(*, game: int = 777001, day: str = "2025-07-10", venue: str | None = None) -> bytes:
    header = HEADER if venue is None else HEADER.rstrip("\n") + ",venue_id\n"
    row = f"{game},{day},1,1,101,202,B,ball,,0.1"
    if venue is not None:
        row += f",{venue}"
    return (header + row + "\n").encode()


@dataclass
class _Client:
    payload: bytes

    def fetch(self, *, start: date, end: date, team_code: str | None = None):
        artifact = RawArtifact(
            source_id="baseball_savant_mlb", payload_sha256=hashlib.sha256(self.payload).hexdigest(),
            payload_path="raw/payload.bin.gz", metadata_path=f"raw/{start}-{end}.json",
            retrieved_at="2026-09-05T00:00:00Z", source_revision="sha256:test",
            byte_count=len(self.payload), content_type="text/csv",
            request_url="https://baseballsavant.mlb.com/statcast_search/csv",
        )
        return SimpleNamespace(artifact=artifact, payload=self.payload)


def _json(path: Path, value: object) -> Path:
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def test_valid_row_delimited_local_cap_splits_and_one_day_fails(monkeypatch) -> None:
    monkeypatch.setattr(mlb_statcast, "LOCAL_CONSERVATIVE_RESPONSE_ROWS", 1)
    client = _Client(_csv())
    with pytest.raises(TruncatedStatcastPayload, match="one-day.*incomplete"):
        fetch_statcast_adaptively(client, start=date(2025, 7, 10), end=date(2025, 7, 10))


def test_canonical_input_content_changes_snapshot_identity(tmp_path: Path) -> None:
    games = [{"source_game_id": "777001", "game_id": "game:mlb_statsapi:777001",
              "official_date": "2025-07-10", "season": 2025}]
    first = _json(tmp_path / "games-a.json", games)
    second = _json(tmp_path / "games-b.json", [{**games[0], "proof_revision": "two"}])
    kwargs = dict(root=tmp_path / "platform", source_registry=Path("config/sources.yaml"),
                  seasons=[2025], start_date=date(2025, 7, 10), end_date=date(2025, 7, 10),
                  _client=_Client(_csv()))
    a = run_mlb_statcast_ingest(canonical_games=first, **kwargs)
    b = run_mlb_statcast_ingest(canonical_games=second, **kwargs)
    assert a["snapshot_id"] != b["snapshot_id"]
    assert a["input_lineage"][0]["sha256"] != b["input_lineage"][0]["sha256"]


def _milb_inputs(tmp_path: Path, *, csv_venue: str | None, level: str = "AAA",
                 season: int = 2023, manifest_level: str = "AAA",
                 basis: str = "all_aaa_since_2023",
                 league_name: str = "Pacific Coast League") -> tuple[Path, Path, Path, Path]:
    day = f"{season}-06-01"
    payload = _csv(game=2, day=day, venue=csv_venue)
    export = tmp_path / "milb.csv"
    export.write_bytes(payload)
    manifest = _json(tmp_path / "import.json", {
        "schema_version": "1.0.0", "source_id": "baseball_savant_milb",
        "exported_at": "2026-09-05T00:00:00Z", "season": season, "level": manifest_level,
        "date_from": day, "date_to": day,
        "coverage_basis": basis, "venue_ids": ["404"],
        "filters": {"level": "AAA"}, "payload_sha256": hashlib.sha256(payload).hexdigest(),
    })
    games = _json(tmp_path / "games.json", [{
        "source_game_id": "2", "game_id": "game:mlb_statsapi:2", "season": season,
        "official_date": day, "away_team_id": "away", "home_team_id": "home",
        "source_venue_id": "404",
    }])
    teams = _json(tmp_path / "teams.json", [
        {"team_id": "away", "season": season, "canonical_level": level,
         "league_name": league_name, "venue_id": "405"},
        {"team_id": "home", "season": season, "canonical_level": level,
         "league_name": league_name, "venue_id": "404"},
    ])
    return export, manifest, games, teams


def test_milb_missing_csv_venue_uses_canonical_actual_game_venue(tmp_path: Path) -> None:
    export, manifest, games, teams = _milb_inputs(tmp_path, csv_venue=None)
    result = run_milb_statcast_import(root=tmp_path / "platform", export_path=export,
                                      import_manifest=manifest, canonical_games=games,
                                      canonical_teams=teams)
    assert result["pitch_count"] == 1
    assert {row["role"] for row in result["input_lineage"]} == {"canonical_games", "canonical_teams"}


def test_milb_caller_labels_cannot_relabel_mlb_game_as_aaa(tmp_path: Path) -> None:
    export, manifest, games, teams = _milb_inputs(tmp_path, csv_venue=None, level="MLB")
    with pytest.raises(ValueError, match="does not corroborate AAA"):
        run_milb_statcast_import(root=tmp_path / "platform", export_path=export,
                                  import_manifest=manifest, canonical_games=games,
                                  canonical_teams=teams)


def test_fsl_basis_accepts_2021_alias_but_rejects_other_single_a_league(tmp_path: Path) -> None:
    accepted = tmp_path / "accepted"
    accepted.mkdir()
    args = _milb_inputs(accepted, csv_venue=None, level="Single-A", season=2021,
                        manifest_level="FSL", basis="fsl_since_2021",
                        league_name="Low-A Southeast")
    assert run_milb_statcast_import(root=accepted / "platform", export_path=args[0],
                                     import_manifest=args[1], canonical_games=args[2],
                                     canonical_teams=args[3])["pitch_count"] == 1
    rejected = tmp_path / "rejected"
    rejected.mkdir()
    args = _milb_inputs(rejected, csv_venue=None, level="Single-A", season=2021,
                        manifest_level="FSL", basis="fsl_since_2021",
                        league_name="Carolina League")
    with pytest.raises(ValueError, match="coverage evidence"):
        run_milb_statcast_import(root=rejected / "platform", export_path=args[0],
                                  import_manifest=args[1], canonical_games=args[2],
                                  canonical_teams=args[3])
