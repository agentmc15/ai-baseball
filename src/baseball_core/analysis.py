"""Evidence-aware descriptive aggregation over canonical player-game rows."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Iterable, Mapping

from .metrics import (
    BATting_FIELDS, PITCHING_FIELDS, aggregate_counts, batting_rates,
    outs_to_innings, pitching_rates, safe_rate,
)


DESCRIPTIVE_DISCLAIMER = (
    "Observed descriptive results only; differences do not establish prediction or causation."
)


@dataclass(frozen=True)
class SplitSpec:
    seasons: tuple[int, ...] = ()
    start_date: date | None = None
    end_date: date | None = None
    home_away: str | None = None
    batter_hand: str | None = None
    pitcher_hand: str | None = None
    levels: tuple[str, ...] = ()
    positions: tuple[str, ...] = ()
    roles: tuple[str, ...] = ()
    opponent_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date cannot follow end_date")
        if self.home_away not in {None, "home", "away"}:
            raise ValueError("home_away must be home or away")


@dataclass(frozen=True)
class Coverage:
    eligible: int
    observed: int
    status: str
    reason: str


@dataclass(frozen=True)
class DescriptiveSummary:
    kind: str
    counts: Mapping[str, int | None]
    rates: Mapping[str, float | None]
    coverage: Coverage
    scope: SplitSpec
    provider_metrics: tuple[object, ...] = ()
    local_metrics: tuple[object, ...] = ()
    unavailable_families: Mapping[str, str] = field(default_factory=dict)
    disclaimer: str = DESCRIPTIVE_DISCLAIMER


def _date(value: object) -> date | None:
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value:
        return date.fromisoformat(value[:10])
    return None


def _matches(row: Mapping[str, object], split: SplitSpec) -> bool:
    season = row.get("season")
    if split.seasons:
        if season is None or int(season) not in split.seasons:
            return False
    played = _date(row.get("official_date"))
    if split.start_date and (played is None or played < split.start_date):
        return False
    if split.end_date and (played is None or played > split.end_date):
        return False
    scalar_filters = (
        (split.home_away, "home_away"), (split.batter_hand, "bat_side"),
        (split.pitcher_hand, "pitch_hand"),
    )
    if any(wanted is not None and row.get(key) != wanted for wanted, key in scalar_filters):
        return False
    multi_filters = (
        (split.levels, "level_id"), (split.positions, "position"),
        (split.roles, "role"), (split.opponent_ids, "opponent_id"),
    )
    return all(not wanted or row.get(key) in wanted for wanted, key in multi_filters)


def _missing_context(rows: tuple[Mapping[str, object], ...], split: SplitSpec) -> str | None:
    required = []
    if split.seasons: required.append("season")
    if split.start_date or split.end_date: required.append("official_date")
    if split.home_away: required.append("home_away")
    if split.batter_hand: required.append("bat_side")
    if split.pitcher_hand: required.append("pitch_hand")
    if split.levels: required.append("level_id")
    if split.positions: required.append("position")
    if split.roles: required.append("role")
    if split.opponent_ids: required.append("opponent_id")
    absent = [key for key in required if rows and all(row.get(key) is None for row in rows)]
    return None if not absent else "context_unavailable:" + ",".join(absent)


def _coverage(rows: tuple[Mapping[str, object], ...], selected: tuple[Mapping[str, object], ...],
              split: SplitSpec, missing: str | None) -> Coverage:
    if missing:
        return Coverage(len(rows), 0, "unavailable", missing)
    required = []
    if split.seasons: required.append("season")
    if split.start_date or split.end_date: required.append("official_date")
    if split.home_away: required.append("home_away")
    if split.batter_hand: required.append("bat_side")
    if split.pitcher_hand: required.append("pitch_hand")
    if split.levels: required.append("level_id")
    if split.positions: required.append("position")
    if split.roles: required.append("role")
    if split.opponent_ids: required.append("opponent_id")
    incomplete = sum(any(row.get(key) is None for key in required) for row in rows)
    return Coverage(
        len(rows), len(selected), "partial" if incomplete else "observed",
        f"partial_context:{incomplete}_of_{len(rows)}" if incomplete else "canonical_rows",
    )


def summarize_batting(rows: Iterable[Mapping[str, object]], split: SplitSpec = SplitSpec()) -> DescriptiveSummary:
    rows = tuple(rows)
    missing = _missing_context(rows, split)
    selected = () if missing else tuple(row for row in rows if _matches(row, split))
    optional = tuple(dict.fromkeys((*BATting_FIELDS, "hit_by_pitch", "intentional_walks", "catcher_interference")))
    counts = aggregate_counts(selected, (*BATting_FIELDS, *optional), nullable_fields=optional)
    return DescriptiveSummary(
        kind="batting", counts=counts, rates=batting_rates(counts), scope=split,
        coverage=_coverage(rows, selected, split, missing),
        unavailable_families={
            **({"obp": "hit_by_pitch count unavailable", "woba": "HBP/IBB counts or named weights unavailable"}
               if counts["hit_by_pitch"] is None or counts["intentional_walks"] is None else {}),
        },
    )


def summarize_pitching(rows: Iterable[Mapping[str, object]], split: SplitSpec = SplitSpec()) -> DescriptiveSummary:
    rows = tuple(rows)
    missing = _missing_context(rows, split)
    selected = () if missing else tuple(row for row in rows if _matches(row, split))
    counts = aggregate_counts(selected, PITCHING_FIELDS, nullable_fields=PITCHING_FIELDS)
    rates = pitching_rates(counts)
    rates["innings_display"] = None if counts["outs"] is None else outs_to_innings(int(counts["outs"]))
    return DescriptiveSummary(
        kind="pitching", counts=counts, rates=rates, scope=split,
        coverage=_coverage(rows, selected, split, missing),
    )


def summarize_running(rows: Iterable[Mapping[str, object]], split: SplitSpec = SplitSpec()) -> DescriptiveSummary:
    rows = tuple(rows)
    batting = summarize_batting(rows, split)
    counts = {key: batting.counts[key] for key in ("stolen_bases", "caught_stealing")}
    missing_fields = [key for key, value in counts.items() if value is None]
    selected = tuple(row for row in rows if _matches(row, split))
    complete = tuple(
        row for row in selected
        if row.get("stolen_bases") is not None and row.get("caught_stealing") is not None
    )
    coverage = batting.coverage
    unavailable: dict[str, str] = {}
    if missing_fields:
        rates = {"stolen_base_success_rate": None}
        reason = (
            "missing running counts: " + ", ".join(missing_fields)
            + f"; {len(complete)} of {len(selected)} selected rows complete"
        )
        unavailable["stolen_base_success_rate"] = reason
        if coverage.status != "unavailable":
            coverage = Coverage(coverage.eligible, len(complete), "partial", reason)
    else:
        attempts = int(counts["stolen_bases"]) + int(counts["caught_stealing"])
        rates = {
            "stolen_base_success_rate": safe_rate(counts["stolen_bases"], attempts)
        }
        if attempts == 0:
            unavailable["stolen_base_success_rate"] = "zero stolen-base attempts"
    return DescriptiveSummary(
        "running", counts, rates, coverage, split,
        unavailable_families=unavailable,
    )


def summarize_fielding(rows: Iterable[Mapping[str, object]], split: SplitSpec = SplitSpec()) -> DescriptiveSummary:
    rows = tuple(rows)
    missing = _missing_context(rows, split)
    selected = () if missing else tuple(row for row in rows if _matches(row, split))
    fields = ("putouts", "assists", "errors", "double_plays")
    counts = aggregate_counts(selected, fields)
    chances = int(counts["putouts"]) + int(counts["assists"]) + int(counts["errors"])
    rates = {"fielding_percentage": safe_rate(int(counts["putouts"]) + int(counts["assists"]), chances)}
    return DescriptiveSummary(
        "fielding", counts, rates,
        _coverage(rows, selected, split, missing), split,
    )


def summarize_catching(rows: Iterable[Mapping[str, object]], split: SplitSpec = SplitSpec()) -> DescriptiveSummary:
    rows = tuple(rows)
    missing = _missing_context(rows, split)
    selected = () if missing else tuple(row for row in rows if _matches(row, split))
    fields = ("stolen_bases_allowed", "caught_stealing", "passed_balls", "wild_pitches", "catcher_interference")
    counts = aggregate_counts(selected, fields)
    attempts = int(counts["stolen_bases_allowed"]) + int(counts["caught_stealing"])
    rates = {"caught_stealing_rate": safe_rate(counts["caught_stealing"], attempts)}
    return DescriptiveSummary(
        "catching", counts, rates,
        _coverage(rows, selected, split, missing), split,
    )


def unavailable_summary(kind: str, reason: str, split: SplitSpec = SplitSpec()) -> DescriptiveSummary:
    return DescriptiveSummary(
        kind, {}, {}, Coverage(0, 0, "structurally_unavailable", reason), split,
        unavailable_families={kind: reason},
    )
