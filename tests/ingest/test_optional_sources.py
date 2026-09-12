from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

import baseball_core.licensed_imports as licensed_imports
from baseball_core.licensed_imports import LicensedImportError, import_licensed_file
from tests.ingest.test_mlb import _normalize


def _write(path: Path, value: object) -> Path:
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def _manifest(path: Path, payload: bytes, **extra: object) -> Path:
    value = {
        "provider": "SABR Lahman", "source_id": "sabr_lahman", "source_product": "official_csv_release",
        "provider_version": "2025-correction-2026-02-18", "artifact_type": "historical_summary",
        "snapshot_at": "2026-09-05T00:00:00Z", "issue_at": None, "issue_time_proof": None,
        "permitted_use": "local research", "payload_sha256": hashlib.sha256(payload).hexdigest(),
        "metric_namespace": "lahman.batting.v1", "provider_definition": "Lahman Batting.csv",
        "row_grain": "player-team-season-stint", "primary_key": ["playerID", "yearID", "teamID", "stint"],
        "required_columns": ["playerID", "yearID", "teamID", "stint"],
        "reconstruction_flags": [],
    }
    value.update(extra)
    return _write(path, value)


def _import(tmp_path: Path, payload: bytes, **manifest: object) -> dict[str, object]:
    source = tmp_path / "input.csv"; source.write_bytes(payload)
    return import_licensed_file(root=tmp_path / "platform", source_registry=Path("config/sources.yaml"),
                                input_path=source, manifest_path=_manifest(tmp_path / "manifest.json", payload, **manifest))


def test_versioned_summary_accepts_valid_multi_season_and_stint_rows_with_raw_lineage(tmp_path: Path) -> None:
    payload = b"playerID,yearID,teamID,stint,H\na,2024,TEX,1,20\na,2025,TEX,1,30\na,2025,SEA,2,10\n"
    result = _import(tmp_path, payload)
    assert result["row_count"] == 3
    assert result["row_grain"] == "player-team-season-stint"
    assert result["provider_version"] == "2025-correction-2026-02-18"
    assert result["provider"] == "SABR Lahman Baseball Database"
    assert result["declared_provider"] == "SABR Lahman"
    assert result["declared_permitted_use"] == "local research"
    assert "Personal local research" in str(result["effective_permitted_use"])
    assert result["availability_provenance"] == "retrospective"
    assert result["as_issued_eligible"] is False
    assert (tmp_path / "platform" / str(result["raw_metadata_path"])).exists()
    assert (tmp_path / "platform/imports/accepted/sabr_lahman" / str(result["import_id"]) / "manifest.json").exists()


def test_duplicate_declared_row_key_and_opaque_or_malformed_payload_fail_before_publication(tmp_path: Path) -> None:
    duplicate = b"playerID,yearID,teamID,stint\na,2025,TEX,1\na,2025,TEX,1\n"
    with pytest.raises(LicensedImportError, match="duplicate row identifier"):
        _import(tmp_path, duplicate)
    assert not (tmp_path / "platform/imports/accepted").exists()

    malformed = b"playerID,yearID,teamID,stint\na,2025,TEX,1,unexpected\n"
    with pytest.raises(LicensedImportError, match="more values"):
        _import(tmp_path, malformed)
    assert not (tmp_path / "platform/imports/accepted").exists()


def test_fangraphs_admission_is_product_scoped_and_projection_claim_cannot_create_vintage(tmp_path: Path) -> None:
    payload = b"playerid,season,war\n1,2025,4.2\n"
    result = _import(tmp_path, payload, provider="FanGraphs", source_id="fangraphs",
                     source_product="major_league_leaders", artifact_type="provider_metrics",
                     provider_version="leaders-export-2026-09-05", metric_namespace="fangraphs.leaders.v1",
                     provider_definition="FanGraphs WAR", row_grain="player-season",
                     primary_key=["playerid", "season"], required_columns=["playerid", "season", "war"])
    assert result["as_issued_eligible"] is False

    proof = {"proof_type": "archived_provider_release", "evidence_sha256": "a" * 64,
             "source_observed_at": "2026-03-01T00:00:00Z", "verified_at": "2026-03-01T01:00:00Z"}
    with pytest.raises(LicensedImportError, match="semantic issue-time verifier"):
        _import(tmp_path, payload, provider="FanGraphs", source_id="fangraphs", source_product="projections",
                artifact_type="projection_snapshot", issue_at="2026-03-01T00:00:00Z", issue_time_proof=proof,
                metric_namespace="fangraphs.projection.v1", provider_definition="unnamed projection",
                row_grain="player-season-vintage", primary_key=["playerid", "season"],
                required_columns=["playerid", "season", "war"])


def test_declared_issue_timestamp_is_not_proof_and_proof_clocks_are_validated(tmp_path: Path) -> None:
    payload = b"playerid,season,value\n1,2027,1\n"
    with pytest.raises(LicensedImportError, match="verified issue-time proof"):
        _import(tmp_path, payload, artifact_type="projection_snapshot", issue_at="2026-03-01T00:00:00Z",
                source_product="projection", primary_key=["playerid", "season"],
                required_columns=["playerid", "season", "value"])
    proof = {"proof_type": "archived_provider_release", "evidence_sha256": "a" * 64,
             "source_observed_at": "2026-03-02T00:00:00Z", "verified_at": "2026-03-01T00:00:00Z"}
    with pytest.raises(LicensedImportError, match="does not match|chronological"):
        _import(tmp_path, payload, artifact_type="projection_snapshot", issue_at="2026-03-01T00:00:00Z",
                issue_time_proof=proof, source_product="projection", primary_key=["playerid", "season"],
                required_columns=["playerid", "season", "value"])


def test_namespace_collision_and_disabled_source_reject_without_accepted_write(tmp_path: Path) -> None:
    payload = b"playerID,yearID,teamID,stint\na,2025,TEX,1\n"
    _import(tmp_path, payload)
    with pytest.raises(LicensedImportError, match="metric namespace collision"):
        _import(tmp_path, payload, provider_definition="different definition")
    with pytest.raises(LicensedImportError, match="prohibited or disabled"):
        _import(tmp_path, payload, source_id="mlb_pipeline", provider="MLB Pipeline",
                source_product="permitted_snapshot_import", artifact_type="provider_metrics")


def test_namespace_reservation_survives_publication_failure_and_blocks_other_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = b"playerID,yearID,teamID,stint\na,2025,TEX,1\n"
    with monkeypatch.context() as patcher:
        patcher.setattr(licensed_imports.os, "rename", lambda source, target: (_ for _ in ()).throw(OSError("injected crash")))
        with pytest.raises(OSError, match="injected crash"):
            _import(tmp_path, payload, metric_namespace="shared.metrics.v1")
    registry = json.loads((tmp_path / "platform/imports/metric_namespaces.json").read_text())
    assert registry["shared.metrics.v1"]["source_id"] == "sabr_lahman"
    with pytest.raises(LicensedImportError, match="metric namespace collision"):
        _import(tmp_path, b"playerid,season,war\n1,2025,4.2\n", provider="FanGraphs",
                source_id="fangraphs", source_product="major_league_leaders",
                provider_version="leaders-2026-09-05", artifact_type="provider_metrics",
                metric_namespace="shared.metrics.v1", provider_definition="FanGraphs WAR",
                row_grain="player-season", primary_key=["playerid", "season"],
                required_columns=["playerid", "season", "war"])
    recovered = _import(tmp_path, payload, metric_namespace="shared.metrics.v1")
    assert (tmp_path / "platform/imports/accepted/sabr_lahman" / str(recovered["import_id"]) / "manifest.json").exists()


def test_manifest_rejects_duplicate_and_unknown_json_keys(tmp_path: Path) -> None:
    payload = b"playerID,yearID,teamID,stint\na,2025,TEX,1\n"
    source = tmp_path / "input.csv"; source.write_bytes(payload)
    manifest = _manifest(tmp_path / "manifest.json", payload)
    text = manifest.read_text()
    manifest.write_text(text.replace('"provider":', '"provider": "imposter", "provider":', 1))
    with pytest.raises(LicensedImportError, match="duplicate key"):
        import_licensed_file(root=tmp_path / "platform", source_registry=Path("config/sources.yaml"),
                             input_path=source, manifest_path=manifest)
    value = json.loads(text); value["unreviewed_claim"] = "accepted"
    _write(manifest, value)
    with pytest.raises(LicensedImportError, match="unknown fields"):
        import_licensed_file(root=tmp_path / "platform", source_registry=Path("config/sources.yaml"),
                             input_path=source, manifest_path=manifest)


def test_optional_absence_preserves_the_production_statsapi_identity_path(tmp_path: Path) -> None:
    rows = _normalize(reason="Completed after suspended game resumed")
    assert len(rows["game"]) == 1
    assert len(rows["plate_appearance"]) == 3
    assert rows["player_game_pitching"][0]["outs"] == 2
    assert sum(row["hits"] for row in rows["player_game_batting"]) == 1
    assert not (tmp_path / "platform/imports").exists()
