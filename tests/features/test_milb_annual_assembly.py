from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from baseball_core.storage import ImmutableRawStore
from baseball_forecast.annual_rollup import assemble_milb_full_season
from baseball_forecast.evaluation import Preregistration
from baseball_forecast.readiness import build_verified_readiness


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n")


def _annual_fixture(root: Path, *, pending_game: int = 777001):
    mapping = root / "identity_mapping.json"
    _write_json(mapping, {"fixture": True})
    organizations = [f"org-{i:02d}" for i in range(30)]
    affiliations = []
    for index, organization in enumerate(organizations):
        affiliations.extend([
            {"team_id": f"mlb-{index}", "organization_id": organization, "level_id": "MLB",
             "valid_from": "2025-01-01", "valid_through": "2025-12-31"},
            {"team_id": f"team-{index}", "organization_id": organization, "level_id": "AAA",
             "valid_from": "2025-01-01", "valid_through": "2025-12-31"},
        ])
    identity_dir = root / "identity/snapshots/identity-fixture"
    affiliation_path = identity_dir / "affiliations.json"
    _write_json(affiliation_path, affiliations)
    identity = {"provenance": "real", "target_season": 2025, "observed_mlb_organizations": 30,
                "artifacts": [{"path": str(affiliation_path.relative_to(root)),
                               "sha256": _sha(affiliation_path), "row_count": len(affiliations)}]}
    identity_path = identity_dir / "manifest.json"
    _write_json(identity_path, identity)

    store = ImmutableRawStore(root)
    schedule_lineages = []
    for month in range(1, 13):
        end = __import__("calendar").monthrange(2025, month)[1]
        start_date, end_date = f"2025-{month:02d}-01", f"2025-{month:02d}-{end:02d}"
        raw = store.put(source_id="mlb_statsapi", payload=json.dumps({"month": month}).encode(),
                        retrieved_at=datetime(2026, 9, month, tzinfo=timezone.utc),
                        source_revision=f"sha256:month-{month}",
                        request_url=f"https://statsapi.mlb.com/schedule/{month}",
                        content_type="application/json")
        source = {"metadata_path": raw.metadata_path, "payload_sha256": raw.payload_sha256,
                  "source_revision": raw.source_revision,
                  "request_scope": {"kind": "schedule", "season": 2025, "sport_id": 11,
                                      "start_date": start_date, "end_date": end_date}}
        lineage = {**source, "kind": "schedule", "payload_path": raw.payload_path,
                   "retrieved_at": raw.retrieved_at, "request_url": raw.request_url,
                   "source_id": raw.source_id, "byte_count": raw.byte_count,
                   "content_type": raw.content_type}
        schedule_lineages.append(lineage)
        snapshot = root / f"milb/snapshots/month-{month:02d}"
        artifact = snapshot / "coverage.json"
        _write_json(artifact, [])
        pending = ([{"game_pk": pending_game,
                     "reason": "lifecycle_successor_outside_requested_window",
                     "expected_successor_at": "2025-05-06T23:00:00Z",
                     "source_refs": [source]}] if month == 4 else [])
        manifest = {"snapshot_id": f"month-{month:02d}", "provenance": "real",
                    "source_vintage": "retrospective_archived_retrieval",
                    "completeness_status": "incomplete" if pending else "complete",
                    "incomplete_count": 0, "mismatch_count": 0, "quarantine_count": 0,
                    "lifecycle_pending_count": len(pending), "lifecycle_pending": pending,
                    "request_scope": {"seasons": [2025], "cutoff": "2025-12-31",
                                      "start_date": start_date, "end_date": end_date},
                    "schedule_windows": [{"start_date": start_date, "end_date": end_date}],
                    "source_lineages": [lineage],
                    "artifacts": [{"path": str(artifact.relative_to(root)), "sha256": _sha(artifact),
                                   "row_count": 0}]}
        manifest_path = snapshot / "manifest.json"
        _write_json(manifest_path, manifest)
        record = {"exit_code": 0, "outcome": "acquired_pending_lifecycle" if pending else "acquired",
                  "source_complete": not pending, "requested_start": start_date, "requested_end": end_date,
                  "snapshot_id": manifest["snapshot_id"], "manifest_path": str(manifest_path.relative_to(root)),
                  "manifest_sha256": _sha(manifest_path), "lifecycle_pending": pending,
                  "lifecycle_pending_count": len(pending)}
        _write_json(root / f"training/acquisition/milb/2025-{month:02d}.record.json", record)

    teams = [{"team_id": f"team-{i}", "organization_id": organization, "season": 2025,
              "canonical_level": "AAA"} for i, organization in enumerate(organizations)]
    games = []
    team_games = []
    for index in range(15):
        source_game = pending_game if index == 0 else 800000 + index
        game_id = f"game:mlb_statsapi:{source_game}"
        games.append({"source_game_id": str(source_game), "game_id": game_id, "official_date": "2025-05-06",
                      "game_type": "R", "is_complete": True, "is_partial": False, "is_no_play": False})
        team_games.extend([{"game_id": game_id, "team_id": f"team-{index * 2}"},
                           {"game_id": game_id, "team_id": f"team-{index * 2 + 1}"}])
    tables = {"team": teams, "game": games, "team_game": team_games,
              "player_game_batting": [{"game_id": games[0]["game_id"], "person_id": "b", "team_id": "team-0"}],
              "player_game_pitching": [{"game_id": games[0]["game_id"], "person_id": "p", "team_id": "team-1"}],
              "population": [{"person_id": f"person-{i}", "team_id": f"team-{i}", "season": 2025}
                             for i in range(30)]}
    annual_dir = root / "milb/snapshots/full-2025"
    artifacts = []
    for table, rows in tables.items():
        path = annual_dir / f"{table}.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.Table.from_pylist(rows), path)
        artifacts.append({"table": table, "path": str(path.relative_to(root)),
                          "sha256": _sha(path), "row_count": len(rows)})
    coverage = [{"organization_id": organization, "season": 2025, "level_id": "AAA",
                 "state": "observed", "season_window_complete": True, "season_outcome_complete": True,
                 "expected_team_game_count": 1, "observed_team_game_count": 1,
                 "roster_expected_team_count": 1, "roster_observed_team_count": 1,
                 "partial_game_count": 0, "quarantine_count": 0} for organization in organizations]
    coverage_path = annual_dir / "coverage.json"
    _write_json(coverage_path, coverage)
    artifacts.append({"path": str(coverage_path.relative_to(root)), "sha256": _sha(coverage_path),
                      "row_count": 30})
    annual_manifest = {"snapshot_id": "full-2025", "provenance": "real",
                       "completeness_status": "complete", "incomplete_count": 0,
                       "mismatch_count": 0, "quarantine_count": 0,
                       "lifecycle_pending_count": 0, "lifecycle_pending": [],
                       "request_scope": {"seasons": [2025], "cutoff": "2025-12-31",
                                         "start_date": None, "end_date": None,
                                         "identity_inputs": [{"kind": "historical_level_mapping",
                                                              "path": str(mapping.resolve()),
                                                              "sha256": _sha(mapping)}]},
                       "schedule_windows": [{"start_date": f"2025-{month:02d}-01",
                                             "end_date": f"2025-{month:02d}-{__import__('calendar').monthrange(2025, month)[1]:02d}"}
                                            for month in range(1, 13)],
                       "source_lineages": schedule_lineages, "artifacts": artifacts}
    annual_manifest_path = annual_dir / "manifest.json"
    _write_json(annual_manifest_path, annual_manifest)
    annual_record_path = root / "training/acquisition/milb/2025-annual.record.json"
    _write_json(annual_record_path, {"exit_code": 0, "outcome": "acquired", "source_complete": True,
                                    "command": ["python", "-m", "baseball_app", "ingest", "milb", "--offline"],
                                    "snapshot_id": "full-2025",
                                    "manifest_path": str(annual_manifest_path.relative_to(root)),
                                    "manifest_sha256": _sha(annual_manifest_path)})
    return identity_path, mapping, annual_record_path


def test_full_annual_replay_is_authoritative_and_resolves_pending_once(tmp_path):
    identity, mapping, annual_record = _annual_fixture(tmp_path)
    result = assemble_milb_full_season(tmp_path, season=2025, identity_manifest=identity,
                                       identity_mapping=mapping, annual_record=annual_record, publish=True)
    assert result["state"] == "observed"
    assert result["assembly_method"] == "milb_full_season_replay_v1"
    assert result["observed_months"] == list(range(1, 13))
    assert len(result["monthly_acquisition_records"]) == 12
    assert result["pending_resolution"] == [{"month": 4, "game_pk": 777001,
        "reason": "lifecycle_successor_outside_requested_window",
        "expected_successor_at": "2025-05-06T23:00:00Z",
        "source_refs": result["monthly_source_manifests"][3]["lifecycle_pending"][0]["source_refs"],
        "resolution": {"state": "annual_final", "game_id": "game:mlb_statsapi:777001"}}]
    assert all(row["path"].startswith("milb/snapshots/full-2025/") for row in result["artifacts"])
    assert result["organization_count"] == 30 and result["observed_levels"] == ["AAA"]
    prereg = Preregistration.model_validate_json(
        (Path(__file__).resolve().parents[2] / "config/evaluation/forecast_preregistration.v1.json").read_text())
    readiness = build_verified_readiness(
        preregistration=prereg,
        annual_manifests=(tmp_path / "training/annual/milb/2025/manifest.json",),
        feature_manifests=(), label_manifests=(), contract_manifests=(),
        generated_at=datetime(2026, 9, 5, tzinfo=timezone.utc),
        t17_handoff_sha256="a" * 64, source_config_sha256="b" * 64)
    assert readiness.annual_coverage[0].dataset == "milb"
    assert readiness.annual_coverage[0].regular_season_rows == 15


def test_missing_successor_or_forged_lineage_rejects(tmp_path):
    identity, mapping, annual_record = _annual_fixture(tmp_path)
    game_path = tmp_path / "milb/snapshots/full-2025/game.parquet"
    rows = pq.read_table(game_path).to_pylist()
    rows = [row for row in rows if row["source_game_id"] != "777001"]
    pq.write_table(pa.Table.from_pylist(rows), game_path)
    annual_path = tmp_path / "milb/snapshots/full-2025/manifest.json"
    annual = json.loads(annual_path.read_text())
    game_ref = next(row for row in annual["artifacts"] if row.get("table") == "game")
    game_ref.update(sha256=_sha(game_path), row_count=len(rows))
    _write_json(annual_path, annual)
    record = json.loads(annual_record.read_text()); record["manifest_sha256"] = _sha(annual_path)
    _write_json(annual_record, record)
    with pytest.raises(ValueError, match="full-season MiLB"):
        assemble_milb_full_season(tmp_path, season=2025, identity_manifest=identity,
                                  identity_mapping=mapping, annual_record=annual_record, publish=True)


def test_missing_org_or_level_coverage_rejects(tmp_path):
    identity, mapping, annual_record = _annual_fixture(tmp_path)
    coverage_path = tmp_path / "milb/snapshots/full-2025/coverage.json"
    coverage = json.loads(coverage_path.read_text()); coverage.pop()
    _write_json(coverage_path, coverage)
    annual_path = tmp_path / "milb/snapshots/full-2025/manifest.json"
    annual = json.loads(annual_path.read_text())
    ref = next(row for row in annual["artifacts"] if row["path"].endswith("coverage.json"))
    ref.update(sha256=_sha(coverage_path), row_count=len(coverage))
    _write_json(annual_path, annual)
    record = json.loads(annual_record.read_text()); record["manifest_sha256"] = _sha(annual_path)
    _write_json(annual_record, record)
    with pytest.raises(ValueError, match="organization or level coverage"):
        assemble_milb_full_season(tmp_path, season=2025, identity_manifest=identity,
                                  identity_mapping=mapping, annual_record=annual_record, publish=True)


def test_multi_hop_pending_chain_preserves_both_months_and_resolves_to_one_annual_game(tmp_path):
    identity, mapping, annual_record = _annual_fixture(tmp_path)
    may_manifest_path = tmp_path / "milb/snapshots/month-05/manifest.json"
    may_manifest = json.loads(may_manifest_path.read_text())
    lineage = may_manifest["source_lineages"][0]
    source_ref = {key: lineage[key] for key in
                  ("metadata_path", "payload_sha256", "source_revision", "request_scope")}
    may_pending = [{"game_pk": 777001,
                    "reason": "lifecycle_successor_outside_requested_window",
                    "expected_successor_at": "2025-06-06T23:00:00Z",
                    "source_refs": [source_ref]}]
    may_manifest.update(completeness_status="incomplete", lifecycle_pending_count=1,
                        lifecycle_pending=may_pending)
    _write_json(may_manifest_path, may_manifest)
    may_record_path = tmp_path / "training/acquisition/milb/2025-05.record.json"
    may_record = json.loads(may_record_path.read_text())
    may_record.update(outcome="acquired_pending_lifecycle", source_complete=False,
                      lifecycle_pending_count=1, lifecycle_pending=may_pending,
                      manifest_sha256=_sha(may_manifest_path))
    _write_json(may_record_path, may_record)

    game_path = tmp_path / "milb/snapshots/full-2025/game.parquet"
    games = pq.read_table(game_path).to_pylist()
    next(row for row in games if row["source_game_id"] == "777001")["official_date"] = "2025-06-06"
    pq.write_table(pa.Table.from_pylist(games), game_path)
    annual_manifest_path = tmp_path / "milb/snapshots/full-2025/manifest.json"
    annual_manifest = json.loads(annual_manifest_path.read_text())
    next(row for row in annual_manifest["artifacts"] if row.get("table") == "game")["sha256"] = _sha(game_path)
    _write_json(annual_manifest_path, annual_manifest)
    annual = json.loads(annual_record.read_text())
    annual["manifest_sha256"] = _sha(annual_manifest_path)
    _write_json(annual_record, annual)

    result = assemble_milb_full_season(tmp_path, season=2025, identity_manifest=identity,
                                       identity_mapping=mapping, annual_record=annual_record, publish=True)
    resolutions = [row for row in result["pending_resolution"] if row["game_pk"] == 777001]
    assert [(row["month"], row["expected_successor_at"]) for row in resolutions] == [
        (4, "2025-05-06T23:00:00Z"), (5, "2025-06-06T23:00:00Z")]
    assert {row["resolution"]["game_id"] for row in resolutions} == {"game:mlb_statsapi:777001"}
    assert resolutions[0]["source_refs"] != resolutions[1]["source_refs"]
    prereg = Preregistration.model_validate_json(
        (Path(__file__).resolve().parents[2] / "config/evaluation/forecast_preregistration.v1.json").read_text())
    readiness = build_verified_readiness(
        preregistration=prereg,
        annual_manifests=(tmp_path / "training/annual/milb/2025/manifest.json",),
        feature_manifests=(), label_manifests=(), contract_manifests=(),
        generated_at=datetime(2026, 9, 5, tzinfo=timezone.utc),
        t17_handoff_sha256="a" * 64, source_config_sha256="b" * 64)
    assert readiness.annual_coverage[0].state == "observed"


def test_same_month_duplicate_pending_game_rejects(tmp_path):
    identity, mapping, annual_record = _annual_fixture(tmp_path)
    manifest_path = tmp_path / "milb/snapshots/month-04/manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["lifecycle_pending"] *= 2
    manifest["lifecycle_pending_count"] = 2
    _write_json(manifest_path, manifest)
    record_path = tmp_path / "training/acquisition/milb/2025-04.record.json"
    record = json.loads(record_path.read_text())
    record.update(lifecycle_pending=manifest["lifecycle_pending"], lifecycle_pending_count=2,
                  manifest_sha256=_sha(manifest_path))
    _write_json(record_path, record)
    with pytest.raises(ValueError, match="repeats a game"):
        assemble_milb_full_season(tmp_path, season=2025, identity_manifest=identity,
                                  identity_mapping=mapping, annual_record=annual_record, publish=True)
