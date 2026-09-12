from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from baseball_core.storage import ImmutableRawStore
from baseball_core.transport import HttpResponse, PolicyTransport, SourcePolicies, TransportError
from mlb_engine.game_ingest import run_mlb_ingest
from mlb_engine.statsapi_games import IncompleteGamePayload, StatsApiMlbClient

REGISTRY = Path("config/sources.yaml")
DAY = date(2025, 9, 19)

def _line(pa: int, ab: int, hits: int, bases: int):
    return {"plateAppearances": pa, "atBats": ab, "runs": 0, "hits": hits, "doubles": 0,
        "triples": 0, "homeRuns": 0, "rbi": 0, "baseOnBalls": 0, "strikeOuts": 0,
        "stolenBases": 0, "caughtStealing": 0, "sacFlies": 0, "sacBunts": 0, "totalBases": bases}

def _documents(schedule_total: int = 1):
    game = {"gamePk": 77, "season": "2025", "officialDate": DAY.isoformat(),
        "gameDate": "2025-09-19T23:00:00Z", "gameType": "R", "gameNumber": 1,
        "status": {"detailedState": "Final"},
        "teams": {"home": {"team": {"id": 140}}, "away": {"team": {"id": 146}}}}
    schedule = {"totalGames": schedule_total, "dates": [{"date": DAY.isoformat(),
        "totalGames": 1, "games": [game]}] if schedule_total else []}
    live = {"gameData": {"game": {"pk": 77, "type": "R"},
        "datetime": {"firstPitchTime": "2025-09-19T23:00:00Z", "endTime": "2025-09-20T02:00:00Z"},
        "status": {"detailedState": "Final", "abstractGameState": "Final"}},
        "liveData": {"plays": {"allPlays": [{"about": {"atBatIndex": 0, "inning": 1,
            "halfInning": "top", "endTime": "2025-09-19T23:01:00Z", "isComplete": True},
            "count": {"outs": 0}, "matchup": {"batter": {"id": 101}, "pitcher": {"id": 201},
            "batSide": {"code": "R"}, "pitchHand": {"code": "R"}}, "result": {"eventType": "single"}}]}}}
    zero, one = _line(0, 0, 0, 0), _line(1, 1, 1, 1)
    batter = {"person": {"id": 101}, "stats": {"batting": one}}
    home_batter = {"person": {"id": 301}, "stats": {"batting": zero}}
    pitcher = {"person": {"id": 201}, "stats": {"pitching": {"inningsPitched": "0.0",
        "battersFaced": 1, "hits": 1, "runs": 0, "earnedRuns": 0, "baseOnBalls": 0,
        "strikeOuts": 0, "homeRuns": 0}}}
    box = {"teams": {"away": {"teamStats": {"batting": one}, "players": {"ID101": batter}},
        "home": {"teamStats": {"batting": zero}, "players": {"ID201": pitcher, "ID301": home_batter}}}}
    return schedule, live, box

class Network:
    def __init__(self, *, schedule_total: int = 1, fail_boxes: bool = False, revision: str = "v1"):
        self.documents = _documents(schedule_total)
        self.fail_boxes, self.revision, self.urls = fail_boxes, revision, []

    def request(self, method, url, *, headers, timeout_seconds):
        self.urls.append(url)
        if "/schedule?" in url:
            body = self.documents[0]
        elif url.endswith("/feed/live"):
            body = self.documents[1]
        elif url.endswith("/boxscore"):
            if self.fail_boxes:
                raise OSError("simulated interrupted box score")
            body = self.documents[2]
        else:
            raise AssertionError(url)
        encoded = json.dumps(body).encode()
        return HttpResponse(200, {"content-type": "application/json", "etag": self.revision,
            "content-length": str(len(encoded))}, encoded, url)

def _client(root: Path, network: Network, *, offline=False, refresh=False, second=0):
    clock = lambda: datetime(2025, 9, 20, 4, 0, second, tzinfo=timezone.utc)
    transport = PolicyTransport(SourcePolicies.from_file(REGISTRY), ImmutableRawStore(root),
        network=network, offline=offline, now=clock, sleep=lambda value: None)
    return StatsApiMlbClient(transport, refresh=refresh)

def _run(root: Path, client: StatsApiMlbClient, **extra):
    return run_mlb_ingest(root=root, source_registry=REGISTRY, seasons=[2025], cutoff=DAY,
        team_ids=[140, 146], start_date=DAY, end_date=DAY, _client=client, **extra)

def test_transport_interruption_resumes_and_duplicate_club_queries_have_exact_lineage(tmp_path: Path):
    network = Network(fail_boxes=True)
    with pytest.raises(TransportError):
        _run(tmp_path, _client(tmp_path, network))
    state = json.loads((tmp_path / "ingest/mlb/state.json").read_text())
    assert len(state["schedules"]) == 2
    network.fail_boxes = False
    result = _run(tmp_path, _client(tmp_path, network))
    assert result["completeness_status"] == "complete", json.dumps(result, indent=2)
    assert result["scheduled_game_count"] == result["normalized_game_count"] == 1
    schedule_lineage = [row for row in result["source_lineages"] if row["kind"] == "schedule"]
    assert {row["request_scope"]["team_id"] for row in schedule_lineage} == {140, 146}
    assert len(schedule_lineage) == 2

def test_online_then_offline_replay_is_byte_identical_and_all_outputs_are_hashed(tmp_path: Path):
    online = _run(tmp_path, _client(tmp_path, Network()))
    offline = _run(tmp_path, _client(tmp_path, Network(), offline=True), offline=True)
    assert offline == online
    assert len(online["artifacts"]) == 7
    for artifact in online["artifacts"]:
        target = tmp_path / artifact["path"]
        assert target.exists() and __import__("hashlib").sha256(target.read_bytes()).hexdigest() == artifact["sha256"]
    assert all(row["path"].endswith(".parquet") for row in online["artifacts"][:5])

def test_same_url_new_revision_is_immutable_and_changes_snapshot_lineage(tmp_path: Path):
    first = _run(tmp_path, _client(tmp_path, Network(revision="v1"), refresh=True, second=1), refresh=True)
    second = _run(tmp_path, _client(tmp_path, Network(revision="v2"), refresh=True, second=2), refresh=True)
    assert first["snapshot_id"] != second["snapshot_id"]
    assert {row["source_revision"] for row in first["source_lineages"]} == {"v1"}
    assert {row["source_revision"] for row in second["source_lineages"]} == {"v2"}
    assert (tmp_path / "mlb/snapshots" / first["snapshot_id"] / "manifest.json").exists()

def test_scope_values_and_normalized_rows_participate_in_snapshot_identity(tmp_path: Path):
    both = _run(tmp_path, _client(tmp_path, Network()))
    one = run_mlb_ingest(root=tmp_path, source_registry=REGISTRY, seasons=[2025], cutoff=DAY,
        team_ids=[140], start_date=DAY, end_date=DAY, _client=_client(tmp_path, Network()))
    assert both["snapshot_id"] != one["snapshot_id"]
    assert both["request_scope"]["team_ids"] == [140, 146]
    assert one["request_scope"]["team_ids"] == [140]

    game_path = tmp_path / both["artifacts"][0]["path"]
    game_path.write_bytes(game_path.read_bytes()[:-8] + b"tampered")
    with pytest.raises(Exception):
        _run(tmp_path, _client(tmp_path, Network(), offline=True), offline=True)

def test_truncated_schedule_never_advances_watermark_and_empty_cohort_is_incomplete(tmp_path: Path):
    truncated = Network(schedule_total=1)
    truncated.documents = ({"totalGames": 2, "dates": truncated.documents[0]["dates"]}, *truncated.documents[1:])
    with pytest.raises(IncompleteGamePayload):
        _run(tmp_path, _client(tmp_path, truncated))
    assert not (tmp_path / "ingest/mlb/state.json").exists()
    result = _run(tmp_path, _client(tmp_path, Network(schedule_total=0), refresh=True), refresh=True)
    assert result["completeness_status"] == "incomplete"
    assert result["scheduled_game_count"] == result["normalized_game_count"] == 0

def test_selected_game_absence_preserves_scope_and_cannot_be_success(tmp_path: Path):
    result = _run(tmp_path, _client(tmp_path, Network()), game_pks=[999])
    assert result["request_scope"]["game_pks"] == [999]
    assert result["completeness_status"] == "incomplete"
    incomplete = json.loads((tmp_path / result["artifacts"][-1]["path"]).read_text())
    assert incomplete[0]["game_pk"] == 999

def test_partial_game_retains_observations_but_cannot_publish_complete(tmp_path: Path):
    network = Network()
    network.documents[1]["gameData"]["status"] = {
        "detailedState": "In Progress", "abstractGameState": "Live"
    }
    result = _run(tmp_path, _client(tmp_path, network))
    assert result["completeness_status"] == "incomplete"
    assert result["normalized_game_count"] == 1
    assert next(row for row in result["artifacts"] if row.get("table") == "plate_appearance")["row_count"] == 1
    incomplete = json.loads((tmp_path / next(row["path"] for row in result["artifacts"]
        if row["path"].endswith("incomplete_games.json"))).read_text())
    assert incomplete[0]["completion_statuses"] == ["partial"]
    assert incomplete[0]["observed_plate_appearances"] == 1
