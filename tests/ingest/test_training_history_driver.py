"""Outer acquisition queue preserves failures and rejects stale checkpoints."""
import hashlib
import json
import runpy
from pathlib import Path
from types import SimpleNamespace

import pytest
import pyarrow as pa
import pyarrow.parquet as pq

from baseball_core.storage import ImmutableRawStore, WriterLock, LockUnavailableError

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/acquire_milb_training_history.py"


def test_queue_uses_season_appropriate_identity_classifications(tmp_path, monkeypatch):
    module = runpy.run_path(str(SCRIPT))
    calls = []

    def fake_batch(root, lane, batch, arguments, contracts):
        calls.append((lane, batch, arguments))
        return {"snapshot_id": "identity-test"}

    module["main"].__globals__["execute_batch"] = fake_batch
    monkeypatch.setattr("sys.argv", [str(SCRIPT), "--run", "--seasons", "2020,2025",
                                   "--root", str(tmp_path)])
    module["main"]()
    identities = {batch: args for lane, batch, args in calls if lane == "identities"}
    for season, expected in [("2020", "config/identity_mappings.t18.v1.json"),
                             ("2025", "config/identity_mappings.json")]:
        args = identities[season]
        assert args[args.index("--identity-config") + 1] == expected
    modern = [args for lane, batch, args in calls if lane == "milb" and batch.startswith("2025")]
    assert len(modern) == 13
    assert all(args[args.index("--sport-ids") + 1] == "11,12,13,14,16" for args in modern)
    structural = [batch for lane, batch, _ in calls if lane == "milb" and batch.startswith("2020")]
    assert structural == ["2020-annual"]


def raw_lineage(root: Path) -> list[dict]:
    artifact = ImmutableRawStore(root).put(
        source_id="mlb_statsapi", payload=b'{"real":"source"}',
        retrieved_at=__import__("datetime").datetime(2026, 9, 5, tzinfo=__import__("datetime").timezone.utc),
        source_revision="fixture", request_url="https://statsapi.mlb.com/api/v1/teams",
        content_type="application/json",
    )
    return [{"metadata_path": artifact.metadata_path, "payload_sha256": artifact.payload_sha256}]


def test_failed_attempt_is_preserved_and_valid_resume_reuses_verified_bytes(tmp_path, monkeypatch):
    module = runpy.run_path(str(SCRIPT))
    execute = module["execute_batch"]
    execute.__globals__["verified_command_scope"] = lambda *args, **kwargs: None
    calls = []

    def fake(command, *, cwd, stdout, stderr, check):
        calls.append(command)
        if len(calls) == 1:
            stderr.write("interrupted source response")
            return SimpleNamespace(returncode=7)
        snapshot = tmp_path / "milb/snapshots/milb-test"
        snapshot.mkdir(parents=True, exist_ok=True)
        artifact = snapshot / "data.json"
        artifact.write_text("[]")
        manifest = {"snapshot_id": "milb-test", "incomplete_count": 0, "quarantine_count": 0,
                    "completeness_status": "complete",
                    "request_scope": {"start_date": "2025-01-01", "end_date": "2025-01-31"},
                    "source_lineages": raw_lineage(tmp_path),
                    "artifacts": [{"path": str(artifact.relative_to(tmp_path)),
                                   "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest()}]}
        (snapshot / "manifest.json").write_text(json.dumps(manifest))
        stdout.write(json.dumps({"snapshot_id": "milb-test"}))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(module["subprocess"], "run", fake)
    args = (tmp_path, "milb", "2025-01", ["milb", "--seasons", "2025"], {"version": "a"})
    with pytest.raises(RuntimeError, match="failed"):
        execute(*args)
    accepted = execute(*args)
    assert execute(*args) == accepted
    assert len(calls) == 2
    flat = tmp_path / "training/acquisition/milb/2025-01.record.json"
    assert json.loads(flat.read_text())["requested_end"] == "2025-01-31"
    attempts = list((tmp_path / "training/acquisition/milb/2025-01/attempts").iterdir())
    assert len(attempts) == 2
    assert any((path / "stderr.txt").read_text() == "interrupted source response" for path in attempts)
    (tmp_path / "milb/snapshots/milb-test/data.json").write_text("corrupted")
    execute(*args)
    assert len(calls) == 3
    assert len(list((tmp_path / "training/acquisition/milb/2025-01/attempts").iterdir())) == 3


def test_reuse_rejects_missing_raw_payload(tmp_path, monkeypatch):
    module = runpy.run_path(str(SCRIPT))
    execute = module["execute_batch"]
    execute.__globals__["verified_command_scope"] = lambda *args, **kwargs: None
    calls = []

    def fake(command, *, cwd, stdout, stderr, check):
        calls.append(command)
        snapshot = tmp_path / "milb/snapshots/milb-raw"
        snapshot.mkdir(parents=True, exist_ok=True)
        artifact = snapshot / "data.json"; artifact.write_text("[]")
        manifest = {"snapshot_id": "milb-raw", "incomplete_count": 0, "quarantine_count": 0,
                    "completeness_status": "complete",
                    "source_lineages": raw_lineage(tmp_path),
                    "artifacts": [{"path": str(artifact.relative_to(tmp_path)),
                                   "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest()}]}
        (snapshot / "manifest.json").write_text(json.dumps(manifest))
        stdout.write(json.dumps({"snapshot_id": "milb-raw"}))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(module["subprocess"], "run", fake)
    args = (tmp_path, "milb", "2025-01", ["milb", "--seasons", "2025"], {"version": "a"})
    execute(*args)
    report = json.loads((tmp_path / "milb/snapshots/milb-raw/manifest.json").read_text())
    raw = ImmutableRawStore(tmp_path).load(report["source_lineages"][0]["metadata_path"])
    (tmp_path / raw.payload_path).unlink()
    execute(*args)
    assert len(calls) == 2


@pytest.mark.parametrize("season", [2025, 2020])
def test_annual_coverage_requires_real_complete_denominators(tmp_path, season):
    module = runpy.run_path(str(SCRIPT))
    verify = module["verified_annual_coverage"]
    coverage = [{"season": season, "organization_id": f"org:{index}",
                 "level_id": "AAA", "season_window_complete": True}
                for index in range(30)]
    if season == 2020:
        for row in coverage:
            row.update(state="structurally_unavailable",
                       no_play_evidence={"state": "structurally_unavailable"},
                       eligible_game_denominator=0, observed_game_denominator=0)
    else:
        for row in coverage:
            row.update(state="observed", expected_team_game_count=10,
                       observed_team_game_count=10, roster_expected_team_count=1,
                       roster_observed_team_count=1, partial_game_count=0,
                       quarantine_count=0, season_outcome_complete=True)
    path = tmp_path / "coverage.json"; path.write_text(json.dumps(coverage))
    team_path = tmp_path / "team.parquet"
    pq.write_table(pa.Table.from_pylist([
        {"organization_id": f"org:{index}", "season": season, "canonical_level": "AAA"}
        for index in range(30)
    ]), team_path)
    manifest = {"completeness_status": "complete", "artifacts": [
        {"path": "coverage.json"}, {"path": "team.parquet", "table": "team"},
    ]}
    verify(tmp_path, manifest, season=season)
    coverage[0]["season_window_complete"] = False
    path.write_text(json.dumps(coverage))
    with pytest.raises(ValueError, match="complete organization-level"):
        verify(tmp_path, manifest, season=season)


def test_annual_batch_preserves_rejected_coverage_attempt_without_flat_record(tmp_path, monkeypatch):
    module = runpy.run_path(str(SCRIPT))
    execute = module["execute_batch"]
    execute.__globals__["verified_command_scope"] = lambda *args, **kwargs: None

    def fake(command, *, cwd, stdout, stderr, check):
        snapshot = tmp_path / "milb/snapshots/milb-incomplete-annual"
        snapshot.mkdir(parents=True)
        coverage = snapshot / "coverage.json"
        coverage.write_text(json.dumps([{
            "season": 2025, "organization_id": "org:1", "season_window_complete": False,
            "state": "partial",
        }]))
        manifest = {
            "snapshot_id": "milb-incomplete-annual", "completeness_status": "incomplete",
            "incomplete_count": 0, "quarantine_count": 0,
            "source_lineages": raw_lineage(tmp_path),
            "artifacts": [{"path": str(coverage.relative_to(tmp_path)),
                           "sha256": hashlib.sha256(coverage.read_bytes()).hexdigest()}],
        }
        (snapshot / "manifest.json").write_text(json.dumps(manifest))
        stdout.write(json.dumps({"snapshot_id": manifest["snapshot_id"]}))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(module["subprocess"], "run", fake)
    with pytest.raises(RuntimeError, match="evidence validation failed"):
        execute(tmp_path, "milb", "2025-annual", ["milb", "--seasons", "2025"], {"v": "1"})
    records = list((tmp_path / "training/acquisition/milb/2025-annual/attempts").glob("*/record.json"))
    assert len(records) == 1
    assert json.loads(records[0].read_text())["outcome"] == "invalid_evidence"
    assert not (tmp_path / "training/acquisition/milb/2025-annual.record.json").exists()


def test_exact_milb_command_scope_binds_dates_levels_and_identity_inputs(tmp_path):
    module = runpy.run_path(str(SCRIPT))
    verify = module["verified_command_scope"]
    inputs = {}
    for flag, name in (("--affiliations", "affiliations.json"),
                       ("--organizations", "organizations.json"),
                       ("--historical-level-config", "levels.json")):
        path = tmp_path / name; path.write_text("[]")
        inputs[flag] = path
    args = ["milb", "--seasons", "2025", "--cutoff", "2025-12-31",
            "--start-date", "2025-07-01", "--end-date", "2025-07-31",
            "--sport-ids", "11,12,13,14,16"]
    for flag, path in inputs.items():
        args.extend([flag, str(path)])
    kinds = {"--affiliations": "accepted_affiliations",
             "--organizations": "accepted_organizations",
             "--historical-level-config": "historical_level_mapping"}
    manifest = {"request_scope": {
        "seasons": [2025], "cutoff": "2025-12-31", "start_date": "2025-07-01",
        "end_date": "2025-07-31", "sport_ids": [11, 12, 13, 14, 16],
        "team_ids": None, "game_pks": None, "include_rosters": True,
        "identity_inputs": [{"kind": kinds[flag], "path": str(path.resolve()),
                             "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                            for flag, path in inputs.items()],
    }}
    verify(tmp_path, manifest, lane="milb", args=args)
    manifest["request_scope"]["sport_ids"] = [11]
    with pytest.raises(ValueError, match="scope differs"):
        verify(tmp_path, manifest, lane="milb", args=args)


def test_actual_bounded_july_pilot_cannot_be_reused_as_annual(tmp_path, monkeypatch):
    module = runpy.run_path(str(SCRIPT))
    execute = module["execute_batch"]
    actual = json.loads((Path(__file__).resolve().parents[2] /
        "var/mlb-platform/milb/snapshots/milb-2025-2025-1eef96adedc510d4/manifest.json").read_text())
    args = ["milb", "--seasons", "2025", "--cutoff", "2025-12-31",
            "--historical-level-config", "config/identity_mappings.t18.v1.json",
            "--sport-ids", "11,12,13,14,16", "--affiliations", "/tmp/affiliations.json",
            "--organizations", "/tmp/organizations.json", "--source-registry", "config/sources.yaml",
            "--offline"]
    command = [module["sys"].executable, "-m", "baseball_app", "ingest", *args,
               "--root", str(tmp_path)]
    current = tmp_path / "training/acquisition/milb/2025-annual/CURRENT.json"
    current.parent.mkdir(parents=True)
    current.write_text(json.dumps({"command": command, "contracts": {"v": "1"},
                                   "exit_code": 0, "source_complete": True,
                                   "manifest_path": "bounded.json", "manifest_sha256": "a" * 64}))
    execute.__globals__["verified_manifest"] = lambda *a, **k: actual
    called = []
    monkeypatch.setattr(module["subprocess"], "run", lambda *a, **k: (
        called.append(True) or SimpleNamespace(returncode=9)))
    with pytest.raises(RuntimeError, match="failed"):
        execute(tmp_path, "milb", "2025-annual", args, {"v": "1"})
    assert called == [True]


def test_milb_driver_cannot_start_while_mlb_worker_holds_lock(tmp_path, monkeypatch):
    module = runpy.run_path(str(SCRIPT))
    monkeypatch.setattr(module["sys"], "argv", [str(SCRIPT), "--seasons", "2025", "--run", "--root", str(tmp_path)])
    monkeypatch.setattr(module["subprocess"], "run", lambda *args, **kwargs: pytest.fail("second worker started"))
    with WriterLock(tmp_path, "mlb_ingest"):
        with pytest.raises(LockUnavailableError):
            module["main"]()
    assert not (tmp_path / "locks/t18_acquisition.lock").exists()
