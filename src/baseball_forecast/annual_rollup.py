"""Offline reconciliation of monthly T18 snapshots into immutable annual inputs."""

from __future__ import annotations

import hashlib
import json
from calendar import monthrange
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from baseball_core.paths import contained_path, require_same_root
from baseball_core.storage import ImmutableRawStore
from milb_engine.statsapi_milb import canonical_level_with_affiliation


MLB_KEYS = {"game":("game_id",), "team_game":("game_id","team_id"),
    "player_game_batting":("game_id","person_id","team_id"),
    "player_game_pitching":("game_id","person_id","team_id","stint"),
    "plate_appearance":("game_id","plate_appearance_id")}
MILB_KEYS = {"team":("team_id","season"), "game":("game_id",),
    "team_game":("game_id","team_id"), "player_game_batting":("game_id","person_id","team_id"),
    "player_game_pitching":("game_id","person_id","team_id"),
    "population":("person_id","team_id","season")}


def _verified_identity(root: Path, manifest_path: Path, season: int) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Verify one real season identity snapshot and return its dated affiliations."""
    root = root.resolve()
    candidate = manifest_path if manifest_path.is_absolute() else root / manifest_path
    path = require_same_root(root, candidate)
    payload = path.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    manifest = json.loads(payload)
    if (manifest.get("provenance") != "real" or manifest.get("target_season") != season
            or manifest.get("observed_mlb_organizations") != 30):
        raise ValueError("annual identity snapshot is not the complete canonical season identity")
    affiliations_path = None
    for artifact in manifest.get("artifacts", ()):
        artifact_path = contained_path(root, artifact["path"])
        if (not artifact_path.exists()
                or hashlib.sha256(artifact_path.read_bytes()).hexdigest() != artifact.get("sha256")):
            raise ValueError("annual identity artifact hash differs")
        if str(artifact["path"]).endswith("affiliations.json"):
            affiliations_path = artifact_path
    if affiliations_path is None:
        raise ValueError("annual identity snapshot lacks dated affiliations")
    affiliations = json.loads(affiliations_path.read_text(encoding="utf-8"))
    mlb_orgs = {str(row["organization_id"]) for row in affiliations
                if row.get("level_id") == "MLB" and row.get("organization_id")
                and date.fromisoformat(str(row["valid_from"])[:10]) <= date(season, 12, 31)
                and date.fromisoformat(str(row["valid_through"])[:10]) >= date(season, 1, 1)}
    if len(mlb_orgs) != 30:
        raise ValueError("annual identity affiliations do not cover the canonical MLB organizations")
    return affiliations, {"manifest_path": str(path.relative_to(root)), "sha256": digest}


def _organization_at(affiliations: list[dict[str, Any]], team_id: object, observed: date) -> str:
    matches = {str(row["organization_id"]) for row in affiliations
               if str(row.get("team_id")) == str(team_id) and row.get("organization_id")
               and date.fromisoformat(str(row["valid_from"])[:10]) <= observed
               <= date.fromisoformat(str(row["valid_through"])[:10])}
    if len(matches) != 1:
        raise ValueError("annual regular-season team lacks one dated canonical organization")
    return next(iter(matches))


def _dimension_at(affiliations: list[dict[str, Any]], team_id: object, observed: date,
                  *, season: int, team: dict[str, Any] | None = None) -> tuple[str, int, str]:
    matches = {(str(row["organization_id"]), str(row["level_id"])) for row in affiliations
               if str(row.get("team_id")) == str(team_id) and row.get("organization_id")
               and row.get("level_id")
               and date.fromisoformat(str(row["valid_from"])[:10]) <= observed
               <= date.fromisoformat(str(row["valid_through"])[:10])}
    if len(matches) != 1:
        raise ValueError("annual regular-season team lacks one dated canonical organization or level")
    organization_id, level_id = next(iter(matches))
    if team is not None:
        level_id = canonical_level_with_affiliation(
            team, season=season, affiliation_level=level_id)
    return organization_id, season, level_id


def _dedup(rows: list[dict[str, Any]], keys: tuple[str, ...], table: str) -> list[dict[str, Any]]:
    found = {}
    for row in rows:
        key = tuple(row.get(name) for name in keys)
        if key in found and found[key] != row: raise ValueError(f"conflicting annual {table} duplicate {key}")
        found[key] = row
    return [found[key] for key in sorted(found, key=str)]


def _merge_mlb_games(root: Path, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Coalesce only source-proved schedule history of the same final game."""
    history = {"raw_artifacts", "source_status_evidence", "original_scheduled_at",
               "scheduled_at", "was_postponed", "is_resumed"}
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault(row["game_id"], []).append(row)
    merged = []
    store = ImmutableRawStore(root)
    schedules: dict[str, Any] = {}
    canonical = lambda value: json.dumps(value, sort_keys=True, separators=(",", ":"))
    for game_id, variants in sorted(groups.items()):
        first = variants[0]
        if all(row == first for row in variants):
            merged.append(first)
            continue
        invariant = {key: value for key, value in first.items() if key not in history}
        finals = lambda row: sorted(canonical(a) for a in row.get("raw_artifacts", [])
                                    if a.get("kind") != "schedule")
        if (any({key: value for key, value in row.items() if key not in history} != invariant
                or finals(row) != finals(first) for row in variants)
                or not first.get("is_complete", True) or first.get("is_partial", False)):
            raise ValueError(f"conflicting annual game duplicate {game_id}")
        artifacts = {canonical(a): a for row in variants for a in row.get("raw_artifacts", [])}
        final_times: set[str] = set()
        source_times: set[str] = set()
        for artifact in artifacts.values():
            if artifact.get("kind") != "schedule":
                continue
            metadata = artifact["metadata_path"]
            if metadata not in schedules:
                verified = store.load(metadata)
                if (verified.payload_sha256 != artifact.get("payload_sha256")
                        or verified.request_url != artifact.get("request_url")):
                    raise ValueError("annual schedule lineage differs from verified raw source")
                schedules[metadata] = json.loads(store.read(verified))
            for day in schedules[metadata].get("dates", []):
                for game in day.get("games", []):
                    if str(game.get("gamePk")) != game_id.rsplit(":", 1)[-1]:
                        continue
                    when = game.get("gameDate")
                    if not isinstance(when, str):
                        raise ValueError("annual schedule lacks an evidenced game time")
                    source_times.add(when)
                    status = game.get("status", {})
                    if (status.get("codedGameState") in {"F", "O"}
                            and not any(word in str(status.get("detailedState", "")).lower()
                                        for word in ("postpon", "cancel", "suspend"))):
                        final_times.add(when)
        originals = {row.get("original_scheduled_at") for row in variants}
        scheduled = {row.get("scheduled_at") for row in variants}
        if (len(final_times) != 1 or not originals <= source_times
                or not scheduled <= source_times or not final_times <= scheduled):
            raise ValueError(f"ambiguous annual schedule history {game_id}")
        result = dict(first)
        result["raw_artifacts"] = [artifacts[key] for key in sorted(artifacts)]
        result["source_status_evidence"] = sorted({value for row in variants
                                                   for value in row.get("source_status_evidence", [])})
        for flag in ("was_postponed", "is_resumed"):
            if any(type(row.get(flag)) is not bool for row in variants):
                raise ValueError("annual schedule history has an invalid flag")
            result[flag] = any(row[flag] for row in variants)
        result["original_scheduled_at"] = min(originals, key=lambda value: datetime.fromisoformat(value.replace("Z", "+00:00")))
        result["scheduled_at"] = next(iter(final_times))
        merged.append(result)
    return merged


def _merge_population(rows: list[dict[str,Any]]) -> list[dict[str,Any]]:
    grouped: dict[tuple[Any,...],list[dict[str,Any]]] = {}
    for row in rows: grouped.setdefault((row.get("person_id"),row.get("team_id"),row.get("season")),[]).append(row)
    result=[]
    for key,values in sorted(grouped.items(),key=lambda item:str(item[0])):
        values.sort(key=lambda row:row.get("observation_date", "")); merged=dict(values[-1])
        for field in ("organization_id","level_id","mlb_debut"):
            known={row.get(field) for row in values if row.get(field) is not None}
            if len(known)>1: raise ValueError(f"conflicting annual population {field} for {key}")
            if known: merged[field]=known.pop()
        for field in ("population_sources","source_lineages","status_evidence","eligibility_evidence","observations"):
            unique={json.dumps(item,sort_keys=True,separators=(",",":")):item for row in values for item in row.get(field,[])}
            merged[field]=[unique[token] for token in sorted(unique)]
        result.append(merged)
    return result


def reconcile_annual_lane(root: Path, *, lane: str, season: int, publish: bool = False,
                          identity_manifest: Path | None = None) -> dict[str, Any]:
    if lane not in {"mlb", "milb"}: raise ValueError("lane must be mlb or milb")
    root = root.resolve()
    record_dir = contained_path(root, Path("training/acquisition") / lane)
    records, gaps = [], []
    for month in range(1,13):
        path = record_dir / f"{season}-{month:02d}.record.json"
        if not path.exists(): gaps.append(f"month:{month:02d}:missing_record"); continue
        row = json.loads(path.read_text())
        expected_start=f"{season}-{month:02d}-01"; expected_end=f"{season}-{month:02d}-{monthrange(season,month)[1]:02d}"
        incomplete = row.get("incomplete_games", row.get("incomplete", 0))
        mismatches = row.get("mismatches", row.get("mismatch_count", 0))
        if (row.get("exit_code") != 0 or incomplete != 0 or mismatches != 0 or
                row.get("requested_start") != expected_start or row.get("requested_end") != expected_end):
            gaps.append(f"month:{month:02d}:invalid_record"); continue
        manifest_path = contained_path(root, Path(lane) / "snapshots" / row["snapshot_id"] / "manifest.json")
        if hashlib.sha256(manifest_path.read_bytes()).hexdigest() != row.get("manifest_sha256"):
            gaps.append(f"month:{month:02d}:manifest_hash_mismatch"); continue
        manifest=json.loads(manifest_path.read_text())
        artifact_bad=False
        for artifact in manifest.get("artifacts",[]):
            artifact_path=contained_path(root,artifact["path"])
            if hashlib.sha256(artifact_path.read_bytes()).hexdigest()!=artifact["sha256"]:
                artifact_bad=True; break
        if artifact_bad:
            gaps.append(f"month:{month:02d}:artifact_hash_mismatch"); continue
        windows=manifest.get("schedule_windows",[])
        schedule_lineage=[x for x in manifest.get("source_lineages",[]) if x.get("kind")=="schedule"]
        if not windows or not schedule_lineage or not any(x.get("start_date")==expected_start and x.get("end_date")==expected_end for x in windows):
            gaps.append(f"month:{month:02d}:unproved_schedule_window"); continue
        records.append((month,row,manifest_path,manifest))
    result: dict[str,Any] = {"schema_version":"1.0.0","lane":lane,"season":season,"provenance":"real",
        "state":"incomplete" if gaps else "observed","observed_months":[row[0] for row in records],
        "gaps":gaps,"monthly_snapshot_ids":[row[1]["snapshot_id"] for row in records],
        "monthly_manifest_sha256s":[row[1]["manifest_sha256"] for row in records]}
    if gaps or not publish: return result
    if identity_manifest is None:
        raise ValueError("annual publication requires an explicit canonical identity manifest")
    affiliations, identity_binding = _verified_identity(root, identity_manifest, season)
    result["identity_manifests"] = [identity_binding]
    keys = MLB_KEYS if lane == "mlb" else MILB_KEYS
    annual_dir = contained_path(root, Path("training/annual") / lane / str(season))
    artifacts=[]; prepared=[]; regular_games:set[str]=set(); team_ids:set[str]=set(); organization_ids:set[str]=set()
    game_rows=[]
    for _,_,manifest_path,_ in records:
        path=manifest_path.parent/"game.parquet"
        if path.exists() and "_empty" not in pq.read_schema(path).names: game_rows.extend(pq.read_table(path).to_pylist())
    regular_game_dates={str(row["game_id"]):date.fromisoformat(str(row["official_date"])[:10])
                        for row in game_rows if row.get("game_type","R")=="R"}
    regular_games=set(regular_game_dates)
    if any(row.get("is_partial") or not row.get("is_complete",True) for row in game_rows):
        raise ValueError("annual rollup contains a partial or nonterminal game")
    for table, table_keys in keys.items():
        rows=[]
        for _,_,manifest_path,_ in records:
            path=manifest_path.parent/f"{table}.parquet"
            if path.exists() and "_empty" not in pq.read_schema(path).names: rows.extend(pq.read_table(path).to_pylist())
        if lane == "mlb" and table == "game":
            rows = _merge_mlb_games(root, rows)
        else:
            rows=_merge_population(rows) if table=="population" else _dedup(rows,table_keys,table)
        if table == "plate_appearance" and rows:
            columns = sorted({key for row in rows for key in row})
            rows = [{key: row.get(key) for key in columns} for row in rows]
        if table=="team_game":
            for row in rows:
                game_id=str(row["game_id"])
                if game_id in regular_games:
                    team_ids.add(str(row["team_id"]))
                    organization_ids.add(_organization_at(affiliations, row["team_id"], regular_game_dates[game_id]))
        target=annual_dir/f"{table}.parquet"
        table_value=pa.Table.from_pylist(rows) if rows else pa.table({"_empty":pa.array([],type=pa.string())})
        if target.exists() and pq.read_table(target).to_pylist()!=table_value.to_pylist(): raise FileExistsError(f"annual {table} differs")
        prepared.append((table,target,table_value,len(rows)))
    if len(organization_ids) != 30:
        raise ValueError("annual regular-season rows do not cover all canonical organizations")
    for table,target,table_value,row_count in prepared:
        target.parent.mkdir(parents=True,exist_ok=True)
        if not target.exists(): pq.write_table(table_value,target,compression="zstd")
        artifacts.append({"table":table,"path":str(target.relative_to(root)),"row_count":row_count,
                          "sha256":hashlib.sha256(target.read_bytes()).hexdigest()})
    result.update({"regular_season_game_count":len(regular_games),"regular_season_team_count":len(team_ids),
                   "organization_count":len(organization_ids),"artifacts":artifacts})
    payload=(json.dumps(result,sort_keys=True,separators=(",",":"))+"\n").encode(); target=annual_dir/"manifest.json"
    if target.exists() and target.read_bytes()!=payload: raise FileExistsError("annual rollup manifest differs")
    target.write_bytes(payload); result["manifest_sha256"]=hashlib.sha256(payload).hexdigest()
    return result


def _verified_milb_source(root: Path, path: Path, expected: str) -> dict[str, Any]:
    """Verify one canonical MiLB manifest, including every declared raw source."""
    path = require_same_root(root, path)
    payload = path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != expected:
        raise ValueError("MiLB source manifest hash differs")
    manifest = json.loads(payload)
    if manifest.get("provenance") != "real":
        raise ValueError("MiLB annual assembly requires real source manifests")
    artifacts = manifest.get("artifacts", ())
    if not artifacts:
        raise ValueError("MiLB source manifest lacks materialized artifacts")
    for artifact in artifacts:
        member = contained_path(root, artifact["path"])
        if (not member.exists()
                or hashlib.sha256(member.read_bytes()).hexdigest() != artifact.get("sha256")):
            raise ValueError("MiLB source artifact hash differs")
        if member.suffix == ".parquet" and artifact.get("row_count") is not None:
            if pq.read_table(member).num_rows != artifact["row_count"]:
                raise ValueError("MiLB source artifact row count differs")
    store = ImmutableRawStore(root)
    lineages = manifest.get("source_lineages", ())
    if not lineages:
        raise ValueError("MiLB source manifest lacks raw lineage")
    for lineage in lineages:
        raw = store.load(lineage["metadata_path"])
        if raw.payload_sha256 != lineage.get("payload_sha256"):
            raise ValueError("MiLB source raw lineage differs")
    return manifest


def _typed_monthly_pending(root: Path, manifest: dict[str, Any]) -> list[dict[str, Any]]:
    pending = manifest.get("lifecycle_pending", [])
    if not isinstance(pending, list) or manifest.get("lifecycle_pending_count", 0) != len(pending):
        raise ValueError("monthly lifecycle pending count differs")
    lineages = {row.get("metadata_path"): row for row in manifest.get("source_lineages", ())}
    scope = manifest.get("request_scope", {})
    requested_end = date.fromisoformat(str(scope.get("end_date")))
    outcome_cutoff = date.fromisoformat(str(scope.get("cutoff")))
    store = ImmutableRawStore(root)
    result = []
    for row in pending:
        if (set(row) != {"game_pk", "reason", "expected_successor_at", "source_refs"}
                or type(row["game_pk"]) is not int
                or row["reason"] != "lifecycle_successor_outside_requested_window"
                or not isinstance(row["expected_successor_at"], str)
                or not isinstance(row["source_refs"], list) or not row["source_refs"]):
            raise ValueError("monthly lifecycle pending inventory is not typed")
        when = datetime.fromisoformat(row["expected_successor_at"].replace("Z", "+00:00"))
        if when.tzinfo is None:
            raise ValueError("monthly lifecycle successor lacks a timezone")
        if not (when.date() > requested_end and when.date() <= outcome_cutoff):
            raise ValueError("monthly lifecycle successor is outside its admitted outcome window")
        for source in row["source_refs"]:
            if set(source) != {"metadata_path", "payload_sha256", "source_revision", "request_scope"}:
                raise ValueError("monthly lifecycle source reference is not typed")
            lineage = lineages.get(source["metadata_path"])
            if (lineage is None or lineage.get("kind") != "schedule"
                    or any(lineage.get(key) != source[key] for key in source)):
                raise ValueError("monthly lifecycle source reference differs from manifest lineage")
            if store.load(source["metadata_path"]).payload_sha256 != source["payload_sha256"]:
                raise ValueError("monthly lifecycle source payload differs")
        result.append(row)
    if len({row["game_pk"] for row in result}) != len(result):
        raise ValueError("monthly lifecycle inventory repeats a game")
    return sorted(result, key=lambda row: row["game_pk"])


def _milb_full_season_coverage(root: Path, manifest: dict[str, Any], *, season: int,
                               affiliations: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, int], set[str]]:
    artifacts = {row.get("table"): row for row in manifest.get("artifacts", ()) if row.get("table")}
    if set(MILB_KEYS) - set(artifacts):
        raise ValueError("full-season MiLB snapshot lacks canonical tables")
    counts = {table: int(artifacts[table].get("row_count", -1)) for table in MILB_KEYS}
    if any(counts[table] <= 0 for table in MILB_KEYS):
        raise ValueError("full-season MiLB snapshot has an empty canonical table")
    tables = {table: pq.read_table(contained_path(root, artifacts[table]["path"])).to_pylist()
              for table in MILB_KEYS}
    games = tables["game"]
    if any(row.get("is_partial") or not (row.get("is_complete") or row.get("is_no_play"))
           for row in games):
        raise ValueError("full-season MiLB snapshot contains a nonterminal game")
    source_ids = [str(row.get("source_game_id")) for row in games]
    if len(source_ids) != len(set(source_ids)):
        raise ValueError("full-season MiLB snapshot repeats a game outcome")
    coverage_ref = next((row for row in manifest.get("artifacts", ())
                         if Path(str(row.get("path", ""))).name == "coverage.json"), None)
    if coverage_ref is None:
        raise ValueError("full-season MiLB snapshot lacks coverage")
    coverage = json.loads(contained_path(root, coverage_ref["path"]).read_text(encoding="utf-8"))
    coverage_dimensions = {(str(row.get("organization_id")), row.get("season"), row.get("level_id"))
                           for row in coverage}
    # Team discovery is point-in-time, while game membership is dated.  A
    # legitimate transfer can therefore add a coverage dimension absent from
    # the discovery table.  Require exact coverage for the dated canonical
    # result dimensions instead of rejecting that transition.
    game_dates = {str(row["game_id"]): date.fromisoformat(str(row["official_date"])[:10])
                  for row in games}
    team_index = {(str(row.get("team_id")), row.get("season")): row for row in tables["team"]}
    dated_dimensions = set()
    for row in tables["team_game"]:
        observed = game_dates.get(str(row.get("game_id")))
        if observed is None:
            raise ValueError("full-season MiLB team result lacks its game date")
        team = team_index.get((str(row.get("team_id")), season))
        dated = _dimension_at(
            affiliations, row.get("team_id"), observed, season=season, team=team)
        row_dimension = (str(row.get("organization_id")), row.get("season"), row.get("level_id"))
        has_published_dimension = any(row.get(field) is not None
                                      for field in ("organization_id", "season", "level_id"))
        if has_published_dimension and row_dimension != dated:
            raise ValueError("full-season MiLB team result differs from dated affiliation")
        dated_dimensions.add(dated)
    organizations = {row[0] for row in dated_dimensions if row[0] not in {"None", ""}}
    levels = {str(row[2]) for row in dated_dimensions if row[2] is not None}
    if len(organizations) != 30 or not levels or coverage_dimensions != dated_dimensions:
        raise ValueError("full-season MiLB organization or level coverage differs from dated game membership")
    if any(row.get("season") != season or row.get("state") != "observed"
           or row.get("season_window_complete") is not True
           or row.get("season_outcome_complete") is not True
           or row.get("expected_team_game_count") != row.get("observed_team_game_count")
           or row.get("roster_expected_team_count") != row.get("roster_observed_team_count")
           or row.get("partial_game_count") != 0 or row.get("quarantine_count") != 0
           or row.get("unexpected_observed_team_game_count", 0) != 0
           or row.get("missing_canonical_game_count", 0) != 0
           or row.get("unresolved_expected_team_game_count", 0) != 0
           for row in coverage):
        raise ValueError("full-season MiLB coverage has an incomplete game, roster, or outcome denominator")
    regular = {str(row["game_id"]): date.fromisoformat(str(row["official_date"])[:10])
               for row in games if row.get("game_type", "R") == "R" and row.get("is_complete")}
    team_ids = set()
    actual_orgs = set()
    for row in tables["team_game"]:
        game_id = str(row["game_id"])
        if game_id in regular:
            team_ids.add(str(row["team_id"]))
            actual_orgs.add(_organization_at(affiliations, row["team_id"], regular[game_id]))
    if len(actual_orgs) != 30:
        raise ValueError("full-season MiLB games do not cover all canonical organizations")
    return games, {**counts, "regular_season_game_count": len(regular),
                   "regular_season_team_count": len(team_ids), "organization_count": len(actual_orgs)}, levels


def assemble_milb_full_season(root: Path, *, season: int, identity_manifest: Path,
                              identity_mapping: Path, annual_record: Path | None = None,
                              publish: bool = False) -> dict[str, Any]:
    """Bind 12 bounded acquisitions to one authoritative offline full-season replay."""
    if season == 2020:
        raise ValueError("MiLB 2020 uses the separate structural no-play path")
    root = root.resolve()
    record_dir = contained_path(root, "training/acquisition/milb")
    month_bindings = []
    source_bindings = []
    monthly_ids = []
    monthly_hashes = []
    pending_inventory: list[dict[str, Any]] = []
    monthly_schedule_lineages: dict[str, dict[str, Any]] = {}
    gaps = []
    for month in range(1, 13):
        record_path = record_dir / f"{season}-{month:02d}.record.json"
        if not record_path.exists():
            gaps.append(f"month:{month:02d}:missing_record")
            continue
        record_payload = record_path.read_bytes()
        record = json.loads(record_payload)
        expected_start = f"{season}-{month:02d}-01"
        expected_end = f"{season}-{month:02d}-{monthrange(season, month)[1]:02d}"
        if (record.get("exit_code") != 0 or record.get("requested_start") != expected_start
                or record.get("requested_end") != expected_end
                or record.get("outcome") not in {"acquired", "acquired_pending_lifecycle"}):
            gaps.append(f"month:{month:02d}:invalid_record")
            continue
        manifest_path = contained_path(root, record["manifest_path"])
        try:
            manifest = _verified_milb_source(root, manifest_path, record["manifest_sha256"])
            scope = manifest.get("request_scope", {})
            if (scope.get("seasons") != [season] or scope.get("start_date") != expected_start
                    or scope.get("end_date") != expected_end or scope.get("cutoff") != f"{season}-12-31"):
                raise ValueError("monthly MiLB source scope differs")
            windows = manifest.get("schedule_windows", ())
            if not any(row.get("start_date") == expected_start and row.get("end_date") == expected_end
                       for row in windows):
                raise ValueError("monthly MiLB schedule window is unproved")
            if (manifest.get("incomplete_count", 0) or manifest.get("mismatch_count", 0)
                    or manifest.get("quarantine_count", 0)):
                raise ValueError("monthly MiLB source has unclassified gaps")
            pending = _typed_monthly_pending(root, manifest)
            if record.get("lifecycle_pending", []) != pending:
                raise ValueError("monthly acquisition record pending inventory differs")
            if pending:
                if (record.get("outcome") != "acquired_pending_lifecycle"
                        or record.get("source_complete") is not False
                        or manifest.get("completeness_status") != "incomplete"):
                    raise ValueError("monthly lifecycle pending state is mislabeled")
            elif (record.get("outcome") != "acquired" or record.get("source_complete") is not True
                  or manifest.get("completeness_status") != "complete"):
                raise ValueError("complete monthly MiLB state is mislabeled")
        except (OSError, KeyError, ValueError, json.JSONDecodeError) as exc:
            if publish:
                raise ValueError(f"monthly MiLB evidence is invalid for month {month:02d}: {exc}") from exc
            gaps.append(f"month:{month:02d}:invalid_evidence")
            continue
        monthly_ids.append(record["snapshot_id"])
        monthly_hashes.append(record["manifest_sha256"])
        month_bindings.append({"month": month, "record_path": str(record_path.relative_to(root)),
                               "record_sha256": hashlib.sha256(record_payload).hexdigest(),
                               "outcome": record["outcome"], "source_complete": record["source_complete"],
                               "lifecycle_pending_count": len(pending)})
        source_bindings.append({"month": month, "manifest_path": str(manifest_path.relative_to(root)),
                                "manifest_sha256": record["manifest_sha256"],
                                "lifecycle_pending": pending})
        for row in pending:
            pending_inventory.append({"month": month, **row})
        for lineage in manifest.get("source_lineages", ()):
            if lineage.get("kind") == "schedule":
                monthly_schedule_lineages[lineage["metadata_path"]] = lineage
    result: dict[str, Any] = {"schema_version": "2.0.0", "lane": "milb", "season": season,
        "provenance": "real", "state": "incomplete" if gaps else "pending_annual_replay",
        "assembly_method": "milb_full_season_replay_v1", "observed_months": [row["month"] for row in month_bindings],
        "gaps": gaps, "monthly_snapshot_ids": monthly_ids, "monthly_manifest_sha256s": monthly_hashes,
        "monthly_acquisition_records": month_bindings, "monthly_source_manifests": source_bindings}
    if (not gaps and (len(monthly_ids) != 12 or len(set(monthly_ids)) != 12
                      or len(monthly_hashes) != 12 or len(set(monthly_hashes)) != 12)):
        result["state"] = "incomplete"
        result["gaps"] = ["monthly_sources_are_not_12_distinct_immutable_snapshots"]
        gaps = result["gaps"]
    if gaps or not publish:
        return result
    annual_record_path = require_same_root(root, annual_record or record_dir / f"{season}-annual.record.json")
    annual_payload = annual_record_path.read_bytes()
    annual = json.loads(annual_payload)
    if (annual.get("exit_code") != 0 or annual.get("outcome") != "acquired"
            or annual.get("source_complete") is not True
            or "--offline" not in annual.get("command", ())):
        raise ValueError("full-season MiLB acquisition record is incomplete")
    full_path = contained_path(root, annual["manifest_path"])
    full = _verified_milb_source(root, full_path, annual["manifest_sha256"])
    scope = full.get("request_scope", {})
    expected_windows = {(f"{season}-{month:02d}-01",
                         f"{season}-{month:02d}-{monthrange(season, month)[1]:02d}")
                        for month in range(1, 13)}
    actual_windows = {(row.get("start_date"), row.get("end_date")) for row in full.get("schedule_windows", ())}
    if (scope.get("seasons") != [season] or scope.get("cutoff") != f"{season}-12-31"
            or scope.get("start_date") is not None or scope.get("end_date") is not None
            or not expected_windows <= actual_windows):
        raise ValueError("full-season MiLB replay does not cover all 12 source windows")
    if (full.get("completeness_status") != "complete" or full.get("lifecycle_pending_count", 0)
            or full.get("lifecycle_pending", []) or full.get("incomplete_count", 0)
            or full.get("mismatch_count", 0) or full.get("quarantine_count", 0)):
        raise ValueError("full-season MiLB replay retains unresolved source gaps")
    annual_schedule = {row.get("metadata_path"): row for row in full.get("source_lineages", ())
                       if row.get("kind") == "schedule"}
    for metadata, lineage in monthly_schedule_lineages.items():
        if annual_schedule.get(metadata) != lineage:
            raise ValueError("full-season replay is not bound to every monthly schedule source")
    if len({(row["month"], row["game_pk"]) for row in pending_inventory}) != len(pending_inventory):
        raise ValueError("monthly lifecycle pending inventory repeats a game within one source window")
    affiliations, identity_binding = _verified_identity(root, identity_manifest, season)
    mapping_path = identity_mapping.resolve(strict=True)
    mapping_digest = hashlib.sha256(mapping_path.read_bytes()).hexdigest()
    mappings = [row for row in scope.get("identity_inputs", ())
                if row.get("kind") == "historical_level_mapping"]
    if (len(mappings) != 1 or Path(str(mappings[0].get("path", ""))).resolve() != mapping_path
            or mappings[0].get("sha256") != mapping_digest):
        raise ValueError("full-season replay lacks its exact historical level mapping")
    games, counts, levels = _milb_full_season_coverage(root, full, season=season,
                                                       affiliations=affiliations)
    annual_games = {int(row["source_game_id"]): str(row["game_id"]) for row in games}
    pending_resolution = []
    for pending in sorted(pending_inventory, key=lambda row: (row["game_pk"], row["month"])):
        if pending["game_pk"] not in annual_games:
            raise ValueError("monthly lifecycle pending game is unresolved by the full-season replay")
        pending_resolution.append({**pending, "resolution": {"state": "annual_final",
                                   "game_id": annual_games[pending["game_pk"]]}})
    artifacts = [dict(row) for row in full.get("artifacts", ())]
    code_paths = (Path("scripts/acquire_milb_training_history.py"),
                  Path("src/baseball_forecast/annual_rollup.py"), Path("src/milb_engine/ingest.py"),
                  Path("src/milb_engine/statsapi_milb.py"))
    repository = Path(__file__).resolve().parents[2]
    mapping_display = (str(mapping_path.relative_to(repository))
                       if mapping_path.is_relative_to(repository) else str(mapping_path))
    result.update({"state": "observed", "full_season_snapshot": {
                       "snapshot_id": annual["snapshot_id"], "manifest_path": str(full_path.relative_to(root)),
                       "manifest_sha256": annual["manifest_sha256"], "acquisition_record_path": str(annual_record_path.relative_to(root)),
                       "acquisition_record_sha256": hashlib.sha256(annual_payload).hexdigest()},
                   "identity_manifests": [identity_binding],
                   "identity_mapping": {"path": mapping_display, "sha256": mapping_digest},
                   "producing_code": [{"path": str(path), "sha256": hashlib.sha256((repository / path).read_bytes()).hexdigest()}
                                      for path in code_paths],
                   "pending_resolution": pending_resolution, "observed_levels": sorted(levels),
                   "regular_season_game_count": counts["regular_season_game_count"],
                   "regular_season_team_count": counts["regular_season_team_count"],
                   "organization_count": counts["organization_count"], "artifacts": artifacts})
    target = contained_path(root, Path("training/annual/milb") / str(season) / "manifest.json")
    payload = (json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n").encode()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and target.read_bytes() != payload:
        raise FileExistsError("MiLB annual replay wrapper differs")
    target.write_bytes(payload)
    result["manifest_sha256"] = hashlib.sha256(payload).hexdigest()
    return result
