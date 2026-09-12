from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from baseball_forecast.annual_rollup import _milb_full_season_coverage


def _write(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows), path)


def test_annual_coverage_accepts_authenticated_dated_transition_and_rejects_tampering(tmp_path):
    """Annual assembly must bind coverage to dated results, not end-of-year discovery."""
    snapshot = tmp_path / "milb/snapshots/full-2025"
    games, team_games, affiliations = [], [], []
    # team-0 legitimately moves from DSL under org-0 to AAA under org-1.
    affiliations.extend([
        {"team_id": "team-0", "organization_id": "org-0", "level_id": "DSL",
         "valid_from": "2025-01-01", "valid_through": "2025-06-30"},
        {"team_id": "team-0", "organization_id": "org-1", "level_id": "AAA",
         "valid_from": "2025-07-01", "valid_through": "2025-12-31"},
    ])
    for index, (team_id, organization, level, day) in enumerate((
        ("team-0", "org-0", "DSL", "2025-06-01"),
        ("team-0", "org-1", "AAA", "2025-08-01"),
        *[(f"team-{number}", f"org-{number}", "AAA", "2025-08-01") for number in range(2, 30)],
    )):
        game_id = f"game:{index}"
        games.append({"game_id": game_id, "source_game_id": str(index), "official_date": day,
                      "game_type": "R", "is_complete": True, "is_partial": False, "is_no_play": False})
        team_games.append({"game_id": game_id, "team_id": team_id, "organization_id": organization,
                           "season": 2025, "level_id": level})
        if team_id != "team-0":
            affiliations.append({"team_id": team_id, "organization_id": organization, "level_id": level,
                                 "valid_from": "2025-01-01", "valid_through": "2025-12-31"})
    tables = {
        "team": [{"team_id": "team-0", "organization_id": "org-1", "season": 2025,
                  "canonical_level": "AAA"}],
        "game": games,
        "team_game": team_games,
        "player_game_batting": [{"game_id": "game:0"}],
        "player_game_pitching": [{"game_id": "game:0"}],
        "population": [{"person_id": "person-0"}],
    }
    artifacts = []
    for table, rows in tables.items():
        path = snapshot / f"{table}.parquet"
        _write(path, rows)
        artifacts.append({"table": table, "path": str(path.relative_to(tmp_path)), "row_count": len(rows)})
    coverage = [{"organization_id": row["organization_id"], "season": 2025, "level_id": row["level_id"],
                 "state": "observed", "season_window_complete": True, "season_outcome_complete": True,
                 "expected_team_game_count": 1, "observed_team_game_count": 1,
                 "roster_expected_team_count": 1, "roster_observed_team_count": 1,
                 "partial_game_count": 0, "quarantine_count": 0} for row in team_games]
    coverage_path = snapshot / "coverage.json"
    coverage_path.write_text(json.dumps(coverage), encoding="utf-8")
    artifacts.append({"path": str(coverage_path.relative_to(tmp_path))})
    manifest = {"artifacts": artifacts}

    _games, counts, levels = _milb_full_season_coverage(tmp_path, manifest, season=2025,
                                                         affiliations=affiliations)
    assert counts["organization_count"] == 30
    assert levels == {"AAA", "DSL"}

    coverage[0]["level_id"] = "AAA"
    coverage_path.write_text(json.dumps(coverage), encoding="utf-8")
    with pytest.raises(ValueError, match="dated game membership"):
        _milb_full_season_coverage(tmp_path, manifest, season=2025, affiliations=affiliations)
