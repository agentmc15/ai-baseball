from __future__ import annotations

import hashlib
import json
from datetime import date

import pyarrow.parquet as pq
import pytest

from baseball_core.identity import stable_internal_id
from milb_engine.ingest import run_milb_ingest
from tests.ingest.test_milb_population import DAY, Network, _client, _run


def _coverage(root, manifest):
    path = next(root / row["path"] for row in manifest["artifacts"]
                if row["path"].endswith("coverage.json"))
    return json.loads(path.read_text())


def test_failed_boxscore_remains_in_expected_schedule_denominator(tmp_path):
    manifest = _run(tmp_path, _client(tmp_path, Network(fail_box=True)))
    coverage = _coverage(tmp_path, manifest)
    assert sum(row["expected_team_game_count"] for row in coverage) == 2
    assert sum(row["observed_team_game_count"] for row in coverage) == 0
    assert all(row["scheduled_game_count"] == 1 and row["expected_team_game_count"] == 1
               and row["observed_team_game_count"] == 0 for row in coverage)
    assert manifest["completeness_status"] == "incomplete"
    assert all(row["season_outcome_complete"] is False for row in coverage)


def test_missing_roster_gates_completeness_without_losing_games(tmp_path):
    network = Network()
    request = network.request

    def fail_one_roster(method, url, **kwargs):
        if "/teams/10/roster?" in url:
            raise OSError("simulated unavailable roster")
        return request(method, url, **kwargs)

    network.request = fail_one_roster
    manifest = _run(tmp_path, _client(tmp_path, network))
    assert manifest["counts"]["game"] == 1
    assert manifest["completeness_status"] == "incomplete"
    coverage = _coverage(tmp_path, manifest)
    assert sum(row["roster_expected_team_count"] for row in coverage) == 2
    assert sum(row["roster_observed_team_count"] for row in coverage) == 1


def test_selected_team_keeps_opponent_and_identity_inputs_are_content_addressed(tmp_path):
    identity = tmp_path / "identity"
    identity.mkdir()
    affiliations = identity / "affiliations.json"
    organizations = identity / "organizations.json"
    affiliations.write_text("[]")
    organizations.write_text(json.dumps([
        {"organization_id": stable_internal_id("org", "mlb_statsapi", value)}
        for value in (1, 2)
    ]))
    manifest = run_milb_ingest(
        root=tmp_path, source_registry=__import__("pathlib").Path("config/sources.yaml"),
        seasons=[2025], cutoff=DAY, sport_ids=[13], team_ids=[10],
        start_date=DAY, end_date=DAY, _client=_client(tmp_path, Network()),
        affiliations=affiliations, organizations=organizations)
    team_path = next(tmp_path / row["path"] for row in manifest["artifacts"]
                     if row.get("table") == "team")
    assert {row["source_team_id"] for row in pq.read_table(team_path).to_pylist()} == {"10", "20"}
    inputs = manifest["request_scope"]["identity_inputs"]
    assert {row["kind"] for row in inputs} == {"accepted_affiliations", "accepted_organizations"}
    for row in inputs:
        path = __import__("pathlib").Path(row["path"])
        assert path.is_absolute()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == row["sha256"]


def test_future_season_relative_to_cutoff_is_rejected_before_fetch(tmp_path):
    with pytest.raises(ValueError, match="after the cutoff year"):
        run_milb_ingest(
            root=tmp_path, source_registry=__import__("pathlib").Path("config/sources.yaml"),
            seasons=[2025], cutoff=date(2024, 12, 31), sport_ids=[13],
            _client=_client(tmp_path, Network()))
