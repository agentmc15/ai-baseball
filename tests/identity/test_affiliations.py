from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from baseball_core.identity import (
    Affiliation, AffiliationRegistry, IdentityError, require_complete_mlb_organizations,
)
from mlb_engine.statsapi_identity import normalize_teams


ROOT = Path(__file__).resolve().parents[2]


def _fixture_periods() -> list[Affiliation]:
    entities = json.loads((ROOT / "tests/fixtures/baseball/synthetic/entities.json").read_text())
    teams = {row["team_id"]: row for row in entities["teams"]}
    return [Affiliation(team_id=row["team_id"], organization_id=row["organization_id"],
        level_id=teams[row["team_id"]]["level"], league_id="fixture-league",
        valid_from=date.fromisoformat(row["valid_from"]),
        valid_through=date.fromisoformat(row["valid_through"]) if row["valid_through"] else None,
        source_id="fixture", source_revision="fixture-v1")
        for row in entities["affiliate_periods"]]


def test_fixture_affiliations_are_effective_dated_without_retroactive_current_org() -> None:
    registry = AffiliationRegistry(_fixture_periods())
    assert registry.at("river-cats", date(2020, 7, 1)).organization_id == "org-mesa"
    assert registry.at("river-cats", date(2025, 7, 1)).organization_id == "org-harbor"
    assert registry.at("pine-foxes", date(2020, 7, 1)).organization_id == "org-harbor"
    assert registry.at("pine-foxes", date(2025, 7, 1)).organization_id == "org-mesa"


def test_overlapping_affiliation_periods_fail() -> None:
    rows = _fixture_periods()
    duplicate = rows[0].model_copy(update={"organization_id": "another-org"})
    with pytest.raises(IdentityError, match="overlapping affiliation"):
        AffiliationRegistry([*rows, duplicate])


def test_statsapi_registry_separates_team_org_level_league_and_venue() -> None:
    payload = {"teams": [{"id": 140, "parentOrgId": 140, "franchiseId": 10,
        "name": "Texas Rangers", "sport": {"id": 1},
        "league": {"id": 103, "name": "American League"},
        "venue": {"id": 5325, "name": "Globe Life Field"}}]}
    batch = normalize_teams(payload, season=2026, level_id="MLB", source_revision="rev")

    assert len(batch.organizations) == len(batch.teams) == len(batch.affiliations) == len(batch.venues) == 1
    assert batch.affiliations[0].team_id == batch.teams[0].team_id
    assert batch.affiliations[0].organization_id == batch.organizations[0].organization_id
    assert batch.affiliations[0].venue_id == batch.venues[0].venue_id
    assert batch.teams[0].team_id != batch.organizations[0].organization_id


def test_current_organization_completeness_gate_fails_closed() -> None:
    payload = {"teams": [{"id": index, "parentOrgId": index, "name": f"Org {index}"}
                         for index in range(1, 30)]}
    organizations = normalize_teams(payload, season=2026, level_id="MLB",
                                    source_revision="rev").organizations
    with pytest.raises(IdentityError, match="expected 30, observed 29"):
        require_complete_mlb_organizations(organizations, expected=30)


def test_identity_mapping_is_data_driven_and_has_all_affiliated_levels() -> None:
    config = json.loads((ROOT / "config/identity_mappings.json").read_text())
    assert config["expected_mlb_organizations"] == 30
    assert {row["level_id"] for row in config["sports"]} == {
        "MLB", "AAA", "AA", "High-A", "Single-A", "Rookie"
    }
