from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from baseball_app.evidence import Verdict, check_gate
from baseball_core.paths import contained_path
from baseball_core.publication import ReleasePublisher
from baseball_core.storage import CorruptArtifactError, sha256_file
from baseball_core.temporal import eligible_at


ROOT = Path(__file__).resolve().parents[2]


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def _candidate(publisher: ReleasePublisher, release_id: str, content: bytes) -> Path:
    candidate = publisher.candidate(release_id)
    artifact = candidate / "artifact.bin"
    artifact.write_bytes(content)
    manifest = {
        "schema_version": "1.0.0",
        "artifacts": [{"path": "artifact.bin", "sha256": sha256_file(artifact)}],
    }
    (candidate / "manifest.json").write_text(
        json.dumps(manifest, sort_keys=True) + "\n", encoding="utf-8"
    )
    return candidate


def test_phase01_report_covers_frozen_decisions_and_contracts() -> None:
    report = json.loads((ROOT / "reports/audits/phase01.json").read_text())
    assert report["scope"]["decisions"] == ["D1", "D2", "D3"]
    assert report["scope"]["contracts"] == ["C1", "C2", "C3", "C4"]
    assert report["scope"]["tasks"] == ["T01", "T02", "T03", "T04"]
    assert report["summary"]["prerequisite_test_count"] == 94
    assert report["summary"]["hard_findings_open"] == 0
    assert report["summary"]["hard_findings_resolved"] == 4
    assert {item["status"] for item in report["findings"]} == {"resolved"}


def test_frozen_fixture_hashes_recompute_independently() -> None:
    fixture_root = ROOT / "tests/fixtures/baseball"
    manifest = json.loads((fixture_root / "manifest.json").read_text())
    for artifact in manifest["files"]:
        assert (
            hashlib.sha256((fixture_root / artifact["path"]).read_bytes()).hexdigest()
            == artifact["sha256"]
        )


def test_late_revision_and_future_effective_poison_remain_ineligible() -> None:
    fixture = json.loads(
        (ROOT / "tests/fixtures/baseball/synthetic/temporal.json").read_text()
    )
    cutoff = _dt(fixture["feature_cutoff"])
    attacked = {
        row["observation_id"]: eligible_at(
            effective_at=_dt(row["event_at"]),
            available_at=None
            if row["available_at"] is None
            else _dt(row["available_at"]),
            retrieved_at=_dt(row["retrieved_at"]),
            cutoff=cutoff,
        )
        for row in fixture["observations"]
    }
    assert attacked["feature-original"]
    assert not attacked["feature-late-revision"]
    assert not attacked["feature-future-poison"]
    assert not attacked["feature-unknown-publication"]


def test_symlink_cannot_escape_an_explicit_platform_root(tmp_path: Path) -> None:
    root = tmp_path / "platform"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (root / "escape").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="escapes"):
        contained_path(root, "escape/audit.json")


def test_tampered_candidate_cannot_replace_last_good_release(tmp_path: Path) -> None:
    publisher = ReleasePublisher(tmp_path / "platform")
    publisher.publish("good", _candidate(publisher, "good", b"good"))
    attacked = _candidate(publisher, "attacked", b"original")
    (attacked / "artifact.bin").write_bytes(b"changed-after-manifest")
    with pytest.raises(CorruptArtifactError):
        publisher.publish("attacked", attacked)
    assert publisher.current().pointer.release_id == "good"


def test_foundation_gate_recomputes_to_pass(tmp_path: Path) -> None:
    result = check_gate("foundation", platform_root=tmp_path / "unused")
    assert result.verdict is Verdict.PASS
    assert result.artifact_count >= 5
    assert all(requirement.passed for requirement in result.requirement_results)
