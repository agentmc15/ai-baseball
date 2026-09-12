from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from baseball_app.cli import main
from baseball_app.evidence import (
    EvidenceManifest,
    Provenance,
    Verdict,
    verify_manifest,
    check_gate,
)


ROOT = Path(__file__).resolve().parents[2]


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _manifest(
    artifact: Path,
    *,
    repository_root: Path,
    provenance: str = "synthetic",
    minimum_rows: int = 1,
    declared_verdict: str | None = None,
) -> EvidenceManifest:
    payload = {
        "schema_version": "1.1.0",
        "evidence_id": "test-evidence:1",
        "gate": "test",
        "provenance": provenance,
        "dataset_ids": ["dataset:test:1"],
        "model_ids": ["model:test:1"],
        "execution": [
            {
                "command": "offline-test",
                "exit_code": 0,
                "evidence_artifact_id": "scores",
                "result_json_pointer": "/execution",
            }
        ],
        "artifacts": [
            {
                "artifact_id": "scores",
                "path": str(artifact.relative_to(repository_root)),
                "sha256": _digest(artifact),
                "scope": "repository",
                "media_type": "application/json",
                "provenance": provenance,
                "lineage_role": "data",
                "dataset_ids": ["dataset:test:1"],
            }
        ],
        "requirements": [
            {
                "requirement_id": "evaluated-rows",
                "kind": "count",
                "artifact_id": "scores",
                "json_pointer": "/evaluated_rows",
                "comparison": "ge",
                "expected": minimum_rows,
                "count_role": "evaluated_rows",
            }
        ],
    }
    if declared_verdict is not None:
        payload["declared_verdict"] = declared_verdict
    return EvidenceManifest.model_validate(payload)


def test_manifest_schema_and_typed_model_accept_the_foundation_gate() -> None:
    schema = json.loads((ROOT / "schemas/evidence_manifest.json").read_text())
    manifest_data = json.loads(
        (ROOT / "config/evidence_gates/foundation.json").read_text()
    )
    Draft202012Validator(schema).validate(manifest_data)
    manifest = EvidenceManifest.model_validate(manifest_data)
    assert manifest.dataset_ids
    assert manifest.model_ids == []
    assert manifest.execution


def test_verifier_recomputes_a_valid_requirement(tmp_path: Path) -> None:
    artifact = tmp_path / "scores.json"
    artifact.write_text(
        '{"evaluated_rows":7,"execution":{"command":"offline-test","exit_code":0,"tests":["scores"]}}\n',
        encoding="utf-8",
    )
    result = verify_manifest(
        _manifest(artifact, repository_root=tmp_path),
        platform_root=tmp_path / "platform",
        repository_root=tmp_path,
    )
    assert result.verdict is Verdict.PASS
    assert result.requirement_results[0].actual == 7


def test_verifier_never_uses_network_or_subprocess(tmp_path: Path, monkeypatch) -> None:
    def forbidden(*args, **kwargs):
        raise AssertionError(
            "offline evidence verification attempted external execution"
        )

    monkeypatch.setattr("socket.create_connection", forbidden)
    monkeypatch.setattr("subprocess.run", forbidden)
    artifact = tmp_path / "scores.json"
    artifact.write_text(
        '{"evaluated_rows":7,"execution":{"command":"offline-test","exit_code":0,"tests":["scores"]}}\n'
    )
    result = verify_manifest(
        _manifest(artifact, repository_root=tmp_path),
        platform_root=tmp_path,
        repository_root=tmp_path,
    )
    assert result.verdict is Verdict.PASS


def test_missing_and_altered_artifacts_are_rejected(tmp_path: Path) -> None:
    artifact = tmp_path / "scores.json"
    artifact.write_text(
        '{"evaluated_rows":7,"execution":{"command":"offline-test","exit_code":0,"tests":["scores"]}}\n',
        encoding="utf-8",
    )
    manifest = _manifest(artifact, repository_root=tmp_path)
    artifact.write_text(
        '{"evaluated_rows":700,"execution":{"command":"offline-test","exit_code":0,"tests":["scores"]}}\n',
        encoding="utf-8",
    )
    altered = verify_manifest(
        manifest, platform_root=tmp_path / "platform", repository_root=tmp_path
    )
    assert altered.verdict is Verdict.FAIL
    assert any("hash mismatch" in issue for issue in altered.issues)

    artifact.unlink()
    missing = verify_manifest(
        manifest, platform_root=tmp_path / "platform", repository_root=tmp_path
    )
    assert missing.verdict is Verdict.FAIL
    assert any("missing" in issue for issue in missing.issues)


def test_require_real_rejects_synthetic_provenance(tmp_path: Path) -> None:
    artifact = tmp_path / "scores.json"
    artifact.write_text(
        '{"evaluated_rows":7,"execution":{"command":"offline-test","exit_code":0,"tests":["scores"]}}\n',
        encoding="utf-8",
    )
    result = verify_manifest(
        _manifest(artifact, repository_root=tmp_path, provenance=Provenance.SYNTHETIC),
        platform_root=tmp_path / "platform",
        repository_root=tmp_path,
        require_real=True,
    )
    assert result.verdict is Verdict.INSUFFICIENT_EVIDENCE
    assert any("requires real evidence" in issue for issue in result.issues)


def test_zero_evaluated_rows_is_insufficient_evidence(tmp_path: Path) -> None:
    artifact = tmp_path / "scores.json"
    artifact.write_text(
        '{"evaluated_rows":0,"execution":{"command":"offline-test","exit_code":0,"tests":["scores"]}}\n',
        encoding="utf-8",
    )
    result = verify_manifest(
        _manifest(artifact, repository_root=tmp_path),
        platform_root=tmp_path / "platform",
        repository_root=tmp_path,
    )
    assert result.verdict is Verdict.INSUFFICIENT_EVIDENCE
    assert any(
        "evaluated-row evidence must be positive" in issue for issue in result.issues
    )


def test_count_requirements_reject_fractional_or_boolean_counts(tmp_path: Path) -> None:
    artifact = tmp_path / "scores.json"
    artifact.write_text(
        '{"evaluated_rows":7,"execution":{"command":"offline-test","exit_code":0,"tests":["scores"]}}\n',
        encoding="utf-8",
    )
    valid = _manifest(artifact, repository_root=tmp_path).model_dump(mode="json")
    for invalid in (0.5, True):
        changed = json.loads(json.dumps(valid))
        changed["requirements"][0]["expected"] = invalid
        with pytest.raises(ValidationError, match="integer expectation"):
            EvidenceManifest.model_validate(changed)


def test_false_declared_pass_is_overridden_by_recomputed_failure(
    tmp_path: Path,
) -> None:
    artifact = tmp_path / "scores.json"
    artifact.write_text(
        '{"evaluated_rows":0,"execution":{"command":"offline-test","exit_code":0,"tests":["scores"]}}\n',
        encoding="utf-8",
    )
    result = verify_manifest(
        _manifest(
            artifact,
            repository_root=tmp_path,
            minimum_rows=1,
            declared_verdict="pass",
        ),
        platform_root=tmp_path / "platform",
        repository_root=tmp_path,
    )
    assert result.verdict is Verdict.FAIL
    assert any("declared pass" in issue for issue in result.issues)


def test_cli_requires_explicit_offline_mode_and_foundation_gate_passes(capsys) -> None:
    assert main(["evidence", "check", "--gate", "foundation"]) == 2
    assert "requires --offline" in capsys.readouterr().out
    assert (
        main(
            [
                "evidence",
                "check",
                "--gate",
                "foundation",
                "--root",
                "var/mlb-platform",
                "--offline",
            ]
        )
        == 0
    )
    output = json.loads(capsys.readouterr().out)
    assert output["verdict"] == "pass"


def test_foundation_rejects_top_level_only_copy(tmp_path: Path) -> None:
    manifest_data = json.loads(
        (ROOT / "config/evidence_gates/foundation.json").read_text()
    )
    for artifact in manifest_data["artifacts"]:
        target = tmp_path / artifact["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / artifact["path"], target)
    config = tmp_path / "config/evidence_gates/foundation.json"
    config.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "config/evidence_gates/foundation.json", config)
    result = check_gate(
        "foundation", platform_root=tmp_path / "platform", repository_root=tmp_path
    )
    assert result.verdict is Verdict.FAIL
    assert any("member" in issue and "missing" in issue for issue in result.issues)


def test_altered_member_behind_hash_manifest_is_rejected(tmp_path: Path) -> None:
    member = tmp_path / "payload.json"
    member.write_text('{"rows":7}\n')
    artifact = tmp_path / "scores.json"
    artifact.write_text(
        json.dumps(
            {
                "evaluated_rows": 7,
                "execution": {
                    "command": "offline-test",
                    "exit_code": 0,
                    "tests": ["scores"],
                },
                "files": [{"path": "payload.json", "sha256": _digest(member)}],
            }
        )
        + "\n"
    )
    data = _manifest(artifact, repository_root=tmp_path).model_dump(mode="json")
    data["artifacts"][0]["members"] = {
        "json_pointer": "/files",
        "path_field": "path",
        "sha256_field": "sha256",
        "scope": "repository",
    }
    manifest = EvidenceManifest.model_validate(data)
    member.write_text('{"rows":700}\n')
    result = verify_manifest(manifest, platform_root=tmp_path, repository_root=tmp_path)
    assert result.verdict is Verdict.FAIL
    assert any("member payload.json: hash mismatch" in issue for issue in result.issues)


def test_failed_execution_is_rejected_even_when_declared_pass(tmp_path: Path) -> None:
    artifact = tmp_path / "scores.json"
    artifact.write_text(
        '{"evaluated_rows":7,"execution":{"command":"offline-test","exit_code":0,"tests":["scores"]}}\n'
    )
    data = _manifest(
        artifact, repository_root=tmp_path, declared_verdict="pass"
    ).model_dump(mode="json")
    data["execution"][0]["exit_code"] = 1
    result = verify_manifest(
        EvidenceManifest.model_validate(data),
        platform_root=tmp_path,
        repository_root=tmp_path,
    )
    assert result.verdict is Verdict.FAIL
    assert any(
        "execution declaration does not match" in issue for issue in result.issues
    )


def test_embedded_synthetic_provenance_contradicts_real_lineage(tmp_path: Path) -> None:
    artifact = tmp_path / "scores.json"
    artifact.write_text(
        '{"provenance":"synthetic","evaluated_rows":7,"execution":{"command":"offline-test","exit_code":0,"tests":["scores"]}}\n'
    )
    data = _manifest(artifact, repository_root=tmp_path, provenance="real").model_dump(
        mode="json"
    )
    data["artifacts"][0]["provenance_json_pointer"] = "/provenance"
    result = verify_manifest(
        EvidenceManifest.model_validate(data),
        platform_root=tmp_path,
        repository_root=tmp_path,
        require_real=True,
    )
    assert result.verdict is Verdict.FAIL
    assert any("contradicts lineage" in issue for issue in result.issues)


def test_real_label_without_data_lineage_proof_is_insufficient(tmp_path: Path) -> None:
    artifact = tmp_path / "scores.json"
    artifact.write_text(
        '{"evaluated_rows":7,"execution":{"command":"offline-test","exit_code":0,"tests":["scores"]}}\n'
    )
    manifest = _manifest(artifact, repository_root=tmp_path, provenance="real")
    result = verify_manifest(
        manifest,
        platform_root=tmp_path,
        repository_root=tmp_path,
        require_real=True,
    )
    assert result.verdict is Verdict.INSUFFICIENT_EVIDENCE
    assert any("missing lineage proof" in issue for issue in result.issues)


def test_member_hashes_do_not_prove_real_lineage(tmp_path: Path) -> None:
    member = tmp_path / "payload.json"
    member.write_text('{"provenance":"synthetic","rows":7}\n')
    artifact = tmp_path / "scores.json"
    artifact.write_text(
        json.dumps(
            {
                "evaluated_rows": 7,
                "execution": {
                    "command": "offline-test",
                    "exit_code": 0,
                    "tests": ["scores"],
                },
                "files": [{"path": "payload.json", "sha256": _digest(member)}],
            }
        )
        + "\n"
    )
    data = _manifest(artifact, repository_root=tmp_path, provenance="real").model_dump(
        mode="json"
    )
    data["artifacts"][0]["members"] = {
        "json_pointer": "/files",
        "path_field": "path",
        "sha256_field": "sha256",
        "scope": "repository",
    }
    result = verify_manifest(
        EvidenceManifest.model_validate(data),
        platform_root=tmp_path,
        repository_root=tmp_path,
        require_real=True,
    )
    assert result.verdict is Verdict.INSUFFICIENT_EVIDENCE
    assert any("missing lineage proof=scores" in issue for issue in result.issues)


def test_boolean_metric_cannot_equal_numeric_zero(tmp_path: Path) -> None:
    artifact = tmp_path / "scores.json"
    artifact.write_text(
        '{"value":false,"execution":{"command":"offline-test","exit_code":0,"tests":["scores"]}}\n'
    )
    data = _manifest(artifact, repository_root=tmp_path).model_dump(mode="json")
    data["requirements"][0] = {
        "requirement_id": "metric",
        "kind": "metric",
        "artifact_id": "scores",
        "json_pointer": "/value",
        "comparison": "eq",
        "expected": 0,
    }
    result = verify_manifest(
        EvidenceManifest.model_validate(data),
        platform_root=tmp_path,
        repository_root=tmp_path,
    )
    assert result.verdict is Verdict.FAIL
    assert any("incompatible scalar types" in issue for issue in result.issues)


def test_evaluated_rows_zero_is_insufficient_for_any_comparator_but_observed_zero_is_valid(
    tmp_path: Path,
) -> None:
    artifact = tmp_path / "scores.json"
    artifact.write_text(
        '{"evaluated_rows":0,"execution":{"command":"offline-test","exit_code":0,"tests":["scores"]}}\n'
    )
    data = _manifest(artifact, repository_root=tmp_path).model_dump(mode="json")
    data["requirements"][0].update({"comparison": "eq", "expected": 0})
    result = verify_manifest(
        EvidenceManifest.model_validate(data),
        platform_root=tmp_path,
        repository_root=tmp_path,
    )
    assert result.verdict is Verdict.INSUFFICIENT_EVIDENCE
    data["requirements"][0]["count_role"] = "observed"
    result = verify_manifest(
        EvidenceManifest.model_validate(data),
        platform_root=tmp_path,
        repository_root=tmp_path,
    )
    assert result.verdict is Verdict.PASS
