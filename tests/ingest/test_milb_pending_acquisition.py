from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone

import pytest

from baseball_core.storage import ImmutableRawStore
from scripts.acquire_milb_training_history import acquisition_state, execute_batch
import scripts.acquire_milb_training_history as driver


def _pending_manifest(root, *, successor="2025-05-06T23:00:00Z"):
    raw = ImmutableRawStore(root).put(
        source_id="mlb_statsapi", payload=b'{"dates":[]}',
        retrieved_at=datetime(2026, 9, 5, tzinfo=timezone.utc),
        source_revision="sha256:fixture", request_url="https://statsapi.mlb.com/fixture",
        content_type="application/json",
    )
    source = {"metadata_path": raw.metadata_path, "payload_sha256": raw.payload_sha256,
              "source_revision": raw.source_revision,
              "request_scope": {"kind": "schedule", "season": 2025, "sport_id": 11,
                                  "start_date": "2025-04-01", "end_date": "2025-04-30"}}
    lineage = {**source, "kind": "schedule", "payload_path": raw.payload_path,
               "retrieved_at": raw.retrieved_at, "request_url": raw.request_url,
               "source_id": raw.source_id, "byte_count": raw.byte_count,
               "content_type": raw.content_type}
    pending = [{"game_pk": 777001, "reason": "lifecycle_successor_outside_requested_window",
                "expected_successor_at": successor, "source_refs": [source]}]
    return {"snapshot_id": "milb-fixture", "provenance": "real",
            "completeness_status": "incomplete", "incomplete_count": 0,
            "mismatch_count": 0, "quarantine_count": 0,
            "request_scope": {"seasons": [2025], "cutoff": "2025-12-31",
                              "start_date": "2025-04-01", "end_date": "2025-04-30"},
            "source_lineages": [lineage], "lifecycle_pending_count": 1,
            "lifecycle_pending": pending, "artifacts": []}, pending


def _checkpoint(root, outcome):
    inputs = {}
    for flag, name in (("--affiliations", "affiliations.json"),
                       ("--organizations", "organizations.json"),
                       ("--historical-level-config", "levels.json")):
        path = root / name
        path.write_text("[]")
        inputs[flag] = path
    args = ["milb", "--seasons", "2025", "--cutoff", "2025-12-31",
            "--start-date", "2025-04-01", "--end-date", "2025-04-30",
            "--sport-ids", "11,12,13,14,16"]
    for flag, path in inputs.items():
        args.extend([flag, str(path)])
    kinds = {"--affiliations": "accepted_affiliations",
             "--organizations": "accepted_organizations",
             "--historical-level-config": "historical_level_mapping"}
    manifest, pending = _pending_manifest(root)
    manifest["request_scope"].update(
        sport_ids=[11, 12, 13, 14, 16], team_ids=None, game_pks=None,
        include_rosters=True,
        identity_inputs=[{"kind": kinds[flag], "path": str(path.resolve()),
                          "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                         for flag, path in inputs.items()],
    )
    if outcome == "acquired":
        manifest.update(completeness_status="complete", lifecycle_pending_count=0,
                        lifecycle_pending=[])
        pending = []
    snapshot = root / "milb/snapshots/milb-fixture"
    snapshot.mkdir(parents=True)
    manifest_path = snapshot / "manifest.json"
    manifest_path.write_text(json.dumps(manifest))
    contracts = {"fixture": "a" * 64}
    command = [sys.executable, "-m", "baseball_app", "ingest", *args,
               "--root", str(root)]
    record = {"lane": "milb", "batch": "2025-04", "command": command,
              "contracts": contracts, "exit_code": 0,
              "snapshot_id": manifest["snapshot_id"],
              "manifest_path": str(manifest_path.relative_to(root)),
              "manifest_sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
              "source_complete": outcome == "acquired", "outcome": outcome,
              "lifecycle_pending": pending}
    directory = root / "training/acquisition/milb/2025-04"
    directory.mkdir(parents=True)
    (directory / "CURRENT.json").write_text(json.dumps(record))
    return args, contracts, record


@pytest.mark.parametrize("outcome", ["acquired", "acquired_pending_lifecycle"])
def test_fully_matching_checkpoint_is_reusable(tmp_path, monkeypatch, outcome):
    args, contracts, record = _checkpoint(tmp_path, outcome)
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **k: pytest.fail("verified checkpoint was fetched again"))
    assert execute_batch(tmp_path, "milb", "2025-04", args, contracts) == record
    assert record["source_complete"] is (outcome == "acquired")


@pytest.mark.parametrize(("field", "contradiction"), [
    ("lane", "identities"),
    ("batch", "2025-05"),
    ("snapshot_id", "milb-contradictory"),
])
def test_checkpoint_identity_contradiction_forces_fresh_attempt(
        tmp_path, monkeypatch, field, contradiction):
    args, contracts, record = _checkpoint(tmp_path, "acquired")
    record[field] = contradiction
    current = tmp_path / "training/acquisition/milb/2025-04/CURRENT.json"
    current.write_text(json.dumps(record))
    calls = []

    def rerun(*run_args, **kwargs):
        calls.append(run_args)
        return subprocess.CompletedProcess(run_args[0], 9)

    monkeypatch.setattr(subprocess, "run", rerun)
    with pytest.raises(RuntimeError, match="failed"):
        execute_batch(tmp_path, "milb", "2025-04", args, contracts)
    assert len(calls) == 1


def test_verified_pending_is_reusable_and_never_claims_source_complete(tmp_path, monkeypatch):
    manifest, pending = _pending_manifest(tmp_path)
    assert acquisition_state(tmp_path, manifest, lane="milb", batch="2025-04") == (
        "acquired_pending_lifecycle", False, pending)
    directory = tmp_path / "training/acquisition/milb/2025-04"
    directory.mkdir(parents=True)
    command = [sys.executable, "-m", "baseball_app", "ingest", "milb", "--root", str(tmp_path)]
    record = {"lane": "milb", "batch": "2025-04", "command": command,
              "contracts": {"fixture": "a" * 64}, "exit_code": 0,
              "snapshot_id": "milb-fixture", "manifest_path": "milb/snapshots/milb-fixture/manifest.json",
              "manifest_sha256": "b" * 64, "source_complete": False,
              "outcome": "acquired_pending_lifecycle", "lifecycle_pending": pending}
    (directory / "CURRENT.json").write_text(json.dumps(record))
    monkeypatch.setattr("scripts.acquire_milb_training_history.verified_manifest", lambda *_: manifest)
    monkeypatch.setattr("scripts.acquire_milb_training_history.verified_command_scope", lambda *a, **k: None)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("verified pending was fetched again"))
    assert execute_batch(tmp_path, "milb", "2025-04", ["milb"], record["contracts"]) == record
    assert record["source_complete"] is False


def test_verified_incomplete_current_attempt_is_rerun(tmp_path, monkeypatch):
    manifest, pending = _pending_manifest(tmp_path)
    manifest["incomplete_count"] = 4
    directory = tmp_path / "training/acquisition/milb/2025-04"
    directory.mkdir(parents=True)
    command = [sys.executable, "-m", "baseball_app", "ingest", "milb", "--root", str(tmp_path)]
    record = {"lane": "milb", "batch": "2025-04", "command": command,
              "contracts": {"fixture": "a" * 64}, "exit_code": 0,
              "snapshot_id": "milb-fixture", "manifest_path": "milb/snapshots/milb-fixture/manifest.json",
              "manifest_sha256": "b" * 64, "source_complete": False,
              "outcome": "incomplete_requires_review", "lifecycle_pending": pending}
    (directory / "CURRENT.json").write_text(json.dumps(record))
    monkeypatch.setattr("scripts.acquire_milb_training_history.verified_manifest", lambda *_: manifest)
    monkeypatch.setattr("scripts.acquire_milb_training_history.verified_command_scope", lambda *a, **k: None)
    calls = []

    def rerun(*args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args[0], 9)

    monkeypatch.setattr(subprocess, "run", rerun)
    with pytest.raises(RuntimeError, match="failed"):
        execute_batch(tmp_path, "milb", "2025-04", ["milb"], record["contracts"])
    assert len(calls) == 1


def test_unknown_error_and_forged_pending_lineage_stop(tmp_path):
    manifest, _ = _pending_manifest(tmp_path)
    manifest["incomplete_count"] = 1
    assert acquisition_state(tmp_path, manifest, lane="milb", batch="2025-04")[:2] == (
        "incomplete_requires_review", False)
    manifest, _ = _pending_manifest(tmp_path)
    manifest["lifecycle_pending"][0]["source_refs"][0]["payload_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="source reference differs"):
        acquisition_state(tmp_path, manifest, lane="milb", batch="2025-04")


@pytest.mark.parametrize("successor", ["2025-04-30T23:00:00Z", "2026-01-01T00:00:00Z"])
def test_pending_successor_must_be_later_than_month_but_within_cutoff(tmp_path, successor):
    manifest, _ = _pending_manifest(tmp_path, successor=successor)
    with pytest.raises(ValueError, match="admitted outcome window"):
        acquisition_state(tmp_path, manifest, lane="milb", batch="2025-04")


def test_pending_inventory_never_contains_zero_outcomes(tmp_path):
    manifest, pending = _pending_manifest(tmp_path)
    outcome, complete, inventory = acquisition_state(tmp_path, manifest, lane="milb", batch="2025-04")
    assert outcome == "acquired_pending_lifecycle" and not complete
    assert inventory == pending
    assert not any(key in inventory[0] for key in ("runs", "hits", "outs", "plate_appearances"))


def test_driver_runs_full_season_replay_offline_after_all_12_months(tmp_path, monkeypatch):
    calls = []

    class Lock:
        def __init__(self, *args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def execute(root, lane, batch, args, contracts):
        calls.append((lane, batch, args))
        return {"snapshot_id": "identity-fixture"} if lane == "identities" else {}

    assembled = []
    monkeypatch.setattr(driver, "WriterLock", Lock)
    monkeypatch.setattr(driver, "execute_batch", execute)
    monkeypatch.setattr(driver, "assemble_milb_full_season", lambda *a, **k: assembled.append(k))
    monkeypatch.setattr(driver, "sha", lambda path: "a" * 64)
    monkeypatch.setattr(sys, "argv", ["acquire_milb_training_history.py", "--root", str(tmp_path),
                                     "--seasons", "2025", "--run"])
    driver.main()
    monthly = [row for row in calls if row[0] == "milb" and not row[1].endswith("-annual")]
    annual = next(row for row in calls if row[1] == "2025-annual")
    assert len(monthly) == 12
    assert "--offline" in annual[2]
    assert assembled and assembled[0]["publish"] is True


def test_changed_contract_fingerprint_forces_replay_instead_of_reuse(tmp_path, monkeypatch):
    directory = tmp_path / "training/acquisition/milb/2025-04"
    directory.mkdir(parents=True)
    command = [sys.executable, "-m", "baseball_app", "ingest", "milb", "--root", str(tmp_path)]
    (directory / "CURRENT.json").write_text(json.dumps({
        "command": command, "contracts": {"config/sources.yaml": "a" * 64},
        "exit_code": 0, "outcome": "acquired", "source_complete": True,
    }))
    called = []

    def replay(*args, **kwargs):
        called.append(args)
        return subprocess.CompletedProcess(args[0], 1)

    monkeypatch.setattr(subprocess, "run", replay)
    with pytest.raises(RuntimeError, match="failed"):
        execute_batch(tmp_path, "milb", "2025-04", ["milb"],
                      {"config/sources.yaml": "b" * 64})
    assert called
