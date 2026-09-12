from __future__ import annotations

from datetime import datetime, timezone

import pytest

from baseball_core.identity import (
    EventCategory, Person, RosterEvent, build_roster_intervals, historical_participant_ids,
    roster_at, stable_internal_id,
)
from mlb_engine.statsapi_identity import normalize_transactions
from pathlib import Path
import json


UTC = timezone.utc


def _event(event_id: str, person_id: str, category: EventCategory, when: int, **updates):
    values = dict(event_id=event_id, person_id=person_id, category=category,
        effective_at=datetime(2025, 1, when, tzinfo=UTC), source_id="fixture",
        source_revision="v1")
    values.update(updates)
    return RosterEvent(**values)


def test_trade_changes_organization_while_rehab_changes_only_playing_team() -> None:
    initial = {"p": ("org-a", "aaa-a", "AAA", datetime(2025, 1, 1, tzinfo=UTC))}
    events = [
        _event("trade", "p", EventCategory.TRADE, 2,
               from_organization_id="org-a", to_organization_id="org-b",
               from_team_id="aaa-a", to_team_id="mlb-b"),
        _event("rehab", "p", EventCategory.REHAB_ASSIGNMENT, 3,
               from_team_id="mlb-b", to_team_id="aaa-b"),
        _event("return", "p", EventCategory.REHAB_RETURN, 4,
               from_team_id="aaa-b", to_team_id="mlb-b"),
    ]
    intervals = build_roster_intervals(events, initial=initial)

    assert [(row.organization_id, row.team_id, row.assignment_kind) for row in intervals] == [
        ("org-a", "aaa-a", "regular"),
        ("org-b", "mlb-b", "regular"),
        ("org-b", "aaa-b", "rehab"),
        ("org-b", "mlb-b", "regular"),
    ]
    assert roster_at(intervals, "p", datetime(2025, 1, 1, 12, tzinfo=UTC)).organization_id == "org-a"
    assert roster_at(intervals, "p", datetime(2025, 1, 2, tzinfo=UTC)).organization_id == "org-b"


def test_release_closes_interval_and_signing_allows_reentry() -> None:
    initial = {"p": ("org-a", "mlb-a", "MLB", datetime(2025, 1, 1, tzinfo=UTC))}
    events = [
        _event("release", "p", EventCategory.RELEASE, 2, from_organization_id="org-a"),
        _event("sign", "p", EventCategory.SIGN, 4, to_organization_id="org-b",
               to_team_id="aaa-b", to_level_id="AAA"),
    ]
    intervals = build_roster_intervals(events, initial=initial)
    assert len(intervals) == 2
    assert intervals[0].valid_through == datetime(2025, 1, 2, tzinfo=UTC)
    assert intervals[1].organization_id == "org-b"
    assert intervals[1].valid_from == datetime(2025, 1, 4, tzinfo=UTC)


def test_rehab_option_and_promotion_are_distinct_progression_semantics() -> None:
    with pytest.raises(ValueError, match="not first prospect progression"):
        _event("bad", "p", EventCategory.REHAB_ASSIGNMENT, 2,
               first_prospect_progression=True)
    with pytest.raises(ValueError, match="promotion must change level"):
        _event("bad-promo", "p", EventCategory.PROMOTION, 2,
               from_organization_id="org-a", to_organization_id="org-a",
               from_level_id="AAA", to_level_id="AAA")
    promotion = _event("promo", "p", EventCategory.PROMOTION, 2,
        from_organization_id="org-a", to_organization_id="org-a",
        from_level_id="AA", to_level_id="AAA", first_prospect_progression=True)
    assert promotion.first_prospect_progression is True


def test_historical_training_population_unions_results_and_all_roster_stints() -> None:
    current_roster = {"current"}
    prior_roster = {"released", "traded"}
    batting_results = {"nondebutant", "traded"}
    pitching_results = {"two-way"}
    population = historical_participant_ids(
        current_roster, prior_roster, batting_results, pitching_results
    )
    assert population == frozenset({"current", "released", "traded", "nondebutant", "two-way"})


def test_generic_assignment_is_not_rehab_and_unaffiliated_rows_are_filtered() -> None:
    config = json.loads((Path(__file__).resolve().parents[2] / "config/identity_mappings.json").read_text())
    org = "org-a"
    context = {10: (org, "AA"), 20: (org, "AAA")}
    payload = {"transactions": [
        {"id": 1, "typeCode": "ASG", "description": "Player assigned to AAA.",
         "effectiveDate": "2025-04-01", "person": {"id": 7},
         "fromTeam": {"id": 10}, "toTeam": {"id": 20}},
        {"id": 2, "typeCode": "ASG", "description": "Player assigned to winter club.",
         "effectiveDate": "2025-04-01", "person": {"id": 8},
         "toTeam": {"id": 999}},
    ]}
    events = normalize_transactions(payload, config=config, source_revision="v1",
                                    team_context=context)
    assert len(events) == 1
    assert events[0].category is EventCategory.PROMOTION
    assert events[0].person_id == stable_internal_id("person", "mlb_statsapi", 7)


def test_provider_transaction_id_is_namespaced_by_person_for_two_sided_trade() -> None:
    config = json.loads((Path(__file__).resolve().parents[2] / "config/identity_mappings.json").read_text())
    payload = {"transactions": [
        {"id": 55, "typeCode": "TR", "effectiveDate": "2025-05-01",
         "person": {"id": person}, "fromTeam": {"id": 10}, "toTeam": {"id": 20}}
        for person in (7, 8)
    ]}
    events = normalize_transactions(payload, config=config, source_revision="v1",
        team_context={10: ("org-a", "MLB"), 20: ("org-b", "MLB")})
    assert len(events) == 2
    assert len({event.event_id for event in events}) == 2
    assert all(event.category is EventCategory.TRADE for event in events)


@pytest.mark.parametrize("reverse", [False, True])
def test_assignment_and_release_same_time_use_semantics_not_event_id_order(reverse: bool) -> None:
    initial = {"p": ("org-a", "aaa-a", "AAA", datetime(2025, 1, 1, tzinfo=UTC))}
    events = [
        _event("z-assignment", "p", EventCategory.ASSIGNMENT, 2,
               from_team_id="aaa-a", to_team_id="mlb-a", to_level_id="MLB"),
        _event("a-release", "p", EventCategory.RELEASE, 2,
               from_organization_id="org-a", from_team_id="mlb-a"),
    ]
    result = build_roster_intervals(list(reversed(events)) if reverse else events, initial=initial)

    assert len(result) == 1
    assert result[0].valid_through == datetime(2025, 1, 2, tzinfo=UTC)
    assert result.quarantine == ()


def test_ambiguous_same_time_group_is_quarantined_and_later_signing_resumes() -> None:
    initial = {"p": ("org-a", "aaa-a", "AAA", datetime(2025, 1, 1, tzinfo=UTC))}
    result = build_roster_intervals([
        _event("assignment", "p", EventCategory.ASSIGNMENT, 2,
               to_organization_id="org-a", to_team_id="mlb-a", to_level_id="MLB"),
        _event("release", "p", EventCategory.RELEASE, 2, from_organization_id="org-a"),
        _event("sign", "p", EventCategory.SIGN, 4,
               to_organization_id="org-b", to_team_id="aaa-b", to_level_id="AAA"),
    ], initial=initial)

    assert [(row.valid_from.day, row.valid_through.day if row.valid_through else None)
            for row in result] == [(1, 2), (4, None)]
    assert result.quarantine_counts() == [
        {"reason": "ambiguous_same_time_roster_events", "count": 1}
    ]
    assert result.quarantine[0].event_ids == ("assignment", "release")


def test_exact_repeat_events_do_not_create_zero_or_duplicate_intervals() -> None:
    initial = {"p": ("org-a", "aaa-a", "AAA", datetime(2025, 1, 1, tzinfo=UTC))}
    repeated = [
        _event(event_id, "p", EventCategory.PROMOTION, 2,
               from_organization_id="org-a", to_organization_id="org-a",
               from_team_id="aaa-a", to_team_id="mlb-a",
               from_level_id="AAA", to_level_id="MLB")
        for event_id in ("provider-repeat-2", "provider-repeat-1")
    ]
    result = build_roster_intervals(repeated, initial=initial)

    assert len(result) == 2
    assert result.quarantine == ()
    assert all(row.valid_through is None or row.valid_from < row.valid_through for row in result)
    keys = {(row.person_id, row.organization_id, row.team_id, row.level_id,
             row.assignment_kind, row.valid_from, row.valid_through) for row in result}
    assert len(keys) == len(result)


def test_frozen_synthetic_fixture_preserves_identity_roles_and_roster_history() -> None:
    fixture = json.loads((Path(__file__).resolve().parents[2] /
                          "tests/fixtures/baseball/synthetic/entities.json").read_text())
    people = [Person(**row) for row in fixture["people"]]
    jordan_ids = {row.person_id for row in people if row.display_name == "Jordan Lee"}
    two_way = next(row for row in people if row.person_id == "person-two-way")
    assert jordan_ids == {"person-jl-hitter", "person-jl-pitcher"}
    assert two_way.roles == frozenset({"hitter", "pitcher"})

    raw = {row["event_id"]: row for row in fixture["roster_events"]}
    events = [
        RosterEvent(event_id=row["event_id"], person_id=row["person_id"],
                    category=EventCategory(row["event_type"]),
                    effective_at=datetime.fromisoformat(row["effective_at"].replace("Z", "+00:00")),
                    from_organization_id=row.get("from_organization_id"),
                    to_organization_id=row.get("to_organization_id"),
                    from_team_id=row.get("from_team_id"), to_team_id=row.get("to_team_id"),
                    source_id="frozen-fixture", source_revision="1.0.0")
        for row in raw.values()
    ]
    result = build_roster_intervals(events, initial={
        "person-trade-rehab": ("org-mesa", "mesa-mlb", "MLB",
                               datetime(2025, 1, 1, tzinfo=UTC)),
        "person-reentry": ("org-mesa", "mesa-mlb", "MLB",
                           datetime(2024, 1, 1, tzinfo=UTC)),
    })
    assert result.quarantine == ()
    assert roster_at(result, "person-trade-rehab",
                     datetime(2025, 7, 3, tzinfo=UTC)).assignment_kind == "rehab"
    assert roster_at(result, "person-trade-rehab",
                     datetime(2025, 7, 9, tzinfo=UTC)).team_id == "harbor-mlb"
    assert roster_at(result, "person-reentry",
                     datetime(2024, 12, 1, tzinfo=UTC)) is None
    assert roster_at(result, "person-reentry",
                     datetime(2025, 3, 1, tzinfo=UTC)).organization_id == "org-harbor"
