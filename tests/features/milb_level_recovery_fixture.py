"""Audit-valid source graph for the MiLB level-recovery consumer regression."""

from __future__ import annotations

import hashlib
import json
from calendar import monthrange
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

import pyarrow as pa
import pyarrow.parquet as pq

from baseball_core.identity import Affiliation, AffiliationRegistry
from baseball_core.storage import ImmutableRawStore
from milb_engine.ingest import (
    TABLES,
    _apply_season_outcome_completeness,
    _coverage,
    _deduplicate,
    _roster_response_key,
)
from milb_engine.statsapi_milb import (
    LEVEL_SPECS,
    aggregate_player_seasons,
    artifact_dict,
    discover_teams,
    normalize_game,
    union_population,
)
from mlb_engine.statsapi_identity import normalize_teams as normalize_identity_teams


_SEASON = 2025
_SPORT_LEVELS = {1: "MLB", 11: "AAA", 12: "AA", 13: "High-A",
                 14: "Single-A", 16: "Rookie"}
_MILB_SPORTS = (11, 12, 13, 14, 16)
_TEAM_INDEXES = {
    11: tuple(range(2, 8)),
    12: tuple(range(8, 14)),
    13: tuple(range(14, 20)),
    14: tuple(range(20, 30)),
    16: (0, 1),
}
_RETRIEVED_AT = datetime(2026, 9, 7, tzinfo=timezone.utc)


def _bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_bytes(value) + b"\n")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _raw(
    store: ImmutableRawStore, *, payload: object, request_url: str,
    source_revision: str, kind: str, request_scope: dict,
) -> tuple[dict, bytes]:
    encoded = _bytes(payload)
    raw = store.put(
        source_id="mlb_statsapi", payload=encoded, retrieved_at=_RETRIEVED_AT,
        source_revision=source_revision, request_url=request_url,
        content_type="application/json",
    )
    return artifact_dict(raw, kind=kind, request_scope=request_scope), encoded


def _team_payloads() -> dict[int, dict]:
    mlb = [
        {"id": 1000 + index, "name": f"MLB Fixture {index}",
         "franchiseId": 1000 + index, "sport": {"id": 1, "name": "MLB"}}
        for index in range(30)
    ]
    payloads = {sport_id: {"totalItems": 0, "teams": []}
                for sport_id in _SPORT_LEVELS}
    payloads[1] = {"totalItems": len(mlb), "teams": mlb}
    league_names = {
        11: "Triple-A Fixture League", 12: "Double-A Fixture League",
        13: "High-A Fixture League", 14: "Single-A Fixture League",
    }
    for sport_id, indexes in _TEAM_INDEXES.items():
        rows = []
        for index in indexes:
            if index == 0:
                name, league_name = "ACL Fixture", "Arizona Complex League"
            elif index == 1:
                name, league_name = "DSL Fixture", "Dominican Summer League"
            else:
                name = f"{_SPORT_LEVELS[sport_id]} Fixture {index}"
                league_name = league_names[sport_id]
            rows.append({
                "id": 2000 + index, "name": name, "parentOrgId": 1000 + index,
                "classification": _SPORT_LEVELS[sport_id],
                "sport": {"id": sport_id, "name": _SPORT_LEVELS[sport_id]},
                "league": {"id": 5000 + sport_id, "name": league_name},
            })
        payloads[sport_id] = {"totalItems": len(rows), "teams": rows}
    return payloads


def _schedule_game(game_pk: int, sport_id: int, away: int, home: int, day: int) -> dict:
    return {
        "gamePk": game_pk, "gameGuid": f"fixture-{game_pk}", "season": str(_SEASON),
        "gameType": "R", "officialDate": f"{_SEASON}-01-{day:02d}",
        "gameDate": f"{_SEASON}-01-{day:02d}T18:00:00Z",
        "sport": {"id": sport_id},
        "status": {"abstractGameCode": "F", "abstractGameState": "Final",
                   "codedGameState": "F", "detailedState": "Final", "statusCode": "F"},
        "teams": {
            "away": {"team": {"id": away}, "score": 1, "isWinner": True},
            "home": {"team": {"id": home}, "score": 0, "isWinner": False},
        },
        "isTie": False, "scheduledInnings": 9, "tiebreaker": "N",
    }


def _boxscore(away: int, home: int) -> dict:
    batting = {"plateAppearances": 2, "atBats": 2, "runs": 0, "hits": 1,
               "doubles": 0, "triples": 0, "homeRuns": 0, "rbi": 0,
               "baseOnBalls": 0, "strikeOuts": 1, "stolenBases": 0,
               "caughtStealing": 0, "sacFlies": 0, "sacBunts": 0, "totalBases": 1}
    pitching = {"inningsPitched": "1.0", "battersFaced": 3, "hits": 1,
                "runs": 0, "earnedRuns": 0, "baseOnBalls": 0,
                "strikeOuts": 1, "homeRuns": 0}
    teams = {}
    for side, external in (("away", away), ("home", home)):
        person_id = 300000 + external
        teams[side] = {
            "teamStats": {"batting": batting, "pitching": pitching},
            "players": {f"ID{person_id}": {
                "person": {"id": person_id, "fullName": f"Player {external}"},
                "stats": {"batting": batting, "pitching": pitching},
            }},
        }
    return {"teams": teams}


def _parquet_artifact(root: Path, snapshot: Path, table: str, rows: list[dict]) -> dict:
    path = snapshot / f"{table}.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    value = pa.Table.from_pylist(rows) if rows else pa.table({"_empty": []})
    pq.write_table(value, path)
    return {"table": table, "path": str(path.relative_to(root)),
            "sha256": _sha(path), "row_count": len(rows)}


def build_audit_valid_level_fixture(
    root: Path, *, identity_path: Path, annual_record_path: Path,
    repository_root: Path,
) -> Path:
    """Replace the lightweight annual fixture with a fully authenticated graph."""
    store = ImmutableRawStore(root)
    payloads = _team_payloads()
    team_lineages: dict[int, dict] = {}
    team_payload_bytes: dict[int, bytes] = {}
    organizations, identity_teams, affiliations = {}, {}, {}
    for sport_id in _SPORT_LEVELS:
        query = urlencode({"season": _SEASON, "sportId": sport_id,
                           "hydrate": "venue,league,division"})
        lineage, payload = _raw(
            store, payload=payloads[sport_id],
            request_url=f"https://statsapi.mlb.com/api/v1/teams?{query}",
            source_revision=f"fixture-teams-{sport_id}", kind="teams",
            request_scope={"kind": "teams", "season": _SEASON, "sport_id": sport_id},
        )
        team_lineages[sport_id] = lineage
        team_payload_bytes[sport_id] = payload
        batch = normalize_identity_teams(
            payload, season=_SEASON, level_id=_SPORT_LEVELS[sport_id],
            source_revision=lineage["source_revision"],
        )
        organizations.update((row.organization_id, row.model_dump(mode="json"))
                             for row in batch.organizations)
        identity_teams.update((row.team_id, row.model_dump(mode="json")) for row in batch.teams)
        affiliations.update((row.team_id, row.model_dump(mode="json")) for row in batch.affiliations)

    roster_lineages: dict[int, dict] = {}
    raw_identity = [team_lineages[sport_id] for sport_id in _SPORT_LEVELS]
    for external in (*range(1000, 1030), *range(2000, 2030)):
        query = urlencode({"season": _SEASON, "rosterType": "fullSeason"})
        lineage, _payload_value = _raw(
            store, payload={"roster": []},
            request_url=f"https://statsapi.mlb.com/api/v1/teams/{external}/roster?{query}",
            source_revision=f"fixture-roster-{external}", kind="roster",
            request_scope={"kind": "roster", "season": _SEASON,
                           "source_team_id": external},
        )
        roster_lineages[external] = lineage
        raw_identity.append(lineage)
    for month in range(1, 13):
        end = monthrange(_SEASON, month)[1]
        start_value, end_value = f"{_SEASON}-{month:02d}-01", f"{_SEASON}-{month:02d}-{end:02d}"
        query = urlencode({"startDate": start_value, "endDate": end_value})
        lineage, _payload_value = _raw(
            store, payload={"transactions": []},
            request_url=f"https://statsapi.mlb.com/api/v1/transactions?{query}",
            source_revision=f"fixture-transactions-{month}", kind="transactions",
            request_scope={"kind": "transactions", "start_date": start_value,
                           "end_date": end_value},
        )
        raw_identity.append(lineage)

    identity_dir = identity_path.parent
    artifact_values = (
        ("affiliations.json", [affiliations[key] for key in sorted(affiliations)]),
        ("teams.json", [identity_teams[key] for key in sorted(identity_teams)]),
        ("organizations.json", [organizations[key] for key in sorted(organizations)]),
    )
    identity_artifacts = []
    for name, rows in artifact_values:
        path = identity_dir / name
        _write_json(path, rows)
        identity_artifacts.append({"path": str(path.relative_to(root)),
                                   "sha256": _sha(path), "row_count": len(rows)})
    _write_json(identity_path, {
        "schema_version": "1.0.0", "source_id": "mlb_statsapi", "provenance": "real",
        "target_season": _SEASON, "observed_mlb_organizations": 30,
        "raw_artifacts": raw_identity, "artifacts": identity_artifacts,
    })
    registry = AffiliationRegistry(
        Affiliation.model_validate(affiliations[key]) for key in sorted(affiliations))
    organization_ids = frozenset(organizations)

    games_by_sport: dict[int, list[dict]] = {sport_id: [] for sport_id in _MILB_SPORTS}
    box_payloads: dict[int, bytes] = {}
    box_lineages: dict[int, dict] = {}
    schedule_by_pk: dict[int, dict] = {}
    game_pk = 990000
    for sport_id in _MILB_SPORTS:
        external_ids = [2000 + index for index in _TEAM_INDEXES[sport_id]]
        for pair_index in range(0, len(external_ids), 2):
            game_pk += 1
            away, home = external_ids[pair_index:pair_index + 2]
            game = _schedule_game(game_pk, sport_id, away, home, game_pk - 989999)
            games_by_sport[sport_id].append(game)
            schedule_by_pk[game_pk] = game
            lineage, payload = _raw(
                store, payload=_boxscore(away, home),
                request_url=f"https://statsapi.mlb.com/api/v1/game/{game_pk}/boxscore",
                source_revision=f"fixture-boxscore-{game_pk}", kind="boxscore",
                request_scope={"kind": "boxscore", "game_pk": game_pk},
            )
            box_lineages[game_pk], box_payloads[game_pk] = lineage, payload

    schedule_lineages: dict[tuple[int, int], dict] = {}
    for month in range(1, 13):
        end = monthrange(_SEASON, month)[1]
        start_value, end_value = f"{_SEASON}-{month:02d}-01", f"{_SEASON}-{month:02d}-{end:02d}"
        for sport_id in _MILB_SPORTS:
            games = games_by_sport[sport_id] if month == 1 else []
            schedule_payload = ({"totalGames": len(games), "dates": [
                {"date": game["officialDate"], "totalGames": 1, "games": [game]}
                for game in games
            ]} if games else {"totalGames": 0, "dates": []})
            query = urlencode({"sportId": sport_id, "startDate": start_value,
                               "endDate": end_value, "gameType": "R,F,D,L,W"})
            lineage, _payload_value = _raw(
                store, payload=schedule_payload,
                request_url=f"https://statsapi.mlb.com/api/v1/schedule?{query}",
                source_revision=f"fixture-schedule-{month}-{sport_id}", kind="schedule",
                request_scope={"kind": "schedule", "season": _SEASON,
                               "sport_id": sport_id, "start_date": start_value,
                               "end_date": end_value},
            )
            schedule_lineages[(month, sport_id)] = lineage

    for month in range(1, 13):
        end = monthrange(_SEASON, month)[1]
        start_value, end_value = f"{_SEASON}-{month:02d}-01", f"{_SEASON}-{month:02d}-{end:02d}"
        snapshot_id = f"audit-month-{month:02d}"
        snapshot = root / "milb/snapshots" / snapshot_id
        coverage_path = snapshot / "coverage.json"
        _write_json(coverage_path, [])
        lineages = [schedule_lineages[(month, sport)] for sport in _MILB_SPORTS]
        lineages.extend(team_lineages[sport] for sport in _MILB_SPORTS)
        lineages.extend(roster_lineages[2000 + index] for index in range(30))
        if month == 1:
            lineages.extend(box_lineages[key] for key in sorted(box_lineages))
        manifest = {
            "schema_version": "1.0.0", "source_id": "mlb_statsapi",
            "snapshot_id": snapshot_id, "provenance": "real",
            "completeness_status": "complete", "incomplete_count": 0,
            "mismatch_count": 0, "quarantine_count": 0,
            "lifecycle_pending_count": 0, "lifecycle_pending": [],
            "request_scope": {"seasons": [_SEASON], "cutoff": f"{_SEASON}-12-31",
                              "sport_ids": list(_MILB_SPORTS), "team_ids": None,
                              "game_pks": None, "include_rosters": True,
                              "start_date": start_value, "end_date": end_value},
            "schedule_windows": [{"start_date": start_value, "end_date": end_value}],
            "source_lineages": lineages,
            "artifacts": [{"path": str(coverage_path.relative_to(root)),
                           "sha256": _sha(coverage_path), "row_count": 0}],
        }
        manifest_path = snapshot / "manifest.json"
        _write_json(manifest_path, manifest)
        record = {
            "exit_code": 0, "outcome": "acquired", "source_complete": True,
            "requested_start": start_value, "requested_end": end_value,
            "snapshot_id": snapshot_id, "manifest_path": str(manifest_path.relative_to(root)),
            "manifest_sha256": _sha(manifest_path), "lifecycle_pending": [],
            "lifecycle_pending_count": 0,
        }
        _write_json(root / f"training/acquisition/milb/{_SEASON}-{month:02d}.record.json", record)

    canonical_teams = []
    for sport_id in _MILB_SPORTS:
        discovered, quarantine = discover_teams(
            team_payload_bytes[sport_id], season=_SEASON, sport_id=sport_id,
            affiliation_registry=registry, observed_on=date(_SEASON, 12, 31),
            known_organization_ids=organization_ids, level_specs=LEVEL_SPECS,
        )
        assert not quarantine
        canonical_teams.extend(discovered)
    canonical_teams = _deduplicate(canonical_teams, ("team_id", "season"), "team")
    team_index = {row["source_team_id"]: row for row in canonical_teams}
    records = {name: [] for name in TABLES}
    records["team"] = canonical_teams
    for game_pk in sorted(schedule_by_pk):
        normalized = normalize_game(
            schedule_by_pk[game_pk], box_payloads[game_pk], team_index=team_index,
            affiliation_registry=registry, artifact=box_lineages[game_pk],
        )
        assert not normalized["quarantine"]
        for table in ("game", "team_game", "player_game_batting", "player_game_pitching"):
            records[table].extend(normalized[table])
        records["population"].extend(normalized["population"])
    keys = {
        "game": ("game_id",), "team_game": ("game_id", "team_id"),
        "player_game_batting": ("game_id", "person_id", "team_id"),
        "player_game_pitching": ("game_id", "person_id", "team_id"),
    }
    for table, unique in keys.items():
        records[table] = _deduplicate(records[table], unique, table)
    records["population"] = union_population(records["population"])
    records["player_season_batting"] = aggregate_player_seasons(
        records["player_game_batting"], kind="batting")
    records["player_season_pitching"] = aggregate_player_seasons(
        records["player_game_pitching"], kind="pitching")
    roster_responses = {
        response
        for row in canonical_teams
        if (response := _roster_response_key(
            team=row, season=_SEASON, observed_on=date(_SEASON, 12, 31),
            affiliation_registry=registry,
        )) is not None
    }
    assert len(roster_responses) == len(canonical_teams)
    requested_levels = {row.canonical_level for row in LEVEL_SPECS
                        if row.canonical_level != "Rookie"} | {"Complex", "DSL"}
    coverage = _coverage(
        seasons=(_SEASON,), teams=records["team"], games=records["game"],
        team_games=records["team_game"], roster_responses=roster_responses,
        scheduled_games=[schedule_by_pk[key] for key in sorted(schedule_by_pk)],
        requested_levels=requested_levels, quarantine=[], include_rosters=True,
        start_date=None, end_date=None, cutoff=date(_SEASON, 12, 31),
        affiliation_registry=registry,
    )
    _apply_season_outcome_completeness(records=records, coverage=coverage)

    mapping = repository_root / "config/identity_mappings.t18.v1.json"
    snapshot_id = f"audit-full-{_SEASON}"
    snapshot = root / "milb/snapshots" / snapshot_id
    artifacts = [_parquet_artifact(root, snapshot, table, records[table]) for table in TABLES]
    coverage_path = snapshot / "coverage.json"
    _write_json(coverage_path, coverage)
    artifacts.append({"path": str(coverage_path.relative_to(root)),
                      "sha256": _sha(coverage_path), "row_count": len(coverage)})
    full_lineages = [team_lineages[sport] for sport in _MILB_SPORTS]
    full_lineages.extend(schedule_lineages[key] for key in sorted(schedule_lineages))
    full_lineages.extend(roster_lineages[2000 + index] for index in range(30))
    full_lineages.extend(box_lineages[key] for key in sorted(box_lineages))
    full_manifest = {
        "schema_version": "1.0.0", "source_id": "mlb_statsapi",
        "snapshot_id": snapshot_id, "provenance": "real",
        "completeness_status": "complete", "incomplete_count": 0,
        "mismatch_count": 0, "quarantine_count": 0,
        "lifecycle_pending_count": 0, "lifecycle_pending": [],
        "request_scope": {"seasons": [_SEASON], "cutoff": f"{_SEASON}-12-31",
                          "sport_ids": list(_MILB_SPORTS), "team_ids": None,
                          "game_pks": None, "include_rosters": True,
                          "start_date": None, "end_date": None,
                          "identity_inputs": [{"kind": "historical_level_mapping",
                                               "path": str(mapping.resolve()),
                                               "sha256": _sha(mapping)}]},
        "schedule_windows": [
            {"sport_id": sport, "start_date": f"{_SEASON}-{month:02d}-01",
             "end_date": f"{_SEASON}-{month:02d}-{monthrange(_SEASON, month)[1]:02d}"}
            for month in range(1, 13) for sport in _MILB_SPORTS
        ],
        "source_lineages": full_lineages, "artifacts": artifacts,
    }
    full_manifest_path = snapshot / "manifest.json"
    _write_json(full_manifest_path, full_manifest)
    _write_json(annual_record_path, {
        "exit_code": 0, "outcome": "acquired", "source_complete": True,
        "command": ["python", "-m", "baseball_app", "ingest", "milb", "--offline"],
        "snapshot_id": snapshot_id,
        "manifest_path": str(full_manifest_path.relative_to(root)),
        "manifest_sha256": _sha(full_manifest_path),
    })
    return mapping
