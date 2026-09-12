"""Count-first baseball arithmetic shared by MLB and MiLB analysis.

Rates in this module are always derived after primitive counts are added.  A
missing denominator is represented by ``None``; it is never coerced to zero.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Iterable, Mapping


BATting_FIELDS = (
    "plate_appearances", "at_bats", "runs", "hits", "doubles", "triples",
    "home_runs", "rbi", "base_on_balls", "strike_outs", "stolen_bases",
    "caught_stealing", "sac_flies", "sac_bunts", "total_bases",
)
PITCHING_FIELDS = (
    "outs", "batters_faced", "hits", "runs", "earned_runs",
    "base_on_balls", "strike_outs", "home_runs",
)


def safe_rate(numerator: int | float | None, denominator: int | float | None) -> float | None:
    """Divide observed values, returning null for absent or zero exposure."""
    if numerator is None or denominator is None or denominator == 0:
        return None
    return float(numerator) / float(denominator)


def aggregate_counts(
    rows: Iterable[Mapping[str, object]],
    fields: Iterable[str],
    *,
    nullable_fields: Iterable[str] = (),
) -> dict[str, int | None]:
    """Add primitive counts, propagating missing optional counts.

    Required fields must be non-negative integers.  An optional count is null
    when any admitted row lacks it, which prevents partial HBP/IBB data from
    producing a deceptively complete denominator.
    """
    rows = tuple(rows)
    nullable = set(nullable_fields)
    result: dict[str, int | None] = {}
    for field in fields:
        values = [row.get(field) for row in rows]
        for value in values:
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError(f"{field} must be a non-negative integer count")
        if field in nullable and any(value is None for value in values):
            result[field] = None
            continue
        total = 0
        for value in values:
            if type(value) is not int or value < 0:
                raise ValueError(f"{field} must be a non-negative integer count")
            total += value
        result[field] = total
    return result


def innings_to_outs(notation: str) -> int:
    """Convert baseball innings notation (for example ``5.2``) to outs."""
    if not isinstance(notation, str):
        raise TypeError("innings notation must be a string, never a decimal")
    whole, dot, remainder = notation.partition(".")
    if dot != "." or not whole.isdigit() or remainder not in {"0", "1", "2"}:
        raise ValueError(f"invalid baseball innings notation: {notation!r}")
    return int(whole) * 3 + int(remainder)


def outs_to_innings(outs: int) -> str:
    """Render integer outs as baseball innings notation for display only."""
    if type(outs) is not int or outs < 0:
        raise ValueError("outs must be a non-negative integer")
    return f"{outs // 3}.{outs % 3}"


# StatsAPI/Retrosheet-style terminal batter outcomes. Runner-only events are
# deliberately absent because they are not plate appearances.
_PA_OUTCOMES: dict[str, dict[str, int]] = {
    "single": {"at_bats": 1, "hits": 1, "singles": 1, "total_bases": 1},
    "double": {"at_bats": 1, "hits": 1, "doubles": 1, "total_bases": 2},
    "triple": {"at_bats": 1, "hits": 1, "triples": 1, "total_bases": 3},
    "home_run": {"at_bats": 1, "hits": 1, "home_runs": 1, "total_bases": 4},
    "walk": {"base_on_balls": 1},
    "intent_walk": {"base_on_balls": 1, "intentional_walks": 1},
    "hit_by_pitch": {"hit_by_pitch": 1},
    "strikeout": {"at_bats": 1, "strike_outs": 1},
    "strikeout_double_play": {"at_bats": 1, "strike_outs": 1},
    "field_out": {"at_bats": 1},
    "ground_out": {"at_bats": 1},
    "bunt_groundout": {"at_bats": 1},
    "bunt_pop_out": {"at_bats": 1},
    "force_out": {"at_bats": 1},
    "grounded_into_double_play": {"at_bats": 1},
    "double_play": {"at_bats": 1},
    "triple_play": {"at_bats": 1},
    "field_error": {"at_bats": 1, "reached_on_error": 1},
    "fielders_choice": {"at_bats": 1},
    "fielders_choice_out": {"at_bats": 1},
    "sac_fly": {"sac_flies": 1},
    "sac_fly_double_play": {"sac_flies": 1},
    "sac_bunt": {"sac_bunts": 1},
    "sac_bunt_double_play": {"sac_bunts": 1},
    "catcher_interf": {"catcher_interference": 1},
    "catcher_interference": {"catcher_interference": 1},
    "batter_interference": {"at_bats": 1},
    "fan_interference": {"at_bats": 1},
    "other_out": {"at_bats": 1},
}
_PA_FIELDS = (
    "plate_appearances", "at_bats", "hits", "singles", "doubles", "triples",
    "home_runs", "base_on_balls", "intentional_walks", "hit_by_pitch",
    "strike_outs", "sac_flies", "sac_bunts", "catcher_interference",
    "reached_on_error", "total_bases",
)


def classify_plate_appearance(
    event_type: str, *, canonical_counts: Mapping[str, object] | None = None,
) -> dict[str, int]:
    """Return full primitive outcome counts for a completed batter event."""
    try:
        increments = _PA_OUTCOMES[event_type]
    except KeyError as exc:
        raise ValueError(f"unsupported or non-PA terminal outcome: {event_type}") from exc
    if event_type == "other_out" and not (
        canonical_counts is not None
        and canonical_counts.get("plate_appearances") == 1
        and canonical_counts.get("at_bats") == 1
    ):
        raise ValueError("other_out requires canonical PA/AB outcome corroboration")
    result = {field: 0 for field in _PA_FIELDS}
    result["plate_appearances"] = 1
    result.update(increments)
    return result


def batting_rates(counts: Mapping[str, int | None]) -> dict[str, float | None]:
    """Derive only rates whose required denominators are fully observed."""
    ab = counts.get("at_bats")
    pa = counts.get("plate_appearances")
    hits = counts.get("hits")
    walks = counts.get("base_on_balls")
    hbp = counts.get("hit_by_pitch")
    sf = counts.get("sac_flies")
    obp_den = None if None in (ab, walks, hbp, sf) else int(ab) + int(walks) + int(hbp) + int(sf)
    obp_num = None if None in (hits, walks, hbp) else int(hits) + int(walks) + int(hbp)
    return {
        "avg": safe_rate(hits, ab),
        "obp": safe_rate(obp_num, obp_den),
        "slg": safe_rate(counts.get("total_bases"), ab),
        "strikeout_rate": safe_rate(counts.get("strike_outs"), pa),
        "walk_rate": safe_rate(walks, pa),
        "stolen_base_success_rate": safe_rate(
            counts.get("stolen_bases"),
            None if counts.get("stolen_bases") is None or counts.get("caught_stealing") is None
            else int(counts["stolen_bases"]) + int(counts["caught_stealing"]),
        ),
    }


def pitching_rates(counts: Mapping[str, int | None]) -> dict[str, float | None]:
    outs = counts.get("outs")
    bf = counts.get("batters_faced")
    return {
        "era": None if outs in (None, 0) or counts.get("earned_runs") is None
        else 27.0 * int(counts["earned_runs"]) / int(outs),
        "strikeout_rate": safe_rate(counts.get("strike_outs"), bf),
        "walk_rate": safe_rate(counts.get("base_on_balls"), bf),
        "home_run_rate": safe_rate(counts.get("home_runs"), bf),
    }


@dataclass(frozen=True)
class WobaWeights:
    """A named, season-bounded set of linear weights."""

    name: str
    source: str
    valid_from_season: int
    valid_through_season: int
    unintentional_walk: Decimal
    hit_by_pitch: Decimal
    single: Decimal
    double: Decimal
    triple: Decimal
    home_run: Decimal
    published_at: datetime | None = None
    available_at: datetime | None = None
    fit_through: datetime | None = None

    def admits(self, season: int, cutoff: datetime) -> bool:
        timestamps = (cutoff, self.published_at, self.available_at, self.fit_through)
        if any(value is not None and (value.tzinfo is None or value.utcoffset() is None) for value in timestamps):
            raise ValueError("wOBA publication, availability, and cutoff timestamps must be timezone-aware")
        if self.published_at is None or self.available_at is None or self.fit_through is None:
            raise ValueError("wOBA weights require publication, availability, and fit vintage")
        cutoff_utc = cutoff.astimezone(timezone.utc)
        fit_utc = self.fit_through.astimezone(timezone.utc)
        published_utc = self.published_at.astimezone(timezone.utc)
        available_utc = self.available_at.astimezone(timezone.utc)
        if not fit_utc <= published_utc <= available_utc:
            raise ValueError("wOBA fit, publication, and availability timestamps are out of order")
        return (
            self.valid_from_season <= season <= self.valid_through_season
            and published_utc <= cutoff_utc
            and available_utc <= cutoff_utc
            and fit_utc <= cutoff_utc
        )


def local_woba(
    counts: Mapping[str, int | None], *, season: int, weights: WobaWeights,
    cutoff: datetime,
) -> float | None:
    """Compute local wOBA only from complete counts and valid named weights."""
    if not weights.name.strip() or not weights.source.strip():
        raise ValueError("wOBA weights require a name and source")
    if not weights.admits(season, cutoff):
        raise ValueError(f"weights {weights.name!r} are not available and valid at the requested cutoff")
    required = ("at_bats", "base_on_balls", "intentional_walks", "hit_by_pitch",
                "sac_flies", "hits", "doubles", "triples", "home_runs")
    if any(counts.get(field) is None for field in required):
        return None
    singles = int(counts["hits"]) - int(counts["doubles"]) - int(counts["triples"]) - int(counts["home_runs"])
    if singles < 0:
        raise ValueError("hit components exceed hits")
    ubb = int(counts["base_on_balls"]) - int(counts["intentional_walks"])
    if ubb < 0:
        raise ValueError("intentional walks exceed walks")
    denominator = int(counts["at_bats"]) + ubb + int(counts["hit_by_pitch"]) + int(counts["sac_flies"])
    if denominator == 0:
        return None
    numerator = (
        weights.unintentional_walk * ubb + weights.hit_by_pitch * int(counts["hit_by_pitch"])
        + weights.single * singles + weights.double * int(counts["doubles"])
        + weights.triple * int(counts["triples"]) + weights.home_run * int(counts["home_runs"])
    )
    return float(numerator / Decimal(denominator))


@dataclass(frozen=True)
class LabeledMetric:
    name: str
    value: float | None
    namespace: str
    source: str | None = None
    method_version: str | None = None
    missing_reason: str | None = None

    def __post_init__(self) -> None:
        provider = self.namespace == "provider"
        local = self.namespace == "local"
        if not (provider or local):
            raise ValueError("metric namespace must be provider or local")
        if provider and not self.source:
            raise ValueError("provider metrics require source")
        if provider and self.method_version:
            raise ValueError("provider metrics must not have method_version")
        if local and self.source:
            raise ValueError("local metrics must not claim a provider source")
        if local and not self.method_version:
            raise ValueError("local metrics require method_version")
        if self.value is None and not self.missing_reason:
            raise ValueError("null metrics require a missing reason")
