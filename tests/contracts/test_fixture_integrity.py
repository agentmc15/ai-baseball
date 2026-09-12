from __future__ import annotations

import copy
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest


ROOT = Path(__file__).resolve().parents[2]
FIXTURE_ROOT = ROOT / "tests" / "fixtures" / "baseball"
MANIFEST_PATH = FIXTURE_ROOT / "manifest.json"


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _bundle() -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    manifest = _load(MANIFEST_PATH)
    files = {
        entry["path"]: _load(FIXTURE_ROOT / entry["path"])
        for entry in manifest["files"]
    }
    return manifest, files


def _utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    assert parsed.tzinfo is not None, f"timestamp is not timezone-aware: {value}"
    return parsed.astimezone(timezone.utc)


def _outs_from_notation(value: object) -> int:
    if not isinstance(value, str):
        raise ValueError("source innings notation must be a string, never a decimal")
    whole, separator, remainder = value.partition(".")
    if separator != "." or not whole.isdigit() or remainder not in {"0", "1", "2"}:
        raise ValueError(f"invalid baseball innings notation: {value!r}")
    return int(whole) * 3 + int(remainder)


def _feature_decision(row: dict[str, Any], cutoff: datetime) -> tuple[bool, str]:
    if row["available_at"] is None:
        return False, "availability_unknown"
    if _utc(row["event_at"]) > cutoff:
        return False, "event_after_cutoff"
    if _utc(row["available_at"]) > cutoff:
        return False, "available_after_cutoff"
    return True, "eligible"


def _label_is_mature(row: dict[str, Any], fit_cutoff: datetime) -> bool:
    target_end = _utc(row["target_end"])
    return target_end <= fit_cutoff and _utc(row["follow_up_complete_through"]) >= target_end


def _validate_bundle(files: dict[str, dict[str, Any]]) -> None:
    entities = files["synthetic/entities.json"]
    games = files["synthetic/games.json"]
    tracking = files["synthetic/tracking.json"]
    temporal = files["synthetic/temporal.json"]

    person_ids = [row["person_id"] for row in entities["people"]]
    if len(person_ids) != len(set(person_ids)):
        raise ValueError("duplicate person_id")
    people_by_id = {row["person_id"]: row for row in entities["people"]}

    event_ids = [row["event_id"] for row in games["canonical_batting_events"]]
    if len(event_ids) != len(set(event_ids)):
        raise ValueError("duplicate canonical event")
    known_event_ids = set(event_ids)
    known_game_ids = {row["game_id"] for row in games["games"]}
    for fetch in games["team_fetches"]:
        if fetch["game_id"] not in known_game_ids:
            raise ValueError("team fetch references unknown game")
        if not set(fetch["event_ids"]).issubset(known_event_ids):
            raise ValueError("team fetch references unknown event")

    for line in games["pitching_lines"]:
        outs = line.get("outs")
        if "innings_pitched" in line or type(outs) is not int or outs < 0:
            raise ValueError("pitching workload must use integer outs")
        try:
            expected_outs = _outs_from_notation(line["source_innings_notation"])
        except ValueError as exc:
            raise ValueError("pitching workload must use integer outs") from exc
        if outs != expected_outs:
            raise ValueError("pitching workload must use integer outs; notation disagrees")

    cutoff = _utc(temporal["feature_cutoff"])
    for row in temporal["observations"]:
        actual_eligible, actual_reason = _feature_decision(row, cutoff)
        if actual_eligible != row["expected_eligible"]:
            if actual_reason == "available_after_cutoff":
                raise ValueError("feature was available after cutoff")
            if actual_reason == "event_after_cutoff":
                raise ValueError("feature event after cutoff")
            raise ValueError(f"feature eligibility mismatch: {actual_reason}")
        if actual_reason != row["expected_reason"]:
            raise ValueError("feature eligibility reason mismatch")

    fit_cutoff = _utc(temporal["fit_cutoff"])
    for row in temporal["labels"]:
        actual_mature = _label_is_mature(row, fit_cutoff)
        if actual_mature != row["expected_mature"]:
            if _utc(row["target_end"]) > fit_cutoff:
                raise ValueError("label interval crosses fit cutoff")
            raise ValueError("label follow-up is immature")
        if actual_mature and row["value"] is None:
            raise ValueError("mature label lacks a value")
        if row["target"].endswith("mlb_pa") and row["value"] is not None and row["value"] > 0:
            debut = people_by_id[row["person_id"]]["mlb_debut"]
            if debut is None or _utc(f"{debut}T00:00:00Z") >= _utc(row["target_end"]):
                raise ValueError("positive MLB workload precedes debut")

    era_ids = {row["era_id"] for row in tracking["measurement_eras"]}
    for row in tracking["observations"]:
        era = row.get("measurement_era")
        if era is not None and era not in era_ids:
            raise ValueError("tracking observation has unknown measurement era")
    for row in tracking["coverage"]:
        if type(row["eligible"]) is not int or type(row["observed"]) is not int:
            raise ValueError("coverage counts must be integers")
        if not 0 <= row["observed"] <= row["eligible"]:
            raise ValueError("coverage observed count exceeds eligible count")


def test_manifest_hashes_match_exact_fixture_bytes() -> None:
    manifest = _load(MANIFEST_PATH)

    assert manifest["hash_algorithm"] == "sha256"
    assert manifest["network_required"] is False
    assert "manifest.json" not in {entry["path"] for entry in manifest["files"]}
    for entry in manifest["files"]:
        path = FIXTURE_ROOT / entry["path"]
        assert path.is_file()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"]
        assert entry["immutable_for_dependents"] is True


def test_source_samples_are_tiny_attributed_and_separate_from_synthetic() -> None:
    manifest, files = _bundle()
    probe_evidence = _load(ROOT / "tests" / "fixtures" / "sources" / "probe_evidence.json")
    probes = {row["id"]: row for row in probe_evidence["probes"]}
    source_entry = next(
        entry for entry in manifest["files"] if entry["path"].startswith("source_samples/")
    )
    source_samples = files[source_entry["path"]]

    assert source_entry["provenance"]["kind"] == "tiny_permitted_source_sample"
    assert source_samples["copied_from"] == "tests/fixtures/sources/probe_evidence.json"
    assert len(source_samples["samples"]) == manifest["expected"]["source_samples"]["sample_count"]
    assert {row["probe_id"] for row in source_samples["samples"]} == set(
        manifest["expected"]["source_samples"]["probe_ids"]
    )
    for row in source_samples["samples"]:
        assert row["attribution"]
        assert len(row["response_sha256"]) == 64
        assert row["source_id"] == probes[row["probe_id"]]["source_id"]
        assert row["response_sha256"] == probes[row["probe_id"]]["response"]["sha256"]
        assert row["attribution"] == probes[row["probe_id"]]["attribution"]
    for entry in manifest["files"]:
        if entry["path"].startswith("synthetic/"):
            assert entry["provenance"]["kind"] == "synthetic_adversarial"
            assert files[entry["path"]]["fixture_kind"] == "synthetic_adversarial"


def test_entity_and_roster_cases_are_explicit() -> None:
    manifest, files = _bundle()
    expected = manifest["expected"]["entities"]
    entities = files["synthetic/entities.json"]
    people = entities["people"]
    roster_events = entities["roster_events"]

    assert len(entities["organizations"]) == expected["organizations"] == 2
    assert len(people) == expected["people"]
    assert sum(row["display_name"] == "Jordan Lee" for row in people) == expected[
        "distinct_people_named_jordan_lee"
    ]
    assert {row["person_id"] for row in people if len(row["roles"]) > 1} == set(
        expected["two_way_people"]
    )
    assert {row["person_id"] for row in people if row["bats"] == "S"} == set(
        expected["switch_hitters"]
    )
    assert {row["person_id"] for row in people if row["mlb_debut"] is None} == set(
        expected["nondebutants"]
    )

    affiliate_orgs: dict[str, set[str]] = {}
    for row in entities["affiliate_periods"]:
        affiliate_orgs.setdefault(row["team_id"], set()).add(row["organization_id"])
    assert sum(len(orgs) > 1 for orgs in affiliate_orgs.values()) == expected[
        "historic_affiliate_changes"
    ]
    assert sum(row["event_type"] == "trade" for row in roster_events) == expected["trade_events"]
    assert sum(row["event_type"].startswith("rehab_") for row in roster_events) == expected[
        "rehab_events"
    ]
    assert sum(row["event_type"] == "release" for row in roster_events) == expected[
        "release_events"
    ]
    assert sum(row["event_type"] == "sign" for row in roster_events) == expected[
        "reentry_events"
    ]


def test_games_deduplicate_by_ids_and_totals_use_primitive_addition() -> None:
    manifest, files = _bundle()
    expected = manifest["expected"]["games"]
    games = files["synthetic/games.json"]

    assert len(games["team_fetches"]) == expected["raw_team_game_fetches"]
    assert len({row["game_id"] for row in games["team_fetches"]}) == expected["canonical_games"]
    assert sum(len(row["event_ids"]) for row in games["team_fetches"]) == expected[
        "raw_fetched_event_references"
    ]
    assert len({event for row in games["team_fetches"] for event in row["event_ids"]}) == expected[
        "canonical_batting_events"
    ]
    assert sum(row["doubleheader_number"] is not None for row in games["games"]) == expected[
        "doubleheader_games"
    ]
    assert sum(len(row.get("segments", [])) == 2 for row in games["games"]) == expected[
        "suspended_games"
    ]

    for field, expected_total in expected["batting_totals"].items():
        assert sum(row[field] for row in games["canonical_batting_events"]) == expected_total
    assert sum(row["outs"] for row in games["pitching_lines"]) == expected["pitching_outs"]
    assert {row["line_id"]: row["outs"] for row in games["pitching_lines"]} == expected[
        "pitching_outs_by_line"
    ]


def test_switch_hitting_uses_actual_side_against_pitcher_hand() -> None:
    manifest, files = _bundle()
    expected_pairs = {tuple(row) for row in manifest["expected"]["games"]["switch_side_pairs"]}
    switch_people = set(manifest["expected"]["entities"]["switch_hitters"])
    rows = [
        row
        for row in files["synthetic/games.json"]["canonical_batting_events"]
        if row["person_id"] in switch_people
    ]

    assert {(row["pitcher_throws"], row["actual_batting_side"]) for row in rows} == expected_pairs
    assert all(row["pitcher_throws"] != row["actual_batting_side"] for row in rows)


def test_temporal_eligibility_and_label_maturity_are_independently_derived() -> None:
    manifest, files = _bundle()
    expected = manifest["expected"]["temporal"]
    temporal = files["synthetic/temporal.json"]
    cutoff = _utc(expected["feature_cutoff"])

    decisions = {
        row["observation_id"]: _feature_decision(row, cutoff)
        for row in temporal["observations"]
    }
    assert {key for key, value in decisions.items() if value[0]} == set(
        expected["eligible_observation_ids"]
    )
    for reason, ids in expected["ineligible_by_reason"].items():
        assert {key for key, value in decisions.items() if value == (False, reason)} == set(ids)

    fit_cutoff = _utc(temporal["fit_cutoff"])
    maturity = {row["label_id"]: _label_is_mature(row, fit_cutoff) for row in temporal["labels"]}
    assert {key for key, value in maturity.items() if value} == set(expected["mature_label_ids"])
    assert {key for key, value in maturity.items() if not value} == set(
        expected["immature_label_ids"]
    )
    assert {
        row["label_id"]
        for row in temporal["labels"]
        if _utc(row["target_end"]) <= fit_cutoff
        and _utc(row["follow_up_complete_through"]) < _utc(row["target_end"])
    } == set(expected["elapsed_but_incomplete_follow_up_label_ids"])
    assert {
        row["label_id"] for row in temporal["labels"] if row["data_state"] == "genuine_zero"
    } == set(expected["genuine_zero_label_ids"])
    assert {
        row["label_id"]
        for row in temporal["labels"]
        if row["value"] is None and row["data_state"] != "genuine_zero"
    } == set(expected["absent_data_label_ids"])


def test_tracking_eras_coverage_absence_and_zero_are_distinct() -> None:
    manifest, files = _bundle()
    expected = manifest["expected"]["tracking"]
    tracking = files["synthetic/tracking.json"]
    coverage = {row["coverage_id"]: row for row in tracking["coverage"]}
    observations = tracking["observations"]
    eras = {row["era_id"]: row for row in tracking["measurement_eras"]}

    assert coverage["milb-2020"]["state"] == expected["milb_2020_state"]
    assert coverage["milb-2020"]["observed"] == expected["milb_2020_observed"]
    assert coverage["fsl-2021"]["level"] == expected["milb_2021_reclassified_level"]
    assert {
        row["observation_id"] for row in observations if row.get("data_state") == "uncovered"
    } == set(expected["uncovered_observation_ids"])
    assert {
        row["observation_id"]
        for row in observations
        if row.get("data_state") == "measured_zero"
    } == set(expected["measured_zero_observation_ids"])
    assert next(row for row in observations if row.get("data_state") == "uncovered")["value"] is None
    assert next(row for row in observations if row.get("data_state") == "measured_zero")["value"] == 0
    assert eras["statcast-through-2025"]["plate_location_reference"] == expected[
        "pre_2026_plate_reference"
    ]
    assert eras["statcast-2026-abs"]["plate_location_reference"] == expected[
        "from_2026_plate_reference"
    ]
    assert eras["statcast-2026-abs"]["strike_zone_bounds"] == expected[
        "from_2026_zone_definition"
    ]


def test_fixture_bundle_passes_independent_consistency_validator() -> None:
    _, files = _bundle()
    _validate_bundle(files)


def test_validator_rejects_duplicate_canonical_event() -> None:
    _, files = _bundle()
    case = copy.deepcopy(files)
    case["synthetic/games.json"]["canonical_batting_events"].append(
        copy.deepcopy(case["synthetic/games.json"]["canonical_batting_events"][0])
    )

    with pytest.raises(ValueError, match="duplicate canonical event"):
        _validate_bundle(case)


@pytest.mark.parametrize("mutation", ["decimal_field", "wrong_outs", "decimal_source"])
def test_validator_rejects_decimal_innings_mistakes(mutation: str) -> None:
    _, files = _bundle()
    case = copy.deepcopy(files)
    line = case["synthetic/games.json"]["pitching_lines"][0]
    if mutation == "decimal_field":
        line["innings_pitched"] = 5.2
    elif mutation == "wrong_outs":
        line["outs"] = 16
    else:
        line["source_innings_notation"] = 5.2

    with pytest.raises(ValueError, match="pitching workload must use integer outs"):
        _validate_bundle(case)


def test_validator_rejects_late_publication_marked_eligible() -> None:
    _, files = _bundle()
    case = copy.deepcopy(files)
    row = next(
        item
        for item in case["synthetic/temporal.json"]["observations"]
        if item["observation_id"] == "feature-late-revision"
    )
    row["expected_eligible"] = True

    with pytest.raises(ValueError, match="available after cutoff"):
        _validate_bundle(case)


def test_validator_rejects_future_feature_poison_marked_eligible() -> None:
    _, files = _bundle()
    case = copy.deepcopy(files)
    row = next(
        item
        for item in case["synthetic/temporal.json"]["observations"]
        if item["observation_id"] == "feature-future-poison"
    )
    row["expected_eligible"] = True

    with pytest.raises(ValueError, match="event after cutoff"):
        _validate_bundle(case)


def test_validator_rejects_multiyear_label_crossing_fit_cutoff() -> None:
    _, files = _bundle()
    case = copy.deepcopy(files)
    row = next(
        item
        for item in case["synthetic/temporal.json"]["labels"]
        if item["label_id"] == "label-multiyear-crosses-fit"
    )
    row["expected_mature"] = True

    with pytest.raises(ValueError, match="label interval crosses fit cutoff"):
        _validate_bundle(case)


def test_validator_allows_positive_workload_when_debut_is_inside_window() -> None:
    _, files = _bundle()
    _validate_bundle(files)


def test_validator_rejects_positive_mlb_workload_before_debut() -> None:
    _, files = _bundle()
    case = copy.deepcopy(files)
    person = next(
        item
        for item in case["synthetic/entities.json"]["people"]
        if item["person_id"] == "person-jl-hitter"
    )
    person["mlb_debut"] = "2025-04-02"

    with pytest.raises(ValueError, match="positive MLB workload precedes debut"):
        _validate_bundle(case)


def test_validator_rejects_elapsed_label_with_missing_followup_marked_zero_and_mature() -> None:
    _, files = _bundle()
    case = copy.deepcopy(files)
    row = next(
        item
        for item in case["synthetic/temporal.json"]["labels"]
        if item["label_id"] == "label-incomplete-followup"
    )
    assert _utc(row["target_end"]) <= _utc(case["synthetic/temporal.json"]["fit_cutoff"])
    row["value"] = 0
    row["data_state"] = "genuine_zero"
    row["expected_mature"] = True

    with pytest.raises(ValueError, match="label follow-up is immature"):
        _validate_bundle(case)
