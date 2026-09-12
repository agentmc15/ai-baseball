"""Provider-neutral contracts for optional pitch-tracking lanes.

The module owns measurement-era, missingness, coverage and feature-safety rules.
Source acquisition stays in the MLB and MiLB adapter packages.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import uuid
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import pyarrow as pa
import pyarrow.parquet as pq

from .contracts import Missingness
from .identity import stable_internal_id
from .paths import contained_path
from .storage import sha256_file


NORMALIZATION_SCHEMA_VERSION = "savant-fields-1.0.0"


@dataclass(frozen=True)
class MeasurementEra:
    era_id: str
    valid_from: date | None
    valid_through: date | None
    plate_location_reference: str
    strike_zone_bounds: str

    def contains(self, game_date: date) -> bool:
        return ((self.valid_from is None or game_date >= self.valid_from) and
                (self.valid_through is None or game_date <= self.valid_through))


MEASUREMENT_ERAS = (
    MeasurementEra(
        era_id="statcast-through-2025",
        valid_from=None,
        valid_through=date(2025, 12, 31),
        plate_location_reference="front_of_home_plate",
        strike_zone_bounds="operator_set",
    ),
    MeasurementEra(
        era_id="statcast-2026-abs",
        valid_from=date(2026, 1, 1),
        valid_through=None,
        plate_location_reference="middle_of_home_plate",
        strike_zone_bounds="abs_definition",
    ),
)


def measurement_era_for(game_date: date) -> MeasurementEra:
    matches = [era for era in MEASUREMENT_ERAS if era.contains(game_date)]
    if len(matches) != 1:
        raise ValueError(f"no unique Statcast measurement era for {game_date}")
    return matches[0]


def validate_measurement_era(game_date: date, era_id: str) -> MeasurementEra:
    era = measurement_era_for(game_date)
    if era.era_id != era_id:
        raise ValueError(
            f"incompatible coordinate era {era_id!r} for {game_date}; expected {era.era_id!r}"
        )
    return era


# These fields are retained only in immutable source bytes. They may not enter a
# general feature snapshot because they are known after the decision point or
# directly reveal future schedule/outcome information.
PROHIBITED_FORWARD_LOOKING_FEATURES = frozenset({
    "pitcher_days_until_next_game",
    "batter_days_until_next_game",
    "post_away_score",
    "post_home_score",
    "post_bat_score",
    "post_fld_score",
    "delta_home_win_exp",
    "delta_run_exp",
})


def validate_feature_fields(fields: Iterable[str]) -> tuple[str, ...]:
    normalized = tuple(fields)
    prohibited = sorted(set(normalized) & PROHIBITED_FORWARD_LOOKING_FEATURES)
    if prohibited:
        raise ValueError(f"prohibited forward-looking tracking fields: {', '.join(prohibited)}")
    return normalized


@dataclass(frozen=True)
class TrackingField:
    source_field: str
    metric: str
    unit: str
    denominator: str = "pitch"
    available_from: date | None = None
    estimate_flag_fields: tuple[str, ...] = ()


# Values are stored in the source's documented raw units. Conversion belongs in
# a separately versioned downstream feature, never in this normalization layer.
TRACKING_FIELDS = (
    TrackingField("release_speed", "release_speed", "mph"),
    TrackingField("release_pos_x", "release_position_x", "feet"),
    TrackingField("release_pos_z", "release_position_z", "feet"),
    TrackingField("plate_x", "plate_x", "feet"),
    TrackingField("plate_z", "plate_z", "feet"),
    TrackingField("sz_top", "strike_zone_top", "feet"),
    TrackingField("sz_bot", "strike_zone_bottom", "feet"),
    TrackingField("pfx_x", "pitch_break_x", "feet"),
    TrackingField("pfx_z", "pitch_break_z", "feet"),
    TrackingField("vx0", "initial_velocity_x", "feet_per_second"),
    TrackingField("vy0", "initial_velocity_y", "feet_per_second"),
    TrackingField("vz0", "initial_velocity_z", "feet_per_second"),
    TrackingField("ax", "acceleration_x", "feet_per_second_squared"),
    TrackingField("ay", "acceleration_y", "feet_per_second_squared"),
    TrackingField("az", "acceleration_z", "feet_per_second_squared"),
    TrackingField("effective_speed", "effective_speed", "mph"),
    TrackingField("release_spin_rate", "release_spin_rate", "revolutions_per_minute"),
    TrackingField("release_extension", "release_extension", "feet"),
    TrackingField("spin_axis", "spin_axis", "degrees"),
    TrackingField(
        "launch_speed", "exit_velocity", "mph", "batted_ball",
        estimate_flag_fields=("launch_speed_is_estimated", "is_launch_speed_estimated"),
    ),
    TrackingField(
        "launch_angle", "launch_angle", "degrees", "batted_ball",
        estimate_flag_fields=("launch_angle_is_estimated", "is_launch_angle_estimated"),
    ),
    TrackingField("hit_distance_sc", "hit_distance", "feet", "batted_ball"),
    TrackingField("hc_x", "hit_coordinate_x", "savant_chart_coordinate", "batted_ball"),
    TrackingField("hc_y", "hit_coordinate_y", "savant_chart_coordinate", "batted_ball"),
    TrackingField("estimated_ba_using_speedangle", "provider_estimated_ba", "probability", "batted_ball"),
    TrackingField("estimated_woba_using_speedangle", "provider_estimated_woba", "woba", "batted_ball"),
    TrackingField("woba_value", "woba_value", "woba", "plate_appearance"),
    TrackingField("woba_denom", "woba_denominator", "count", "plate_appearance"),
    TrackingField("bat_speed", "bat_speed", "mph", "swing", date(2024, 1, 1)),
    TrackingField("swing_length", "swing_length", "feet", "swing", date(2024, 1, 1)),
)

FIELD_BY_SOURCE = {field.source_field: field for field in TRACKING_FIELDS}
REQUIRED_KEY_FIELDS = ("game_pk", "game_date", "at_bat_number", "pitch_number")


class StatcastPayloadError(ValueError):
    """A source response cannot be safely interpreted as a complete CSV."""


class TruncatedStatcastPayload(StatcastPayloadError):
    """A response has structural evidence of truncation and should be split."""


@dataclass(frozen=True)
class StatcastBatch:
    pitches: tuple[dict[str, Any], ...]
    observations: tuple[dict[str, Any], ...]
    quarantine: tuple[dict[str, Any], ...]
    poison_columns_present: tuple[str, ...]
    source_columns: tuple[str, ...]


@dataclass(frozen=True)
class DeclaredTrackingContract:
    """Normalized source-declared coverage and observations outside pitch CSV grain."""

    provenance: str
    coverage: tuple[dict[str, Any], ...]
    observations: tuple[dict[str, Any], ...]


def normalize_tracking_contract(
    value: Mapping[str, Any], *, provenance: str
) -> DeclaredTrackingContract:
    """Validate provider-independent coverage declarations without inventing observations."""
    if provenance not in {"synthetic", "real"}:
        raise ValueError("tracking declaration provenance must be 'synthetic' or 'real'")
    declared_eras = {row.get("era_id"): row for row in value.get("measurement_eras", ())}
    for era in MEASUREMENT_ERAS:
        declared = declared_eras.get(era.era_id)
        if declared is None:
            raise ValueError(f"tracking contract lacks measurement era {era.era_id}")
        for field in ("plate_location_reference", "strike_zone_bounds"):
            if declared.get(field) != getattr(era, field):
                raise ValueError(f"incompatible coordinate era definition for {era.era_id}")

    coverage: list[dict[str, Any]] = []
    valid_states = {"structurally_unavailable", "partially_observed", "uncovered", "observed"}
    seen_coverage: set[str] = set()
    for source in value.get("coverage", ()):
        row = dict(source)
        coverage_id = str(row.get("coverage_id") or "")
        if not coverage_id or coverage_id in seen_coverage:
            raise ValueError("tracking coverage IDs must be present and unique")
        seen_coverage.add(coverage_id)
        state = row.get("state")
        eligible, observed = row.get("eligible"), row.get("observed")
        if (state not in valid_states or type(eligible) is not int or type(observed) is not int or
                eligible < 0 or observed < 0 or observed > eligible):
            raise ValueError(f"invalid tracking coverage declaration {coverage_id}")
        if state in {"structurally_unavailable", "uncovered"} and observed != 0:
            raise ValueError(f"unavailable tracking coverage cannot be observed: {coverage_id}")
        if state == "partially_observed" and not (0 < observed < eligible):
            raise ValueError(f"partial tracking coverage requires partial counts: {coverage_id}")
        if state == "observed" and observed != eligible:
            raise ValueError(f"observed tracking coverage requires complete counts: {coverage_id}")
        row["normalization_schema_version"] = NORMALIZATION_SCHEMA_VERSION
        coverage.append(row)

    observations: list[dict[str, Any]] = []
    seen_observations: set[str] = set()
    for source in value.get("observations", ()):
        row = dict(source)
        observation_id = str(row.get("observation_id") or "")
        if not observation_id or observation_id in seen_observations:
            raise ValueError("tracking observation IDs must be present and unique")
        seen_observations.add(observation_id)
        season = _integer(row.get("season"), positive=True)
        if season is None:
            raise ValueError(f"tracking observation lacks a valid season: {observation_id}")
        if "plate_x" in row or "plate_z" in row:
            validate_measurement_era(date(season, 7, 1), str(row.get("measurement_era") or ""))
        data_state = row.get("data_state")
        raw_value = row.get("value")
        if data_state == "measured_zero" and (type(raw_value) not in {int, float} or raw_value != 0):
            raise ValueError(f"measured zero must contain numeric zero: {observation_id}")
        if data_state in {"missing", "uncovered", "structurally_unavailable"} and raw_value is not None:
            raise ValueError(f"missing tracking observation must have null value: {observation_id}")
        if data_state == "provider_estimated" and type(raw_value) not in {int, float}:
            raise ValueError(f"estimated tracking observation must be numeric: {observation_id}")
        row["normalization_schema_version"] = NORMALIZATION_SCHEMA_VERSION
        observations.append(row)
    return DeclaredTrackingContract(provenance, tuple(coverage), tuple(observations))


def _strict_csv(payload: bytes) -> tuple[tuple[str, ...], list[dict[str, str]]]:
    if not payload:
        raise TruncatedStatcastPayload("empty Statcast response")
    if b"\x00" in payload:
        raise TruncatedStatcastPayload("Statcast response contains a NUL byte")
    try:
        text = payload.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise TruncatedStatcastPayload("Statcast response is not complete UTF-8") from exc
    if text.lstrip().lower().startswith(("<html", "<!doctype")):
        raise StatcastPayloadError("Statcast endpoint returned HTML, not CSV")
    try:
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        records = list(reader)
    except csv.Error as exc:
        raise TruncatedStatcastPayload(f"malformed Statcast CSV: {exc}") from exc
    if not records or not records[0] or any(not value.strip() for value in records[0]):
        raise StatcastPayloadError("Statcast CSV lacks a valid header")
    header = tuple(value.strip() for value in records[0])
    if len(set(header)) != len(header):
        raise StatcastPayloadError("Statcast CSV has duplicate field names")
    missing = sorted(set(REQUIRED_KEY_FIELDS) - set(header))
    if missing:
        raise StatcastPayloadError(f"Statcast CSV lacks required fields: {', '.join(missing)}")
    rows: list[dict[str, str]] = []
    for line_number, values in enumerate(records[1:], 2):
        if len(values) == 1 and not values[0] and line_number == len(records):
            continue
        if len(values) != len(header):
            raise TruncatedStatcastPayload(
                f"Statcast CSV row {line_number} has {len(values)} fields; expected {len(header)}"
            )
        rows.append(dict(zip(header, values, strict=True)))
    return header, rows


def _integer(value: object, *, positive: bool = False) -> int | None:
    if isinstance(value, str):
        value = value.strip()
        if not value or not value.lstrip("-").isdigit():
            return None
        value = int(value)
    if type(value) is not int or (positive and value <= 0) or (not positive and value < 0):
        return None
    return value


def _float(value: object) -> float | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = float(value)
    except ValueError:
        return None
    if parsed != parsed or parsed in {float("inf"), float("-inf")}:
        return None
    return parsed


def _truth(value: str | None) -> bool | None:
    if value is None or not value.strip():
        return None
    lowered = value.strip().lower()
    if lowered in {"1", "true", "yes", "y", "estimated", "e"}:
        return True
    if lowered in {"0", "false", "no", "n", "measured", "m"}:
        return False
    return None


def _applicable(field: TrackingField, row: Mapping[str, str]) -> bool:
    if field.denominator == "pitch":
        return True
    if field.denominator == "batted_ball":
        return row.get("type", "").strip().upper() == "X"
    if field.denominator == "swing":
        description = row.get("description", "").strip().lower()
        return (row.get("type", "").strip().upper() == "X" or
                any(token in description for token in ("swing", "foul", "in play")))
    if field.denominator == "plate_appearance":
        return bool(row.get("events", "").strip())
    raise ValueError(f"unknown tracking denominator: {field.denominator}")


def _measurement_status(field: TrackingField, row: Mapping[str, str], value: float | None) -> str | None:
    if value is None:
        return None
    if field.source_field.startswith("estimated_"):
        return "provider_estimated"
    for flag in field.estimate_flag_fields:
        if flag in row:
            value_is_estimated = _truth(row.get(flag))
            if value_is_estimated is not None:
                return "provider_estimated" if value_is_estimated else "measured"
    # A non-null tracking value is not proof that the provider directly measured it.
    return "reported_unspecified"


def normalize_statcast_csv(
    payload: bytes,
    *,
    source_id: str,
    level: str,
    source_revision: str,
    raw_artifact: str,
    expected_start: date | None = None,
    expected_end: date | None = None,
    expected_season: int | None = None,
) -> StatcastBatch:
    """Normalize one complete source CSV without inventing source identifiers."""
    if source_id not in {"baseball_savant_mlb", "baseball_savant_milb"}:
        raise ValueError("unsupported Statcast source")
    header, source_rows = _strict_csv(payload)
    source_schema_version = "savant-csv-header:" + hashlib.sha256(
        json.dumps(header, separators=(",", ":")).encode()
    ).hexdigest()[:16]
    poison = tuple(sorted(set(header) & PROHIBITED_FORWARD_LOOKING_FEATURES))
    pitches: list[dict[str, Any]] = []
    observations: list[dict[str, Any]] = []
    quarantine: list[dict[str, Any]] = []

    for source_row_number, row in enumerate(source_rows, 2):
        game_pk = _integer(row.get("game_pk"), positive=True)
        pa_number = _integer(row.get("at_bat_number"), positive=True)
        pitch_number = _integer(row.get("pitch_number"), positive=True)
        try:
            game_date = date.fromisoformat(row.get("game_date", ""))
        except ValueError:
            game_date = None
        bad_keys = [name for name, value in (
            ("game_pk", game_pk), ("game_date", game_date),
            ("at_bat_number", pa_number), ("pitch_number", pitch_number),
        ) if value is None]
        if bad_keys:
            quarantine.append({
                "reason": "missing_or_invalid_source_key",
                "source_row_number": source_row_number,
                "fields": bad_keys,
                "raw_key_values": {name: row.get(name) for name in REQUIRED_KEY_FIELDS},
                "raw_artifact": raw_artifact,
            })
            continue
        assert game_date is not None and game_pk is not None and pa_number is not None and pitch_number is not None
        if ((expected_start is not None and game_date < expected_start) or
                (expected_end is not None and game_date > expected_end) or
                (expected_season is not None and game_date.year != expected_season)):
            quarantine.append({
                "reason": "row_outside_request_partition",
                "source_row_number": source_row_number,
                "game_pk": game_pk,
                "game_date": game_date.isoformat(),
                "raw_artifact": raw_artifact,
            })
            continue
        era = measurement_era_for(game_date)
        pitcher = _integer(row.get("pitcher"), positive=True)
        batter = _integer(row.get("batter"), positive=True)
        missing_identities = [name for name, value in (("pitcher", pitcher), ("batter", batter))
                              if value is None]
        if missing_identities:
            quarantine.append({
                "reason": "missing_or_invalid_participant_identity",
                "source_row_number": source_row_number,
                "game_pk": game_pk,
                "at_bat_number": pa_number,
                "pitch_number": pitch_number,
                "fields": missing_identities,
                "raw_artifact": raw_artifact,
            })
        game_id = f"game:mlb_statsapi:{game_pk}"
        pa_id = f"savant:{pa_number}"
        pitch = {
            "game_id": game_id,
            "plate_appearance_id": pa_id,
            "pitch_number": pitch_number,
            "source_id": source_id,
            "source_game_id": str(game_pk),
            "source_plate_appearance_number": pa_number,
            "source_pitch_number": pitch_number,
            "source_sv_id": row.get("sv_id") or None,  # documented nonunique; never a key
            "game_date": game_date.isoformat(),
            "season": game_date.year,
            "level": level,
            "venue_id": row.get("venue_id") or None,
            "pitcher_person_id": (stable_internal_id("person", "mlb_statsapi", pitcher)
                                    if pitcher is not None else None),
            "batter_person_id": (stable_internal_id("person", "mlb_statsapi", batter)
                                   if batter is not None else None),
            "pitch_type": row.get("pitch_type") or None,
            "description": row.get("description") or None,
            "events": row.get("events") or None,
            "source_revision": source_revision,
            "source_revisions": [source_revision],
            "raw_artifact": raw_artifact,
            "raw_artifacts": [raw_artifact],
            "normalization_schema_version": NORMALIZATION_SCHEMA_VERSION,
            "source_schema_version": source_schema_version,
            "measurement_era": era.era_id,
        }
        pitches.append(pitch)
        for field in TRACKING_FIELDS:
            applicable = _applicable(field, row)
            raw_value = row.get(field.source_field, "")
            value = _float(raw_value)
            if raw_value.strip() and value is None:
                quarantine.append({
                    "reason": "invalid_tracking_value",
                    "source_row_number": source_row_number,
                    "game_pk": game_pk,
                    "at_bat_number": pa_number,
                    "pitch_number": pitch_number,
                    "field": field.source_field,
                    "raw_value": raw_value,
                    "raw_artifact": raw_artifact,
                })
            if not applicable:
                missingness = Missingness.NOT_APPLICABLE.value
                value = None
            elif field.available_from is not None and game_date < field.available_from:
                missingness = Missingness.STRUCTURALLY_UNAVAILABLE.value
                value = None
            elif value is None:
                missingness = Missingness.MISSING.value
            elif value == 0:
                missingness = Missingness.MEASURED_ZERO.value
            else:
                missingness = Missingness.OBSERVED.value
            observations.append({
                "source_id": source_id,
                "observation_id": f"{game_pk}:{pa_number}:{pitch_number}:{field.metric}",
                "source_revision": source_revision,
                "source_revisions": [source_revision],
                "game_id": game_id,
                "source_game_id": str(game_pk),
                "plate_appearance_id": pa_id,
                "source_plate_appearance_number": pa_number,
                "pitch_number": pitch_number,
                "game_date": game_date.isoformat(),
                "season": game_date.year,
                "level": level,
                "venue_id": row.get("venue_id") or None,
                "metric": field.metric,
                "source_field": field.source_field,
                "value": value,
                "raw_value": raw_value if raw_value != "" else None,
                "unit": field.unit,
                "denominator": field.denominator,
                "missingness": missingness,
                "measurement_status": _measurement_status(field, row, value),
                "measurement_era": era.era_id,
                "plate_location_reference": era.plate_location_reference,
                "strike_zone_bounds": era.strike_zone_bounds,
                "normalization_schema_version": NORMALIZATION_SCHEMA_VERSION,
                "source_schema_version": source_schema_version,
                "raw_artifact": raw_artifact,
                "raw_artifacts": [raw_artifact],
            })
    return StatcastBatch(tuple(pitches), tuple(observations), tuple(quarantine), poison, header)


def _comparison(row: Mapping[str, Any], ignored: set[str]) -> bytes:
    value = {key: item for key, item in row.items() if key not in ignored}
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()


def merge_statcast_batches(batches: Sequence[StatcastBatch]) -> StatcastBatch:
    """Deduplicate exact team-scoped results and quarantine conflicting source keys."""
    pitch_by_key: dict[tuple[Any, ...], dict[str, Any]] = {}
    conflicted: set[tuple[Any, ...]] = set()
    quarantine = [dict(row) for batch in batches for row in batch.quarantine]
    ignored = {"source_revision", "source_revisions", "raw_artifact", "raw_artifacts"}
    for batch in batches:
        for incoming_value in batch.pitches:
            incoming = dict(incoming_value)
            key = (incoming["game_id"], incoming["plate_appearance_id"], incoming["pitch_number"])
            if key in conflicted:
                continue
            existing = pitch_by_key.get(key)
            if existing is None:
                pitch_by_key[key] = incoming
                continue
            if _comparison(existing, ignored) != _comparison(incoming, ignored):
                quarantine.append({
                    "reason": "conflicting_duplicate_pitch_key",
                    "game_id": key[0],
                    "plate_appearance_id": key[1],
                    "pitch_number": key[2],
                    "raw_artifacts": sorted(set(existing["raw_artifacts"] + incoming["raw_artifacts"])),
                })
                del pitch_by_key[key]
                conflicted.add(key)
                continue
            existing["raw_artifacts"] = sorted(set(existing["raw_artifacts"] + incoming["raw_artifacts"]))
            existing["source_revisions"] = sorted(set(existing["source_revisions"] + incoming["source_revisions"]))

    accepted = set(pitch_by_key)
    observation_by_key: dict[tuple[Any, ...], dict[str, Any]] = {}
    for batch in batches:
        for incoming_value in batch.observations:
            incoming = dict(incoming_value)
            pitch_key = (incoming["game_id"], incoming["plate_appearance_id"], incoming["pitch_number"])
            if pitch_key not in accepted:
                continue
            key = (*pitch_key, incoming["metric"])
            existing = observation_by_key.get(key)
            if existing is None:
                observation_by_key[key] = incoming
                continue
            if _comparison(existing, ignored | {"observation_id"}) != _comparison(
                incoming, ignored | {"observation_id"}
            ):
                # A metric conflict makes the whole pitch unsafe, not merely that field.
                conflicted.add(pitch_key)
                quarantine.append({
                    "reason": "conflicting_duplicate_tracking_value",
                    "game_id": pitch_key[0],
                    "plate_appearance_id": pitch_key[1],
                    "pitch_number": pitch_key[2],
                    "metric": incoming["metric"],
                    "raw_artifacts": sorted(set(existing["raw_artifacts"] + incoming["raw_artifacts"])),
                })
            else:
                existing["raw_artifacts"] = sorted(set(existing["raw_artifacts"] + incoming["raw_artifacts"]))
                existing["source_revisions"] = sorted(set(existing["source_revisions"] + incoming["source_revisions"]))

    for key in conflicted:
        pitch_by_key.pop(key, None)
    observations = [row for key, row in observation_by_key.items() if key[:3] not in conflicted]
    pitches = [pitch_by_key[key] for key in sorted(pitch_by_key)]
    observations.sort(key=lambda row: (row["game_id"], row["plate_appearance_id"], row["pitch_number"], row["metric"]))
    poison = tuple(sorted({field for batch in batches for field in batch.poison_columns_present}))
    columns = tuple(sorted({field for batch in batches for field in batch.source_columns}))
    return StatcastBatch(tuple(pitches), tuple(observations), tuple(quarantine), poison, columns)


def tracking_coverage(batch: StatcastBatch) -> list[dict[str, Any]]:
    """Compute auditable per-field denominators at the physical partition grain."""
    groups: dict[tuple[Any, ...], list[Mapping[str, Any]]] = {}
    for row in batch.observations:
        key = (row["source_id"], row["season"], row["level"], row["game_date"],
               row.get("venue_id"), row["measurement_era"], row["metric"])
        groups.setdefault(key, []).append(row)
    result = []
    for key in sorted(groups, key=lambda item: tuple("" if v is None else str(v) for v in item)):
        rows = groups[key]
        states = {state: 0 for state in Missingness}
        statuses = {"measured": 0, "provider_estimated": 0, "reported_unspecified": 0}
        for row in rows:
            states[Missingness(row["missingness"])] += 1
            status = row.get("measurement_status")
            if status in statuses:
                statuses[status] += 1
        eligible = len(rows) - states[Missingness.NOT_APPLICABLE]
        observed = states[Missingness.OBSERVED] + states[Missingness.MEASURED_ZERO]
        source_id, season, level, game_date, venue_id, era_id, metric = key
        result.append({
            "coverage_id": hashlib.sha256(json.dumps(key, default=str).encode()).hexdigest()[:24],
            "source_id": source_id,
            "season": season,
            "level": level,
            "game_date": game_date,
            "venue_id": venue_id,
            "metric": metric,
            "eligible": eligible,
            "observed": observed,
            "measured": statuses["measured"],
            "provider_estimated": statuses["provider_estimated"],
            "reported_unspecified": statuses["reported_unspecified"],
            "missing": states[Missingness.MISSING],
            "structurally_unavailable": states[Missingness.STRUCTURALLY_UNAVAILABLE],
            "not_applicable": states[Missingness.NOT_APPLICABLE],
            "measurement_era": era_id,
            "normalization_schema_version": NORMALIZATION_SCHEMA_VERSION,
        })
    return result


def preserve_universal_rows(
    universal_rows: Iterable[Mapping[str, Any]],
    tracking_by_person: Mapping[str, Mapping[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Optional tracking is a left attachment; absence can never remove universals."""
    tracking_by_person = tracking_by_person or {}
    output = []
    for value in universal_rows:
        row = dict(value)
        person_id = row.get("person_id")
        row["tracking"] = (dict(tracking_by_person[person_id])
                           if person_id in tracking_by_person else None)
        row["tracking_lane"] = "observed" if row["tracking"] is not None else "unavailable"
        output.append(row)
    return output


def reconcile_tracking_with_canonical(
    batch: StatcastBatch,
    *,
    canonical_games: Iterable[Mapping[str, Any]] = (),
    canonical_plate_appearances: Iterable[Mapping[str, Any]] = (),
    expected_totals: Mapping[str | int, Mapping[str, int]] | None = None,
    expected_game_ids: Iterable[str | int] = (),
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compare source totals and admit a PA crosswalk only when it is corroborated.

    Savant ``at_bat_number`` and StatsAPI ``atBatIndex`` are separate provider
    meanings. An offset is recorded only when every PA in a complete game maps
    one-to-one and any available batter/pitcher identities agree.
    """
    game_index: dict[str, Mapping[str, Any]] = {}
    for row in canonical_games:
        source_game_id = row.get("source_game_id")
        if source_game_id is None:
            continue
        key = str(source_game_id)
        if key in game_index and dict(game_index[key]) != dict(row):
            raise ValueError(f"conflicting canonical game rows for {key}")
        game_index[key] = row
    pa_by_game: dict[str, list[Mapping[str, Any]]] = {}
    for row in canonical_plate_appearances:
        pa_by_game.setdefault(str(row.get("game_id")), []).append(row)
    pitches_by_game: dict[str, list[Mapping[str, Any]]] = {}
    for row in batch.pitches:
        pitches_by_game.setdefault(str(row["source_game_id"]), []).append(row)
    reports: list[dict[str, Any]] = []
    crosswalk: list[dict[str, Any]] = []
    expected_totals = expected_totals or {}
    expected_ids = {str(value) for value in expected_game_ids}
    expected_ids.update(str(value) for value in expected_totals)

    for source_game_id in sorted(set(pitches_by_game) | expected_ids):
        pitches = pitches_by_game.get(source_game_id, [])
        unique_pas = sorted({int(row["source_plate_appearance_number"]) for row in pitches})
        canonical_game = game_index.get(source_game_id)
        if game_index and canonical_game is None:
            reports.append({"source_game_id": source_game_id, "status": "unmatched_game",
                            "observed_pitch_count": len(pitches), "observed_pa_count": len(unique_pas)})
        totals = expected_totals.get(source_game_id)
        if totals is None and source_game_id.isdigit():
            totals = expected_totals.get(int(source_game_id))
        totals = totals or {}
        for field, observed in (("pitch_count", len(pitches)), ("plate_appearance_count", len(unique_pas))):
            expected = totals.get(field)
            if expected is not None and expected != observed:
                reports.append({"source_game_id": source_game_id, "status": "count_mismatch",
                                "field": field, "expected": expected, "observed": observed})
        if source_game_id in expected_ids and not pitches:
            if not totals or any(value != 0 for value in totals.values()):
                reports.append({"source_game_id": source_game_id, "status": "missing_game",
                                "observed_pitch_count": 0, "observed_pa_count": 0})
            else:
                reports.append({"source_game_id": source_game_id, "status": "zero_eligible",
                                "observed_pitch_count": 0, "observed_pa_count": 0})
            continue
        if canonical_game is None:
            continue
        canonical_rows = pa_by_game.get(str(canonical_game.get("game_id")), [])
        if not canonical_rows or len(canonical_rows) != len(unique_pas):
            reports.append({"source_game_id": source_game_id, "status": "pa_crosswalk_unverified",
                            "reason": "canonical_and_savant_pa_counts_differ_or_are_absent",
                            "canonical_pa_count": len(canonical_rows), "savant_pa_count": len(unique_pas)})
            continue
        canonical_by_number: dict[int, Mapping[str, Any]] = {}
        for row in canonical_rows:
            try:
                canonical_by_number[int(str(row["plate_appearance_id"]))] = row
            except (KeyError, TypeError, ValueError):
                canonical_by_number = {}
                break
        savant_pa_rows = {
            number: [row for row in pitches if row["source_plate_appearance_number"] == number]
            for number in unique_pas
        }
        accepted_offset: int | None = None
        for offset in (0, -1):
            if set(number + offset for number in unique_pas) != set(canonical_by_number):
                continue
            identities_agree = True
            for number, savant_rows in savant_pa_rows.items():
                canonical = canonical_by_number[number + offset]
                source_batters = {row.get("batter_person_id") for row in savant_rows
                                  if row.get("batter_person_id") is not None}
                canonical_batter = canonical.get("person_id")
                if canonical_batter is not None and source_batters and source_batters != {canonical_batter}:
                    identities_agree = False
                # A legal mid-PA pitching change can produce multiple Savant pitchers.
                # The canonical PA pitcher must match at least one, not necessarily pitch 1.
                source_pitchers = {row.get("pitcher_person_id") for row in savant_rows
                                   if row.get("pitcher_person_id") is not None}
                canonical_pitcher = canonical.get("pitcher_person_id")
                if (canonical_pitcher is not None and source_pitchers and
                        canonical_pitcher not in source_pitchers):
                    identities_agree = False
            if identities_agree:
                accepted_offset = offset
                break
        if accepted_offset is None:
            reports.append({"source_game_id": source_game_id, "status": "pa_crosswalk_unverified",
                            "reason": "numbering_or_identity_not_corroborated"})
            continue
        for number in unique_pas:
            crosswalk.append({
                "source_id": next(iter(pitches))["source_id"],
                "source_game_id": source_game_id,
                "source_plate_appearance_number": number,
                "game_id": canonical_game["game_id"],
                "canonical_plate_appearance_id": str(number + accepted_offset),
                "numbering_offset": accepted_offset,
                "match_method": "complete_game_numbering_and_identity",
            })
        reports.append({"source_game_id": source_game_id, "status": "matched",
                        "observed_pitch_count": len(pitches), "observed_pa_count": len(unique_pas),
                        "numbering_offset": accepted_offset})
    return reports, crosswalk


def _encoded(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), default=str) + "\n").encode()


def _immutable_json(path: Path, value: Any) -> None:
    payload = _encoded(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != payload:
            raise FileExistsError(f"immutable tracking artifact differs: {path}")
        return
    temporary = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        with temporary.open("xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _immutable_parquet(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pylist(list(rows))
    # Hive partition columns are represented by the directory path. Duplicating
    # them physically makes ordinary dataset readers merge a scalar field with
    # Arrow's dictionary-encoded partition field and fail.
    partition_columns = [name for name in ("season", "level", "game_date")
                         if name in table.column_names]
    if partition_columns:
        table = table.drop(partition_columns)
    if path.exists():
        if pq.ParquetFile(path).read().to_pylist() != table.to_pylist():
            raise FileExistsError(f"immutable tracking Parquet differs: {path}")
        return
    temporary = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        pq.write_table(table, temporary, compression="zstd")
        with temporary.open("rb") as stream:
            os.fsync(stream.fileno())
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _component(value: object) -> str:
    component = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value)).strip("._")
    if not component:
        raise ValueError("tracking partition component cannot be empty")
    return component


def write_tracking_snapshot(
    *,
    root: Path,
    batch: StatcastBatch,
    source_id: str,
    request_scope: Mapping[str, Any],
    raw_partitions: Sequence[Mapping[str, Any]],
    reconciliation: Sequence[Mapping[str, Any]] = (),
    pa_crosswalk: Sequence[Mapping[str, Any]] = (),
    provenance: str = "real",
    input_lineage: Sequence[Mapping[str, Any]] = (),
    declared_contract: DeclaredTrackingContract | None = None,
) -> dict[str, Any]:
    """Write immutable date-partitioned tracking data and its auditable manifest."""
    if source_id not in {"baseball_savant_mlb", "baseball_savant_milb"}:
        raise ValueError("unsupported tracking source")
    if provenance not in {"real", "synthetic"}:
        raise ValueError("tracking snapshot provenance must be 'real' or 'synthetic'")
    if declared_contract is not None:
        if declared_contract.provenance != provenance:
            raise ValueError("declared tracking provenance must match snapshot provenance")
        if provenance == "real":
            raise ValueError(
                "real declared tracking contracts require independently hashed source proof"
            )
    for row in input_lineage:
        required = {"role", "path", "sha256", "row_count"}
        if not required <= set(row):
            raise ValueError(f"input lineage lacks fields: {', '.join(sorted(required - set(row)))}")
        if not re.fullmatch(r"[0-9a-f]{64}", str(row["sha256"])):
            raise ValueError("input lineage sha256 must be a lowercase content hash")
        if type(row["row_count"]) is not int or row["row_count"] < 0:
            raise ValueError("input lineage row_count must be a nonnegative integer")
    digest_value = {
        "source_id": source_id,
        "request_scope": dict(request_scope),
        "pitches": list(batch.pitches),
        "observations": list(batch.observations),
        "quarantine": list(batch.quarantine),
        "raw_partitions": list(raw_partitions),
        "reconciliation": list(reconciliation),
        "pa_crosswalk": list(pa_crosswalk),
        "input_lineage": sorted((dict(row) for row in input_lineage),
                                key=lambda row: json.dumps(row, sort_keys=True, default=str)),
        "declared_coverage": list(declared_contract.coverage) if declared_contract else [],
        "declared_observations": list(declared_contract.observations) if declared_contract else [],
        "declared_contract_provenance": declared_contract.provenance if declared_contract else None,
        "normalization_schema_version": NORMALIZATION_SCHEMA_VERSION,
        "source_schema_versions": sorted({row["source_schema_version"] for row in batch.pitches}),
        "source_columns": list(batch.source_columns),
    }
    digest = hashlib.sha256(_encoded(digest_value)).hexdigest()
    seasons = sorted({int(row["season"]) for row in batch.pitches})
    snapshot_id = f"tracking-{source_id.removeprefix('baseball_savant_')}-{seasons[0] if seasons else 'empty'}-{digest[:16]}"
    snapshot = contained_path(root, Path("tracking/snapshots") / snapshot_id)
    artifacts: list[dict[str, Any]] = []
    coverage = tracking_coverage(batch)

    partitions = sorted({(row["season"], row["level"], row["game_date"])
                         for row in batch.pitches}, key=lambda value: tuple(map(str, value)))
    for season, level, game_date_value in partitions:
        relative = (Path("tracking/snapshots") / snapshot_id /
                    f"source={_component(source_id)}" / f"season={season}" /
                    f"level={_component(level)}" / f"game_date={game_date_value}")
        partition_pitches = [row for row in batch.pitches
                             if (row["season"], row["level"], row["game_date"]) == (season, level, game_date_value)]
        partition_observations = [row for row in batch.observations
                                  if (row["season"], row["level"], row["game_date"]) == (season, level, game_date_value)]
        partition_coverage = [row for row in coverage
                              if (row["season"], row["level"], row["game_date"]) == (season, level, game_date_value)]
        for filename, rows in (("pitch.parquet", partition_pitches),
                               ("tracking_observation.parquet", partition_observations),
                               ("coverage.parquet", partition_coverage)):
            path = contained_path(root, relative / filename)
            _immutable_parquet(path, rows)
            artifacts.append({"path": str(path.relative_to(root)), "sha256": sha256_file(path),
                              "row_count": len(rows), "kind": filename.removesuffix(".parquet")})

    json_artifacts = {
        "quarantine.json": list(batch.quarantine),
        "reconciliation.json": list(reconciliation),
        "plate_appearance_crosswalk.json": list(pa_crosswalk),
        "declared_coverage.json": list(declared_contract.coverage) if declared_contract else [],
        "declared_tracking_observation.json": (
            list(declared_contract.observations) if declared_contract else []
        ),
        "prohibited_forward_looking_features.json": {
            "schema_version": "1.0.0",
            "fields": sorted(PROHIBITED_FORWARD_LOOKING_FEATURES),
            "columns_seen_in_raw_only": list(batch.poison_columns_present),
            "normalized_feature_fields": sorted(field.metric for field in TRACKING_FIELDS),
        },
    }
    validate_feature_fields(json_artifacts["prohibited_forward_looking_features.json"]["normalized_feature_fields"])
    for filename, value in json_artifacts.items():
        path = contained_path(root, Path("tracking/snapshots") / snapshot_id / filename)
        _immutable_json(path, value)
        row_count = len(value.get("fields", [])) if isinstance(value, dict) else len(value)
        artifacts.append({"path": str(path.relative_to(root)), "sha256": sha256_file(path),
                          "row_count": row_count, "kind": filename.removesuffix(".json")})

    # Raw payloads remain in the immutable content store. These immutable indices
    # give them the required source/season/level/date physical partition without
    # copying or mutating provider bytes.
    raw_partition_artifacts = []
    for row in raw_partitions:
        required = {"season", "level", "date_from", "date_to", "metadata_path", "payload_sha256"}
        if not required <= set(row):
            raise ValueError(f"raw partition lacks fields: {', '.join(sorted(required - set(row)))}")
        filename = f"{row['payload_sha256']}.{hashlib.sha256(_encoded(row)).hexdigest()[:12]}.json"
        relative = (Path("raw_partitions") / _component(source_id) /
                    f"season={int(row['season'])}" / f"level={_component(row['level'])}" /
                    f"game_date={_component(row['date_from'])}_to_{_component(row['date_to'])}" / filename)
        path = contained_path(root, relative)
        _immutable_json(path, dict(row))
        raw_partition_artifacts.append({"path": str(relative), "sha256": sha256_file(path),
                                        "payload_sha256": row["payload_sha256"],
                                        "metadata_path": row["metadata_path"]})

    manifest = {
        "schema_version": "1.0.0",
        "normalization_schema_version": NORMALIZATION_SCHEMA_VERSION,
        "snapshot_id": snapshot_id,
        "source_id": source_id,
        "provenance": provenance,
        "declared_contract_provenance": (
            declared_contract.provenance if declared_contract else None
        ),
        "source_vintage": "retrospective_archived_retrieval",
        "request_scope": dict(request_scope),
        "source_schema_versions": digest_value["source_schema_versions"],
        "source_columns": digest_value["source_columns"],
        "measurement_eras": [era.__dict__ | {
            "valid_from": era.valid_from.isoformat() if era.valid_from else None,
            "valid_through": era.valid_through.isoformat() if era.valid_through else None,
        } for era in MEASUREMENT_ERAS],
        "pitch_count": len(batch.pitches),
        "tracking_observation_count": len(batch.observations),
        "coverage_row_count": len(coverage),
        "quarantine_count": len(batch.quarantine),
        "poison_columns_seen": list(batch.poison_columns_present),
        "artifacts": sorted(artifacts, key=lambda row: row["path"]),
        "raw_partitions": sorted(raw_partition_artifacts, key=lambda row: row["path"]),
        "input_lineage": sorted((dict(row) for row in input_lineage),
                                key=lambda row: json.dumps(row, sort_keys=True, default=str)),
        "reconciliation_count": len(reconciliation),
        "pa_crosswalk_count": len(pa_crosswalk),
        "universal_tables_required": False,
    }
    _immutable_json(snapshot / "manifest.json", manifest)
    return manifest
