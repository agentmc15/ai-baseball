"""Focused proof for the T18 MiLB completion-chronology prerequisite."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

import pytest

from baseball_core.milb_replay_compatibility import (
    PINNED_LEGACY_MANIFEST_SHA256S,
    milb_normalizer_sha256,
    replay_compatibility_sha256,
)
from baseball_forecast.chronology import resolve_milb_feature_chronology
from baseball_forecast.features import build_asof_features
from baseball_forecast.snapshot_inputs import load_player_game_observations


ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "var/mlb-platform/milb/snapshots/milb-2025-2025-4e934fbfbaba9e63"
PARTIAL_SOURCE_INDEX = (ROOT / "var/mlb-platform/training/chronology/sources/"
                        "95220a17d29e71414ad1591e99c4118957ed800781267c18b1586cc1c1ef12b9.json")
SOURCE_INDEX = (ROOT / "var/mlb-platform/training/chronology/sources/"
                "04cee5cf97e932abd5ed9f39640ee0b985fcf48e6b45ecd1a20ce452a66edc88.json")
UTC = timezone.utc


def moment(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def actual_chronology():
    if not SNAPSHOT.exists() or not SOURCE_INDEX.exists():
        pytest.skip("bounded real chronology evidence is not present")
    return resolve_milb_feature_chronology(
        (SNAPSHOT,),
        source_indexes=((SOURCE_INDEX, hashlib.sha256(SOURCE_INDEX.read_bytes()).hexdigest()),),
    )


def game_rows(game_pk: str, chronology):
    return tuple(row for row in load_player_game_observations(
        SNAPSHOT, kind="batting", chronology=chronology)
                 if row.observation_id.startswith(f"batting:game:mlb_statsapi:{game_pk}:"))


def test_actual_781382_attack_rejects_all_86_pa_until_terminal_play():
    chronology = actual_chronology()
    assert chronology.normalizer_sha256 == milb_normalizer_sha256()
    assert chronology.replay_compatibility_sha256 == replay_compatibility_sha256()
    assert chronology.legacy_compatibility_manifest_sha256s == (
        PINNED_LEGACY_MANIFEST_SHA256S[SNAPSHOT.name],
    )
    assert chronology.binding.normalizer_sha256 == chronology.normalizer_sha256
    assert (
        chronology.binding.replay_compatibility_sha256
        == chronology.replay_compatibility_sha256
    )
    boundary = next(row for row in chronology.games if row.source_game_id == "781382")
    assert boundary.resolution == "actual_completion_instant"
    assert boundary.eligibility_at == moment("2025-04-06T16:32:12.531Z")
    rows = game_rows("781382", chronology)
    assert len(rows) == 19 and sum(row.values["plate_appearances"] for row in rows) == 86
    assert build_asof_features(rows, cutoff=moment("2025-04-05T23:59:59Z")) == ()
    admitted = build_asof_features(rows, cutoff=boundary.eligibility_at)
    assert sum(row.features["batting_plate_appearances"] for row in admitted) == 86


def test_ordinary_date_convention_cannot_precede_known_utc_start():
    chronology = actual_chronology()
    boundary = next(row for row in chronology.games if row.source_game_id == "780034")
    assert boundary.official_date.isoformat() == "2025-04-01"
    assert boundary.resolution == "source_completion_date_convention"
    assert boundary.eligibility_at == moment("2025-04-02T23:59:59Z")
    rows = game_rows("780034", chronology)
    assert len(rows) == 19 and sum(row.values["plate_appearances"] for row in rows) == 67
    assert build_asof_features(rows, cutoff=moment("2025-04-01T23:59:59Z")) == ()
    with pytest.raises(ValueError, match="780034"):
        chronology.require_supported_cutoff(
            boundary.eligibility_at, lookback_start=moment("2022-04-03T23:59:59Z"))
    admitted = build_asof_features(rows, cutoff=boundary.eligibility_at)
    assert sum(row.features["batting_plate_appearances"] for row in admitted) == 67


def test_all_nine_resumed_controls_have_supported_conservative_boundaries():
    chronology = actual_chronology()
    expected = {
        "779873": ("2025-04-23T23:41:42.733Z", "actual_completion_instant"),
        "781382": ("2025-04-06T16:32:12.531Z", "actual_completion_instant"),
        "782094": ("2025-04-27T18:51:51.927Z", "actual_completion_instant"),
        "782577": ("2025-04-25T22:26:02.980Z", "actual_completion_instant"),
        "784555": ("2025-04-12T20:54:43.759Z",
                   "source_supported_conservative_boundary"),
        "784683": ("2025-04-19T18:53:20.673Z", "actual_completion_instant"),
        "784947": ("2025-04-20T01:04:58Z",
                   "source_supported_conservative_boundary"),
        "785407": ("2025-05-21T03:05:05.175Z", "actual_completion_instant"),
        "788366": ("2025-04-28T03:03:20Z",
                   "source_supported_conservative_boundary"),
    }
    assert not [row for row in chronology.games
                if row.resolution == "unresolved_completion_interval"]
    for game_pk, (completion, resolution) in expected.items():
        boundary = next(row for row in chronology.games if row.source_game_id == game_pk)
        assert boundary.resolution == resolution
        assert boundary.eligibility_at == moment(completion)
        assert boundary.has_nonmonotone_play_end_times == (
            resolution == "source_supported_conservative_boundary")
        assert boundary.terminal_play_end_at is not None
        rows = game_rows(game_pk, chronology)
        assert rows
        assert build_asof_features(rows, cutoff=boundary.eligibility_at)
        assert build_asof_features(
            rows, cutoff=boundary.eligibility_at - timedelta(microseconds=1)) == ()
    assert next(row for row in chronology.games if row.source_game_id == "784947").terminal_play_end_at == moment(
        "2025-04-19T23:46:53.748Z")
    assert next(row for row in chronology.games if row.source_game_id == "788366").terminal_play_end_at == moment(
        "2025-04-27T22:38:38.204Z")


def test_partial_three_feed_binding_preserves_six_unresolved_intervals():
    if not SNAPSHOT.exists() or not PARTIAL_SOURCE_INDEX.exists():
        pytest.skip("bounded real chronology evidence is not present")
    chronology = resolve_milb_feature_chronology((SNAPSHOT,), source_indexes=((
        PARTIAL_SOURCE_INDEX,
        hashlib.sha256(PARTIAL_SOURCE_INDEX.read_bytes()).hexdigest(),
    ),))
    unresolved = [row for row in chronology.games
                  if row.resolution == "unresolved_completion_interval"]
    assert {row.source_game_id for row in unresolved} == {
        "782094", "782577", "784555", "784683", "784947", "788366",
    }
    for boundary in unresolved:
        with pytest.raises(ValueError, match=boundary.source_game_id):
            chronology.require_supported_cutoff(
                boundary.lower_bound,
                lookback_start=boundary.lower_bound - timedelta(days=1095),
            )


def test_resume_time_alone_remains_an_unresolved_interval_and_blocks_inside_it():
    if not SNAPSHOT.exists():
        pytest.skip("bounded real chronology evidence is not present")
    chronology = resolve_milb_feature_chronology((SNAPSHOT,))
    boundary = next(row for row in chronology.games if row.source_game_id == "781382")
    assert boundary.resolution == "unresolved_completion_interval"
    assert boundary.lower_bound == moment("2025-04-06T16:15:00Z")
    assert boundary.eligibility_at == boundary.upper_bound
    with pytest.raises(ValueError, match="781382"):
        chronology.require_supported_cutoff(
            boundary.lower_bound, lookback_start=moment("2025-04-06T00:00:00Z"))


def test_milb_loader_cannot_bypass_bound_chronology():
    if not SNAPSHOT.exists():
        pytest.skip("bounded real chronology evidence is not present")
    with pytest.raises(ValueError, match="require bound feature chronology"):
        load_player_game_observations(SNAPSHOT, kind="batting")


@pytest.mark.parametrize("attack", ["rehashed_identity", "raw_binding"])
def test_rehashed_or_raw_mismatched_completion_sources_reject(tmp_path: Path, attack: str):
    if not SNAPSHOT.exists() or not SOURCE_INDEX.exists():
        pytest.skip("bounded real chronology evidence is not present")
    value = json.loads(SOURCE_INDEX.read_text(encoding="utf-8"))
    if attack == "rehashed_identity":
        value["sources"][0]["request_scope"]["game_pk"] = 781383
    else:
        value["sources"][0]["artifact"]["payload_sha256"] = "b" * 64
    altered = tmp_path / "chronology-sources.json"
    altered.write_text(json.dumps(value, sort_keys=True), encoding="utf-8")
    with pytest.raises(ValueError, match="chronology"):
        resolve_milb_feature_chronology(
            (SNAPSHOT,),
            source_indexes=((altered, hashlib.sha256(altered.read_bytes()).hexdigest()),),
        )
