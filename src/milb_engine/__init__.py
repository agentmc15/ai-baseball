"""Affiliated minor-league ingestion and descriptive analysis domain."""

from .statsapi_milb import (
    IncompleteMilbPayload, MilbIngestError, StatsApiMilbClient,
    aggregate_player_seasons, arrival_eligibility, canonical_level, classification_era,
    discover_teams, normalize_game, normalize_roster, union_population,
)

__all__ = ["IncompleteMilbPayload", "MilbIngestError", "StatsApiMilbClient",
    "aggregate_player_seasons", "arrival_eligibility", "canonical_level", "classification_era",
    "discover_teams", "normalize_game", "normalize_roster", "union_population"]
