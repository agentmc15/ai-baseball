"""Restartable identity-registry ingestion and immutable snapshot handoff."""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from dataclasses import asdict
from calendar import monthrange
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from baseball_core.paths import contained_path
from baseball_core.storage import WriterLock

from baseball_core.identity import (
    IdentityRegistry, build_roster_intervals, historical_participant_ids,
    require_complete_mlb_organizations, stable_internal_id,
)
from .statsapi_identity import (
    StatsApiIdentityClient, ingest_people, normalize_teams, normalize_transactions,
)


def _encoded(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str) + "\n").encode()


def _write_immutable(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != payload:
            raise FileExistsError(f"immutable identity artifact differs: {path}")
        return
    temporary = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        with temporary.open("xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def run_identity_ingest(*, root: Path, source_registry: Path, identity_config: Path,
                        season: int, history_from: int | None = None,
                        include_rosters: bool = True,
                        as_of: date | None = None, offline: bool = False,
                        refresh: bool = False) -> dict[str, Any]:
    """Fetch configured seasons once by sport/team and write a content-addressed snapshot."""
    client = StatsApiIdentityClient.create(root=root, source_registry=source_registry,
                                           identity_config=identity_config,
                                           offline=offline, refresh=refresh)
    history_from = season if history_from is None else history_from
    if history_from > season:
        raise ValueError("history_from cannot follow target season")
    as_of = as_of or datetime.now(timezone.utc).date()
    registry = IdentityRegistry()
    organizations: dict[tuple[str, str], dict[str, Any]] = {}
    teams: dict[tuple[str, str], dict[str, Any]] = {}
    affiliations: dict[tuple[str, str], dict[str, Any]] = {}
    venues: dict[tuple[str, str], dict[str, Any]] = {}
    raw_artifacts: list[dict[str, Any]] = []
    roster_population: set[str] = set()
    target_organizations = []
    team_context_by_season: dict[int, dict[int, tuple[str, str]]] = {}

    for observed_season in range(history_from, season + 1):
        for sport in client.config["sports"]:
            result = client.fetch_teams(sport_id=int(sport["sport_id"]), season=observed_season)
            raw_artifacts.append(asdict(result.artifact))
            batch = normalize_teams(result.payload, season=observed_season,
                                    level_id=sport["level_id"],
                                    source_revision=result.artifact.source_revision)
            if observed_season == season and sport["level_id"] == "MLB":
                target_organizations.extend(batch.organizations)
            raw_doc = json.loads(result.payload)
            context = {row.team_id: row for row in batch.affiliations}
            external_context = team_context_by_season.setdefault(observed_season, {})
            for raw_team in raw_doc.get("teams", []):
                external_team_id = raw_team.get("id")
                if isinstance(external_team_id, int):
                    affiliation = context.get(stable_internal_id("team", "mlb_statsapi", external_team_id))
                    if affiliation is not None:
                        external_context[external_team_id] = (
                            affiliation.organization_id, affiliation.level_id
                        )
            for collection, rows, identity in (
                (organizations, batch.organizations, "organization_id"),
                (teams, batch.teams, "team_id"),
                (affiliations, batch.affiliations, "team_id"),
                (venues, batch.venues, "venue_id"),
            ):
                for row in rows:
                    collection[(getattr(row, identity), str(row.valid_from))] = row.model_dump(mode="json")

            if include_rosters:
                for raw_team in raw_doc.get("teams", []):
                    external_team_id = raw_team.get("id")
                    if not isinstance(external_team_id, int):
                        continue
                    team_id = stable_internal_id("team", "mlb_statsapi", external_team_id)
                    affiliation = context.get(team_id)
                    if affiliation is None:
                        continue
                    roster = client.fetch_roster(team_external_id=external_team_id,
                                                 season=observed_season)
                    raw_artifacts.append(asdict(roster.artifact))
                    roster_population.update(ingest_people(
                        roster.payload, registry, season=observed_season,
                        source_revision=roster.artifact.source_revision,
                        organization_id=affiliation.organization_id,
                        level_id=affiliation.level_id,
                        payload_reference=roster.artifact.metadata_path))

    roster_events: dict[str, Any] = {}
    for observed_season in range(history_from, season + 1):
        for month in range(1, 13):
            start = date(observed_season, month, 1)
            end = date(observed_season, month, monthrange(observed_season, month)[1])
            if start > as_of:
                break
            end = min(end, as_of)
            result = client.fetch_transactions(start_date=start, end_date=end)
            raw_artifacts.append(asdict(result.artifact))
            normalized_events = normalize_transactions(
                result.payload, config=client.config,
                source_revision=result.artifact.source_revision,
                team_context=team_context_by_season[observed_season],
            )
            admitted_event_people = {event.person_id for event in normalized_events}
            transaction_doc = json.loads(result.payload)
            for raw in transaction_doc.get("transactions", []):
                person = raw.get("person") if isinstance(raw, dict) else None
                if not isinstance(person, dict):
                    continue
                external_id = person.get("id")
                if external_id is None or stable_internal_id(
                    "person", "mlb_statsapi", external_id
                ) not in admitted_event_people:
                    if external_id is not None and stable_internal_id(
                        "person", "mlb_statsapi", external_id
                    ) in registry.people:
                        registry.quarantine_unresolved(
                            reason="unresolved_transaction_context",
                            provider="mlb_statsapi", external_id=external_id,
                            season=observed_season,
                            payload_reference=result.artifact.metadata_path,
                        )
                    continue
                admitted = registry.admit(
                    provider="mlb_statsapi", external_id=external_id,
                    display_name=str(person.get("fullName") or "Unresolved person"),
                    roles={"unknown"}, valid_from=start,
                    source_revision=result.artifact.source_revision,
                    season=observed_season,
                    payload_reference=result.artifact.metadata_path,
                )
                if admitted is not None:
                    roster_population.add(admitted.person_id)
            roster_events.update({event.event_id: event for event in normalized_events})

    require_complete_mlb_organizations(
        target_organizations, expected=int(client.config["expected_mlb_organizations"])
    )
    population = historical_participant_ids(roster_population)
    timeline = build_roster_intervals(roster_events.values())
    quarantine_rows = [row.model_dump(mode="json") for row in registry.quarantine]
    quarantine_rows.extend(row.model_dump(mode="json") for row in timeline.quarantine)
    datasets = {
        "organizations.json": list(organizations.values()),
        "teams.json": list(teams.values()),
        "affiliations.json": list(affiliations.values()),
        "venues.json": list(venues.values()),
        "people.json": [
            {**row.model_dump(mode="json"), "roles": sorted(row.roles)}
            for row in registry.people.values()
        ],
        "external_ids.json": [row.model_dump(mode="json") for row in registry.external_ids],
        "roster_events.json": [row.model_dump(mode="json") for row in roster_events.values()],
        "roster_intervals.json": [row.model_dump(mode="json") for row in timeline.intervals],
        "quarantine.json": quarantine_rows,
    }
    content_hash = hashlib.sha256(
        b"".join(_encoded(datasets[name]) for name in sorted(datasets))
        + _encoded([row["metadata_path"] for row in raw_artifacts])
    ).hexdigest()
    snapshot_id = f"identity-{season}-{content_hash[:16]}"
    snapshot_root = contained_path(root, Path("identity/snapshots") / snapshot_id)
    with WriterLock(root, "identity_registry"):
        artifacts = []
        for name, rows in datasets.items():
            payload = _encoded(rows)
            path = snapshot_root / name
            _write_immutable(path, payload)
            artifacts.append({"path": str(path.relative_to(root)),
                              "sha256": hashlib.sha256(payload).hexdigest(),
                              "row_count": len(rows)})
        manifest = {
            "schema_version": "1.0.0", "snapshot_id": snapshot_id,
            "provenance": "real", "source_id": "mlb_statsapi",
            "target_season": season, "history_from": history_from,
            "retrieved_through": max(row["retrieved_at"] for row in raw_artifacts),
            "expected_mlb_organizations": int(client.config["expected_mlb_organizations"]),
            "observed_mlb_organizations": len({row.organization_id for row in target_organizations}),
            "historical_participant_count": len(population),
            "participant_basis": ["fullSeason_rosters", "transactions"],
            "roster_event_count": len(roster_events),
            "roster_interval_count": len(timeline.intervals),
            "quarantine_counts": registry.quarantine_counts() + timeline.quarantine_counts(),
            "raw_artifacts": raw_artifacts, "artifacts": artifacts,
        }
        _write_immutable(snapshot_root / "manifest.json", _encoded(manifest))
    return manifest
