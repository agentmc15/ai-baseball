from __future__ import annotations

from datetime import date
import json

import pytest

from baseball_core.identity import stable_internal_id
from milb_engine.ingest import run_milb_ingest
from milb_engine.statsapi_milb import IncompleteMilbPayload, normalize_game
from test_milb import _game, _teams
from test_milb_population import Network, REGISTRY, _client, _organizations

DAY = date(2025, 7, 10)


def _team_index():
    return {str(row["id"]): {"team_id": stable_internal_id("team", "mlb_statsapi", row["id"]),
        "source_team_id": str(row["id"]), "organization_id": stable_internal_id("org", "mlb_statsapi", row["parentOrg"]["id"]),
        "canonical_level": "High-A"} for row in _teams()["teams"]}


def test_team_and_pitcher_earned_runs_are_preserved_without_invalid_sum_gate():
    schedule, box = _game()
    away = box["teams"]["away"]
    away["teamStats"]["pitching"]["earnedRuns"] = 3
    away["players"]["ID201"]["stats"]["pitching"]["earnedRuns"] = 4
    rows = normalize_game(schedule, box, team_index=_team_index(), artifact={"metadata_path": "raw/box.json"})
    team_row = next(row for row in rows["team_game"] if row["side"] == "away")
    pitcher_row = next(row for row in rows["player_game_pitching"] if row["team_id"] == team_row["team_id"])
    assert team_row["team_pitching_earned_runs"] == 3 and pitcher_row["earned_runs"] == 4
    assert team_row["raw_artifact"] == pitcher_row["raw_artifact"] == "raw/box.json"


@pytest.mark.parametrize("field", ["outs", "batters_faced", "hits", "runs", "base_on_balls", "strike_outs", "home_runs"])
def test_other_pitching_primitives_remain_strictly_additive(field):
    schedule, box = _game()
    source = {"outs": "inningsPitched", "batters_faced": "battersFaced", "hits": "hits", "runs": "runs",
        "base_on_balls": "baseOnBalls", "strike_outs": "strikeOuts", "home_runs": "homeRuns"}[field]
    team_line = box["teams"]["away"]["teamStats"]["pitching"]
    team_line[source] = "0.2" if field == "outs" else team_line[source] + 1
    with pytest.raises(IncompleteMilbPayload, match=f"pitching {field}"):
        normalize_game(schedule, box, team_index=_team_index(), artifact={})


class FutureOfficialDateNetwork(Network):
    def request(self, method, url, *, headers, timeout_seconds):
        response = super().request(method, url, headers=headers, timeout_seconds=timeout_seconds)
        if "/schedule?" not in url:
            return response
        payload = json.loads(response.body)
        payload["dates"][0]["games"][0].update(gamePk=785378, officialDate="2025-07-12")
        body = json.dumps(payload).encode()
        return type(response)(response.status_code, {**response.headers, "content-length": str(len(body))}, body, response.url)


def test_future_official_date_is_excluded_before_boxscore_fetch_but_kept_in_coverage(tmp_path):
    network = FutureOfficialDateNetwork()
    manifest = run_milb_ingest(root=tmp_path, source_registry=REGISTRY, seasons=[2025], cutoff=DAY,
        sport_ids=[13], team_ids=[10, 20], start_date=DAY, end_date=DAY,
        organizations=_organizations(tmp_path), _client=_client(tmp_path, network))
    assert not any(url.endswith("/785378/boxscore") for url in network.urls)
    assert manifest["counts"]["game"] == 0
    incomplete_path = next(tmp_path / row["path"] for row in manifest["artifacts"] if row["path"].endswith("incomplete.json"))
    assert json.loads(incomplete_path.read_text()) == [{"game_pk": 785378, "kind": "schedule_outcome_exclusion",
        "official_date": "2025-07-12", "outcome_cutoff": "2025-07-10",
        "reason": "official game date is after outcome cutoff; outcome excluded before boxscore fetch"}]
    coverage_path = next(tmp_path / row["path"] for row in manifest["artifacts"] if row["path"].endswith("coverage.json"))
    observed = [row for row in json.loads(coverage_path.read_text()) if row["organization_id"] is not None]
    assert sum(row["expected_team_game_count"] for row in observed) == 2
    assert sum(row["observed_team_game_count"] for row in observed) == 0
    assert {row["state"] for row in observed} == {"partial"}
    assert manifest["request_scope"]["outcome_cutoff"] == "2025-07-10"
    assert manifest["request_scope"]["schedule_selection_basis"] == "source_schedule_bucket"


def test_later_retrospective_cutoff_can_include_rescheduled_game(tmp_path):
    network = FutureOfficialDateNetwork()
    manifest = run_milb_ingest(root=tmp_path, source_registry=REGISTRY, seasons=[2025], cutoff=date(2025, 12, 31),
        sport_ids=[13], team_ids=[10, 20], start_date=DAY, end_date=DAY,
        organizations=_organizations(tmp_path), _client=_client(tmp_path, network))
    assert manifest["counts"]["game"] == 1
    assert any(url.endswith("/785378/boxscore") for url in network.urls)
