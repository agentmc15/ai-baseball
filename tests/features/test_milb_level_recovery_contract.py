"""Independent consumer regression gate for T18's dated MiLB level contract.

The portable fixtures below preserve the reviewed 2023 shape: StatsAPI's
source evidence distinguishes Complex/DSL while the authenticated identity
registry admits their parent ``Rookie`` level.  The raw-source bindings and
hashes are recorded in the companion evidence report.
"""

from __future__ import annotations

import json
import importlib.util
import hashlib
from datetime import date
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from baseball_app.training_readiness_audit import (
    TrainingReadinessAuditError,
    _Context,
    _verify_annual_sources,
    _verify_identity,
)
from baseball_core.identity import Affiliation, AffiliationRegistry, stable_internal_id
from baseball_core.storage import ImmutableRawStore
from baseball_forecast.annual_rollup import assemble_milb_full_season
from milb_engine.ingest import _coverage
from milb_engine.statsapi_milb import discover_teams, normalize_game, normalize_roster, schedule_games


def _fixture_module(name: str, relative: str):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[1] / relative)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_ANNUAL_FIXTURES = _fixture_module("annual_assembly_fixtures", "features/test_milb_annual_assembly.py")
_annual_fixture = _ANNUAL_FIXTURES._annual_fixture
_sha = _ANNUAL_FIXTURES._sha
_write_json = _ANNUAL_FIXTURES._write_json
_RECOVERY_FIXTURES = _fixture_module(
    "milb_level_recovery_fixture", "features/milb_level_recovery_fixture.py")
_build_audit_valid_level_fixture = _RECOVERY_FIXTURES.build_audit_valid_level_fixture


def _game() -> tuple[dict, dict]:
    batting = {"atBats": 2, "hits": 1, "homeRuns": 0, "baseOnBalls": 0, "strikeOuts": 1,
               "sacFlies": 0, "totalBases": 1}
    pitching = {"inningsPitched": "1.0", "battersFaced": 3, "hits": 1, "runs": 0,
                "earnedRuns": 0, "baseOnBalls": 0, "strikeOuts": 1, "homeRuns": 0}
    player = {"person": {"id": 101, "fullName": "Fixture"}, "stats": {"batting": batting, "pitching": pitching}}
    return ({"gamePk": 77, "season": "2025", "officialDate": "2025-07-01", "gameType": "R",
             "sport": {"id": 16}, "status": {"abstractGameState": "Final", "detailedState": "Final"},
             "teams": {"away": {"team": {"id": 10}}, "home": {"team": {"id": 20}}}},
            {"teams": {side: {"teamStats": {"batting": batting, "pitching": pitching},
                              "players": {"ID101": player}}
                       for side in ("away", "home")}})


_SEASON = 2025
_SOURCE_BACKED_2023 = {
    "root": "var/mlb-platform",
    "snapshot": "milb/snapshots/milb-2023-2023-6d61021b88bfdd55",
    "snapshot_manifest_sha256": "b0bd9bbea2bcf48d14337ca5a3392e5aa958829468629954eac812f15f75f706",
    "team_parquet_sha256": "899fb32bcf4d4e4f9c0544c6f12cd5934193590fe0a1a6764ec7611140c0cce1",
    "identity_affiliations_sha256": "040dbe7160bad0ceb41cf04f6197c299f964ee7f801086eca6739f04699b1ef0",
    "schedule": {"metadata_path": "raw/mlb_statsapi/2026/09/06/92/9292976be9bcb829cf94b8e0db54bd0549b814bafc495d80632d6395a5e9d683.251687873135ee7de7ba.json",
                 "payload_sha256": "9292976be9bcb829cf94b8e0db54bd0549b814bafc495d80632d6395a5e9d683"},
    "complex": {"game_pk": 742810, "source_team_ids": (2003, 474),
                "metadata_path": "raw/mlb_statsapi/2026/09/06/d7/d75ddec5f23648a8e3ca3efbc3c63bfcb329666cccf3a20fd44c049ead3d99da.d71d84c8dc071cf3a427.json",
                "payload_sha256": "d75ddec5f23648a8e3ca3efbc3c63bfcb329666cccf3a20fd44c049ead3d99da"},
    "dsl": {"game_pk": 740962, "source_team_ids": (615, 632),
            "metadata_path": "raw/mlb_statsapi/2026/09/06/38/38915f384968da8cabc212afc7cd6eabf58b7e70aa504a716d3cfd5d6e5b87ae.043545fb5e868a544ec4.json",
            "payload_sha256": "38915f384968da8cabc212afc7cd6eabf58b7e70aa504a716d3cfd5d6e5b87ae"},
}


def _payload(store: ImmutableRawStore, binding: dict) -> bytes:
    artifact = store.load(binding["metadata_path"])
    assert artifact.payload_sha256 == binding["payload_sha256"]
    return store.read(artifact)


def _rewrite_parquet(path: Path, rows: list[dict]) -> None:
    pq.write_table(pa.Table.from_pylist(rows), path)


def _update_artifact_manifest(path: Path, table: str) -> None:
    manifest_path = path.parent / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    row = next(item for item in manifest["artifacts"] if item.get("table") == table)
    row.update(sha256=_sha(path), row_count=len(pq.read_table(path)))
    _write_json(manifest_path, manifest)


def _broad_rookie_annual_fixture(root: Path) -> tuple[Path, Path, Path]:
    """Turn two real-shaped source classifications into broad-Rookie identity rows."""
    identity, mapping, annual_record = _annual_fixture(root)
    affiliation_path = root / "identity/snapshots/identity-fixture/affiliations.json"
    affiliations = json.loads(affiliation_path.read_text())
    for row in affiliations:
        if row["team_id"] in {"team-0", "team-1"}:
            row["level_id"] = "Rookie"
    _write_json(affiliation_path, affiliations)
    identity_manifest = json.loads(identity.read_text())
    identity_manifest["artifacts"][0]["sha256"] = _sha(affiliation_path)
    _write_json(identity, identity_manifest)

    snapshot = root / "milb/snapshots/full-2025"
    team_path = snapshot / "team.parquet"
    teams = pq.read_table(team_path).to_pylist()
    for row in teams:
        if row["team_id"] == "team-0":
            row.update(canonical_level="Complex", sport_id=16,
                       source_classification="Rookie",
                       league_name="Arizona Complex League",
                       team_name="ACL Fixture")
        elif row["team_id"] == "team-1":
            row.update(canonical_level="DSL", sport_id=16,
                       source_classification="Rookie",
                       league_name="Dominican Summer League",
                       team_name="DSL Fixture")
    _rewrite_parquet(team_path, teams)
    _update_artifact_manifest(team_path, "team")

    team_game_path = snapshot / "team_game.parquet"
    team_games = pq.read_table(team_game_path).to_pylist()
    for row in team_games:
        if row["team_id"] == "team-0":
            row.update(organization_id="org-00", season=_SEASON, level_id="Complex")
        elif row["team_id"] == "team-1":
            row.update(organization_id="org-01", season=_SEASON, level_id="DSL")
        else:
            row.update(organization_id=f"org-{int(row['team_id'].split('-')[1]):02d}",
                       season=_SEASON, level_id="AAA")
    _rewrite_parquet(team_game_path, team_games)
    _update_artifact_manifest(team_game_path, "team_game")

    coverage_path = snapshot / "coverage.json"
    coverage = json.loads(coverage_path.read_text())
    coverage[0]["level_id"] = "Complex"
    coverage[1]["level_id"] = "DSL"
    _write_json(coverage_path, coverage)
    manifest_path = snapshot / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    coverage_ref = next(item for item in manifest["artifacts"] if item["path"].endswith("coverage.json"))
    coverage_ref.update(sha256=_sha(coverage_path), row_count=len(coverage))
    _write_json(manifest_path, manifest)
    annual = json.loads(annual_record.read_text())
    annual["manifest_sha256"] = _sha(manifest_path)
    _write_json(annual_record, annual)
    return identity, mapping, annual_record


def test_authenticated_pinned_2023_broad_rookie_identity_preserves_source_backed_subtypes():
    """Authenticate the actual reviewed source inputs before relying on portable consumers."""
    repository = Path(__file__).resolve().parents[2]
    root = repository / _SOURCE_BACKED_2023["root"]
    snapshot = root / _SOURCE_BACKED_2023["snapshot"]
    affiliations_path = root / "identity/snapshots/identity-2023-26f60117102d1269/affiliations.json"
    required = [snapshot / "manifest.json", snapshot / "team.parquet", affiliations_path]
    required += [root / binding["metadata_path"] for binding in _SOURCE_BACKED_2023.values()
                 if isinstance(binding, dict) and "metadata_path" in binding]
    if not all(path.is_file() for path in required):
        pytest.skip("immutable 2023 source-backed level evidence is not present")
    assert hashlib.sha256((snapshot / "manifest.json").read_bytes()).hexdigest() == _SOURCE_BACKED_2023["snapshot_manifest_sha256"]
    assert hashlib.sha256((snapshot / "team.parquet").read_bytes()).hexdigest() == _SOURCE_BACKED_2023["team_parquet_sha256"]
    assert hashlib.sha256(affiliations_path.read_bytes()).hexdigest() == _SOURCE_BACKED_2023["identity_affiliations_sha256"]
    affiliations = json.loads(affiliations_path.read_text())
    registry = AffiliationRegistry(Affiliation.model_validate(row) for row in affiliations)
    teams = {row["source_team_id"]: row for row in pq.read_table(snapshot / "team.parquet").to_pylist()}
    store = ImmutableRawStore(root)
    schedule_rows = schedule_games(_payload(store, _SOURCE_BACKED_2023["schedule"]),
                                   expected_start=date(2023, 6, 1), expected_end=date(2023, 6, 30), sport_id=16)
    schedules = {row["gamePk"]: row for row in schedule_rows}
    for level in ("complex", "dsl"):
        binding = _SOURCE_BACKED_2023[level]
        team_index = {str(source_id): teams[str(source_id)] for source_id in binding["source_team_ids"]}
        assert {row["canonical_level"] for row in team_index.values()} == {"Complex" if level == "complex" else "DSL"}
        assert {registry.at(row["team_id"], date(2023, 6, 15)).level_id for row in team_index.values()} == {"Rookie"}
        normalized = normalize_game(schedules[binding["game_pk"]], _payload(store, binding),
                                    team_index=team_index, artifact={"metadata_path": binding["metadata_path"]},
                                    affiliation_registry=registry)
        assert {row["level_id"] for row in normalized["team_game"]} == {"Complex" if level == "complex" else "DSL"}


def test_authenticated_identity_boundary_rejects_invented_date_split(tmp_path):
    """Raw team normalization authenticates full-season, not invented split, rows."""
    identity, _mapping, annual_record = _broad_rookie_annual_fixture(tmp_path)
    repository = Path(__file__).resolve().parents[2]
    _build_audit_valid_level_fixture(
        tmp_path, identity_path=identity, annual_record_path=annual_record,
        repository_root=repository,
    )
    context = _Context(tmp_path, repository)

    # The existing admitted full-source fixture passes the audit's real identity
    # authentication boundary before its affiliation artifact is altered.
    _verify_identity(context, identity, expected_sha256=_sha(identity), season=_SEASON)

    affiliations_path = identity.parent / "affiliations.json"
    affiliations = json.loads(affiliations_path.read_text())
    full_year = affiliations[0]
    assert full_year["valid_from"] == f"{_SEASON}-01-01"
    assert full_year["valid_through"] == f"{_SEASON}-12-31"
    invented_split = [
        {**full_year, "valid_through": f"{_SEASON}-06-30"},
        {**full_year, "valid_from": f"{_SEASON}-07-01"},
        *affiliations[1:],
    ]
    _write_json(affiliations_path, invented_split)

    # Keep artifact and manifest digests internally consistent. The rejection
    # must come from the raw-normalization affiliation comparison, not hashing.
    identity_manifest = json.loads(identity.read_text())
    affiliation_artifact = next(
        row for row in identity_manifest["artifacts"]
        if Path(row["path"]).name == "affiliations.json"
    )
    affiliation_artifact.update(sha256=_sha(affiliations_path), row_count=len(invented_split))
    _write_json(identity, identity_manifest)

    with pytest.raises(
        TrainingReadinessAuditError,
        match="canonical identity affiliations differ from raw team normalization",
    ):
        _verify_identity(context, identity, expected_sha256=_sha(identity), season=_SEASON)


def test_assemble_preserves_source_backed_complex_and_dsl_over_broad_rookie_identity(tmp_path):
    """Real annual assembly must not reject refined 2023-style result dimensions."""
    identity, mapping, annual_record = _broad_rookie_annual_fixture(tmp_path)
    result = assemble_milb_full_season(tmp_path, season=_SEASON, identity_manifest=identity,
                                       identity_mapping=mapping, annual_record=annual_record, publish=True)
    assert result["state"] == "observed"
    assert set(result["observed_levels"]) == {"AAA", "Complex", "DSL"}


def test_readiness_consumer_accepts_assembled_source_refined_level_denominator(tmp_path):
    """The audit consumer must use the same refinement as annual assembly."""
    identity, mapping, annual_record = _broad_rookie_annual_fixture(tmp_path)
    mapping = _build_audit_valid_level_fixture(
        tmp_path, identity_path=identity, annual_record_path=annual_record,
        repository_root=Path(__file__).resolve().parents[2],
    )
    assemble_milb_full_season(tmp_path, season=_SEASON, identity_manifest=identity,
                              identity_mapping=mapping, annual_record=annual_record, publish=True)
    annual = tmp_path / "training/annual/milb/2025/manifest.json"
    _verify_annual_sources(_Context(tmp_path, Path(__file__).resolve().parents[2]), (annual,))


def test_registry_gap_quarantines_roster_instead_of_publishing_later_identity():
    team_id = stable_internal_id("team", "mlb_statsapi", 501)
    team = {"team_id": team_id, "source_team_id": "501", "organization_id": "org-later",
            "season": _SEASON, "sport_id": 16, "team_name": "DSL Fixture",
            "source_classification": "Rookie", "league_name": "Dominican Summer League",
            "canonical_level": "DSL", "affiliation_basis": "effective_registry"}
    registry = AffiliationRegistry([Affiliation(team_id=team_id, organization_id="org-later", level_id="AA",
        league_id="fixture", valid_from=date(_SEASON, 7, 16), valid_through=date(_SEASON, 12, 31),
        source_id="mlb_statsapi", source_revision="fixture")])
    rows, quarantine = normalize_roster({"roster": [{"person": {"id": 1, "fullName": "Fixture"}}]},
        team=team, season=_SEASON, artifact={"metadata_path": "fixture/roster.json"},
        observed_on=date(_SEASON, 7, 1), affiliation_registry=registry)
    assert rows == []
    assert {row["reason"] for row in quarantine} == {"missing_dated_affiliation"}


def test_source_parent_registry_gap_cannot_publish_game_or_observed_coverage():
    source_ids = (511, 512)
    registry = AffiliationRegistry([Affiliation(
        team_id=stable_internal_id("team", "mlb_statsapi", source_id), organization_id=f"org-later-{source_id}",
        level_id="AA", league_id="fixture", valid_from=date(_SEASON, 7, 16),
        valid_through=date(_SEASON, 12, 31), source_id="mlb_statsapi", source_revision="fixture",
    ) for source_id in source_ids])
    payload = {"totalItems": 2, "teams": [
        {"id": source_id, "name": f"DSL Fixture {source_id}", "parentOrgId": source_id,
         "sport": {"id": 16, "name": "Rookie"}, "league": {"id": 1, "name": "Dominican Summer League"}}
        for source_id in source_ids
    ]}
    teams, discovery_quarantine = discover_teams(payload, season=_SEASON, sport_id=16,
        affiliation_registry=registry, observed_on=date(_SEASON, 7, 1), known_organization_ids=set(source_ids))
    assert not discovery_quarantine and {row["affiliation_basis"] for row in teams} == {"verified_source_parent_org"}
    schedule, boxscore = _game()
    schedule.update(gamePk=990001, officialDate="2025-07-01", sport={"id": 16})
    schedule["teams"]["away"]["team"]["id"], schedule["teams"]["home"]["team"]["id"] = source_ids
    normalized = normalize_game(schedule, boxscore, team_index={row["source_team_id"]: row for row in teams},
                                artifact={"metadata_path": "fixture/box.json"}, affiliation_registry=registry)
    assert normalized["game"] == normalized["team_game"] == []
    assert {row["reason"] for row in normalized["quarantine"]} == {"missing_dated_affiliation"}
    coverage = _coverage(seasons=(_SEASON,), teams=teams, games=normalized["game"],
        team_games=normalized["team_game"], roster_responses=set(), scheduled_games=[schedule],
        requested_levels={"DSL"}, quarantine=normalized["quarantine"], include_rosters=False,
        start_date=None, end_date=None, cutoff=date(_SEASON, 12, 31), affiliation_registry=registry)
    assert all(row["state"] != "observed" for row in coverage if row["organization_id"] is not None)


@pytest.mark.parametrize("registry_kind", ("explicit_empty", "unrelated_team"))
def test_supplied_registry_team_omission_fails_roster_game_and_coverage_closed(registry_kind):
    source_ids = (521, 522)
    periods = []
    if registry_kind == "unrelated_team":
        periods.append(Affiliation(
            team_id=stable_internal_id("team", "mlb_statsapi", 599),
            organization_id="org-unrelated", level_id="AA", league_id="fixture",
            valid_from=date(_SEASON, 1, 1), valid_through=date(_SEASON, 12, 31),
            source_id="mlb_statsapi", source_revision="fixture",
        ))
    registry = AffiliationRegistry(periods)
    payload = {"totalItems": 2, "teams": [
        {"id": source_id, "name": f"DSL Fixture {source_id}", "parentOrgId": source_id,
         "sport": {"id": 16, "name": "Rookie"},
         "league": {"id": 1, "name": "Dominican Summer League"}}
        for source_id in source_ids
    ]}
    teams, discovery_quarantine = discover_teams(
        payload, season=_SEASON, sport_id=16, affiliation_registry=registry,
        observed_on=date(_SEASON, 7, 1), known_organization_ids=set(source_ids),
    )
    assert not discovery_quarantine
    assert {row["affiliation_basis"] for row in teams} == {"verified_source_parent_org"}

    for team in teams:
        roster, roster_quarantine = normalize_roster(
            {"roster": [{"person": {"id": 1, "fullName": "Fixture"}}]},
            team=team, season=_SEASON, artifact={"metadata_path": "fixture/roster.json"},
            observed_on=date(_SEASON, 7, 1), affiliation_registry=registry,
        )
        assert roster == []
        assert {row["reason"] for row in roster_quarantine} == {"missing_dated_affiliation"}

    schedule, boxscore = _game()
    schedule.update(gamePk=990002, officialDate="2025-07-01", sport={"id": 16})
    schedule["teams"]["away"]["team"]["id"], schedule["teams"]["home"]["team"]["id"] = source_ids
    normalized = normalize_game(
        schedule, boxscore, team_index={row["source_team_id"]: row for row in teams},
        artifact={"metadata_path": "fixture/box.json"}, affiliation_registry=registry,
    )
    for table in ("game", "team_game", "player_game_batting", "player_game_pitching", "population"):
        assert normalized[table] == []
    assert len(normalized["quarantine"]) == 2
    assert {row["reason"] for row in normalized["quarantine"]} == {"missing_dated_affiliation"}

    coverage = _coverage(
        seasons=(_SEASON,), teams=teams, games=normalized["game"],
        team_games=normalized["team_game"], roster_responses=set(), scheduled_games=[schedule],
        requested_levels={"DSL"}, quarantine=normalized["quarantine"], include_rosters=False,
        start_date=None, end_date=None, cutoff=date(_SEASON, 12, 31),
        affiliation_registry=registry,
    )
    relevant = [row for row in coverage if row["organization_id"] is not None]
    assert len(relevant) == 2
    assert all(row["state"] == "partial"
               and row["observed_team_game_count"] == 0
               and row["unresolved_expected_team_game_count"] == 1
               for row in relevant)


def test_no_registry_preserves_verified_source_parent_observations():
    source_ids = (531, 532)
    payload = {"totalItems": 2, "teams": [
        {"id": source_id, "name": f"DSL Fixture {source_id}", "parentOrgId": source_id,
         "sport": {"id": 16, "name": "Rookie"},
         "league": {"id": 1, "name": "Dominican Summer League"}}
        for source_id in source_ids
    ]}
    teams, discovery_quarantine = discover_teams(
        payload, season=_SEASON, sport_id=16, observed_on=date(_SEASON, 7, 1),
        known_organization_ids=set(source_ids),
    )
    assert not discovery_quarantine
    assert {row["affiliation_basis"] for row in teams} == {"verified_source_parent_org"}

    roster, roster_quarantine = normalize_roster(
        {"roster": [{"person": {"id": 1, "fullName": "Fixture"}}]},
        team=teams[0], season=_SEASON, artifact={"metadata_path": "fixture/roster.json"},
        observed_on=date(_SEASON, 7, 1),
    )
    assert roster and not roster_quarantine

    schedule, boxscore = _game()
    schedule.update(gamePk=990003, officialDate="2025-07-01", sport={"id": 16})
    schedule["teams"]["away"]["team"]["id"], schedule["teams"]["home"]["team"]["id"] = source_ids
    normalized = normalize_game(
        schedule, boxscore, team_index={row["source_team_id"]: row for row in teams},
        artifact={"metadata_path": "fixture/box.json"},
    )
    assert normalized["game"] and normalized["team_game"] and normalized["population"]
    assert not normalized["quarantine"]
    coverage = _coverage(
        seasons=(_SEASON,), teams=teams, games=normalized["game"],
        team_games=normalized["team_game"], roster_responses=set(), scheduled_games=[schedule],
        requested_levels={"DSL"}, quarantine=[], include_rosters=False,
        start_date=None, end_date=None, cutoff=date(_SEASON, 12, 31),
    )
    relevant = [row for row in coverage if row["organization_id"] is not None]
    assert len(relevant) == 2
    assert all(row["state"] == "observed"
               and row["unresolved_expected_team_game_count"] == 0 for row in relevant)


@pytest.mark.parametrize("counter", (
    "unexpected_observed_team_game_count",
    "missing_canonical_game_count",
    "unresolved_expected_team_game_count",
))
def test_annual_assembly_rejects_each_nonzero_coverage_failure_counter(tmp_path, counter):
    identity, mapping, annual_record = _annual_fixture(tmp_path)
    coverage_path = tmp_path / "milb/snapshots/full-2025/coverage.json"
    coverage = json.loads(coverage_path.read_text())
    coverage[0][counter] = 1
    _write_json(coverage_path, coverage)
    manifest_path = coverage_path.parent / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    ref = next(row for row in manifest["artifacts"] if row["path"].endswith("coverage.json"))
    ref.update(sha256=_sha(coverage_path), row_count=len(coverage))
    _write_json(manifest_path, manifest)
    record = json.loads(annual_record.read_text())
    record["manifest_sha256"] = _sha(manifest_path)
    _write_json(annual_record, record)
    with pytest.raises(ValueError, match="incomplete game, roster, or outcome denominator"):
        assemble_milb_full_season(tmp_path, season=_SEASON, identity_manifest=identity,
                                  identity_mapping=mapping, annual_record=annual_record, publish=True)
