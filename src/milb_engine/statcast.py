"""Dated manual-import lane for explicitly covered Baseball Savant MiLB exports."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, replace
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping

import pyarrow.parquet as pq

from baseball_core.storage import ImmutableRawStore, WriterLock
from baseball_core.tracking import (
    merge_statcast_batches,
    normalize_statcast_csv,
    reconcile_tracking_with_canonical,
    write_tracking_snapshot,
)


SOURCE_ID = "baseball_savant_milb"
_COVERAGE_BASES = {
    "fsl_since_2021",
    "pcl_2022",
    "charlotte_home_2022",
    "all_aaa_since_2023",
}


def _load_records(path: Path | None) -> list[dict[str, Any]]:
    if path is None:
        return []
    resolved = path.resolve(strict=True)
    if resolved.suffix == ".parquet":
        return pq.read_table(resolved).to_pylist()
    value = json.loads(resolved.read_text(encoding="utf-8"))
    if not isinstance(value, list):
        raise ValueError(f"canonical input must be a list or Parquet table: {path}")
    return value


def _input_lineage(path: Path | None, *, role: str) -> dict[str, Any] | None:
    if path is None:
        return None
    resolved = path.resolve(strict=True)
    return {"role": role, "path": str(resolved),
            "sha256": hashlib.sha256(resolved.read_bytes()).hexdigest(),
            "row_count": len(_load_records(resolved))}


def _canonical_json_lineage(value: Mapping[Any, Any] | Path | None, *, role: str) -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, Path):
        resolved = value.resolve(strict=True)
        content = json.loads(resolved.read_text(encoding="utf-8"))
        return {"role": role, "path": str(resolved),
                "sha256": hashlib.sha256(resolved.read_bytes()).hexdigest(),
                "row_count": len(content), "content": content}
    payload = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return {"role": role, "path": None, "sha256": hashlib.sha256(payload).hexdigest(),
            "row_count": len(value), "content": json.loads(payload)}


def _corroborate_milb_games(
    batch,
    *,
    canonical_games: list[dict[str, Any]],
    canonical_teams: list[dict[str, Any]],
    season: int,
    level: str,
    date_from: date,
    date_to: date,
    allowed_venues: frozenset[str],
    coverage_basis: str,
) -> tuple[Any, tuple[str, ...]]:
    """Require T08 game/team evidence; derive absent CSV venue from the home team."""
    if not canonical_games or not canonical_teams:
        raise ValueError("MiLB manual imports require canonical game and team evidence")
    games = {str(row.get("source_game_id")): row for row in canonical_games
             if row.get("source_game_id") is not None}
    teams = {str(row.get("team_id")): row for row in canonical_teams
             if row.get("team_id") is not None and int(row.get("season", -1)) == season}
    normalized_level = "Single-A" if level == "FSL" else level
    admitted: list[dict[str, Any]] = []
    observed_games: set[str] = set()
    for pitch in batch.pitches:
        source_game_id = str(pitch["source_game_id"])
        game = games.get(source_game_id)
        if game is None:
            raise ValueError(f"MiLB Statcast game {source_game_id} lacks canonical game evidence")
        game_date = date.fromisoformat(str(game.get("official_date")))
        pitch_date = date.fromisoformat(str(pitch["game_date"]))
        if (game_date != pitch_date or not (date_from <= game_date <= date_to) or
                int(game.get("season")) != season):
            raise ValueError(f"MiLB Statcast game {source_game_id} conflicts with canonical season/date")
        game_teams = [teams.get(str(game.get(key))) for key in ("away_team_id", "home_team_id")]
        if any(team is None for team in game_teams):
            raise ValueError(f"MiLB Statcast game {source_game_id} lacks both canonical teams")
        levels = {str(team.get("canonical_level")) for team in game_teams if team is not None}
        if levels != {normalized_level}:
            raise ValueError(
                f"MiLB Statcast game {source_game_id} canonical level {sorted(levels)} "
                f"does not corroborate {normalized_level}"
            )
        home_team = game_teams[1]
        assert home_team is not None
        league_names = {str(team.get("league_name") or "").strip().lower()
                        for team in game_teams if team is not None}
        fsl_names = ({"low-a southeast"} if season == 2021 else {"florida state league"})
        basis = ("all_aaa_since_2023" if season >= 2023 and normalized_level == "AAA" else
                 "fsl_since_2021" if normalized_level == "Single-A" and
                 league_names == fsl_names else
                 "pcl_2022" if season == 2022 and league_names == {"pacific coast league"} else
                 "charlotte_home_2022" if season == 2022 and
                 str(home_team.get("team_name") or "").strip().lower() == "charlotte knights" else None)
        if basis != coverage_basis:
            raise ValueError(f"MiLB Statcast game {source_game_id} lacks canonical league/team coverage evidence")
        # source_venue_id is the provider namespace used by Savant CSV. A T08
        # internal venue UUID or a club's usual park is not evidence of the
        # actual venue for a neutral/temporary game.
        canonical_venue = str(game.get("source_venue_id") or "")
        source_venue = str(pitch.get("venue_id") or "")
        if source_venue and canonical_venue and source_venue != canonical_venue:
            raise ValueError(f"MiLB Statcast game {source_game_id} venue conflicts with canonical home venue")
        resolved_venue = source_venue or canonical_venue
        if not resolved_venue:
            raise ValueError(
                f"MiLB Statcast game {source_game_id} has no canonical actual-venue evidence"
            )
        if allowed_venues and resolved_venue not in allowed_venues:
            raise ValueError(f"MiLB Statcast game {source_game_id} falls outside manifested venues")
        row = dict(pitch)
        row["venue_id"] = resolved_venue
        row["venue_identity_basis"] = ("source_and_canonical_actual_game" if source_venue else
                                       "canonical_actual_game")
        admitted.append(row)
        observed_games.add(source_game_id)
    observations_by_key = {(row["game_id"], row["plate_appearance_id"], row["pitch_number"]): []
                           for row in admitted}
    for row in batch.observations:
        observations_by_key.setdefault(
            (row["game_id"], row["plate_appearance_id"], row["pitch_number"]), []
        ).append(dict(row))
    venue_by_key = {(row["game_id"], row["plate_appearance_id"], row["pitch_number"]): row["venue_id"]
                    for row in admitted}
    observations = []
    for key, rows in observations_by_key.items():
        for row in rows:
            row["venue_id"] = venue_by_key[key]
            observations.append(row)
    return replace(batch, pitches=tuple(admitted), observations=tuple(observations)), tuple(sorted(observed_games))


def validate_milb_export_manifest(value: Mapping[str, Any], payload: bytes) -> dict[str, Any]:
    """Validate the user export's filters and narrow documented coverage basis."""
    required = {
        "schema_version", "source_id", "exported_at", "season", "level",
        "date_from", "date_to", "coverage_basis", "venue_ids", "filters", "payload_sha256",
    }
    missing = sorted(required - set(value))
    if missing:
        raise ValueError(f"MiLB Statcast import manifest lacks: {', '.join(missing)}")
    extra = sorted(set(value) - required)
    if extra:
        raise ValueError(f"MiLB Statcast import manifest has unsupported fields: {', '.join(extra)}")
    if value["schema_version"] != "1.0.0" or value["source_id"] != SOURCE_ID:
        raise ValueError("unsupported MiLB Statcast import manifest")
    digest = hashlib.sha256(payload).hexdigest()
    if value["payload_sha256"] != digest:
        raise ValueError("MiLB Statcast export hash does not match its import manifest")
    try:
        exported_at = datetime.fromisoformat(str(value["exported_at"]).replace("Z", "+00:00"))
        date_from = date.fromisoformat(str(value["date_from"]))
        date_to = date.fromisoformat(str(value["date_to"]))
    except ValueError as exc:
        raise ValueError("invalid MiLB Statcast export date/timestamp") from exc
    if exported_at.tzinfo is None or exported_at.utcoffset() is None:
        raise ValueError("MiLB Statcast exported_at must be timezone-aware")
    season = value["season"]
    level = value["level"]
    basis = value["coverage_basis"]
    venues = value["venue_ids"]
    if type(season) is not int or not 2021 <= season <= 2026:
        raise ValueError("MiLB Statcast season must be within admitted 2021-2026 coverage")
    if date_from > date_to or date_from.year != season or date_to.year != season:
        raise ValueError("MiLB Statcast dates must be ordered within the manifest season")
    if not isinstance(level, str) or not level or basis not in _COVERAGE_BASES:
        raise ValueError("invalid MiLB Statcast level or coverage basis")
    if (not isinstance(venues, list) or any(
            (not isinstance(item, (str, int)) or isinstance(item, bool) or not str(item)) for item in venues)):
        raise ValueError("MiLB Statcast venue_ids must be an explicit array")
    if len({str(item) for item in venues}) != len(venues):
        raise ValueError("MiLB Statcast venue_ids cannot contain duplicates")
    if not isinstance(value["filters"], dict) or not value["filters"]:
        raise ValueError("MiLB Statcast filters must record the user export query")
    allowed = (
        (basis == "fsl_since_2021" and season >= 2021 and level in {"Single-A", "FSL"}) or
        (basis in {"pcl_2022", "charlotte_home_2022"} and season == 2022 and level == "AAA") or
        (basis == "all_aaa_since_2023" and season >= 2023 and level == "AAA")
    )
    if not allowed:
        raise ValueError("MiLB Statcast manifest exceeds documented venue/season/level coverage")
    if basis != "all_aaa_since_2023" and not venues:
        raise ValueError("covered-venue MiLB exports require explicit venue_ids")
    return {
        **dict(value),
        "exported_at": exported_at.astimezone(timezone.utc),
        "date_from": date_from,
        "date_to": date_to,
        "venue_ids": [str(item) for item in venues],
    }


def run_milb_statcast_import(
    *,
    root: Path,
    export_path: Path,
    import_manifest: Path,
    canonical_games: Path | None = None,
    canonical_plate_appearances: Path | None = None,
    canonical_teams: Path | None = None,
    expected_totals: Mapping[str | int, Mapping[str, int]] | Path | None = None,
) -> dict[str, Any]:
    """Archive and normalize a permitted user-created minor-league export."""
    payload = export_path.resolve(strict=True).read_bytes()
    manifest_payload = import_manifest.resolve(strict=True).read_bytes()
    try:
        manifest_value = json.loads(manifest_payload)
    except json.JSONDecodeError as exc:
        raise ValueError("MiLB Statcast import manifest is not valid JSON") from exc
    if not isinstance(manifest_value, Mapping):
        raise ValueError("MiLB Statcast import manifest must be an object")
    validated = validate_milb_export_manifest(manifest_value, payload)
    with WriterLock(root, "statcast_milb_import"):
        artifact = ImmutableRawStore(root).put(
            source_id=SOURCE_ID,
            payload=payload,
            retrieved_at=validated["exported_at"],
            source_revision=f"sha256:{validated['payload_sha256']}",
            request_url=f"file://user-export/{export_path.name}",
            content_type="text/csv",
        )
        batch = normalize_statcast_csv(
            payload,
            source_id=SOURCE_ID,
            level=validated["level"],
            source_revision=artifact.source_revision,
            raw_artifact=artifact.metadata_path,
            expected_start=validated["date_from"],
            expected_end=validated["date_to"],
            expected_season=validated["season"],
        )
        canonical_game_rows = _load_records(canonical_games)
        canonical_team_rows = _load_records(canonical_teams)
        allowed_venues = frozenset(validated["venue_ids"])
        batch, requested_expected_games = _corroborate_milb_games(
            batch, canonical_games=canonical_game_rows, canonical_teams=canonical_team_rows,
            season=validated["season"], level=validated["level"],
            date_from=validated["date_from"], date_to=validated["date_to"],
            allowed_venues=allowed_venues,
            coverage_basis=validated["coverage_basis"],
        )
        batch = merge_statcast_batches([batch])
        expected_total_values = (json.loads(expected_totals.resolve(strict=True).read_text())
                                 if isinstance(expected_totals, Path) else expected_totals)
        reconciliation, crosswalk = reconcile_tracking_with_canonical(
            batch,
            canonical_games=canonical_game_rows,
            canonical_plate_appearances=_load_records(canonical_plate_appearances),
            expected_totals=expected_total_values,
            expected_game_ids=requested_expected_games,
        )
        raw_partition = {
            "source_id": SOURCE_ID,
            "season": validated["season"],
            "level": validated["level"],
            "date_from": validated["date_from"].isoformat(),
            "date_to": validated["date_to"].isoformat(),
            "coverage_basis": validated["coverage_basis"],
            "venue_ids": validated["venue_ids"],
            "filters": validated["filters"],
            "import_manifest_sha256": hashlib.sha256(manifest_payload).hexdigest(),
            **asdict(artifact),
        }
        return write_tracking_snapshot(
            root=root,
            batch=batch,
            source_id=SOURCE_ID,
            request_scope={
                "season": validated["season"],
                "level": validated["level"],
                "date_from": validated["date_from"].isoformat(),
                "date_to": validated["date_to"].isoformat(),
                "coverage_basis": validated["coverage_basis"],
                "venue_ids": validated["venue_ids"],
                "filters": validated["filters"],
                "import_manifest_sha256": hashlib.sha256(manifest_payload).hexdigest(),
                "expected_game_ids": list(requested_expected_games),
                "canonical_corroboration": "game_date_season_both_team_levels_home_venue",
            },
            raw_partitions=[raw_partition],
            reconciliation=reconciliation,
            pa_crosswalk=crosswalk,
            input_lineage=[value for value in (
                _input_lineage(canonical_games, role="canonical_games"),
                _input_lineage(canonical_plate_appearances, role="canonical_plate_appearances"),
                _input_lineage(canonical_teams, role="canonical_teams"),
                _canonical_json_lineage(expected_totals, role="expected_totals"),
            ) if value is not None],
        )
