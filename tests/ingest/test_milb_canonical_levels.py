from __future__ import annotations

from collections import Counter
from datetime import date
import hashlib
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pyarrow.parquet as pq
import pytest

from baseball_core.identity import Affiliation, AffiliationRegistry, stable_internal_id
from baseball_core.storage import ImmutableRawStore
from baseball_core.transport import HttpResponse
from milb_engine.ingest import _apply_season_outcome_completeness, _coverage, run_milb_ingest
from milb_engine.statsapi_milb import (
    aggregate_player_seasons,
    canonical_level,
    discover_teams,
    normalize_game,
    normalize_roster,
    schedule_games,
)
from test_milb import _game
from test_milb_population import REGISTRY, _client


_REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
_REAL_ROOT = _REPOSITORY_ROOT / "var/mlb-platform"
_REAL_SNAPSHOT = _REAL_ROOT / "milb/snapshots/milb-2023-2023-6d61021b88bfdd55"
_REAL_MANIFEST_SHA256 = "b0bd9bbea2bcf48d14337ca5a3392e5aa958829468629954eac812f15f75f706"
_REAL_TEAM_SHA256 = "899fb32bcf4d4e4f9c0544c6f12cd5934193590fe0a1a6764ec7611140c0cce1"
_REAL_AFFILIATIONS = (
    _REAL_ROOT / "identity/snapshots/identity-2023-26f60117102d1269/affiliations.json"
)
_REAL_AFFILIATIONS_SHA256 = "040dbe7160bad0ceb41cf04f6197c299f964ee7f801086eca6739f04699b1ef0"
_REAL_BINDINGS = {
    "schedule": {
        "metadata_path": "raw/mlb_statsapi/2026/09/06/92/9292976be9bcb829cf94b8e0db54bd0549b814bafc495d80632d6395a5e9d683.251687873135ee7de7ba.json",
        "metadata_sha256": "654cf20b3bef7d05de1f7f41ec13993c84a2c0110d25c17f08d234b3c1e6b12a",
        "payload_path": "raw/mlb_statsapi/2026/09/06/92/9292976be9bcb829cf94b8e0db54bd0549b814bafc495d80632d6395a5e9d683.bin.gz",
        "payload_sha256": "9292976be9bcb829cf94b8e0db54bd0549b814bafc495d80632d6395a5e9d683",
        "compressed_payload_sha256": "c467e6e82ca0ae82e136f86bacb4496ad1a8efaa025f98f9ea937f5705e82c49",
        "request_scope": {"kind": "schedule", "season": 2023, "sport_id": 16,
                          "start_date": "2023-06-01", "end_date": "2023-06-30"},
    },
    "complex_boxscore": {
        "metadata_path": "raw/mlb_statsapi/2026/09/06/d7/d75ddec5f23648a8e3ca3efbc3c63bfcb329666cccf3a20fd44c049ead3d99da.d71d84c8dc071cf3a427.json",
        "metadata_sha256": "ba87cfb123f25ced596500fd8befbf260bd214889560aed92ccf4894f143448f",
        "payload_path": "raw/mlb_statsapi/2026/09/06/d7/d75ddec5f23648a8e3ca3efbc3c63bfcb329666cccf3a20fd44c049ead3d99da.bin.gz",
        "payload_sha256": "d75ddec5f23648a8e3ca3efbc3c63bfcb329666cccf3a20fd44c049ead3d99da",
        "compressed_payload_sha256": "8a094400d29ebe9672ed17668bb36af99a3cc661bb08338e78d890a6167eae2b",
        "request_scope": {"kind": "boxscore", "game_pk": 742810},
    },
    "dsl_boxscore": {
        "metadata_path": "raw/mlb_statsapi/2026/09/06/38/38915f384968da8cabc212afc7cd6eabf58b7e70aa504a716d3cfd5d6e5b87ae.043545fb5e868a544ec4.json",
        "metadata_sha256": "f63690a0215236c7f4c2743b37a5c373f5bc3325309bc59318e8f7e193066a1f",
        "payload_path": "raw/mlb_statsapi/2026/09/06/38/38915f384968da8cabc212afc7cd6eabf58b7e70aa504a716d3cfd5d6e5b87ae.bin.gz",
        "payload_sha256": "38915f384968da8cabc212afc7cd6eabf58b7e70aa504a716d3cfd5d6e5b87ae",
        "compressed_payload_sha256": "bb74edc5c8303ee952c3365d33cde0ef1001beccb1fb652a8015ab824bb2775b",
        "request_scope": {"kind": "boxscore", "game_pk": 740962},
    },
    "complex_roster": {
        "metadata_path": "raw/mlb_statsapi/2026/09/06/88/88f075112b71c379a516d34936cceef925830c3e9ebea107e88a1ebab13f0a73.1e99ffc14cdb628bd758.json",
        "metadata_sha256": "e1d108773f70c8aa207090ceb049c85b6371c8c5f8e2d4319f99e6fb74caa369",
        "payload_path": "raw/mlb_statsapi/2026/09/06/88/88f075112b71c379a516d34936cceef925830c3e9ebea107e88a1ebab13f0a73.bin.gz",
        "payload_sha256": "88f075112b71c379a516d34936cceef925830c3e9ebea107e88a1ebab13f0a73",
        "compressed_payload_sha256": "f3c42e2adb95be8ef8b0246b831edbc60e832773f0e7e1783d91e5311a2524d5",
        "request_scope": {"kind": "roster", "season": 2023, "source_team_id": 2003},
    },
    "dsl_roster": {
        "metadata_path": "raw/mlb_statsapi/2026/09/06/a4/a475bfb537807fce7e01b013281bbd230dd43cab6ff37bfb9d628d9a84cf3992.c072756559e5e0acc7b2.json",
        "metadata_sha256": "7f5259197f429f040946f6ca7cacda04b890a83f810d93a27e5319d8d4ca4e55",
        "payload_path": "raw/mlb_statsapi/2026/09/06/a4/a475bfb537807fce7e01b013281bbd230dd43cab6ff37bfb9d628d9a84cf3992.bin.gz",
        "payload_sha256": "a475bfb537807fce7e01b013281bbd230dd43cab6ff37bfb9d628d9a84cf3992",
        "compressed_payload_sha256": "0af615bd7eb56ddc34858244f8762da1730e6fd26907320d9e2294372e2e1351",
        "request_scope": {"kind": "roster", "season": 2023, "source_team_id": 615},
    },
}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _require_real_evidence() -> None:
    paths = [_REAL_SNAPSHOT / name for name in (
        "manifest.json", "team.parquet", "team_game.parquet",
        "player_season_batting.parquet", "player_season_pitching.parquet",
    )]
    paths.append(_REAL_AFFILIATIONS)
    for binding in _REAL_BINDINGS.values():
        paths.extend((_REAL_ROOT / binding["metadata_path"], _REAL_ROOT / binding["payload_path"]))
    if not all(path.is_file() for path in paths):
        pytest.skip("immutable 2023 canonical-level evidence is not present")


def _load_real_payload(store: ImmutableRawStore, binding: dict) -> bytes:
    metadata_path = _REAL_ROOT / binding["metadata_path"]
    payload_path = _REAL_ROOT / binding["payload_path"]
    assert _sha(metadata_path) == binding["metadata_sha256"]
    assert _sha(payload_path) == binding["compressed_payload_sha256"]
    artifact = store.load(binding["metadata_path"])
    assert artifact.payload_path == binding["payload_path"]
    assert artifact.payload_sha256 == binding["payload_sha256"]
    return store.read(artifact)


def _affiliation(*, team_id: str, organization_id: str, level_id: str,
                 valid_from: date, valid_through: date, revision: str) -> Affiliation:
    return Affiliation(
        team_id=team_id, organization_id=organization_id, level_id=level_id,
        league_id="fixture-league", valid_from=valid_from, valid_through=valid_through,
        source_id="mlb_statsapi", source_revision=revision,
    )


def _source_teams(level: str, source_ids: tuple[int, int]) -> dict:
    league = "Arizona Complex League" if level == "Complex" else "Dominican Summer League"
    prefix = "ACL" if level == "Complex" else "DSL"
    return {"totalItems": 2, "teams": [
        {"id": source_id, "name": f"{prefix} Fixture {index}",
         "sport": {"id": 16, "name": "Rookie"}, "league": {"id": 100, "name": league}}
        for index, source_id in enumerate(source_ids, start=1)
    ]}


def _normalized_fixture(level: str, source_ids: tuple[int, int], game_pk: int, *,
                        after_level: str = "Rookie",
                        discovered_on: date = date(2025, 7, 1)) -> dict:
    periods = []
    for source_id in source_ids:
        team_id = stable_internal_id("team", "mlb_statsapi", source_id)
        periods.extend([
            _affiliation(team_id=team_id, organization_id=f"org-{level.lower()}-before-{source_id}",
                         level_id="Rookie", valid_from=date(2025, 1, 1),
                         valid_through=date(2025, 7, 15), revision=f"{source_id}-before"),
            _affiliation(team_id=team_id, organization_id=f"org-{level.lower()}-after-{source_id}",
                         level_id=after_level, valid_from=date(2025, 7, 16),
                         valid_through=date(2025, 12, 31), revision=f"{source_id}-after"),
        ])
    registry = AffiliationRegistry(periods)
    teams, quarantine = discover_teams(
        _source_teams(level, source_ids), season=2025, sport_id=16,
        affiliation_registry=registry, observed_on=discovered_on,
    )
    assert quarantine == []
    schedule, boxscore = _game()
    schedule["gamePk"] = game_pk
    schedule["officialDate"] = "2025-08-01"
    schedule["sport"] = {"id": 16}
    schedule["teams"]["away"]["team"]["id"] = source_ids[0]
    schedule["teams"]["home"]["team"]["id"] = source_ids[1]
    team_index = {row["source_team_id"]: row for row in teams}
    normalized = normalize_game(
        schedule, boxscore, team_index=team_index, artifact={"metadata_path": "fixture/box.json"},
        affiliation_registry=registry,
    )
    roster, roster_quarantine = normalize_roster(
        {"roster": [{"person": {"id": game_pk, "fullName": "Roster Fixture"}}]},
        team=team_index[str(source_ids[0])], season=2025,
        artifact={"metadata_path": "fixture/roster.json"}, observed_on=date(2025, 8, 1),
        affiliation_registry=registry,
    )
    assert roster_quarantine == []
    return {"teams": teams, "schedule": schedule, "normalized": normalized,
            "roster": roster, "registry": registry}


_TRANSITION_TEAMS = (310, 320)
_TRANSITION_GAMES = ((880101, date(2025, 7, 1)), (880102, date(2025, 8, 1)))


class _TransitionNetwork:
    def __init__(self, *, missing_game_pk: int | None = None):
        self.missing_game_pk = missing_game_pk

    def request(self, method, url, *, headers, timeout_seconds):
        if "/teams?" in url:
            body = {"totalItems": 2, "teams": [
                {"id": source_id, "name": f"DSL Transition {source_id}",
                 "sport": {"id": 16, "name": "Rookie"},
                 "league": {"id": 130, "name": "Dominican Summer League"}}
                for source_id in _TRANSITION_TEAMS
            ]}
        elif "/schedule?" in url:
            query = parse_qs(urlparse(url).query)
            start = date.fromisoformat(query["startDate"][0])
            end = date.fromisoformat(query["endDate"][0])
            games = []
            for game_pk, official_date in _TRANSITION_GAMES:
                if start <= official_date <= end:
                    games.append({
                        "gamePk": game_pk, "season": "2025",
                        "officialDate": official_date.isoformat(), "gameType": "R",
                        "sport": {"id": 16},
                        "status": {"abstractGameState": "Final", "detailedState": "Final"},
                        "teams": {"away": {"team": {"id": _TRANSITION_TEAMS[0]}},
                                  "home": {"team": {"id": _TRANSITION_TEAMS[1]}}},
                    })
            body = {"totalGames": len(games), "dates": [
                {"date": game["officialDate"], "totalGames": 1, "games": [game]}
                for game in games
            ]}
        elif "/roster?" in url:
            source_team_id = next(source_id for source_id in _TRANSITION_TEAMS
                                  if f"/teams/{source_id}/" in url)
            body = {"roster": [{"person": {
                "id": 101 if source_team_id == _TRANSITION_TEAMS[0] else 102,
                "fullName": "Transition Roster Fixture",
            }}]}
        elif url.endswith("/boxscore"):
            game_pk = int(url.split("/")[-2])
            if game_pk == self.missing_game_pk:
                raise OSError("simulated missing transition boxscore")
            _, body = _game()
        else:
            raise AssertionError(url)
        encoded = json.dumps(body).encode()
        return HttpResponse(200, {"content-type": "application/json", "etag": "transition-v1",
                                  "content-length": str(len(encoded))}, encoded, url)


def _transition_identity(root: Path) -> tuple[Path, Path]:
    affiliations = root / "transition-affiliations.json"
    organizations = root / "transition-organizations.json"
    periods = []
    organization_rows = []
    for source_id in _TRANSITION_TEAMS:
        team_id = stable_internal_id("team", "mlb_statsapi", source_id)
        before, after = f"org-before-{source_id}", f"org-after-{source_id}"
        periods.extend([
            {"team_id": team_id, "organization_id": before, "level_id": "Rookie",
             "league_id": "fixture-league", "valid_from": "2025-01-01",
             "valid_through": "2025-07-15", "source_id": "mlb_statsapi",
             "source_revision": f"{source_id}-before"},
            {"team_id": team_id, "organization_id": after, "level_id": "AA",
             "league_id": "fixture-league", "valid_from": "2025-07-16",
             "valid_through": "2025-12-31", "source_id": "mlb_statsapi",
             "source_revision": f"{source_id}-after"},
        ])
        organization_rows.extend([{"organization_id": before}, {"organization_id": after}])
    affiliations.write_text(json.dumps(periods))
    organizations.write_text(json.dumps(organization_rows))
    return affiliations, organizations


def _run_transition_ingest(root: Path, *, missing_game_pk: int | None = None) -> tuple[dict, list[dict]]:
    affiliations, organizations = _transition_identity(root)
    manifest = run_milb_ingest(
        root=root, source_registry=REGISTRY, seasons=[2025], cutoff=date(2025, 12, 31),
        sport_ids=[16], team_ids=list(_TRANSITION_TEAMS),
        affiliations=affiliations, organizations=organizations,
        _client=_client(root, _TransitionNetwork(missing_game_pk=missing_game_pk)),
    )
    coverage_path = next(root / row["path"] for row in manifest["artifacts"]
                         if row["path"].endswith("coverage.json"))
    return manifest, json.loads(coverage_path.read_text())


def test_generic_rookie_refinement_preserves_dated_organization_for_all_rows():
    for level, source_ids, game_pk in (("Complex", (10, 20), 770001),
                                       ("DSL", (30, 40), 770002)):
        fixture = _normalized_fixture(level, source_ids, game_pk)
        assert {row["canonical_level"] for row in fixture["teams"]} == {level}
        assert {row["organization_id"] for row in fixture["teams"]} == {
            f"org-{level.lower()}-before-{source_id}" for source_id in source_ids}
        expected_organizations = {
            stable_internal_id("team", "mlb_statsapi", source_id):
                f"org-{level.lower()}-after-{source_id}"
            for source_id in source_ids
        }
        for name in ("team_game", "player_game_batting", "player_game_pitching", "population"):
            assert fixture["normalized"][name]
            assert {row["level_id"] for row in fixture["normalized"][name]} == {level}
            assert all(row["organization_id"] == expected_organizations[row["team_id"]]
                       for row in fixture["normalized"][name])
        assert fixture["roster"][0]["level_id"] == level
        assert fixture["roster"][0]["organization_id"] == expected_organizations[
            fixture["roster"][0]["team_id"]]


def test_specific_dated_level_transition_overrides_rookie_source_refinement():
    fixture = _normalized_fixture("DSL", (50, 60), 770003, after_level="AA")
    assert {row["canonical_level"] for row in fixture["teams"]} == {"DSL"}
    for name in ("team_game", "player_game_batting", "player_game_pitching", "population"):
        assert {row["level_id"] for row in fixture["normalized"][name]} == {"AA"}
    assert fixture["roster"][0]["level_id"] == "AA"
    assert all("-after-" in row["organization_id"] for row in fixture["normalized"]["team_game"])


def test_missing_dated_affiliation_cannot_certify_discovery_time_dimension():
    source_ids = (65, 66)
    registry = AffiliationRegistry([
        _affiliation(
            team_id=stable_internal_id("team", "mlb_statsapi", source_id),
            organization_id=f"org-after-{source_id}", level_id="AA",
            valid_from=date(2025, 7, 16), valid_through=date(2025, 12, 31),
            revision=str(source_id),
        )
        for source_id in source_ids
    ])
    teams, quarantine = discover_teams(
        _source_teams("DSL", source_ids), season=2025, sport_id=16,
        affiliation_registry=registry, observed_on=date(2025, 12, 31),
    )
    assert quarantine == [] and {row["canonical_level"] for row in teams} == {"AA"}
    schedule, boxscore = _game()
    schedule.update(gamePk=770005, officialDate="2025-07-01", sport={"id": 16})
    schedule["teams"]["away"]["team"]["id"] = source_ids[0]
    schedule["teams"]["home"]["team"]["id"] = source_ids[1]
    normalized = normalize_game(
        schedule, boxscore, team_index={row["source_team_id"]: row for row in teams},
        artifact={}, affiliation_registry=registry,
    )
    assert normalized["game"] == []
    assert normalized["team_game"] == []
    assert normalized["player_game_batting"] == []
    assert normalized["player_game_pitching"] == []
    assert normalized["population"] == []
    assert {row["reason"] for row in normalized["quarantine"]} == {"missing_dated_affiliation"}
    coverage = _coverage(
        seasons=(2025,), teams=teams, games=normalized["game"],
        team_games=normalized["team_game"], roster_responses=set(),
        scheduled_games=[schedule], requested_levels={"Complex", "DSL"},
        quarantine=[], include_rosters=False, start_date=None, end_date=None,
        cutoff=date(2025, 12, 31), affiliation_registry=registry,
    )
    unresolved = [row for row in coverage if row["organization_id"] is not None]
    assert len(unresolved) == 2
    assert all(row["state"] == "partial"
               and row["unresolved_expected_team_game_count"] == 1 for row in unresolved)
    records = {
        "player_season_batting": aggregate_player_seasons(
            normalized["player_game_batting"], kind="batting"),
        "player_season_pitching": aggregate_player_seasons(
            normalized["player_game_pitching"], kind="pitching"),
    }
    _apply_season_outcome_completeness(records=records, coverage=coverage)
    assert all(row["season_outcome_complete"] is False
               for rows in records.values() for row in rows)


def test_source_parent_conflict_blocks_refined_complex_coverage():
    source_ids = (67, 68)
    registry = AffiliationRegistry([
        _affiliation(
            team_id=stable_internal_id("team", "mlb_statsapi", source_id),
            organization_id=f"org-complex-{source_id}", level_id="Rookie",
            valid_from=date(2025, 1, 1), valid_through=date(2025, 12, 31), revision=str(source_id),
        ) for source_id in source_ids
    ])
    payload = _source_teams("Complex", source_ids)
    for row in payload["teams"]:
        row["parentOrgId"] = 999
    teams, quarantine = discover_teams(
        payload, season=2025, sport_id=16, affiliation_registry=registry,
        observed_on=date(2025, 7, 1), known_organization_ids={999},
    )
    assert {row["level_id"] for row in quarantine} == {"Complex"}
    schedule, boxscore = _game()
    schedule.update(gamePk=770006, officialDate="2025-07-01", sport={"id": 16})
    schedule["teams"]["away"]["team"]["id"] = source_ids[0]
    schedule["teams"]["home"]["team"]["id"] = source_ids[1]
    normalized = normalize_game(schedule, boxscore,
                                team_index={row["source_team_id"]: row for row in teams}, artifact={},
                                affiliation_registry=registry)
    coverage = _coverage(
        seasons=(2025,), teams=teams, games=normalized["game"], team_games=normalized["team_game"],
        roster_responses=set(), scheduled_games=[schedule], requested_levels={"Complex", "DSL"},
        quarantine=quarantine, include_rosters=False, start_date=None, end_date=None,
        cutoff=date(2025, 12, 31), affiliation_registry=registry,
    )
    relevant = [row for row in coverage if row["organization_id"] is not None]
    assert relevant and all(row["level_id"] == "Complex" and row["state"] == "partial"
                            and row["quarantine_count"] == 1 for row in relevant)


@pytest.mark.parametrize(("league_name", "team_prefix", "forged_level"), [
    ("Dominican Summer League", "ACL Conflict", "DSL"),
    ("Rookie League", "Unknown", "Complex"),
])
def test_ambiguous_or_unknown_source_classification_stays_rookie(
        league_name: str, team_prefix: str, forged_level: str):
    source_ids = (70, 80)
    payload = {"totalItems": 2, "teams": [
        {"id": source_id, "name": f"{team_prefix} {source_id}",
         "sport": {"id": 16, "name": "Rookie"},
         "league": {"id": 101, "name": league_name}}
        for source_id in source_ids
    ]}
    registry = AffiliationRegistry([
        _affiliation(
            team_id=stable_internal_id("team", "mlb_statsapi", source_id),
            organization_id=f"org-{source_id}", level_id="Rookie",
            valid_from=date(2025, 1, 1), valid_through=date(2025, 12, 31),
            revision=str(source_id),
        )
        for source_id in source_ids
    ])
    teams, quarantine = discover_teams(
        payload, season=2025, sport_id=16, affiliation_registry=registry,
        observed_on=date(2025, 7, 1),
    )
    assert quarantine == []
    assert {row["canonical_level"] for row in teams} == {"Rookie"}
    assert canonical_level(
        sport_id=16, season=2025, classification="Rookie",
        league_name=league_name, team_name=f"{team_prefix} 70",
    ) == "Rookie"

    schedule, boxscore = _game()
    schedule.update(gamePk=770004, officialDate="2025-08-01", sport={"id": 16})
    schedule["teams"]["away"]["team"]["id"] = source_ids[0]
    schedule["teams"]["home"]["team"]["id"] = source_ids[1]
    team_index = {row["source_team_id"]: {**row, "canonical_level": forged_level}
                  for row in teams}
    normalized = normalize_game(
        schedule, boxscore, team_index=team_index, artifact={}, affiliation_registry=registry,
    )
    for name in ("team_game", "player_game_batting", "player_game_pitching", "population"):
        assert {row["level_id"] for row in normalized[name]} == {"Rookie"}
    roster, _ = normalize_roster(
        {"roster": [{"person": {"id": 770004}}]}, team=team_index[str(source_ids[0])],
        season=2025, artifact={}, observed_on=date(2025, 8, 1),
        affiliation_registry=registry,
    )
    assert roster[0]["level_id"] == "Rookie"
    coverage = _coverage(
        seasons=(2025,), teams=teams, games=normalized["game"],
        team_games=normalized["team_game"], roster_responses=set(),
        scheduled_games=[schedule], requested_levels={"Complex", "DSL"},
        quarantine=[], include_rosters=False, start_date=None, end_date=None,
        cutoff=date(2025, 12, 31), affiliation_registry=registry,
    )
    unresolved = [row for row in coverage if row["organization_id"] is not None]
    assert unresolved
    assert all(row["level_id"] == "Rookie" and row["state"] == "partial"
               and row["unresolved_expected_team_game_count"] == 1
               and row["season_outcome_complete"] is False for row in unresolved)


def test_complete_annual_aggregates_join_complex_and_dsl_coverage_dimensions():
    fixtures = [
        _normalized_fixture("Complex", (110, 120), 770011,
                            discovered_on=date(2025, 12, 31)),
        _normalized_fixture("DSL", (130, 140), 770012,
                            discovered_on=date(2025, 12, 31)),
    ]
    teams = [row for fixture in fixtures for row in fixture["teams"]]
    games = [row for fixture in fixtures for row in fixture["normalized"]["game"]]
    team_games = [row for fixture in fixtures for row in fixture["normalized"]["team_game"]]
    schedules = [fixture["schedule"] for fixture in fixtures]
    coverage = _coverage(
        seasons=(2025,), teams=teams, games=games, team_games=team_games,
        roster_responses=set(), scheduled_games=schedules,
        requested_levels={"Complex", "DSL"}, quarantine=[], include_rosters=False,
        start_date=None, end_date=None, cutoff=date(2025, 12, 31),
    )
    assert coverage
    assert {row["level_id"] for row in coverage} == {"Complex", "DSL"}
    assert all(row["state"] == "observed" and row["season_window_complete"] is True
               for row in coverage)
    records = {
        "player_season_batting": aggregate_player_seasons(
            [row for fixture in fixtures for row in fixture["normalized"]["player_game_batting"]],
            kind="batting",
        ),
        "player_season_pitching": aggregate_player_seasons(
            [row for fixture in fixtures for row in fixture["normalized"]["player_game_pitching"]],
            kind="pitching",
        ),
    }
    orphan = {**records["player_season_batting"][0], "person_id": "ambiguous-person",
              "level_id": "Rookie"}
    records["player_season_batting"].append(orphan)
    _apply_season_outcome_completeness(records=records, coverage=coverage)
    assert all(row["season_outcome_complete"] is True for row in coverage)
    for name in ("player_season_batting", "player_season_pitching"):
        matched = [row for row in records[name] if row["level_id"] in {"Complex", "DSL"}]
        assert matched
        assert all(row["observed_games_complete"] is True
                   and row["season_outcome_complete"] is True
                   and row["outcome_complete"] is True
                   and row["aggregation_scope"] == "full_season" for row in matched)
    assert orphan["observed_games_complete"] is True
    assert orphan["season_outcome_complete"] is False
    assert orphan["outcome_complete"] is False
    assert orphan["aggregation_scope"] == "partial_requested_window"


def test_production_ingest_uses_dated_dimensions_on_both_sides_of_transition(tmp_path):
    manifest, coverage = _run_transition_ingest(tmp_path)
    relevant = [row for row in coverage if str(row["organization_id"]).startswith("org-")]
    before = [row for row in relevant if str(row["organization_id"]).startswith("org-before-")]
    after = [row for row in relevant if str(row["organization_id"]).startswith("org-after-")]
    expected_dimensions = {
        (f"org-{period}-{source_id}", level)
        for source_id in _TRANSITION_TEAMS
        for period, level in (("before", "DSL"), ("after", "AA"))
    }
    assert {(row["organization_id"], row["level_id"]) for row in relevant} == expected_dimensions
    assert manifest["completeness_status"] == "incomplete"
    assert len(before) == len(after) == 2
    assert all(row["state"] == "partial"
               and row["expected_team_game_count"] == row["observed_team_game_count"] == 1
               and row["roster_expected_team_count"] == 1
               and row["roster_observed_team_count"] == 0
               and row["unresolved_expected_team_game_count"] == 0
               and row["season_outcome_complete"] is False for row in before)
    assert all(row["state"] == "observed"
               and row["expected_team_game_count"] == row["observed_team_game_count"] == 1
               and row["roster_expected_team_count"] == row["roster_observed_team_count"] == 1
               and row["unresolved_expected_team_game_count"] == 0
               and row["season_outcome_complete"] is True for row in after)

    for table in ("player_season_batting", "player_season_pitching"):
        path = next(tmp_path / row["path"] for row in manifest["artifacts"]
                    if row.get("table") == table)
        rows = pq.read_table(path).to_pylist()
        assert {(row["organization_id"], row["level_id"]) for row in rows} == expected_dimensions
        assert all(row["observed_games_complete"] is True for row in rows)
        assert all(row["season_outcome_complete"] is False
                   and row["aggregation_scope"] == "partial_requested_window"
                   for row in rows if str(row["organization_id"]).startswith("org-before-"))
        assert all(row["season_outcome_complete"] is True
                   and row["aggregation_scope"] == "full_season"
                   for row in rows if str(row["organization_id"]).startswith("org-after-"))

    population_path = next(tmp_path / row["path"] for row in manifest["artifacts"]
                           if row.get("table") == "population")
    population = pq.read_table(population_path).to_pylist()
    assert population
    assert all(row["organization_id"] is None and row["level_id"] is None
               and row["affiliation_evidence_conflict"] is True for row in population)
    source_by_team = {stable_internal_id("team", "mlb_statsapi", source_id): source_id
                      for source_id in _TRANSITION_TEAMS}
    for row in population:
        source_id = source_by_team[row["team_id"]]
        assert {(observation["organization_id"], observation["level_id"])
                for observation in row["observations"]} == {
                    (f"org-before-{source_id}", "DSL"),
                    (f"org-after-{source_id}", "AA"),
                }
    assert {
        (row["team_id"], observation["organization_id"], observation["level_id"])
        for row in population
        for observation in row["observations"]
        if observation["population_source"] == "full_season_roster"
    } == {
        (stable_internal_id("team", "mlb_statsapi", source_id),
         f"org-after-{source_id}", "AA")
        for source_id in _TRANSITION_TEAMS
    }


def test_production_ingest_missing_transition_game_fails_expected_dimension_closed(tmp_path):
    manifest, coverage = _run_transition_ingest(tmp_path, missing_game_pk=880101)
    before = [row for row in coverage if str(row["organization_id"]).startswith("org-before-")]
    after = [row for row in coverage if str(row["organization_id"]).startswith("org-after-")]
    assert manifest["completeness_status"] == "incomplete" and manifest["incomplete_count"] == 1
    assert len(before) == len(after) == 2
    assert all(row["level_id"] == "DSL" and row["state"] == "partial"
               and row["expected_team_game_count"] == 1
               and row["observed_team_game_count"] == 0
               and row["season_outcome_complete"] is False for row in before)
    assert all(row["level_id"] == "AA" and row["state"] == "observed"
               and row["expected_team_game_count"] == row["observed_team_game_count"] == 1
               and row["season_outcome_complete"] is True for row in after)


def test_immutable_2023_snapshot_binds_the_rejected_level_mismatch():
    _require_real_evidence()
    assert _sha(_REAL_SNAPSHOT / "manifest.json") == _REAL_MANIFEST_SHA256
    assert _sha(_REAL_SNAPSHOT / "team.parquet") == _REAL_TEAM_SHA256
    teams = {(row["team_id"], row["season"]): row["canonical_level"]
             for row in pq.read_table(_REAL_SNAPSHOT / "team.parquet").to_pylist()}
    mismatches = Counter()
    for row in pq.read_table(_REAL_SNAPSHOT / "team_game.parquet").to_pylist():
        discovered_level = teams[(row["team_id"], row["season"])]
        if row["level_id"] != discovered_level:
            mismatches[(discovered_level, row["level_id"])] += 1
    assert mismatches == Counter({("Complex", "Rookie"): 1780, ("DSL", "Rookie"): 2836})
    for kind, expected in (("batting", 2111), ("pitching", 2432)):
        rows = pq.read_table(_REAL_SNAPSHOT / f"player_season_{kind}.parquet").to_pylist()
        affected = [row for row in rows if row["level_id"] == "Rookie"
                    and row["observed_games_complete"] is True
                    and row["season_outcome_complete"] is False]
        assert len(affected) == expected
        assert {row["aggregation_scope"] for row in affected} == {"partial_requested_window"}


def test_authenticated_2023_complex_and_dsl_inputs_repair_results_and_rosters():
    _require_real_evidence()
    manifest = json.loads((_REAL_SNAPSHOT / "manifest.json").read_text())
    lineages = {row["metadata_path"]: row for row in manifest["source_lineages"]}
    for binding in _REAL_BINDINGS.values():
        lineage = lineages[binding["metadata_path"]]
        assert lineage["payload_path"] == binding["payload_path"]
        assert lineage["payload_sha256"] == binding["payload_sha256"]
        assert lineage["request_scope"] == binding["request_scope"]

    store = ImmutableRawStore(_REAL_ROOT)
    schedule_payload = _load_real_payload(store, _REAL_BINDINGS["schedule"])
    schedules = schedule_games(
        schedule_payload, expected_start=date(2023, 6, 1),
        expected_end=date(2023, 6, 30), sport_id=16,
    )
    schedules = {row["gamePk"]: row for row in schedules if row["gamePk"] in {742810, 740962}}
    assert set(schedules) == {742810, 740962}
    assert _sha(_REAL_AFFILIATIONS) == _REAL_AFFILIATIONS_SHA256
    registry = AffiliationRegistry(
        Affiliation.model_validate(row) for row in json.loads(_REAL_AFFILIATIONS.read_text())
    )
    teams = {row["source_team_id"]: row
             for row in pq.read_table(_REAL_SNAPSHOT / "team.parquet").to_pylist()}
    cases = {
        "Complex": {"game_pk": 742810, "source_team_ids": {"2003", "474"},
                    "boxscore": "complex_boxscore", "roster_team": "2003",
                    "roster": "complex_roster"},
        "DSL": {"game_pk": 740962, "source_team_ids": {"615", "632"},
                "boxscore": "dsl_boxscore", "roster_team": "615", "roster": "dsl_roster"},
    }
    for level, case in cases.items():
        team_index = {source_id: teams[source_id] for source_id in case["source_team_ids"]}
        assert {row["canonical_level"] for row in team_index.values()} == {level}
        box_binding = _REAL_BINDINGS[case["boxscore"]]
        normalized = normalize_game(
            schedules[case["game_pk"]], _load_real_payload(store, box_binding),
            team_index=team_index, artifact={"metadata_path": box_binding["metadata_path"]},
            affiliation_registry=registry,
        )
        for name in ("team_game", "player_game_batting", "player_game_pitching", "population"):
            assert normalized[name]
            assert {row["level_id"] for row in normalized[name]} == {level}
        roster_binding = _REAL_BINDINGS[case["roster"]]
        roster, quarantine = normalize_roster(
            _load_real_payload(store, roster_binding), team=teams[case["roster_team"]],
            season=2023, artifact={"metadata_path": roster_binding["metadata_path"]},
            observed_on=date(2023, 12, 31), affiliation_registry=registry,
        )
        assert roster and quarantine == []
        assert {row["level_id"] for row in roster} == {level}
