"""Restartable T18 identity/monthly MiLB acquisition and offline annual assembly.

Prints the work plan by default. --run performs admitted source requests. Never
run concurrently with another source worker; the MLB lock also enforces that
constraint against the earlier MLB-only acquisition driver.
"""
from __future__ import annotations

import argparse
import calendar
import hashlib
import json
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pyarrow.parquet as pq

from baseball_core.storage import CorruptArtifactError, ImmutableRawStore, WriterLock
from baseball_forecast.annual_rollup import assemble_milb_full_season

REPO = Path(__file__).resolve().parents[1]
SOURCE_FILES = (
    "scripts/acquire_milb_training_history.py", "src/baseball_app/cli.py",
    "src/milb_engine/ingest.py", "src/milb_engine/statsapi_milb.py",
    "src/mlb_engine/identity.py", "src/mlb_engine/identity_ingest.py",
    "src/mlb_engine/statsapi_identity.py", "src/baseball_core/identity.py",
    "config/identity_mappings.json", "src/baseball_forecast/annual_rollup.py",
    "config/identity_mappings.t18.v1.json", "config/sources.yaml",
)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verified_manifest(root: Path, relative: str, expected: str) -> dict:
    path = (root / relative).resolve(strict=True)
    if not path.is_relative_to(root) or sha(path) != expected:
        raise ValueError("acquisition manifest is missing, outside root, or altered")
    manifest = json.loads(path.read_text())
    for artifact in manifest.get("artifacts", []):
        member = (root / artifact["path"]).resolve(strict=True)
        if not member.is_relative_to(root) or sha(member) != artifact["sha256"]:
            raise ValueError("acquisition artifact is missing, outside root, or altered")
    raw_entries = [*manifest.get("raw_artifacts", []), *manifest.get("source_lineages", [])]
    if not raw_entries:
        raise ValueError("acquisition manifest lacks real raw lineage")
    store = ImmutableRawStore(root)
    for entry in raw_entries:
        artifact = store.load(entry["metadata_path"])
        if artifact.payload_sha256 != entry.get("payload_sha256"):
            raise ValueError("acquisition raw lineage hash differs from manifest")
    return manifest


def verified_lifecycle_pending(root: Path, manifest: dict) -> list[dict]:
    """Validate the sole recoverable monthly incompleteness class."""
    pending = manifest.get("lifecycle_pending", [])
    if not isinstance(pending, list) or manifest.get("lifecycle_pending_count", 0) != len(pending):
        raise ValueError("MiLB lifecycle pending inventory count differs")
    if not pending:
        return []
    lineages = {row.get("metadata_path"): row for row in manifest.get("source_lineages", [])}
    scope = manifest.get("request_scope", {})
    requested_end = datetime.fromisoformat(str(scope.get("end_date")))
    outcome_cutoff = datetime.fromisoformat(str(scope.get("cutoff")))
    verified: list[dict] = []
    store = ImmutableRawStore(root)
    for row in pending:
        if (set(row) != {"game_pk", "reason", "expected_successor_at", "source_refs"}
                or type(row["game_pk"]) is not int
                or row["reason"] != "lifecycle_successor_outside_requested_window"
                or not isinstance(row["expected_successor_at"], str)
                or not isinstance(row["source_refs"], list) or not row["source_refs"]):
            raise ValueError("MiLB lifecycle pending inventory is not typed")
        successor = datetime.fromisoformat(row["expected_successor_at"].replace("Z", "+00:00"))
        if successor.tzinfo is None:
            raise ValueError("MiLB lifecycle successor lacks a timezone")
        if not (successor.date() > requested_end.date()
                and successor.date() <= outcome_cutoff.date()):
            raise ValueError("MiLB lifecycle successor is outside its admitted outcome window")
        for source in row["source_refs"]:
            if set(source) != {"metadata_path", "payload_sha256", "source_revision", "request_scope"}:
                raise ValueError("MiLB lifecycle pending source reference is not typed")
            declared = lineages.get(source["metadata_path"])
            if (declared is None or declared.get("kind") != "schedule"
                    or any(declared.get(key) != source[key] for key in source)):
                raise ValueError("MiLB lifecycle pending source reference differs from manifest lineage")
            if store.load(source["metadata_path"]).payload_sha256 != source["payload_sha256"]:
                raise ValueError("MiLB lifecycle pending source payload differs")
        verified.append(row)
    if len({row["game_pk"] for row in verified}) != len(verified):
        raise ValueError("MiLB lifecycle pending inventory repeats a game")
    return sorted(verified, key=lambda row: row["game_pk"])


def acquisition_state(root: Path, manifest: dict, *, lane: str, batch: str) -> tuple[str, bool, list[dict]]:
    """Classify a verified result without turning pending outcomes into complete data."""
    if lane == "identities":
        return "acquired", True, []
    pending = verified_lifecycle_pending(root, manifest)
    if (manifest.get("incomplete_count", 0) or manifest.get("mismatch_count", 0)
            or manifest.get("quarantine_count", 0)):
        return "incomplete_requires_review", False, pending
    if batch.endswith("-annual"):
        if pending or manifest.get("completeness_status") != "complete":
            return "incomplete_requires_review", False, pending
        return "acquired", True, []
    if pending:
        if manifest.get("completeness_status") != "incomplete":
            raise ValueError("pending lifecycle games cannot be called complete")
        return "acquired_pending_lifecycle", False, pending
    if manifest.get("completeness_status") != "complete":
        return "incomplete_requires_review", False, []
    return "acquired", True, []


def verified_annual_coverage(root: Path, manifest: dict, *, season: int) -> None:
    if manifest.get("completeness_status") != "complete":
        raise ValueError("annual MiLB manifest is not complete")
    reference = next(
        (row for row in manifest.get("artifacts", []) if Path(row["path"]).name == "coverage.json"),
        None,
    )
    if reference is None:
        raise ValueError("annual MiLB manifest lacks coverage evidence")
    coverage = json.loads((root / reference["path"]).read_text())
    if not coverage or any(row.get("season") != season for row in coverage):
        raise ValueError("annual MiLB coverage has an empty or wrong-season denominator")
    team_reference = next(
        (row for row in manifest.get("artifacts", []) if row.get("table") == "team"), None
    )
    if team_reference is None:
        raise ValueError("annual MiLB manifest lacks discovered-team evidence")
    teams = pq.read_table(root / team_reference["path"]).to_pylist()
    team_dimensions = {
        (row.get("organization_id"), row.get("season"), row.get("canonical_level"))
        for row in teams
    }
    coverage_dimensions = {
        (row.get("organization_id"), row.get("season"), row.get("level_id"))
        for row in coverage
    }
    organizations = {row[0] for row in team_dimensions if row[0] is not None}
    if len(organizations) != 30 or None in {row[0] for row in coverage_dimensions}:
        raise ValueError("annual MiLB coverage does not account for 30 canonical organizations")
    if coverage_dimensions != team_dimensions:
        raise ValueError("annual MiLB coverage dimensions differ from discovered teams")
    for row in coverage:
        if not row.get("season_window_complete") or row.get("organization_id") is None:
            raise ValueError("annual MiLB coverage lacks a complete organization-level window")
        if season == 2020:
            no_play = row.get("no_play_evidence") or {}
            if (row.get("state") != "structurally_unavailable"
                    or no_play.get("state") != "structurally_unavailable"
                    or row.get("eligible_game_denominator") != 0
                    or row.get("observed_game_denominator") != 0):
                raise ValueError("2020 MiLB coverage is not an explicit structural no-play row")
        elif (row.get("state") != "observed"
              or row.get("expected_team_game_count") != row.get("observed_team_game_count")
              or row.get("roster_expected_team_count") != row.get("roster_observed_team_count")
              or row.get("partial_game_count") != 0
              or row.get("quarantine_count") != 0
              or row.get("season_outcome_complete") is not True):
                raise ValueError("annual MiLB coverage has an incomplete game, roster, or outcome denominator")


def verified_command_scope(root: Path, manifest: dict, *, lane: str, args: list[str]) -> None:
    def option(name: str) -> str | None:
        return args[args.index(name) + 1] if name in args else None

    if lane == "identities":
        season = int(option("--season") or 0)
        if (manifest.get("target_season") != season
                or manifest.get("history_from") != int(option("--history-from") or season)):
            raise ValueError("identity manifest scope differs from acquisition command")
        return
    season = int(option("--seasons") or 0)
    scope = manifest.get("request_scope", {})
    expected_sports = sorted(int(value) for value in (option("--sport-ids") or "").split(",") if value)
    if (scope.get("seasons") != [season]
            or scope.get("cutoff") != option("--cutoff")
            or scope.get("start_date") != option("--start-date")
            or scope.get("end_date") != option("--end-date")
            or scope.get("sport_ids") != expected_sports
            or scope.get("team_ids") is not None
            or scope.get("game_pks") is not None
            or scope.get("include_rosters") is not True):
        raise ValueError("MiLB manifest scope differs from acquisition command")
    declared = {row.get("kind"): row for row in scope.get("identity_inputs", [])}
    for flag, kind in (("--affiliations", "accepted_affiliations"),
                       ("--organizations", "accepted_organizations"),
                       ("--historical-level-config", "historical_level_mapping")):
        path = Path(option(flag) or "").resolve(strict=True)
        evidence = declared.get(kind)
        if (not evidence or Path(evidence.get("path", "")).resolve(strict=True) != path
                or evidence.get("sha256") != sha(path)):
            raise ValueError(f"MiLB manifest does not bind command input {flag}")


def publish_flat_record(root: Path, lane: str, batch: str, record: dict) -> None:
    """Expose the validated current attempt in the annual-rollup record convention."""
    target = root / "training/acquisition" / lane / f"{batch}.record.json"
    encoded = json.dumps(record, indent=2) + "\n"
    temporary = target.parent / f".{target.name}.{uuid.uuid4().hex}.tmp"
    temporary.write_text(encoded)
    temporary.replace(target)


def execute_batch(root: Path, lane: str, batch: str, args: list[str], contracts: dict) -> dict:
    directory = root / "training/acquisition" / lane / batch
    directory.mkdir(parents=True, exist_ok=True)
    current = directory / "CURRENT.json"
    command = [sys.executable, "-m", "baseball_app", "ingest", *args, "--root", str(root)]
    if current.exists():
        previous = json.loads(current.read_text())
        if previous.get("command") == command and previous.get("contracts") == contracts:
            try:
                manifest = verified_manifest(root, previous["manifest_path"], previous["manifest_sha256"])
                verified_command_scope(root, manifest, lane=lane, args=args)
                if lane == "milb" and batch.endswith("-annual"):
                    verified_annual_coverage(root, manifest, season=int(batch.split("-", 1)[0]))
                outcome, source_complete, pending = acquisition_state(
                    root, manifest, lane=lane, batch=batch)
                if (outcome in {"acquired", "acquired_pending_lifecycle"}
                        and previous.get("lane") == lane and previous.get("batch") == batch
                        and previous.get("snapshot_id") == manifest["snapshot_id"]
                        and previous.get("exit_code") == 0 and previous.get("outcome") == outcome
                        and previous.get("source_complete") is source_complete
                        and previous.get("lifecycle_pending", []) == pending):
                    print(json.dumps({"batch": batch, "lane": lane, "state": "reused",
                                      "snapshot_id": manifest["snapshot_id"]}), flush=True)
                    return previous
            except (OSError, KeyError, ValueError, CorruptArtifactError):
                pass
    attempt = directory / "attempts" / uuid.uuid4().hex
    attempt.mkdir(parents=True)
    record = {"lane": lane, "batch": batch, "command": command, "contracts": contracts,
              "started_at": datetime.now(timezone.utc).isoformat(),
              "stdout_path": str((attempt / "stdout.json").relative_to(root)),
              "stderr_path": str((attempt / "stderr.txt").relative_to(root))}
    print(json.dumps({"lane": lane, "batch": batch, "state": "running"}), flush=True)
    with (attempt / "stdout.json").open("w") as out, (attempt / "stderr.txt").open("w") as err:
        result = subprocess.run(command, cwd=REPO, stdout=out, stderr=err, check=False)
    record.update(exit_code=result.returncode, ended_at=datetime.now(timezone.utc).isoformat())
    validation_error = None
    if result.returncode == 0:
        try:
            output = json.loads((attempt / "stdout.json").read_text())
            domain = "identity" if lane == "identities" else "milb"
            relative = f"{domain}/snapshots/{output['snapshot_id']}/manifest.json"
            digest = sha(root / relative)
            manifest = verified_manifest(root, relative, digest)
            verified_command_scope(root, manifest, lane=lane, args=args)
            # Identity timeline quarantines are retained for downstream population
            # validation; they do not make the verified acquisition itself absent.
            if domain == "milb" and batch.endswith("-annual"):
                verified_annual_coverage(root, manifest, season=int(batch.split("-", 1)[0]))
            outcome, complete, pending = acquisition_state(root, manifest, lane=lane, batch=batch)
            scope = manifest.get("request_scope", {})
            record.update(snapshot_id=output["snapshot_id"], manifest_path=relative,
                          manifest_sha256=digest, source_complete=complete,
                          outcome=outcome,
                          requested_start=scope.get("start_date"), requested_end=scope.get("end_date"),
                          incomplete=manifest.get("incomplete_count", 0),
                          mismatch_count=manifest.get("mismatch_count", 0),
                          quarantine_count=manifest.get("quarantine_count", 0),
                          lifecycle_pending_count=len(pending), lifecycle_pending=pending)
        except (OSError, KeyError, ValueError, CorruptArtifactError, json.JSONDecodeError) as exc:
            validation_error = exc
            record.update(source_complete=False, outcome="invalid_evidence",
                          failure_summary=str(exc))
    encoded = json.dumps(record, indent=2) + "\n"
    (attempt / "record.json").write_text(encoded)
    temporary = directory / f".CURRENT.{uuid.uuid4().hex}.tmp"
    temporary.write_text(encoded)
    temporary.replace(current)
    if result.returncode == 0 and record.get("outcome") in {"acquired", "acquired_pending_lifecycle"}:
        publish_flat_record(root, lane, batch, record)
    print(json.dumps(record), flush=True)
    if result.returncode != 0:
        raise RuntimeError(f"{lane}/{batch} failed; inspect preserved attempt output")
    if validation_error is not None:
        raise RuntimeError(f"{lane}/{batch} evidence validation failed: {validation_error}")
    if record.get("outcome") not in {"acquired", "acquired_pending_lifecycle"}:
        raise RuntimeError(f"{lane}/{batch} has unresolved source gaps; review before continuing")
    return record


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seasons", default="2025,2024,2023,2022,2021,2019,2018,2017,2016,2015,2014,2013,2012,2011,2010,2020")
    parser.add_argument("--root", type=Path, default=REPO / "var/mlb-platform")
    parser.add_argument("--run", action="store_true")
    options = parser.parse_args()
    seasons = [int(value) for value in options.seasons.split(",")]
    if len(set(seasons)) != len(seasons) or not seasons or any(y < 2010 or y > 2025 for y in seasons):
        parser.error("provide unique admitted seasons from 2010 through 2025")
    if not options.run:
        print(json.dumps({"network_access": False, "seasons": seasons,
                          "per_season": ["dated_identity", "12_monthly_milb_batches", "offline_annual_assembly"],
                          "2020_override": ["dated_identity", "single_structural_annual_milb_snapshot"],
                          "readiness_claim": False}, indent=2))
        return
    root = options.root.resolve()
    contracts = {path: sha(REPO / path) for path in SOURCE_FILES}
    with WriterLock(root, "t18_acquisition"), WriterLock(root, "mlb_ingest"):
        for year in seasons:
            # Short-season A ceased after 2020; its team endpoint returns 404
            # for modern seasons instead of an empty admitted classification.
            identity_config = ("config/identity_mappings.t18.v1.json" if year <= 2020
                               else "config/identity_mappings.json")
            identity = execute_batch(root, "identities", str(year), [
                "identities", "--season", str(year), "--history-from", str(year),
                "--as-of", f"{year}-12-31", "--identity-config", identity_config,
                "--source-registry", "config/sources.yaml"], contracts)
            identity_dir = root / "identity/snapshots" / identity["snapshot_id"]
            base = ["milb", "--seasons", str(year), "--cutoff", f"{year}-12-31",
                    "--historical-level-config", "config/identity_mappings.t18.v1.json",
                    "--sport-ids", "11,12,13,14,15,16" if year <= 2020 else "11,12,13,14,16",
                    "--affiliations", str(identity_dir / "affiliations.json"),
                    "--organizations", str(identity_dir / "organizations.json"),
                    "--source-registry", "config/sources.yaml"]
            if year != 2020:
                for month in range(1, 13):
                    key = f"{year}-{month:02d}"
                    execute_batch(root, "milb", key, [*base, "--start-date", f"{key}-01",
                                  "--end-date", f"{key}-{calendar.monthrange(year, month)[1]:02d}"], contracts)
            execute_batch(root, "milb", f"{year}-annual",
                          [*base, *([] if year == 2020 else ["--offline"])], contracts)
            if year != 2020:
                assemble_milb_full_season(
                    root, season=year, identity_manifest=identity_dir / "manifest.json",
                    identity_mapping=REPO / "config/identity_mappings.t18.v1.json",
                    annual_record=root / "training/acquisition/milb" / f"{year}-annual.record.json",
                    publish=True,
                )


if __name__ == "__main__":
    main()
