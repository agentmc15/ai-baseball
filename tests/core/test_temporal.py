from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from baseball_core.temporal import AsOfMode, eligible_at, label_is_mature, select_mapping_as_of


ROOT = Path(__file__).resolve().parents[2]


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def test_independent_temporal_fixture_matches_strict_contract() -> None:
    fixture = json.loads((ROOT / "tests/fixtures/baseball/synthetic/temporal.json").read_text())
    cutoff = _dt(fixture["feature_cutoff"])
    for row in fixture["observations"]:
        assert eligible_at(
            effective_at=_dt(row["event_at"]),
            available_at=None if row["available_at"] is None else _dt(row["available_at"]),
            retrieved_at=_dt(row["retrieved_at"]),
            cutoff=cutoff,
        ) is row["expected_eligible"]


def test_revision_selector_preserves_as_issued_history_and_source_precedence() -> None:
    records = [
        {"id": "x", "source_id": "primary", "source_revision": "1", "effective_at": _dt("2024-01-01T00:00:00Z"), "available_at": _dt("2024-01-02T00:00:00Z"), "retrieved_at": _dt("2024-01-02T01:00:00Z"), "value": 1},
        {"id": "x", "source_id": "primary", "source_revision": "2", "effective_at": _dt("2024-01-01T00:00:00Z"), "available_at": _dt("2024-01-05T00:00:00Z"), "retrieved_at": _dt("2024-01-05T01:00:00Z"), "value": 2},
        {"id": "x", "source_id": "secondary", "source_revision": "9", "effective_at": _dt("2024-01-01T00:00:00Z"), "available_at": _dt("2024-01-02T00:00:00Z"), "retrieved_at": _dt("2024-01-02T01:00:00Z"), "value": 99},
    ]
    old = select_mapping_as_of(records, _dt("2024-01-03T00:00:00Z"), key_fields=["id"], source_precedence=["primary", "secondary"])
    new = select_mapping_as_of(records, _dt("2024-01-06T00:00:00Z"), key_fields=["id"], source_precedence=["primary", "secondary"])
    assert [row["value"] for row in old] == [1]
    assert [row["value"] for row in new] == [2]


def test_unknown_availability_never_backdates_but_retrospective_is_explicit() -> None:
    effective = _dt("2020-01-01T00:00:00Z")
    retrieved = _dt("2026-01-01T00:00:00Z")
    decision = _dt("2020-12-31T00:00:00Z")
    snapshot = _dt("2026-06-01T00:00:00Z")
    assert not eligible_at(effective_at=effective, available_at=None, retrieved_at=retrieved, cutoff=decision)
    assert eligible_at(
        effective_at=effective,
        available_at=None,
        retrieved_at=retrieved,
        cutoff=decision,
        mode=AsOfMode.RETROSPECTIVE,
        snapshot_cutoff=snapshot,
    )
    assert not eligible_at(
        effective_at=_dt("2021-01-01T00:00:00Z"),
        available_at=None,
        retrieved_at=retrieved,
        cutoff=decision,
        mode=AsOfMode.RETROSPECTIVE,
        snapshot_cutoff=snapshot,
    )
    assert not eligible_at(
        effective_at=effective,
        available_at=None,
        retrieved_at=_dt("2026-07-01T00:00:00Z"),
        cutoff=decision,
        mode=AsOfMode.RETROSPECTIVE,
        snapshot_cutoff=snapshot,
    )


def test_retrospective_requires_snapshot_and_mode_must_be_typed() -> None:
    arguments = {
        "effective_at": _dt("2020-01-01T00:00:00Z"),
        "available_at": None,
        "retrieved_at": _dt("2026-01-01T00:00:00Z"),
        "cutoff": _dt("2020-12-31T00:00:00Z"),
    }
    with pytest.raises(ValueError, match="snapshot_cutoff"):
        eligible_at(**arguments, mode=AsOfMode.RETROSPECTIVE)
    with pytest.raises(TypeError, match="AsOfMode"):
        eligible_at(**arguments, mode="retrospective")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="AsOfMode"):
        select_mapping_as_of([], arguments["cutoff"], key_fields=["id"], mode="strict_as_issued")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="snapshot_cutoff"):
        select_mapping_as_of([], arguments["cutoff"], key_fields=["id"], mode=AsOfMode.RETROSPECTIVE)


def test_strict_unknown_publication_is_not_rescued_by_later_snapshot() -> None:
    assert not eligible_at(
        effective_at=_dt("2020-01-01T00:00:00Z"),
        available_at=None,
        retrieved_at=_dt("2026-01-01T00:00:00Z"),
        cutoff=_dt("2020-12-31T00:00:00Z"),
        snapshot_cutoff=_dt("2026-06-01T00:00:00Z"),
    )


def test_label_maturity_requires_complete_followup() -> None:
    end = _dt("2024-12-31T00:00:00Z")
    cutoff = _dt("2025-01-02T00:00:00Z")
    assert label_is_mature(end, cutoff, cutoff)
    assert not label_is_mature(end, None, cutoff)
