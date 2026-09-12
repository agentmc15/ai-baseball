"""Portable public-resolver proof for ordinary MiLB completion feeds."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
from typing import Callable

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from baseball_core.identity import stable_internal_id
from baseball_core.storage import ImmutableRawStore
from baseball_forecast.chronology import resolve_milb_feature_chronology
from baseball_forecast.features import build_asof_features
from baseball_forecast.snapshot_inputs import load_player_game_observations
from milb_engine.statsapi_milb import normalize_game


REPO = Path(__file__).resolve().parents[2]
SOURCE_FIXTURE = REPO / "tests/fixtures/milb/source_shaped_game.json"
GAME_PK = 776251


def _moment(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class _Fixture:
    root: Path
    snapshot: Path
    source_index: Path | None
    source_index_sha256: str | None
    completion_payload_sha256: str | None
    source_policy: Path | None

    @property
    def source_indexes(self) -> tuple[tuple[Path, str], ...]:
        if self.source_index is None or self.source_index_sha256 is None:
            return ()
        return ((self.source_index, self.source_index_sha256),)


def _build_fixture(
    root: Path,
    *,
    include_feed: bool = True,
    feed_mutator: Callable[[dict], None] | None = None,
    raw_feed_payload: bytes | None = None,
    play_endings: tuple[str, ...] = (
        "2025-07-10T20:00:00Z",
        "2025-07-10T21:00:00Z",
    ),
    schedule_start: str = "2025-07-10T18:00:00Z",
    resume_at: str | None = None,
    schedule_retrieved_at: str = "2025-07-11T00:00:00Z",
    feed_retrieved_at: str = "2025-07-10T22:00:00Z",
    scope_kind: str = "live_feed_chronology",
    extra_unbound_source: bool = False,
) -> _Fixture:
    source = json.loads(SOURCE_FIXTURE.read_text(encoding="utf-8"))
    schedule = deepcopy(source["schedule"])
    schedule["gameDate"] = schedule_start
    if resume_at is not None:
        schedule["resumeDate"] = resume_at
    boxscore = deepcopy(source["boxscore"])

    store = ImmutableRawStore(root)
    schedule_payload = (json.dumps({
        "totalGames": 1,
        "dates": [{
            "date": schedule["officialDate"],
            "totalGames": 1,
            "games": [schedule],
        }],
    }, sort_keys=True) + "\n").encode()
    schedule_artifact = store.put(
        source_id="mlb_statsapi",
        payload=schedule_payload,
        retrieved_at=_moment(schedule_retrieved_at),
        source_revision="portable-ordinary-completion-fixture",
        request_url=(
            "https://statsapi.mlb.com/api/v1/schedule?"
            "sportId=13&startDate=2025-07-10&endDate=2025-07-10"
        ),
        content_type="application/json",
    )

    team_rows = [
        {
            "source_id": "mlb_statsapi",
            "source_team_id": str(source_team_id),
            "team_id": stable_internal_id("team", "mlb_statsapi", source_team_id),
            "organization_id": None,
            "canonical_level": "High-A",
        }
        for source_team_id in (10, 20)
    ]
    team_index = {row["source_team_id"]: row for row in team_rows}
    normalized = normalize_game(
        schedule,
        boxscore,
        team_index=team_index,
        artifact=asdict(schedule_artifact),
    )
    snapshot = root / "milb/snapshots/ordinary-completion-fixture"
    snapshot.mkdir(parents=True)
    for table, rows in {
        "team": team_rows,
        "game": normalized["game"],
        "team_game": normalized["team_game"],
        "player_game_batting": normalized["player_game_batting"],
        "player_game_pitching": normalized["player_game_pitching"],
    }.items():
        pq.write_table(pa.Table.from_pylist(rows), snapshot / f"{table}.parquet")
    (snapshot / "manifest.json").write_text(json.dumps({
        "provenance": "real",
        "source_vintage": "retrospective_archived_retrieval",
        "incomplete_game_count": 0,
        "mismatch_count": 0,
        "source_lineages": [{
            **asdict(schedule_artifact),
            "kind": "schedule",
            "request_scope": {"kind": "schedule", "season": 2025, "sport_id": 13},
        }],
    }, sort_keys=True), encoding="utf-8")

    if not include_feed:
        return _Fixture(root, snapshot, None, None, None, None)

    plays = [{
        "about": {
            "atBatIndex": index,
            "isComplete": True,
            "endTime": end_time,
        },
    } for index, end_time in enumerate(play_endings)]
    feed = {
        "gamePk": GAME_PK,
        "gameData": {
            "game": {"season": "2025", "type": "R"},
            "datetime": {"officialDate": schedule["officialDate"]},
            "status": deepcopy(schedule["status"]),
            "teams": {
                "away": {"id": 10, "season": 2025, "sport": {"id": 13}},
                "home": {"id": 20, "season": 2025, "sport": {"id": 13}},
            },
        },
        "liveData": {
            "boxscore": boxscore,
            "plays": {
                "allPlays": plays,
                "currentPlay": deepcopy(plays[-1]),
            },
        },
    }
    if feed_mutator is not None:
        feed_mutator(feed)
    payload = raw_feed_payload if raw_feed_payload is not None else json.dumps(feed).encode()
    feed_artifact = store.put(
        source_id="mlb_statsapi",
        payload=payload,
        retrieved_at=_moment(feed_retrieved_at),
        source_revision="portable-ordinary-completion-fixture",
        request_url=f"https://statsapi.mlb.com/api/v1.1/game/{GAME_PK}/feed/live",
        content_type="application/json",
    )
    sources = [{
        "request_scope": {
            "kind": scope_kind,
            "game_pk": GAME_PK,
            "season": 2025,
        },
        "artifact": asdict(feed_artifact),
    }]
    if extra_unbound_source:
        unbound_game_pk = GAME_PK + 1
        unbound_feed = deepcopy(feed)
        unbound_feed["gamePk"] = unbound_game_pk
        unbound_artifact = store.put(
            source_id="mlb_statsapi",
            payload=json.dumps(unbound_feed).encode(),
            retrieved_at=_moment(feed_retrieved_at),
            source_revision="portable-unbound-completion-fixture",
            request_url=(
                f"https://statsapi.mlb.com/api/v1.1/game/{unbound_game_pk}/feed/live"
            ),
            content_type="application/json",
        )
        sources.append({
            "request_scope": {
                "kind": "live_feed_chronology",
                "game_pk": unbound_game_pk,
                "season": 2025,
            },
            "artifact": asdict(unbound_artifact),
        })

    bindings = root / "bindings"
    bindings.mkdir()
    source_policy = bindings / "source-policy.json"
    acquisition_code = bindings / "acquisition.py"
    source_policy.write_text("portable source policy pin\n", encoding="utf-8")
    acquisition_code.write_text("# portable acquisition code pin\n", encoding="utf-8")
    index_value = {
        "schema_version": "milb_feature_chronology_sources_v1",
        "provenance": "real",
        "source_vintage": "retrospective_archived_retrieval",
        "training_ready": False,
        "source_policy": {
            "path": str(source_policy.relative_to(root)),
            "sha256": _sha(source_policy),
        },
        "acquisition_code": {
            "path": str(acquisition_code.relative_to(root)),
            "sha256": _sha(acquisition_code),
        },
        "sources": sources,
    }
    source_index = root / "training/chronology/sources/portable.json"
    source_index.parent.mkdir(parents=True)
    source_index.write_text(
        json.dumps(index_value, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    return _Fixture(
        root,
        snapshot,
        source_index,
        _sha(source_index),
        feed_artifact.payload_sha256,
        source_policy,
    )


def _resolve(fixture: _Fixture):
    return resolve_milb_feature_chronology(
        (fixture.snapshot,), source_indexes=fixture.source_indexes)


def test_public_resolver_admits_hash_bound_ordinary_feed_at_completion(tmp_path: Path):
    fixture = _build_fixture(tmp_path)
    chronology = _resolve(fixture)
    boundary = chronology.for_game(f"game:mlb_statsapi:{GAME_PK}")

    assert boundary.resolution == "actual_completion_instant"
    assert boundary.eligibility_at == _moment("2025-07-10T21:00:00Z")
    assert boundary.lower_bound == boundary.upper_bound == boundary.eligibility_at
    assert boundary.terminal_play_end_at == boundary.eligibility_at
    assert chronology.completion_payload_sha256s == (
        fixture.completion_payload_sha256,
    )
    assert chronology.source_indexes == {
        str(fixture.source_index.resolve()): fixture.source_index_sha256,
    }

    observations = load_player_game_observations(
        fixture.snapshot, kind="batting", chronology=chronology)
    assert observations
    assert build_asof_features(
        observations,
        cutoff=boundary.eligibility_at - timedelta(microseconds=1),
    ) == ()
    assert build_asof_features(observations, cutoff=boundary.eligibility_at)


def test_nonmonotone_ordinary_feed_uses_conservative_authenticated_boundary(
    tmp_path: Path,
):
    fixture = _build_fixture(tmp_path, play_endings=(
        "2025-07-10T20:30:00Z",
        "2025-07-10T20:00:00Z",
    ))
    boundary = _resolve(fixture).for_game(f"game:mlb_statsapi:{GAME_PK}")

    assert boundary.resolution == "source_supported_conservative_boundary"
    assert boundary.eligibility_at == _moment("2025-07-10T20:30:00Z")
    assert boundary.terminal_play_end_at == _moment("2025-07-10T20:00:00Z")
    assert boundary.has_nonmonotone_play_end_times is True


def _mutate_identity_or_counts(feed: dict, attack: str) -> None:
    if attack == "wrong_game":
        feed["gamePk"] = GAME_PK + 1
    elif attack == "wrong_date":
        feed["gameData"]["datetime"]["officialDate"] = "2025-07-11"
    elif attack == "wrong_team":
        feed["gameData"]["teams"]["away"]["id"] = 999
    elif attack == "wrong_count":
        feed["liveData"]["boxscore"]["teams"]["away"]["teamStats"]["batting"][
            "plateAppearances"
        ] += 1


@pytest.mark.parametrize(("attack", "message"), [
    ("wrong_scope", "exact request scope"),
    ("wrong_game", "conflicting game identity"),
    ("wrong_date", "official date conflicts"),
    ("wrong_team", "team is absent from canonical identity"),
    ("wrong_count", "unreconciled away batting plateAppearances"),
])
def test_public_resolver_rejects_wrong_scope_identity_or_counts(
    tmp_path: Path, attack: str, message: str,
):
    fixture = _build_fixture(
        tmp_path,
        scope_kind=("wrong_kind" if attack == "wrong_scope" else "live_feed_chronology"),
        feed_mutator=(
            None if attack == "wrong_scope"
            else lambda feed: _mutate_identity_or_counts(feed, attack)
        ),
    )
    with pytest.raises(ValueError, match=message):
        _resolve(fixture)


def _mutate_play_evidence(feed: dict, attack: str) -> None:
    if attack == "missing":
        feed["liveData"].pop("plays")
    elif attack == "nonterminal":
        feed["gameData"]["status"] = {
            "abstractGameState": "Live",
            "detailedState": "In Progress",
        }
    elif attack == "incomplete":
        feed["liveData"]["plays"]["allPlays"][0]["about"]["isComplete"] = False
    elif attack == "reordered":
        feed["liveData"]["plays"]["allPlays"][1]["about"]["atBatIndex"] = 3


@pytest.mark.parametrize(("attack", "message"), [
    ("malformed", "live feed is malformed"),
    ("missing", "lacks completed play chronology"),
    ("nonterminal", "not terminal Final evidence"),
    ("incomplete", "incomplete or untimed play"),
    ("reordered", "incomplete or reordered"),
])
def test_public_resolver_rejects_malformed_or_incomplete_play_evidence(
    tmp_path: Path, attack: str, message: str,
):
    fixture = _build_fixture(
        tmp_path,
        raw_feed_payload=(b"not-json" if attack == "malformed" else None),
        feed_mutator=(
            None if attack == "malformed"
            else lambda feed: _mutate_play_evidence(feed, attack)
        ),
    )
    with pytest.raises(ValueError, match=message):
        _resolve(fixture)


def _replace_current_terminal_end(feed: dict, value: str) -> None:
    feed["liveData"]["plays"]["currentPlay"]["about"]["endTime"] = value


@pytest.mark.parametrize(("current_end", "message"), [
    (
        "2025-07-10T23:00:00Z",
        "current terminal play follows its authenticated retrieval",
    ),
    (
        "2025-07-10T20:30:00Z",
        "current terminal play endTime conflicts with ordered play history",
    ),
])
def test_public_resolver_rejects_divergent_current_terminal_play_end(
    tmp_path: Path, current_end: str, message: str,
):
    fixture = _build_fixture(
        tmp_path,
        feed_mutator=lambda feed: _replace_current_terminal_end(feed, current_end),
    )
    with pytest.raises(ValueError, match=message):
        _resolve(fixture)


@pytest.mark.parametrize(("fixture_options", "message"), [
    ({
        "play_endings": (
            "2025-07-10T17:00:00Z",
            "2025-07-10T17:30:00Z",
        ),
    }, "schedule start lower bound"),
    ({"feed_retrieved_at": "2025-07-10T20:30:00Z"}, "authenticated retrieval"),
])
def test_public_resolver_rejects_completion_outside_authenticated_time_bounds(
    tmp_path: Path, fixture_options: dict, message: str,
):
    fixture = _build_fixture(tmp_path, **fixture_options)
    with pytest.raises(ValueError, match=message):
        _resolve(fixture)


def test_public_resolver_retains_index_raw_and_source_pin_authentication(tmp_path: Path):
    fixture = _build_fixture(tmp_path)
    assert fixture.source_index is not None
    assert fixture.source_policy is not None

    with pytest.raises(ValueError, match="source index hash differs"):
        resolve_milb_feature_chronology(
            (fixture.snapshot,),
            source_indexes=((fixture.source_index, "0" * 64),),
        )

    attacked = json.loads(fixture.source_index.read_text(encoding="utf-8"))
    attacked["sources"][0]["artifact"]["payload_sha256"] = "0" * 64
    attacked_index = fixture.source_index.with_name("raw-binding-attack.json")
    attacked_index.write_text(json.dumps(attacked, sort_keys=True), encoding="utf-8")
    with pytest.raises(ValueError, match="differs from its immutable sidecar"):
        resolve_milb_feature_chronology(
            (fixture.snapshot,),
            source_indexes=((attacked_index, _sha(attacked_index)),),
        )

    fixture.source_policy.write_text("altered policy\n", encoding="utf-8")
    with pytest.raises(ValueError, match="source_policy binding differs"):
        _resolve(fixture)


def test_public_resolver_rejects_unused_completion_source(tmp_path: Path):
    fixture = _build_fixture(tmp_path, extra_unbound_source=True)
    with pytest.raises(ValueError, match="unbound to a canonical game"):
        _resolve(fixture)


def test_schedule_only_ordinary_and_resumed_boundaries_remain_unchanged(tmp_path: Path):
    ordinary = _resolve(_build_fixture(tmp_path / "ordinary", include_feed=False))
    ordinary_boundary = ordinary.for_game(f"game:mlb_statsapi:{GAME_PK}")
    assert ordinary_boundary.resolution == "source_completion_date_convention"
    assert ordinary_boundary.eligibility_at == _moment("2025-07-10T23:59:59Z")
    assert ordinary_boundary.lower_bound == _moment("2025-07-10T18:00:00Z")
    assert ordinary_boundary.upper_bound == _moment("2025-07-11T00:00:00Z")
    assert ordinary.completion_payload_sha256s == ()
    with pytest.raises(ValueError, match=str(GAME_PK)):
        ordinary.require_supported_cutoff(
            ordinary_boundary.eligibility_at,
            lookback_start=ordinary_boundary.lower_bound,
        )

    resumed = _resolve(_build_fixture(
        tmp_path / "resumed",
        include_feed=False,
        resume_at="2025-07-11T18:00:00Z",
        schedule_retrieved_at="2025-07-12T00:00:00Z",
    ))
    resumed_boundary = resumed.for_game(f"game:mlb_statsapi:{GAME_PK}")
    assert resumed_boundary.resolution == "unresolved_completion_interval"
    assert resumed_boundary.lower_bound == _moment("2025-07-11T18:00:00Z")
    assert resumed_boundary.upper_bound == _moment("2025-07-12T00:00:00Z")
    with pytest.raises(ValueError, match=str(GAME_PK)):
        resumed.require_supported_cutoff(
            resumed_boundary.lower_bound,
            lookback_start=_moment("2025-07-11T00:00:00Z"),
        )


def test_resumed_feed_still_uses_explicit_resumption_lower_bound(tmp_path: Path):
    fixture = _build_fixture(
        tmp_path / "positive",
        resume_at="2025-07-11T18:00:00Z",
        schedule_retrieved_at="2025-07-12T00:00:00Z",
        feed_retrieved_at="2025-07-11T22:00:00Z",
        play_endings=(
            "2025-07-11T20:00:00Z",
            "2025-07-11T21:00:00Z",
        ),
    )
    boundary = _resolve(fixture).for_game(f"game:mlb_statsapi:{GAME_PK}")
    assert boundary.resolution == "actual_completion_instant"
    assert boundary.eligibility_at == _moment("2025-07-11T21:00:00Z")

    too_early = _build_fixture(
        tmp_path / "too-early",
        resume_at="2025-07-11T18:00:00Z",
        schedule_retrieved_at="2025-07-12T00:00:00Z",
        feed_retrieved_at="2025-07-11T22:00:00Z",
        play_endings=(
            "2025-07-11T17:00:00Z",
            "2025-07-11T17:30:00Z",
        ),
    )
    with pytest.raises(ValueError, match="resumption lower bound"):
        _resolve(too_early)
