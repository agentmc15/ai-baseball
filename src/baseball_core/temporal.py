"""Point-in-time evidence selection without backdating unknown information."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Callable, Iterable, Mapping, Sequence, TypeVar

from .contracts import require_utc

T = TypeVar("T")


class AsOfMode(StrEnum):
    STRICT_AS_ISSUED = "strict_as_issued"
    RETROSPECTIVE = "retrospective"


def eligible_at(
    *,
    effective_at: datetime,
    available_at: datetime | None,
    retrieved_at: datetime,
    cutoff: datetime,
    mode: AsOfMode = AsOfMode.STRICT_AS_ISSUED,
    snapshot_cutoff: datetime | None = None,
) -> bool:
    if not isinstance(mode, AsOfMode):
        raise TypeError("mode must be an AsOfMode")
    cutoff = require_utc(cutoff, "cutoff")
    effective_at = require_utc(effective_at, "effective_at")
    retrieved_at = require_utc(retrieved_at, "retrieved_at")
    if effective_at > cutoff:
        return False
    if mode is AsOfMode.STRICT_AS_ISSUED:
        return available_at is not None and require_utc(available_at, "available_at") <= cutoff
    if snapshot_cutoff is None:
        raise ValueError("retrospective selection requires snapshot_cutoff")
    # Historical event eligibility and archive acquisition are separate clocks.
    return retrieved_at <= require_utc(snapshot_cutoff, "snapshot_cutoff")


def select_as_of(
    records: Iterable[T],
    cutoff: datetime,
    *,
    key: Callable[[T], Any],
    effective_at: Callable[[T], datetime],
    available_at: Callable[[T], datetime | None],
    retrieved_at: Callable[[T], datetime],
    revision: Callable[[T], str],
    source: Callable[[T], str] | None = None,
    source_precedence: Sequence[str] = (),
    mode: AsOfMode = AsOfMode.STRICT_AS_ISSUED,
    snapshot_cutoff: datetime | None = None,
) -> list[T]:
    """Choose one eligible revision per key while retaining deterministic policy.

    Source precedence wins across providers.  Inside that provider, the latest
    available/retrieved revision wins; revision text is only a deterministic tie-break.
    """
    if not isinstance(mode, AsOfMode):
        raise TypeError("mode must be an AsOfMode")
    if mode is AsOfMode.RETROSPECTIVE and snapshot_cutoff is None:
        raise ValueError("retrospective selection requires snapshot_cutoff")
    cutoff = require_utc(cutoff, "cutoff")
    ranks = {source_id: rank for rank, source_id in enumerate(source_precedence)}
    grouped: dict[Any, list[T]] = {}
    for record in records:
        if eligible_at(
            effective_at=effective_at(record),
            available_at=available_at(record),
            retrieved_at=retrieved_at(record),
            cutoff=cutoff,
            mode=mode,
            snapshot_cutoff=snapshot_cutoff,
        ):
            grouped.setdefault(key(record), []).append(record)

    selected: list[T] = []
    for group_key in sorted(grouped, key=lambda value: repr(value)):
        candidates = grouped[group_key]
        if source is not None and source_precedence:
            best_rank = min(ranks.get(source(row), len(ranks)) for row in candidates)
            candidates = [row for row in candidates if ranks.get(source(row), len(ranks)) == best_rank]
        selected.append(
            max(
                candidates,
                key=lambda row: (
                    available_at(row) or datetime.min.replace(tzinfo=cutoff.tzinfo),
                    retrieved_at(row),
                    revision(row),
                ),
            )
        )
    return selected


def select_mapping_as_of(
    records: Iterable[Mapping[str, Any]],
    cutoff: datetime,
    *,
    key_fields: Sequence[str],
    source_precedence: Sequence[str] = (),
    mode: AsOfMode = AsOfMode.STRICT_AS_ISSUED,
    snapshot_cutoff: datetime | None = None,
) -> list[Mapping[str, Any]]:
    return select_as_of(
        records,
        cutoff,
        key=lambda row: tuple(row[field] for field in key_fields),
        effective_at=lambda row: row["effective_at"],
        available_at=lambda row: row.get("available_at"),
        retrieved_at=lambda row: row["retrieved_at"],
        revision=lambda row: str(row["source_revision"]),
        source=lambda row: str(row["source_id"]),
        source_precedence=source_precedence,
        mode=mode,
        snapshot_cutoff=snapshot_cutoff,
    )


def label_is_mature(
    target_end: datetime,
    follow_up_complete_through: datetime | None,
    fit_cutoff: datetime,
) -> bool:
    if follow_up_complete_through is None:
        return False
    end = require_utc(target_end, "target_end")
    follow_up = require_utc(follow_up_complete_through, "follow_up_complete_through")
    fit = require_utc(fit_cutoff, "fit_cutoff")
    return end <= fit and follow_up >= end
