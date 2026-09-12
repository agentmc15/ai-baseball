from __future__ import annotations
import hashlib, io, json, zipfile
from datetime import datetime, timezone
from pathlib import Path
import pytest
from mlb_engine.retrosheet import import_retrosheet_bulk, parse_retrosheet_archive
from baseball_core.storage import ImmutableRawStore
from baseball_app.cli import main
import pyarrow as pa
import pyarrow.parquet as pq

def _zip(*, unsafe=False, changed=False):
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED) as z:
        event=b'id,TEX202507100\ninfo,visteam,SEA\ninfo,hometeam,TEX\ninfo,date,2025/07/10\ninfo,number,0\ninfo,htbf,true\nstart,twoway001,"Doe, John",0,1,1\nstart,twoway001,"Doe, John",0,0,10\nplay,1,0,b1,00,,NP\nsub,p1,"Pitcher, Pat",0,1,1\nplay,1,0,b1,00,,SB2\nplay,1,0,b1,??,,S7#\ncom,"Not sure, quoted comma"\nplay,1,0,b2,00,,HR\n'
        if changed:event=event.replace(b"Not sure",b"Changed")
        z.writestr("../2025TEX.EVA" if unsafe else "2025TEX.EVA",event)
        z.writestr("TEAM2025",'TEX,A,Dallas,"Rangers, Baseball"\nSEA,A,Seattle,Mariners\n')
        z.writestr("2025TEX.ROS",'twoway001,Doe,John,B,R,TEX,P-DH\n')
    return out.getvalue()

def _manifest(path,payload):
    value={"provider":"Retrosheet","source_id":"retrosheet","source_product":"annual_events","provider_version":"2025-release","artifact_type":"historical_reconstruction","snapshot_at":"2026-09-05T00:00:00Z","issue_at":None,"issue_time_proof":None,"permitted_use":"local research with Retrosheet attribution","payload_sha256":hashlib.sha256(payload).hexdigest(),"metric_namespace":"retrosheet.event.v1","provider_definition":"Retrosheet event notation","reconstruction_flags":["source_may_reconstruct"],"row_grain":"event","primary_key":["event_id"],"required_columns":["event_id"]}
    path.write_text(json.dumps(value)); return path

def test_source_shaped_zip_persists_context_uncertainty_and_safe_counts(tmp_path):
    payload=_zip(); source=tmp_path/"2025eve.zip"; source.write_bytes(payload)
    result=import_retrosheet_bulk(root=tmp_path/"platform",source_registry=Path("config/sources.yaml"),input_path=source,manifest_path=_manifest(tmp_path/"m.json",payload))
    assert (result["event_count"],result["team_count"],result["roster_count"])==(4,2,1)
    folder=tmp_path/"platform"/"history"/"snapshots"/result["snapshot_id"]
    events=json.loads((folder/"events.json").read_text())
    assert [e["event_kind"] for e in events]==["no_play","runner_only","plate_appearance","plate_appearance"]
    assert {"uncertain_play_number_sign","uncertain_source_notation"} <= set(events[2]["reconstruction_flags"])
    assert json.loads((folder/"comments.json").read_text())[0]["fields"]==["Not sure, quoted comma"]
    assert json.loads((folder/"games.json").read_text())[0]["home_bats_first"] is True
    assert json.loads((folder/"game_counts.json").read_text())[0]["plate_appearances"]==2
    assert [r["record_type"] for r in json.loads((folder/"context_records.json").read_text())[:3]]==["start","start","sub"]

def test_invalid_archive_is_rejected_before_publication(tmp_path):
    payload=_zip(unsafe=True); source=tmp_path/"bad.zip"; source.write_bytes(payload)
    with pytest.raises(ValueError,match="unsafe ZIP member"):
        import_retrosheet_bulk(root=tmp_path/"platform",source_registry=Path("config/sources.yaml"),input_path=source,manifest_path=_manifest(tmp_path/"m.json",payload))
    assert not (tmp_path/"platform"/"imports").exists()

def test_archive_requires_event_team_and_roster_members():
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w") as z:z.writestr("TEAM2025","TEX,A,Dallas,Rangers\n")
    with pytest.raises(ValueError,match="no play events"):parse_retrosheet_archive(out.getvalue())

def _t07(root: Path) -> Path:
    folder=root/"mlb/snapshots/mlb-test"; folder.mkdir(parents=True)
    games=[{"source_id":"mlb_statsapi","source_game_id":"776","game_id":"game:776","official_date":"2025-07-10","home_team_id":"team:140","away_team_id":"team:136","doubleheader_number":1,"is_complete":True}]
    teams=[{"source_game_id":"776","game_id":"game:776","team_id":"team:140","side":"home","plate_appearances":2,"home_runs":1},{"source_game_id":"776","game_id":"game:776","team_id":"team:136","side":"away","plate_appearances":0,"home_runs":0}]
    artifacts=[]
    for name,rows in (("game",games),("team_game",teams)):
        path=folder/f"{name}.parquet"; pq.write_table(pa.Table.from_pylist(rows),path)
        artifacts.append({"table":name,"path":str(path.relative_to(root)),"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"row_count":len(rows)})
    raw=ImmutableRawStore(root).put(source_id="mlb_statsapi",payload=json.dumps({"dates":[{"games":[{"gamePk":776,"doubleHeader":"N"}]}]}).encode(),retrieved_at=datetime(2026,9,4,tzinfo=timezone.utc),source_revision="fixture",request_url="https://statsapi.mlb.com/api/v1/schedule",content_type="application/json")
    manifest={"source_id":"mlb_statsapi","completeness_status":"complete","artifacts":artifacts,"source_lineages":[{"kind":"schedule","metadata_path":raw.metadata_path}]}
    path=folder/"manifest.json"; path.write_text(json.dumps(manifest)); return path

def test_cli_reconciles_production_t07_snapshot_replays_and_changes_snapshot_for_new_input(tmp_path,capsys):
    root=tmp_path/"platform"; t07=_t07(root); payload=_zip(); source=tmp_path/"2025eve.zip"; source.write_bytes(payload)
    manifest=_manifest(tmp_path/"m.json",payload); crosswalk=tmp_path/"crosswalk.json"
    crosswalk.write_text(json.dumps([{"provider":"retrosheet","external_team_id":"TEX","canonical_team_id":"team:140","version":"v1","season":2025},{"provider":"retrosheet","external_team_id":"SEA","canonical_team_id":"team:136","version":"v1","season":2025}]))
    argv=["ingest","history","retrosheet","--input",str(source),"--manifest",str(manifest),"--root",str(root),"--canonical-snapshot",str(t07),"--team-crosswalk",str(crosswalk)]
    assert main(argv)==0; first=json.loads(capsys.readouterr().out)
    assert first["compared_metric_count"]==2 and first["matched_metric_count"]==2
    assert main(argv)==0; assert json.loads(capsys.readouterr().out)["snapshot_id"]==first["snapshot_id"]
    changed=_zip(changed=True)
    changed_source=tmp_path/"changed.zip"; changed_source.write_bytes(changed); changed_manifest=_manifest(tmp_path/"changed.json",changed)
    argv[argv.index(str(source))]=str(changed_source); argv[argv.index(str(manifest))]=str(changed_manifest)
    assert main(argv)==0; assert json.loads(capsys.readouterr().out)["snapshot_id"]!=first["snapshot_id"]

def test_retrosheet_hash_mismatch_prevents_publication(tmp_path):
    payload=_zip(); source=tmp_path/"events.zip"; source.write_bytes(payload+b"changed")
    with pytest.raises(Exception,match="hash does not match"):
        import_retrosheet_bulk(root=tmp_path/"platform",source_registry=Path("config/sources.yaml"),input_path=source,manifest_path=_manifest(tmp_path/"m.json",payload))
    assert not (tmp_path/"platform"/"imports").exists()
