"""Adapters from canonical immutable snapshots into T18 feature observations."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, time, timezone
from pathlib import Path

import pyarrow.parquet as pq

from .features import FeatureObservation
from .chronology import MiLBFeatureChronology


def _when(value: object) -> datetime:
    text = str(value)
    if len(text) == 10:
        return datetime.combine(datetime.fromisoformat(text).date(), time.min, tzinfo=timezone.utc)
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def load_player_game_observations(
    snapshot_dir: Path,
    *,
    kind: str,
    chronology: MiLBFeatureChronology | None = None,
) -> tuple[FeatureObservation, ...]:
    """Read canonical MLB or MiLB player-game primitives with snapshot lineage."""
    if kind not in {"batting", "pitching"}: raise ValueError("kind must be batting or pitching")
    manifest_path = snapshot_dir / "manifest.json"
    manifest_bytes = manifest_path.read_bytes(); manifest = json.loads(manifest_bytes)
    if manifest.get("provenance") != "real": raise ValueError("training inputs require real source provenance")
    if manifest.get("source_vintage") != "retrospective_archived_retrieval":
        raise ValueError("historical final totals require explicit retrospective source vintage")
    if (manifest.get("incomplete_count", manifest.get("incomplete_game_count", 0))
            or manifest.get("mismatch_count", 0)):
        raise ValueError("partial or mismatched snapshot cannot supply training observations")
    games = {row["game_id"]: row for row in pq.read_table(snapshot_dir / "game.parquet").to_pylist()}
    players = pq.read_table(snapshot_dir / f"player_game_{kind}.parquet").to_pylist()
    retrievals = [_when(row["retrieved_at"]) for row in manifest.get("source_lineages", [])]
    if not retrievals: raise ValueError("snapshot lacks source retrieval lineage")
    snapshot_sha = hashlib.sha256(manifest_bytes).hexdigest()
    dataset_lane = snapshot_dir.parent.parent.name
    if dataset_lane == "milb" and chronology is None:
        raise ValueError("MiLB final observations require bound feature chronology")
    team_levels = {}
    team_path = snapshot_dir / "team.parquet"
    if team_path.exists() and "_empty" not in pq.read_schema(team_path).names:
        team_levels = {row["team_id"]: row.get("canonical_level", row.get("level_id"))
                       for row in pq.read_table(team_path).to_pylist()}
    ignored = {"game_id","person_id","team_id","source_game_id","raw_artifact","stint"}
    required = ({"plate_appearances","at_bats","hits","base_on_balls","strike_outs","total_bases"}
                if kind=="batting" else {"outs","batters_faced","hits","base_on_balls","strike_outs","home_runs"})
    rows = []
    for player in players:
        game = games.get(player["game_id"])
        if game is None: raise ValueError("player-game row references an absent game")
        missing=sorted(key for key in required if player.get(key) is None)
        if missing: raise ValueError(f"canonical {kind} row lacks required primitives: {missing}")
        if game.get("is_partial") or not game.get("is_complete", True):
            raise ValueError("scheduled, suspended, or nonterminal game cannot supply final totals")
        # This is baseball event chronology only. available_at remains unknown,
        # so a retrospective box can never masquerade as strict as-issued data.
        event_at = (chronology.for_game(game["game_id"]).eligibility_at
                    if dataset_lane == "milb" and chronology is not None else
                    _when(game["completion_at"]) if game.get("completion_at") else
                    _when(str(game["official_date"]) + "T23:59:59Z"))
        values = {key:value for key,value in player.items() if key not in ignored and value is not None}
        identity = ":".join(str(player.get(key,"")) for key in ("game_id","person_id","team_id","stint"))
        rows.append(FeatureObservation(observation_id=f"{kind}:{identity}",
            person_id=player["person_id"],event_at=event_at,available_at=None,
            retrieved_at=max(retrievals),source_snapshot_sha256=snapshot_sha,
            source_vintage=manifest.get("source_vintage","retrospective_archived_retrieval"),
            values=values,game_type=game.get("game_type","R"),
            level_id="MLB" if dataset_lane=="mlb" else team_levels.get(player.get("team_id")),stat_kind=kind))
    return tuple(rows)
