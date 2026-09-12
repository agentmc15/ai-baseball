from __future__ import annotations

from datetime import date

from baseball_core.identity import IdentityError, IdentityRegistry, stable_internal_id
from mlb_engine.statsapi_identity import ingest_people


def _admit(registry: IdentityRegistry, external_id: int, name: str, roles: list[str]):
    return registry.admit(provider="mlb_statsapi", external_id=external_id,
        display_name=name, roles=roles, valid_from=date(2025, 1, 1),
        source_revision="fixture-v1", season=2025)


def test_mlbam_ids_are_stable_and_names_never_merge() -> None:
    registry = IdentityRegistry()
    hitter = _admit(registry, 101, "Jordan Lee", ["hitter"])
    pitcher = _admit(registry, 202, "Jordan Lee", ["pitcher"])

    assert hitter is not None and pitcher is not None
    assert hitter.person_id != pitcher.person_id
    assert hitter.person_id == stable_internal_id("person", "mlb_statsapi", 101)
    assert len(registry.people) == 2
    assert len(registry.external_ids) == 2


def test_two_way_roles_merge_on_one_external_identity() -> None:
    registry = IdentityRegistry()
    first = _admit(registry, 303, "Casey Torres", ["hitter"])
    second = _admit(registry, 303, "Casey Torres", ["pitcher"])

    assert first is not None and second is not None
    assert first.person_id == second.person_id
    assert registry.people[first.person_id].roles == frozenset({"hitter", "pitcher"})
    assert len(registry.people) == len(registry.external_ids) == 1


def test_conflicting_and_unresolved_ids_are_quarantined_with_dimensions() -> None:
    registry = IdentityRegistry()
    _admit(registry, 404, "Original Name", ["hitter"])
    conflict = registry.admit(provider="mlb_statsapi", external_id=404,
        display_name="Different Person", roles=["hitter"], valid_from=date(2025, 1, 1),
        source_revision="fixture-v2", season=2025, organization_id="org-mesa",
        level_id="AAA", payload_reference="payload-2")
    unresolved = registry.admit(provider="mlb_statsapi", external_id=None,
        display_name="Ambiguous Name", roles=["hitter"], valid_from=date(2025, 1, 1),
        source_revision="fixture-v2", season=2025, organization_id="org-mesa",
        level_id="AAA", payload_reference="payload-3")

    assert conflict is None and unresolved is None
    assert registry.quarantine_counts() == [
        {"organization_id": "org-mesa", "level_id": "AAA", "season": 2025,
         "reason": "conflicting_external_identity", "count": 1},
        {"organization_id": "org-mesa", "level_id": "AAA", "season": 2025,
         "reason": "unresolved_external_id", "count": 1},
    ]


def test_roster_adapter_uses_provider_id_and_combines_position_roles() -> None:
    registry = IdentityRegistry()
    first = {"roster": [{"person": {"id": 505, "fullName": "Taylor Díaz"},
                          "position": {"type": "Outfielder"}}]}
    second = {"roster": [{"person": {"id": 505, "fullName": "Taylor Díaz"},
                           "position": {"type": "Pitcher"}}]}
    ids = ingest_people(first, registry, season=2024, source_revision="one")
    ids |= ingest_people(second, registry, season=2024, source_revision="two")

    assert len(ids) == 1
    assert registry.people[next(iter(ids))].display_name == "Taylor Díaz"
    assert registry.people[next(iter(ids))].roles == frozenset({"hitter", "pitcher"})


def test_empty_stable_identity_components_fail() -> None:
    try:
        stable_internal_id("person", "mlb_statsapi", "")
    except IdentityError as exc:
        assert "require" in str(exc)
    else:
        raise AssertionError("empty external id should fail")
