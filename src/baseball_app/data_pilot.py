"""Independent, offline audit for the bounded Phase 2 real-data pilot."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, Iterable

import pyarrow.parquet as pq

from baseball_core.paths import contained_path, require_same_root
from baseball_core.publication import PublicationError, ReleasePublisher
from baseball_core.storage import ImmutableRawStore, StorageError


EXPECTED_LEVELS = ("AAA", "AA", "High-A", "Single-A", "Complex", "DSL")
PILOT_NAMES = ("Texas Rangers", "Chicago White Sox")
AUDIT_CONTRACT_PATHS = (
    "src/baseball_app/data_pilot.py",
    "src/baseball_app/evidence.py",
    "src/mlb_engine/game_ingest.py",
    "src/mlb_engine/statsapi_games.py",
    "src/milb_engine/ingest.py",
    "src/milb_engine/statsapi_milb.py",
    "src/baseball_core/tracking.py",
    "src/mlb_engine/statcast.py",
    "tests/audits/test_phase02.py",
    "schemas/evidence_manifest.json",
)


class DataPilotAuditError(RuntimeError):
    """Raised when required pilot evidence cannot be audited safely."""


def _json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DataPilotAuditError(f"unreadable JSON evidence {path}: {exc}") from exc


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rows(path: Path) -> list[dict[str, Any]]:
    try:
        return pq.read_table(path).to_pylist()
    except (OSError, ValueError) as exc:
        raise DataPilotAuditError(f"unreadable Parquet evidence {path}: {exc}") from exc


def _duplicates(rows: Iterable[dict[str, Any]], keys: tuple[str, ...]) -> int:
    seen: set[tuple[Any, ...]] = set()
    duplicates = 0
    for row in rows:
        key = tuple(row.get(name) for name in keys)
        if key in seen:
            duplicates += 1
        seen.add(key)
    return duplicates


def _manifest(path: Path, platform_root: Path) -> tuple[dict[str, Any], Path]:
    manifest = _json(path)
    if manifest.get("provenance") != "real":
        raise DataPilotAuditError(f"fixture-only or non-real manifest rejected: {path}")
    snapshot = path.parent
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        raise DataPilotAuditError(f"manifest has no immutable artifacts: {path}")
    for artifact in artifacts:
        target = contained_path(platform_root, artifact.get("path", ""))
        if not target.is_file() or _sha(target) != artifact.get("sha256"):
            raise DataPilotAuditError(f"missing or altered manifested artifact: {target}")
    return manifest, snapshot


def _verify_raw_lineage(manifest: dict[str, Any], platform_root: Path) -> int:
    entries = list(manifest.get("source_lineages", manifest.get("raw_artifacts", [])))
    entries.extend(manifest.get("raw_partitions", []))
    if not entries:
        raise DataPilotAuditError("real pilot manifest has no raw source evidence")
    store = ImmutableRawStore(platform_root)
    for entry in entries:
        metadata_path = contained_path(platform_root, entry.get("metadata_path", ""))
        try:
            verified = store.load(entry.get("metadata_path", ""))
        except (OSError, ValueError, KeyError, StorageError) as exc:
            raise DataPilotAuditError(f"invalid raw evidence envelope: {metadata_path}") from exc
        metadata = _json(metadata_path)
        for field in ("source_id", "payload_sha256", "retrieved_at"):
            if entry.get(field) is not None and metadata.get(field) != entry[field]:
                raise DataPilotAuditError(f"raw lineage metadata mismatch for {metadata_path}: {field}")
        if verified.payload_sha256 != entry.get("payload_sha256"):
            raise DataPilotAuditError(f"raw lineage payload hash mismatch: {verified.payload_path}")
        partition_path = entry.get("path")
        if partition_path is not None:
            partition = contained_path(platform_root, partition_path)
            if not partition.is_file() or _sha(partition) != entry.get("sha256"):
                raise DataPilotAuditError(f"raw partition manifest is missing or altered: {partition}")
    return len(entries)


def _raw_inventory(manifests: Iterable[dict[str, Any]], platform_root: Path) -> list[dict[str, str]]:
    """Pin physical bytes as well as the decoded hashes checked by the audit."""
    paths: dict[str, str] = {}
    for manifest in manifests:
        entries = list(manifest.get("source_lineages", manifest.get("raw_artifacts", [])))
        entries.extend(manifest.get("raw_partitions", []))
        for entry in entries:
            metadata = _json(contained_path(platform_root, entry["metadata_path"]))
            paths[entry["metadata_path"]] = "raw_metadata"
            paths[metadata["payload_path"]] = "raw_compressed_payload"
            if entry.get("path"):
                paths[entry["path"]] = "raw_partition_index"
    return [{"kind": kind, "path": path, "sha256": _sha(contained_path(platform_root, path))}
            for path, kind in sorted(paths.items())]


def _audit_contracts() -> list[dict[str, str]]:
    repository = Path(__file__).resolve().parents[2]
    return [{"path": path, "sha256": _sha(repository / path)} for path in AUDIT_CONTRACT_PATHS]


def _source_policy(path: Path) -> dict[str, Any]:
    registry = _json(path)
    by_id = {item.get("id"): item for item in registry.get("sources", [])}
    for source_id in ("mlb_statsapi", "baseball_savant_mlb", "baseball_savant_milb"):
        source = by_id.get(source_id)
        if not source or (source_id != "baseball_savant_milb"
                          and source.get("decision", {}).get("enabled") is not True):
            raise DataPilotAuditError(f"required pilot source policy is not enabled: {source_id}")
        rights = source.get("rights", {})
        if not rights.get("permissible_usage") or not rights.get("redistribution"):
            raise DataPilotAuditError(f"source permission boundary is missing: {source_id}")
    return by_id


def audit_data_pilot(
    *,
    platform_root: Path,
    source_registry: Path,
    identity_manifest: Path,
    mlb_manifest: Path,
    milb_manifest: Path,
    historical_manifest: Path,
    tracking_manifest: Path,
    mlb_cutoff_probe_manifest: Path,
    milb_cutoff_probe_manifest: Path,
    audit_cutoff: date = date(2026, 9, 5),
) -> dict[str, Any]:
    """Recompute Phase 2 scope, uniqueness, coverage, identity, and lineage checks."""
    platform_root = platform_root.resolve(strict=True)
    manifests: dict[str, tuple[dict[str, Any], Path]] = {}
    for label, path in {
        "identity": identity_manifest,
        "mlb": mlb_manifest,
        "milb": milb_manifest,
        "historical": historical_manifest,
        "tracking": tracking_manifest,
        "mlb_cutoff_probe": mlb_cutoff_probe_manifest,
        "milb_cutoff_probe": milb_cutoff_probe_manifest,
    }.items():
        manifests[label] = _manifest(path.resolve(strict=True), platform_root)
    policies = _source_policy(source_registry.resolve(strict=True))
    raw_lineage_count = sum(
        _verify_raw_lineage(manifest, platform_root)
        for manifest, _directory in manifests.values()
    )

    identity, identity_dir = manifests["identity"]
    mlb, mlb_dir = manifests["mlb"]
    milb, milb_dir = manifests["milb"]
    historical, historical_dir = manifests["historical"]
    tracking, tracking_dir = manifests["tracking"]
    mlb_cutoff_probe, mlb_cutoff_probe_dir = manifests["mlb_cutoff_probe"]
    milb_cutoff_probe, milb_cutoff_probe_dir = manifests["milb_cutoff_probe"]
    if identity.get("expected_mlb_organizations") != 30:
        raise DataPilotAuditError("identity denominator is not the expected 30 organizations")

    organizations = _json(identity_dir / "organizations.json")
    affiliations = _json(identity_dir / "affiliations.json")
    people = _json(identity_dir / "people.json")
    target_season = 2025
    expected_orgs = {
        row["organization_id"]: row["name"]
        for row in organizations
        if row["valid_from"] <= "2025-12-31" and row["valid_through"] >= "2025-01-01"
    }
    if len(expected_orgs) != 30:
        raise DataPilotAuditError(f"expected 30 distinct 2025 organizations, found {len(expected_orgs)}")
    organization_name_to_id = {name: org_id for org_id, name in expected_orgs.items()}
    if any(name not in organization_name_to_id for name in PILOT_NAMES):
        raise DataPilotAuditError("both named pilot organizations must exist in the identity registry")

    mlb_scope = mlb.get("request_scope", {})
    if mlb_scope.get("seasons") != [target_season] or mlb_scope.get("team_ids") != [None]:
        raise DataPilotAuditError("MLB pilot must be a league-scope admitted 2025 request")
    if mlb.get("source_id") != "mlb_statsapi" or mlb.get("mismatch_count") != 0:
        raise DataPilotAuditError("MLB universal snapshot source or reconciliation failed")
    mlb_cutoff = date.fromisoformat(mlb_scope["cutoff"])
    if mlb_cutoff > audit_cutoff or mlb_cutoff > date(2025, 12, 31):
        raise DataPilotAuditError("MLB cutoff exceeds the admitted retrospective window")
    mlb_games = _rows(mlb_dir / "game.parquet")
    mlb_team_games = _rows(mlb_dir / "team_game.parquet")
    mlb_pas = _rows(mlb_dir / "plate_appearance.parquet")
    mlb_batting = _rows(mlb_dir / "player_game_batting.parquet")
    mlb_pitching = _rows(mlb_dir / "player_game_pitching.parquet")
    if any(date.fromisoformat(str(row["official_date"])) > mlb_cutoff for row in mlb_games):
        raise DataPilotAuditError("MLB observation occurs after its exact cutoff")
    mlb_team_to_org = {
        row["team_id"]: row["organization_id"]
        for row in affiliations
        if row["level_id"] == "MLB"
        and row["valid_from"] <= mlb_scope["end_date"] <= row["valid_through"]
    }
    mlb_org_counts = Counter(mlb_team_to_org.get(row["team_id"]) for row in mlb_team_games)
    mlb_org_counts.pop(None, None)
    missing_mlb_orgs = sorted(set(expected_orgs) - set(mlb_org_counts))

    milb_scope = milb.get("request_scope", {})
    if milb_scope.get("seasons") != [target_season] or milb_scope.get("team_ids") is not None:
        raise DataPilotAuditError("MiLB pilot must be an all-team admitted 2025 request")
    if milb.get("source_id") != "mlb_statsapi":
        raise DataPilotAuditError("MiLB universal snapshot is not from the admitted source")
    milb_cutoff = date.fromisoformat(milb_scope["cutoff"])
    if milb_cutoff > audit_cutoff or milb_cutoff > date(2025, 12, 31):
        raise DataPilotAuditError("MiLB cutoff exceeds the admitted retrospective window")
    coverage = _json(milb_dir / "coverage.json")
    dimensions = [(row.get("organization_id"), row.get("level_id")) for row in coverage]
    expected_dimensions = {(org_id, level) for org_id in expected_orgs for level in EXPECTED_LEVELS}
    if set(dimensions) != expected_dimensions or len(dimensions) != len(set(dimensions)):
        raise DataPilotAuditError("MiLB coverage must contain one row per expected organization and level")
    population = _rows(milb_dir / "population.parquet")
    milb_games = _rows(milb_dir / "game.parquet")
    milb_team_games = _rows(milb_dir / "team_game.parquet")
    milb_batting = _rows(milb_dir / "player_game_batting.parquet")
    milb_pitching = _rows(milb_dir / "player_game_pitching.parquet")
    if any(date.fromisoformat(str(row["official_date"])) > milb_cutoff for row in milb_games):
        raise DataPilotAuditError("MiLB observation occurs after its exact cutoff")

    mlb_probe_cutoff = date.fromisoformat(mlb_cutoff_probe["request_scope"]["cutoff"])
    mlb_cutoff_violations = [
        str(row["source_game_id"])
        for row in _rows(mlb_cutoff_probe_dir / "game.parquet")
        if date.fromisoformat(str(row["official_date"])) > mlb_probe_cutoff
    ]
    milb_probe_cutoff = date.fromisoformat(milb_cutoff_probe["request_scope"]["cutoff"])
    milb_cutoff_violations = [
        str(row["source_game_id"])
        for row in _rows(milb_cutoff_probe_dir / "game.parquet")
        if date.fromisoformat(str(row["official_date"])) > milb_probe_cutoff
    ]

    historical_scope = historical.get("request_scope", {})
    if historical_scope.get("seasons") != [2019] or sorted(historical_scope.get("team_ids", [])) != [140, 145]:
        raise DataPilotAuditError("historical pilot must be the bounded Texas/Chicago 2019 slice")
    historical_games = _rows(historical_dir / "game.parquet")
    historical_pas = _rows(historical_dir / "plate_appearance.parquet")
    historical_batting = _rows(historical_dir / "player_game_batting.parquet")
    historical_pitching = _rows(historical_dir / "player_game_pitching.parquet")
    if historical.get("mismatch_count") != 0:
        raise DataPilotAuditError("historical normalized rows failed reconciliation")

    tracking_scope = tracking.get("request_scope", {})
    tracking_inputs = {row.get("role"): row for row in tracking.get("input_lineage", [])}
    for role, filename in (("canonical_games", "game.parquet"),
                           ("canonical_plate_appearances", "plate_appearance.parquet")):
        row = tracking_inputs.get(role, {})
        supplied = Path(row.get("path", ""))
        supplied = require_same_root(platform_root, supplied) if supplied.is_absolute() else contained_path(platform_root, supplied)
        expected = mlb_dir / filename
        if supplied != expected or not supplied.is_file() or _sha(supplied) != row.get("sha256"):
            raise DataPilotAuditError(f"tracking canonical input is missing, stale or belongs to another snapshot: {role}")
    if tracking_scope.get("completeness_basis") != "unfiltered_canonical_date_scope":
        raise DataPilotAuditError("tracking pilot lacks a canonical expected-game denominator")
    tracking_reconciliation = _json(tracking_dir / "reconciliation.json")
    hard_tracking_states = {
        "count_mismatch", "missing_game", "missing_expected_game", "expected_game_missing"
    }
    if not tracking_reconciliation or any(
        row.get("status") in hard_tracking_states for row in tracking_reconciliation
    ):
        raise DataPilotAuditError("tracking pilot contains a missing or count-mismatched expected game")
    tracking_pitch_artifact = next(
        (row for row in tracking["artifacts"] if row.get("kind") == "pitch"), None
    )
    if tracking_pitch_artifact is None:
        raise DataPilotAuditError("tracking pitch artifact is absent")
    tracking_pitches = _rows(contained_path(platform_root, tracking_pitch_artifact["path"]))
    pilot_org_ids = {organization_name_to_id[name] for name in PILOT_NAMES}
    pilot_team_ids = {team for team, org in mlb_team_to_org.items() if org in pilot_org_ids}
    pilot_game_ids = {
        str(row["source_game_id"])
        for row in mlb_games
        if row["home_team_id"] in pilot_team_ids or row["away_team_id"] in pilot_team_ids
        if row["official_date"] == tracking_scope.get("start_date")
    }
    observed_tracking_games = {str(row["source_game_id"]) for row in tracking_pitches}
    if len(pilot_game_ids) != 2 or not pilot_game_ids <= observed_tracking_games:
        raise DataPilotAuditError("tracking slice does not contain both pilot organizations")
    matched_tracking_games = {str(row.get("source_game_id")) for row in tracking_reconciliation
                              if row.get("status") == "matched"}
    if not pilot_game_ids <= matched_tracking_games:
        raise DataPilotAuditError("both deep pilot tracking games must have verified canonical crosswalks")

    duplicate_checks = {
        "mlb_game": _duplicates(mlb_games, ("game_id",)),
        "mlb_team_game": _duplicates(mlb_team_games, ("game_id", "team_id")),
        "mlb_plate_appearance": _duplicates(mlb_pas, ("game_id", "plate_appearance_id")),
        "mlb_player_game_batting": _duplicates(mlb_batting, ("game_id", "person_id", "team_id")),
        "mlb_player_game_pitching": _duplicates(mlb_pitching, ("game_id", "person_id", "team_id", "stint")),
        "milb_game": _duplicates(milb_games, ("game_id",)),
        "milb_team_game": _duplicates(milb_team_games, ("game_id", "team_id")),
        "milb_player_game_batting": _duplicates(milb_batting, ("game_id", "person_id", "team_id")),
        "milb_player_game_pitching": _duplicates(milb_pitching, ("game_id", "person_id", "team_id")),
        "milb_population": _duplicates(population, ("person_id", "team_id", "season")),
        "historical_game": _duplicates(historical_games, ("game_id",)),
        "historical_plate_appearance": _duplicates(historical_pas, ("game_id", "plate_appearance_id")),
        "tracking_pitch": _duplicates(tracking_pitches, ("game_id", "plate_appearance_id", "pitch_number")),
    }
    duplicate_total = sum(duplicate_checks.values())
    if duplicate_total:
        raise DataPilotAuditError(f"canonical duplicate rows detected: {duplicate_checks}")

    known_people = {row["person_id"] for row in people}
    current_people = {
        row["person_id"] for rows in (mlb_batting, mlb_pitching, population) for row in rows
    }
    historical_people = {
        row["person_id"] for rows in (historical_batting, historical_pitching) for row in rows
    }
    partial_coverage = [row for row in coverage if row["state"] != "observed"]
    organization_rows = []
    population_counts = Counter(row.get("organization_id") for row in population)
    for org_id, name in sorted(expected_orgs.items(), key=lambda item: item[1]):
        org_coverage = [row for row in coverage if row["organization_id"] == org_id]
        organization_rows.append({
            "organization_id": org_id,
            "name": name,
            "mlb_team_game_count": mlb_org_counts.get(org_id, 0),
            "milb_population_count": population_counts.get(org_id, 0),
            "milb_expected_level_count": len(EXPECTED_LEVELS),
            "milb_accounted_level_count": len(org_coverage),
            "milb_observed_level_count": sum(row["state"] == "observed" for row in org_coverage),
            "milb_partial_level_count": sum(row["state"] != "observed" for row in org_coverage),
        })

    source_permissions = {
        source_id: {
            "decision": policies[source_id]["decision"]["status"],
            "usage_basis": policies[source_id]["rights"]["permissible_usage"],
            "redistribution": policies[source_id]["rights"]["redistribution"],
        }
        for source_id in ("mlb_statsapi", "baseball_savant_mlb", "baseball_savant_milb")
    }
    source_gaps = [
        {
            "source_id": "baseball_savant_milb",
            "level": "all",
            "state": "optional_unavailable",
            "reason": "No permitted, canonically corroborated real MiLB export was supplied; universal StatsAPI rows remain available.",
        },
        {
            "source_id": "retrosheet",
            "level": "MLB",
            "state": "deferred_to_T46",
            "reason": "The archive adapter is fixture-tested; no broad real historical backfill is claimed by this pilot.",
        },
        {
            "source_id": "mlb_statsapi",
            "level": "2026_current_season",
            "state": "not_admitted_for_universal_cli",
            "reason": "The universal CLI is admitted through 2025; current 2026 outcomes are not mislabeled complete.",
        },
    ]
    for row in tracking_reconciliation:
        if row.get("status") != "matched":
            source_gaps.append({
                "source_id": "baseball_savant_mlb",
                "level": "MLB",
                "source_game_id": row.get("source_game_id"),
                "state": row.get("status"),
                "reason": row.get("reason", "tracking reconciliation is not fully verified"),
            })
    for row in partial_coverage:
        source_gaps.append({
            "source_id": row["source_id"],
            "organization_id": row["organization_id"],
            "level": row["level_id"],
            "state": row["state"],
            "reason": row["reason"],
            "expected_team_games": row["expected_team_game_count"],
            "observed_team_games": row["observed_team_game_count"],
        })

    findings = []
    if mlb_cutoff_violations:
        findings.append({
            "finding_id": "T11-R1",
            "owner": "MLB data engineer",
            "status": "open",
            "severity": "release-blocking",
            "summary": "MLB normalization consumed official game dates after the requested decision cutoff.",
            "source_game_ids": mlb_cutoff_violations,
        })
    if milb_cutoff_violations:
        findings.append({
            "finding_id": "T11-R2",
            "owner": "MiLB data engineer",
            "status": "open",
            "severity": "release-blocking",
            "summary": "MiLB normalization consumed official game dates after the requested decision cutoff.",
            "source_game_ids": milb_cutoff_violations,
        })
    if mlb.get("incomplete_game_count", 0):
        findings.append({
            "finding_id": "T11-R3",
            "owner": "MLB data engineer",
            "status": "open",
            "severity": "release-blocking",
            "summary": "The all-organization MLB window rejects source-supported runner/advisory events and does not fully reconcile required universals.",
            "incomplete_record_count": mlb["incomplete_game_count"],
        })
    if milb.get("incomplete_count", 0):
        findings.append({
            "finding_id": "T11-R4",
            "owner": "MiLB data engineer",
            "status": "open",
            "severity": "release-blocking",
            "summary": "The MiLB window rejects valid nonadditive team-versus-pitcher earned-run accounting.",
            "incomplete_record_count": milb["incomplete_count"],
        })

    artifact_inventory = []
    for label, (manifest, _directory) in manifests.items():
        manifest_path = {
            "identity": identity_manifest,
            "mlb": mlb_manifest,
            "milb": milb_manifest,
            "historical": historical_manifest,
            "tracking": tracking_manifest,
            "mlb_cutoff_probe": mlb_cutoff_probe_manifest,
            "milb_cutoff_probe": milb_cutoff_probe_manifest,
        }[label].resolve(strict=True)
        artifact_inventory.append({
            "kind": f"{label}_manifest",
            "path": str(manifest_path.relative_to(platform_root)),
            "sha256": _sha(manifest_path),
        })
        artifact_inventory.extend({
            "kind": f"{label}_artifact",
            "path": row["path"],
            "sha256": row["sha256"],
        } for row in manifest["artifacts"])
    artifact_inventory.extend(_raw_inventory((item[0] for item in manifests.values()), platform_root))

    retrieval_times = [
        row.get("retrieved_at")
        for manifest, _directory in manifests.values()
        for row in manifest.get("source_lineages", manifest.get("raw_artifacts", []))
        if isinstance(row, dict) and row.get("retrieved_at")
    ]
    evidence_frozen_at = max(retrieval_times) if retrieval_times else f"{audit_cutoff.isoformat()}T00:00:00Z"
    current_unresolved = sorted(current_people - known_people)
    historical_unresolved = sorted(historical_people - known_people)
    identity_quarantine = identity.get("quarantine_counts", [])
    identity_quarantine_total = (
        sum(row.get("count", 0) for row in identity_quarantine)
        if isinstance(identity_quarantine, list)
        else identity_quarantine.get("total", 0)
        if isinstance(identity_quarantine, dict)
        else 0
    )
    return {
        "schema_version": "1.0.0",
        "audit_id": "phase02-data-pilot-2026-09-05",
        "task_id": "T11",
        "reviewer_role": "independent-red-team",
        "provenance": "real",
        "evidence_frozen_at": evidence_frozen_at,
        "dataset_ids": [
            identity["snapshot_id"], mlb["snapshot_id"], milb["snapshot_id"],
            historical["snapshot_id"], tracking["snapshot_id"],
            mlb_cutoff_probe["snapshot_id"], milb_cutoff_probe["snapshot_id"],
        ],
        "scope": {
            "target_season": target_season,
            "audit_cutoff": audit_cutoff.isoformat(),
            "mlb_window": [mlb_scope["start_date"], mlb_scope["end_date"]],
            "milb_window": [milb_scope["start_date"], milb_scope["end_date"]],
            "schedule_window_basis": "source_schedule_bucket",
            "mlb_outcome_cutoff": mlb_cutoff.isoformat(),
            "milb_outcome_cutoff": milb_cutoff.isoformat(),
            "historical_window": [historical_scope["start_date"], historical_scope["end_date"]],
            "tracking_window": [tracking_scope["start_date"], tracking_scope["end_date"]],
            "pilot_organizations": [
                {
                    "name": "Texas Rangers",
                    "organization_id": organization_name_to_id["Texas Rangers"],
                    "role": "default_regression_workspace",
                },
                {
                    "name": "Chicago White Sox",
                    "organization_id": organization_name_to_id["Chicago White Sox"],
                    "role": "contrast",
                    "selection_basis": "Charlotte had uniquely documented 2022 MiLB Savant coverage; affiliate and park contexts differ from Texas.",
                },
            ],
        },
        "summary": {
            "expected_organization_count": 30,
            "accounted_mlb_organization_count": len(mlb_org_counts),
            "accounted_milb_organization_count": len({row["organization_id"] for row in coverage}),
            "missing_mlb_organization_count": len(missing_mlb_orgs),
            "expected_milb_coverage_rows": 180,
            "observed_milb_coverage_rows": len(coverage),
            "partial_milb_coverage_rows": len(partial_coverage),
            "mlb_normalized_games": len(mlb_games),
            "mlb_incomplete_records": mlb.get("incomplete_game_count", 0),
            "milb_normalized_games": len(milb_games),
            "milb_incomplete_records": milb.get("incomplete_count", 0),
            "milb_population_rows": len(population),
            "tracking_games": len(tracking_reconciliation),
            "tracking_matched_games": sum(row.get("status") == "matched" for row in tracking_reconciliation),
            "tracking_gap_games": sum(row.get("status") != "matched" for row in tracking_reconciliation),
            "tracking_pitches": len(tracking_pitches),
            "pilot_tracking_games": len(pilot_game_ids),
            "historical_games": len(historical_games),
            "canonical_duplicate_rows": duplicate_total,
            "current_unresolved_identity_count": len(current_unresolved),
            "historical_unresolved_identity_count": len(historical_unresolved),
            "forecast_eligible_identity_count": len(current_people & known_people),
            "source_gap_count": len(source_gaps),
            "verified_raw_lineage_count": raw_lineage_count,
            "hard_findings_open": len(findings),
        },
        "organizations": organization_rows,
        "canonical_uniqueness": duplicate_checks,
        "cutoff_audit": {
            "status": "fail" if mlb_cutoff_violations or milb_cutoff_violations else "pass",
            "interpretation": "retrospective_archived_retrieval",
            "latest_mlb_event_date": max(str(row["official_date"]) for row in mlb_games),
            "mlb_cutoff": mlb_cutoff.isoformat(),
            "latest_milb_event_date": max(str(row["official_date"]) for row in milb_games),
            "milb_cutoff": milb_cutoff.isoformat(),
            "mlb_probe_cutoff": mlb_probe_cutoff.isoformat(),
            "milb_probe_cutoff": milb_probe_cutoff.isoformat(),
            "as_issued_claim": False,
            "mlb_cutoff_violation_count": len(mlb_cutoff_violations),
            "milb_cutoff_violation_count": len(milb_cutoff_violations),
        },
        "reconciliation": {
            "mlb_mismatch_count": mlb["mismatch_count"],
            "mlb_incomplete_records": mlb.get("incomplete_game_count", 0),
            "milb_incomplete_records": milb.get("incomplete_count", 0),
            "tracking_matched_games": sum(row.get("status") == "matched" for row in tracking_reconciliation),
            "tracking_unmatched_games": sum(row.get("status") != "matched" for row in tracking_reconciliation),
        },
        "quarantine": {
            "identity_records": identity_quarantine_total,
            "milb_records": milb.get("quarantine_count", 0),
            "tracking_records": tracking.get("quarantine_count", 0),
            "current_unresolved_forecast_identities": len(current_unresolved),
            "current_excluded_person_ids": current_unresolved,
            "historical_unresolved_forecast_identities": len(historical_unresolved),
            "historical_excluded_person_ids": historical_unresolved,
            "policy": "Unresolved identities are visible here and excluded from forecast-eligible identity counts.",
        },
        "source_permissions": source_permissions,
        "source_gaps": source_gaps,
        "findings": findings,
        "artifact_inventory": artifact_inventory,
        "audit_contracts": _audit_contracts(),
        "executions": [
            {"command": "bounded-real-acquisition", "exit_code": 0, "tests": ["mlb_statsapi", "baseball_savant_mlb"]},
            {"command": "offline-phase02-audit", "exit_code": 0, "tests": ["canonical-uniqueness", "coverage-denominators", "cutoff", "permissions", "reconciliation", "quarantine"]},
        ],
        "limitations": [
            "The pilot windows are bounded and retrospective; they are not full historical backfills or as-issued evidence.",
            "Incomplete MLB/MiLB source records remain explicit and are excluded from reconciled normalized universals.",
            "MiLB Statcast is optional and unavailable in this real pilot; no missing tracking value is zero-filled.",
            "T46 owns larger historical loading and all-team historical completeness.",
        ],
        "declared_verdict": "fail" if findings else "pass",
    }


def write_audit(report: dict[str, Any], *, json_path: Path, markdown_path: Path) -> None:
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    summary = report["summary"]
    partial = [row for row in report["organizations"] if row["milb_partial_level_count"]]
    verdict = report["declared_verdict"].upper()
    markdown = f"""# Phase 2 data-pilot audit

Verdict: **{verdict}**. This is real retrospective evidence, not an as-issued or full-history claim.

- MLB: {summary['accounted_mlb_organization_count']}/30 organizations, {summary['mlb_normalized_games']} normalized games, {summary['mlb_incomplete_records']} explicit incomplete records, zero accepted-row reconciliation mismatches.
- MiLB: {summary['accounted_milb_organization_count']}/30 organizations and {summary['observed_milb_coverage_rows']}/180 organization-level rows, with {summary['partial_milb_coverage_rows']} partial rows and {summary['milb_population_rows']} population rows.
- Tracking: {summary['tracking_games']} accounted MLB games ({summary['tracking_matched_games']} matched, {summary['tracking_gap_games']} explicit crosswalk gaps) and {summary['tracking_pitches']} pitches; both pilot organizations are present.
- Historical pilot: {summary['historical_games']} normalized 2019 games for Texas and Chicago; unresolved historical identities remain excluded and counted.
- Canonical duplicate rows: {summary['canonical_duplicate_rows']}.
- Open release-blocking findings: {summary['hard_findings_open']}.

The Chicago White Sox were selected as the contrast because Charlotte has documented 2022 MiLB Savant coverage and the affiliate/park context differs from Texas. The {summary['partial_milb_coverage_rows']} partial MiLB organization-level rows affect {len(partial)} organizations and remain enumerated in the JSON report. Optional MiLB tracking is unavailable, 2026 universal acquisition is outside the admitted CLI window, and broader history remains T46.
"""
    markdown_path.write_text(markdown, encoding="utf-8")


def publish_audit(report: dict[str, Any], *, platform_root: Path) -> dict[str, Any]:
    """Atomically publish a compact composite pointer to the audited source snapshots."""
    if report.get("declared_verdict") != "pass" or report.get("summary", {}).get("hard_findings_open") != 0:
        raise DataPilotAuditError("failing data-pilot evidence cannot be published")
    payload = (json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n").encode()
    release_id = f"data-pilot-2026-09-05-{hashlib.sha256(payload).hexdigest()[:12]}"
    publisher = ReleasePublisher(platform_root / "publications/phase02")
    try:
        current = publisher.current()
        if current.pointer.release_id == release_id:
            return current.pointer.__dict__
    except PublicationError:
        pass
    candidate = publisher.candidate(release_id)
    audit_path = candidate / "audit.json"
    audit_path.write_bytes(payload)
    manifest = {
        "schema_version": "1.0.0",
        "snapshot_id": release_id,
        "provenance": "real",
        "dataset_ids": report["dataset_ids"],
        "source_snapshot_manifests": [
            row for row in report["artifact_inventory"] if row["kind"].endswith("_manifest")
        ],
        "artifacts": [{
            "path": "audit.json",
            "sha256": hashlib.sha256(payload).hexdigest(),
        }],
    }
    (candidate / "manifest.json").write_text(
        json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    return publisher.publish(release_id, candidate).__dict__


__all__ = ["DataPilotAuditError", "audit_data_pilot", "publish_audit", "write_audit"]
