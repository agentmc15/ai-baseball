"""Restartable affiliated-minors ingest with explicit coverage evidence."""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable, Mapping

import pyarrow as pa
import pyarrow.parquet as pq

from baseball_core.paths import contained_path
from baseball_core.storage import WriterLock
from baseball_core.identity import Affiliation, AffiliationRegistry, stable_internal_id
from .statsapi_milb import (
    LEVEL_SPECS, NO_PLAY_SEASONS, IncompleteMilbPayload, StatsApiMilbClient,
    _apply_effective_affiliation, _has_dated_affiliation_gap, aggregate_player_seasons,
    artifact_dict, discover_teams, normalize_game,
    normalize_roster, resolve_schedule_lifecycles, schedule_games, union_population,
    validate_admitted_window,
)

TABLES = ("team", "game", "team_game", "player_game_batting", "player_game_pitching",
          "player_season_batting", "player_season_pitching", "population")

def _encoded(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), default=str) + "\n").encode()

def _write(path: Path, value: Any, *, immutable: bool) -> None:
    payload = _encoded(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    if immutable and path.exists():
        if path.read_bytes() != payload:
            raise FileExistsError(f"immutable ingest artifact differs: {path}")
        return
    temporary = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        with temporary.open("xb") as stream:
            stream.write(payload); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)

def _parquet(root: Path, relative: Path, rows: list[dict[str, Any]]) -> dict[str, Any]:
    target = contained_path(root, relative)
    target.parent.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pylist(rows) if rows else pa.table({"_empty": pa.array([], type=pa.string())})
    if target.exists():
        existing = pq.read_table(target)
        if existing.to_pylist() != table.to_pylist() or existing.schema != table.schema:
            raise FileExistsError(f"immutable Parquet artifact differs: {target}")
    else:
        temporary = target.parent / f".{target.name}.{uuid.uuid4().hex}.tmp"
        try:
            pq.write_table(table, temporary, compression="zstd")
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
    return {"path": str(relative), "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            "row_count": len(rows), "table": target.stem}

def _month_windows(season: int, cutoff: date, start_date: date | None, end_date: date | None):
    lower = max(date(season, 1, 1), start_date or date(season, 1, 1))
    upper = min(date(season, 12, 31), cutoff, end_date or date(season, 12, 31))
    if lower > upper:
        return ()
    windows, cursor = [], lower
    while cursor <= upper:
        next_month = date(cursor.year + int(cursor.month == 12), 1 if cursor.month == 12 else cursor.month + 1, 1)
        end = min(upper, next_month - timedelta(days=1))
        windows.append((cursor, end)); cursor = end + timedelta(days=1)
    return tuple(windows)

def _state(root: Path) -> dict[str, Any]:
    path = contained_path(root, "ingest/milb/state.json")
    if not path.exists():
        return {"schema_version": "1.0.0", "source_id": "mlb_statsapi", "requests": {}}
    value = json.loads(path.read_text(encoding="utf-8"))
    if value.get("source_id") != "mlb_statsapi" or not isinstance(value.get("requests"), dict):
        raise ValueError("invalid MiLB source watermark state")
    return value

def _load_or_fetch(*, client: StatsApiMilbClient, state: dict[str, Any], state_path: Path,
                   key: str, refresh: bool, fetch: Any) -> tuple[Any, bytes]:
    checkpoint = state["requests"].get(key)
    if checkpoint is not None and not refresh:
        artifact = client.transport.store.load(checkpoint["metadata_path"])
        return artifact, client.transport.store.read(artifact)
    result = fetch()
    artifact = result.artifact
    # A request is checkpointed only after its caller validates the response.
    return artifact, result.payload

def _checkpoint(state: dict[str, Any], state_path: Path, key: str, artifact: Any,
                *, row_count: int, scope: Mapping[str, Any]) -> None:
    state["requests"][key] = {"metadata_path": artifact.metadata_path,
        "payload_sha256": artifact.payload_sha256, "source_revision": artifact.source_revision,
        "validated": True, "row_count": row_count, "request_scope": dict(scope)}
    _write(state_path, state, immutable=False)

def _deduplicate(rows: list[dict[str, Any]], keys: tuple[str, ...], label: str) -> list[dict[str, Any]]:
    unique = {}
    for row in rows:
        key = tuple(row.get(field) for field in keys)
        if key in unique and unique[key] != row:
            raise ValueError(f"conflicting duplicate {label} row for {key}")
        unique[key] = row
    return [unique[key] for key in sorted(unique, key=lambda item: tuple("" if v is None else str(v) for v in item))]

def _roster_response_key(*, team: Mapping[str, Any], season: int, observed_on: date,
                         affiliation_registry: AffiliationRegistry | None,
                         ) -> tuple[int, str, str | None, str | None] | None:
    """Bind a roster response to the affiliation dimension it actually observes."""
    effective = (affiliation_registry.at(str(team["team_id"]), observed_on)
                 if affiliation_registry is not None else None)
    if _has_dated_affiliation_gap(team, affiliation_registry, effective):
        return None
    effective_team = (_apply_effective_affiliation(team, effective, season=season)
                      if effective is not None else team)
    organization_id = effective_team.get("organization_id")
    level_id = effective_team.get("canonical_level")
    return (season, str(team["team_id"]),
            str(organization_id) if organization_id is not None else None,
            str(level_id) if level_id is not None else None)


def _coverage(*, seasons: tuple[int, ...], teams: list[dict[str, Any]], games: list[dict[str, Any]],
              team_games: list[dict[str, Any]],
              roster_responses: set[tuple[int, str, str | None, str | None]],
              scheduled_games: list[Mapping[str, Any]],
              requested_levels: set[str], quarantine: list[dict[str, Any]], include_rosters: bool,
              start_date: date | None, end_date: date | None, cutoff: date,
              affiliation_registry: AffiliationRegistry | None = None) -> list[dict[str, Any]]:
    team_index = {(row["season"], str(row["source_team_id"])): row for row in teams}
    # Discovery is point-in-time. Resolve schedule sides independently so a
    # missing boxscore cannot define (or erase) its own dated coverage dimension.
    scheduled_team_games = []
    for game in scheduled_games:
        try:
            season = int(game.get("season"))
        except (TypeError, ValueError):
            continue
        try:
            observed_on = date.fromisoformat(str(game.get("officialDate")))
        except ValueError:
            observed_on = None
        source_teams = game.get("teams") if isinstance(game.get("teams"), Mapping) else {}
        for side_name in ("away", "home"):
            side = source_teams.get(side_name)
            source_team = (side.get("team") if isinstance(side, Mapping)
                           and isinstance(side.get("team"), Mapping) else {})
            external_team = source_team.get("id")
            team = team_index.get((season, str(external_team)))
            if team is None:
                scheduled_team_games.append({
                    "game_id": f"game:mlb_statsapi:{game.get('gamePk')}",
                    "schedule_key": (str(game.get("gamePk")), str(side_name)),
                    "team_id": None, "organization_id": None, "season": season,
                    "level_id": "Rookie", "resolved": False,
                })
                continue
            effective = (affiliation_registry.at(team["team_id"], observed_on)
                         if affiliation_registry is not None and observed_on is not None else None)
            effective_team = (_apply_effective_affiliation(team, effective, season=season)
                              if effective is not None else team)
            level = effective_team.get("canonical_level")
            missing_dated_affiliation = _has_dated_affiliation_gap(
                team, affiliation_registry, effective)
            resolved = (effective_team.get("organization_id") is not None and level is not None
                        and not (team.get("sport_id") == 16 and level == "Rookie")
                        and not missing_dated_affiliation)
            scheduled_team_games.append({
                "game_id": f"game:mlb_statsapi:{game.get('gamePk')}",
                "schedule_key": (str(game.get("gamePk")), str(side_name)),
                "team_id": team["team_id"],
                "organization_id": effective_team.get("organization_id"),
                "season": season, "level_id": level, "resolved": resolved,
            })

    dimensions = {(row.get("organization_id"), row["season"], row["canonical_level"]) for row in teams}
    dimensions.update((row.get("organization_id"), row["season"], row.get("level_id"))
                      for row in scheduled_team_games)
    dimensions.update((row.get("organization_id"), row["season"], row.get("level_id"))
                      for row in team_games)
    for season in seasons:
        observed_levels = {level for _org, observed_season, level in dimensions if observed_season == season}
        dimensions.update((None, season, level) for level in requested_levels - observed_levels)
    output = []
    for organization_id, season, level in sorted(dimensions, key=lambda item: (str(item[0]), item[1], str(item[2]))):
        scheduled_group_team_games = [
            row for row in scheduled_team_games
            if (row.get("organization_id"), row["season"], row.get("level_id"))
            == (organization_id, season, level)
        ]
        group_team_games = [
            row for row in team_games
            if (row.get("organization_id"), row["season"], row.get("level_id"))
            == (organization_id, season, level)
        ]
        team_ids = ({row["team_id"] for row in scheduled_group_team_games if row["team_id"] is not None}
                    | {row["team_id"] for row in group_team_games}
                    | {row["team_id"] for row in teams
                       if (row.get("organization_id"), row["season"], row["canonical_level"])
                       == (organization_id, season, level)})
        group_teams = [row for row in teams if row["season"] == season and row["team_id"] in team_ids]
        expected_game_ids = {row["game_id"] for row in scheduled_group_team_games}
        group_game_ids = expected_game_ids | {row["game_id"] for row in group_team_games}
        group_games = [row for row in games if row["season"] == season and row["game_id"] in group_game_ids]
        no_play = NO_PLAY_SEASONS.get(season)
        expected_team_games = len(scheduled_group_team_games)
        scheduled_group_games = {row["schedule_key"][0] for row in scheduled_group_team_games}
        expected_keys = {(row["game_id"], row["team_id"]) for row in scheduled_group_team_games
                         if row["team_id"] is not None}
        observed_keys = {(row["game_id"], row["team_id"]) for row in group_team_games}
        expected_roster_keys = {
            (season, str(team_id),
             str(organization_id) if organization_id is not None else None,
             str(level) if level is not None else None)
            for team_id in team_ids
        }
        observed_roster_keys = roster_responses & expected_roster_keys
        unresolved = sum(row["resolved"] is not True for row in scheduled_group_team_games)
        unexpected = len(observed_keys - expected_keys)
        missing_games = len(expected_game_ids - {row["game_id"] for row in group_games})
        partial = sum(row.get("is_partial") is True for row in group_games)
        quarantined = sum(
            1 for row in quarantine
            if row.get("season") == season
            and row.get("team_id") in team_ids
            and (row.get("organization_id"), row.get("level_id"))
                in {(organization_id, level), (None, None)}
        )
        if no_play and organization_id is not None:
            state, reason = no_play["state"], no_play["reason"]
        elif no_play:
            state, reason = "missing", "unresolved_affiliation_not_certified_by_no_play_evidence"
        elif not group_teams:
            state, reason = "missing", "no_discoverable_team"
        elif organization_id is None or level is None or unresolved:
            state, reason = "partial", "unresolved_dated_organization_or_level_evidence"
        elif expected_team_games == 0 and (start_date in (None, date(season, 1, 1)) and
                                           end_date in (None, date(season, 12, 31)) and
                                           cutoff >= date(season, 12, 31)):
            state, reason = "missing", "no_validated_scheduled_games_for_full_season"
        elif (len(group_team_games) != expected_team_games or observed_keys != expected_keys
              or missing_games or partial or quarantined or
              (include_rosters and len(observed_roster_keys) < len(group_teams))):
            state, reason = "partial", "incomplete_game_roster_or_identity_evidence"
        else:
            state, reason = "observed", "validated_responses_for_requested_window"
        output.append({"source_id": "mlb_statsapi", "organization_id": organization_id,
            "season": season, "level_id": level, "state": state, "reason": reason,
            "discovered_team_count": len(group_teams), "scheduled_game_count": len(scheduled_group_games),
            "expected_team_game_count": expected_team_games, "observed_team_game_count": len(group_team_games),
            "complete_game_count": sum(row.get("is_complete") is True for row in group_games),
            "partial_game_count": partial, "roster_expected_team_count": len(group_teams) if include_rosters else 0,
            "roster_observed_team_count": len(observed_roster_keys) if include_rosters else 0,
            "quarantine_count": quarantined, "unresolved_expected_team_game_count": unresolved,
            "unexpected_observed_team_game_count": unexpected,
            "missing_canonical_game_count": missing_games,
            "eligible_game_denominator": 0 if no_play and organization_id is not None else expected_team_games,
            "observed_game_denominator": 0 if no_play and organization_id is not None else len(group_team_games),
            "requested_start_date": (start_date or date(season, 1, 1)).isoformat(),
            "requested_end_date": min(end_date or date(season, 12, 31), cutoff).isoformat(),
            "season_window_complete": (start_date in (None, date(season, 1, 1)) and
                                       end_date in (None, date(season, 12, 31)) and cutoff >= date(season, 12, 31)),
            "season_outcome_complete": False,
            "no_play_evidence": no_play if organization_id is not None else None})
    return output

def _apply_season_outcome_completeness(*, records: Mapping[str, list[dict[str, Any]]],
                                       coverage: list[dict[str, Any]]) -> None:
    complete_dimensions = {(row["organization_id"], row["season"], row["level_id"])
                           for row in coverage if row["state"] == "observed" and row["season_window_complete"]}
    for row in coverage:
        row["season_outcome_complete"] = ((row["organization_id"], row["season"], row["level_id"])
                                           in complete_dimensions)
    for name in ("player_season_batting", "player_season_pitching"):
        for row in records[name]:
            dimension = (row.get("organization_id"), row["season"], row.get("level_id"))
            observed_complete = row.get("observed_games_complete", row.get("outcome_complete", False))
            row["observed_games_complete"] = observed_complete
            row["season_outcome_complete"] = dimension in complete_dimensions and observed_complete
            row["outcome_complete"] = row["season_outcome_complete"]
            row["aggregation_scope"] = ("full_season" if dimension in complete_dimensions
                                         else "partial_requested_window")

def _affiliations(path: Path | None) -> AffiliationRegistry | None:
    if path is None:
        return None
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, list):
        raise ValueError("identity affiliations must be an array")
    return AffiliationRegistry(Affiliation.model_validate(row) for row in value)

def _identity_file(path: Path | None, *, label: str) -> tuple[Any, dict[str, Any] | None]:
    if path is None:
        return None, None
    resolved = path.resolve(strict=True)
    payload = resolved.read_bytes()
    return json.loads(payload), {"kind": label, "path": str(resolved),
        "sha256": hashlib.sha256(payload).hexdigest(), "byte_count": len(payload)}

def _known_parent_ids(payload: bytes, organization_ids: frozenset[str] | None) -> frozenset[int] | None:
    if organization_ids is None:
        return None
    value = json.loads(payload)
    candidates = set()
    for team in value.get("teams", []):
        if not isinstance(team, Mapping):
            continue
        nested = team.get("parentOrg")
        candidates.add(nested.get("id") if isinstance(nested, Mapping) else team.get("parentOrgId"))
    return frozenset(value for value in candidates if type(value) is int and
                     stable_internal_id("org", "mlb_statsapi", value) in organization_ids)

def run_milb_ingest(*, root: Path, source_registry: Path, seasons: Iterable[int], cutoff: date,
                    sport_ids: Iterable[int] | None = None, team_ids: Iterable[int] | None = None,
                    start_date: date | None = None, end_date: date | None = None,
                    game_pks: Iterable[int] | None = None, include_rosters: bool = True,
                    affiliations: Path | None = None,
                    organizations: Path | None = None,
                    level_specs: Iterable[Any] | None = None,
                    level_config_path: Path | None = None,
                    offline: bool = False, refresh: bool = False,
                    _client: StatsApiMilbClient | None = None) -> dict[str, Any]:
    seasons = validate_admitted_window(seasons, cutoff)
    if any(season > cutoff.year for season in seasons):
        raise ValueError("requested season cannot be after the cutoff year")
    active_level_specs = tuple(level_specs) if level_specs is not None else LEVEL_SPECS
    if level_config_path is not None and level_specs is None:
        raise ValueError("level_config_path requires loaded level_specs")
    level_config_lineage = _identity_file(level_config_path, label="historical_level_mapping")[1]
    sports = tuple(sorted(set(sport_ids or (row.sport_id for row in active_level_specs))))
    admitted_sports = {row.sport_id for row in active_level_specs}
    if not sports or any(type(value) is not int or value not in admitted_sports for value in sports):
        raise ValueError(f"sport_ids must be an explicit subset of {','.join(map(str, sorted(admitted_sports)))}")
    if 15 in sports and any(season > 2020 for season in seasons):
        raise ValueError("ShortSeasonA sport 15 is historical through 2020")
    selected_teams = None if team_ids is None else frozenset(team_ids)
    selected_games = None if game_pks is None else frozenset(game_pks)
    if selected_teams is not None and (not selected_teams or any(type(value) is not int or value < 1 for value in selected_teams)):
        raise ValueError("team_ids must be nonempty positive integers")
    if selected_games is not None and (not selected_games or any(type(value) is not int or value < 1 for value in selected_games)):
        raise ValueError("game_pks must be nonempty positive integers")
    if start_date and end_date and start_date > end_date:
        raise ValueError("start_date cannot follow end_date")
    if (start_date and start_date.year not in seasons) or (end_date and end_date.year not in seasons):
        raise ValueError("bounded dates must fall within requested seasons")
    if offline and refresh:
        raise ValueError("offline refresh requires online mode")

    client = _client or StatsApiMilbClient.create(root=root, source_registry=source_registry, offline=offline, refresh=refresh)
    affiliation_value, affiliation_lineage = _identity_file(affiliations, label="accepted_affiliations")
    if affiliation_value is not None and not isinstance(affiliation_value, list):
        raise ValueError("identity affiliations must be an array")
    affiliation_registry = (AffiliationRegistry(Affiliation.model_validate(row) for row in affiliation_value)
                            if affiliation_value is not None else None)
    organization_value, organization_lineage = _identity_file(organizations, label="accepted_organizations")
    if organization_value is not None and not isinstance(organization_value, list):
        raise ValueError("identity organizations must be an array")
    known_organization_ids = (frozenset(row["organization_id"] for row in organization_value)
                              if organization_value is not None else None)
    if affiliations is not None and organizations is None:
        raise ValueError("--affiliations requires --organizations so source parent identities are bounded")
    records = {name: [] for name in TABLES}
    quarantine, incomplete, lineages = [], [], {}
    lifecycle_evidence, lifecycle_pending = [], []
    roster_responses: set[tuple[int, str, str | None, str | None]] = set()
    request_windows = []
    state_path = contained_path(root, "ingest/milb/state.json")
    with WriterLock(root, "milb_ingest"):
        state = _state(root)
        schedule_index: dict[int, tuple[Mapping[str, Any], int]] = {}
        schedule_context: dict[int, tuple[Mapping[str, Any], int]] = {}
        schedule_variants: dict[tuple[int, int], list[tuple[Mapping[str, Any], Mapping[str, Any]]]] = {}
        schedule_window_ends: dict[tuple[int, int], date] = {}
        selected_schedule_ids: set[int] = set()
        team_index: dict[tuple[int, str], dict[str, Any]] = {}
        for season in seasons:
            for sport_id in sports:
                scope = {"kind": "teams", "season": season, "sport_id": sport_id}
                key = f"teams:{season}:{sport_id}"
                artifact, payload = _load_or_fetch(client=client, state=state, state_path=state_path,
                    key=key, refresh=refresh, fetch=lambda s=sport_id, y=season: client.teams(sport_id=s, season=y))
                discovered, team_quarantine = discover_teams(
                    payload, season=season, sport_id=sport_id,
                    observed_on=min(end_date or date(season, 12, 31), cutoff),
                    affiliation_registry=affiliation_registry,
                    known_organization_ids=_known_parent_ids(payload, known_organization_ids),
                    level_specs=active_level_specs)
                _checkpoint(state, state_path, key, artifact, row_count=len(discovered), scope=scope)
                lineage = artifact_dict(artifact, kind="teams", request_scope=scope)
                lineages[artifact.metadata_path] = lineage
                quarantine.extend(team_quarantine)
                for team in discovered:
                    team_index[(season, team["source_team_id"])] = team
                    if selected_teams is None or int(team["source_team_id"]) in selected_teams:
                        records["team"].append(team)
                if season in NO_PLAY_SEASONS:
                    continue
                for start, end in _month_windows(season, cutoff, start_date, end_date):
                    window_scope = {"kind": "schedule", "season": season, "sport_id": sport_id,
                                    "start_date": start.isoformat(), "end_date": end.isoformat()}
                    request_windows.append(window_scope)
                    schedule_key = f"schedule:{season}:{sport_id}:{start}:{end}"
                    schedule_artifact, schedule_payload = _load_or_fetch(client=client, state=state, state_path=state_path,
                        key=schedule_key, refresh=refresh,
                        fetch=lambda s=sport_id, a=start, b=end: client.schedule(sport_id=s, start=a, end=b))
                    scheduled = schedule_games(schedule_payload, expected_start=start, expected_end=end, sport_id=sport_id)
                    _checkpoint(state, state_path, schedule_key, schedule_artifact, row_count=len(scheduled), scope=window_scope)
                    schedule_lineage = artifact_dict(schedule_artifact, kind="schedule", request_scope=window_scope)
                    lineages[schedule_artifact.metadata_path] = schedule_lineage
                    for game in scheduled:
                        pk = game.get("gamePk")
                        source_team_ids = {side.get("team", {}).get("id") for side in game.get("teams", {}).values() if isinstance(side, Mapping)}
                        if type(pk) is int and (selected_games is None or pk in selected_games) and (selected_teams is None or source_team_ids & selected_teams):
                            selected_schedule_ids.add(pk)
                            schedule_variants.setdefault((season, sport_id), []).append((game, schedule_lineage))
                            schedule_window_ends[(season, sport_id)] = max(
                                end, schedule_window_ends.get((season, sport_id), end))
        all_schedule_variants = [variant for key in sorted(schedule_variants)
                                 for variant in schedule_variants[key]]
        if all_schedule_variants:
            resolution = resolve_schedule_lifecycles(
                all_schedule_variants, requested_end=max(schedule_window_ends.values()), outcome_cutoff=cutoff)
            lifecycle_evidence.extend(resolution.evidence)
            lifecycle_pending.extend(resolution.pending)
            pending_ids = {row["game_pk"] for row in resolution.pending}
            for choice in resolution.selected:
                game = choice.game
                pk = game["gamePk"]
                source_scope = choice.source_refs[0].get("request_scope", {})
                sport_id = source_scope.get("sport_id")
                if type(sport_id) is not int:
                    raise IncompleteMilbPayload(f"schedule game {pk} lacks typed sport source context")
                schedule_context[pk] = (game, sport_id)
                if pk in pending_ids:
                    continue
                try:
                    official_date = date.fromisoformat(str(game.get("officialDate")))
                except ValueError:
                    incomplete.append({"kind": "schedule_outcome_exclusion", "game_pk": pk,
                        "official_date": game.get("officialDate"), "outcome_cutoff": cutoff.isoformat(),
                        "reason": "game has no valid official date; outcome excluded before boxscore fetch"})
                    continue
                if official_date > cutoff:
                    incomplete.append({"kind": "schedule_outcome_exclusion", "game_pk": pk,
                        "official_date": official_date.isoformat(), "outcome_cutoff": cutoff.isoformat(),
                        "reason": "official game date is after outcome cutoff; outcome excluded before boxscore fetch"})
                    continue
                schedule_index[pk] = (game, sport_id)
        if selected_teams is not None:
            for season in seasons:
                if season in NO_PLAY_SEASONS:
                    continue
                missing_teams = selected_teams - {int(external) for observed_season, external in team_index if observed_season == season}
                incomplete.extend({"reason": "selected team absent from discovery", "season": season,
                                   "source_team_id": value} for value in sorted(missing_teams))
        involved_team_keys = {
            (season, external) for season, external in team_index
            if selected_teams is None or int(external) in selected_teams
        }
        for schedule, _sport_id in schedule_context.values():
            game_season = int(schedule.get("season"))
            sides = schedule.get("teams") if isinstance(schedule.get("teams"), Mapping) else {}
            for side in sides.values():
                team = side.get("team") if isinstance(side, Mapping) and isinstance(side.get("team"), Mapping) else {}
                if type(team.get("id")) is int:
                    involved_team_keys.add((game_season, str(team["id"])))
        # Opponents are part of the game grain even when a bounded run was selected by
        # one club. Their team row and roster cannot be silently omitted.
        records["team"].extend(team for key, team in sorted(team_index.items()) if key in involved_team_keys)
        if include_rosters:
            for (season, external_team), team in sorted(team_index.items()):
                if (season, external_team) not in involved_team_keys:
                    continue
                if season in NO_PLAY_SEASONS:
                    continue
                scope = {"kind": "roster", "season": season, "source_team_id": int(external_team)}
                key = f"roster:{season}:{external_team}"
                try:
                    artifact, payload = _load_or_fetch(client=client, state=state, state_path=state_path, key=key,
                        refresh=refresh, fetch=lambda t=int(external_team), y=season: client.roster(team_id=t, season=y))
                    artifact_row = artifact_dict(artifact, kind="roster", request_scope=scope)
                    roster_observed_on = min(end_date or date(season, 12, 31), cutoff)
                    roster, roster_quarantine = normalize_roster(
                        payload, team=team, season=season,
                        observed_on=roster_observed_on,
                        affiliation_registry=affiliation_registry,
                        artifact=artifact_row)
                    _checkpoint(state, state_path, key, artifact, row_count=len(roster), scope=scope)
                    lineages[artifact.metadata_path] = artifact_row
                    records["population"].extend(roster); quarantine.extend(roster_quarantine)
                    roster_response = _roster_response_key(
                        team=team, season=season, observed_on=roster_observed_on,
                        affiliation_registry=affiliation_registry,
                    )
                    if roster_response is not None:
                        roster_responses.add(roster_response)
                except (IncompleteMilbPayload, OSError, RuntimeError, ValueError) as exc:
                    incomplete.append({**scope, "reason": str(exc)})
        if selected_games is not None:
            incomplete.extend({"reason": "selected game absent from validated schedules", "game_pk": pk}
                              for pk in sorted(selected_games - selected_schedule_ids))
        for game_pk, (schedule, _sport_id) in sorted(schedule_index.items()):
            scope = {"kind": "boxscore", "game_pk": game_pk}
            key = f"boxscore:{game_pk}"
            try:
                artifact, payload = _load_or_fetch(client=client, state=state, state_path=state_path,
                    key=key, refresh=refresh, fetch=lambda pk=game_pk: client.boxscore(pk))
                artifact_row = artifact_dict(artifact, kind="boxscore", request_scope=scope)
                game_season = int(schedule.get("season"))
                game_team_index = {external: team for (season, external), team in team_index.items()
                                   if season == game_season}
                normalized = normalize_game(schedule, payload, team_index=game_team_index,
                                            affiliation_registry=affiliation_registry, artifact=artifact_row)
                _checkpoint(state, state_path, key, artifact, row_count=len(normalized["game"]), scope=scope)
                lineages[artifact.metadata_path] = artifact_row
                for name in ("game", "team_game", "player_game_batting", "player_game_pitching"):
                    records[name].extend(normalized[name])
                records["population"].extend(normalized["population"]); quarantine.extend(normalized["quarantine"])
                if not normalized["game"]:
                    incomplete.append({**scope, "reason": "game has unresolved dated affiliation evidence"})
                elif normalized["game"][0]["is_partial"]:
                    incomplete.append({**scope, "reason": "game outcome is partial"})
            except (IncompleteMilbPayload, OSError, RuntimeError, ValueError) as exc:
                incomplete.append({**scope, "reason": str(exc)})

        records["team"] = _deduplicate(records["team"], ("team_id", "season"), "team")
        records["game"] = _deduplicate(records["game"], ("game_id",), "game")
        records["team_game"] = _deduplicate(records["team_game"], ("game_id", "team_id"), "team_game")
        records["player_game_batting"] = _deduplicate(records["player_game_batting"], ("game_id", "person_id", "team_id"), "player batting")
        records["player_game_pitching"] = _deduplicate(records["player_game_pitching"], ("game_id", "person_id", "team_id"), "player pitching")
        records["population"] = union_population(records["population"])
        records["player_season_batting"] = aggregate_player_seasons(records["player_game_batting"], kind="batting")
        records["player_season_pitching"] = aggregate_player_seasons(records["player_game_pitching"], kind="pitching")
        requested_levels = {row.canonical_level for row in active_level_specs
                            if row.sport_id in sports and row.canonical_level != "Rookie"}
        if 16 in sports:
            requested_levels.update({"Complex", "DSL"})
        coverage = _coverage(seasons=seasons, teams=records["team"], games=records["game"],
            team_games=records["team_game"], roster_responses=roster_responses,
            scheduled_games=[row[0] for row in schedule_context.values()],
            requested_levels=requested_levels, quarantine=quarantine, include_rosters=include_rosters,
            start_date=start_date, end_date=end_date, cutoff=cutoff,
            affiliation_registry=affiliation_registry)
        _apply_season_outcome_completeness(records=records, coverage=coverage)
        scope = {"seasons": list(seasons), "cutoff": cutoff.isoformat(), "sport_ids": list(sports),
            "team_ids": sorted(selected_teams) if selected_teams else None,
            "start_date": start_date.isoformat() if start_date else None,
            "end_date": end_date.isoformat() if end_date else None,
            "game_pks": sorted(selected_games) if selected_games else None, "include_rosters": include_rosters,
            "identity_inputs": [row for row in (affiliation_lineage, organization_lineage, level_config_lineage) if row is not None]}
        scope["outcome_cutoff"] = cutoff.isoformat()
        scope["schedule_selection_basis"] = "source_schedule_bucket"
        scope["lifecycle_resolution_basis"] = "strict_linked_source_lifecycle_or_equivalent_final_state_alias"
        canonical_scope = {**scope, "identity_inputs": [
            {key: value for key, value in row.items() if key != "path"}
            for row in scope["identity_inputs"]
        ]}
        canonical_lineages = sorted(lineages.values(), key=lambda row: row["metadata_path"])
        scope_sha256 = hashlib.sha256(_encoded(canonical_scope)).hexdigest()
        source_lineage_sha256 = hashlib.sha256(_encoded(canonical_lineages)).hexdigest()
        digest = hashlib.sha256(_encoded({"records": records, "coverage": coverage, "quarantine": quarantine,
            "incomplete": incomplete, "lifecycle_evidence": lifecycle_evidence,
            "lifecycle_pending": lifecycle_pending, "scope_sha256": scope_sha256,
            "source_lineage_sha256": source_lineage_sha256})).hexdigest()
        snapshot_id = f"milb-{min(seasons)}-{max(seasons)}-{digest[:16]}"
        snapshot = contained_path(root, Path("milb/snapshots") / snapshot_id)
        artifacts = [_parquet(root, Path("milb/snapshots") / snapshot_id / f"{name}.parquet", records[name]) for name in TABLES]
        for filename, rows in (("coverage.json", coverage), ("quarantine.json", quarantine),
                               ("incomplete.json", incomplete), ("lifecycle.json", lifecycle_evidence)):
            path = snapshot / filename; _write(path, rows, immutable=True)
            artifacts.append({"path": str(path.relative_to(root)), "sha256": hashlib.sha256(_encoded(rows)).hexdigest(), "row_count": len(rows)})
        no_play = [{"season": season, **NO_PLAY_SEASONS[season]} for season in seasons if season in NO_PLAY_SEASONS]
        completeness = "complete" if coverage and not incomplete and not lifecycle_pending and all(row["state"] in {"observed", "structurally_unavailable"} for row in coverage) else "incomplete"
        manifest = {"schema_version": "1.0.0", "snapshot_id": snapshot_id, "provenance": "real",
            "source_vintage": "retrospective_archived_retrieval", "source_id": "mlb_statsapi",
            "completeness_status": completeness, "request_scope": scope, "admitted_window": [2010, 2025],
            "scope_sha256": scope_sha256, "source_lineage_sha256": source_lineage_sha256,
            "schedule_windows": request_windows, "no_play_periods": no_play,
            "source_lineages": canonical_lineages,
            "counts": {name: len(rows) for name, rows in records.items()}, "coverage_row_count": len(coverage),
            "quarantine_count": len(quarantine), "incomplete_count": len(incomplete),
            "lifecycle_evidence_count": len(lifecycle_evidence),
            "lifecycle_pending_count": len(lifecycle_pending), "lifecycle_pending": lifecycle_pending,
            "watermark_path": "ingest/milb/state.json", "artifacts": artifacts}
        _write(snapshot / "manifest.json", manifest, immutable=True)
    return manifest

__all__ = ["run_milb_ingest"]
