from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path

import pyarrow.parquet as pq
import pyarrow.dataset as ds
import duckdb
import pytest

from baseball_core.tracking import (
    PROHIBITED_FORWARD_LOOKING_FEATURES,
    normalize_statcast_csv,
    normalize_tracking_contract,
    preserve_universal_rows,
    tracking_coverage,
    validate_feature_fields,
    write_tracking_snapshot,
)
from baseball_core.storage import ImmutableRawStore
from milb_engine.statcast import run_milb_statcast_import


def _batch():
    payload = (
        "game_pk,game_date,at_bat_number,pitch_number,pitcher,batter,type,description,events,"
        "plate_x,launch_speed,launch_speed_is_estimated,bat_speed,batter_days_until_next_game\n"
        "1,2026-07-10,1,1,10,20,X,hit_into_play,single,0,101.2,true,,3\n"
        "1,2026-07-10,1,2,10,20,B,ball,,0,,,,3\n"
    ).encode()
    return normalize_statcast_csv(
        payload,
        source_id="baseball_savant_mlb",
        level="MLB",
        source_revision="rev",
        raw_artifact="raw/rev.json",
        expected_start=date(2026, 7, 10),
        expected_end=date(2026, 7, 10),
        expected_season=2026,
    )


def test_field_coverage_tracks_denominators_flags_missing_and_zero() -> None:
    batch = _batch()
    coverage = {row["metric"]: row for row in tracking_coverage(batch)}
    assert coverage["plate_x"]["eligible"] == 2
    assert coverage["plate_x"]["observed"] == 2
    assert coverage["plate_x"]["reported_unspecified"] == 2
    assert coverage["exit_velocity"]["eligible"] == 1
    assert coverage["exit_velocity"]["provider_estimated"] == 1
    assert coverage["bat_speed"]["eligible"] == 1
    assert coverage["bat_speed"]["observed"] == 0
    assert coverage["bat_speed"]["missing"] == 1
    bat = next(row for row in batch.observations if row["metric"] == "bat_speed" and
               row["missingness"] != "not_applicable")
    assert bat["value"] is None
    plate_zero = next(row for row in batch.observations if row["metric"] == "plate_x" and
                      row["pitch_number"] == 1)
    assert plate_zero["missingness"] == "measured_zero"


def test_poison_columns_are_cataloged_and_cannot_enter_features() -> None:
    batch = _batch()
    assert batch.poison_columns_present == ("batter_days_until_next_game",)
    assert "batter_days_until_next_game" in PROHIBITED_FORWARD_LOOKING_FEATURES
    configured = json.loads(Path("config/prohibited_forward_looking_features.json").read_text())
    assert set(configured["fields"]) == PROHIBITED_FORWARD_LOOKING_FEATURES
    try:
        validate_feature_fields(["plate_x", "batter_days_until_next_game"])
    except ValueError as exc:
        assert "prohibited forward-looking" in str(exc)
    else:
        raise AssertionError("poison feature was admitted")


def test_uncovered_tracking_never_drops_universal_milb_players() -> None:
    universal = [
        {"person_id": "covered", "plate_appearances": 10},
        {"person_id": "uncovered", "plate_appearances": 20},
    ]
    attached = preserve_universal_rows(universal, {"covered": {"exit_velocity": 91.0}})
    assert [row["person_id"] for row in attached] == ["covered", "uncovered"]
    assert attached[1]["tracking"] is None
    assert attached[1]["tracking_lane"] == "unavailable"


def test_snapshot_writes_source_season_level_date_partitions(platform_root: Path) -> None:
    batch = _batch()
    artifact = ImmutableRawStore(platform_root).put(
        source_id="baseball_savant_mlb",
        payload=b"source\n",
        retrieved_at=__import__("datetime").datetime(2026, 9, 5, tzinfo=__import__("datetime").timezone.utc),
        source_revision="rev",
        request_url="https://baseballsavant.mlb.com/statcast_search/csv",
        content_type="text/csv",
    )
    raw_partition = {
        **artifact.__dict__, "season": 2026, "level": "MLB",
        "date_from": "2026-07-10", "date_to": "2026-07-10",
    }
    manifest = write_tracking_snapshot(
        root=platform_root,
        batch=batch,
        source_id="baseball_savant_mlb",
        request_scope={"date": "2026-07-10"},
        raw_partitions=[raw_partition],
    )
    pitch_artifact = next(row for row in manifest["artifacts"] if row["kind"] == "pitch")
    assert "source=baseball_savant_mlb/season=2026/level=MLB/game_date=2026-07-10" in pitch_artifact["path"]
    assert pq.ParquetFile(platform_root / pitch_artifact["path"]).metadata.num_rows == 2
    portable = pq.read_table(platform_root / pitch_artifact["path"])
    assert portable.num_rows == 2
    assert portable.column("season").to_pylist() == [2026, 2026]
    dataset = ds.dataset(platform_root / pitch_artifact["path"], format="parquet", partitioning="hive")
    assert dataset.to_table(columns=["season", "level", "game_date"]).to_pylist() == [
        {"season": 2026, "level": "MLB", "game_date": "2026-07-10"},
        {"season": 2026, "level": "MLB", "game_date": "2026-07-10"},
    ]
    connection = duckdb.connect()
    try:
        assert connection.execute(
            "SELECT season, level, game_date, count(*) FROM read_parquet(?, hive_partitioning=true) "
            "GROUP BY ALL",
            [str(platform_root / pitch_artifact["path"])],
        ).fetchone() == (2026, "MLB", date(2026, 7, 10), 2)
    finally:
        connection.close()
    assert manifest["universal_tables_required"] is False
    assert manifest["source_schema_versions"]
    assert "batter_days_until_next_game" in manifest["poison_columns_seen"]
    # Deterministic replay verifies rather than overwrites every immutable artifact.
    assert write_tracking_snapshot(
        root=platform_root,
        batch=batch,
        source_id="baseball_savant_mlb",
        request_scope={"date": "2026-07-10"},
        raw_partitions=[raw_partition],
    )["snapshot_id"] == manifest["snapshot_id"]


def test_covered_milb_manual_import_is_hash_and_venue_gated(platform_root: Path, tmp_path: Path) -> None:
    payload = (
        "game_pk,game_date,at_bat_number,pitch_number,pitcher,batter,venue_id,type,description,events,plate_x\n"
        "2,2022-06-01,1,1,10,20,404, B,ball,,0.1\n"
    ).encode()
    export = tmp_path / "milb.csv"
    export.write_bytes(payload)
    manifest_value = {
        "schema_version": "1.0.0",
        "source_id": "baseball_savant_milb",
        "exported_at": "2026-09-05T00:00:00Z",
        "season": 2022,
        "level": "AAA",
        "date_from": "2022-06-01",
        "date_to": "2022-06-01",
        "coverage_basis": "pcl_2022",
        "venue_ids": [404],
        "filters": {"league": "PCL"},
        "payload_sha256": hashlib.sha256(payload).hexdigest(),
    }
    import_manifest = tmp_path / "milb-import.json"
    import_manifest.write_text(json.dumps(manifest_value), encoding="utf-8")
    canonical_games = tmp_path / "canonical-games.json"
    canonical_games.write_text(json.dumps([{
        "source_game_id": "2", "game_id": "game:mlb_statsapi:2", "season": 2022,
        "official_date": "2022-06-01", "away_team_id": "team-away",
        "home_team_id": "team-home", "source_venue_id": "404",
    }]), encoding="utf-8")
    canonical_teams = tmp_path / "canonical-teams.json"
    canonical_teams.write_text(json.dumps([
        {"team_id": "team-away", "season": 2022, "canonical_level": "AAA",
         "league_name": "Pacific Coast League", "venue_id": "111"},
        {"team_id": "team-home", "season": 2022, "canonical_level": "AAA",
         "league_name": "Pacific Coast League", "venue_id": "404"},
    ]), encoding="utf-8")
    result = run_milb_statcast_import(
        root=platform_root, export_path=export, import_manifest=import_manifest,
        canonical_games=canonical_games, canonical_teams=canonical_teams,
    )
    assert result["pitch_count"] == 1
    assert result["request_scope"]["coverage_basis"] == "pcl_2022"
    manifest_value["venue_ids"] = [999]
    bad_manifest = tmp_path / "bad-import.json"
    bad_manifest.write_text(json.dumps(manifest_value), encoding="utf-8")
    try:
        run_milb_statcast_import(
            root=tmp_path / "bad-root", export_path=export, import_manifest=bad_manifest,
            canonical_games=canonical_games, canonical_teams=canonical_teams,
        )
    except ValueError as exc:
        assert "manifested venues" in str(exc)
    else:
        raise AssertionError("uncovered MiLB venue was admitted")


def test_frozen_tracking_contract_runs_through_normalization_publication_and_attachment(
    platform_root: Path,
) -> None:
    frozen = json.loads(Path("tests/fixtures/baseball/synthetic/tracking.json").read_text())
    declared = normalize_tracking_contract(frozen, provenance="synthetic")
    coverage = {row["coverage_id"]: row for row in declared.coverage}
    assert coverage["milb-2020"]["state"] == "structurally_unavailable"
    assert coverage["fsl-2021"]["observed"] < coverage["fsl-2021"]["eligible"]
    observations = {row["observation_id"]: row for row in declared.observations}
    assert observations["track-zero-1"]["data_state"] == "measured_zero"
    assert observations["track-missing-1"]["value"] is None

    manifest = write_tracking_snapshot(
        root=platform_root,
        batch=_batch(),
        source_id="baseball_savant_mlb",
        request_scope={"fixture_contract": "synthetic/tracking.json"},
        raw_partitions=[],
        declared_contract=declared,
        provenance="synthetic",
    )
    assert manifest["provenance"] == "synthetic"
    assert manifest["declared_contract_provenance"] == "synthetic"
    declared_artifact = next(
        row for row in manifest["artifacts"] if row["kind"] == "declared_coverage"
    )
    assert json.loads((platform_root / declared_artifact["path"]).read_text()) == list(
        declared.coverage
    )
    attached = preserve_universal_rows(
        [{"person_id": "person-jl-hitter"}, {"person_id": "person-nondebut"}],
        {"person-jl-hitter": {"measurement_era": observations["track-2026-1"]["measurement_era"]}},
    )
    assert [row["tracking_lane"] for row in attached] == ["observed", "unavailable"]


def test_synthetic_declarations_cannot_enter_default_real_snapshot(platform_root: Path) -> None:
    frozen = json.loads(Path("tests/fixtures/baseball/synthetic/tracking.json").read_text())
    declared = normalize_tracking_contract(frozen, provenance="synthetic")
    with pytest.raises(ValueError, match="provenance must match"):
        write_tracking_snapshot(
            root=platform_root,
            batch=_batch(),
            source_id="baseball_savant_mlb",
            request_scope={"fixture_contract": "synthetic/tracking.json"},
            raw_partitions=[],
            declared_contract=declared,
        )


def test_real_declarations_require_independently_hashed_source_proof(platform_root: Path) -> None:
    frozen = json.loads(Path("tests/fixtures/baseball/synthetic/tracking.json").read_text())
    declared = normalize_tracking_contract(frozen, provenance="real")
    with pytest.raises(ValueError, match="independently hashed source proof"):
        write_tracking_snapshot(
            root=platform_root,
            batch=_batch(),
            source_id="baseball_savant_mlb",
            request_scope={"date": "2026-07-10"},
            raw_partitions=[],
            declared_contract=declared,
        )


def test_canonical_input_hash_changes_snapshot_identity(platform_root: Path) -> None:
    common = dict(
        root=platform_root,
        batch=_batch(),
        source_id="baseball_savant_mlb",
        request_scope={"date": "2026-07-10"},
        raw_partitions=[],
    )
    first = write_tracking_snapshot(
        **common,
        input_lineage=[{"role": "canonical_games", "path": "games.json", "sha256": "a" * 64,
                        "row_count": 1}],
    )
    second = write_tracking_snapshot(
        **common,
        input_lineage=[{"role": "canonical_games", "path": "games.json", "sha256": "b" * 64,
                        "row_count": 1}],
    )
    assert first["snapshot_id"] != second["snapshot_id"]
    assert first["input_lineage"][0]["sha256"] == "a" * 64
