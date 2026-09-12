from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from types import SimpleNamespace

import pytest

from baseball_core.storage import RawArtifact
from baseball_core.tracking import (
    TruncatedStatcastPayload,
    merge_statcast_batches,
    normalize_statcast_csv,
    reconcile_tracking_with_canonical,
)
from mlb_engine.statcast import fetch_statcast_adaptively


HEADER = (
    "game_pk,game_date,at_bat_number,pitch_number,pitcher,batter,sv_id,type,description,events,"
    "release_speed,plate_x,plate_z,sz_top,sz_bot,launch_speed,launch_speed_is_estimated,"
    "launch_angle,bat_speed,pitcher_days_until_next_game\n"
)


def csv_row(
    *, game_date: str = "2025-07-10", at_bat: str = "1", pitch: str = "1",
    plate_x: str = "0.2", launch_speed: str = "", estimated: str = "", bat_speed: str = "",
) -> bytes:
    row = (
        f"777001,{game_date},{at_bat},{pitch},101,202,not-unique,X,hit_into_play,single,"
        f"95.2,{plate_x},2.4,3.5,1.5,{launch_speed},{estimated},18,{bat_speed},4\n"
    )
    return (HEADER + row).encode()


def normalize(payload: bytes, *, artifact: str = "raw/a.json"):
    return normalize_statcast_csv(
        payload,
        source_id="baseball_savant_mlb",
        level="MLB",
        source_revision="sha256:test",
        raw_artifact=artifact,
        expected_start=date(2025, 7, 10),
        expected_end=date(2025, 7, 10),
        expected_season=2025,
    )


def test_duplicate_club_fetches_yield_one_pitch_and_sv_id_is_not_a_key() -> None:
    left = normalize(csv_row(), artifact="raw/club-a.json")
    right = normalize(csv_row(), artifact="raw/club-b.json")
    merged = merge_statcast_batches([left, right])
    assert len(merged.pitches) == 1
    assert merged.pitches[0]["source_sv_id"] == "not-unique"
    assert merged.pitches[0]["raw_artifacts"] == ["raw/club-a.json", "raw/club-b.json"]
    assert len({(row["game_id"], row["plate_appearance_id"], row["pitch_number"])
                for row in merged.pitches}) == 1


def test_missing_number_is_quarantined_and_conflicting_key_is_not_admitted() -> None:
    missing = normalize(csv_row(at_bat=""))
    assert not missing.pitches
    assert missing.quarantine[0]["reason"] == "missing_or_invalid_source_key"
    left = normalize(csv_row(plate_x="0.2"), artifact="raw/a.json")
    right = normalize(csv_row(plate_x="0.7"), artifact="raw/b.json")
    merged = merge_statcast_batches([left, right])
    assert not merged.pitches
    assert any(row["reason"].startswith("conflicting_duplicate") for row in merged.quarantine)


def test_nonnumeric_tracking_value_is_missing_and_quarantined() -> None:
    batch = normalize(csv_row(plate_x="not-a-number"))
    plate_x = next(row for row in batch.observations if row["metric"] == "plate_x")
    assert plate_x["value"] is None
    assert plate_x["missingness"] == "missing"
    assert plate_x["measurement_status"] is None
    assert any(row["reason"] == "invalid_tracking_value" for row in batch.quarantine)


def test_truncated_payload_is_rejected_not_accepted_as_a_smaller_total() -> None:
    with pytest.raises(TruncatedStatcastPayload, match="fields"):
        normalize(csv_row()[:-20])


@dataclass
class _AdaptiveClient:
    calls: list[tuple[date, date]]

    def fetch(self, *, start: date, end: date, team_code: str | None = None):
        self.calls.append((start, end))
        payload = csv_row(game_date=start.isoformat())
        if start != end:
            payload = payload[:-20]
        artifact = RawArtifact(
            source_id="baseball_savant_mlb",
            payload_sha256="a" * 64,
            payload_path="raw/payload",
            metadata_path=f"raw/{start}-{end}.json",
            retrieved_at="2026-09-05T00:00:00Z",
            source_revision=f"rev:{start}:{end}",
            byte_count=len(payload),
            content_type="text/csv",
            request_url="https://baseballsavant.mlb.com/statcast_search/csv",
        )
        return SimpleNamespace(artifact=artifact, payload=payload)


def test_large_truncated_request_is_bisected_into_complete_days() -> None:
    client = _AdaptiveClient([])
    results = fetch_statcast_adaptively(
        client, start=date(2025, 7, 10), end=date(2025, 7, 11)
    )
    assert client.calls == [
        (date(2025, 7, 10), date(2025, 7, 11)),
        (date(2025, 7, 10), date(2025, 7, 10)),
        (date(2025, 7, 11), date(2025, 7, 11)),
    ]
    assert len(results) == 2


def test_pa_number_crosswalk_requires_complete_identity_corroboration() -> None:
    batch = normalize(csv_row(at_bat="1"))
    game_id = "game:mlb_statsapi:777001"
    reports, crosswalk = reconcile_tracking_with_canonical(
        batch,
        canonical_games=[{"source_game_id": "777001", "game_id": game_id}],
        canonical_plate_appearances=[{
            "game_id": game_id,
            "plate_appearance_id": "0",
            "person_id": batch.pitches[0]["batter_person_id"],
            "pitcher_person_id": batch.pitches[0]["pitcher_person_id"],
        }],
    )
    assert reports[-1]["status"] == "matched"
    assert crosswalk[0]["numbering_offset"] == -1
    assert batch.pitches[0]["plate_appearance_id"] == "savant:1"


def test_reconciliation_reports_wholly_missing_expected_game_and_zero_counts() -> None:
    batch = normalize(csv_row())
    reports, _ = reconcile_tracking_with_canonical(
        batch,
        canonical_games=[
            {"source_game_id": "777001", "game_id": "game:mlb_statsapi:777001"},
            {"source_game_id": "777002", "game_id": "game:mlb_statsapi:777002"},
            {"source_game_id": "unrelated", "game_id": "game:mlb_statsapi:unrelated"},
        ],
        expected_totals={"777002": {"pitch_count": 4, "plate_appearance_count": 1}},
        expected_game_ids=["777001", "777002"],
    )
    missing = [row for row in reports if row["source_game_id"] == "777002"]
    assert {row["status"] for row in missing} == {"count_mismatch", "missing_game"}
    assert {row.get("observed") for row in missing if row["status"] == "count_mismatch"} == {0}
    assert not any(row["source_game_id"] == "unrelated" for row in reports)


def test_reconciliation_preserves_explicit_zero_eligible_proof() -> None:
    reports, crosswalk = reconcile_tracking_with_canonical(
        normalize(csv_row()),
        expected_totals={"777099": {"pitch_count": 0, "plate_appearance_count": 0}},
        expected_game_ids=["777099"],
    )
    assert not crosswalk
    assert {row["status"] for row in reports if row["source_game_id"] == "777099"} == {
        "zero_eligible"
    }
