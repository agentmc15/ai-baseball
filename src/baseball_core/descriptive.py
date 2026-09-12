"""Read-only analysis service over one or more canonical snapshot directories."""

from __future__ import annotations

from pathlib import Path
from dataclasses import replace
from datetime import datetime
from typing import Iterable, Mapping

import pyarrow.parquet as pq

from .analysis import (
    DescriptiveSummary, SplitSpec, summarize_batting, summarize_pitching,
    summarize_catching, summarize_fielding, summarize_running, unavailable_summary,
)
from .metrics import BATting_FIELDS, LabeledMetric, WobaWeights, classify_plate_appearance, local_woba


class CanonicalAnalysisService:
    """Join canonical rows to game context and provide descriptive summaries.

    The service accepts snapshot directories explicitly.  It never follows a
    mutable latest pointer, fetches data, or mutates an accepted snapshot.
    """

    def __init__(self, snapshot_dirs: Iterable[str | Path], *, default_level: str | None = None):
        self.snapshot_dirs = tuple(Path(path) for path in snapshot_dirs)
        if not self.snapshot_dirs:
            raise ValueError("at least one snapshot directory is required")
        self.default_level = default_level

    @staticmethod
    def _read(path: Path) -> list[dict[str, object]]:
        return pq.ParquetFile(path).read().to_pylist() if path.is_file() else []

    def _rows(self, table: str) -> list[dict[str, object]]:
        result: list[dict[str, object]] = []
        keys = {
            "game": ("game_id",),
            "plate_appearance": ("game_id", "plate_appearance_id"),
            "player_game_batting": ("game_id", "person_id", "team_id"),
            "player_game_pitching": ("game_id", "person_id", "team_id", "stint"),
            "player_game_fielding": ("game_id", "person_id", "team_id", "position"),
            "player_game_catching": ("game_id", "person_id", "team_id"),
        }
        seen: dict[tuple[object, ...], dict[str, object]] = {}
        for directory in self.snapshot_dirs:
            for row in self._read(directory / f"{table}.parquet"):
                key = tuple(row.get(field) for field in keys[table])
                prior = seen.get(key)
                if prior is not None:
                    if prior != row:
                        raise ValueError(f"conflicting canonical {table} revisions at key {key!r}")
                    continue
                seen[key] = row
                result.append(row)
        return result

    def _has_table(self, table: str) -> bool:
        return any((directory / f"{table}.parquet").is_file() for directory in self.snapshot_dirs)

    def _contextual_rows(self, table: str, person_id: str) -> list[dict[str, object]]:
        games = {row["game_id"]: row for row in self._rows("game")}
        result = []
        for original in self._rows(table):
            if original.get("person_id") != person_id:
                continue
            row = dict(original)
            game = games.get(row.get("game_id"), {})
            row.setdefault("season", game.get("season"))
            row["official_date"] = game.get("official_date")
            row.setdefault("level_id", self.default_level)
            team_id = row.get("team_id")
            if team_id is not None:
                if team_id == game.get("home_team_id"):
                    row["home_away"] = "home"
                    row["opponent_id"] = game.get("away_team_id")
                elif team_id == game.get("away_team_id"):
                    row["home_away"] = "away"
                    row["opponent_id"] = game.get("home_team_id")
            result.append(row)
        return result

    def _pa_rows(self, person_id: str) -> list[dict[str, object]]:
        games = {row["game_id"]: row for row in self._rows("game")}
        result = []
        for pa in self._rows("plate_appearance"):
            if pa.get("person_id") != person_id or not pa.get("is_complete"):
                continue
            game = games.get(pa.get("game_id"), {})
            canonical = pa.get("outcome_counts")
            classified = classify_plate_appearance(
                str(pa["result_event_type"]),
                canonical_counts=canonical if isinstance(canonical, Mapping) else None,
            )
            counts = {field: None for field in BATting_FIELDS}
            for field in ("plate_appearances", "at_bats", "hits", "doubles", "triples", "home_runs",
                          "base_on_balls", "strike_outs", "sac_flies", "sac_bunts", "total_bases"):
                counts[field] = classified.get(field, 0)
            if isinstance(canonical, Mapping):
                for field, value in canonical.items():
                    if field in counts and value is not None:
                        counts[field] = value
            counts.update({key: classified[key] for key in ("hit_by_pitch", "intentional_walks", "catcher_interference")})
            side = "away" if pa.get("half_inning") == "top" else "home"
            counts.update({
                "game_id": pa["game_id"], "season": game.get("season"),
                "official_date": game.get("official_date"), "event_at": pa.get("event_at"),
                "level_id": self.default_level, "home_away": side,
                "opponent_id": game.get("home_team_id" if side == "away" else "away_team_id"),
                "bat_side": pa.get("bat_side"), "pitch_hand": pa.get("pitch_hand"),
            })
            result.append(counts)
        return result

    def batting(
        self, person_id: str, split: SplitSpec = SplitSpec(), *,
        woba_weights: WobaWeights | None = None,
        cutoff: datetime | None = None,
    ) -> DescriptiveSummary:
        needs_pa = split.batter_hand is not None or split.pitcher_hand is not None or woba_weights is not None
        rows = self._pa_rows(person_id) if needs_pa else self._contextual_rows("player_game_batting", person_id)
        if needs_pa and not self._has_table("plate_appearance"):
            return unavailable_summary("batting", "canonical plate appearances are not covered", split)
        if not needs_pa and not self._has_table("player_game_batting"):
            return unavailable_summary("batting", "canonical batting lines are not covered", split)
        if not rows:
            return unavailable_summary("batting", "no canonical observations for requested player", split)
        summary = summarize_batting(rows, split)
        if woba_weights is None:
            return summary
        if len(split.seasons) != 1:
            raise ValueError("local wOBA requires exactly one season in the split")
        if cutoff is None:
            raise ValueError("local wOBA requires an explicit availability cutoff")
        value = local_woba(summary.counts, season=split.seasons[0], weights=woba_weights, cutoff=cutoff)
        metric = LabeledMetric(
            "woba", value, "local", method_version=woba_weights.name,
            missing_reason=None if value is not None else "required outcome counts or denominator unavailable",
        )
        return replace(summary, local_metrics=(metric,))

    def pitching(self, person_id: str, split: SplitSpec = SplitSpec()) -> DescriptiveSummary:
        rows = self._contextual_rows("player_game_pitching", person_id)
        if not self._has_table("player_game_pitching"):
            return unavailable_summary("pitching", "canonical pitching lines are not covered", split)
        if not rows:
            return unavailable_summary("pitching", "no canonical observations for requested player", split)
        return summarize_pitching(rows, split)

    def running(self, person_id: str, split: SplitSpec = SplitSpec()) -> DescriptiveSummary:
        rows = self._contextual_rows("player_game_batting", person_id)
        if not self._has_table("player_game_batting"):
            return unavailable_summary("running", "canonical running lines are not covered", split)
        if not rows:
            return unavailable_summary("running", "no canonical observations for requested player", split)
        return summarize_running(rows, split)

    def fielding(self, person_id: str, split: SplitSpec = SplitSpec()) -> DescriptiveSummary:
        rows = self._contextual_rows("player_game_fielding", person_id)
        if not rows:
            return unavailable_summary("fielding", "canonical fielding opportunities are not covered", split)
        return summarize_fielding(rows, split)

    def catching(self, person_id: str, split: SplitSpec = SplitSpec()) -> DescriptiveSummary:
        rows = self._contextual_rows("player_game_catching", person_id)
        if not rows:
            return unavailable_summary("catching", "canonical catching opportunities are not covered", split)
        return summarize_catching(rows, split)

    def positions_available(self) -> bool:
        """Position splits require effective game-position evidence, not roster labels."""
        return any((directory / "player_game_fielding.parquet").is_file() for directory in self.snapshot_dirs)
