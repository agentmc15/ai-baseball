"""Additive compatibility evidence for the frozen T11 data-pilot audit.

The Phase 2 report remains the historical record of the accepted source bytes and
facts.  This module binds a fresh offline audit of those bytes to the current audit
contracts after later, opt-in ingestion repairs change their source hashes.
"""

from __future__ import annotations

import hashlib
import gzip
import json
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Mapping

import pyarrow.parquet as pq

from baseball_app.data_pilot import _verify_raw_lineage
from baseball_core.identity import stable_internal_id
from mlb_engine.statsapi_games import reconcile
from milb_engine.statsapi_milb import resolve_schedule_lifecycles


class DataPilotRevalidationError(ValueError):
    """Raised when current code cannot revalidate the frozen data-pilot facts."""


REQUIRED_REPAIR_KINDS = frozenset({
    "milb_historical_class", "mlb_event_charge", "mlb_event_charge_replay",
    "training_audit_cli",
    "milb_lifecycle",
})
REVALIDATION_CONTRACT_PATHS = (
    "src/baseball_app/data_pilot_revalidation.py",
    "tests/audits/test_data_pilot_revalidation.py",
)


def _canonical_sha(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _without_contracts(report: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in report.items() if key != "audit_contracts"}


def _verify_current_contracts(
    contracts: Iterable[Mapping[str, str]], *, repository_root: Path
) -> list[dict[str, str]]:
    verified: list[dict[str, str]] = []
    root = repository_root.resolve(strict=True)
    for contract in contracts:
        relative = contract.get("path")
        expected = contract.get("sha256")
        if not relative or not expected:
            raise DataPilotRevalidationError("current audit contract is missing path or sha256")
        path = (root / relative).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():
            raise DataPilotRevalidationError(f"audit contract escapes repository: {relative}")
        actual = _file_sha(path)
        if actual != expected:
            raise DataPilotRevalidationError(f"current audit contract hash mismatch: {relative}")
        verified.append({"path": relative, "sha256": actual})
    if not verified:
        raise DataPilotRevalidationError("current offline audit supplied no code contracts")
    return verified


def _verify_repair_evidence(
    evidence: Iterable[Mapping[str, str]], *, repository_root: Path, platform_root: Path
) -> list[dict[str, str]]:
    roots = {"repository": repository_root.resolve(strict=True),
             "platform": platform_root.resolve(strict=True)}
    verified: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in evidence:
        kind = item.get("kind", "")
        scope = item.get("scope", "")
        relative = item.get("path", "")
        expected = item.get("sha256", "")
        if kind in seen:
            raise DataPilotRevalidationError(f"duplicate repair evidence kind: {kind}")
        if scope not in roots or not relative or not expected:
            raise DataPilotRevalidationError(f"invalid repair evidence declaration: {kind or '<missing>'}")
        root = roots[scope]
        path = (root / relative).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file() or _file_sha(path) != expected:
            raise DataPilotRevalidationError(f"repair evidence missing or altered: {kind}")
        seen.add(kind)
        verified.append({"kind": kind, "scope": scope, "path": relative, "sha256": expected})
    missing = REQUIRED_REPAIR_KINDS - seen
    if missing:
        raise DataPilotRevalidationError(
            "missing required source-repair evidence: " + ", ".join(sorted(missing))
        )
    return sorted(verified, key=lambda row: row["kind"])


def _successor_documents(
    repairs: Iterable[Mapping[str, str]], *, repository_root: Path, base_event: Mapping[str, Any]
) -> list[tuple[str, dict[str, Any]]]:
    """Validate an ordered repair chain while allowing only its tip to match current code."""
    by_kind = {row["kind"]: row for row in repairs}
    predecessor_path = by_kind["mlb_event_charge"]["path"]
    predecessor_sha = by_kind["mlb_event_charge"]["sha256"]
    parser = next(
        row for row in base_event.get("implementation", {}).get("files", [])
        if row.get("path") == "src/mlb_engine/statsapi_games.py"
    )
    predecessor_code = parser["t18_repair_sha256"]
    output: list[tuple[str, dict[str, Any]]] = []
    for kind in ("mlb_may_events", "mlb_august_events", "mlb_september_events"):
        if kind not in by_kind:
            continue
        doc = json.loads((repository_root / by_kind[kind]["path"]).read_text())
        previous = doc.get("previous_repair", {})
        successor = doc.get("code_successor", {})
        tests = doc.get("tests", {})
        preserved_tests = tests.get("preserved_test_files", [])
        if (doc.get("task_id") != "T18"
                or previous.get("path") != predecessor_path
                or previous.get("sha256") != predecessor_sha
                or successor.get("path") != "src/mlb_engine/statsapi_games.py"
                or successor.get("previous_sha256") != predecessor_code
                or _file_sha(repository_root / tests.get("path", "missing")) != tests.get("sha256")
                or any(_file_sha(repository_root / row["path"]) != row["sha256"]
                       for row in preserved_tests)):
            raise DataPilotRevalidationError(f"{kind} breaks the explicit repair predecessor chain")
        output.append((kind, doc))
        predecessor_path = by_kind[kind]["path"]
        predecessor_sha = by_kind[kind]["sha256"]
        predecessor_code = successor.get("current_sha256")
    if output and _file_sha(repository_root / output[-1][1]["code_successor"]["path"]) != predecessor_code:
        raise DataPilotRevalidationError("current MLB parser does not match the repair-chain tip")
    return output


def _validate_cli_successor(
    repairs: Iterable[Mapping[str, str]], *, repository_root: Path,
    historical: Mapping[str, Any],
) -> dict[str, Any]:
    """Bind the narrow training-audit CLI addition to its recorded predecessor."""
    by_kind = {row["kind"]: row for row in repairs}
    row = by_kind["training_audit_cli"]
    doc = json.loads((repository_root / row["path"]).read_text())
    prior = next(
        item for item in historical.get("additive_code_repairs", [])
        if item.get("path") == "src/baseball_app/cli.py"
    )
    successor = doc.get("code_successor", {})
    tests = doc.get("tests", {})
    test_files = tests.get("files", [])
    if (doc.get("task_id") != "T18"
            or doc.get("change") != "additive_offline_training_readiness_audit_cli"
            or successor.get("path") != prior.get("path")
            or successor.get("previous_sha256") != prior.get("new_sha256")
            or successor.get("current_sha256") != _file_sha(repository_root / prior["path"])
            or not test_files
            or any(_file_sha(repository_root / item["path"]) != item.get("sha256")
                   for item in test_files)
            or tests.get("passed", 0) < 1
            or tests.get("network_access") is not False
            or doc.get("preserved_behavior") != [
                "audit data-pilot arguments and dispatch remain unchanged",
                "ingest command arguments and dispatch remain unchanged",
            ]):
        raise DataPilotRevalidationError("training-audit CLI successor proof is invalid")
    return doc


def _validate_milb_lifecycle_successor(
    repairs: Iterable[Mapping[str, str]], *, repository_root: Path,
    platform_root: Path, historical: Mapping[str, Any],
) -> dict[str, Any]:
    """Validate the explicit two-file MiLB repair and its preserved raw source proof."""
    by_kind = {row["kind"]: row for row in repairs}
    row = by_kind["milb_lifecycle"]
    doc = json.loads((repository_root / row["path"]).read_text())
    previous = doc.get("previous_repair", {})
    predecessor = doc.get("accepted_code_predecessor_proof", {})
    changes = predecessor.get("files", [])
    tests = doc.get("tests", {})
    expected_old = {
        item["path"]: item["new_sha256"]
        for item in historical.get("additive_code_repairs", [])
        if item["path"] in {"src/milb_engine/ingest.py", "src/milb_engine/statsapi_milb.py"}
    }
    predecessor_path = repository_root / predecessor.get("path", "missing")
    if (doc.get("task_id") != "T18"
            or previous.get("path") != by_kind["milb_historical_class"]["path"]
            or previous.get("sha256") != by_kind["milb_historical_class"]["sha256"]
            or _file_sha(predecessor_path) != predecessor.get("sha256")
            or {item.get("path"): item.get("previous_sha256") for item in changes} != expected_old
            or any(_file_sha(repository_root / item["path"]) != item.get("current_sha256")
                   for item in changes)
            or _file_sha(repository_root / tests.get("path", "missing")) != tests.get("sha256")
            or tests.get("passed", 0) < 1):
        raise DataPilotRevalidationError("MiLB lifecycle successor proof is invalid")
    predecessor_doc = json.loads(predecessor_path.read_text())
    predecessor_members = {item["path"]: item["sha256"]
                           for item in predecessor_doc.get("repository_members", [])}
    if any(predecessor_members.get(path) != sha for path, sha in expected_old.items()):
        raise DataPilotRevalidationError("MiLB lifecycle predecessor report does not bind old code")

    source = doc.get("source_snapshot", {})
    metadata_path = platform_root / source.get("metadata_path", "missing")
    payload_path = platform_root / source.get("payload_path", "missing")
    if (_file_sha(metadata_path) != source.get("metadata_sha256")
            or _file_sha(payload_path) != source.get("compressed_payload_sha256")):
        raise DataPilotRevalidationError("MiLB lifecycle source proof drifted")
    payload = gzip.decompress(payload_path.read_bytes())
    if hashlib.sha256(payload).hexdigest() != source.get("source_payload_sha256"):
        raise DataPilotRevalidationError("MiLB lifecycle source payload digest differs")
    schedule = json.loads(payload)
    games = [game for day in schedule.get("dates", []) for game in day.get("games", [])]
    ref = {"metadata_path": source["metadata_path"],
           "payload_sha256": source["source_payload_sha256"],
           "source_revision": "sha256:" + source["source_payload_sha256"],
           "request_scope": {"kind": "schedule", "season": 2025, "sport_id": 11,
                             "start_date": "2025-04-01", "end_date": "2025-04-30"}}
    resolution = resolve_schedule_lifecycles(
        [(game, ref) for game in games], requested_end=date(2025, 4, 30),
        outcome_cutoff=date(2025, 12, 31),
    )
    actual = doc.get("actual_april_cached_selection", {})
    if (len(games) != actual.get("schedule_rows")
            or len(resolution.selected) != actual.get("unique_game_pks")
            or len(resolution.evidence) != actual.get("lifecycle_evidence_rows")
            or len(resolution.pending) != doc.get("manifest_interface", {}).get("lifecycle_pending_count")):
        raise DataPilotRevalidationError("MiLB lifecycle raw replay counts differ")
    replay = doc.get("replay", {})
    if replay.get("status") != "complete_bounded_game_integration":
        raise DataPilotRevalidationError("MiLB lifecycle bounded integration replay is incomplete")
    manifest_path = platform_root / replay.get("manifest_path", "missing")
    if _file_sha(manifest_path) != replay.get("manifest_sha256"):
        raise DataPilotRevalidationError("MiLB lifecycle bounded replay manifest drifted")
    manifest = json.loads(manifest_path.read_text())
    counts = manifest.get("counts", {})
    if (manifest.get("snapshot_id") != replay.get("snapshot_id")
            or manifest.get("request_scope") != replay.get("request_scope")
            or manifest.get("completeness_status") != "complete"
            or manifest.get("incomplete_count") != 0 or replay.get("incomplete_count") != 0
            or manifest.get("quarantine_count") != 0 or replay.get("quarantine_count") != 0
            or manifest.get("lifecycle_pending_count") != 0
            or replay.get("lifecycle_pending_count") != 0
            or manifest.get("lifecycle_evidence_count") != replay.get("lifecycle_evidence_count")
            or counts.get("game") != replay.get("games")
            or replay.get("game_pks") != [781381]):
        raise DataPilotRevalidationError("MiLB lifecycle bounded replay scope or counts differ")
    declared = {item["path"]: item for item in replay.get("artifacts", [])}
    for item in manifest.get("artifacts", []):
        expected = declared.get(item["path"])
        artifact_path = platform_root / item["path"]
        if (expected != item or _file_sha(artifact_path) != item.get("sha256")):
            raise DataPilotRevalidationError("MiLB lifecycle bounded replay artifact drifted")
        if "row_count" in item:
            rows = (pq.read_metadata(artifact_path).num_rows if artifact_path.suffix == ".parquet"
                    else len(json.loads(artifact_path.read_text())))
            if rows != item["row_count"]:
                raise DataPilotRevalidationError("MiLB lifecycle bounded replay row count differs")
    if set(declared) != {item["path"] for item in manifest.get("artifacts", [])}:
        raise DataPilotRevalidationError("MiLB lifecycle bounded replay artifact inventory differs")
    lifecycle_path = next(platform_root / item["path"] for item in manifest["artifacts"]
                          if item["path"].endswith("/lifecycle.json"))
    lifecycle = json.loads(lifecycle_path.read_text())
    selected = ([] if len(lifecycle) != 1 else [item for item in lifecycle[0].get("variants", [])
                if item.get("row_sha256") == lifecycle[0].get("selected_row_sha256")])
    if (len(lifecycle) != 1 or lifecycle[0].get("game_pk") != 781381
            or len(selected) != 1 or selected[0].get("status") != "Final"):
        raise DataPilotRevalidationError("MiLB lifecycle bounded replay selected wrong chain tail")
    _verify_raw_lineage(manifest, platform_root)
    return doc


def _validate_successor_replay(
    doc: Mapping[str, Any], *, platform_root: Path
) -> tuple[Path, dict[str, Any], dict[str, int]]:
    replay = doc["replay"]
    path = platform_root / replay["manifest_path"]
    if _file_sha(path) != replay["manifest_sha256"]:
        raise DataPilotRevalidationError("successor replay manifest drifted")
    manifest = json.loads(path.read_text())
    if (manifest.get("snapshot_id") != replay["snapshot_id"]
            or manifest.get("scheduled_game_count") != replay["games"]
            or manifest.get("normalized_game_count") != replay["games"]
            or manifest.get("incomplete_game_count") != 0
            or manifest.get("mismatch_count") != 0):
        raise DataPilotRevalidationError("successor replay is incomplete or has wrong scope")
    tables: dict[str, list[dict[str, Any]]] = {}
    for artifact in manifest["artifacts"]:
        member = platform_root / artifact["path"]
        if _file_sha(member) != artifact["sha256"]:
            raise DataPilotRevalidationError("successor replay artifact drifted")
        if artifact.get("table"):
            table = pq.read_table(member)
            if table.num_rows != artifact["row_count"]:
                raise DataPilotRevalidationError("successor replay row count differs")
            tables[artifact["table"]] = table.to_pylist()
    if (set(tables) != {"game", "team_game", "player_game_batting", "player_game_pitching", "plate_appearance"}
            or len(tables["plate_appearance"]) != replay["plate_appearances"] or reconcile(tables)):
        raise DataPilotRevalidationError("successor replay fails canonical reconciliation")
    for case in doc.get("affected_games", []):
        rows = [row for row in tables["plate_appearance"]
                if row["game_id"] == f"game:mlb_statsapi:{case['game_pk']}"]
        expected_pa_rows = case.get("expected_pa_rows")
        if expected_pa_rows is None and len(doc.get("affected_games", [])) == 1:
            expected_pa_rows = doc.get("direct_cached_normalization", {}).get("plate_appearances")
        if len(rows) != expected_pa_rows:
            raise DataPilotRevalidationError("successor repaired game PA count differs")
        if case.get("excluded_feed_index") is not None and any(
            row["plate_appearance_id"] == str(case["excluded_feed_index"]) for row in rows
        ):
            raise DataPilotRevalidationError("successor replay retained excluded non-PA event")
        expected_row = case.get("expected_canonical_row")
        if (expected_row is None and case.get("physical_pitcher_mlbam") is not None
                and case.get("charged_pitcher_mlbam") is not None):
            expected_row = {
                "pitcher_person_id": stable_internal_id(
                    "person", "mlb_statsapi", case["physical_pitcher_mlbam"]
                ),
                "charged_pitcher_person_id": stable_internal_id(
                    "person", "mlb_statsapi", case["charged_pitcher_mlbam"]
                ),
                "pitcher_charge_rule": "official_baseball_rules_2025_9.16(h)(1)",
            }
        if expected_row is not None:
            target = next((row for row in rows if row["plate_appearance_id"] == str(
                case.get("plate_appearance_index"))), None)
            if target is None or any(target.get(key) != value for key, value in expected_row.items()):
                raise DataPilotRevalidationError("successor replay canonical repair row differs")
    _verify_raw_lineage(manifest, platform_root)
    return path, manifest, {"games": replay["games"], "plate_appearances": replay["plate_appearances"]}


def _validate_repair_proofs(
    repairs: Iterable[Mapping[str, str]], *, repository_root: Path, platform_root: Path
) -> tuple[dict[str, Any], list[tuple[Path, dict[str, Any]]], dict[str, Any]]:
    by_kind = {row["kind"]: row for row in repairs}
    historical = json.loads((repository_root / by_kind["milb_historical_class"]["path"]).read_text())
    if historical.get("task_id") != "T18" or len(historical.get("real_bounded_evidence", [])) < 2:
        raise DataPilotRevalidationError("MiLB repair lacks bounded real historical evidence")
    if any(row.get("incomplete") or row.get("quarantine")
           for row in historical["real_bounded_evidence"]):
        raise DataPilotRevalidationError("MiLB repair proof contains incomplete or quarantined rows")
    cli_successor = _validate_cli_successor(
        repairs, repository_root=repository_root, historical=historical
    )
    milb_successor = _validate_milb_lifecycle_successor(
        repairs, repository_root=repository_root, platform_root=platform_root,
        historical=historical,
    )
    milb_current = {item["path"]: item["current_sha256"]
                    for item in milb_successor["accepted_code_predecessor_proof"]["files"]}
    for item in historical.get("additive_code_repairs", []):
        expected = item.get("new_sha256")
        if item.get("path") == cli_successor["code_successor"]["path"]:
            expected = cli_successor["code_successor"]["current_sha256"]
        if item.get("path") in milb_current:
            expected = milb_current[item["path"]]
        if _file_sha(repository_root / item["path"]) != expected:
            raise DataPilotRevalidationError(f"MiLB repair code drift: {item['path']}")

    event = json.loads((repository_root / by_kind["mlb_event_charge"]["path"]).read_text())
    if event.get("task_id") != "T18" or event.get("serialization_repair", {}).get(
        "rejected_candidate_snapshot"
    ) != "mlb-2025-2025-1e6a3619ed5135f6":
        raise DataPilotRevalidationError("MLB event repair does not preserve the rejected candidate")
    successor_docs = _successor_documents(repairs, repository_root=repository_root, base_event=event)
    successor_snapshots = []
    successor_summaries = {}
    for kind, successor in successor_docs:
        replay_path, replay_doc, replay_summary = _validate_successor_replay(
            successor, platform_root=platform_root
        )
        successor_snapshots.append((replay_path, replay_doc))
        label = kind.removeprefix("mlb_").removesuffix("_events")
        successor_summaries.update({f"mlb_{label}_replay_games": replay_summary["games"],
                                    f"mlb_{label}_replay_plate_appearances": replay_summary["plate_appearances"]})
    for item in event.get("implementation", {}).get("files", []):
        expected = item.get("t18_repair_sha256")
        if successor_docs and item["path"] == successor_docs[0][1]["code_successor"]["path"]:
            if expected != successor_docs[0][1]["code_successor"]["previous_sha256"]:
                raise DataPilotRevalidationError("May repair breaks the recorded March code chain")
            expected = successor_docs[-1][1]["code_successor"]["current_sha256"]
        if _file_sha(repository_root / item["path"]) != expected:
            raise DataPilotRevalidationError(f"MLB event repair code drift: {item['path']}")

    replay_path = platform_root / by_kind["mlb_event_charge_replay"]["path"]
    replay = json.loads(replay_path.read_text())
    if (replay.get("snapshot_id") != "mlb-2025-2025-cef7c583a75dcd51"
            or replay.get("serialization_contract") != "mlb_plate_appearance_pitcher_charge_v1"
            or replay.get("normalized_game_count") != 67
            or replay.get("incomplete_game_count") != 0
            or replay.get("mismatch_count") != 0):
        raise DataPilotRevalidationError("MLB event repair replay manifest is not the accepted final March proof")
    pa_artifact = next(
        (item for item in replay.get("artifacts", []) if item.get("table") == "plate_appearance"), None
    )
    if not pa_artifact or pa_artifact.get("row_count") != 5021:
        raise DataPilotRevalidationError("MLB event repair replay lacks 5,021 plate appearances")
    pa_path = platform_root / pa_artifact["path"]
    if _file_sha(pa_path) != pa_artifact.get("sha256"):
        raise DataPilotRevalidationError("MLB event repair replay plate appearances are altered")
    tables = {}
    for item in replay.get("artifacts", []):
        path = platform_root / item["path"]
        if _file_sha(path) != item.get("sha256"):
            raise DataPilotRevalidationError(f"MLB replay artifact is altered: {item['path']}")
        if item.get("table"):
            table = pq.read_table(path)
            if table.num_rows != item.get("row_count"):
                raise DataPilotRevalidationError(f"MLB replay row count mismatch: {item['path']}")
            tables[item["table"]] = table.to_pylist()
    if set(tables) != {"game", "team_game", "player_game_batting", "player_game_pitching", "plate_appearance"}:
        raise DataPilotRevalidationError("MLB replay does not contain all five canonical tables")
    if reconcile(tables):
        raise DataPilotRevalidationError("MLB event repair replay fails fresh reconciliation")
    _verify_raw_lineage(replay, platform_root)
    charged = [row for row in tables["plate_appearance"]
               if row.get("charged_pitcher_person_id")]
    expected_charge = {
        "game_id": "game:mlb_statsapi:778527",
        "plate_appearance_id": "49",
        "pitcher_person_id": "person-9e08e409-1120-57b1-9acd-d10651be49e6",
        "charged_pitcher_person_id": "person-5b717312-ce3b-55c7-b52c-738b0e22c3b5",
        "pitcher_charge_rule": "official_baseball_rules_2025_9.16(h)(1)",
    }
    if len(charged) != 1 or any(charged[0].get(key) != value for key, value in expected_charge.items()):
        raise DataPilotRevalidationError("MLB event repair replay does not preserve charged-pitcher provenance")
    historical_snapshots = list(successor_snapshots)
    for proof in historical["real_bounded_evidence"]:
        identity_path = platform_root / "identity/snapshots" / proof["identity_snapshot_id"] / "manifest.json"
        milb_path = platform_root / "milb/snapshots" / proof["milb_snapshot_id"] / "manifest.json"
        if _file_sha(identity_path) != proof["identity_manifest_sha256"]:
            raise DataPilotRevalidationError(f"historical identity manifest drift: {proof['season']}")
        if _file_sha(milb_path) != proof["milb_manifest_sha256"]:
            raise DataPilotRevalidationError(f"historical MiLB manifest drift: {proof['season']}")
        identity_manifest = json.loads(identity_path.read_text())
        milb_manifest = json.loads(milb_path.read_text())
        for manifest, label in ((identity_manifest, "identity"), (milb_manifest, "MiLB")):
            for artifact in manifest.get("artifacts", []):
                artifact_path = platform_root / artifact["path"]
                if _file_sha(artifact_path) != artifact["sha256"]:
                    raise DataPilotRevalidationError(
                        f"historical {label} artifact drift: {artifact['path']}"
                    )
                if "row_count" in artifact:
                    if artifact_path.suffix == ".parquet":
                        actual_rows = pq.read_metadata(artifact_path).num_rows
                    else:
                        payload = json.loads(artifact_path.read_text())
                        actual_rows = len(payload) if isinstance(payload, (list, dict)) else -1
                    if actual_rows != artifact["row_count"]:
                        raise DataPilotRevalidationError(
                            f"historical {label} row count drift: {artifact['path']}"
                        )
            _verify_raw_lineage(manifest, platform_root)
        if (milb_manifest.get("counts", {}).get("game") != proof["games"]
                or milb_manifest.get("counts", {}).get("population") != proof["population_rows"]
                or milb_manifest.get("incomplete_count") != 0
                or milb_manifest.get("quarantine_count") != 0):
            raise DataPilotRevalidationError(f"historical MiLB proof counts disagree: {proof['season']}")
        historical_snapshots.append((identity_path, identity_manifest))
        historical_snapshots.append((milb_path, milb_manifest))
    return {
        "milb_real_probe_seasons": [row["season"] for row in historical["real_bounded_evidence"]],
        "mlb_replay_snapshot_id": replay["snapshot_id"],
        "mlb_replay_games": replay["normalized_game_count"],
        "mlb_replay_plate_appearances": pa_artifact["row_count"],
        "mlb_charged_pitcher_rows": len(charged),
        "rejected_candidate_preserved": True,
        "training_audit_cli_successor_validated": True,
        "milb_lifecycle_successor_validated": True,
        "milb_lifecycle_source_schedule_rows": milb_successor[
            "actual_april_cached_selection"
        ]["schedule_rows"],
        **successor_summaries,
    }, historical_snapshots, replay


def _manifest_members(
    manifest_path: Path, manifest: Mapping[str, Any], *, platform_root: Path
) -> list[dict[str, str]]:
    paths = {manifest_path.relative_to(platform_root).as_posix()}
    for item in manifest.get("artifacts", []):
        paths.add(item["path"])
    for item in [*manifest.get("source_lineages", []), *manifest.get("raw_artifacts", []),
                 *manifest.get("raw_partitions", [])]:
        if item.get("metadata_path"):
            paths.add(item["metadata_path"])
            metadata = json.loads((platform_root / item["metadata_path"]).read_text())
            paths.add(metadata["payload_path"])
        if item.get("path"):
            paths.add(item["path"])
    return [{"path": path, "sha256": _file_sha(platform_root / path)} for path in sorted(paths)]


def build_data_pilot_revalidation(
    *,
    frozen_report_path: Path,
    fresh_report: Mapping[str, Any],
    repair_evidence: Iterable[Mapping[str, str]],
    repository_root: Path,
    platform_root: Path,
) -> dict[str, Any]:
    """Build evidence only after a real fresh audit preserves every T11 data fact."""
    frozen = json.loads(frozen_report_path.read_text(encoding="utf-8"))
    frozen_data = _without_contracts(frozen)
    fresh_data = _without_contracts(fresh_report)
    if fresh_data != frozen_data:
        changed = sorted(set(frozen_data) | set(fresh_data))
        changed = [key for key in changed if frozen_data.get(key) != fresh_data.get(key)]
        raise DataPilotRevalidationError(
            "fresh offline audit changed frozen data-pilot fields: " + ", ".join(changed)
        )
    contracts = _verify_current_contracts(
        fresh_report.get("audit_contracts", []), repository_root=repository_root
    )
    contracts = _verify_current_contracts(
        [*contracts, *(
            {"path": path, "sha256": _file_sha(repository_root / path)}
            for path in REVALIDATION_CONTRACT_PATHS
        )],
        repository_root=repository_root,
    )
    repairs = _verify_repair_evidence(
        repair_evidence, repository_root=repository_root, platform_root=platform_root
    )
    proof_summary, historical_snapshots, replay_manifest = _validate_repair_proofs(
        repairs, repository_root=repository_root, platform_root=platform_root
    )
    repair_reports = [row for row in repairs if row["scope"] == "repository"]
    claimed_repository_paths = set(REVALIDATION_CONTRACT_PATHS)
    for row in repair_reports:
        claimed_repository_paths.add(row["path"])
        doc = json.loads((repository_root / row["path"]).read_text())
        if row["kind"] == "milb_historical_class":
            claimed_repository_paths.add(doc["mapping"]["path"])
            claimed_repository_paths.update(item["path"] for item in doc["additive_code_repairs"])
        elif row["kind"] == "mlb_event_charge":
            claimed_repository_paths.update(item["path"] for item in doc["implementation"]["files"])
            claimed_repository_paths.add(doc["focused_test"]["path"])
        elif row["kind"] == "mlb_may_events":
            claimed_repository_paths.add(doc["code_successor"]["path"])
            claimed_repository_paths.add(doc["tests"]["path"])
        elif row["kind"] in {"mlb_august_events", "mlb_september_events"}:
            claimed_repository_paths.add(doc["code_successor"]["path"])
            claimed_repository_paths.add(doc["tests"]["path"])
            claimed_repository_paths.update(
                item["path"] for item in doc["tests"].get("preserved_test_files", [])
            )
        elif row["kind"] == "training_audit_cli":
            claimed_repository_paths.add(doc["code_successor"]["path"])
            claimed_repository_paths.update(item["path"] for item in doc["tests"]["files"])
        elif row["kind"] == "milb_lifecycle":
            claimed_repository_paths.add(doc["accepted_code_predecessor_proof"]["path"])
            claimed_repository_paths.update(
                item["path"] for item in doc["accepted_code_predecessor_proof"]["files"]
            )
            claimed_repository_paths.add(doc["tests"]["path"])
    by_path = {row["path"]: row for row in contracts}
    for path in claimed_repository_paths:
        by_path[path] = {"path": path, "sha256": _file_sha(repository_root / path)}
    repository_members = [by_path[path] for path in sorted(by_path)]
    platform_by_path: dict[str, dict[str, str]] = {}
    for manifest_path, manifest in historical_snapshots:
        for member in _manifest_members(manifest_path, manifest, platform_root=platform_root):
            platform_by_path[member["path"]] = member
    replay_manifest_path = platform_root / next(
        row["path"] for row in repairs if row["kind"] == "mlb_event_charge_replay"
    )
    for member in _manifest_members(replay_manifest_path, replay_manifest, platform_root=platform_root):
        platform_by_path[member["path"]] = member
    lifecycle_row = next(row for row in repairs if row["kind"] == "milb_lifecycle")
    lifecycle_doc = json.loads((repository_root / lifecycle_row["path"]).read_text())
    source = lifecycle_doc["source_snapshot"]
    for path in (source["metadata_path"], source["payload_path"]):
        platform_by_path[path] = {"path": path, "sha256": _file_sha(platform_root / path)}
    lifecycle_replay = lifecycle_doc.get("replay", {})
    if lifecycle_replay.get("status") == "complete_bounded_game_integration":
        manifest_path = platform_root / lifecycle_replay["manifest_path"]
        manifest = json.loads(manifest_path.read_text())
        for member in _manifest_members(manifest_path, manifest, platform_root=platform_root):
            platform_by_path[member["path"]] = member
    platform_members = [platform_by_path[path] for path in sorted(platform_by_path)]
    data_sha = _canonical_sha(frozen_data)
    return {
        "schema_version": "1.0.0",
        "evidence_id": "data-pilot-current-code-revalidation",
        "provenance": "real",
        "declared_verdict": "pass",
        "frozen_report": {
            "path": frozen_report_path.relative_to(repository_root).as_posix(),
            "sha256": _file_sha(frozen_report_path),
            "data_fields_sha256": data_sha,
        },
        "fresh_offline_audit": {
            "data_fields_sha256": data_sha,
            "unchanged_from_frozen": True,
        },
        "repository_members": repository_members,
        "platform_members": platform_members,
        "source_repair_evidence": repairs,
        "source_repair_validation": proof_summary,
        "execution": {
            "command": "fresh-offline-data-pilot-revalidation",
            "exit_code": 0,
            "network_access": False,
            "tests": [
                "frozen-data-field-equivalence",
                "current-code-contract-hashes",
                "milb-historical-class-repair",
                "mlb-event-charge-offline-replay",
            ],
        },
    }
