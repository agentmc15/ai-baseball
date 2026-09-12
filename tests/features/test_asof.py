from datetime import datetime, timezone
from dataclasses import asdict
from pathlib import Path
import hashlib
import json
import shutil

import pytest
import pyarrow as pa
import pyarrow.parquet as pq

from baseball_forecast.features import FeatureObservation, build_asof_features
from baseball_forecast.chronology import resolve_milb_feature_chronology
from baseball_forecast.datasets import load_dataset_contract, materialize_dataset
from baseball_forecast.snapshot_inputs import load_player_game_observations
from baseball_forecast.pipeline import CohortExample, build_training_datasets
from baseball_forecast.evaluation import canonical_json
from baseball_core.storage import ImmutableRawStore

UTC = timezone.utc
ROOT = Path(__file__).resolve().parents[2]
def dt(y,m,d): return datetime(y,m,d,tzinfo=UTC)
def end(y,m,d): return datetime(y,m,d,23,59,59,tzinfo=UTC)
SHA="a"*64

def obs(identifier, when, value, *, available=None, game_type="R"):
    return FeatureObservation(observation_id=identifier,person_id="p",event_at=when,
        available_at=available,retrieved_at=dt(2026,9,5),source_snapshot_sha256=SHA,
        source_vintage="retrospective_archived_retrieval",values={"plate_appearances":value},game_type=game_type)

def test_future_append_and_postseason_do_not_change_prior_features():
    cutoff=dt(2024,12,31); base=[obs("a",dt(2024,6,1),3)]
    expected=build_asof_features(base,cutoff=cutoff)
    assert build_asof_features(base+[obs("future",dt(2025,1,1),99),obs("post",dt(2024,10,1),99,game_type="F")],cutoff=cutoff)==expected

def test_late_available_input_is_excluded_and_poison_rejects():
    cutoff=dt(2024,12,31)
    assert not build_asof_features([obs("late",dt(2024,6,1),3,available=dt(2025,1,1))],cutoff=cutoff)
    bad=FeatureObservation(observation_id="x",person_id="p",event_at=dt(2024,1,1),retrieved_at=dt(2026,1,1),source_snapshot_sha256=SHA,source_vintage="retrospective",values={"future_result":1})
    with pytest.raises(ValueError,match="prohibited"):
        build_asof_features([bad],cutoff=cutoff,prohibited_columns={"future_result"})

def test_unknown_primitive_is_not_zero_filled_or_order_dependent():
    cutoff=dt(2024,12,31)
    unknown=FeatureObservation(observation_id="u",person_id="p",event_at=dt(2024,5,1),retrieved_at=dt(2026,1,1),source_snapshot_sha256=SHA,source_vintage="retrospective",values={"plate_appearances":None})
    known=obs("k",dt(2024,6,1),2)
    first=build_asof_features([unknown,known],cutoff=cutoff)[0]
    second=build_asof_features([known,unknown],cutoff=cutoff)[0]
    assert first==second and first.features["plate_appearances"]==2


def test_identical_observation_across_snapshots_is_counted_once_and_conflict_rejects():
    base=obs("same",dt(2024,6,1),3)
    replay=base.model_copy(update={"source_snapshot_sha256":"b"*64,"retrieved_at":dt(2026,9,6)})
    row=build_asof_features([base,replay],cutoff=dt(2024,12,31))[0]
    assert row.features["plate_appearances"]==3
    assert row.source_snapshot_sha256s==(SHA,"b"*64)
    with pytest.raises(ValueError,match="conflicting canonical"):
        build_asof_features([base,replay.model_copy(update={"values":{"plate_appearances":4}})],cutoff=dt(2024,12,31))

def test_feature_manifest_is_separate_from_observed_targets(tmp_path):
    rows=build_asof_features([obs("a",dt(2024,6,1),3)],cutoff=dt(2024,12,31))
    manifest=materialize_dataset(tmp_path,kind="features",dataset_id="f",rows=rows,
        preregistration_sha256="b"*64,source_snapshot_sha256s=[SHA],cutoff=dt(2024,12,31).isoformat())
    assert manifest["contains_observed_targets"] is False
    assert "label" not in (tmp_path/manifest["manifest_path"]).read_text()

def test_first_real_snapshot_loads_as_retrospective_canonical_input():
    snapshot=ROOT / "var/mlb-platform/mlb/snapshots/mlb-2010-2010-6d5263454a351955"
    if not snapshot.exists(): pytest.skip("real acquisition artifact not present")
    rows=load_player_game_observations(snapshot,kind="batting")
    assert len(rows)==270 and sum(int(row.values["plate_appearances"]) for row in rows)==830
    assert {row.source_vintage for row in rows}=={"retrospective_archived_retrieval"}


def test_verified_empty_offseason_snapshots_load_as_empty_observations():
    for snapshot_id in ("mlb-2025-2025-43ff37f893590197", "mlb-2025-2025-f999ecf4b6fb846b"):
        snapshot=ROOT/"var/mlb-platform/mlb/snapshots"/snapshot_id
        if not snapshot.exists():
            pytest.skip("verified empty offseason snapshots are not present")
        assert load_player_game_observations(snapshot,kind="batting")==()
        assert load_player_game_observations(snapshot,kind="pitching")==()

def test_public_pipeline_rejects_bounded_snapshot_as_annual_population_proof(tmp_path):
    snapshot=ROOT / "var/mlb-platform/mlb/snapshots/mlb-2010-2010-6d5263454a351955"
    if not snapshot.exists(): pytest.skip("real acquisition artifact not present")
    observations=load_player_game_observations(snapshot,kind="batting")
    identity=ROOT/"var/mlb-platform/identity/snapshots/identity-2010-262f0f61e1d33922/manifest.json"
    if not identity.exists(): pytest.skip("real season identity artifact not present")
    player_row=pq.read_table(snapshot/"player_game_batting.parquet").to_pylist()[0]
    affiliations=json.loads((identity.parent/"affiliations.json").read_text())
    organization=next(row["organization_id"] for row in affiliations if row["team_id"]==player_row["team_id"])
    person=observations[0].person_id
    examples=(
      CohortExample(row_id="train",person_id=person,organization_id=organization,partition="train",
        feature_cutoff=end(2009,12,31),target_start=dt(2010,1,1),target_end=end(2010,12,31),target_stat_kind="batting",
        prior_history_observed=True,workload_follow_up_complete=True,follow_up_complete_through=dt(2010,12,31),
        veteran_mlb_debut=True),
      CohortExample(row_id="eval",person_id=person,organization_id=organization,partition="evaluation",
        feature_cutoff=end(2019,12,31),target_start=dt(2020,1,1),target_end=end(2020,12,31),target_stat_kind="batting",
        prior_history_observed=True,workload_follow_up_complete=True,follow_up_complete_through=dt(2020,12,31),
        veteran_mlb_debut=True))
    with pytest.raises(ValueError,match="complete target window"):
        build_training_datasets(root=tmp_path,
          preregistration_path=ROOT/"config/evaluation/forecast_preregistration.v1.json",
          spec_id="annual-count-returning-preseason-2025-v1",
          fold_id="annual-count-returning-preseason-2025-v1-development",snapshots=(snapshot,),
          observations=None,outcomes=None,examples=examples,prohibited_columns=(),identity_manifests=(identity,))
    assert not (tmp_path/"training").exists()


def _verified_wide_snapshot(tmp_path: Path) -> tuple[Path,str]:
    snapshot=tmp_path/"source/mlb/snapshots/wide"; snapshot.mkdir(parents=True)
    identity=tmp_path/"source/identity/snapshots/id"; identity.mkdir(parents=True)
    affiliations=identity/"affiliations.json"
    affiliations.write_text(json.dumps([{"team_id":"10","organization_id":"10",
        "valid_from":"2000-01-01","valid_through":"2025-12-31","level_id":"MLB"}],sort_keys=True))
    identity_manifest=identity/"manifest.json"
    identity_manifest.write_text(json.dumps({"provenance":"real","artifacts":[{
        "path":str(affiliations.resolve()),"sha256":hashlib.sha256(affiliations.read_bytes()).hexdigest(),
        "row_count":1}]},sort_keys=True))
    games=[{"game_id":"g","official_date":"2009-06-01","game_type":"R"}]
    batting=[{"game_id":"g","person_id":"p","team_id":"10","stint":1,"plate_appearances":4,
        "at_bats":3,"hits":1,"base_on_balls":1,"strike_outs":1,"total_bases":1}]
    pitching=[{"game_id":"g","person_id":"p","team_id":"10","stint":1,"outs":3,
        "batters_faced":4,"hits":1,"base_on_balls":0,"strike_outs":1,"home_runs":0}]
    for name,rows in (("game",games),("player_game_batting",batting),("player_game_pitching",pitching)):
        pq.write_table(pa.Table.from_pylist(rows),snapshot/f"{name}.parquet")
    artifacts=[{"path":str(path.resolve()),"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"row_count":pq.read_table(path).num_rows}
               for path in (snapshot/"game.parquet",snapshot/"player_game_batting.parquet",snapshot/"player_game_pitching.parquet")]
    manifest={"provenance":"real","source_vintage":"retrospective_archived_retrieval",
        "incomplete_game_count":0,"mismatch_count":0,"artifacts":artifacts,
        "schedule_windows":[{"start_date":"2009-01-01","end_date":"2020-12-31"}],
        "source_lineages":[{"retrieved_at":"2026-09-05T00:00:00Z"}],
        "identity_inputs":[{"manifest_path":str(identity_manifest.resolve()),
            "sha256":hashlib.sha256(identity_manifest.read_bytes()).hexdigest()}]}
    (snapshot/"manifest.json").write_text(json.dumps(manifest,sort_keys=True))
    return snapshot,hashlib.sha256((snapshot/"manifest.json").read_bytes()).hexdigest()


def _annual_examples(*, evaluation_year: int = 2020) -> tuple[CohortExample, ...]:
    return (
      CohortExample(row_id="train",person_id="p",organization_id="10",partition="train",
        feature_cutoff=end(2009,12,31),target_start=dt(2010,1,1),target_end=end(2010,12,31),
        target_stat_kind="batting",veteran_mlb_debut=True),
      CohortExample(row_id="eval",person_id="p",organization_id="10",partition="evaluation",
        feature_cutoff=end(evaluation_year-1,12,31),target_start=dt(evaluation_year,1,1),
        target_end=end(evaluation_year,12,31),target_stat_kind="batting",veteran_mlb_debut=True))


def _bind_ordinary_milb_chronology(
    snapshot: Path,
    *,
    resume_at: str | None = None,
    retrieved_at: datetime | None = None,
    game_id: str | None = None,
    game_date: str = "2009-06-01",
) -> None:
    """Make the copied unit fixture a source-backed MiLB game lifecycle."""
    game_path=snapshot/"game.parquet"
    games=pq.read_table(game_path).to_pylist()
    games[0].update(source_id="mlb_statsapi",source_game_id="1",season=2009,
        completion_status="terminal_final",source_status="Final",is_complete=True,
        is_partial=False,is_no_play=False,away_team_id="10",home_team_id="10",
        official_date=game_date)
    if game_id is not None:
        games[0]["game_id"]=game_id
        for kind in ("batting", "pitching"):
            player_path=snapshot/f"player_game_{kind}.parquet"
            player_rows=pq.read_table(player_path).to_pylist()
            for player_row in player_rows:
                player_row["game_id"]=game_id
            pq.write_table(pa.Table.from_pylist(player_rows),player_path)
    pq.write_table(pa.Table.from_pylist(games),game_path)
    team_path=snapshot/"team.parquet"
    pq.write_table(pa.Table.from_pylist([{"team_id":"10","source_team_id":"10",
        "canonical_level":"AAA","organization_id":"10"}]),team_path)
    game_schedule={"gamePk":1,"season":"2009",
        "gameDate":f"{game_date}T12:00:00Z","officialDate":game_date,"gameType":"R",
        "status":{"abstractGameState":"Final","detailedState":"Final"},
        "teams":{"away":{"team":{"id":10}},"home":{"team":{"id":10}}}}
    if resume_at is not None:
        game_schedule["resumeDate"]=resume_at
    schedule={"dates":[{"date":game_date,"games":[game_schedule]}]}
    store=ImmutableRawStore(snapshot.parents[2])
    payload=json.dumps(schedule,sort_keys=True).encode()
    artifact=store.put(source_id="mlb_statsapi",payload=payload,
        retrieved_at=retrieved_at or dt(2009,7,1),
        source_revision=f"sha256:{hashlib.sha256(payload).hexdigest()}",
        request_url="https://statsapi.mlb.com/api/v1/schedule?sportId=11&startDate=2009-01-01&endDate=2020-12-31&gameType=R%2CF%2CD%2CL%2CW",
        content_type="application/json")
    manifest_path=snapshot/"manifest.json"; manifest=json.loads(manifest_path.read_text())
    for item in manifest["artifacts"]:
        copied=snapshot/Path(item["path"]).name
        item.update(path=str(copied.resolve()),sha256=hashlib.sha256(copied.read_bytes()).hexdigest(),
                    row_count=pq.read_table(copied).num_rows)
    manifest["artifacts"].append({"path":str(team_path.resolve()),
        "sha256":hashlib.sha256(team_path.read_bytes()).hexdigest(),"row_count":1})
    manifest["source_lineages"]=[{**asdict(artifact),"kind":"schedule",
        "request_scope":{"kind":"schedule","sport_id":11,"start_date":"2009-01-01",
                         "end_date":"2020-12-31"}}]
    manifest_path.write_text(json.dumps(manifest,sort_keys=True))


def _build_wide_contract(tmp_path: Path, *, spec_id: str = "annual-count-returning-preseason-2025-v1"):
    snapshot,_=_verified_wide_snapshot(tmp_path)
    return snapshot,build_training_datasets(root=tmp_path,
      preregistration_path=ROOT/"config/evaluation/forecast_preregistration.v1.json",
      spec_id=spec_id,fold_id=f"{spec_id}-development",snapshots=(snapshot,),
      examples=_annual_examples(),prohibited_columns=())


def test_public_pipeline_persists_and_revalidates_t17_contract(tmp_path):
    snapshot,snapshot_sha=_verified_wide_snapshot(tmp_path)
    examples=(
      CohortExample(row_id="train",person_id="p",organization_id="10",partition="train",
        feature_cutoff=end(2009,12,31),target_start=dt(2010,1,1),target_end=end(2010,12,31),
        target_stat_kind="batting",veteran_mlb_debut=True),
      CohortExample(row_id="eval",person_id="p",organization_id="10",partition="evaluation",
        feature_cutoff=end(2019,12,31),target_start=dt(2020,1,1),target_end=end(2020,12,31),
        target_stat_kind="batting",veteran_mlb_debut=True))
    result=build_training_datasets(root=tmp_path,
      preregistration_path=ROOT/"config/evaluation/forecast_preregistration.v1.json",
      spec_id="annual-count-returning-preseason-2025-v1",
      fold_id="annual-count-returning-preseason-2025-v1-development",snapshots=(snapshot,),
      observations=None,outcomes=None,examples=examples,prohibited_columns=())
    loaded=load_dataset_contract(tmp_path,result.contract_manifest["manifest_path"],
        preregistration_path=ROOT/"config/evaluation/forecast_preregistration.v1.json")
    assert [row.row_id for row in loaded["train_rows"]]==["train"]
    assert [row.row_id for row in loaded["evaluation_rows"]]==["eval"]
    assert loaded["preprocessor"].fitted_row_ids==("train",)
    assert result.contract_manifest["train_rows_sha256"]==hashlib.sha256(canonical_json(
        [row.model_dump(mode="json") for row in loaded["train_rows"]])).hexdigest()
    assert result.contract_manifest["evaluation_rows_sha256"]==hashlib.sha256(canonical_json(
        [row.model_dump(mode="json") for row in loaded["evaluation_rows"]])).hexdigest()
    assert result.contract_manifest["training_follow_up_sha256"]==hashlib.sha256(canonical_json(
        [row.model_dump(mode="json") for row in loaded["training_follow_up"]])).hexdigest()
    population=tmp_path/result.contract_manifest["population_evidence_path"]
    population.write_bytes(population.read_bytes()+b" ")
    with pytest.raises(ValueError,match="input hash differs"):
        load_dataset_contract(tmp_path,result.contract_manifest["manifest_path"],
            preregistration_path=ROOT/"config/evaluation/forecast_preregistration.v1.json")


def test_milb_only_source_cannot_prove_mlb_coverage_or_debut(tmp_path):
    snapshot,_=_verified_wide_snapshot(tmp_path)
    milb=tmp_path/"source/milb/snapshots/wide"; milb.parent.mkdir(parents=True)
    snapshot.rename(milb)
    manifest_path=milb/"manifest.json"; manifest=json.loads(manifest_path.read_text())
    for artifact in manifest["artifacts"]:
        artifact["path"]=str((milb/Path(artifact["path"]).name).resolve())
    manifest_path.write_text(json.dumps(manifest,sort_keys=True))
    with pytest.raises(ValueError,match="MLB snapshots.*complete target window"):
        build_training_datasets(root=tmp_path,
          preregistration_path=ROOT/"config/evaluation/forecast_preregistration.v1.json",
          spec_id="annual-count-returning-preseason-2025-v1",
          fold_id="annual-count-returning-preseason-2025-v1-development",snapshots=(milb,),
          examples=_annual_examples(),prohibited_columns=())


def test_cohort_organization_comes_from_bound_dated_identity_not_team_id(tmp_path):
    snapshot,_=_verified_wide_snapshot(tmp_path)
    source_manifest_path=snapshot/"manifest.json"; source=json.loads(source_manifest_path.read_text())
    identity_manifest_path=Path(source["identity_inputs"][0]["manifest_path"])
    identity_manifest=json.loads(identity_manifest_path.read_text())
    affiliations_path=Path(identity_manifest["artifacts"][0]["path"])
    affiliations=json.loads(affiliations_path.read_text()); affiliations[0]["organization_id"]="org-10"
    affiliations_path.write_text(json.dumps(affiliations,sort_keys=True))
    identity_manifest["artifacts"][0]["sha256"]=hashlib.sha256(affiliations_path.read_bytes()).hexdigest()
    identity_manifest_path.write_text(json.dumps(identity_manifest,sort_keys=True))
    source["identity_inputs"][0]["sha256"]=hashlib.sha256(identity_manifest_path.read_bytes()).hexdigest()
    source_manifest_path.write_text(json.dumps(source,sort_keys=True))
    canonical=tuple(row.model_copy(update={"organization_id":"org-10"}) for row in _annual_examples())
    build_training_datasets(root=tmp_path,
        preregistration_path=ROOT/"config/evaluation/forecast_preregistration.v1.json",
        spec_id="annual-count-returning-preseason-2025-v1",
        fold_id="annual-count-returning-preseason-2025-v1-development",snapshots=(snapshot,),
        examples=canonical,prohibited_columns=())
    other=tmp_path/"wrong"
    with pytest.raises(ValueError,match="canonical organization evidence"):
        build_training_datasets(root=other,
            preregistration_path=ROOT/"config/evaluation/forecast_preregistration.v1.json",
            spec_id="annual-count-returning-preseason-2025-v1",
            fold_id="annual-count-returning-preseason-2025-v1-development",snapshots=(snapshot,),
            examples=_annual_examples(),prohibited_columns=())


def test_milb_game_never_implies_a_prior_mlb_debut(tmp_path):
    mlb,_=_verified_wide_snapshot(tmp_path)
    milb=tmp_path/"source/milb/snapshots/wide"; shutil.copytree(mlb,milb)
    milb_manifest_path=milb/"manifest.json"; milb_manifest=json.loads(milb_manifest_path.read_text())
    for artifact in milb_manifest["artifacts"]:
        copied=milb/Path(artifact["path"]).name
        artifact.update(path=str(copied.resolve()),sha256=hashlib.sha256(copied.read_bytes()).hexdigest())
    milb_manifest_path.write_text(json.dumps(milb_manifest,sort_keys=True))
    _bind_ordinary_milb_chronology(milb)
    mlb_manifest_path=mlb/"manifest.json"; mlb_manifest=json.loads(mlb_manifest_path.read_text())
    for name in ("player_game_batting.parquet","player_game_pitching.parquet"):
        path=mlb/name; rows=pq.read_table(path).to_pylist()
        for row in rows: row["person_id"]="other"
        pq.write_table(pa.Table.from_pylist(rows),path)
        artifact=next(row for row in mlb_manifest["artifacts"] if Path(row["path"]).name==name)
        artifact.update(sha256=hashlib.sha256(path.read_bytes()).hexdigest(),row_count=len(rows))
    mlb_manifest_path.write_text(json.dumps(mlb_manifest,sort_keys=True))
    result=build_training_datasets(root=tmp_path,
        preregistration_path=ROOT/"config/evaluation/forecast_preregistration.v1.json",
        spec_id="annual-count-returning-preseason-2025-v1",
        fold_id="annual-count-returning-preseason-2025-v1-development",snapshots=(mlb,milb),
        examples=tuple(row.model_copy(update={"veteran_mlb_debut":None})
                       for row in _annual_examples()),prohibited_columns=())
    assert {row.population_path for row in result.label_rows}=={"debut_status_unknown"}
    assert all(row.arrived is None for row in result.label_rows)
    assert result.contract_manifest["schema_version"]=="1.1.0"
    assert result.contract_manifest["chronology_binding"]["schedule_payload_sha256s"]
    loaded=load_dataset_contract(tmp_path,result.contract_manifest["manifest_path"],
        preregistration_path=ROOT/"config/evaluation/forecast_preregistration.v1.json")
    assert loaded["features"]==result.feature_rows
    contract_path=tmp_path/result.contract_manifest["manifest_path"]
    contract=json.loads(contract_path.read_text())
    legacy={**contract,"schema_version":"1.0.0"}
    legacy.pop("chronology_binding")
    legacy_path=tmp_path/"ordinary-milb-v4-contract.json"
    legacy_path.write_text(json.dumps(legacy,sort_keys=True))
    legacy_loaded=load_dataset_contract(tmp_path,legacy_path.relative_to(tmp_path),
        preregistration_path=ROOT/"config/evaluation/forecast_preregistration.v1.json")
    assert legacy_loaded["features"]==result.feature_rows
    contract["chronology_binding"]["result_sha256"]="f"*64
    contract_path.write_text(json.dumps(contract,sort_keys=True))
    with pytest.raises(ValueError,match="chronology differs"):
        load_dataset_contract(tmp_path,result.contract_manifest["manifest_path"],
            preregistration_path=ROOT/"config/evaluation/forecast_preregistration.v1.json")


def test_public_build_cannot_bypass_unresolved_milb_completion(tmp_path):
    mlb,_=_verified_wide_snapshot(tmp_path)
    milb=tmp_path/"source/milb/snapshots/wide"; shutil.copytree(mlb,milb)
    milb_manifest_path=milb/"manifest.json"; manifest=json.loads(milb_manifest_path.read_text())
    for artifact in manifest["artifacts"]:
        copied=milb/Path(artifact["path"]).name
        artifact.update(path=str(copied.resolve()),sha256=hashlib.sha256(copied.read_bytes()).hexdigest())
    milb_manifest_path.write_text(json.dumps(manifest,sort_keys=True))
    _bind_ordinary_milb_chronology(milb, resume_at="2009-06-02T12:00:00Z",
        retrieved_at=dt(2026,9,5))
    with pytest.raises(ValueError,match="unresolved completion timing"):
        build_training_datasets(root=tmp_path,
            preregistration_path=ROOT/"config/evaluation/forecast_preregistration.v1.json",
            spec_id="annual-count-returning-preseason-2025-v1",
            fold_id="annual-count-returning-preseason-2025-v1-development",
            snapshots=(mlb,milb),examples=_annual_examples(),prohibited_columns=())
    assert not (tmp_path/"training").exists()


def test_schedule_identity_must_match_canonical_milb_game(tmp_path):
    snapshot,_=_verified_wide_snapshot(tmp_path)
    milb=tmp_path/"source/milb/snapshots/wide"; milb.parent.mkdir(parents=True)
    snapshot.rename(milb)
    manifest_path=milb/"manifest.json"; manifest=json.loads(manifest_path.read_text())
    for artifact in manifest["artifacts"]:
        copied=milb/Path(artifact["path"]).name
        artifact["path"]=str(copied.resolve())
    manifest_path.write_text(json.dumps(manifest,sort_keys=True))
    _bind_ordinary_milb_chronology(milb)
    game_path=milb/"game.parquet"; games=pq.read_table(game_path).to_pylist()
    games[0]["away_team_id"]="conflicting-team"
    pq.write_table(pa.Table.from_pylist(games),game_path)
    with pytest.raises(ValueError,match="schedule team identity conflicts"):
        resolve_milb_feature_chronology((milb,))


def test_same_day_authenticated_final_is_included_after_interval_upper_bound(tmp_path):
    mlb,_=_verified_wide_snapshot(tmp_path)
    milb=tmp_path/"source/milb/snapshots/wide"; shutil.copytree(mlb,milb)
    manifest_path=milb/"manifest.json"; manifest=json.loads(manifest_path.read_text())
    for artifact in manifest["artifacts"]:
        artifact["path"]=str((milb/Path(artifact["path"]).name).resolve())
    manifest_path.write_text(json.dumps(manifest,sort_keys=True))
    authenticated_final=datetime(2009,12,31,15,0,tzinfo=UTC)
    _bind_ordinary_milb_chronology(milb,retrieved_at=authenticated_final,
        game_id="milb-g",game_date="2009-12-31")
    chronology=resolve_milb_feature_chronology((milb,))
    boundary=chronology.for_game("milb-g")
    assert boundary.lower_bound == datetime(2009,12,31,12,0,tzinfo=UTC)
    assert boundary.upper_bound == authenticated_final
    assert boundary.eligibility_at == authenticated_final
    result=build_training_datasets(root=tmp_path,
        preregistration_path=ROOT/"config/evaluation/forecast_preregistration.v1.json",
        spec_id="annual-count-returning-preseason-2025-v1",
        fold_id="annual-count-returning-preseason-2025-v1-development",
        snapshots=(mlb,milb),examples=_annual_examples(),prohibited_columns=())
    train=next(row for row in result.feature_rows if row.row_id == "train")
    assert train.features["batting_plate_appearances"] == 8
    loaded=load_dataset_contract(tmp_path,result.contract_manifest["manifest_path"],
        preregistration_path=ROOT/"config/evaluation/forecast_preregistration.v1.json")
    assert loaded["features"] == result.feature_rows


def test_legacy_v4_reload_rejects_rehashed_pre_resume_milb_counts(tmp_path):
    mlb,_=_verified_wide_snapshot(tmp_path)
    milb=tmp_path/"source/milb/snapshots/wide"; shutil.copytree(mlb,milb)
    milb_manifest_path=milb/"manifest.json"; manifest=json.loads(milb_manifest_path.read_text())
    for artifact in manifest["artifacts"]:
        copied=milb/Path(artifact["path"]).name
        artifact.update(path=str(copied.resolve()),sha256=hashlib.sha256(copied.read_bytes()).hexdigest())
    milb_manifest_path.write_text(json.dumps(manifest,sort_keys=True))
    _bind_ordinary_milb_chronology(milb, resume_at="2010-06-02T12:00:00Z",
        retrieved_at=dt(2011,1,1), game_id="milb-g")
    result=build_training_datasets(root=tmp_path,
        preregistration_path=ROOT/"config/evaluation/forecast_preregistration.v1.json",
        spec_id="annual-count-returning-preseason-2025-v1",
        fold_id="annual-count-returning-preseason-2025-v1-development",
        snapshots=(mlb,milb),examples=_annual_examples(),prohibited_columns=())
    assert next(row for row in result.feature_rows if row.row_id == "train").features[
        "batting_plate_appearances"] == 4
    contract_path=tmp_path/result.contract_manifest["manifest_path"]
    legacy=json.loads(contract_path.read_text()); legacy["schema_version"]="1.0.0"
    legacy.pop("chronology_binding")
    feature_manifest_path=tmp_path/legacy["feature_manifest_path"]
    feature_manifest=json.loads(feature_manifest_path.read_text())
    feature_path=tmp_path/feature_manifest["data_path"]
    features=json.loads(feature_path.read_text())
    train_feature=next(row for row in features if row["row_id"] == "train")
    train_feature["features"]["batting_plate_appearances"] += 4
    feature_payload=(json.dumps(features,sort_keys=True,separators=(",",":"))+"\n").encode()
    feature_path.write_bytes(feature_payload)
    feature_manifest["data_sha256"]=hashlib.sha256(feature_payload).hexdigest()
    feature_manifest_payload=(json.dumps(feature_manifest,sort_keys=True,separators=(",",":"))+"\n").encode()
    feature_manifest_path.write_bytes(feature_manifest_payload)
    legacy["feature_manifest_sha256"]=hashlib.sha256(feature_manifest_payload).hexdigest()
    legacy_path=tmp_path/"rehashed-leaky-milb-v4-contract.json"
    legacy_path.write_text(json.dumps(legacy,sort_keys=True))
    with pytest.raises(ValueError,match="features differs from canonical semantic replay"):
        load_dataset_contract(tmp_path,legacy_path.relative_to(tmp_path),
            preregistration_path=ROOT/"config/evaluation/forecast_preregistration.v1.json")


@pytest.mark.parametrize("attack", ["future_preprocessor", "wrong_label"])
def test_rehashed_semantically_forged_contract_inputs_reject(tmp_path, attack):
    _,result=_build_wide_contract(tmp_path)
    contract_path=tmp_path/result.contract_manifest["manifest_path"]
    contract=json.loads(contract_path.read_text())
    if attack=="future_preprocessor":
        path=tmp_path/contract["preprocessor_path"]; value=json.loads(path.read_text())
        value.update(fold_id="unregistered-future-fit",fit_cutoff="2026-01-01T00:00:00Z",
                     numeric_means={"arbitrary_target":1000000})
        path.write_text(json.dumps(value))
        contract["preprocessor_sha256"]=hashlib.sha256(path.read_bytes()).hexdigest()
    else:
        label_manifest_path=tmp_path/contract["label_manifest_path"]
        label_manifest=json.loads(label_manifest_path.read_text())
        labels_path=tmp_path/label_manifest["data_path"]
        labels=json.loads(labels_path.read_text())
        labels[1].update(person_id="different-person",target_start="2099-01-01T00:00:00Z",
                         target_end="2099-12-31T23:59:59Z",outcome_state="observed",
                         workload=999,successes=999,conditional_rate=1.0)
        labels_path.write_text(json.dumps(labels))
        label_manifest["data_sha256"]=hashlib.sha256(labels_path.read_bytes()).hexdigest()
        label_manifest_path.write_text(json.dumps(label_manifest))
        contract["label_manifest_sha256"]=hashlib.sha256(label_manifest_path.read_bytes()).hexdigest()
    contract_path.write_text(json.dumps(contract))
    with pytest.raises(ValueError,match="semantic replay"):
        load_dataset_contract(tmp_path,contract_path.relative_to(tmp_path),
            preregistration_path=ROOT/"config/evaluation/forecast_preregistration.v1.json")
