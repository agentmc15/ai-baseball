"""Prepare or replay a strictly bounded three-game MiLB completion-feed probe.

The default is deliberately inert: it authenticates the three pinned canonical
snapshots and prints the proposed feed requests.  ``--run`` is the only mode
that may call the network.  ``--offline`` instead requires three explicit raw
sidecars and replays them through ``PolicyTransport`` without a network call.
Neither outcome establishes historical public availability or a training-ready
dataset.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping

import pyarrow.parquet as pq

REPO = Path(__file__).resolve().parents[1]
DEFAULT_ROOT = REPO / "var/mlb-platform"
SOURCE_INDEX_SCHEMA = "milb_feature_chronology_sources_v1"
RECEIPT_SCHEMA = "milb_completion_probe_receipt_v1"
FEED_ENDPOINT = "game_feed_boxscore"
SOURCE_ID = "mlb_statsapi"
SELECTIONS = (
    ("milb-2010-2010-9a8b0bc1c36e292e", 2010, 15, None),
    ("milb-2019-2019-e4e385911ca7f2ba", 2019, 15, None),
    ("milb-2025-2025-4e934fbfbaba9e63", 2025, 11, 780034),
)
MANIFEST_PINS = {
    "milb-2010-2010-9a8b0bc1c36e292e": "01db3a4f7928396b4752dc42f3364766be546a21b486f69b1c822c73ac588f14",
    "milb-2019-2019-e4e385911ca7f2ba": "98f2e98de1d5c0d4cdb18dc93893484e2670b834c6322823313b83b50ab559eb",
    "milb-2025-2025-4e934fbfbaba9e63": "235a866a2803764caa56aec72ac820cb9b5d96265fdf1089ab84f62e98b2547f",
}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_bytes(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()


def write_immutable(path: Path, data: bytes) -> None:
    """Write content once, rejecting a same-name different-content collision."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError(f"immutable collision: {path}")
        return
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            if path.read_bytes() != data:
                raise ValueError(f"immutable collision: {path}")
    finally:
        Path(temporary).unlink(missing_ok=True)


def _inside(root: Path, path: Path) -> Path:
    resolved = path.resolve(strict=True)
    try:
        resolved.relative_to(root.resolve(strict=True))
    except ValueError as exc:
        raise ValueError("canonical binding escapes platform root") from exc
    return resolved


def _artifact_map(store: Any, metadata_path: str) -> dict[str, Any]:
    artifact = store.load(metadata_path)
    return asdict(artifact)


def _manifest_artifact(root: Path, manifest: Mapping[str, Any], table: str) -> Mapping[str, Any]:
    matching = [item for item in manifest.get("artifacts", ()) if item.get("table") == table]
    if len(matching) != 1:
        raise ValueError(f"canonical manifest must bind exactly one {table} artifact")
    artifact = matching[0]
    path = _inside(root, root / str(artifact.get("path", "")))
    if digest(path.read_bytes()) != artifact.get("sha256"):
        raise ValueError("canonical artifact hash differs")
    return artifact


def _schedule_sport(root: Path, manifest: Mapping[str, Any], game_pk: int, store: Any) -> int:
    matches: list[int] = []
    for lineage in manifest.get("source_lineages", ()):
        scope = lineage.get("request_scope", {})
        if lineage.get("kind") != "schedule" or scope.get("kind") != "schedule":
            continue
        artifact = store.load(str(lineage.get("metadata_path", "")))
        if artifact.payload_sha256 != lineage.get("payload_sha256"):
            raise ValueError("canonical schedule raw binding differs")
        try:
            payload = json.loads(store.read(artifact))
            rows = [game for day in payload["dates"] for game in day["games"]]
        except (KeyError, TypeError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("canonical schedule response is malformed") from exc
        if any(str(row.get("gamePk")) == str(game_pk) for row in rows):
            sport = scope.get("sport_id")
            if type(sport) is not int:
                raise ValueError("canonical schedule lacks an integer sport binding")
            matches.append(sport)
    if len(matches) != 1:
        raise ValueError("canonical game is missing or ambiguously bound to a schedule sport")
    return matches[0]


def authenticated_selections(root: Path) -> tuple[dict[str, Any], ...]:
    """Authenticate pinned snapshots and deterministically select exactly three games."""
    sys.path.insert(0, str(REPO / "src"))
    from baseball_core.storage import ImmutableRawStore

    root = root.resolve(strict=True)
    store = ImmutableRawStore(root)
    selected: list[dict[str, Any]] = []
    for snapshot_id, season, sport_id, pinned_pk in SELECTIONS:
        snapshot = _inside(root, root / "milb/snapshots" / snapshot_id)
        manifest_path = _inside(root, snapshot / "manifest.json")
        manifest_bytes = manifest_path.read_bytes()
        if digest(manifest_bytes) != MANIFEST_PINS[snapshot_id]:
            raise ValueError("canonical manifest differs from its independent pin")
        try:
            manifest = json.loads(manifest_bytes)
        except json.JSONDecodeError as exc:
            raise ValueError("canonical manifest is malformed") from exc
        scope = manifest.get("request_scope", {})
        if (manifest.get("snapshot_id") != snapshot_id or scope.get("seasons") != [season]
                or scope.get("sport_ids") is None or sport_id not in scope["sport_ids"]):
            raise ValueError("canonical manifest season or sport scope differs")
        game_artifact = _manifest_artifact(root, manifest, "game")
        rows = pq.read_table(root / game_artifact["path"]).to_pylist()
        candidates = [row for row in rows if row.get("season") == season]
        if pinned_pk is None:
            identifiers = [int(str(row.get("source_game_id"))) for row in candidates
                           if str(row.get("source_game_id", "")).isdigit()]
            if not identifiers:
                raise ValueError("canonical game artifact lacks a real game identifier")
            game_pk = min(identifiers)
        else:
            game_pk = pinned_pk
        matches = [row for row in candidates if str(row.get("source_game_id")) == str(game_pk)]
        if len(matches) != 1:
            raise ValueError("canonical game is missing or duplicated")
        row = matches[0]
        if row.get("source_id") != SOURCE_ID:
            raise ValueError("canonical game source differs")
        raw = _artifact_map(store, str(row.get("raw_artifact", "")))
        expected_boxscore = f"https://statsapi.mlb.com/api/v1/game/{game_pk}/boxscore"
        if raw["source_id"] != SOURCE_ID or raw["request_url"] != expected_boxscore:
            raise ValueError("canonical game raw source binding differs")
        actual_sport = _schedule_sport(root, manifest, game_pk, store)
        if actual_sport != sport_id:
            raise ValueError("canonical game sport differs")
        feed_url = f"https://statsapi.mlb.com/api/v1.1/game/{game_pk}/feed/live"
        selected.append({
            "game_pk": game_pk, "season": season, "sport_id": sport_id,
            "snapshot_id": snapshot_id,
            "canonical_manifest": {"path": str(manifest_path.relative_to(root)),
                                   "sha256": digest(manifest_bytes)},
            "canonical_game_artifact": dict(game_artifact),
            "canonical_raw": raw,
            "feed_url": feed_url,
            "_snapshot_path": snapshot,
            "_canonical_game": row,
        })
    if len(selected) != 3 or len({row["game_pk"] for row in selected}) != 3:
        raise ValueError("probe must select exactly three distinct games")
    return tuple(selected)


def _parse_feed(payload: bytes, selection: Mapping[str, Any]) -> Mapping[str, Any]:
    try:
        body = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("completion feed response is malformed") from exc
    if not isinstance(body, Mapping):
        raise ValueError("completion feed response is malformed")
    if str(body.get("gamePk")) != str(selection["game_pk"]):
        raise ValueError("completion feed game differs")
    game_data = body.get("gameData")
    if not isinstance(game_data, Mapping):
        raise ValueError("completion feed response is malformed")
    game = game_data.get("game")
    if not isinstance(game, Mapping):
        raise ValueError("completion feed response is malformed")
    if str(game.get("season")) != str(selection["season"]):
        raise ValueError("completion feed season differs")
    # Historical live feeds do not consistently expose ``game.sportId``.  The
    # dated away and home team records are the authoritative in-response scope
    # evidence for the archived 2010 response, so require both to agree rather
    # than accepting one uncorroborated team or an invented game-level field.
    teams = game_data.get("teams")
    if not isinstance(teams, Mapping):
        raise ValueError("completion feed lacks dated team identity")
    for side in ("away", "home"):
        team = teams.get(side)
        if not isinstance(team, Mapping):
            raise ValueError("completion feed lacks dated team identity")
        if str(team.get("season")) != str(selection["season"]):
            raise ValueError("completion feed team season differs")
        sport = team.get("sport")
        if not isinstance(sport, Mapping) or sport.get("id") != selection["sport_id"]:
            raise ValueError("completion feed sport differs")
    return body


def _completion_gap(feed: Mapping[str, Any]) -> str | None:
    """Return a preserved-gap reason before strict consumer reconciliation."""
    sys.path.insert(0, str(REPO / "src"))
    from baseball_forecast.chronology import _terminal_detail

    game_data = feed.get("gameData", {})
    if not isinstance(game_data, Mapping):
        raise ValueError("completion feed response is malformed")
    status = game_data.get("status")
    if status is not None and not isinstance(status, Mapping):
        raise ValueError("completion feed response is malformed")
    if not _terminal_detail(game_data):
        return "not_terminal_final"
    live_data = feed.get("liveData")
    if live_data is not None and not isinstance(live_data, Mapping):
        raise ValueError("completion feed response is malformed")
    plays_value = live_data.get("plays") if isinstance(live_data, Mapping) else None
    if plays_value is not None and not isinstance(plays_value, Mapping):
        raise ValueError("completion feed response is malformed")
    plays = plays_value.get("allPlays") if isinstance(plays_value, Mapping) else None
    if plays is None:
        return "missing_completed_play_history"
    if not isinstance(plays, list):
        raise ValueError("completion feed response is malformed")
    if not plays:
        return "missing_completed_play_history"
    about = [row.get("about") if isinstance(row, Mapping) else None for row in plays]
    if any(not isinstance(row, Mapping) for row in about):
        return "incomplete_or_untimed_play_history"
    indexes = [row.get("atBatIndex") for row in about]
    if (indexes != list(range(len(plays)))
            or any(not isinstance(row, Mapping) or row.get("isComplete") is not True
                   or row.get("endTime") is None for row in about)):
        return "incomplete_or_untimed_play_history"
    current_play = plays_value.get("currentPlay") if isinstance(plays_value, Mapping) else None
    current = current_play.get("about", {}) if isinstance(current_play, Mapping) else {}
    if (not isinstance(current, Mapping) or current.get("atBatIndex") != indexes[-1]
            or current.get("isComplete") is not True or current.get("endTime") is None):
        return "current_terminal_play_conflicts"
    return None


def _receipt_selection(selection: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in selection.items() if not key.startswith("_")}


def _request_record(selection: Mapping[str, Any], ordinal: int) -> dict[str, Any]:
    return {
        "ordinal": ordinal,
        "source_id": SOURCE_ID,
        "endpoint_id": FEED_ENDPOINT,
        "url": selection["feed_url"],
    }


def _error_record(error: Exception) -> dict[str, Any]:
    """Describe a transport failure, including a status found in its cause chain."""
    record: dict[str, Any] = {"type": type(error).__name__, "message": str(error)}
    current: BaseException | None = error
    visited: set[int] = set()
    while current is not None and id(current) not in visited:
        visited.add(id(current))
        status = getattr(current, "status_code", None)
        if type(status) is int:
            record["status_code"] = status
            break
        current = current.__cause__ or current.__context__
    return record


def _transport_gap(selection: Mapping[str, Any], ordinal: int, error: Exception) -> dict[str, Any]:
    return {
        "artifact": None,
        "game_pk": selection["game_pk"],
        "reason": "transport_failure",
        "request": _request_record(selection, ordinal),
        "authenticated_selection": _receipt_selection(selection),
        "transport_error": _error_record(error),
        "evidence_basis": "observed_network_attempt",
        "availability_at_replay": None,
    }


def _load_archived_failures(
    root: Path,
    receipt_name: str | None,
    selections: tuple[Mapping[str, Any], ...],
) -> tuple[dict[int, dict[str, Any]], dict[str, str] | None]:
    """Authenticate transport gaps from a prior run without restating availability."""
    if receipt_name is None:
        return {}, None
    receipt_path = _inside(root, root / receipt_name)
    receipt_data = receipt_path.read_bytes()
    receipt_sha = digest(receipt_data)
    if receipt_path.stem != receipt_sha:
        raise ValueError("archived failure receipt is not immutable content-addressed evidence")
    try:
        receipt = json.loads(receipt_data)
    except json.JSONDecodeError as exc:
        raise ValueError("archived failure receipt is malformed") from exc
    if (not isinstance(receipt, Mapping) or receipt.get("schema_version") != RECEIPT_SCHEMA
            or receipt.get("mode") != "network_acquisition"
            or receipt.get("request_cap") != 3 or receipt.get("training_ready") is not False
            or receipt.get("canonical_selections") != [
                _receipt_selection(selection) for selection in selections
            ]):
        raise ValueError("archived failure receipt does not bind this probe plan")
    source_index = receipt.get("source_index")
    if not isinstance(source_index, Mapping):
        raise ValueError("archived failure receipt lacks a source index binding")
    index_path = _inside(root, root / str(source_index.get("path", "")))
    if digest(index_path.read_bytes()) != source_index.get("sha256"):
        raise ValueError("archived failure receipt source index binding differs")
    by_game = {selection["game_pk"]: (ordinal, selection)
               for ordinal, selection in enumerate(selections, start=1)}
    failures: dict[int, dict[str, Any]] = {}
    gaps = receipt.get("gaps")
    if not isinstance(gaps, list):
        raise ValueError("archived failure receipt gaps are malformed")
    for gap in gaps:
        if not isinstance(gap, Mapping) or gap.get("reason") != "transport_failure":
            continue
        game_pk = gap.get("game_pk")
        if type(game_pk) is not int or game_pk not in by_game or game_pk in failures:
            raise ValueError("archived failure receipt has an invalid game binding")
        ordinal, selection = by_game[game_pk]
        error = gap.get("transport_error")
        if (gap.get("artifact") is not None
                or gap.get("request") != _request_record(selection, ordinal)
                or gap.get("authenticated_selection") != _receipt_selection(selection)
                or gap.get("evidence_basis") != "observed_network_attempt"
                or gap.get("availability_at_replay") is not None
                or not isinstance(error, Mapping)
                or not isinstance(error.get("type"), str)
                or not isinstance(error.get("message"), str)
                or ("status_code" in error and type(error["status_code"]) is not int)):
            raise ValueError("archived failure receipt transport gap differs")
        failures[game_pk] = {
            **dict(gap),
            "evidence_basis": "archived_failed_attempt",
            "availability_at_replay": "not_observed",
            "origin_receipt": {
                "path": str(receipt_path.relative_to(root)),
                "sha256": receipt_sha,
            },
        }
    if not failures:
        raise ValueError("archived failure receipt contains no transport failures")
    return failures, {"path": str(receipt_path.relative_to(root)), "sha256": receipt_sha}


def _archive(root: Path) -> dict[str, dict[str, str]]:
    paths = {
        "source_policy": REPO / "config/sources.yaml",
        "acquisition_code": Path(__file__),
        "transport_code": REPO / "src/baseball_core/transport.py",
        "storage_code": REPO / "src/baseball_core/storage.py",
    }
    archived: dict[str, dict[str, str]] = {}
    for label, source in paths.items():
        data = source.read_bytes()
        sha = digest(data)
        suffix = source.suffix or ".bin"
        target = root / "training/chronology/source-code" / f"{sha}{suffix}"
        write_immutable(target, data)
        archived[label] = {"path": str(target.relative_to(root)), "sha256": sha}
    return archived


def execute(
    root: Path,
    *,
    run: bool,
    offline: bool,
    cache_metadata: tuple[str, ...],
    failure_receipt: str | None = None,
) -> dict[str, Any]:
    if run == offline:
        raise ValueError("choose exactly one of --run or --offline")
    if failure_receipt is not None and not offline:
        raise ValueError("--failure-receipt requires --offline")
    selections = authenticated_selections(root)
    if len(selections) != 3:
        raise ValueError("probe request cap requires exactly three authenticated selections")
    sys.path.insert(0, str(REPO / "src"))
    from baseball_core.storage import ImmutableRawStore, WriterLock
    from baseball_core.transport import (
        EndpointNotAdmittedError, OfflineError, PolicyTransport, SourcePolicies, TransportError,
    )

    policy = REPO / "config/sources.yaml"
    root = root.resolve(strict=True)
    archived_failures, failure_binding = _load_archived_failures(
        root, failure_receipt, selections) if offline else ({}, None)
    required_cache = 3 - len(archived_failures)
    if offline and len(cache_metadata) != required_cache:
        raise ValueError(
            "--offline requires exactly three authenticated evidence bindings; "
            f"expected {required_cache} --cache-metadata bindings after archived failures"
        )
    with WriterLock(root, "t18_acquisition"), WriterLock(root, "mlb_ingest"):
        archived = _archive(root)
        transport = PolicyTransport(SourcePolicies.from_file(policy), ImmutableRawStore(root), offline=offline)
        sources, gaps = [], []
        cache_index = 0
        for ordinal, selection in enumerate(selections, start=1):
            archived_gap = archived_failures.get(selection["game_pk"])
            if archived_gap is not None:
                gaps.append(archived_gap)
                continue
            try:
                result = transport.fetch(
                    SOURCE_ID,
                    FEED_ENDPOINT,
                    selection["feed_url"],
                    cache_metadata=cache_metadata[cache_index] if offline else None,
                )
            except (EndpointNotAdmittedError, OfflineError):
                raise
            except TransportError as exc:
                if offline:
                    raise
                gaps.append(_transport_gap(selection, ordinal, exc))
                continue
            if offline:
                cache_index += 1
            feed = _parse_feed(result.payload, selection)
            gap = _completion_gap(feed)
            artifact = asdict(result.artifact)
            if gap is not None:
                gaps.append({"artifact": artifact, "game_pk": selection["game_pk"], "reason": gap})
                continue
            from baseball_forecast.chronology import _reconcile_feed
            _reconcile_feed(selection["_snapshot_path"], selection["_canonical_game"],
                            feed, result.artifact)
            sources.append({"artifact": artifact, "request_scope": {
                "game_pk": selection["game_pk"], "kind": "live_feed_chronology",
                "season": selection["season"],
            }})
        index = {
            "schema_version": SOURCE_INDEX_SCHEMA,
            "provenance": "real",
            "source_vintage": "retrospective_archived_retrieval",
            "training_ready": False,
            "source_policy": archived["source_policy"],
            "acquisition_code": archived["acquisition_code"],
            "sources": sources,
        }
        index_data = canonical_bytes(index)
        index_sha = digest(index_data)
        index_path = root / "training/chronology/sources" / f"{index_sha}.json"
        write_immutable(index_path, index_data)
        receipt = {
            "schema_version": RECEIPT_SCHEMA,
            "source_index": {"path": str(index_path.relative_to(root)), "sha256": index_sha},
            "mode": "offline_cache_replay" if offline else "network_acquisition",
            "request_cap": 3,
            "training_ready": False,
            "canonical_selections": [_receipt_selection(selection) for selection in selections],
            "implementation_bindings": archived,
            "archived_failure_receipt": failure_binding,
            "gaps": gaps,
        }
        receipt_data = canonical_bytes(receipt)
        receipt_sha = digest(receipt_data)
        receipt_path = root / "training/chronology/receipts" / f"{receipt_sha}.json"
        write_immutable(receipt_path, receipt_data)
    return {"source_index": {"path": str(index_path.relative_to(root)), "sha256": index_sha},
            "receipt": {"path": str(receipt_path.relative_to(root)), "sha256": receipt_sha},
            "training_ready": False}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--run", action="store_true", help="perform at most three admitted feed requests")
    parser.add_argument("--offline", action="store_true", help="replay three explicit immutable cached feeds")
    parser.add_argument("--cache-metadata", action="append", default=[],
                        help="raw metadata sidecar, once per deterministic selection (offline only)")
    parser.add_argument(
        "--failure-receipt",
        help="content-addressed prior network receipt whose transport gaps are replayed offline",
    )
    args = parser.parse_args()
    if args.run and args.offline:
        parser.error("--run and --offline are mutually exclusive")
    if not args.run and not args.offline:
        if args.cache_metadata or args.failure_receipt:
            parser.error("--cache-metadata and --failure-receipt require --offline")
        print(json.dumps({"dry_run": True, "network": False, "writes": False,
                          "request_cap": 3, "training_ready": False,
                          "selections": [_receipt_selection(selection) for selection in
                                         authenticated_selections(args.root)]}, sort_keys=True), flush=True)
        return
    print(json.dumps(execute(args.root, run=args.run, offline=args.offline,
                             cache_metadata=tuple(args.cache_metadata),
                             failure_receipt=args.failure_receipt), sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
