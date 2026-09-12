from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
import pyarrow as pa
import pyarrow.parquet as pq
import baseball_app.data_pilot as pilot
from baseball_app.data_pilot import (
    DataPilotAuditError,
    _duplicates,
    _manifest,
    audit_data_pilot,
)
from baseball_app.evidence import EvidenceManifest, Verdict, verify_manifest
from baseball_core.storage import ImmutableRawStore


ROOT = Path(__file__).resolve().parents[2]
PLATFORM = ROOT / "var/mlb-platform"
IDENTITY = PLATFORM / "identity/snapshots/identity-2026-a9c6071dc64e4fd8/manifest.json"
MLB = PLATFORM / "mlb/snapshots/mlb-2025-2025-7f6669fb4b372a57/manifest.json"
MILB = PLATFORM / "milb/snapshots/milb-2025-2025-1eef96adedc510d4/manifest.json"
HISTORICAL = PLATFORM / "mlb/snapshots/mlb-2019-2019-ac714ec9d0dffb4a/manifest.json"
TRACKING = PLATFORM / "tracking/snapshots/tracking-mlb-2025-33e247839a688371/manifest.json"
MLB_CUTOFF_PROBE = PLATFORM / "mlb/snapshots/mlb-2025-2025-22c762da7a1d6e5e/manifest.json"
MILB_CUTOFF_PROBE = PLATFORM / "milb/snapshots/milb-2025-2025-107f50b1bb3e893b/manifest.json"


def _audit(**overrides) -> dict:
    arguments = dict(
        platform_root=PLATFORM,
        source_registry=ROOT / "config/sources.yaml",
        identity_manifest=IDENTITY,
        mlb_manifest=MLB,
        milb_manifest=MILB,
        historical_manifest=HISTORICAL,
        tracking_manifest=TRACKING,
        mlb_cutoff_probe_manifest=MLB_CUTOFF_PROBE,
        milb_cutoff_probe_manifest=MILB_CUTOFF_PROBE,
    )
    arguments.update(overrides)
    return audit_data_pilot(**arguments)


@pytest.mark.parametrize("attack", ["missing", "payload", "metadata"])
def test_raw_source_damage_cannot_pass_audit(tmp_path: Path, attack: str) -> None:
    raw = ImmutableRawStore(tmp_path).put(
        source_id="mlb_statsapi", payload=b'{"source":"test fixture"}',
        retrieved_at=datetime(2026, 9, 5, tzinfo=timezone.utc),
        source_revision="fixture-v1", request_url="https://statsapi.mlb.com/api/v1/teams",
        content_type="application/json",
    )
    manifest = {"source_lineages": [{"metadata_path": raw.metadata_path,
                                    "payload_sha256": raw.payload_sha256}]}
    assert pilot._verify_raw_lineage(manifest, tmp_path) == 1
    if attack == "missing":
        (tmp_path / raw.payload_path).unlink()
    elif attack == "payload":
        (tmp_path / raw.payload_path).write_bytes(b"damaged gzip")
    else:
        path = tmp_path / raw.metadata_path
        metadata = json.loads(path.read_text())
        metadata["request_url"] = "https://statsapi.mlb.com/api/v1/altered"
        path.write_text(json.dumps(metadata))
    with pytest.raises(DataPilotAuditError, match="raw evidence|raw lineage"):
        pilot._verify_raw_lineage(manifest, tmp_path)


def test_duplicate_loaded_parquet_prevents_audit_and_publication(tmp_path: Path, monkeypatch) -> None:
    original = pilot._rows
    target = MLB.parent / "plate_appearance.parquet"
    table = pq.read_table(target)
    altered = tmp_path / "duplicate.parquet"
    pq.write_table(pa.concat_tables([table, table.slice(0, 1)]), altered)
    # Exercise the complete audit with a loader returning a real altered Parquet
    # file; the immutable source snapshot is never modified by this test.
    monkeypatch.setattr(pilot, "_rows", lambda path: original(altered if path == target else path))
    with pytest.raises(DataPilotAuditError, match="canonical duplicate"):
        _audit()


def test_registered_gate_rejects_audit_code_drift(monkeypatch, tmp_path: Path) -> None:
    manifest = EvidenceManifest.model_validate_json((ROOT / "config/evidence_gates/data-pilot.json").read_text())
    target = ROOT / "src/baseball_app/data_pilot.py"
    original = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda path: b"changed audit logic" if path == target else original(path))
    result = verify_manifest(manifest, platform_root=PLATFORM, repository_root=ROOT, require_real=True)
    assert result.verdict is Verdict.FAIL
    assert any("data_pilot.py" in issue for issue in result.issues)


@pytest.mark.parametrize(
    ("scope", "relative"),
    [
        ("platform", "mlb/snapshots/mlb-2025-2025-cef7c583a75dcd51/plate_appearance.parquet"),
        ("platform", "mlb/snapshots/mlb-2025-2025-edec3fe751870c70/plate_appearance.parquet"),
        ("platform", "mlb/snapshots/mlb-2025-2025-e1d7f8509b9164f0/plate_appearance.parquet"),
        ("platform", "mlb/snapshots/mlb-2025-2025-972de54806739baa/plate_appearance.parquet"),
        ("platform", "milb/snapshots/milb-2025-2025-c8f0b575ee23ee3f/lifecycle.json"),
        ("repository", "config/identity_mappings.t18.v1.json"),
        ("repository", "src/baseball_app/cli.py"),
        ("repository", "docs/evidence/t18_mlb_august_event_repair.v1.json"),
        ("repository", "docs/evidence/t18_mlb_september_event_repair.v1.json"),
        ("repository", "docs/evidence/t18_training_audit_cli_compatibility.v1.json"),
        ("repository", "docs/evidence/t18_milb_lifecycle_repair.v1.json"),
        ("repository", "src/milb_engine/ingest.py"),
        ("repository", "src/milb_engine/statsapi_milb.py"),
        ("platform", "raw/mlb_statsapi/2026/09/05/ee/ee93711a31b492a3a48768622665f1e66d4922343cd8b426fbff8fc280524514.bin.gz"),
        ("repository", "src/milb_engine/ingest.py"),
        ("repository", "src/milb_engine/statsapi_milb.py"),
        ("platform", "milb/snapshots/milb-2010-2010-9a8b0bc1c36e292e/population.parquet"),
    ],
)
def test_registered_gate_rejects_transitive_repair_evidence_damage(
    monkeypatch, scope: str, relative: str
) -> None:
    manifest = EvidenceManifest.model_validate_json(
        (ROOT / "config/evidence_gates/data-pilot.json").read_text()
    )
    target = (ROOT if scope == "repository" else PLATFORM) / relative
    assert target.is_file()
    original = Path.read_bytes
    monkeypatch.setattr(
        Path, "read_bytes", lambda path: b"tampered transitive evidence" if path == target else original(path)
    )
    result = verify_manifest(
        manifest, platform_root=PLATFORM, repository_root=ROOT, require_real=True
    )
    assert result.verdict is Verdict.FAIL
    assert any(relative in issue for issue in result.issues)


@pytest.mark.parametrize("snapshot_id", [
    "mlb-2025-2025-e1d7f8509b9164f0",
    "mlb-2025-2025-972de54806739baa",
])
def test_registered_gate_rejects_successor_raw_replay_damage(monkeypatch, snapshot_id: str) -> None:
    replay = json.loads((PLATFORM /
        f"mlb/snapshots/{snapshot_id}/manifest.json").read_text())
    relative = replay["source_lineages"][0]["payload_path"]
    target = PLATFORM / relative
    manifest = EvidenceManifest.model_validate_json(
        (ROOT / "config/evidence_gates/data-pilot.json").read_text()
    )
    original = Path.read_bytes
    monkeypatch.setattr(
        Path, "read_bytes", lambda path: b"tampered successor raw replay" if path == target else original(path)
    )
    result = verify_manifest(
        manifest, platform_root=PLATFORM, repository_root=ROOT, require_real=True
    )
    assert result.verdict is Verdict.FAIL
    assert any(relative in issue for issue in result.issues)


def test_registered_gate_rejects_milb_lifecycle_source_damage(monkeypatch) -> None:
    repair = json.loads(
        (ROOT / "docs/evidence/t18_milb_lifecycle_repair.v1.json").read_text()
    )
    relative = repair["source_snapshot"]["payload_path"]
    target = PLATFORM / relative
    manifest = EvidenceManifest.model_validate_json(
        (ROOT / "config/evidence_gates/data-pilot.json").read_text()
    )
    original = Path.read_bytes
    monkeypatch.setattr(
        Path, "read_bytes", lambda path: b"tampered lifecycle raw source"
        if path == target else original(path),
    )
    result = verify_manifest(
        manifest, platform_root=PLATFORM, repository_root=ROOT, require_real=True
    )
    assert result.verdict is Verdict.FAIL
    assert any(relative in issue for issue in result.issues)


@pytest.mark.parametrize("attack", ["missing", "altered"])
def test_registered_gate_requires_original_raw_bytes(monkeypatch, attack: str) -> None:
    saved = json.loads((ROOT / "reports/audits/phase02.json").read_text())
    member = next(row for row in saved["artifact_inventory"] if row["kind"] == "raw_compressed_payload")
    target = PLATFORM / member["path"]
    manifest = EvidenceManifest.model_validate_json((ROOT / "config/evidence_gates/data-pilot.json").read_text())
    if attack == "missing":
        original = Path.is_file
        monkeypatch.setattr(Path, "is_file", lambda path: False if path == target else original(path))
    else:
        original = Path.read_bytes
        monkeypatch.setattr(Path, "read_bytes", lambda path: b"changed raw response" if path == target else original(path))
    result = verify_manifest(manifest, platform_root=PLATFORM, repository_root=ROOT, require_real=True)
    assert result.verdict is Verdict.FAIL
    assert any(member["path"] in issue for issue in result.issues)


def test_fresh_offline_audit_reproduces_saved_real_report() -> None:
    actual = _audit()
    saved = json.loads((ROOT / "reports/audits/phase02.json").read_text())
    gate = json.loads((ROOT / "config/evidence_gates/data-pilot.json").read_text())
    current = next(row for row in gate["artifacts"] if row["artifact_id"] == "current-code-revalidation")
    revalidation = json.loads((ROOT / current["path"]).read_text())
    # Later opt-in historical repairs may change ingestion code hashes.  The
    # accepted source bytes and every derived data fact remain frozen, while a
    # separate current-code revalidation artifact owns the new contract hashes.
    assert {key: value for key, value in actual.items() if key != "audit_contracts"} == {
        key: value for key, value in saved.items() if key != "audit_contracts"
    }
    assert actual["audit_contracts"]
    authoritative = {
        row["path"]: row["sha256"] for row in revalidation["repository_members"]
    }
    for contract in actual["audit_contracts"]:
        assert hashlib.sha256((ROOT / contract["path"]).read_bytes()).hexdigest() == contract["sha256"]
        assert authoritative[contract["path"]] == contract["sha256"]
    assert revalidation["fresh_offline_audit"]["unchanged_from_frozen"] is True
    assert saved["provenance"] == "real"
    assert saved["declared_verdict"] == "pass"
    assert saved["summary"]["hard_findings_open"] == 0
    assert saved["summary"]["verified_raw_lineage_count"] > 0


def test_every_expected_organization_and_level_has_a_denominator() -> None:
    report = _audit()
    summary = report["summary"]
    assert summary["expected_organization_count"] == 30
    assert summary["accounted_mlb_organization_count"] == 30
    assert summary["accounted_milb_organization_count"] == 30
    assert summary["observed_milb_coverage_rows"] == 180
    assert len(report["organizations"]) == 30
    assert all(row["mlb_team_game_count"] > 0 for row in report["organizations"])
    assert all(row["milb_accounted_level_count"] == 6 for row in report["organizations"])


def test_partial_and_optional_gaps_are_visible_not_false_complete() -> None:
    report = _audit()
    assert report["summary"]["partial_milb_coverage_rows"] == 0
    assert report["summary"]["tracking_gap_games"] == 4
    states = {(row["source_id"], row["state"]) for row in report["source_gaps"]}
    assert ("baseball_savant_milb", "optional_unavailable") in states
    assert ("retrosheet", "deferred_to_T46") in states
    assert ("mlb_statsapi", "not_admitted_for_universal_cli") in states
    assert ("baseball_savant_mlb", "pa_crosswalk_unverified") in states


def test_pilot_choice_tracking_and_identity_exclusions_are_explicit() -> None:
    report = _audit()
    pilots = {row["name"]: row for row in report["scope"]["pilot_organizations"]}
    assert set(pilots) == {"Texas Rangers", "Chicago White Sox"}
    assert "Charlotte" in pilots["Chicago White Sox"]["selection_basis"]
    assert report["summary"]["pilot_tracking_games"] == 2
    quarantine = report["quarantine"]
    assert quarantine["current_unresolved_forecast_identities"] == len(
        quarantine["current_excluded_person_ids"]
    )
    assert quarantine["historical_unresolved_forecast_identities"] == len(
        quarantine["historical_excluded_person_ids"]
    )


def test_fixture_only_missing_and_stale_evidence_are_rejected(tmp_path: Path) -> None:
    altered = json.loads(TRACKING.read_text())
    altered["provenance"] = "synthetic"
    fixture_manifest = tmp_path / "fixture.json"
    fixture_manifest.write_text(json.dumps(altered))
    with pytest.raises(DataPilotAuditError, match="fixture-only"):
        _manifest(fixture_manifest, PLATFORM)

    with pytest.raises(FileNotFoundError):
        audit_data_pilot(
            platform_root=PLATFORM,
            source_registry=ROOT / "config/sources.yaml",
            identity_manifest=IDENTITY,
            mlb_manifest=tmp_path / "missing.json",
            milb_manifest=MILB,
            historical_manifest=HISTORICAL,
            tracking_manifest=TRACKING,
            mlb_cutoff_probe_manifest=MLB_CUTOFF_PROBE,
            milb_cutoff_probe_manifest=MILB_CUTOFF_PROBE,
        )
    with pytest.raises(DataPilotAuditError, match="cutoff exceeds"):
        audit_data_pilot(
            platform_root=PLATFORM,
            source_registry=ROOT / "config/sources.yaml",
            identity_manifest=IDENTITY,
            mlb_manifest=MLB,
            milb_manifest=MILB,
            historical_manifest=HISTORICAL,
            tracking_manifest=TRACKING,
            mlb_cutoff_probe_manifest=MLB_CUTOFF_PROBE,
            milb_cutoff_probe_manifest=MILB_CUTOFF_PROBE,
            audit_cutoff=date(2025, 7, 1),
        )


def test_duplicate_events_are_detected_and_cannot_pass_the_gate(tmp_path: Path) -> None:
    assert _duplicates([{"game_id": "g1"}, {"game_id": "g1"}], ("game_id",)) == 1
    report = {
        "provenance": "real",
        "summary": {"canonical_duplicate_rows": 1},
        "execution": {"command": "offline-phase02-audit", "exit_code": 0, "tests": ["duplicates"]},
    }
    path = tmp_path / "attacked.json"
    path.write_text(json.dumps(report))
    manifest = EvidenceManifest.model_validate({
        "schema_version": "1.1.0",
        "evidence_id": "data-pilot:attack",
        "gate": "data-pilot",
        "provenance": "real",
        "dataset_ids": ["attack:1"],
        "model_ids": [],
        "execution": [{
            "command": "offline-phase02-audit", "exit_code": 0,
            "evidence_artifact_id": "audit", "result_json_pointer": "/execution",
        }],
        "artifacts": [{
            "artifact_id": "audit", "path": "attacked.json",
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "scope": "repository", "media_type": "application/json",
            "provenance": "real", "lineage_role": "data",
            "dataset_ids": ["attack:1"], "provenance_json_pointer": "/provenance",
        }],
        "requirements": [{
            "requirement_id": "canonical-duplicates", "kind": "count",
            "artifact_id": "audit", "json_pointer": "/summary/canonical_duplicate_rows",
            "comparison": "eq", "expected": 0, "count_role": "observed",
        }],
        "declared_verdict": "pass",
    })
    result = verify_manifest(
        manifest, platform_root=tmp_path / "platform", repository_root=tmp_path,
        require_real=True,
    )
    assert result.verdict is Verdict.FAIL
    assert any("canonical-duplicates" in issue for issue in result.issues)


def test_registered_real_gate_schema_and_hashes_are_valid() -> None:
    manifest = EvidenceManifest.model_validate_json(
        (ROOT / "config/evidence_gates/data-pilot.json").read_text()
    )
    assert manifest.gate == "data-pilot"
    assert manifest.provenance.value == "real"
    assert len(manifest.dataset_ids) == 7


def test_original_failed_candidates_remain_unpublishable(tmp_path: Path) -> None:
    from baseball_app.data_pilot import publish_audit
    report = _audit(
        mlb_manifest=PLATFORM / "mlb/snapshots/mlb-2025-2025-c42e499087145fa8/manifest.json",
        milb_manifest=PLATFORM / "milb/snapshots/milb-2025-2025-8bddbfcbe7a5baaf/manifest.json",
        tracking_manifest=PLATFORM / "tracking/snapshots/tracking-mlb-2025-166b07c6e104f2be/manifest.json",
        mlb_cutoff_probe_manifest=PLATFORM / "mlb/snapshots/mlb-2025-2025-404ccf1d08d0c5ed/manifest.json",
        milb_cutoff_probe_manifest=PLATFORM / "milb/snapshots/milb-2025-2025-e062d0010a05b87e/manifest.json",
    )
    assert report["summary"]["hard_findings_open"] == 4
    with pytest.raises(DataPilotAuditError, match="cannot be published"):
        publish_audit(report, platform_root=tmp_path)
    assert not (tmp_path / "publications").exists()
