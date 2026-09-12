"""T18 monthly MLB acquisition with restart records and one outer source lease."""
from __future__ import annotations

import argparse
import calendar
import hashlib
import json
import shutil
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from baseball_app.data_pilot import _verify_raw_lineage
from baseball_core.storage import WriterLock

REPO = Path(__file__).resolve().parents[1]


def verified_previous(root: Path, record: dict, *, start: str, end: str, season: int) -> bool:
    if record.get("exit_code") != 0 or record.get("incomplete_games", 1) or record.get("mismatches", 1):
        return False
    try:
        path = (root / "mlb/snapshots" / record.get("snapshot_id", "missing") / "manifest.json").resolve(strict=True)
        if not path.is_relative_to(root / "mlb/snapshots"):
            return False
        if hashlib.sha256(path.read_bytes()).hexdigest() != record.get("manifest_sha256"):
            return False
        manifest = json.loads(path.read_text())
        scope = manifest.get("request_scope", {})
        if (scope.get("start_date") != start or scope.get("end_date") != end
                or scope.get("seasons") != [season] or scope.get("cutoff") != f"{season}-12-31"
                or scope.get("team_ids") != [None] or scope.get("game_pks") is not None):
            return False
        for artifact in manifest["artifacts"]:
            member = (root / artifact["path"]).resolve(strict=True)
            if not member.is_relative_to(root) or hashlib.sha256(member.read_bytes()).hexdigest() != artifact["sha256"]:
                return False
        _verify_raw_lineage(manifest, root)
    except (OSError, KeyError, ValueError, RuntimeError):
        return False
    return True


def acquire(root: Path, seasons: list[int]) -> None:
    base = root / "training/acquisition/mlb"
    base.mkdir(parents=True, exist_ok=True)
    # The lease covers gaps between child processes as well as each request.
    # The MiLB outer driver uses this same name before acquiring its own locks.
    with WriterLock(root, "t18_acquisition"):
        for season in seasons:
            for month in range(1, 13):
                key = f"{season}-{month:02d}"
                start, end = f"{key}-01", f"{key}-{calendar.monthrange(season, month)[1]:02d}"
                record_path = base / f"{key}.record.json"
                output_path = base / f"{key}.stdout.json"
                error_path = base / f"{key}.stderr.txt"
                if record_path.exists():
                    prior = json.loads(record_path.read_text())
                    if verified_previous(root, prior, start=start, end=end, season=season):
                        print(json.dumps({"batch": key, "state": "reused", "snapshot_id": prior["snapshot_id"]}), flush=True)
                        continue
                existing = [path for path in (record_path, output_path, error_path) if path.exists()]
                if existing:
                    archive = base / "attempts" / key / uuid.uuid4().hex
                    archive.mkdir(parents=True)
                    for path in existing:
                        shutil.copyfile(path, archive / path.name)
                command = [sys.executable, "-m", "baseball_app", "ingest", "mlb", "--seasons", str(season),
                           "--cutoff", f"{season}-12-31", "--start-date", start, "--end-date", end,
                           "--root", str(root)]
                began = datetime.now(timezone.utc).isoformat()
                print(json.dumps({"batch": key, "state": "running", "began_at": began}), flush=True)
                with output_path.open("w") as out, error_path.open("w") as err:
                    try:
                        result = subprocess.run(command, cwd=REPO, stdout=out, stderr=err, check=False)
                        code = result.returncode
                    except KeyboardInterrupt:
                        code = 130
                record = {"task": "T18", "lane": "mlb_aggregates_events", "batch": key,
                          "command": command, "started_at": began,
                          "ended_at": datetime.now(timezone.utc).isoformat(), "exit_code": code,
                          "requested_start": start, "requested_end": end,
                          "outcome_cutoff": f"{season}-12-31",
                          "stdout_path": str(output_path.relative_to(REPO)) if output_path.is_relative_to(REPO) else str(output_path),
                          "stderr_path": str(error_path.relative_to(REPO)) if error_path.is_relative_to(REPO) else str(error_path)}
                if code == 0:
                    payload = json.loads(output_path.read_text())
                    snapshot = root / "mlb/snapshots" / payload["snapshot_id"] / "manifest.json"
                    record.update(snapshot_id=payload["snapshot_id"], manifest_sha256=hashlib.sha256(snapshot.read_bytes()).hexdigest(),
                                  scheduled_games=payload["scheduled_game_count"], normalized_games=payload["normalized_game_count"],
                                  incomplete_games=payload["incomplete_game_count"], mismatches=payload["mismatch_count"],
                                  completeness_status=payload["completeness_status"])
                else:
                    record["failure_summary"] = output_path.read_text()[-2000:] + error_path.read_text()[-2000:]
                temporary = base / f".{key}.{uuid.uuid4().hex}.tmp"
                temporary.write_text(json.dumps(record, indent=2) + "\n")
                temporary.replace(record_path)
                print(json.dumps(record), flush=True)
                if code:
                    raise SystemExit(code)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=REPO / "var/mlb-platform")
    parser.add_argument("--seasons", default="2025,2024,2019,2020,2010,2011,2012,2013,2014,2015,2016,2017,2018,2021,2022,2023")
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    seasons = [int(value) for value in args.seasons.split(",")]
    if not seasons or len(set(seasons)) != len(seasons) or any(year < 2010 or year > 2025 for year in seasons):
        parser.error("provide unique admitted seasons from 2010 through 2025")
    if args.run:
        acquire(args.root.resolve(), seasons)
    else:
        print(json.dumps({"network_access": False, "seasons": seasons, "months_per_season": 12,
                          "readiness_claim": False, "source_lease": "t18_acquisition"}, indent=2))


if __name__ == "__main__":
    main()
