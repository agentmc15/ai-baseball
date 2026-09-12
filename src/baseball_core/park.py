"""Cutoff-safe descriptive park, era, contact-shape, and scenario analysis.

The estimators in this module describe associations in observed data.  They are
not causal park effects and they are deliberately separate from forecast code.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
import json
import math
from pathlib import Path
from typing import Iterable, Mapping, Sequence


UTC = timezone.utc
LEGACY_MODE = "legacy_raw_v1"
SHRUNK_MODE = "shrunk_leave_out_v1"
ASSOCIATION_DISCLAIMER = (
    "Observed matched association by EV, launch angle, geometric field sector, era, "
    "opponent, and coverage; it does not establish that the park or roof caused the result."
)


def _instant(value: datetime | str, field: str) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError(f"{field} must be a timezone-aware instant")
    return value.astimezone(UTC)


def _day(value: date | str, field: str) -> date:
    try:
        if isinstance(value, datetime):
            return value.date()
        return value if isinstance(value, date) else date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be an ISO date") from exc


@dataclass(frozen=True)
class ParkConfiguration:
    venue_id: str
    configuration_id: str
    name: str
    effective_from: date
    effective_to: date | None
    coordinate_origin: tuple[float, float] = (125.42, 198.27)
    fair_angle: tuple[float, float] = (-55.0, 55.0)
    sector_edges: tuple[float, ...] = (-27.0, -9.0, 9.0, 27.0)
    sector_names: tuple[str, ...] = ("LF", "LCF", "CF", "RCF", "RF")
    fence_points: tuple[tuple[float, float], ...] = ()
    roof_capability: str = "unknown"

    def __post_init__(self) -> None:
        object.__setattr__(self, "effective_from", _day(self.effective_from, "effective_from"))
        if self.effective_to is not None:
            object.__setattr__(self, "effective_to", _day(self.effective_to, "effective_to"))
            if self.effective_to < self.effective_from:
                raise ValueError("effective_to cannot precede effective_from")
        if len(self.sector_names) != len(self.sector_edges) + 1:
            raise ValueError("sector_names must have one more item than sector_edges")
        if any(left >= right for left, right in zip(self.sector_edges, self.sector_edges[1:])):
            raise ValueError("sector_edges must be strictly ordered")
        if self.roof_capability not in {"fixed_open", "fixed_closed", "retractable", "unknown"}:
            raise ValueError("unsupported roof_capability")

    def active_on(self, played_on: date | str) -> bool:
        played_on = _day(played_on, "played_on")
        return self.effective_from <= played_on and (
            self.effective_to is None or played_on <= self.effective_to
        )

    def spray_angle(self, hc_x: float, hc_y: float) -> float:
        return math.degrees(math.atan2(hc_x - self.coordinate_origin[0], self.coordinate_origin[1] - hc_y))

    def sector(self, angle: float) -> str | None:
        if not self.fair_angle[0] <= angle <= self.fair_angle[1]:
            return None
        for edge, name in zip(self.sector_edges, self.sector_names):
            if angle < edge:
                return name
        return self.sector_names[-1]

    def legacy_sector(self, angle: float) -> str | None:
        """Return the five-sector legacy label with its asymmetric edge rules."""
        if not self.fair_angle[0] <= angle <= self.fair_angle[1]:
            return None
        if len(self.sector_edges) != 4 or len(self.sector_names) != 5:
            raise ValueError("legacy mode requires exactly four edges and five sectors")
        low_outer, low_inner, high_inner, high_outer = self.sector_edges
        if angle < low_outer:
            return self.sector_names[0]
        if angle < low_inner:
            return self.sector_names[1]
        if angle <= high_inner:
            return self.sector_names[2]
        if angle <= high_outer:
            return self.sector_names[3]
        return self.sector_names[4]

    def fence_distance(self, angle: float) -> float | None:
        if not self.fence_points or not self.fair_angle[0] <= angle <= self.fair_angle[1]:
            return None
        points = sorted(self.fence_points)
        if angle <= points[0][0]:
            return points[0][1]
        if angle >= points[-1][0]:
            return points[-1][1]
        for (left_angle, left_distance), (right_angle, right_distance) in zip(points, points[1:]):
            if left_angle <= angle <= right_angle:
                share = (angle - left_angle) / (right_angle - left_angle)
                return left_distance + share * (right_distance - left_distance)
        raise AssertionError("ordered fence points did not bracket angle")


class ParkRegistry:
    """Effective-dated configurations; overlapping definitions are rejected."""

    def __init__(self, configurations: Iterable[ParkConfiguration]):
        self.configurations = tuple(configurations)
        seen: dict[str, list[ParkConfiguration]] = {}
        for config in self.configurations:
            seen.setdefault(config.venue_id, []).append(config)
        for venue_id, configs in seen.items():
            ordered = sorted(configs, key=lambda item: item.effective_from)
            for previous, current in zip(ordered, ordered[1:]):
                if previous.effective_to is None or current.effective_from <= previous.effective_to:
                    raise ValueError(f"overlapping park configurations for {venue_id}")

    def resolve(self, venue_id: str, played_on: date | str) -> ParkConfiguration:
        matches = [item for item in self.configurations if item.venue_id == venue_id and item.active_on(played_on)]
        if len(matches) != 1:
            raise LookupError(f"expected one effective park configuration for {venue_id} on {played_on}")
        return matches[0]

    @classmethod
    def from_json(cls, path: str | Path) -> "ParkRegistry":
        payload = json.loads(Path(path).read_text())
        configs = []
        for row in payload["configurations"]:
            configs.append(ParkConfiguration(
                **{key: value for key, value in row.items() if key not in {"coordinate_origin", "fair_angle", "sector_edges", "sector_names", "fence_points"}},
                coordinate_origin=tuple(row.get("coordinate_origin", (125.42, 198.27))),
                fair_angle=tuple(row.get("fair_angle", (-55.0, 55.0))),
                sector_edges=tuple(row.get("sector_edges", (-27.0, -9.0, 9.0, 27.0))),
                sector_names=tuple(row.get("sector_names", ("LF", "LCF", "CF", "RCF", "RF"))),
                fence_points=tuple(tuple(point) for point in row.get("fence_points", ())),
            ))
        return cls(configs)


@dataclass(frozen=True)
class RosterMembership:
    person_id: str
    team_id: str
    effective_from: date
    effective_to: date | None = None

    def active_on(self, played_on: date | str) -> bool:
        played_on = _day(played_on, "played_on")
        start = _day(self.effective_from, "effective_from")
        end = None if self.effective_to is None else _day(self.effective_to, "effective_to")
        return start <= played_on and (end is None or played_on <= end)


def roster_on(memberships: Iterable[RosterMembership], team_id: str, played_on: date | str) -> tuple[str, ...]:
    """Return stable person IDs rostered for a team on the requested historical date."""
    return tuple(sorted({row.person_id for row in memberships if row.team_id == team_id and row.active_on(played_on)}))


@dataclass(frozen=True)
class ContactObservation:
    observation_id: str
    event_at: datetime
    available_at: datetime | None
    venue_id: str
    batting_team_id: str
    opponent_id: str
    value: float
    exit_velocity: float | None = None
    launch_angle: float | None = None
    spray_angle: float | None = None
    hc_x: float | None = None
    hc_y: float | None = None
    home_team_id: str | None = None
    era_id: str = "unspecified"
    context_state: str = "observed"
    person_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_at", _instant(self.event_at, "event_at"))
        if self.available_at is not None:
            object.__setattr__(self, "available_at", _instant(self.available_at, "available_at"))
        if not math.isfinite(float(self.value)):
            raise ValueError("value must be finite")
        if self.context_state not in {"observed", "park_neutral"}:
            raise ValueError("context_state must be observed or park_neutral")

    @property
    def home_away(self) -> str | None:
        if self.home_team_id is None:
            return None
        return "home" if self.batting_team_id == self.home_team_id else "away"


@dataclass(frozen=True)
class ContactSummary:
    group: str
    sample_size: int
    mean_value: float | None
    mean_exit_velocity: float | None
    mean_launch_angle: float | None


def summarize_contacts(observations: Iterable[ContactObservation], *, group_by: str) -> tuple[ContactSummary, ...]:
    """Reusable home/road, home-team/visitor, direction, venue, team, or era summary."""
    supported = {"home_away", "home_visitor", "direction", "venue", "team", "opponent", "era"}
    if group_by not in supported:
        raise ValueError(f"group_by must be one of {sorted(supported)}")
    groups: dict[str, list[ContactObservation]] = {}
    for row in observations:
        if group_by == "home_away": key = row.home_away
        elif group_by == "home_visitor": key = "home_team" if row.home_away == "home" else "visitor" if row.home_away == "away" else None
        elif group_by == "direction": key = None if row.spray_angle is None else ("left" if row.spray_angle < -9 else "center" if row.spray_angle <= 9 else "right")
        elif group_by == "venue": key = row.venue_id
        elif group_by == "team": key = row.batting_team_id
        elif group_by == "opponent": key = row.opponent_id
        else: key = row.era_id
        if key is not None:
            groups.setdefault(key, []).append(row)
    result = []
    for key, rows in sorted(groups.items()):
        ev = [float(row.exit_velocity) for row in rows if row.exit_velocity is not None]
        la = [float(row.launch_angle) for row in rows if row.launch_angle is not None]
        result.append(ContactSummary(key, len(rows), sum(row.value for row in rows) / len(rows),
                                     None if not ev else sum(ev) / len(ev), None if not la else sum(la) / len(la)))
    return tuple(result)


@dataclass(frozen=True)
class VisitorEvent:
    """Provider-neutral inputs for the extracted home-club/visitor summary."""

    season: int
    batting_team_id: str
    home_team_id: str
    woba_value: float | None = None
    woba_denom: float | None = None
    estimated_woba: float | None = None
    estimated_slg: float | None = None
    event: str | None = None
    bb_type: str | None = None
    exit_velocity: float | None = None
    launch_angle: float | None = None
    launch_speed_angle: int | None = None


@dataclass(frozen=True)
class VisitorSummary:
    season: int
    group: str
    pitches: int
    pa_woba_denom: float
    bbe: int
    woba: float | None
    xwoba_approx: float | None
    hr: int | None
    strikeouts: int | None
    walks: int | None
    hr_per_pa: float | None
    strikeout_rate: float | None
    walk_rate: float | None
    mean_exit_velocity: float | None
    mean_launch_angle: float | None
    hard_hit_rate: float | None
    barrel_rate_bbe: float | None
    sweet_spot_rate: float | None
    xwoba_contact: float | None
    xslg_contact: float | None
    ground_ball_rate: float | None
    line_drive_rate: float | None
    fly_ball_rate: float | None
    popup_rate: float | None
    source_counts: Mapping[str, int]


def _mean(values: Iterable[float | None]) -> float | None:
    present = [float(value) for value in values if value is not None]
    return None if not present else sum(present) / len(present)


def summarize_home_club_visitors(
    events: Iterable[VisitorEvent], *, home_club_id: str, legacy_missing_as_zero: bool = False,
) -> tuple[VisitorSummary, ...]:
    """Summarize any home club and its visitors with the legacy denominators."""
    groups: dict[tuple[int, str], list[VisitorEvent]] = {}
    for row in events:
        if row.home_team_id != home_club_id:
            raise ValueError("visitor summary contains a game outside the requested home club scope")
        label = "home_club" if row.batting_team_id == home_club_id else "visitors"
        groups.setdefault((row.season, label), []).append(row)
    output = []
    for (season, label), rows in sorted(groups.items()):
        pa_rows = [row for row in rows if row.woba_denom is not None and row.woba_denom > 0]
        denom = sum(float(row.woba_denom) for row in pa_rows)
        bbe = [row for row in rows if row.bb_type in {"ground_ball", "line_drive", "fly_ball", "popup"}
               and row.exit_velocity is not None and row.launch_angle is not None]
        woba_rows = [row for row in pa_rows if row.woba_value is not None]
        # Preserve the source script: missing contact xwOBA on a PA falls back to wOBA.
        xwoba_components = [row.estimated_woba if row.estimated_woba is not None else row.woba_value
                            for row in pa_rows]
        xwoba_present = [value for value in xwoba_components if value is not None]
        events_present = [row.event for row in rows if row.event is not None]
        pa_events_present = [row.event for row in pa_rows if row.event is not None]
        events_missing_denom = [row for row in rows if row.event is not None
                                and (row.woba_denom is None or row.woba_denom <= 0)]
        complete_pa_events = (len(pa_events_present) == len(pa_rows) and not events_missing_denom)
        home_runs_value = pa_events_present.count("home_run")
        strikeouts_value = pa_events_present.count("strikeout")
        walks_value = pa_events_present.count("walk")
        home_runs = home_runs_value if complete_pa_events or legacy_missing_as_zero else None
        strikeouts = strikeouts_value if complete_pa_events or legacy_missing_as_zero else None
        walks = walks_value if complete_pa_events or legacy_missing_as_zero else None
        hard = sum(row.exit_velocity >= 95 for row in bbe)
        barrels = sum(row.launch_speed_angle == 6 for row in bbe)
        sweet = sum(8 <= row.launch_angle <= 32 for row in bbe)
        div = lambda numerator, denominator: None if denominator == 0 else numerator / denominator
        output.append(VisitorSummary(
            season, label, len(rows), denom, len(bbe),
            (div(sum(float(row.woba_value) for row in woba_rows), denom)
             if legacy_missing_as_zero or len(woba_rows) == len(pa_rows) else None),
            (div(sum(xwoba_present), denom)
             if legacy_missing_as_zero or len(xwoba_present) == len(pa_rows) else None),
            home_runs, strikeouts, walks,
            div(home_runs_value, denom) if complete_pa_events or legacy_missing_as_zero else None,
            div(strikeouts_value, denom) if complete_pa_events or legacy_missing_as_zero else None,
            div(walks_value, denom) if complete_pa_events or legacy_missing_as_zero else None,
            _mean(row.exit_velocity for row in bbe), _mean(row.launch_angle for row in bbe),
            div(hard, len(bbe)),
            (div(barrels, len(bbe)) if all(row.launch_speed_angle is not None for row in bbe) else None),
            div(sweet, len(bbe)),
            _mean(row.estimated_woba for row in bbe), _mean(row.estimated_slg for row in bbe),
            div(sum(row.bb_type == "ground_ball" for row in bbe), len(bbe)),
            div(sum(row.bb_type == "line_drive" for row in bbe), len(bbe)),
            div(sum(row.bb_type == "fly_ball" for row in bbe), len(bbe)),
            div(sum(row.bb_type == "popup" for row in bbe), len(bbe)),
            {"woba_value": len(woba_rows), "woba_denom": len(pa_rows),
             "estimated_woba_pa": len(xwoba_present),
             "estimated_woba_bbe": sum(row.estimated_woba is not None for row in bbe),
             "estimated_slg_bbe": sum(row.estimated_slg is not None for row in bbe),
             "events": len(events_present), "pa_event_numerator": len(pa_events_present),
             "pa_event_denominator": len(pa_rows),
             "terminal_events_missing_denom": len(events_missing_denom)},
        ))
    return tuple(output)


@dataclass(frozen=True)
class ContextEstimate:
    venue_id: str
    configuration_id: str
    era_id: str
    method: str
    fit_cutoff: datetime
    park_sample: int
    reference_sample: int
    raw_difference: float
    opponent_corrected_difference: float
    shrunk_difference: float
    shrinkage_weight: float
    disclaimer: str = ASSOCIATION_DISCLAIMER

    @property
    def identity(self) -> tuple[object, ...]:
        return (self.venue_id, self.configuration_id, self.era_id, self.method, self.fit_cutoff,
                self.park_sample, self.reference_sample, self.raw_difference,
                self.opponent_corrected_difference, self.shrunk_difference, self.shrinkage_weight)


@dataclass(frozen=True)
class ContextValue:
    """A value whose park state and fitted vintage travel through transforms."""

    value: float
    state: str
    estimate_identity: tuple[object, ...]

    def __post_init__(self) -> None:
        if not math.isfinite(float(self.value)):
            raise ValueError("context value must be finite")
        if self.state not in {"observed", "park_neutral", "park_adjusted"}:
            raise ValueError("unsupported context value state")


def observed_context_value(value: float, estimate: ContextEstimate) -> ContextValue:
    return ContextValue(float(value), "observed", estimate.identity)


def estimate_park_context(
    observations: Iterable[ContactObservation], *, venue_id: str,
    configuration: ParkConfiguration, fit_cutoff: datetime | str,
    era_id: str | None = None, prior_samples: float = 50.0,
    min_park_samples: int = 2, min_reference_samples: int = 2,
) -> ContextEstimate:
    """Fit an EV/LA/sector/era matched, opponent-corrected leave-venue-out estimate."""
    cutoff = _instant(fit_cutoff, "fit_cutoff")
    if configuration.venue_id != venue_id or cutoff.date() < configuration.effective_from:
        raise ValueError("configuration is not yet effective for the venue at fit_cutoff")
    if prior_samples < 0:
        raise ValueError("prior_samples cannot be negative")
    observations = tuple(observations)
    identifiers = [row.observation_id for row in observations]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("duplicate observation_id in context fit")
    eligible = [row for row in observations if row.event_at <= cutoff and row.available_at is not None
                and row.available_at <= cutoff and row.context_state == "observed"
                and (era_id is None or row.era_id == era_id)]
    park = [row for row in eligible if row.venue_id == venue_id and configuration.active_on(row.event_at.date())]
    reference = [row for row in eligible if row.venue_id != venue_id]
    if len(park) < min_park_samples or len(reference) < min_reference_samples:
        raise ValueError("insufficient eligible park/reference support at fit_cutoff")
    def shape(row: ContactObservation) -> tuple[str, int, int, str] | None:
        angle = row.spray_angle
        if angle is None and row.hc_x is not None and row.hc_y is not None:
            angle = configuration.spray_angle(row.hc_x, row.hc_y)
        if row.exit_velocity is None or row.launch_angle is None or angle is None:
            return None
        sector = configuration.sector(angle)
        if sector is None:
            return None
        return (row.era_id, int(round(row.exit_velocity / 2) * 2),
                int(round(row.launch_angle / 2) * 2), sector)

    ref_by_shape_opponent: dict[tuple[tuple[str, int, int, str], str], list[ContactObservation]] = {}
    for row in reference:
        if (key := shape(row)) is not None:
            ref_by_shape_opponent.setdefault((key, row.opponent_id), []).append(row)
    matched: list[tuple[ContactObservation, list[ContactObservation]]] = []
    for row in park:
        key = shape(row)
        values = None if key is None else ref_by_shape_opponent.get((key, row.opponent_id))
        if values:
            matched.append((row, values))
    if len(matched) < min_park_samples:
        raise ValueError("insufficient EV/LA/sector/era/opponent matched support at fit_cutoff")
    matched_reference_by_id = {row.observation_id: row for _, rows in matched for row in rows}
    matched_reference = list(matched_reference_by_id.values())
    if len(matched_reference) < min_reference_samples:
        raise ValueError("insufficient matched reference support at fit_cutoff")
    raw = (sum(row.value for row, _ in matched) / len(matched)
           - sum(row.value for row in matched_reference) / len(matched_reference))
    residuals = [row.value - sum(ref.value for ref in refs) / len(refs) for row, refs in matched]
    corrected = sum(residuals) / len(residuals)
    weight = len(matched) / (len(matched) + prior_samples) if len(matched) + prior_samples else 0.0
    return ContextEstimate(venue_id, configuration.configuration_id, era_id or "all", SHRUNK_MODE,
                           cutoff, len(matched), len(matched_reference),
                           raw, corrected, corrected * weight, weight)


def neutralize(value: ContextValue, estimate: ContextEstimate) -> ContextValue:
    if not isinstance(value, ContextValue):
        raise TypeError("neutralize requires observed_context_value; bare numbers lose context state")
    if value.estimate_identity != estimate.identity:
        raise ValueError("context value and estimate identity/vintage do not match")
    if value.state != "observed":
        raise ValueError("park correction already applied; refusing to double-neutralize")
    return ContextValue(value.value - estimate.shrunk_difference, "park_neutral", estimate.identity)


def apply_park_context(value: ContextValue, estimate: ContextEstimate) -> ContextValue:
    if not isinstance(value, ContextValue):
        raise TypeError("apply_park_context requires a typed park-neutral value")
    if value.estimate_identity != estimate.identity:
        raise ValueError("context value and estimate identity/vintage do not match")
    if value.state != "park_neutral":
        raise ValueError("park-adjusted transforms require a park-neutral input")
    return ContextValue(value.value + estimate.shrunk_difference, "park_adjusted", estimate.identity)


@dataclass(frozen=True)
class LegacyBinEstimate:
    sector: str
    ev_bin: int
    la_bin: int
    baseline_n: int
    recent_n: int
    distance_change: float
    method: str = LEGACY_MODE

    def __post_init__(self) -> None:
        if self.method != LEGACY_MODE:
            raise ValueError("LegacyBinEstimate method must be legacy_raw_v1")
        if self.baseline_n < 0 or self.recent_n < 0 or not math.isfinite(self.distance_change):
            raise ValueError("legacy bin counts and distance change must be valid")


@dataclass(frozen=True)
class ShrunkBinEstimate:
    sector: str
    ev_bin: int
    la_bin: int
    support_n: int
    distance_change: float
    fit_cutoff: datetime
    configuration_id: str
    unit: str = "feet"
    method: str = SHRUNK_MODE

    def __post_init__(self) -> None:
        object.__setattr__(self, "fit_cutoff", _instant(self.fit_cutoff, "fit_cutoff"))
        if (self.method != SHRUNK_MODE or self.unit != "feet" or self.support_n <= 0
                or not math.isfinite(self.distance_change)):
            raise ValueError("invalid shrunk bin estimate")


@dataclass(frozen=True)
class ParkFitEstimate:
    person_id: str
    method: str
    observed_contacts: int
    matched_contacts: int
    coverage: float
    mean_distance_change_ft: float | None
    distance_change_per_100_contacts_ft: float | None
    total_controlled_loss_ft: float | None = None
    loss_per_100_bbe_ft: float | None = None
    average_loss_per_matched_carry_bbe_ft: float | None = None
    disclaimer: str = ASSOCIATION_DISCLAIMER


def estimate_park_fit(
    observations: Iterable[ContactObservation], *, configuration: ParkConfiguration,
    bin_effects: Iterable[LegacyBinEstimate | ShrunkBinEstimate], method: str,
) -> tuple[ParkFitEstimate, ...]:
    """Apply EV/LA/direction bin associations to any player's observed contact shape.

    ``legacy_raw_v1`` preserves the old screen's zero contribution for unmatched
    contacts.  ``shrunk_leave_out_v1`` requires fully matched, externally shrunk
    effects and reports unmatched contacts as missing instead of zero.
    """
    if method not in {LEGACY_MODE, SHRUNK_MODE}:
        raise ValueError("park-fit method must be an explicit legacy or shrunk mode")
    effects = tuple(bin_effects)
    expected_type = LegacyBinEstimate if method == LEGACY_MODE else ShrunkBinEstimate
    if any(not isinstance(row, expected_type) or row.method != method for row in effects):
        raise ValueError("bin effect type/method does not match requested park-fit method")
    if method == SHRUNK_MODE and any(row.configuration_id != configuration.configuration_id for row in effects):
        raise ValueError("shrunk bin effect configuration does not match park configuration")
    if method == SHRUNK_MODE:
        fit_cutoffs = {row.fit_cutoff for row in effects}
        if len(fit_cutoffs) > 1 or any(not configuration.active_on(row.fit_cutoff.date()) for row in effects):
            raise ValueError("shrunk bin effects must share a cutoff in the selected configuration")
    keys = [(row.sector, row.ev_bin, row.la_bin) for row in effects]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate park-fit bin effect")
    effect_map = {key: row.distance_change for key, row in zip(keys, effects)}
    players: dict[str, list[ContactObservation]] = {}
    for row in observations:
        if row.person_id is not None:
            players.setdefault(row.person_id, []).append(row)
    results = []
    for person_id, rows in sorted(players.items()):
        values: list[float] = []
        matched_count = 0
        for row in rows:
            if row.exit_velocity is None or row.launch_angle is None:
                continue
            angle = row.spray_angle
            if angle is None and row.hc_x is not None and row.hc_y is not None:
                angle = configuration.spray_angle(row.hc_x, row.hc_y)
            sector = None if angle is None else (configuration.legacy_sector(angle) if method == LEGACY_MODE else configuration.sector(angle))
            carry = (row.exit_velocity >= 80 and row.exit_velocity <= 115
                     and row.launch_angle >= 8 and row.launch_angle <= 40 and row.value >= 150)
            if sector is None or not carry:
                continue
            key = (sector, int(round(row.exit_velocity / 2) * 2), int(round(row.launch_angle / 2) * 2))
            if key in effect_map:
                values.append(effect_map[key])
                matched_count += 1
            elif method == LEGACY_MODE:
                values.append(0.0)
        usable = values if method == LEGACY_MODE else values if matched_count == len(rows) else []
        mean = None if not usable else sum(usable) / len(usable)
        losses = [max(-item, 0.0) for item in values] if method == LEGACY_MODE else []
        total_loss = sum(losses) if method == LEGACY_MODE else None
        results.append(ParkFitEstimate(person_id, method, len(rows), matched_count,
                                       0.0 if not rows else matched_count / len(rows), mean,
                                       None if mean is None else mean * 100.0,
                                       total_loss,
                                       None if total_loss is None or not rows else total_loss / len(rows) * 100,
                                       None if total_loss is None or matched_count == 0 else total_loss / matched_count))
    return tuple(results)


def legacy_matched_bins(
    observations: Iterable[ContactObservation], *, configuration: ParkConfiguration,
    baseline_eras: Sequence[str], recent_eras: Sequence[str], min_baseline: int = 4,
    min_recent: int = 2,
) -> tuple[LegacyBinEstimate, ...]:
    """Exact opt-in compatibility for the old rounded EV/LA/sector raw means."""
    buckets: dict[tuple[str, int, int, str], list[float]] = {}
    for row in observations:
        if (row.venue_id != configuration.venue_id or row.exit_velocity is None
                or row.launch_angle is None or row.value < 150
                or not 80 <= row.exit_velocity <= 115 or not 8 <= row.launch_angle <= 40):
            continue
        angle = row.spray_angle
        if angle is None and row.hc_x is not None and row.hc_y is not None:
            angle = configuration.spray_angle(row.hc_x, row.hc_y)
        if angle is None or (sector := configuration.legacy_sector(angle)) is None:
            continue
        period = "baseline" if row.era_id in baseline_eras else "recent" if row.era_id in recent_eras else None
        if period is None:
            continue
        ev_bin = int(round(row.exit_velocity / 2) * 2)
        la_bin = int(round(row.launch_angle / 2) * 2)
        buckets.setdefault((sector, ev_bin, la_bin, period), []).append(row.value)
    result = []
    keys = sorted({key[:3] for key in buckets})
    for sector, ev_bin, la_bin in keys:
        baseline = buckets.get((sector, ev_bin, la_bin, "baseline"), [])
        recent = buckets.get((sector, ev_bin, la_bin, "recent"), [])
        if len(baseline) >= min_baseline and len(recent) >= min_recent:
            result.append(LegacyBinEstimate(sector, ev_bin, la_bin, len(baseline), len(recent),
                                            sum(recent) / len(recent) - sum(baseline) / len(baseline)))
    return tuple(result)


@dataclass(frozen=True)
class LegacySectorSummary:
    sector: str
    matched_bins: int
    matched_recent_bbe: int
    weighted_distance_change_ft: float


def summarize_legacy_bins(effects: Iterable[LegacyBinEstimate]) -> tuple[LegacySectorSummary, ...]:
    """Reproduce the legacy recent-count-weighted sector summary."""
    grouped: dict[str, list[LegacyBinEstimate]] = {}
    for effect in effects:
        grouped.setdefault(effect.sector, []).append(effect)
    return tuple(
        LegacySectorSummary(sector, len(rows), sum(row.recent_n for row in rows),
                            sum(row.distance_change * row.recent_n for row in rows)
                            / sum(row.recent_n for row in rows))
        for sector, rows in sorted(grouped.items()) if sum(row.recent_n for row in rows)
    )


@dataclass(frozen=True)
class ForecastWeather:
    source: str
    issued_at: datetime
    valid_at: datetime
    temperature_f: float | None = None
    wind_speed_mph: float | None = None
    wind_direction_deg: float | None = None
    proof: str | None = None

    def eligible(self, cutoff: datetime | str) -> bool:
        cutoff = _instant(cutoff, "cutoff")
        issued = _instant(self.issued_at, "issued_at")
        _instant(self.valid_at, "valid_at")
        return bool(self.proof) and issued <= cutoff


@dataclass(frozen=True)
class RoofScenario:
    state: str
    probability: float
    source: str = "analyst_scenario"

    def __post_init__(self) -> None:
        if self.state not in {"open", "closed", "unknown"}:
            raise ValueError("roof state must be open, closed, or unknown")
        if not 0.0 <= self.probability <= 1.0:
            raise ValueError("roof probability must be between zero and one")


def environmental_scenarios(
    *, cutoff: datetime | str, weather: ForecastWeather | None = None,
    roof: Sequence[RoofScenario] = (),
) -> Mapping[str, object]:
    """Return optional eligible inputs; absence never blocks descriptive analysis."""
    if roof and not math.isclose(sum(item.probability for item in roof), 1.0, abs_tol=1e-9):
        raise ValueError("roof scenario probabilities must sum to one")
    eligible_weather = weather if weather is not None and weather.eligible(cutoff) else None
    return {"weather": eligible_weather, "roof": tuple(roof),
            "status": "optional_available" if eligible_weather or roof else "optional_unavailable"}
