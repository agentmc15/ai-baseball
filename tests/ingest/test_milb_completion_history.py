"""Portable adversarial coverage for restartable MiLB completion collection."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import inspect
import json
from pathlib import Path
import runpy
import sys
from typing import Any, Callable, Mapping

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from baseball_core.identity import stable_internal_id
from baseball_core.storage import ImmutableRawStore, LockUnavailableError, WriterLock
from baseball_core.transport import HttpResponse, PolicyTransport
from baseball_forecast.chronology import resolve_milb_feature_chronology
from milb_engine.statsapi_milb import normalize_game


REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts/acquire_milb_completion_history.py"


@pytest.fixture()
def module() -> dict[str, Any]:
    return runpy.run_path(str(SCRIPT))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical(value: object) -> bytes:
    return (
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    ).encode()


def _pretty(value: object) -> bytes:
    return (
        json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False)
        + "\n"
    ).encode()


@dataclass(frozen=True)
class PortableSnapshot:
    root: Path
    snapshot_dir: Path
    manifest_path: Path
    manifest_sha256: str
    feeds: Mapping[int, bytes]

    @property
    def manifest_relative(self) -> str:
        return str(self.manifest_path.relative_to(self.root))

    def caches(self, game_pks: tuple[int, ...] = (101, 102, 105)) -> dict[int, str]:
        store = ImmutableRawStore(self.root)
        result: dict[int, str] = {}
        for game_pk in game_pks:
            artifact = store.put(
                source_id="mlb_statsapi",
                payload=self.feeds[game_pk],
                retrieved_at=datetime(2026, 9, 7, 12, game_pk % 60, tzinfo=timezone.utc),
                source_revision=f"portable-feed-{game_pk}",
                request_url=f"https://statsapi.mlb.com/api/v1.1/game/{game_pk}/feed/live",
                content_type="application/json",
            )
            result[game_pk] = artifact.metadata_path
        return result


def _team_rows() -> list[dict[str, Any]]:
    return [
        {
            "source_id": "mlb_statsapi",
            "source_team_id": str(source_id),
            "team_id": stable_internal_id("team", "mlb_statsapi", source_id),
            "season": 2025,
            "sport_id": 13,
            "team_name": f"Portable {source_id}",
            "source_classification": "High-A",
            "canonical_level": "High-A",
            "classification_era": "post_2021_reorganization",
            "league_id": None,
            "league_name": "Portable League",
            "organization_id": f"org:{source_id}",
            "affiliation_basis": "portable_fixture",
            "venue_id": None,
        }
        for source_id in (10, 20)
    ]


def _schedule(
    template: Mapping[str, Any],
    game_pk: int,
    *,
    game_type: str = "R",
    no_play: bool = False,
) -> dict[str, Any]:
    value = deepcopy(template)
    day = 10 + (game_pk - 101)
    value.update(
        gamePk=game_pk,
        season="2025",
        officialDate=f"2025-07-{day:02d}",
        gameDate=f"2025-07-{day:02d}T18:00:00Z",
        gameType=game_type,
        sport={"id": 13},
    )
    if no_play:
        value["status"] = {
            "abstractGameState": "Preview",
            "detailedState": "Postponed",
        }
    return value


def _feed(
    schedule: Mapping[str, Any],
    boxscore: Mapping[str, Any],
) -> bytes:
    day = str(schedule["officialDate"])
    first = {
        "atBatIndex": 0,
        "isComplete": True,
        "endTime": f"{day}T20:00:00Z",
    }
    terminal = {
        "atBatIndex": 1,
        "isComplete": True,
        "endTime": f"{day}T21:00:00Z",
    }
    return json.dumps(
        {
            "gamePk": schedule["gamePk"],
            "gameData": {
                # Archived historical feeds do not consistently have sportId
                # here.  Dated team records below carry the source sport scope.
                "game": {"season": "2025", "type": schedule["gameType"]},
                "datetime": {"officialDate": schedule["officialDate"]},
                "status": schedule["status"],
                "teams": {
                    "away": {"id": 10, "season": 2025, "sport": {"id": 13}},
                    "home": {"id": 20, "season": 2025, "sport": {"id": 13}},
                },
            },
            "liveData": {
                "boxscore": boxscore,
                "plays": {
                    "allPlays": [{"about": first}, {"about": terminal}],
                    "currentPlay": {"about": terminal},
                },
            },
        },
        sort_keys=True,
    ).encode()


def _artifact_ref(path: Path, root: Path, *, table: str | None, row_count: int) -> dict[str, Any]:
    value = {
        "path": str(path.relative_to(root)),
        "sha256": _sha(path),
        "row_count": row_count,
    }
    if table is not None:
        value["table"] = table
    return value


@pytest.fixture()
def portable_snapshot_factory(tmp_path: Path) -> Callable[..., PortableSnapshot]:
    counter = 0

    def create(
        *,
        declared_game_rows: int | None = None,
        lineage_sport: int = 13,
        artifact_path_attack: str | None = None,
        no_play_attack: str | None = None,
    ) -> PortableSnapshot:
        nonlocal counter
        counter += 1
        root = tmp_path / f"platform-{counter}"
        snapshot_id = f"portable-current-{counter}"
        snapshot_dir = root / "milb/snapshots" / snapshot_id
        snapshot_dir.mkdir(parents=True)
        source = json.loads(
            (REPO / "tests/fixtures/milb/source_shaped_game.json").read_text(
                encoding="utf-8"
            )
        )
        boxscore = source["boxscore"]
        team_rows = _team_rows()
        team_index = {row["source_team_id"]: row for row in team_rows}
        specifications = (
            (101, "R", False, False),
            (102, "F", False, False),
            (103, "R", True, False),
            (104, "R", False, True),
            (105, "R", False, False),
        )
        schedules: list[dict[str, Any]] = []
        records = {
            "team": team_rows,
            "game": [],
            "team_game": [],
            "player_game_batting": [],
            "player_game_pitching": [],
        }
        feeds: dict[int, bytes] = {}
        store = ImmutableRawStore(root)
        lineages: list[dict[str, Any]] = []
        for game_pk, game_type, no_play, unsupported in specifications:
            schedule = _schedule(
                source["schedule"], game_pk, game_type=game_type, no_play=no_play
            )
            schedules.append(schedule)
            game_box = (
                {
                    "teams": {
                        "away": {"teamStats": {}, "players": {}},
                        "home": {"teamStats": {}, "players": {}},
                    }
                }
                if no_play
                else boxscore
            )
            box_payload = json.dumps(game_box, sort_keys=True).encode()
            box_artifact = store.put(
                source_id="mlb_statsapi",
                payload=box_payload,
                retrieved_at=datetime(2026, 9, 6, 10, game_pk % 60, tzinfo=timezone.utc),
                source_revision=f"portable-box-{game_pk}",
                request_url=f"https://statsapi.mlb.com/api/v1/game/{game_pk}/boxscore",
                content_type="application/json",
            )
            box_scope = {"kind": "boxscore", "game_pk": game_pk}
            lineages.append({**asdict(box_artifact), "kind": "boxscore", "request_scope": box_scope})
            normalized = normalize_game(
                schedule,
                game_box,
                team_index=team_index,
                artifact={"metadata_path": box_artifact.metadata_path},
            )
            if unsupported:
                normalized["game"][0]["official_result_basis"] = "administrative_forfeit"
                normalized["game"][0]["official_result_reason"] = "portable unsupported result"
            for table in (
                "game",
                "team_game",
                "player_game_batting",
                "player_game_pitching",
            ):
                records[table].extend(normalized[table])
            if not no_play:
                feeds[game_pk] = _feed(schedule, game_box)

        # Establish independently pinned fixtures *before* authentication. These
        # model the archived producer defect even after its separate repair.
        no_play_row = next(row for row in records["game"] if row["source_game_id"] == "103")
        if no_play_attack in {"zero_batting", "positive_batting", "zero_pitching"}:
            table = "player_game_pitching" if no_play_attack == "zero_pitching" else "player_game_batting"
            row = deepcopy(records[table][0])
            row.update(game_id=no_play_row["game_id"], raw_artifact=no_play_row["raw_artifact"], outcome_complete=False)
            for key, value in row.items():
                if type(value) in {int, float} and key != "season":
                    row[key] = 1 if no_play_attack == "positive_batting" else 0
            records[table].append(row)
        elif no_play_attack == "team_counts":
            next(row for row in records["team_game"] if row["game_id"] == no_play_row["game_id"])["hits"] = 1
        elif no_play_attack is not None:
            key, value = {
                "complete": ("is_complete", True),
                "partial": ("is_partial", True),
                "performance": ("performance_status", "completed_on_field"),
                "result": ("official_result_basis", "administrative_forfeit"),
                "reason": ("official_result_reason", "contradictory result"),
                "terminal": ("completion_status", "terminal_final"),
            }[no_play_attack]
            no_play_row[key] = value

        schedule_scope = {
            "kind": "schedule",
            "season": 2025,
            "sport_id": lineage_sport,
            "start_date": "2025-07-10",
            "end_date": "2025-07-14",
        }
        schedule_payload = json.dumps(
            {
                "totalGames": len(schedules),
                "dates": [
                    {"date": row["officialDate"], "totalGames": 1, "games": [row]}
                    for row in schedules
                ],
            },
            sort_keys=True,
        ).encode()
        schedule_artifact = store.put(
            source_id="mlb_statsapi",
            payload=schedule_payload,
            retrieved_at=datetime(2026, 9, 6, 9, tzinfo=timezone.utc),
            source_revision="portable-schedule",
            request_url=(
                "https://statsapi.mlb.com/api/v1/schedule?"
                "sportId=13&startDate=2025-07-10&endDate=2025-07-14&"
                "gameType=R%2CF%2CD%2CL%2CW"
            ),
            content_type="application/json",
        )
        lineages.append(
            {
                **asdict(schedule_artifact),
                "kind": "schedule",
                "request_scope": schedule_scope,
            }
        )
        lineages.sort(key=lambda row: row["metadata_path"])

        artifacts: list[dict[str, Any]] = []
        for table, rows in records.items():
            path = snapshot_dir / f"{table}.parquet"
            pq.write_table(pa.Table.from_pylist(rows), path)
            artifacts.append(
                _artifact_ref(
                    path,
                    root,
                    table=table,
                    row_count=(
                        declared_game_rows
                        if table == "game" and declared_game_rows is not None
                        else len(rows)
                    ),
                )
            )
        for filename in ("coverage.json", "quarantine.json", "incomplete.json"):
            path = snapshot_dir / filename
            path.write_text("[]", encoding="utf-8")
            artifacts.append(_artifact_ref(path, root, table=None, row_count=0))
        if artifact_path_attack is not None:
            artifacts[0]["path"] = artifact_path_attack

        scope = {
            "seasons": [2025],
            "cutoff": "2025-12-31",
            "sport_ids": [13],
            "team_ids": None,
            "start_date": "2025-07-10",
            "end_date": "2025-07-14",
            "game_pks": None,
            "include_rosters": False,
            "identity_inputs": [],
            "outcome_cutoff": "2025-12-31",
            "schedule_selection_basis": "source_schedule_bucket",
            "lifecycle_resolution_basis": "strict_linked_source_lifecycle",
        }
        counts = {table: len(rows) for table, rows in records.items()}
        if declared_game_rows is not None:
            counts["game"] = declared_game_rows
        manifest = {
            "schema_version": "1.0.0",
            "snapshot_id": snapshot_id,
            "provenance": "real",
            "source_vintage": "retrospective_archived_retrieval",
            "source_id": "mlb_statsapi",
            "completeness_status": "complete",
            "request_scope": scope,
            "admitted_window": [2010, 2025],
            "scope_sha256": hashlib.sha256(_canonical(scope)).hexdigest(),
            "source_lineage_sha256": hashlib.sha256(_canonical(lineages)).hexdigest(),
            "source_lineages": lineages,
            "counts": counts,
            "artifacts": artifacts,
        }
        manifest_path = snapshot_dir / "manifest.json"
        manifest_path.write_bytes(_pretty(manifest))
        return PortableSnapshot(
            root=root,
            snapshot_dir=snapshot_dir,
            manifest_path=manifest_path,
            manifest_sha256=_sha(manifest_path),
            feeds=feeds,
        )

    return create


@pytest.fixture()
def portable_snapshot(
    portable_snapshot_factory: Callable[..., PortableSnapshot],
) -> PortableSnapshot:
    return portable_snapshot_factory()


def _plan(module: Mapping[str, Any], fixture: PortableSnapshot, *, limit: int = 2, **kwargs: Any):
    return module["build_plan"](
        fixture.root,
        snapshot_manifest=fixture.manifest_relative,
        snapshot_sha256=fixture.manifest_sha256,
        limit=limit,
        **kwargs,
    )


def _execute(
    module: Mapping[str, Any],
    fixture: PortableSnapshot,
    *,
    limit: int,
    run: bool = False,
    offline: bool = True,
    cache_metadata: Mapping[int, str] | tuple[str, ...] = (),
    **kwargs: Any,
):
    return module["execute"](
        fixture.root,
        snapshot_manifest=fixture.manifest_relative,
        snapshot_sha256=fixture.manifest_sha256,
        limit=limit,
        run=run,
        offline=offline,
        cache_metadata=cache_metadata,
        **kwargs,
    )


def _receipt(fixture: PortableSnapshot, result: Mapping[str, Any]) -> dict[str, Any]:
    return json.loads((fixture.root / result["receipt"]["path"]).read_text(encoding="utf-8"))


def _validation_attack(value: Mapping[str, Any], attack: str) -> dict[str, Any]:
    attacked = deepcopy(dict(value))
    if attack == "empty":
        return {}
    if attack == "missing_field":
        attacked.pop("terminal_play_end_at")
    elif attack == "extra_field":
        attacked["unsupported"] = "forged"
    elif attack == "consumer":
        attacked["production_consumer"] = "forged_consumer"
    elif attack == "digest":
        attacked["chronology_result_sha256"] = "0" * 64
    elif attack == "resolution":
        attacked["resolution"] = "source_completion_date_convention"
    elif attack == "eligibility":
        attacked["eligibility_at"] = "2025-07-10T20:59:59+00:00"
    elif attack == "malformed_timestamp":
        attacked["eligibility_at"] = "not-a-timestamp"
    elif attack == "malformed_boolean":
        attacked["has_nonmonotone_play_end_times"] = 0
    elif attack == "terminal":
        attacked["terminal_play_end_at"] = "2025-07-10T21:00:01+00:00"
    elif attack == "nonmonotone":
        attacked["has_nonmonotone_play_end_times"] = not attacked[
            "has_nonmonotone_play_end_times"
        ]
    elif attack == "compatibility":
        attacked["legacy_compatibility_manifest_sha256"] = "0" * 64
    else:  # pragma: no cover - parameter list is the closed attack vocabulary
        raise AssertionError(f"unsupported validation attack: {attack}")
    return attacked


def test_default_plan_is_authenticated_deterministic_and_read_only(
    module: Mapping[str, Any], portable_snapshot: PortableSnapshot
) -> None:
    before = {
        str(path.relative_to(portable_snapshot.root)): _sha(path)
        for path in portable_snapshot.root.rglob("*")
        if path.is_file()
    }
    first = _plan(module, portable_snapshot)
    second = _plan(module, portable_snapshot)
    after = {
        str(path.relative_to(portable_snapshot.root)): _sha(path)
        for path in portable_snapshot.root.rglob("*")
        if path.is_file()
    }
    assert first == second
    assert before == after
    assert first["mode"] == "read_only_plan"
    assert first["network"] is False and first["writes"] is False
    assert first["training_ready"] is False
    assert first["counts"] == {
        "canonical_games": 5,
        "performance_games": 3,
        "already_validated": 0,
        "unresolved": 3,
        "selected": 2,
        "excluded_no_performance": 1,
        "unsupported_gaps": 1,
        "remaining": 1,
        "nonregular_performance_games": 1,
    }
    assert [row["game_pk"] for row in first["selected"]] == [101, 102]
    assert first["selected"][1]["nonregular_game"] is True
    assert first["selection_scope"]["include_nonregular_games"] is True
    assert first["excluded_no_performance"][0]["reason"] == "canonical_no_performance_game"
    assert first["gaps"][0]["reason"] == "unsupported_performance_or_result_type"


def test_requires_explicit_pin_limit_and_root_containment(
    module: Mapping[str, Any], portable_snapshot: PortableSnapshot, tmp_path: Path
) -> None:
    with pytest.raises(ValueError, match="explicit positive"):
        _plan(module, portable_snapshot, limit=0)
    with pytest.raises(ValueError, match="independently supplied pin"):
        module["build_plan"](
            portable_snapshot.root,
            snapshot_manifest=portable_snapshot.manifest_relative,
            snapshot_sha256="0" * 64,
            limit=1,
        )
    outside = tmp_path / "outside-manifest.json"
    outside.write_bytes(portable_snapshot.manifest_path.read_bytes())
    with pytest.raises(ValueError, match="escapes the platform root"):
        module["build_plan"](
            portable_snapshot.root,
            snapshot_manifest=outside,
            snapshot_sha256=_sha(outside),
            limit=1,
        )


def test_rejects_manifest_artifact_row_count_and_raw_scope_attacks(
    module: Mapping[str, Any],
    portable_snapshot_factory: Callable[..., PortableSnapshot],
) -> None:
    manifest_attack = portable_snapshot_factory()
    original_pin = manifest_attack.manifest_sha256
    manifest_attack.manifest_path.write_bytes(manifest_attack.manifest_path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="independently supplied pin"):
        module["authenticate_snapshot"](
            manifest_attack.root, manifest_attack.manifest_relative, original_pin
        )

    artifact_attack = portable_snapshot_factory()
    game_path = artifact_attack.snapshot_dir / "game.parquet"
    game_path.write_bytes(game_path.read_bytes() + b"tamper")
    with pytest.raises(ValueError, match="artifact hash differs"):
        module["authenticate_snapshot"](
            artifact_attack.root,
            artifact_attack.manifest_relative,
            artifact_attack.manifest_sha256,
        )

    row_count_attack = portable_snapshot_factory(declared_game_rows=999)
    with pytest.raises(ValueError, match="row count differs"):
        module["authenticate_snapshot"](
            row_count_attack.root,
            row_count_attack.manifest_relative,
            row_count_attack.manifest_sha256,
        )

    scope_attack = portable_snapshot_factory(lineage_sport=12)
    with pytest.raises(ValueError, match="wrong sport scope|URL differs"):
        module["authenticate_snapshot"](
            scope_attack.root,
            scope_attack.manifest_relative,
            scope_attack.manifest_sha256,
        )


def test_rejects_artifact_binding_outside_snapshot(
    module: Mapping[str, Any],
    portable_snapshot_factory: Callable[..., PortableSnapshot],
) -> None:
    attacked = portable_snapshot_factory(artifact_path_attack="../outside.parquet")
    with pytest.raises((FileNotFoundError, ValueError), match="artifact|No such file"):
        module["authenticate_snapshot"](
            attacked.root, attacked.manifest_relative, attacked.manifest_sha256
        )


def test_offline_collection_is_capped_immutable_and_consumed_by_production_resolver(
    module: Mapping[str, Any], portable_snapshot: PortableSnapshot
) -> None:
    caches = portable_snapshot.caches((101, 102))
    result = _execute(module, portable_snapshot, limit=2, cache_metadata=caches)
    index_path = portable_snapshot.root / result["source_index"]["path"]
    assert _sha(index_path) == result["source_index"]["sha256"]
    index = json.loads(index_path.read_text(encoding="utf-8"))
    assert set(index) == {
        "schema_version",
        "provenance",
        "source_vintage",
        "training_ready",
        "source_policy",
        "acquisition_code",
        "sources",
    }
    assert index["training_ready"] is False
    assert [row["request_scope"]["game_pk"] for row in index["sources"]] == [101, 102]
    chronology = resolve_milb_feature_chronology(
        (portable_snapshot.snapshot_dir,),
        source_indexes=((index_path, result["source_index"]["sha256"]),),
    )
    assert chronology.for_game("game:mlb_statsapi:101").resolution == "actual_completion_instant"
    assert chronology.for_game("game:mlb_statsapi:102").resolution == "actual_completion_instant"
    receipt = _receipt(portable_snapshot, result)
    assert receipt["consumer_validation"]["result_sha256"] == chronology.result_sha256
    assert receipt["request_accounting"]["request_cap"] == 2
    assert receipt["request_accounting"]["offline_cache_replays"] == 2
    assert receipt["request_accounting"]["unresolved_performance_game_count"] == 1
    assert receipt["requested_scope_fully_processed"] is False
    assert receipt["training_ready"] is False


class _Network:
    def __init__(self, responses: Mapping[int, tuple[int, bytes]]):
        self.responses = dict(responses)
        self.calls: list[str] = []

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        timeout_seconds: float,
    ) -> HttpResponse:
        del method, headers, timeout_seconds
        self.calls.append(url)
        game_pk = int(url.split("/")[-3])
        status, body = self.responses[game_pk]
        return HttpResponse(
            status_code=status,
            headers={"content-type": "application/json", "content-length": str(len(body))},
            body=body,
            url=url,
        )


def test_network_mode_honors_game_request_cap(
    module: Mapping[str, Any], portable_snapshot: PortableSnapshot
) -> None:
    network = _Network({101: (200, portable_snapshot.feeds[101])})
    result = _execute(
        module,
        portable_snapshot,
        limit=1,
        run=True,
        offline=False,
        network=network,
    )
    assert len(network.calls) == 1
    assert network.calls[0].endswith("/101/feed/live")
    receipt = _receipt(portable_snapshot, result)
    assert receipt["request_accounting"]["new_network_game_requests"] == 1
    assert receipt["request_accounting"]["unresolved_performance_game_count"] == 2


def test_single_writer_collision_precedes_archive_or_fetch(
    module: Mapping[str, Any], portable_snapshot: PortableSnapshot
) -> None:
    caches = portable_snapshot.caches((101,))
    chronology_root = portable_snapshot.root / "training/chronology"
    with WriterLock(portable_snapshot.root, "t18_acquisition"):
        with pytest.raises(LockUnavailableError, match="writer lock is held"):
            _execute(module, portable_snapshot, limit=1, cache_metadata=caches)
        assert not chronology_root.exists()


def test_interruption_resume_reuses_success_without_duplicate_fetch(
    module: Mapping[str, Any], portable_snapshot: PortableSnapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    caches = portable_snapshot.caches()
    calls: list[int] = []
    original = PolicyTransport.fetch

    def observed(self: PolicyTransport, source_id: str, endpoint_id: str, url: str, **kwargs: Any):
        calls.append(int(url.split("/")[-3]))
        return original(self, source_id, endpoint_id, url, **kwargs)

    monkeypatch.setattr(PolicyTransport, "fetch", observed)
    captured: list[dict[str, str]] = []

    def interrupt(checkpoint: dict[str, str], event: dict[str, Any]) -> None:
        del event
        captured.append(checkpoint)
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        _execute(
            module,
            portable_snapshot,
            limit=2,
            cache_metadata={101: caches[101], 102: caches[102]},
            after_checkpoint=interrupt,
        )
    assert calls == [101]
    checkpoint = captured[0]
    resumed_plan = _plan(
        module,
        portable_snapshot,
        limit=2,
        resume_checkpoint=checkpoint["path"],
        resume_sha256=checkpoint["sha256"],
    )
    assert [row["game_pk"] for row in resumed_plan["already_validated"]] == [101]
    assert [row["game_pk"] for row in resumed_plan["selected"]] == [102, 105]
    resumed = _execute(
        module,
        portable_snapshot,
        limit=2,
        cache_metadata={102: caches[102], 105: caches[105]},
        resume_checkpoint=checkpoint["path"],
        resume_sha256=checkpoint["sha256"],
    )
    assert calls == [101, 102, 105]
    assert resumed["request_accounting"]["validated_success_count"] == 3
    assert resumed["request_accounting"]["unresolved_performance_game_count"] == 0
    receipt = _receipt(portable_snapshot, resumed)
    assert receipt["requested_scope_fully_processed"] is False  # unsupported result gap remains


@pytest.mark.parametrize(
    "attack",
    (
        "empty",
        "missing_field",
        "extra_field",
        "consumer",
        "digest",
        "resolution",
        "eligibility",
        "malformed_timestamp",
        "malformed_boolean",
        "terminal",
        "nonmonotone",
        "compatibility",
    ),
)
def test_validation_metadata_reconciliation_rejects_preflight_and_rehashed_resume(
    module: Mapping[str, Any],
    portable_snapshot: PortableSnapshot,
    monkeypatch: pytest.MonkeyPatch,
    attack: str,
) -> None:
    fixture = portable_snapshot
    caches = fixture.caches((101,))
    globals_ = module["execute"].__globals__
    original_persist = globals_["_persist_attempt_and_checkpoint"]

    def attacked_preflight(*args: Any, **kwargs: Any):
        kwargs["validation"] = _validation_attack(kwargs["validation"], attack)
        return original_persist(*args, **kwargs)

    # Exercise the real execution boundary. A false record must fail before
    # either an attempt or checkpoint becomes durable.
    with monkeypatch.context() as patch:
        patch.setitem(
            globals_, "_persist_attempt_and_checkpoint", attacked_preflight
        )
        with pytest.raises(ValueError, match="validation metadata"):
            _execute(
                module,
                fixture,
                limit=1,
                cache_metadata={101: caches[101]},
            )
    for directory in ("attempts", "checkpoints"):
        root = fixture.root / "training/chronology/completion-history" / directory
        assert not list(root.glob("*.json"))

    # Establish an unchanged production-authenticated checkpoint, then mutate
    # and rehash both immutable nodes. Public resume must reject semantics, not
    # merely notice an obsolete content address.
    valid = _execute(
        module,
        fixture,
        limit=1,
        cache_metadata={101: caches[101]},
    )
    checkpoint = json.loads((fixture.root / valid["checkpoint"]["path"]).read_bytes())
    attempt = json.loads(
        (fixture.root / checkpoint["latest_attempt"]["path"]).read_bytes()
    )
    attempt["validation"] = _validation_attack(attempt["validation"], attack)
    checkpoint["latest_attempt"] = module["_write_content_addressed"](
        fixture.root,
        "training/chronology/completion-history/attempts",
        attempt,
    )
    forged = module["_write_content_addressed"](
        fixture.root,
        "training/chronology/completion-history/checkpoints",
        checkpoint,
    )
    assert _sha(fixture.root / forged["path"]) == forged["sha256"]
    assert (
        _sha(fixture.root / checkpoint["latest_attempt"]["path"])
        == checkpoint["latest_attempt"]["sha256"]
    )
    with pytest.raises(ValueError, match="validation metadata"):
        _plan(
            module,
            fixture,
            limit=1,
            resume_checkpoint=forged["path"],
            resume_sha256=forged["sha256"],
        )


def test_validation_metadata_reconciliation_valid_resume_without_refetch(
    module: Mapping[str, Any],
    portable_snapshot: PortableSnapshot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = portable_snapshot
    caches = fixture.caches((101, 102))
    first = _execute(module, fixture, limit=1, cache_metadata={101: caches[101]})
    checkpoint = json.loads((fixture.root / first["checkpoint"]["path"]).read_bytes())
    attempt = json.loads(
        (fixture.root / checkpoint["latest_attempt"]["path"]).read_bytes()
    )
    assert set(attempt["validation"]) == module["SUCCESS_VALIDATION_FIELDS"]

    calls: list[int] = []
    original = PolicyTransport.fetch

    def observed(
        self: PolicyTransport, source_id: str, endpoint_id: str, url: str, **kwargs: Any
    ):
        calls.append(int(url.split("/")[-3]))
        return original(self, source_id, endpoint_id, url, **kwargs)

    monkeypatch.setattr(PolicyTransport, "fetch", observed)
    resumed = _execute(
        module,
        fixture,
        limit=1,
        cache_metadata={102: caches[102]},
        resume_checkpoint=first["checkpoint"]["path"],
        resume_sha256=first["checkpoint"]["sha256"],
    )
    assert calls == [102]
    replayed = _plan(
        module,
        fixture,
        limit=1,
        resume_checkpoint=resumed["checkpoint"]["path"],
        resume_sha256=resumed["checkpoint"]["sha256"],
    )
    assert [row["game_pk"] for row in replayed["already_validated"]] == [101, 102]
    assert [row["game_pk"] for row in replayed["selected"]] == [105]


def test_validation_metadata_reconciliation_gap_cannot_claim_success_metadata(
    module: Mapping[str, Any], portable_snapshot: PortableSnapshot
) -> None:
    fixture = portable_snapshot
    failed = _execute(
        module,
        fixture,
        limit=1,
        run=True,
        offline=False,
        network=_Network({101: (404, b'{"message":"missing"}')}),
    )
    checkpoint = json.loads((fixture.root / failed["checkpoint"]["path"]).read_bytes())
    attempt = json.loads(
        (fixture.root / checkpoint["latest_attempt"]["path"]).read_bytes()
    )
    assert attempt["outcome"] == "gap" and attempt["validation"] is None
    attempt["validation"] = {
        "production_consumer": "resolve_milb_feature_chronology"
    }
    checkpoint["latest_attempt"] = module["_write_content_addressed"](
        fixture.root,
        "training/chronology/completion-history/attempts",
        attempt,
    )
    forged = module["_write_content_addressed"](
        fixture.root,
        "training/chronology/completion-history/checkpoints",
        checkpoint,
    )
    with pytest.raises(ValueError, match="gap checkpoint.*contradictory success state"):
        _plan(
            module,
            fixture,
            limit=1,
            resume_checkpoint=forged["path"],
            resume_sha256=forged["sha256"],
        )


@pytest.mark.parametrize(
    "stage",
    (
        "after_candidate_index",
        "before_success_outcome",
        "before_attempt_publication",
        "after_attempt_publication",
        "after_checkpoint_publication",
        "after_checkpoint_event",
    ),
)
def test_cancellation_success_transition_resume(
    module: Mapping[str, Any],
    portable_snapshot: PortableSnapshot,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    stage: str,
) -> None:
    fixture = portable_snapshot
    caches = fixture.caches((101, 105))
    first = _execute(module, fixture, limit=1, cache_metadata={101: caches[101]})
    prior_checkpoint = first["checkpoint"]
    prior_index = json.loads((fixture.root / first["source_index"]["path"]).read_bytes())
    prior_source = prior_index["sources"][0]
    capsys.readouterr()

    network = _Network({102: (200, fixture.feeds[102])})
    globals_ = module["execute"].__globals__
    original_publish = globals_["_publish_validated_index"]
    original_persist = globals_["_persist_attempt_and_checkpoint"]
    original_content_write = globals_["_write_content_addressed"]
    trace_target: int | None = None

    def after_candidate_index(*args: Any, **kwargs: Any):
        original_publish(*args, **kwargs)
        raise KeyboardInterrupt

    def before_attempt_publication(*args: Any, **kwargs: Any):
        del args, kwargs
        raise KeyboardInterrupt

    def during_content_publication(
        root: Path, directory: str, value: object
    ) -> dict[str, str]:
        reference = original_content_write(root, directory, value)
        target = {
            "after_attempt_publication": "/attempts",
            "after_checkpoint_publication": "/checkpoints",
        }.get(stage)
        if target is not None and directory.endswith(target):
            raise KeyboardInterrupt
        return reference

    def after_checkpoint_event(
        checkpoint: dict[str, str], event: dict[str, Any]
    ) -> None:
        del checkpoint, event
        raise KeyboardInterrupt

    execute_kwargs: dict[str, Any] = {}
    with monkeypatch.context() as patch:
        if stage == "after_candidate_index":
            patch.setitem(globals_, "_publish_validated_index", after_candidate_index)
        elif stage == "before_success_outcome":
            lines, first_line = inspect.getsourcelines(module["execute"])
            offsets = [
                offset
                for offset, line in enumerate(lines)
                if line.strip() == 'outcome = "validated_success"'
            ]
            assert len(offsets) == 1
            trace_target = first_line + offsets[0]
        elif stage == "before_attempt_publication":
            patch.setitem(
                globals_, "_persist_attempt_and_checkpoint", before_attempt_publication
            )
        elif stage in {"after_attempt_publication", "after_checkpoint_publication"}:
            patch.setitem(globals_, "_write_content_addressed", during_content_publication)
        elif stage == "after_checkpoint_event":
            execute_kwargs["after_checkpoint"] = after_checkpoint_event

        def interrupt_success_transition(frame: Any, event: str, argument: Any):
            del argument
            if (
                trace_target is not None
                and frame.f_code is module["execute"].__code__
                and event == "line"
                and frame.f_lineno == trace_target
            ):
                raise KeyboardInterrupt
            return interrupt_success_transition

        if trace_target is not None:
            sys.settrace(interrupt_success_transition)
        try:
            with pytest.raises(KeyboardInterrupt):
                _execute(
                    module,
                    fixture,
                    limit=1,
                    run=True,
                    offline=False,
                    network=network,
                    resume_checkpoint=prior_checkpoint["path"],
                    resume_sha256=prior_checkpoint["sha256"],
                    **execute_kwargs,
                )
        finally:
            sys.settrace(None)

    assert len(network.calls) == 1
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    acquisition = next(
        event["recovery_acquisition"]
        for event in events
        if event.get("validation_state") == "pending"
    )
    emitted_checkpoints = [
        event["checkpoint"] for event in events if event.get("checkpoint") is not None
    ]

    # Any checkpoint that reached immutable storage must replay, including a
    # fully written checkpoint whose event was interrupted before publication.
    checkpoint_root = fixture.root / "training/chronology/completion-history/checkpoints"
    for path in checkpoint_root.glob("*.json"):
        _plan(
            module,
            fixture,
            limit=1,
            resume_checkpoint=str(path.relative_to(fixture.root)),
            resume_sha256=path.stem,
        )

    caught_as_gap = stage in {"after_candidate_index", "before_success_outcome"}
    committed_success = stage == "after_checkpoint_event"
    if committed_success:
        assert len(emitted_checkpoints) == 1
        base_checkpoint = emitted_checkpoints[0]
        interrupted_plan = _plan(
            module,
            fixture,
            limit=1,
            resume_checkpoint=base_checkpoint["path"],
            resume_sha256=base_checkpoint["sha256"],
        )
        assert [row["game_pk"] for row in interrupted_plan["already_validated"]] == [
            101,
            102,
        ]
        assert [row["game_pk"] for row in interrupted_plan["selected"]] == [105]
        source_index = next(
            event["source_index"] for event in events if event.get("checkpoint") is not None
        )
    else:
        assert len(emitted_checkpoints) == int(caught_as_gap)
        resume = emitted_checkpoints[0] if emitted_checkpoints else prior_checkpoint
        interrupted_plan = _plan(
            module,
            fixture,
            limit=1,
            resume_checkpoint=resume["path"],
            resume_sha256=resume["sha256"],
        )
        assert [row["game_pk"] for row in interrupted_plan["already_validated"]] == [101]
        assert [row["game_pk"] for row in interrupted_plan["selected"]] == [102]

        # Follow the documented acquisition recovery path. It must reuse the
        # exact captured response without even calling the transport facade.
        with monkeypatch.context() as patch:
            patch.setattr(
                PolicyTransport,
                "fetch",
                lambda *args, **kwargs: pytest.fail("recovery performed a fetch"),
            )
            recovered = _execute(
                module,
                fixture,
                limit=1,
                recover_acquisition=acquisition["path"],
                recover_sha256=acquisition["sha256"],
                resume_checkpoint=resume["path"],
                resume_sha256=resume["sha256"],
            )
        assert len(network.calls) == 1
        recovered_receipt = _receipt(fixture, recovered)
        assert recovered_receipt["request_accounting"]["recovered_raw_responses"] == 1
        assert recovered_receipt["request_accounting"]["validated_success_count"] == 2
        failed = recovered_receipt["failed_attempt_history"]
        if caught_as_gap:
            assert [row["game_pk"] for row in failed] == [102]
            assert failed[0]["gap"]["reason"] == "cancelled_after_raw_acquisition"
            assert failed[0]["current_state"] == "resolved_by_later_validated_success"
        else:
            assert failed == []
        base_checkpoint = recovered["checkpoint"]
        source_index = recovered["source_index"]

    index = json.loads((fixture.root / source_index["path"]).read_bytes())
    assert [row["request_scope"]["game_pk"] for row in index["sources"]] == [101, 102]
    assert index["sources"][0] == prior_source
    recovered_artifact = index["sources"][1]["artifact"]
    assert ImmutableRawStore(fixture.root).read(
        ImmutableRawStore(fixture.root).load(recovered_artifact["metadata_path"])
    ) == fixture.feeds[102]

    # A later checkpoint must replay the resolved state and must not inherit a
    # phantom success or gap from any abandoned transition branch.
    descendant = _execute(
        module,
        fixture,
        limit=1,
        cache_metadata={105: caches[105]},
        resume_checkpoint=base_checkpoint["path"],
        resume_sha256=base_checkpoint["sha256"],
    )
    descendant_plan = _plan(
        module,
        fixture,
        limit=1,
        resume_checkpoint=descendant["checkpoint"]["path"],
        resume_sha256=descendant["checkpoint"]["sha256"],
    )
    assert [row["game_pk"] for row in descendant_plan["already_validated"]] == [
        101,
        102,
        105,
    ]
    assert descendant_plan["selected"] == []


def test_explicit_parent_index_reuses_validated_source(
    module: Mapping[str, Any], portable_snapshot: PortableSnapshot
) -> None:
    first = _execute(
        module,
        portable_snapshot,
        limit=1,
        cache_metadata=portable_snapshot.caches((101,)),
    )
    parent = first["source_index"]
    plan = _plan(
        module,
        portable_snapshot,
        limit=1,
        parent_source_index=parent["path"],
        parent_source_sha256=parent["sha256"],
    )
    assert [row["game_pk"] for row in plan["already_validated"]] == [101]
    assert [row["game_pk"] for row in plan["selected"]] == [102]
    assert plan["consumer_validation"]["completion_payload_sha256s"]


@pytest.mark.parametrize(
    ("mutation", "reason"),
    (
        ("empty", "missing_response"),
        ("corrupt", "corrupt_response"),
        ("nonterminal", "nonterminal_response"),
        ("missing_plays", "missing_play_history"),
        ("incomplete_plays", "incomplete_play_history"),
        ("wrong_game", "mismatching_response"),
        ("wrong_counts", "mismatching_response"),
        ("before_start", "invalid_completion_timing"),
    ),
)
def test_response_failures_are_distinct_immutable_gaps(
    module: Mapping[str, Any],
    portable_snapshot_factory: Callable[..., PortableSnapshot],
    mutation: str,
    reason: str,
) -> None:
    fixture = portable_snapshot_factory()
    payload = fixture.feeds[101]
    if mutation == "empty":
        payload = b""
    elif mutation == "corrupt":
        payload = b"not-json"
    else:
        value = json.loads(payload)
        if mutation == "nonterminal":
            value["gameData"]["status"] = {
                "abstractGameState": "Live",
                "detailedState": "In Progress",
            }
        elif mutation == "missing_plays":
            value["liveData"].pop("plays")
        elif mutation == "incomplete_plays":
            value["liveData"]["plays"]["allPlays"][1]["about"].pop("endTime")
        elif mutation == "wrong_game":
            value["gamePk"] = 999
        elif mutation == "wrong_counts":
            value["liveData"]["boxscore"]["teams"]["away"]["teamStats"]["batting"][
                "plateAppearances"
            ] += 1
        elif mutation == "before_start":
            for play in value["liveData"]["plays"]["allPlays"]:
                play["about"]["endTime"] = "2025-07-10T17:00:00Z"
            value["liveData"]["plays"]["currentPlay"]["about"][
                "endTime"
            ] = "2025-07-10T17:00:00Z"
        payload = json.dumps(value, sort_keys=True).encode()
    artifact = ImmutableRawStore(fixture.root).put(
        source_id="mlb_statsapi",
        payload=payload,
        retrieved_at=datetime(2026, 9, 7, tzinfo=timezone.utc),
        source_revision=f"attack-{mutation}",
        request_url="https://statsapi.mlb.com/api/v1.1/game/101/feed/live",
        content_type="application/json",
    )
    result = _execute(
        module, fixture, limit=1, cache_metadata={101: artifact.metadata_path}
    )
    receipt = _receipt(fixture, result)
    event = receipt["invocation_attempts"][0]
    assert event["outcome"] == "gap"
    assert event["gap"]["reason"] == reason
    assert event["gap"]["retryable"] is True
    attempt = json.loads(
        (fixture.root / event["attempt"]["path"]).read_text(encoding="utf-8")
    )
    assert attempt["artifact"]["payload_sha256"] == artifact.payload_sha256
    assert json.loads(
        (fixture.root / result["source_index"]["path"]).read_text(encoding="utf-8")
    )["sources"] == []


def test_http_error_is_distinct_and_has_no_fabricated_artifact(
    module: Mapping[str, Any], portable_snapshot: PortableSnapshot
) -> None:
    network = _Network({101: (404, b'{"message":"not found"}')})
    result = _execute(
        module,
        portable_snapshot,
        limit=1,
        run=True,
        offline=False,
        network=network,
    )
    receipt = _receipt(portable_snapshot, result)
    event = receipt["invocation_attempts"][0]
    assert event["gap"]["reason"] == "http_error"
    attempt = json.loads(
        (portable_snapshot.root / event["attempt"]["path"]).read_text(encoding="utf-8")
    )
    assert attempt["artifact"] is None
    assert attempt["gap"]["error"]["status_code"] == 404


@pytest.mark.parametrize("cache_state", ("missing", "corrupt"))
def test_offline_cache_failure_resume(
    module: Mapping[str, Any],
    portable_snapshot: PortableSnapshot,
    cache_state: str,
) -> None:
    fixture = portable_snapshot
    caches = fixture.caches((101, 102, 105))

    # Establish a real authenticated success and checkpoint before the bad
    # operator-supplied cache input.  All positive paths use the production
    # transport, raw store, replay validator, and chronology consumer.
    first = _execute(module, fixture, limit=1, cache_metadata={101: caches[101]})
    prior_checkpoint = first["checkpoint"]
    prior_plan = _plan(
        module,
        fixture,
        limit=1,
        resume_checkpoint=prior_checkpoint["path"],
        resume_sha256=prior_checkpoint["sha256"],
    )
    assert [row["game_pk"] for row in prior_plan["already_validated"]] == [101]
    assert [row["game_pk"] for row in prior_plan["selected"]] == [102]

    bad_path = fixture.root / f"raw/{cache_state}-offline-sidecar.json"
    if cache_state == "corrupt":
        bad_path.parent.mkdir(parents=True, exist_ok=True)
        bad_path.write_text("{not-json", encoding="utf-8")
    bad_binding = str(bad_path.relative_to(fixture.root))
    attempt_root = fixture.root / "training/chronology/completion-history/attempts"
    checkpoint_root = fixture.root / "training/chronology/completion-history/checkpoints"
    receipt_root = fixture.root / "training/chronology/completion-history/receipts"

    def immutable_history(root: Path) -> dict[Path, bytes]:
        if not root.is_dir():
            return {}
        return {
            path.relative_to(fixture.root): path.read_bytes()
            for path in root.glob("*.json")
        }

    attempts_before = immutable_history(attempt_root)
    checkpoints_before = immutable_history(checkpoint_root)
    receipts_before = immutable_history(receipt_root)
    with pytest.raises(
        module["OfflineCacheAuthenticationError"],
        match="offline_cache_authentication_failed.*no attempt or checkpoint was published",
    ) as rejected:
        _execute(
            module,
            fixture,
            limit=1,
            cache_metadata={102: bad_binding},
            resume_checkpoint=prior_checkpoint["path"],
            resume_sha256=prior_checkpoint["sha256"],
        )
    assert rejected.value.reason == "offline_cache_authentication_failed"
    assert rejected.value.retryable is True
    assert rejected.value.game_pk == 102
    assert rejected.value.cache_metadata == bad_binding
    assert rejected.value.previous_checkpoint == prior_checkpoint
    assert type(rejected.value.__cause__).__name__ == "CorruptArtifactError"
    assert immutable_history(attempt_root) == attempts_before
    assert immutable_history(checkpoint_root) == checkpoints_before
    assert immutable_history(receipt_root) == receipts_before

    # The preserved checkpoint still replays, the same selected game retries
    # from authentic bytes, and a later descendant replays the entire chain.
    preserved = _plan(
        module,
        fixture,
        limit=1,
        resume_checkpoint=prior_checkpoint["path"],
        resume_sha256=prior_checkpoint["sha256"],
    )
    assert preserved["attempt_count"] == 1
    assert [row["game_pk"] for row in preserved["selected"]] == [102]
    corrected = _execute(
        module,
        fixture,
        limit=1,
        cache_metadata={102: caches[102]},
        resume_checkpoint=prior_checkpoint["path"],
        resume_sha256=prior_checkpoint["sha256"],
    )
    corrected_receipt = _receipt(fixture, corrected)
    assert corrected_receipt["failed_attempt_history"] == []
    assert corrected_receipt["request_accounting"]["offline_cache_replays"] == 1
    assert corrected_receipt["request_accounting"]["validated_success_count"] == 2

    descendant = _execute(
        module,
        fixture,
        limit=1,
        cache_metadata={105: caches[105]},
        resume_checkpoint=corrected["checkpoint"]["path"],
        resume_sha256=corrected["checkpoint"]["sha256"],
    )
    replayed = _plan(
        module,
        fixture,
        limit=1,
        resume_checkpoint=descendant["checkpoint"]["path"],
        resume_sha256=descendant["checkpoint"]["sha256"],
    )
    assert replayed["attempt_count"] == 3
    assert [row["game_pk"] for row in replayed["already_validated"]] == [101, 102, 105]
    assert replayed["selected"] == []
    index_path = fixture.root / descendant["source_index"]["path"]
    chronology = resolve_milb_feature_chronology(
        (fixture.snapshot_dir,),
        source_indexes=((index_path, descendant["source_index"]["sha256"]),),
    )
    assert chronology.for_game("game:mlb_statsapi:102").resolution == "actual_completion_instant"

    # Rehashing the exact old artifact-free offline-gap shape cannot turn it
    # into acceptable history.  Keep the node otherwise consistent with the
    # preserved first checkpoint so rejection reaches strict attempt replay.
    corrected_checkpoint = json.loads(
        (fixture.root / corrected["checkpoint"]["path"]).read_bytes()
    )
    corrected_attempt = json.loads(
        (fixture.root / corrected_checkpoint["latest_attempt"]["path"]).read_bytes()
    )
    corrected_attempt.update(
        outcome="gap",
        artifact=None,
        acquisition=None,
        source_entry=None,
        validation=None,
        gap={
            "reason": "offline_cache_authentication_failed",
            "error": {"type": "CorruptArtifactError", "message": "forged"},
            "retryable": True,
            "evidence_basis": "request_attempt",
        },
    )
    corrected_attempt["request"].update(
        cache_metadata=bad_binding,
        transport_attempts=None,
        from_cache=None,
    )
    forged_attempt = module["_write_content_addressed"](
        fixture.root,
        "training/chronology/completion-history/attempts",
        corrected_attempt,
    )
    prior_value = json.loads((fixture.root / prior_checkpoint["path"]).read_bytes())
    corrected_checkpoint.update(
        latest_attempt=forged_attempt,
        validated_game_pks=prior_value["validated_game_pks"],
        unresolved_game_pks=prior_value["unresolved_game_pks"],
        source_index=prior_value["source_index"],
        consumer_validation=prior_value["consumer_validation"],
    )
    forged_checkpoint = module["_write_content_addressed"](
        fixture.root,
        "training/chronology/completion-history/checkpoints",
        corrected_checkpoint,
    )
    with pytest.raises(ValueError, match="checkpoint request lacks its acquired artifact"):
        _plan(
            module,
            fixture,
            limit=1,
            resume_checkpoint=forged_checkpoint["path"],
            resume_sha256=forged_checkpoint["sha256"],
        )


def test_historical_nested_team_scope_is_required_without_game_sport_id(
    module: Mapping[str, Any], portable_snapshot: PortableSnapshot
) -> None:
    plan = _plan(module, portable_snapshot, limit=1)
    selection = plan["selected"][0]
    value = json.loads(portable_snapshot.feeds[101])
    assert "sportId" not in value["gameData"]["game"]
    assert module["_parse_feed"](portable_snapshot.feeds[101], selection) == value
    attacked = deepcopy(value)
    attacked["gameData"]["teams"]["away"]["sport"]["id"] = 12
    with pytest.raises(module["CompletionEvidenceError"], match="sport differs"):
        module["_parse_feed"](json.dumps(attacked).encode(), selection)


def test_tampered_checkpoint_parent_archive_and_policy_state_reject(
    module: Mapping[str, Any],
    portable_snapshot_factory: Callable[..., PortableSnapshot],
) -> None:
    fixture = portable_snapshot_factory()
    result = _execute(
        module,
        fixture,
        limit=1,
        cache_metadata=fixture.caches((101,)),
    )
    checkpoint = result["checkpoint"]
    checkpoint_path = fixture.root / checkpoint["path"]
    original = checkpoint_path.read_bytes()
    checkpoint_path.write_bytes(original + b" ")
    with pytest.raises(ValueError, match="altered|hash differs"):
        _plan(
            module,
            fixture,
            limit=1,
            resume_checkpoint=checkpoint["path"],
            resume_sha256=checkpoint["sha256"],
        )

    fixture = portable_snapshot_factory()
    result = _execute(
        module,
        fixture,
        limit=1,
        cache_metadata=fixture.caches((101,)),
    )
    checkpoint = result["checkpoint"]
    value = json.loads((fixture.root / checkpoint["path"]).read_text(encoding="utf-8"))
    value["implementation_bindings"]["source_policy"]["sha256"] = "0" * 64
    attacked_ref = module["_write_content_addressed"](
        fixture.root,
        "training/chronology/completion-history/checkpoints",
        value,
    )
    with pytest.raises(ValueError, match="code or policy state differs"):
        _plan(
            module,
            fixture,
            limit=1,
            resume_checkpoint=attacked_ref["path"],
            resume_sha256=attacked_ref["sha256"],
        )

    fixture = portable_snapshot_factory()
    result = _execute(
        module,
        fixture,
        limit=1,
        cache_metadata=fixture.caches((101,)),
    )
    checkpoint_value = json.loads(
        (fixture.root / result["checkpoint"]["path"]).read_text(encoding="utf-8")
    )
    archive = fixture.root / checkpoint_value["implementation_bindings"]["chronology"]["path"]
    archive.write_bytes(archive.read_bytes() + b"tamper")
    with pytest.raises(ValueError, match="archive hash differs"):
        _plan(
            module,
            fixture,
            limit=1,
            resume_checkpoint=result["checkpoint"]["path"],
            resume_sha256=result["checkpoint"]["sha256"],
        )


def test_tampered_parent_source_index_rejects(
    module: Mapping[str, Any], portable_snapshot: PortableSnapshot
) -> None:
    first = _execute(
        module,
        portable_snapshot,
        limit=1,
        cache_metadata=portable_snapshot.caches((101,)),
    )
    parent = first["source_index"]
    path = portable_snapshot.root / parent["path"]
    path.write_bytes(path.read_bytes() + b"tamper")
    with pytest.raises(ValueError, match="parent source index hash differs"):
        _plan(
            module,
            portable_snapshot,
            limit=1,
            parent_source_index=parent["path"],
            parent_source_sha256=parent["sha256"],
        )


def test_immutable_collision_rejects_different_bytes(
    module: Mapping[str, Any], tmp_path: Path
) -> None:
    target = tmp_path / "immutable/evidence.json"
    module["write_immutable"](target, b"one")
    module["write_immutable"](target, b"one")
    with pytest.raises(ValueError, match="immutable collision"):
        module["write_immutable"](target, b"two")


@pytest.mark.parametrize("attack", (
    "zero_batting", "positive_batting", "zero_pitching", "team_counts",
    "complete", "partial", "performance", "result", "reason", "terminal",
))
def test_contradictory_no_play_is_an_explicit_gap(
    module: Mapping[str, Any], portable_snapshot_factory: Callable[..., PortableSnapshot], attack: str
) -> None:
    fixture = portable_snapshot_factory(no_play_attack=attack)
    plan = _plan(module, fixture)
    assert plan["counts"]["excluded_no_performance"] == 0
    assert plan["counts"]["unsupported_gaps"] == 2
    gap = next(row for row in plan["gaps"] if row["game_pk"] == 103)
    assert gap["reason"] == "contradictory_no_play_performance_or_result"
    assert [row["game_pk"] for row in plan["unresolved"]] == [101, 102, 105]


@pytest.mark.parametrize("attack", (
    "source", "endpoint", "url", "mode", "network_flag", "cache", "attempts",
    "artifact_other_game", "artifact_same_game_revision",
))
def test_rehashed_attempt_semantic_correlation_rejects(
    module: Mapping[str, Any], portable_snapshot: PortableSnapshot, attack: str
) -> None:
    fixture = portable_snapshot
    caches = fixture.caches((101, 102))
    result = _execute(module, fixture, limit=1, cache_metadata={101: caches[101]})
    checkpoint = json.loads((fixture.root / result["checkpoint"]["path"]).read_bytes())
    attempt = json.loads((fixture.root / checkpoint["latest_attempt"]["path"]).read_bytes())
    if attack.startswith("artifact_"):
        store = ImmutableRawStore(fixture.root)
        if attack == "artifact_other_game":
            artifact = store.load(caches[102])
        else:
            artifact = store.put(
                source_id="mlb_statsapi", payload=fixture.feeds[101],
                retrieved_at=datetime(2026, 9, 7, 15, tzinfo=timezone.utc),
                source_revision="different-valid-revision",
                request_url="https://statsapi.mlb.com/api/v1.1/game/101/feed/live",
                content_type="application/json",
            )
        attempt["artifact"] = asdict(artifact)
    else:
        key, value = {
            "source": ("source_id", "other_source"),
            "endpoint": ("endpoint_id", "sports_teams_schedule"),
            "url": ("url", "https://statsapi.mlb.com/api/v1.1/game/102/feed/live"),
            "mode": ("mode", "network_request"),
            "network_flag": ("network_request", True),
            "cache": ("cache_metadata", caches[102]),
            "attempts": ("transport_attempts", 1),
        }[attack]
        attempt["request"][key] = value
    # Recompute both addresses, so rejection must be semantic, not a bad hash.
    checkpoint["latest_attempt"] = module["_write_content_addressed"](
        fixture.root, "training/chronology/completion-history/attempts", attempt
    )
    forged = module["_write_content_addressed"](
        fixture.root, "training/chronology/completion-history/checkpoints", checkpoint
    )
    with pytest.raises(ValueError, match="request|artifact|source|acquisition"):
        _plan(module, fixture, resume_checkpoint=forged["path"], resume_sha256=forged["sha256"])


@pytest.mark.parametrize("stage", ("after_raw_store", "after_fetch", "during_validation", "before_checkpoint"))
def test_interrupted_acquisition_recovers_exact_bytes_without_fetch(
    module: Mapping[str, Any], portable_snapshot: PortableSnapshot,
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], stage: str,
) -> None:
    fixture = portable_snapshot
    network = _Network({101: (200, fixture.feeds[101])})
    captured_raw: list[dict[str, Any]] = []
    original_put = ImmutableRawStore.put
    original_fetch = PolicyTransport.fetch

    def observed_put(self: ImmutableRawStore, **kwargs: Any):
        result = original_put(self, **kwargs)
        captured_raw.append(asdict(result))
        if stage == "after_raw_store":
            raise KeyboardInterrupt
        return result

    def interrupt(*args: Any, **kwargs: Any):
        raise KeyboardInterrupt

    def interrupted_fetch(*args: Any, **kwargs: Any):
        original_fetch(*args, **kwargs)
        raise KeyboardInterrupt

    globals_ = module["execute"].__globals__
    with monkeypatch.context() as patch:
        patch.setattr(ImmutableRawStore, "put", observed_put)
        if stage == "after_fetch":
            patch.setattr(PolicyTransport, "fetch", interrupted_fetch)
        elif stage == "during_validation":
            patch.setitem(globals_, "_parse_feed", interrupt)
        elif stage == "before_checkpoint":
            patch.setitem(globals_, "_persist_attempt_and_checkpoint", interrupt)
        with pytest.raises(KeyboardInterrupt):
            _execute(module, fixture, limit=1, run=True, offline=False, network=network)
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    recovery = next(event["recovery_acquisition"] for event in events if "recovery_acquisition" in event)
    checkpoints = [event["checkpoint"] for event in events if event.get("checkpoint")]
    resume = ({"resume_checkpoint": checkpoints[-1]["path"], "resume_sha256": checkpoints[-1]["sha256"]}
              if checkpoints else {})
    before = {p.relative_to(fixture.root): p.read_bytes() for p in fixture.root.rglob("*") if p.is_file()}
    plan = _plan(module, fixture, limit=1, recover_acquisition=recovery["path"],
                 recover_sha256=recovery["sha256"], **resume)
    assert plan["counts"]["already_validated"] == 0
    assert plan["recovery_pending_game_count"] == 1
    assert before == {p.relative_to(fixture.root): p.read_bytes() for p in fixture.root.rglob("*") if p.is_file()}
    # No transport fetch at all during recovery; positive reconciliation stays real.
    with monkeypatch.context() as patch:
        patch.setattr(PolicyTransport, "fetch", lambda *a, **kw: pytest.fail("recovery fetched"))
        result = _execute(module, fixture, limit=1, recover_acquisition=recovery["path"],
                          recover_sha256=recovery["sha256"], **resume)
    assert len(network.calls) == 1
    assert result["request_accounting"]["new_network_game_requests"] == 0
    assert result["request_accounting"]["recovered_raw_responses"] == 1
    index = json.loads((fixture.root / result["source_index"]["path"]).read_bytes())
    assert index["sources"][0]["artifact"] == captured_raw[0]
    assert all((fixture.root / path).read_bytes() == data for path, data in before.items())
    receipt = _receipt(fixture, result)
    if stage == "during_validation":
        assert receipt["failed_attempt_history"][0]["current_state"] == "resolved_by_later_validated_success"
    chronology = resolve_milb_feature_chronology(
        (fixture.snapshot_dir,), source_indexes=((fixture.root / result["source_index"]["path"], result["source_index"]["sha256"]),)
    )
    assert chronology.for_game("game:mlb_statsapi:101").resolution == "actual_completion_instant"
    _plan(module, fixture, resume_checkpoint=result["checkpoint"]["path"], resume_sha256=result["checkpoint"]["sha256"])


@pytest.mark.parametrize("attack", (
    "hash", "payload", "source", "endpoint", "response_url", "game",
    "manifest", "policy", "parent", "ordinal", "previous_checkpoint",
))
def test_recovery_record_authentication_rejects_rehashed_attacks(
    module: Mapping[str, Any], portable_snapshot: PortableSnapshot,
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], attack: str,
) -> None:
    fixture = portable_snapshot
    network = _Network({101: (200, fixture.feeds[101])})

    def interrupt(*args: Any, **kwargs: Any):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setitem(module["execute"].__globals__, "_persist_attempt_and_checkpoint", interrupt)
        with pytest.raises(KeyboardInterrupt):
            _execute(module, fixture, limit=1, run=True, offline=False, network=network)
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    pin = next(event["recovery_acquisition"] for event in events if event.get("recovery_acquisition"))
    value = json.loads((fixture.root / pin["path"]).read_bytes())
    if attack == "hash":
        (fixture.root / pin["path"]).write_bytes(_pretty(value) + b" ")
    else:
        if attack == "payload":
            value["response"]["payload_sha256"] = "0" * 64
        elif attack == "source":
            value["request"]["source_id"] = "wrong"
        elif attack == "endpoint":
            value["request"]["endpoint_id"] = "sports_teams_schedule"
        elif attack == "response_url":
            value["response"]["request_url"] = "https://statsapi.mlb.com/api/v1.1/game/102/feed/live"
        elif attack == "game":
            value["context"]["game"]["sport_id"] = 12
        elif attack == "manifest":
            value["context"]["canonical_manifest"]["sha256"] = "0" * 64
        elif attack == "policy":
            value["context"]["implementation_bindings"]["source_policy"]["sha256"] = "0" * 64
        elif attack == "parent":
            value["context"]["parent_source_index"] = {"path": "unused", "sha256": "0" * 64}
        elif attack == "ordinal":
            value["context"]["ordinal"] = 2
        elif attack == "previous_checkpoint":
            value["context"]["previous_checkpoint"] = {"path": "unused", "sha256": "0" * 64}
        pin = module["_write_content_addressed"](
            fixture.root, "training/chronology/completion-history/acquisitions", value
        )
    before = {p.relative_to(fixture.root): p.read_bytes() for p in fixture.root.rglob("*") if p.is_file()}
    with pytest.raises(ValueError):
        _plan(module, fixture, limit=1, recover_acquisition=pin["path"], recover_sha256=pin["sha256"])
    assert len(network.calls) == 1
    assert before == {p.relative_to(fixture.root): p.read_bytes() for p in fixture.root.rglob("*") if p.is_file()}


def test_recovery_cli_preserves_prior_failure_and_repairs_missing_raw_sidecar(
    module: Mapping[str, Any], portable_snapshot: PortableSnapshot,
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    import os
    import subprocess
    import sys

    fixture = portable_snapshot
    network = _Network({101: (404, b"missing"), 102: (200, fixture.feeds[102])})

    def interrupt(*args: Any, **kwargs: Any):
        # Interrupt after write-ahead response capture, before raw storage.
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(ImmutableRawStore, "put", interrupt)
        with pytest.raises(KeyboardInterrupt):
            _execute(module, fixture, limit=2, run=True, offline=False, network=network)
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    checkpoint = next(event["checkpoint"] for event in events if event.get("checkpoint"))
    pin = next(event["recovery_acquisition"] for event in events if event.get("recovery_acquisition"))
    common = [
        sys.executable, str(SCRIPT), "--root", str(fixture.root),
        "--snapshot-manifest", fixture.manifest_relative, "--snapshot-sha256", fixture.manifest_sha256,
        "--resume-checkpoint", checkpoint["path"], "--resume-sha256", checkpoint["sha256"],
        "--recover-acquisition", pin["path"], "--recover-sha256", pin["sha256"], "--limit", "1",
    ]
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    planned = subprocess.run(common, cwd=REPO, env=env, capture_output=True, text=True, check=True)
    plan = json.loads(planned.stdout)
    assert [row["game_pk"] for row in plan["selected"]] == [102]
    assert [row["game_pk"] for row in plan["remaining"]] == [101, 105]
    recovered = subprocess.run([*common, "--offline"], cwd=REPO, env=env, capture_output=True, text=True, check=True)
    result = json.loads(recovered.stdout.splitlines()[-1])
    receipt = _receipt(fixture, result)
    assert receipt["request_accounting"]["new_network_game_requests"] == 0
    assert receipt["request_accounting"]["recovered_raw_responses"] == 1
    assert receipt["failed_attempt_history"][0]["game_pk"] == 101
    assert receipt["failed_attempt_history"][0]["current_state"] == "unresolved"
    assert receipt["validated_game_pks"] == [102]
    assert receipt["unresolved_game_pks"] == [101, 105]
    assert len(network.calls) == 2
    _plan(module, fixture, resume_checkpoint=result["checkpoint"]["path"], resume_sha256=result["checkpoint"]["sha256"])


def test_local_raw_persistence_error_stops_transport_retry_and_can_recover(
    module: Mapping[str, Any], portable_snapshot: PortableSnapshot,
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    fixture = portable_snapshot
    network = _Network({101: (200, fixture.feeds[101])})

    def disk_error(*args: Any, **kwargs: Any):
        raise OSError("portable raw storage failure")

    with monkeypatch.context() as patch:
        patch.setattr(ImmutableRawStore, "put", disk_error)
        with pytest.raises(module["AcquisitionPersistenceError"]):
            _execute(module, fixture, limit=1, run=True, offline=False, network=network)
    assert len(network.calls) == 1
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    pin = next(event["recovery_acquisition"] for event in events if event.get("recovery_acquisition"))
    result = _execute(module, fixture, limit=1, recover_acquisition=pin["path"], recover_sha256=pin["sha256"])
    assert result["request_accounting"]["validated_success_count"] == 1
    assert result["request_accounting"]["new_network_game_requests"] == 0


@pytest.mark.parametrize("lock_name", ("t18_acquisition", "mlb_ingest"))
def test_network_writer_collision_prevents_acquisition_evidence_and_fetch(
    module: Mapping[str, Any], portable_snapshot: PortableSnapshot, lock_name: str,
) -> None:
    fixture = portable_snapshot
    network = _Network({101: (200, fixture.feeds[101])})
    with WriterLock(fixture.root, lock_name):
        with pytest.raises(LockUnavailableError):
            _execute(module, fixture, limit=1, run=True, offline=False, network=network)
    assert network.calls == []
    assert not (fixture.root / "training/chronology").exists()


@pytest.mark.parametrize("run", (False, True))
def test_failed_attempt_remains_retryable_and_network_success_replays(
    module: Mapping[str, Any], portable_snapshot: PortableSnapshot, run: bool,
) -> None:
    fixture = portable_snapshot
    network = _Network({101: (404, b"missing")})
    failed = _execute(module, fixture, limit=1, run=True, offline=False, network=network)
    checkpoint = failed["checkpoint"]
    network.responses[101] = (200, fixture.feeds[101])
    result = _execute(
        module, fixture, limit=1, run=run, offline=not run, network=network,
        cache_metadata={} if run else fixture.caches((101,)),
        resume_checkpoint=checkpoint["path"], resume_sha256=checkpoint["sha256"],
    )
    receipt = _receipt(fixture, result)
    assert receipt["failed_attempt_history"][0]["current_state"] == "resolved_by_later_validated_success"
    plan = _plan(module, fixture, resume_checkpoint=result["checkpoint"]["path"], resume_sha256=result["checkpoint"]["sha256"])
    assert [row["game_pk"] for row in plan["already_validated"]] == [101]
    assert len(network.calls) == (2 if run else 1)


@pytest.mark.parametrize(
    ("snapshot_id", "expected_sha"),
    (
        (
            "milb-2010-2010-9a8b0bc1c36e292e",
            "01db3a4f7928396b4752dc42f3364766be546a21b486f69b1c822c73ac588f14",
        ),
        (
            "milb-2019-2019-e4e385911ca7f2ba",
            "98f2e98de1d5c0d4cdb18dc93893484e2670b834c6322823313b83b50ab559eb",
        ),
        (
            "milb-2025-2025-4e934fbfbaba9e63",
            "235a866a2803764caa56aec72ac820cb9b5d96265fdf1089ab84f62e98b2547f",
        ),
    ),
)
def test_three_explicit_legacy_pins_use_existing_authentication_path(
    module: Mapping[str, Any], snapshot_id: str, expected_sha: str
) -> None:
    root = REPO / "var/mlb-platform"
    manifest = root / "milb/snapshots" / snapshot_id / "manifest.json"
    if not manifest.is_file():
        pytest.skip(f"pinned legacy snapshot is absent: {snapshot_id}")
    snapshot = module["authenticate_snapshot"](
        root, manifest.relative_to(root), expected_sha
    )
    assert snapshot.schema_profile == "pinned_legacy_ordinary_final_v1"
    assert snapshot.manifest_sha256 == expected_sha
    assert snapshot.selections
