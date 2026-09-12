"""Restartable, bounded MLB ingest orchestration (no model/training side effects)."""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Mapping

import pyarrow as pa
import pyarrow.parquet as pq

from baseball_core.contracts import TABLE_CONTRACTS
from baseball_core.parquet import ParquetArtifact, normalize_to_parquet
from baseball_core.paths import contained_path
from baseball_core.storage import WriterLock
from .statsapi_games import GameFetch, IncompleteGamePayload, StatsApiMlbClient, normalize_game, reconcile, schedule_games, schedule_windows

TABLE_NAMES = ("game", "team_game", "player_game_batting", "player_game_pitching", "plate_appearance")
EXCEPTIONAL_PA_SERIALIZATION = "mlb_plate_appearance_pitcher_charge_v1"

class _RowsNormalizer:
    def __init__(self, table_name: str, rows: list[dict[str, Any]]):
        self.table_name = table_name
        if table_name == "plate_appearance" and any(
            "charged_pitcher_person_id" in row or "pitcher_charge_rule" in row for row in rows
        ):
            # Arrow infers mapping fields from the first row. Materialize the two
            # optional columns only for exceptional datasets so a later inherited-
            # count walk cannot lose its official-stat attribution on serialization.
            self.rows = [
                {**row,
                 "charged_pitcher_person_id": row.get("charged_pitcher_person_id"),
                 "pitcher_charge_rule": row.get("pitcher_charge_rule")}
                for row in rows
            ]
        else:
            self.rows = rows
        if rows:
            self.schema = pa.Table.from_pylist(self.rows).schema
        else:
            fields = [pa.field(name, pa.int64() if name == "stint" else pa.string(), nullable=False)
                      for name in TABLE_CONTRACTS[table_name].unique]
            self.schema = pa.schema(fields)

    def normalize(self, payload: bytes, metadata: dict[str, Any]):
        return self.rows

def _parquet(root: Path, relative: Path, table_name: str, rows: list[dict[str, Any]]) -> ParquetArtifact:
    target = contained_path(root, relative)
    normalizer = _RowsNormalizer(table_name, rows)
    if target.exists():
        table = pq.read_table(target)
        if table.schema != normalizer.schema:
            raise FileExistsError(f"immutable Parquet schema differs: {target}")
        expected = pa.Table.from_pylist(rows, schema=table.schema).to_pylist()
        if _encoded(table.to_pylist()) != _encoded(expected):
            raise FileExistsError(f"immutable Parquet artifact differs: {target}")
        return ParquetArtifact(table_name, str(relative), table.num_rows,
            hashlib.sha256(target.read_bytes()).hexdigest(), str(table.schema))
    return normalize_to_parquet(normalizer, b"", {}, root=root, relative_path=relative)

def _encoded(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), default=str) + "\n").encode()

def _write(path: Path, value: Any, *, immutable: bool) -> None:
    data = _encoded(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    if immutable and path.exists():
        if path.read_bytes() != data:
            raise FileExistsError(f"immutable ingest artifact differs: {path}")
        return
    temporary = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        with temporary.open("xb") as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)

def _state(root: Path) -> dict[str, Any]:
    path = contained_path(root, "ingest/mlb/state.json")
    if not path.exists():
        return {"schema_version": "1.1.0", "source_id": "mlb_statsapi", "schedules": {}}
    value = json.loads(path.read_text(encoding="utf-8"))
    if value.get("source_id") != "mlb_statsapi" or not isinstance(value.get("schedules", {}), dict):
        raise ValueError("invalid MLB source watermark state")
    return {"schema_version": "1.1.0", "source_id": "mlb_statsapi", "schedules": value.get("schedules", {})}

def _schedule_key(season: int, team: int | None, start: date, end: date) -> str:
    return f"{season}:{team}:{start.isoformat()}:{end.isoformat()}"

def _artifact(artifact: Any, *, kind: str, request_scope: dict[str, Any]) -> dict[str, Any]:
    return {**asdict(artifact), "kind": kind, "request_scope": request_scope}

def _bounded_windows(season: int, cutoff: date, start_date: date | None, end_date: date | None):
    lower = max(date(season, 1, 1), start_date or date(season, 1, 1))
    upper = min(date(season, 12, 31), cutoff, end_date or date(season, 12, 31))
    if lower > upper:
        return ()
    return tuple((max(start, lower), min(end, upper)) for start, end in schedule_windows(season, upper) if end >= lower)

def _date_value(value: object) -> date | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None

def _schedule_cutoff_reason(row: Mapping[str, Any], cutoff: date) -> str | None:
    official = _date_value(row.get("officialDate"))
    if official is None:
        return "schedule game lacks a valid officialDate for outcome cutoff"
    if official > cutoff:
        return f"official game date {official.isoformat()} exceeds outcome cutoff {cutoff.isoformat()}"
    for field in ("resumeDate", "resumeGameDate", "rescheduleDate", "rescheduleGameDate"):
        effective = _date_value(row.get(field))
        if effective is not None and effective > cutoff:
            return (f"known {field} {effective.isoformat()} exceeds outcome cutoff "
                    f"{cutoff.isoformat()}; completion by cutoff is unknown")
    return None

def _schedule_rank(row: Mapping[str, Any]) -> tuple[int, str, str]:
    status = row.get("status") if isinstance(row.get("status"), Mapping) else {}
    current = str(status.get("detailedState") or "").lower()
    terminal = int(str(status.get("abstractGameState") or "").lower() == "final" and
                   not any(token in current for token in ("postpon", "cancel", "suspend")))
    return terminal, str(row.get("gameDate") or ""), str(row.get("officialDate") or "")

def run_mlb_ingest(*, root: Path, source_registry: Path, seasons: Iterable[int], cutoff: date,
                   team_ids: Iterable[int] | None = None, start_date: date | None = None,
                   end_date: date | None = None, game_pks: Iterable[int] | None = None,
                   offline: bool = False, refresh: bool = False,
                   _client: StatsApiMlbClient | None = None) -> dict[str, Any]:
    """Write one immutable candidate; offline replay retains source provenance."""
    seasons = tuple(sorted(set(seasons)))
    teams = tuple(sorted(set(team_ids or ()))) or (None,)
    selected_games = None if game_pks is None else frozenset(game_pks)
    if not seasons:
        raise ValueError("MLB ingest requires explicit nonempty seasons")
    if any(type(value) is not int or not 2010 <= value <= 2025 for value in seasons):
        raise ValueError("MLB seasons must stay within T02's tested 2010-2025 window")
    if cutoff > date(2025, 12, 31):
        raise ValueError("MLB cutoff must stay within T02's tested 2010-2025 window")
    if any(value is not None and (type(value) is not int or value < 1) for value in teams):
        raise ValueError("invalid MLB team ID")
    if selected_games is not None and (not selected_games or any(type(v) is not int or v < 1 for v in selected_games)):
        raise ValueError("game_pks must be nonempty positive integers")
    if start_date and end_date and start_date > end_date:
        raise ValueError("start_date cannot follow end_date")
    if (start_date and start_date.year not in seasons) or (end_date and end_date.year not in seasons):
        raise ValueError("bounded dates must fall within requested seasons")

    client = _client or StatsApiMlbClient.create(root=root, source_registry=source_registry, offline=offline, refresh=refresh)
    all_records = {name: [] for name in TABLE_NAMES}
    incomplete: list[dict[str, Any]] = []
    raw_by_metadata: dict[str, dict[str, Any]] = {}
    request_windows: list[dict[str, Any]] = []
    with WriterLock(root, "mlb_ingest"):
        state = _state(root)
        schedule_index: dict[int, list[dict[str, Any]]] = {}
        excluded_schedule_index: dict[int, list[dict[str, Any]]] = {}
        for season in seasons:
            for start, end in _bounded_windows(season, cutoff, start_date, end_date):
                for team in teams:
                    scope = {"season": season, "team_id": team, "start_date": start.isoformat(), "end_date": end.isoformat()}
                    request_windows.append(scope)
                    key = _schedule_key(season, team, start, end)
                    checkpoint = state["schedules"].get(key)
                    if checkpoint is not None and not refresh:
                        artifact = client.transport.store.load(checkpoint["metadata_path"])
                        payload = client.transport.store.read(artifact)
                    else:
                        result = client.schedule(team_id=team, start=start, end=end)
                        artifact, payload = result.artifact, result.payload
                    try:
                        rows = schedule_games(payload, expected_start=start, expected_end=end, team_id=team)
                    except TypeError:  # compatibility while the paired normalizer repair lands
                        rows = schedule_games(payload)
                    schedule_artifact = _artifact(artifact, kind="schedule", request_scope=scope)
                    raw_by_metadata[artifact.metadata_path] = schedule_artifact
                    # Advance only after the whole response passed schedule validation.
                    state["schedules"][key] = {"metadata_path": artifact.metadata_path,
                        "payload_sha256": artifact.payload_sha256, "source_revision": artifact.source_revision,
                        "validated": True, "game_count": len(rows), "request_scope": scope}
                    _write(contained_path(root, "ingest/mlb/state.json"), state, immutable=False)
                    for row in rows:
                        pk = row.get("gamePk")
                        if type(pk) is int and (selected_games is None or pk in selected_games):
                            reason = _schedule_cutoff_reason(row, cutoff)
                            if reason is not None:
                                excluded_schedule_index.setdefault(pk, []).append({
                                    "row": dict(row), "artifact": schedule_artifact, "reason": reason})
                                continue
                            schedule_index.setdefault(pk, []).append({"row": dict(row), "artifact": schedule_artifact})
        for pk, hits in sorted(excluded_schedule_index.items()):
            if pk in schedule_index:
                continue
            incomplete.append({"game_pk": pk, "schedule_fetches": len(hits),
                "schedule_lineage": sorted({hit["artifact"]["metadata_path"] for hit in hits}),
                "reason": hits[0]["reason"], "outcome_cutoff": cutoff.isoformat(),
                "official_date": hits[0]["row"].get("officialDate")})
        if selected_games is not None:
            incomplete.extend({"game_pk": pk, "reason": "selected game absent from validated schedule responses", "schedule_fetches": 0}
                              for pk in sorted(selected_games - schedule_index.keys() - excluded_schedule_index.keys()))
        for game_pk in sorted(schedule_index):
            schedule_hits = schedule_index[game_pk]
            try:
                live, box = client.live(game_pk), client.boxscore(game_pk)
                scope = {"game_pk": game_pk}
                live_artifact = _artifact(live.artifact, kind="live", request_scope=scope)
                box_artifact = _artifact(box.artifact, kind="boxscore", request_scope=scope)
                raw_by_metadata[live.artifact.metadata_path] = live_artifact
                raw_by_metadata[box.artifact.metadata_path] = box_artifact
                effective_hit = max(schedule_hits, key=lambda hit: _schedule_rank(hit["row"]))
                records = normalize_game(effective_hit["row"], GameFetch(
                    game_pk=game_pk, schedule_artifacts=tuple(hit["artifact"] for hit in schedule_hits),
                    live_artifact=live_artifact, boxscore_artifact=box_artifact,
                    live=json.loads(live.payload), boxscore=json.loads(box.payload)))
                for name, rows in records.items():
                    all_records[name].extend(rows)
                if any(game.get("is_complete") is not True for game in records["game"]):
                    incomplete.append({"game_pk": game_pk, "schedule_fetches": len(schedule_hits),
                        "schedule_lineage": [hit["artifact"]["metadata_path"] for hit in schedule_hits],
                        "reason": "game is not in a terminal completed state",
                        "completion_statuses": [game.get("completion_status") for game in records["game"]],
                        "observed_plate_appearances": len(records["plate_appearance"])})
            except (IncompleteGamePayload, ValueError, json.JSONDecodeError) as exc:
                item = {"game_pk": game_pk, "schedule_fetches": len(schedule_hits),
                    "schedule_lineage": [hit["artifact"]["metadata_path"] for hit in schedule_hits], "reason": str(exc)}
                reports = getattr(exc, "reports", ())
                if reports:
                    item["validation_reports"] = list(reports)
                incomplete.append(item)
        for name, rows in all_records.items():
            keys = TABLE_CONTRACTS[name].unique
            unique: dict[tuple[Any, ...], dict[str, Any]] = {}
            for row in rows:
                key = tuple(row[column] for column in keys)
                if key in unique and unique[key] != row:
                    raise ValueError(f"conflicting duplicate {name} row for {key}")
                unique[key] = row
            all_records[name] = [unique[key] for key in sorted(unique)]
        mismatches = reconcile(all_records)
        completeness = "complete" if schedule_index and all_records["game"] and not incomplete and not mismatches else "incomplete"
        request_scope = {"seasons": list(seasons), "cutoff": cutoff.isoformat(),
            "team_ids": list(teams), "start_date": start_date.isoformat() if start_date else None,
            "end_date": end_date.isoformat() if end_date else None,
            "game_pks": sorted(selected_games) if selected_games else None}
        exceptional_pa_serialization = any(
            row.get("charged_pitcher_person_id") is not None or row.get("pitcher_charge_rule") is not None
            for row in all_records["plate_appearance"]
        )
        digest_input = {"records": all_records, "mismatch_reports": mismatches,
            "incomplete_games": incomplete, "request_scope": request_scope,
            "source_lineage": sorted(raw_by_metadata)}
        if exceptional_pa_serialization:
            digest_input["serialization_contract"] = EXCEPTIONAL_PA_SERIALIZATION
        digest = hashlib.sha256(_encoded(digest_input)).hexdigest()
        snapshot_id = f"mlb-{min(seasons)}-{max(seasons)}-{digest[:16]}"
        snapshot = contained_path(root, Path("mlb/snapshots") / snapshot_id)
        artifacts: list[dict[str, Any]] = []
        for name, rows in all_records.items():
            result = _parquet(root, Path("mlb/snapshots") / snapshot_id / f"{name}.parquet", name, rows)
            artifacts.append({"path": result.relative_path, "sha256": result.sha256,
                              "row_count": result.row_count, "table": name})
        datasets = {"mismatch_reports.json": mismatches, "incomplete_games.json": incomplete}
        for filename, rows in datasets.items():
            path, payload = snapshot / filename, _encoded(rows)
            _write(path, rows, immutable=True)
            artifacts.append({"path": str(path.relative_to(root)), "sha256": hashlib.sha256(payload).hexdigest(), "row_count": len(rows)})
        manifest = {"schema_version": "1.1.0", "snapshot_id": snapshot_id,
            "provenance": "real", "source_vintage": "retrospective_archived_retrieval",
            "source_id": "mlb_statsapi",
            "completeness_status": completeness, "request_scope": request_scope,
            "schedule_windows": request_windows, "scheduled_game_count": len(schedule_index),
            "normalized_game_count": len(all_records["game"]),
            "source_lineages": sorted(raw_by_metadata.values(), key=lambda row: row["metadata_path"]),
            "artifacts": artifacts, "mismatch_count": len(mismatches),
            "incomplete_game_count": len(incomplete), "watermark_path": "ingest/mlb/state.json"}
        if exceptional_pa_serialization:
            manifest["serialization_contract"] = EXCEPTIONAL_PA_SERIALIZATION
        _write(snapshot / "manifest.json", manifest, immutable=True)
    return manifest
