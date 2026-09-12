import csv
import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from baseball_app.api import create_app

ROOT=Path(__file__).parents[2]/"var/mlb-platform"

@pytest.fixture(scope="module")
def client(): return TestClient(create_app(ROOT))

def _csv(response):
    lines=response.text.splitlines(); assert lines[0].startswith("# metadata=")
    metadata=json.loads(lines[0].removeprefix("# metadata="))
    return metadata,list(csv.DictReader(io.StringIO("\n".join(lines[1:]))))

@pytest.mark.parametrize("resource,path,params",[
    ("organizations","/api/v1/organizations",{"season":2025,"effective_on":"2025-07-13","limit":2,"offset":1}),
    ("players","/api/v1/players",{"q":"Seager","limit":1}),
    ("leaderboards","/api/v1/leaderboards",{"metric":"walk_rate","discipline":"batting","season":2025,"team_id":"team-fefd05d9-d2c5-592e-a0a0-9fdf7399d58f","limit":2}),
    ("parks","/api/v1/parks",{"limit":2}),
    ("data-health","/api/v1/data-health",{"limit":2,"offset":1}),
])
def test_json_exports_equal_same_filtered_page_and_metadata(client,resource,path,params):
    endpoint=client.get(path,params=params); exported=client.get(f"/api/v1/exports/{resource}",params={**params,"format":"json"})
    assert endpoint.status_code==exported.status_code==200
    assert endpoint.json()==exported.json()
    assert exported.headers["content-type"].startswith("application/json")

def test_split_and_comparison_exports_forward_every_filter_and_pagination(client):
    board=client.get("/api/v1/leaderboards",params={"metric":"plate_appearances","limit":3}).json()["data"]
    ids=[x["person_id"] for x in board]
    split_params={"person_id":ids[0],"season":2025,"home_away":"home","batter_hand":"R","discipline":"batting","limit":1}
    assert client.get("/api/v1/splits",params=split_params).json()==client.get("/api/v1/exports/splits",params={**split_params,"format":"json"}).json()
    comparison_params=[*(('person_id',x) for x in ids),('season','2025'),('pitcher_hand','L'),('limit','1'),('offset','1')]
    endpoint=client.get("/api/v1/comparisons",params=comparison_params)
    exported=client.get("/api/v1/exports/comparisons",params=[*comparison_params,('format','json')])
    assert endpoint.status_code==exported.status_code==200 and endpoint.json()==exported.json()
    assert exported.json()["pagination"]["limit"]==1 and exported.json()["pagination"]["offset"]==1

def test_csv_export_contains_snapshot_lineage_units_coverage_and_exact_rows(client):
    params={"metric":"home_runs","season":2025,"level":"AA","discipline":"batting","limit":2,"offset":1}
    expected=client.get("/api/v1/leaderboards",params=params).json()
    response=client.get("/api/v1/exports/leaderboards",params={**params,"format":"csv"})
    assert response.status_code==200 and response.headers["content-type"].startswith("text/csv")
    header,rows=_csv(response)
    assert header=={"metadata":expected["metadata"],"pagination":expected["pagination"]}
    assert [x["person_id"] for x in rows]==[x["person_id"] for x in expected["data"]]
    assert [float(x["value"]) for x in rows]==[x["value"] for x in expected["data"]]
    assert all(json.loads(x["rates"]) for x in rows)

@pytest.mark.parametrize("resource,params",[
    ("leaderboards",{}),("splits",{}),("splits",[("person_id","one"),("person_id","two")]),
    ("comparisons",[("person_id","one")]),("leaderboards",{"metric":"hits","format":"xml"}),
])
def test_export_rejects_missing_or_invalid_filters(client,resource,params):
    assert client.get(f"/api/v1/exports/{resource}",params=params).status_code==422
