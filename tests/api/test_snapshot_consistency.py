import hashlib
import json
import os
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from baseball_app.api import create_app

ROOT=Path(__file__).parents[2]/"var/mlb-platform"
CURRENT_ID="data-pilot-2026-09-05-86a856ec09ee"

def _hardlink_copy(tmp_path:Path)->Path:
    target=tmp_path/"platform"
    shutil.copytree(ROOT,target,copy_function=os.link,symlinks=True)
    return target

def _private_write(path:Path,content:str):
    # Never truncate a hardlink to the immutable source tree.
    path.unlink(); path.write_text(content)

def _client(root:Path=ROOT): return TestClient(create_app(root))

def test_independent_requests_pin_same_verified_release_and_lineage():
    c=_client(); first=c.get("/api/v1/organizations").json(); sid=first["metadata"]["snapshot"]["id"]
    second=c.get("/api/v1/players",params={"snapshot_id":sid,"limit":1}).json()
    assert first["metadata"]["snapshot"]==second["metadata"]["snapshot"]
    assert first["metadata"]["source"]==second["metadata"]["source"]
    assert {x["kind"] for x in first["metadata"]["source"]}=={"identity_manifest","mlb_manifest","milb_manifest","historical_manifest","tracking_manifest"}
    assert all("probe" not in x["kind"] for x in first["metadata"]["source"])

def test_comparison_and_pagination_are_pinned_and_coherent():
    c=_client(); players=c.get("/api/v1/leaderboards",params={"metric":"plate_appearances","limit":4}).json()["data"]
    ids=[x["person_id"] for x in players]
    result=c.get("/api/v1/comparisons",params=[*(('person_id',x) for x in ids),('season','2025'),('limit','2'),('offset','1')]).json()
    assert result["pagination"]=={"limit":2,"offset":1,"total":4,"next_offset":3}
    assert [x["person_id"] for x in result["data"]]==ids[1:3]
    sid=result["metadata"]["snapshot"]["id"]
    for row in result["data"]:
        split=c.get("/api/v1/splits",params={"person_id":row["person_id"],"season":2025,"snapshot_id":sid}).json()["data"][0]
        assert row==split

def test_missing_as_of_and_unsafe_snapshot_do_not_fall_forward():
    c=_client()
    for params in ({"as_of":"2025-07-13"},{"snapshot_id":"../../etc"},{"snapshot_id":"not-present"}):
        response=c.get("/api/v1/organizations",params=params)
        assert response.status_code==404 and response.json()["detail"]["status"]=="snapshot_unavailable"
        assert response.json()["detail"]["requested"]
    assert c.get("/api/v1/organizations",params={"snapshot_id":CURRENT_ID,"as_of":"2026-09-05"}).status_code==422

def test_failed_and_quarantined_releases_are_never_queryable():
    c=_client()
    release_id="data-pilot-2026-09-05-5e0de5f7e3e5"
    response=c.get("/api/v1/organizations",params={"snapshot_id":release_id})
    assert response.status_code==404
    available=response.json()["detail"]["available"]
    rejected=next(x for x in available if x["snapshot_id"]==release_id)
    assert rejected["status"]=="rejected"

def test_historical_slice_is_separate_and_labeled():
    c=_client(); result=c.get("/api/v1/leaderboards",params={"metric":"home_runs","historical":True,"season":2019})
    assert result.status_code==200 and result.json()["metadata"]["slice"]=="historical_2019"
    assert c.get("/api/v1/leaderboards",params={"metric":"home_runs","historical":True,"season":2025}).status_code==422

@pytest.mark.parametrize("fault",["missing_pointer","corrupt_pointer","missing_release_manifest","corrupt_release_manifest","corrupt_source_manifest","corrupt_artifact","source_symlink_escape"])
def test_missing_corrupt_and_escaping_publication_state_is_unavailable(tmp_path,fault):
    root=_hardlink_copy(tmp_path); pointer=root/"publications/phase02/CURRENT.json"
    current=json.loads(pointer.read_text()); release=root/"publications/phase02"/current["manifest_path"]
    release_manifest=json.loads(release.read_text())
    source_ref=next(x for x in release_manifest["source_snapshot_manifests"] if x["kind"]=="identity_manifest")
    source_manifest=root/source_ref["path"]
    artifact=root/json.loads(source_manifest.read_text())["artifacts"][0]["path"]
    target={"missing_pointer":pointer,"corrupt_pointer":pointer,"missing_release_manifest":release,"corrupt_release_manifest":release,"corrupt_source_manifest":source_manifest,"corrupt_artifact":artifact,"source_symlink_escape":source_manifest}[fault]
    target.unlink()
    if fault in {"corrupt_pointer","corrupt_release_manifest","corrupt_source_manifest","corrupt_artifact"}: target.write_text("{corrupt")
    elif fault=="source_symlink_escape": target.symlink_to("/etc/passwd")
    response=_client(root).get("/api/v1/organizations")
    assert response.status_code==404 and response.json()["detail"]["status"]=="snapshot_unavailable"

def test_empty_release_directory_is_an_explicit_availability_state(tmp_path):
    root=tmp_path/"platform"; (root/"publications/phase02/releases").mkdir(parents=True)
    response=_client(root).get("/api/v1/organizations")
    assert response.status_code==404
    assert response.json()["detail"]=={"status":"snapshot_unavailable","requested":"current","available":[]}

def test_api_reads_do_not_modify_source_artifacts_or_open_network(monkeypatch):
    watched=[ROOT/"publications/phase02/CURRENT.json",ROOT/"identity/snapshots/identity-2026-a9c6071dc64e4fd8/people.json",ROOT/"mlb/snapshots/mlb-2025-2025-7f6669fb4b372a57/player_game_batting.parquet"]
    before={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in watched}
    def forbidden(*args,**kwargs): raise AssertionError("network access is forbidden in API reads")
    import socket
    monkeypatch.setattr(socket,"create_connection",forbidden)
    c=_client(); assert c.get("/api/v1/organizations").status_code==200
    assert c.get("/api/v1/leaderboards",params={"metric":"hits","season":2025}).status_code==200
    assert {p:hashlib.sha256(p.read_bytes()).hexdigest() for p in watched}==before
