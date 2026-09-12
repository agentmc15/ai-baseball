from __future__ import annotations

import json
import hashlib
from datetime import datetime, timezone
from pathlib import Path

import pytest

from baseball_forecast.acquisition import build_acquisition_queue, validate_acquisition_config, write_acquisition_ledger
from milb_engine.statsapi_milb import LEVEL_SPECS, canonical_level, load_level_specs
from baseball_forecast.evaluation import Preregistration
from baseball_forecast.readiness import (AnnualCoverage, assess_readiness, build_verified_readiness,
                                         compatible_readiness_payload, write_readiness_artifacts)
from baseball_forecast.annual_rollup import _dedup, reconcile_annual_lane
from baseball_forecast.pipeline import verify_snapshot


ROOT = Path(__file__).resolve().parents[2]


def test_t18_queue_accounts_for_every_required_season_without_fetching(tmp_path: Path) -> None:
    batches = build_acquisition_queue()
    assert len(batches) == 373
    assert {(row.lane, row.season) for row in batches} == {
        (lane, season) for lane in ("mlb_aggregates_events", "milb_aggregates")
        for season in range(2010, 2026)
    }
    gap = next(row for row in batches if row.batch_id == "milb-2020")
    assert (gap.state, gap.prerequisite) == ("structurally_unavailable", "cancelled_affiliated_season")
    target = write_acquisition_ledger(tmp_path, batches, config_path=ROOT / "config/sources.t18.v1.yaml")
    assert json.loads(target.read_text())["network_side_effects"] is False
    assert validate_acquisition_config(ROOT, ROOT / "config/sources.t18.v1.yaml")["task_id"] == "T18"


def test_real_empty_offseason_is_observed_but_missing_month_is_unknown(tmp_path: Path):
    import shutil
    acquired=ROOT / "var/mlb-platform/training/acquisition/mlb/2025-01.record.json"
    if not acquired.exists(): pytest.skip("real monthly acquisition record not present")
    # Isolate the real January evidence so this negative remains meaningful
    # after the live acquisition queue legitimately finishes later months.
    platform = ROOT / "var/mlb-platform"
    record = json.loads(acquired.read_text())
    manifest_path = Path("mlb/snapshots") / record["snapshot_id"] / "manifest.json"
    manifest = json.loads((platform / manifest_path).read_text())
    members = {str(manifest_path), *(row["path"] for row in manifest["artifacts"])}
    for lineage in manifest["source_lineages"]:
        members.update((lineage["metadata_path"], lineage["payload_path"]))
    for relative in members:
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(platform / relative, target)
    ledger = tmp_path / "training/acquisition/mlb/2025-01.record.json"
    ledger.parent.mkdir(parents=True)
    shutil.copyfile(acquired, ledger)
    result=reconcile_annual_lane(tmp_path,lane="mlb",season=2025)
    assert 1 in result["observed_months"]
    assert "month:12:missing_record" in result["gaps"]
    assert result["state"] == "incomplete"


def test_immutable_pre_repair_march_snapshot_remains_invalid():
    snapshot=ROOT/"var/mlb-platform/mlb/snapshots/mlb-2025-2025-914fc52cce485fca"
    if not snapshot.exists(): pytest.skip("immutable pre-repair March snapshot not present")
    with pytest.raises(ValueError,match="partial or mismatched"):
        verify_snapshot(snapshot)


def test_snapshot_parquet_or_json_tamper_under_unchanged_manifest_rejects(tmp_path: Path):
    import hashlib
    snapshot=tmp_path/"mlb/snapshots/s"; snapshot.mkdir(parents=True)
    artifact=tmp_path/"mlb/snapshots/s/game.parquet"; artifact.write_bytes(b"original")
    manifest={"provenance":"real","artifacts":[{"path":"mlb/snapshots/s/game.parquet","sha256":hashlib.sha256(b"original").hexdigest()}],"incomplete_game_count":0,"mismatch_count":0}
    (snapshot/"manifest.json").write_text(json.dumps(manifest))
    artifact.write_bytes(b"tampered")
    with pytest.raises(ValueError,match="hash mismatch"):
        verify_snapshot(snapshot)


def test_overlapping_cached_snapshot_rows_deduplicate_but_conflicts_reject():
    row={"game_id":"g","person_id":"p","team_id":"t","plate_appearances":4}
    assert _dedup([row,row],("game_id","person_id","team_id"),"batting")==[row]
    with pytest.raises(ValueError,match="conflicting"):
        _dedup([row,{**row,"plate_appearances":5}],("game_id","person_id","team_id"),"batting")


def test_short_season_a_is_opt_in_and_default_output_is_unchanged() -> None:
    before = tuple((row.sport_id, row.canonical_level) for row in LEVEL_SPECS)
    with pytest.raises(ValueError, match="not in the admitted"):
        canonical_level(sport_id=15, season=2019)
    historical = load_level_specs(ROOT / "config/identity_mappings.t18.v1.json")
    assert canonical_level(sport_id=15, season=2019, level_specs=historical) == "ShortSeasonA"
    with pytest.raises(ValueError, match="through 2020"):
        canonical_level(sport_id=15, season=2021, level_specs=historical)
    assert tuple((row.sport_id, row.canonical_level) for row in LEVEL_SPECS) == before


def test_historical_mapping_rejects_remaps_and_is_a_full_identity_config(tmp_path: Path) -> None:
    path = ROOT / "config/identity_mappings.t18.v1.json"
    value = json.loads(path.read_text())
    assert {row["sport_id"] for row in value["sports"]} == {1,11,12,13,14,15,16}
    assert value["transaction_rules"] and value["expected_mlb_organizations"] == 30
    next(row for row in value["sports"] if row["sport_id"] == 13)["level_id"] = "wrong"
    tampered = tmp_path / "mapping.json"; tampered.write_text(json.dumps(value))
    with pytest.raises(ValueError, match="only add"):
        load_level_specs(tampered)


def test_readiness_accounts_for_all_frozen_specs_and_keeps_partial_history_incomplete():
    prereg = Preregistration.model_validate_json((ROOT / "config/evaluation/forecast_preregistration.v1.json").read_text())
    coverage = (AnnualCoverage(dataset="mlb", season=2010, observed_months=tuple(range(1,13)),
        regular_season_rows=830, organization_count=30, source_snapshot_sha256="a"*64,
        complete_through=__import__("datetime").datetime(2010,12,31,23,59,59,tzinfo=__import__("datetime").timezone.utc),state="observed"),)
    result = assess_readiness(prereg, coverage, observed_row_counts={},
        generated_at=__import__("datetime").datetime(2026,9,5,tzinfo=__import__("datetime").timezone.utc),
        t17_handoff_sha256="b"*64, source_config_sha256="c"*64)
    assert len(result.specs) == len(prereg.specs)
    assert all(row.state != "ready" for row in result.specs)
    assert {row.state for row in result.specs if row.owner_task != "T18"} == {"deferred_other_task"}
    with pytest.raises(ValueError, match="genuinely ready"):
        compatible_readiness_payload(result, cohort_manifest_sha256="d"*64,independently_verified=True)


def test_readiness_rejects_empty_annual_artifacts_and_repeated_month_claims(tmp_path: Path):
    prereg=Preregistration.model_validate_json((ROOT/"config/evaluation/forecast_preregistration.v1.json").read_text())
    annual=tmp_path/"annual.json"
    annual.write_text(json.dumps({"state":"observed","provenance":"real","lane":"mlb","season":2010,
        "observed_months":[1]*12,"monthly_snapshot_ids":[f"s-{i}" for i in range(12)],
        "monthly_manifest_sha256s":[f"{i:064x}" for i in range(12)],"gaps":[],
        "availability_provenance":"retrospective","final_totals_verified_at":"2026-09-05T00:00:00Z",
        "regular_season_game_count":1,"organization_count":30,"artifacts":[]}))
    with pytest.raises(ValueError,match="annual rollup is not complete"):
        build_verified_readiness(preregistration=prereg,annual_manifests=(annual,),
            feature_manifests=(),label_manifests=(),generated_at=datetime(2026,9,5,tzinfo=timezone.utc),
            t17_handoff_sha256="a"*64,source_config_sha256="b"*64)


def test_writer_replays_inputs_instead_of_trusting_caller_counts_or_flag(tmp_path: Path):
    from tests.features.test_asof import _annual_examples, _verified_wide_snapshot
    from baseball_forecast.pipeline import build_training_datasets
    snapshot,_=_verified_wide_snapshot(tmp_path)
    manifest_path=snapshot/"manifest.json"; source=json.loads(manifest_path.read_text())
    source["schedule_windows"][0]["end_date"]="2025-12-31"
    manifest_path.write_text(json.dumps(source,sort_keys=True))
    spec_id="annual-count-returning-preseason-2025-v1"
    contracts=[]
    for suffix,year in (("development",2020),("final",2025)):
        result=build_training_datasets(root=tmp_path,
            preregistration_path=ROOT/"config/evaluation/forecast_preregistration.v1.json",
            spec_id=spec_id,fold_id=f"{spec_id}-{suffix}",snapshots=(snapshot,),
            examples=_annual_examples(evaluation_year=year),prohibited_columns=())
        contracts.append(result)
    prereg=Preregistration.model_validate_json(
        (ROOT/"config/evaluation/forecast_preregistration.v1.json").read_text())
    fake_coverage=tuple(AnnualCoverage(dataset="mlb",season=year,
        observed_months=tuple(range(1,13)),regular_season_rows=1,organization_count=30,
        source_snapshot_sha256="a"*64,complete_through=datetime(year,12,31,23,59,59,tzinfo=timezone.utc),
        state="observed") for year in range(2010,2026))
    caller_claim=assess_readiness(prereg,fake_coverage,observed_row_counts={spec_id:999},
        generated_at=datetime(2026,9,5,tzinfo=timezone.utc),t17_handoff_sha256="b"*64,
        source_config_sha256="c"*64)
    assert next(row for row in caller_claim.specs if row.spec_id==spec_id).state=="incomplete"
    annual=tmp_path/"fake-annual.json"
    annual.write_text(json.dumps({"state":"observed","provenance":"real","lane":"mlb","season":2010,
        "observed_months":list(range(1,13)),"monthly_snapshot_ids":[f"fake-{month}" for month in range(1,13)],
        "monthly_manifest_sha256s":[f"{month:064x}" for month in range(1,13)],"gaps":[],
        "regular_season_game_count":1,"organization_count":30,"artifacts":[]}))
    feature_paths=tuple(tmp_path/row.feature_manifest["manifest_path"] for row in contracts)
    label_paths=tuple(tmp_path/row.label_manifest["manifest_path"] for row in contracts)
    contract_paths=tuple(tmp_path/row.contract_manifest["manifest_path"] for row in contracts)
    bindings=lambda paths:{str(path.resolve()):hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
    caller_claim=caller_claim.model_copy(update={"annual_manifest_sha256":bindings((annual,)),
        "feature_manifest_sha256":bindings(feature_paths),"label_manifest_sha256":bindings(label_paths),
        "contract_manifest_sha256":bindings(contract_paths)})
    with pytest.raises(ValueError,match="canonical season identity binding"):
        write_readiness_artifacts(tmp_path,manifest=caller_claim,feature_manifests=feature_paths,
            label_manifests=label_paths,contract_manifests=contract_paths,
            independently_verified=True)
