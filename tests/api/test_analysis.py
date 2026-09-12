import json
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient

from baseball_app.api import create_app
from baseball_app.read_service import AnalysisReadService, QueryError

ROOT=Path(__file__).parents[2]/"var/mlb-platform"
MLB=ROOT/"mlb/snapshots/mlb-2025-2025-7f6669fb4b372a57"

@pytest.fixture(scope="module")
def client(): return TestClient(create_app(ROOT))

def test_real_phase02_default_contract_and_effective_affiliates(client):
    response=client.get("/api/v1/organizations",params={"season":2025,"effective_on":"2025-07-13","limit":7})
    assert response.status_code==200
    body=response.json(); assert set(body)=={"data","pagination","metadata"}
    assert body["metadata"]["snapshot"]["id"]=="data-pilot-2026-09-05-86a856ec09ee"
    pointer=json.loads((ROOT/"publications/phase02/CURRENT.json").read_text())
    audit=json.loads((ROOT/"publications/phase02"/pointer["manifest_path"]).parent.joinpath("audit.json").read_text())
    assert body["metadata"]["snapshot"]["published_at"]==pointer["published_at"]
    assert body["metadata"]["evidence_frozen_at"]==audit["evidence_frozen_at"]
    assert body["metadata"]["snapshot"]["published_at"]!=body["metadata"]["evidence_frozen_at"]
    assert body["metadata"]["temporal_semantics"].startswith("retrospective")
    assert body["metadata"]["read_only"] is True and body["pagination"]["limit"]==7
    texas=next(x for x in client.get("/api/v1/organizations",params={"limit":100}).json()["data"] if x["name"]=="Texas Rangers")
    affiliates=client.get(f"/api/v1/organizations/{texas['organization_id']}/affiliates",params={"season":2025,"effective_on":"2025-07-13"})
    assert affiliates.status_code==200 and affiliates.json()["data"]
    assert all(x["organization_id"]==texas["organization_id"] and x["team"] for x in affiliates.json()["data"])

def test_default_identity_date_comes_from_the_verified_audit_window():
    audit={"scope":{"target_season":2031,"mlb_window":["2031-04-02","2031-09-28"]}}
    assert AnalysisReadService._target_day(audit)=="2031-09-28"
    assert AnalysisReadService._target_day(audit,season=2031)=="2031-09-28"
    with pytest.raises(QueryError,match="unavailable"):
        AnalysisReadService._target_day({"scope":{"target_season":2031}})
    with pytest.raises(QueryError,match="ambiguous"):
        AnalysisReadService._target_day({"scope":{"target_season":2031,"mlb_window":["2030-09-28","2031-04-02"]}})

def test_player_drillthrough_filters_and_unknown_people_are_explicit(client):
    seager=client.get("/api/v1/players",params={"q":"Seager"}).json()["data"][0]
    timeline=client.get(f"/api/v1/players/{seager['person_id']}/timeline",params={"effective_on":"2025-07-13"})
    assert timeline.status_code==200 and timeline.json()["data"]
    roster=timeline.json()["data"][0]
    for params in ({"team_id":roster["team_id"]},{"organization_id":roster["organization_id"]},{"level":roster["level_id"]}):
        result=client.get("/api/v1/players",params={**params,"q":"Seager"})
        assert result.status_code==200 and seager["person_id"] in {x["person_id"] for x in result.json()["data"]}
    assert client.get("/api/v1/players/person-not-present/timeline").status_code==422

def test_mlb_count_and_rate_leaderboards_equal_manual_aggregation(client):
    board=client.get("/api/v1/leaderboards",params={"metric":"home_runs","season":2025,"limit":3}).json()
    assert [x["value"] for x in board["data"]]==sorted((x["value"] for x in board["data"]),reverse=True)
    leader=board["data"][0]
    expected=duckdb.connect(":memory:").execute("select sum(home_runs),sum(hits),sum(at_bats),count(distinct game_id) from read_parquet(?) where person_id=?",[str(MLB/"player_game_batting.parquet"),leader["person_id"]]).fetchone()
    assert (leader["home_runs"],leader["hits"],leader["at_bats"],leader["observed_game_count"])==expected
    assert leader["rates"]["avg"]==pytest.approx(expected[1]/expected[2])
    era=client.get("/api/v1/leaderboards",params={"metric":"era","discipline":"pitching","season":2025,"limit":100}).json()["data"]
    assert [x["value"] for x in era]==sorted(x["value"] for x in era)
    assert all(x["metric"]=="era" and x["rates"]["era"]==x["value"] for x in era)

def test_milb_disciplines_and_missing_level_coverage(client):
    for discipline,metric in (("batting","home_runs"),("pitching","strike_outs")):
        result=client.get("/api/v1/leaderboards",params={"metric":metric,"discipline":discipline,"season":2025,"level":"AA"})
        assert result.status_code==200 and result.json()["metadata"]["slice"]=="current_2025_milb"
        assert result.json()["data"] and all(x["metric"]==metric for x in result.json()["data"])
    missing=client.get("/api/v1/splits",params={"person_id":"person-b5e9a763-1ad2-5d78-b45b-92462239c2e7","season":2025,"level":"AA"})
    assert missing.status_code==200
    assert missing.json()["data"][0]["coverage"]["status"]!="complete"

def test_split_team_hand_and_discipline_filters_keep_consistent_schema(client):
    person,team=duckdb.connect(":memory:").execute("select person_id,team_id from read_parquet(?) group by 1,2 order by sum(plate_appearances) desc limit 1",[str(MLB/"player_game_batting.parquet")]).fetchone()
    common={"person_id":person,"team_id":team,"season":2025}
    total=client.get("/api/v1/splits",params=common).json()["data"][0]
    assert set(total)>={"person_id","kind","counts","rates","coverage","scope","unavailable_families","disclaimer"}
    for extra in ({"home_away":"home"},{"batter_hand":"R"},{"pitcher_hand":"L"}):
        row=client.get("/api/v1/splits",params={**common,**extra}).json()["data"][0]
        assert set(row)==set(total) and row["counts"].get("plate_appearances",0)<=total["counts"].get("plate_appearances",0)
    for discipline in ("pitching","running"):
        result=client.get("/api/v1/splits",params={"person_id":person,"team_id":team,"season":2025,"discipline":discipline})
        assert result.status_code==200 and set(result.json()["data"][0])==set(total)

def test_hand_split_does_not_leak_rows_from_a_different_team(client):
    con=duckdb.connect(":memory:")
    person,actual_team=con.execute("select person_id,team_id from read_parquet(?) group by 1,2 order by sum(plate_appearances) desc limit 1",[str(MLB/"player_game_batting.parquet")]).fetchone()
    other_team=con.execute("select team_id from read_parquet(?) where team_id<>? limit 1",[str(MLB/"player_game_batting.parquet"),actual_team]).fetchone()[0]
    result=client.get("/api/v1/splits",params={"person_id":person,"team_id":other_team,"season":2025,"batter_hand":"R","discipline":"batting"})
    assert result.status_code==200
    row=result.json()["data"][0]
    assert row["coverage"]["observed"]==0
    assert not any(row["counts"].values())

@pytest.mark.parametrize("params",[
    {"season":1900},{"effective_on":"2025-02-30"},{"effective_on":"2024-07-13"},
])
def test_identity_date_and_season_validation(client,params):
    assert client.get("/api/v1/organizations",params=params).status_code==422

@pytest.mark.parametrize("path,params",[
    ("/api/v1/leaderboards",{"metric":"home_runs;drop"}),
    ("/api/v1/leaderboards",{"metric":"home_runs","start_date":"2025-07-14","end_date":"2025-07-13"}),
    ("/api/v1/leaderboards",{"metric":"home_runs","team_id":"../../etc"}),
    ("/api/v1/splits",{"person_id":"ok","batter_hand":"X"}),
    ("/api/v1/splits",{"person_id":"ok","pitcher_hand":"S"}),
    ("/api/v1/comparisons",[("person_id","one")]),
])
def test_invalid_ids_dates_hands_and_comparison_cardinality(client,path,params):
    assert client.get(path,params=params).status_code==422
