#!/usr/bin/env python3
"""Read-only T05 supplement for the two retained-audit coverage gaps.

Run from the repository root.  Expected values are deliberately literal pins
published in the T02/T03 review, rather than values adopted from the files
being checked.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq


REPO_ROOT = Path(__file__).resolve().parents[3]
PLATFORM = REPO_ROOT / "var/mlb-platform"
FAILED_SNAPSHOT = "milb-2025-2025-7739fa586423c8a2"
CORRECTED_SNAPSHOT = "milb-2025-2025-bd9cb1795fc2cec1"

# Literal pins copied from docs/evidence/t18_corrected_2025_no_play_review.md.
FAILED_MANIFEST_SHA256 = "bd3186f1b6a6a926239562ef4d07b1af9778a9cbf4b0a22e25bd5dc5fd9065bc"
CURRENT_WRAPPER_SHA256 = "a9a071ed088bdc65b9da7409d673da4cb6dd7f28ab76774bab3fe3c9f84264a1"
CORRECTED_MANIFEST_SHA256 = "fa098c069c28d9b3b26dad26997d98aead72aa288241efb9a4a040845b690161"
PRE_LEVEL_SHA256 = "495245212a5ab1c98b84637ff5af42a3001ea9a0c5b8abf57a7eb7bf6fce389b"
PRE_NO_PLAY_SHA256 = "01eab64ef273868cca4dee9b3eaf5bf30c88edd9f24a612bd165973677258708"

MONTHLY_PINS = (
    (1, "3b159ebf2a4d1c80", "2aaa8ec09a892a58ffc4998ed90a6091695e9619652cb2ea1d773aa4952c2b28", "79c330934dcf6cefdc7bad6935ba6491226b15da54ee4fe2640d1899489e7348"),
    (2, "020546d21efa647c", "8ce339f9f75ddcc2d142b16f8c40ea2dbf032690b4e8f026cfad9b9b4f192d60", "a20a678d62536d0b222308ea425c68902d33a5989c19783fd0f0a17842c09a0d"),
    (3, "249d2c5df43d772f", "947993067c5391793b7348d611e490b9df2c650a48a3ac7a775500c26aea5607", "2b29e6cb19ac95b814f50d10b711c7b6c80b26d84c6ef2201fbb0334b9df9f0b"),
    (4, "0b5e72dbd7ccc938", "76f3cc8381759181d6d97a1db59d468c4bdd80947e12ce7b80b72abb3dd136c7", "742450bbc764811293a877e3d6f2492d06e8995770f1fe94b5833a2912f9c0ab"),
    (5, "ea3a05689af9ed14", "61c59a0c768550e54c2d0ad36a4f2479bf385af036b9da5f1c35cf99d8afa3ff", "abb97d67356a4223ec50e2cef9e2156a5fee87b3eb99222f4f909d365031ef50"),
    (6, "5065d7f524180681", "c29ccd2a55f04deea51097a3bd5dc0059310ebde49b39f63a07ead33ae4b3db2", "1a4329dffcedd220ade341e53ba16dd42e62338c0005fe19e418969ba9146a70"),
    (7, "3fdb5e8f496a0be2", "7a121e0cdd66f0efa7211e49a4dbba088d467d4590d9bcf743d3d352671f7e1f", "3c3ad86eb268e797c49472f214f66b6ed761d56623e3dd3d44df4fe1edf1c0b2"),
    (8, "0caabbb64eed3b47", "cb8bb0fc795014b5bc39b50c6e267665013ab7e294fd0e16b1b258fb8349cdde", "0fba5366842b8dda40062f4c47339bb910f94a3f02de856e3b07b820cfbb9ff3"),
    (9, "4a2b9f353cc2739a", "33db0e9d6c6d08cdc194841af6cc65028515e67af58b7d8036accbf85cadb2d4", "b90e81a8a310c32f840ad2198b22bc6dfb58e03ed17ed53a63b8ec90dae3d963"),
    (10, "b18673c75cb517cc", "f0fe487db94a10483522f36fb03cb9d4587e68811561b186f75fceffcc9f5a0e", "f65d94a6856d05fd4c8b9bc157e1862b6bc89c6023b70c5f9b8d50370de4171f"),
    (11, "0ea7e6590543b430", "6d69c36f4168b4afab0998ebfa610c94019130990977d10ddbc5070fdd6ee0d7", "ac0377f109e61442b5f99c30ea74c8b1a8ce66fdc11e64b15852cb59bc210159"),
    (12, "da88250d691929db", "3d6fbfa36118c2009bfe0bbe307ad370f3c84954ae5bcf20e6d1cae3dddcae31", "e1aea80e74f3240d0a6611f1f34f606f97be28b989326ade719024931759225a"),
)

METADATA_FIELDS = frozenset((
    "game_id", "team_id", "organization_id", "season", "level_id", "side",
    "outcome_complete", "raw_artifact",
))
PERFORMANCE_FIELDS = frozenset((
    "plate_appearances", "at_bats", "runs", "hits", "doubles", "triples",
    "home_runs", "rbi", "base_on_balls", "strike_outs", "stolen_bases",
    "caught_stealing", "sac_flies", "sac_bunts", "total_bases",
    "team_pitching_earned_runs",
))


def fail(message: str) -> None:
    raise AssertionError(message)


def sha256(path: Path) -> str:
    if not path.is_file():
        fail(f"missing file: {path.relative_to(REPO_ROOT)}")
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def expect_hash(path: Path, expected: str, label: str) -> None:
    actual = sha256(path)
    if actual != expected:
        fail(f"{label} SHA-256 mismatch: {path.relative_to(REPO_ROOT)}: {actual} != {expected}")


def load_json(path: Path, expected: str, label: str) -> dict[str, Any]:
    expect_hash(path, expected, label)
    value = json.loads(path.read_bytes())
    if not isinstance(value, dict):
        fail(f"{label} is not a JSON object: {path.relative_to(REPO_ROOT)}")
    return value


def authenticate_artifacts(manifest: dict[str, Any], label: str) -> int:
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        fail(f"{label}: missing declared artifact inventory")
    paths: set[str] = set()
    for artifact in artifacts:
        if not isinstance(artifact, dict) or not isinstance(artifact.get("path"), str) or not isinstance(artifact.get("sha256"), str):
            fail(f"{label}: malformed artifact declaration")
        if artifact["path"] in paths:
            fail(f"{label}: duplicate artifact declaration: {artifact['path']}")
        paths.add(artifact["path"])
        expect_hash(PLATFORM / artifact["path"], artifact["sha256"], f"{label} artifact")
    return len(paths)


def verify_failed_snapshot_and_preservation() -> dict[str, int]:
    failed_manifest_path = PLATFORM / "milb/snapshots" / FAILED_SNAPSHOT / "manifest.json"
    failed = load_json(failed_manifest_path, FAILED_MANIFEST_SHA256, "failed snapshot manifest")
    if failed.get("snapshot_id") != FAILED_SNAPSHOT:
        fail("failed snapshot id mismatch")
    artifact_count = authenticate_artifacts(failed, "failed snapshot")
    if artifact_count != 12:
        fail(f"failed snapshot artifact count: {artifact_count} != 12")

    archive_root = REPO_ROOT / "var/mlb-platform-before-no-play-replay-20260907"
    archive_manifest_path = archive_root / "milb/snapshots" / FAILED_SNAPSHOT / "manifest.json"
    expect_hash(archive_manifest_path, FAILED_MANIFEST_SHA256, "failed snapshot archive manifest")
    for artifact in failed["artifacts"]:
        live = PLATFORM / artifact["path"]
        archived = archive_root / artifact["path"]
        expect_hash(archived, artifact["sha256"], "failed snapshot archive artifact")
        if live.read_bytes() != archived.read_bytes():
            fail(f"failed snapshot archive bytes differ: {artifact['path']}")
    if failed_manifest_path.read_bytes() != archive_manifest_path.read_bytes():
        fail("failed snapshot archive manifest bytes differ")

    aliases = (
        (PLATFORM / "training/annual/milb/2025/manifest.pre-canonical-level-repair.495245212a5ab1c9.json", PRE_LEVEL_SHA256, "live pre-level alias"),
        (REPO_ROOT / "var/mlb-platform-before-level-replay-20260907/training/annual/milb/2025/manifest.json", PRE_LEVEL_SHA256, "pre-level preservation wrapper"),
        (PLATFORM / "training/annual/milb/2025/manifest.pre-no-play-shell-repair.01eab64ef273868c.json", PRE_NO_PLAY_SHA256, "live pre-no-play alias"),
        (archive_root / "training/annual/milb/2025/manifest.json", PRE_NO_PLAY_SHA256, "pre-no-play preservation wrapper"),
    )
    for path, expected, label in aliases:
        expect_hash(path, expected, label)
    return {"failed_snapshot_artifacts": artifact_count, "failed_snapshot_files_compared": artifact_count + 1, "preservation_aliases": len(aliases)}


def verify_current_and_monthly_no_play_rows() -> dict[str, Any]:
    wrapper_path = PLATFORM / "training/annual/milb/2025/manifest.json"
    wrapper = load_json(wrapper_path, CURRENT_WRAPPER_SHA256, "current annual wrapper")
    full = wrapper.get("full_season_snapshot", {})
    if full.get("snapshot_id") != CORRECTED_SNAPSHOT or full.get("manifest_sha256") != CORRECTED_MANIFEST_SHA256:
        fail("current wrapper corrected snapshot binding mismatch")
    corrected_path = PLATFORM / "milb/snapshots" / CORRECTED_SNAPSHOT / "manifest.json"
    corrected = load_json(corrected_path, CORRECTED_MANIFEST_SHA256, "corrected snapshot manifest")
    if corrected.get("snapshot_id") != CORRECTED_SNAPSHOT or wrapper.get("artifacts") != corrected.get("artifacts"):
        fail("current wrapper artifact inventory does not exactly bind corrected snapshot")
    corrected_artifact_count = authenticate_artifacts(corrected, "corrected snapshot")

    sources = wrapper.get("monthly_source_manifests")
    records = wrapper.get("monthly_acquisition_records")
    if not isinstance(sources, list) or not isinstance(records, list) or not (len(sources) == len(records) == len(MONTHLY_PINS)):
        fail("monthly wrapper cardinality is not 12")

    totals = {"games": 0, "no_play_games": 0, "no_play_team_rows": 0, "numeric_values_checked": 0, "conflicting_rows": 0}
    monthly: list[dict[str, Any]] = []
    for source, record, pin in zip(sources, records, MONTHLY_PINS, strict=True):
        month, suffix, manifest_sha, record_sha = pin
        snapshot_id = f"milb-2025-2025-{suffix}"
        expected_manifest_path = f"milb/snapshots/{snapshot_id}/manifest.json"
        if source.get("month") != month or record.get("month") != month or source.get("manifest_path") != expected_manifest_path or source.get("manifest_sha256") != manifest_sha or record.get("record_sha256") != record_sha:
            fail(f"month {month:02d}: wrapper binding differs from literal review pin")
        manifest = load_json(PLATFORM / expected_manifest_path, manifest_sha, f"month {month:02d} manifest")
        expect_hash(PLATFORM / record["record_path"], record_sha, f"month {month:02d} record")
        if manifest.get("snapshot_id") != snapshot_id:
            fail(f"month {month:02d}: snapshot id mismatch")
        artifact_count = authenticate_artifacts(manifest, f"month {month:02d}")
        team_game = next((a for a in manifest["artifacts"] if a.get("table") == "team_game"), None)
        game = next((a for a in manifest["artifacts"] if a.get("table") == "game"), None)
        if team_game is None or game is None:
            fail(f"month {month:02d}: missing game or team_game declaration")
        games = pq.read_table(PLATFORM / game["path"]).to_pylist()
        team_game_file = PLATFORM / team_game["path"]
        team_games = pq.read_table(team_game_file).to_pylist()
        actual_fields = set(pq.ParquetFile(team_game_file).schema_arrow.names)
        empty_placeholder = actual_fields == {"_empty"} and not team_games
        if not empty_placeholder and actual_fields != METADATA_FIELDS | PERFORMANCE_FIELDS:
            fail(f"month {month:02d}: unexpected team_game schema fields: {sorted(actual_fields)}")
        no_play_ids = {row["game_id"] for row in games if row.get("is_no_play") is True}
        if empty_placeholder and no_play_ids:
            fail(f"month {month:02d}: no-play games have an empty team_game placeholder")
        grouped: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in team_games:
            if row.get("game_id") in no_play_ids:
                grouped[row["game_id"]].append(row)
        if set(grouped) != no_play_ids:
            fail(f"month {month:02d}: no-play game lacks team rows")
        for game_id, rows in grouped.items():
            if len(rows) != 2:
                fail(f"month {month:02d}: {game_id} has {len(rows)} no-play team rows, expected 2")
            for row in rows:
                if row.get("outcome_complete") is not False:
                    fail(f"month {month:02d}: {game_id} no-play outcome_complete is not false")
                for field in PERFORMANCE_FIELDS:
                    value = row.get(field)
                    if isinstance(value, bool) or value is None or not isinstance(value, (int, float)) or not math.isfinite(value):
                        fail(f"month {month:02d}: {game_id} {field} has invalid no-play numeric value {value!r}")
                    if value != 0:
                        fail(f"month {month:02d}: {game_id} {field} is nonzero: {value!r}")
        game_count = len(games)
        no_play_count = len(no_play_ids)
        team_row_count = sum(map(len, grouped.values()))
        totals["games"] += game_count
        totals["no_play_games"] += no_play_count
        totals["no_play_team_rows"] += team_row_count
        totals["numeric_values_checked"] += team_row_count * len(PERFORMANCE_FIELDS)
        monthly.append({"month": month, "snapshot_id": snapshot_id, "artifacts_authenticated": artifact_count, "games": game_count, "no_play_games": no_play_count, "no_play_team_rows": team_row_count, "numeric_values_checked": team_row_count * len(PERFORMANCE_FIELDS), "conflicting_rows": 0})
    if totals["no_play_games"] != 119 or totals["no_play_team_rows"] != 238 or totals["conflicting_rows"] != 0:
        fail(f"monthly no-play totals mismatch: {totals}")
    return {"corrected_snapshot_artifacts": corrected_artifact_count, "monthly": monthly, "numeric_fields": sorted(PERFORMANCE_FIELDS), "metadata_fields": sorted(METADATA_FIELDS), "totals": totals}


def main() -> int:
    if Path.cwd().resolve() != REPO_ROOT:
        raise SystemExit(f"run from repository root: {REPO_ROOT}")
    output = {
        "result": "PASS",
        "failed_snapshot_and_preservation": verify_failed_snapshot_and_preservation(),
        "current_and_monthly_no_play": verify_current_and_monthly_no_play_rows(),
    }
    print(json.dumps(output, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
