"""MLB ingestion and descriptive analysis domain (depends on baseball_core only)."""

from .identity import (
    Affiliation, AffiliationRegistry, EventCategory, ExternalId, IdentityRegistry,
    Organization, Person, QuarantineRecord, RosterEvent, RosterInterval, Team, Venue,
    build_roster_intervals, historical_participant_ids,
    require_complete_mlb_organizations, roster_at, stable_internal_id,
)

__all__ = [
    "Affiliation", "AffiliationRegistry", "EventCategory", "ExternalId",
    "IdentityRegistry", "Organization", "Person", "QuarantineRecord",
    "RosterEvent", "RosterInterval", "Team", "Venue", "build_roster_intervals",
    "historical_participant_ids", "require_complete_mlb_organizations",
    "roster_at", "stable_internal_id",
]
