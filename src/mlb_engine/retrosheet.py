"""Retrosheet annual-archive normalization and non-destructive reconciliation."""
from __future__ import annotations

import csv, hashlib, io, json, os, re, uuid, zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Mapping

from baseball_core.licensed_imports import LicensedImportError, import_licensed_file
from baseball_core.paths import contained_path
from baseball_core.storage import ImmutableRawStore
import pyarrow.parquet as pq

MAX_MEMBERS, MAX_MEMBER, MAX_TOTAL, MAX_RATIO = 256, 16 << 20, 64 << 20, 200
EVENT_SUFFIXES = {".EVA", ".EVN", ".EVE", ".EVF", ".EVP", ".EVR", ".EVW", ".EDA", ".EDN"}
RUNNER_ONLY = ("BK", "CS", "DI", "OA", "PB", "PO", "SB", "WP")


def _rows(payload: bytes, label: str) -> list[list[str]]:
    try:
        return [r for r in csv.reader(io.StringIO(payload.decode("utf-8-sig")), strict=True) if r]
    except (UnicodeDecodeError, csv.Error) as exc:
        raise ValueError(f"Retrosheet {label} is not valid UTF-8 CSV") from exc


def _classify(code: str) -> tuple[str, dict[str, int] | None]:
    basic = code.split(".", 1)[0].split("/", 1)[0].rstrip("#!?")
    if basic in {"NP", "FLE"}: return "no_play", None
    if basic.startswith(RUNNER_ONLY): return "runner_only", None
    batter = basic.split("+", 1)[0]
    hit = bool(re.fullmatch(r"(?:S[1-9]?|D[1-9]?|T[1-9]?|DGR|H(?:R)?[1-9]?)", batter))
    homer = bool(re.fullmatch(r"H(?:R)?[1-9]?", batter))
    supported = hit or bool(re.fullmatch(r"(?:K[1-9]*|HP|W|IW|I|C/E[123]|(?:[1-9]+(?:\([B123]\))?)+|E[1-9]|FC[1-9]?)(?:\([^)]*\))?", batter))
    return (("plate_appearance", {"plate_appearances": 1, "hits": int(hit), "home_runs": int(homer)})
            if supported else ("unsupported", None))


def _event_file(payload: bytes, member: str, manifest_flags: Iterable[str]) -> dict[str, Any]:
    games, events, comments, context = [], [], [], []
    game = None; sequence = 0
    for line, row in enumerate(_rows(payload, member), 1):
        kind = row[0].strip().lower()
        if kind == "id":
            if len(row) < 2 or not row[1].strip(): raise ValueError(f"{member}:{line} id lacks game id")
            game = {"source_game_id": row[1].strip(), "source_member": member, "info": {},
                    "manifest_reconstruction_flags": sorted(set(manifest_flags)), "home_bats_first": False}
            games.append(game); sequence = 0; continue
        if game is None: raise ValueError(f"{member}:{line} record precedes game id")
        if kind == "info":
            if len(row) < 3: raise ValueError(f"{member}:{line} info lacks fields")
            game["info"][row[1].strip().lower()] = row[2]
            if row[1].strip().lower() == "htbf": game["home_bats_first"] = row[2].strip().lower() == "true"
        elif kind == "play":
            if len(row) < 7: raise ValueError(f"{member}:{line} play lacks fields")
            sequence += 1; code = row[6]; event_kind, counts = _classify(code); flags = set(manifest_flags)
            if code.rstrip().endswith("#"): flags.add("uncertain_play_number_sign")
            if "?" in code or row[4] == "??": flags.add("uncertain_source_notation")
            events.append({"event_id": f"retrosheet:{game['source_game_id']}:{sequence}",
                "source_game_id": game["source_game_id"], "source_member": member, "source_row": line,
                "sequence": sequence, "inning": row[1], "batting_side": row[2], "batter_id": row[3],
                "count": row[4], "pitches": row[5], "event_code": code, "event_kind": event_kind,
                "derived_counts": counts, "reconstruction_flags": sorted(flags)})
        else:
            (comments if kind == "com" else context).append({"source_game_id": game["source_game_id"],
                "source_member": member, "source_row": line, "record_type": kind, "fields": row[1:]})
    if not games: raise ValueError(f"Retrosheet {member} contains no games")
    return {"games": games, "events": events, "comments": comments, "context_records": context}


def parse_retrosheet_events(payload: bytes, *, manifest_flags: Iterable[str] = ()) -> list[dict[str, Any]]:
    parsed = _event_file(payload, "payload.EVN", manifest_flags)
    if not parsed["events"]: raise ValueError("Retrosheet bulk file contains no play events")
    return parsed["events"]


def parse_retrosheet_archive(payload: bytes, *, manifest_flags: Iterable[str] = ()) -> dict[str, Any]:
    try: archive = zipfile.ZipFile(io.BytesIO(payload))
    except (zipfile.BadZipFile, OSError) as exc: raise ValueError("Retrosheet annual input must be a valid ZIP archive") from exc
    infos = archive.infolist()
    if not infos or len(infos) > MAX_MEMBERS: raise ValueError("Retrosheet ZIP has invalid member count")
    total = 0
    for item in infos:
        path = PurePosixPath(item.filename)
        if path.is_absolute() or ".." in path.parts or item.is_dir(): raise ValueError(f"unsafe ZIP member {item.filename!r}")
        if item.file_size > MAX_MEMBER: raise ValueError(f"ZIP member exceeds size limit: {item.filename}")
        if item.file_size and item.compress_size == 0: raise ValueError(f"invalid compression metadata: {item.filename}")
        if item.compress_size and item.file_size / item.compress_size > MAX_RATIO: raise ValueError(f"compression ratio too high: {item.filename}")
        total += item.file_size
    if total > MAX_TOTAL: raise ValueError("Retrosheet ZIP exceeds uncompressed size limit")
    games, events, comments, context, teams, rosters, members = [], [], [], [], [], [], []
    for item in sorted(infos, key=lambda i: i.filename):
        data = archive.read(item); name = PurePosixPath(item.filename).name; upper = name.upper()
        members.append({"name": item.filename, "size": item.file_size, "sha256": hashlib.sha256(data).hexdigest()})
        if PurePosixPath(upper).suffix in EVENT_SUFFIXES:
            parsed = _event_file(data, item.filename, manifest_flags)
            games += parsed["games"]; events += parsed["events"]; comments += parsed["comments"]; context += parsed["context_records"]
        elif re.fullmatch(r"TEAM\d{4}", upper):
            for line, row in enumerate(_rows(data, item.filename), 1):
                if len(row) < 4: raise ValueError(f"{item.filename}:{line} team row lacks fields")
                teams.append({"team_code": row[0], "league_code": row[1], "city": row[2], "nickname": row[3], "source_member": item.filename, "source_row": line})
        elif upper.endswith(".ROS"):
            for line, row in enumerate(_rows(data, item.filename), 1):
                if len(row) < 7: raise ValueError(f"{item.filename}:{line} roster row lacks fields")
                rosters.append({"person_source_id": row[0], "last_name": row[1], "first_name": row[2], "bats": row[3], "throws": row[4], "team_code": row[5], "position": row[6], "source_member": item.filename, "source_row": line})
    if not events: raise ValueError("Retrosheet annual ZIP contains no play events")
    if not teams: raise ValueError("Retrosheet annual ZIP contains no season TEAM file")
    if not rosters: raise ValueError("Retrosheet annual ZIP contains no roster files")
    game_ids = [game["source_game_id"] for game in games]
    if len(game_ids) != len(set(game_ids)): raise ValueError("duplicate Retrosheet source game id across event members")
    event_ids = [event["event_id"] for event in events]
    if len(event_ids) != len(set(event_ids)): raise ValueError("duplicate Retrosheet event id across event members")
    by_game: dict[str, list[dict[str, Any]]] = {}
    for event in events: by_game.setdefault(event["source_game_id"], []).append(event)
    counts = []
    for game in games:
        rows = by_game.get(game["source_game_id"], []); supported = [r for r in rows if r["event_kind"] == "plate_appearance"]
        unsupported = [r for r in rows if r["event_kind"] == "unsupported"]
        counts.append({"source_game_id": game["source_game_id"], "plate_appearances": len(supported),
            "home_runs": sum((r["derived_counts"] or {}).get("home_runs", 0) for r in supported),
            "count_status": "partial" if unsupported else "supported_event_families",
            "unsupported_event_count": len(unsupported), "unsupported_metrics": ["runs", "rbi", "outs"],
            "canonical_replacement": False})
    return {"schema_version": "1.0.0", "games": games, "events": events, "comments": comments,
        "context_records": context, "teams": teams, "rosters": rosters, "game_counts": counts,
        "archive_members": members, "quarantine": [r for r in events if r["event_kind"] == "unsupported"]}


def _identity(row: Mapping[str, Any], crosswalk: Mapping[tuple[str, str, int], str], provider: str):
    date, home, away = row.get("official_date") or row.get("date"), row.get("home_team_id") or row.get("hometeam"), row.get("away_team_id") or row.get("visteam")
    try: year = int(str(date).replace("/", "-")[:4]) if date else 0
    except (TypeError, ValueError): return None
    normalized_date = str(date).replace("/", "-")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", normalized_date): return None
    if provider == "canonical":
        dh = row.get("doubleheader")
        if dh not in {True, False}: return None
        number = row.get("doubleheader_number") if dh else 0
    else:
        number = row.get("number")
        if number is None: return None
    if not all(isinstance(v, str) and v for v in (date, home, away)): return None
    home = crosswalk.get((provider, home, year), home if provider == "canonical" else ""); away = crosswalk.get((provider, away, year), away if provider == "canonical" else "")
    if isinstance(number, bool) or not (isinstance(number, (int, str)) and str(number).isdigit()): return None
    try: return (normalized_date, home, away, int(number)) if home and away else None
    except (TypeError, ValueError): return None


def canonical_summary_from_t07(*, root: Path, manifest_path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Verify and summarize accepted T07 game/team artifacts plus raw schedule DH evidence."""
    manifest_bytes = manifest_path.read_bytes(); manifest = json.loads(manifest_bytes)
    if manifest.get("source_id") != "mlb_statsapi": raise ValueError("canonical manifest is not a T07 StatsAPI snapshot")
    if manifest.get("completeness_status") != "complete": raise ValueError("canonical T07 snapshot is not complete")
    artifacts = {row.get("table"): row for row in manifest.get("artifacts", []) if isinstance(row, Mapping)}
    if not all(name in artifacts for name in ("game", "team_game")): raise ValueError("T07 manifest lacks game/team_game artifacts")
    tables = {}
    lineage = {"manifest_path": str(manifest_path), "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(), "artifacts": []}
    for name in ("game", "team_game"):
        row = artifacts[name]; path = contained_path(root, row["path"]); digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != row.get("sha256"): raise ValueError(f"T07 {name} artifact hash mismatch")
        table = pq.read_table(path)
        if type(row.get("row_count")) is not int or table.num_rows != row["row_count"]: raise ValueError(f"T07 {name} row count mismatch")
        tables[name] = table.to_pylist(); lineage["artifacts"].append({"path": row["path"], "sha256": digest})
    dh_by_pk = {}
    store = ImmutableRawStore(root)
    for raw in manifest.get("source_lineages", []):
        if raw.get("kind") != "schedule": continue
        metadata_path = contained_path(root, raw["metadata_path"]); artifact = store.load(raw["metadata_path"]); payload = json.loads(store.read(artifact))
        lineage["artifacts"].append({"metadata_path": raw["metadata_path"], "metadata_sha256":hashlib.sha256(metadata_path.read_bytes()).hexdigest(), "payload_path":artifact.payload_path, "payload_sha256": artifact.payload_sha256})
        for day in payload.get("dates", []):
            for game in day.get("games", []):
                pk = game.get("gamePk"); marker = game.get("doubleHeader")
                if type(pk) is int and isinstance(marker, str):
                    marker = marker.upper()
                    if marker not in {"N","Y","S"}: raise ValueError("T07 schedule has unknown doubleHeader marker")
                    value = marker != "N"
                    if str(pk) in dh_by_pk and dh_by_pk[str(pk)] != value: raise ValueError("conflicting T07 doubleheader evidence")
                    dh_by_pk[str(pk)] = value
    team_rows = {}
    for row in tables["team_game"]:
        for field in ("plate_appearances", "home_runs"):
            if type(row.get(field)) is not int or row[field] < 0: raise ValueError(f"T07 team_game lacks valid {field}")
        team_rows.setdefault(row.get("source_game_id"), []).append(row)
    result = []
    for game in tables["game"]:
        source_id = str(game.get("source_game_id", "")); teams = team_rows.get(source_id, [])
        if game.get("is_complete") is not True: raise ValueError("T07 canonical game is incomplete")
        if not source_id or len(teams) != 2 or source_id not in dh_by_pk: raise ValueError("T07 game lacks two team counts or raw doubleheader evidence")
        if {row.get("side") for row in teams} != {"home","away"} or len({row.get("team_id") for row in teams}) != 2: raise ValueError("T07 team_game rows do not identify distinct home and away teams")
        result.append({**game, "doubleheader": dh_by_pk[source_id],
            "plate_appearances": sum(r["plate_appearances"] for r in teams),
            "home_runs": sum(r["home_runs"] for r in teams)})
    return result, lineage


def reconcile_independent_counts(*, authoritative: Iterable[Mapping[str, Any]], independent: Iterable[Mapping[str, Any]], team_crosswalk: Iterable[Mapping[str, Any]] = ()) -> list[dict[str, Any]]:
    crosswalk = {}
    for row in team_crosswalk:
        if row.get("version") is None: raise ValueError("team crosswalk row lacks version")
        if type(row.get("season")) is not int: raise ValueError("team crosswalk row lacks integer season")
        key = (str(row.get("provider", "")), str(row.get("external_team_id", "")), row["season"]); value = str(row.get("canonical_team_id", ""))
        if not all(key) or not value or (key in crosswalk and crosswalk[key] != value): raise ValueError("invalid or conflicting team crosswalk row")
        crosswalk[key] = value
    def group(rows, provider):
        good, bad, source_ids = {}, [], {}
        for row in rows:
            source_id = str(row.get("source_game_id", ""))
            if source_id: source_ids[source_id] = source_ids.get(source_id, 0) + 1
            key = _identity(row, crosswalk, provider)
            (good.setdefault(key, []).append(row) if key else bad.append(row))
        return good, bad, source_ids
    primary, bad_p, ids_p = group(authoritative, "canonical"); secondary, bad_s, ids_s = group(independent, "retrosheet"); reports = []
    for provider, ids in (("mlb_statsapi", ids_p), ("retrosheet", ids_s)):
        reports += [{"status":"quarantine","reason":"duplicate_source_game_id","provider":provider,"source_game_id":key,"count":count} for key,count in sorted(ids.items()) if count > 1]
    reports += [{"status": "quarantine", "reason": "missing_canonical_game_identity", "source_game_id": r.get("source_game_id")} for r in bad_p]
    reports += [{"status": "quarantine", "reason": "missing_team_crosswalk_or_game_identity", "source_game_id": r.get("source_game_id")} for r in bad_s]
    for key in sorted(primary.keys() | secondary.keys()):
        p, s = primary.get(key, []), secondary.get(key, [])
        if len(p) > 1 or len(s) > 1: reports.append({"game_identity": list(key), "status": "quarantine", "reason": "ambiguous_or_duplicate_game_mapping", "authoritative_candidates": len(p), "independent_candidates": len(s)}); continue
        if not p or not s: reports.append({"game_identity": list(key), "status": "quarantine", "reason": "missing_provider_game", "missing_provider": "mlb_statsapi" if not p else "retrosheet"}); continue
        if s[0].get("count_status") == "partial":
            reports.append({"game_identity": list(key), "status": "quarantine",
                            "reason": "partial_independent_event_classification",
                            "unsupported_event_count": s[0].get("unsupported_event_count")})
            continue
        for metric in ("plate_appearances", "home_runs"):
            pv, sv = p[0].get(metric), s[0].get(metric)
            if type(pv) is not int or pv < 0 or type(sv) is not int or sv < 0: reports.append({"game_identity": list(key), "status": "missing_count", "metric": metric, "missing_provider": "mlb_statsapi" if type(pv) is not int or pv < 0 else "retrosheet"})
            elif pv != sv: reports.append({"game_identity": list(key), "status": "disagreement", "metric": metric, "authoritative_source_game_id":p[0].get("source_game_id"), "independent_source_game_id":s[0].get("source_game_id"), "authoritative_value": pv, "independent_value": sv, "canonical_replacement": False})
            else: reports.append({"game_identity":list(key), "status":"match", "metric":metric,
                "authoritative_source_game_id":p[0].get("source_game_id"), "independent_source_game_id":s[0].get("source_game_id"),
                "authoritative_value":pv, "independent_value":sv, "canonical_replacement":False})
    return reports


def _write(path: Path, value: Any) -> dict[str, Any]:
    data = (json.dumps(value, sort_keys=True, indent=2) + "\n").encode(); path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_bytes() != data: raise FileExistsError(f"immutable historical artifact differs: {path}")
    if not path.exists():
        temp = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
        try:
            with temp.open("xb") as stream: stream.write(data); stream.flush(); os.fsync(stream.fileno())
            os.replace(temp, path)
        finally: temp.unlink(missing_ok=True)
    return {"path": path.name, "sha256": hashlib.sha256(data).hexdigest(), "row_count": len(value) if isinstance(value, list) else None}


def import_retrosheet_bulk(*, root: Path, source_registry: Path, input_path: Path, manifest_path: Path, canonical_games: Path | None = None, canonical_snapshot: Path | None = None, team_crosswalk: Path | None = None) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("source_id") != "retrosheet" or manifest.get("artifact_type") != "historical_reconstruction": raise LicensedImportError("Retrosheet bulk history requires a Retrosheet historical_reconstruction manifest")
    validator = lambda payload: parse_retrosheet_archive(payload, manifest_flags=manifest.get("reconstruction_flags", []))
    # Canonical dependencies are validated and hashed before the accepted import is published.
    canonical = crosswalk = None; dependency_hashes = {}
    if canonical_games is not None and canonical_snapshot is not None: raise ValueError("choose one canonical input")
    if canonical_games is not None or canonical_snapshot is not None:
        if team_crosswalk is None: raise ValueError("canonical reconciliation requires --team-crosswalk")
        crosswalk_bytes = team_crosswalk.read_bytes(); crosswalk = json.loads(crosswalk_bytes)
        if canonical_snapshot is not None:
            canonical, canonical_lineage = canonical_summary_from_t07(root=root, manifest_path=canonical_snapshot)
            canonical_bytes = json.dumps(canonical, sort_keys=True).encode()
        else:
            canonical_bytes = canonical_games.read_bytes(); canonical = json.loads(canonical_bytes); canonical_lineage = {"path": str(canonical_games), "sha256": hashlib.sha256(canonical_bytes).hexdigest()}
        if not isinstance(canonical, list) or not isinstance(crosswalk, list): raise ValueError("reconciliation inputs must be JSON arrays")
        reconcile_independent_counts(authoritative=canonical, independent=[], team_crosswalk=crosswalk)
        dependency_hashes = {"canonical_lineage": canonical_lineage, "team_crosswalk":{"path":str(team_crosswalk),"sha256":hashlib.sha256(crosswalk_bytes).hexdigest()}}
    record = import_licensed_file(root=root, source_registry=source_registry, input_path=input_path, manifest_path=manifest_path, validator=validator)
    normalized = record.pop("_validation_result", None)
    if normalized is None: raise RuntimeError("licensed import validator did not return validated content")
    normalized_hash = hashlib.sha256(json.dumps(normalized, sort_keys=True).encode()).hexdigest()
    parser_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    snapshot_digest = hashlib.sha256(json.dumps({"import_id": record["import_id"], "normalized":normalized_hash, "parser":parser_hash, **dependency_hashes}, sort_keys=True).encode()).hexdigest()[:20]
    destination = contained_path(root, Path("history/snapshots") / f"retrosheet-{snapshot_digest}"); artifacts = []
    for name in ("games", "events", "comments", "context_records", "teams", "rosters", "game_counts", "quarantine", "archive_members"): artifacts.append(_write(destination / f"{name}.json", normalized[name]))
    reconciliation = []
    if canonical_games is not None or canonical_snapshot is not None:
        game_info = {g["source_game_id"]: g["info"] for g in normalized["games"]}
        independent = [{**r, **game_info[r["source_game_id"]]} for r in normalized["game_counts"]]
        reconciliation = reconcile_independent_counts(authoritative=canonical, independent=independent, team_crosswalk=crosswalk)
        artifacts.append(_write(destination / "reconciliation.json", reconciliation))
    summary = {**record, "snapshot_id": f"retrosheet-{snapshot_digest}", "parser_sha256":parser_hash, "normalized_sha256":normalized_hash, **dependency_hashes, "event_count": len(normalized["events"]), "game_count": len(normalized["games"]), "roster_count": len(normalized["rosters"]), "team_count": len(normalized["teams"]), "quarantine_count": len(normalized["quarantine"]), "reconciliation_count": len(reconciliation), "compared_metric_count":sum(r.get("status") in {"match","disagreement"} for r in reconciliation), "matched_metric_count":sum(r.get("status")=="match" for r in reconciliation), "normalized_artifacts": artifacts}
    _write(destination / "normalization_manifest.json", summary); return summary
