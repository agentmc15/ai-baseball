"""Bounded MLB StatsAPI schedule, box score, and play-event ingestion.

This adapter deliberately makes no completeness claim from a successful HTTP response.
Only a schedule record corroborated by a matching live feed and box score is normalized.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping
from urllib.parse import urlencode

from baseball_core.contracts import validate_unique_rows
from baseball_core.identity import stable_internal_id
from baseball_core.storage import ImmutableRawStore
from baseball_core.transport import PolicyTransport, SourcePolicies


SOURCE_ID = "mlb_statsapi"
SCHEDULE_ENDPOINT = "sports_teams_schedule"
GAME_ENDPOINT = "game_feed_boxscore"


class StatsApiGameError(ValueError):
    pass


class IncompleteGamePayload(StatsApiGameError):
    """The source replied, but did not provide a normalizable game dataset."""

    def __init__(self, message: str, *, reports: Iterable[Mapping[str, Any]] = ()):
        super().__init__(message)
        self.reports = tuple(dict(report) for report in reports)


@dataclass(frozen=True)
class GameFetch:
    game_pk: int
    schedule_artifacts: tuple[dict[str, Any], ...]
    live_artifact: dict[str, Any]
    boxscore_artifact: dict[str, Any]
    live: Mapping[str, Any]
    boxscore: Mapping[str, Any]


def _doc(payload: bytes | Mapping[str, Any], label: str) -> Mapping[str, Any]:
    if isinstance(payload, bytes):
        try:
            payload = json.loads(payload)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise StatsApiGameError(f"{label} is not valid JSON") from exc
    if not isinstance(payload, Mapping):
        raise StatsApiGameError(f"{label} must be an object")
    return payload


def _instant(value: object) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _number(value: object) -> int | None:
    # Primitive source fields can be absent.  Preserve that distinction from zero.
    return value if type(value) is int and value >= 0 else None


def _outs(value: object) -> int | None:
    if not isinstance(value, str):
        return None
    whole, dot, remainder = value.partition(".")
    if dot != "." or not whole.isdigit() or remainder not in {"0", "1", "2"}:
        return None
    return int(whole) * 3 + int(remainder)


def _team_id(raw: object) -> str | None:
    return stable_internal_id("team", SOURCE_ID, raw) if type(raw) is int else None


def _person_id(raw: object) -> str | None:
    return stable_internal_id("person", SOURCE_ID, raw) if type(raw) is int else None


def _artifact_dict(result: Any) -> dict[str, Any]:
    return asdict(result.artifact)


class StatsApiMlbClient:
    """Source-policy constrained client; caches only exact prior request URLs."""

    def __init__(self, transport: PolicyTransport, *, refresh: bool = False):
        self.transport, self.refresh = transport, refresh
        self._latest_by_url: dict[str, Any] = {}
        raw_root = transport.store.root / "raw" / SOURCE_ID
        if raw_root.is_dir():
            for path in raw_root.rglob("*.json"):
                try:
                    artifact = transport.store.load(path.relative_to(transport.store.root))
                except Exception:
                    continue
                prior = self._latest_by_url.get(artifact.request_url)
                if prior is None or artifact.retrieved_at > prior.retrieved_at:
                    self._latest_by_url[artifact.request_url] = artifact

    @classmethod
    def create(cls, *, root: Path, source_registry: Path, offline: bool = False,
               refresh: bool = False) -> "StatsApiMlbClient":
        if offline and refresh:
            raise StatsApiGameError("offline refresh requires online mode")
        return cls(PolicyTransport(SourcePolicies.from_file(source_registry),
                                   ImmutableRawStore(root), offline=offline), refresh=refresh)

    def _fetch(self, endpoint: str, url: str):
        cached = self._latest_by_url.get(url)
        result = self.transport.fetch(
            SOURCE_ID, endpoint, url,
            cache_metadata=None if self.refresh or cached is None else cached.metadata_path,
        )
        self._latest_by_url[url] = result.artifact
        return result

    def schedule(self, *, team_id: int | None, start: date, end: date):
        parameters: dict[str, Any] = {"sportId": 1, "startDate": start.isoformat(),
                                      "endDate": end.isoformat(), "gameType": "R,F,D,L,W"}
        if team_id is not None:
            parameters["teamId"] = team_id
        query = urlencode(parameters)
        return self._fetch(SCHEDULE_ENDPOINT, f"https://statsapi.mlb.com/api/v1/schedule?{query}")

    def live(self, game_pk: int):
        return self._fetch(GAME_ENDPOINT, f"https://statsapi.mlb.com/api/v1.1/game/{game_pk}/feed/live")

    def boxscore(self, game_pk: int):
        return self._fetch(GAME_ENDPOINT, f"https://statsapi.mlb.com/api/v1/game/{game_pk}/boxscore")


def schedule_windows(season: int, cutoff: date) -> tuple[tuple[date, date], ...]:
    """Calendar-month chunks give stable page boundaries and restart units."""
    start, end = date(season, 1, 1), min(date(season, 12, 31), cutoff)
    if start > end:
        return ()
    windows: list[tuple[date, date]] = []
    cursor = start
    while cursor <= end:
        next_month = date(cursor.year + (cursor.month == 12), 1 if cursor.month == 12 else cursor.month + 1, 1)
        windows.append((cursor, min(end, next_month - timedelta(days=1))))
        cursor = next_month
    return tuple(windows)


def schedule_games(
    payload: bytes | Mapping[str, Any], *, expected_start: date | None = None,
    expected_end: date | None = None, team_id: int | None = None,
) -> tuple[Mapping[str, Any], ...]:
    """Return a declared-complete schedule response for one requested window."""
    doc = _doc(payload, "schedule")
    dates = doc.get("dates")
    if not isinstance(dates, list):
        raise IncompleteGamePayload("schedule lacks dates array")
    rows: list[Mapping[str, Any]] = []
    declared_total = doc.get("totalGames")
    if type(declared_total) is not int or declared_total < 0:
        raise IncompleteGamePayload("schedule lacks a valid totalGames declaration")
    for day in dates:
        if not isinstance(day, Mapping) or not isinstance(day.get("games"), list):
            raise IncompleteGamePayload("schedule day lacks games array")
        day_games = day["games"]
        if any(not isinstance(row, Mapping) for row in day_games):
            raise IncompleteGamePayload("schedule game is not an object")
        day_total = day.get("totalGames")
        if day_total is not None and (type(day_total) is not int or day_total != len(day_games)):
            raise IncompleteGamePayload("schedule day totalGames disagrees with games array")
        day_value = day.get("date")
        if expected_start is not None or expected_end is not None:
            try:
                day_date = date.fromisoformat(day_value)
            except (TypeError, ValueError) as exc:
                raise IncompleteGamePayload("schedule day lacks a valid date") from exc
            if ((expected_start is not None and day_date < expected_start) or
                    (expected_end is not None and day_date > expected_end)):
                raise IncompleteGamePayload("schedule returned a day outside the requested window")
        rows.extend(day_games)
    if len(rows) != declared_total:
        raise IncompleteGamePayload(
            f"schedule declared {declared_total} games but returned {len(rows)}"
        )
    if team_id is not None:
        for row in rows:
            teams = row.get("teams") if isinstance(row.get("teams"), Mapping) else {}
            external_ids: set[object] = set()
            for side in teams.values():
                team = side.get("team") if isinstance(side, Mapping) else None
                if isinstance(team, Mapping):
                    external_ids.add(team.get("id"))
            if team_id not in external_ids:
                raise IncompleteGamePayload("schedule returned a game outside the requested team")
    return tuple(rows)


def _game_status(schedule: Mapping[str, Any], live: Mapping[str, Any]) -> dict[str, Any]:
    status = schedule.get("status") if isinstance(schedule.get("status"), Mapping) else {}
    game_data = live.get("gameData") if isinstance(live.get("gameData"), Mapping) else {}
    live_status = game_data.get("status") if isinstance(game_data.get("status"), Mapping) else {}
    detailed_values = [value for value in (
        status.get("detailedState"), status.get("reason"),
        live_status.get("detailedState"), live_status.get("reason"),
    ) if isinstance(value, str) and value]
    detailed = str(live_status.get("detailedState") or status.get("detailedState") or "unknown")
    normalized = " ".join(detailed_values).lower()
    current_normalized = detailed.lower()
    return {
        "source_status": detailed,
        "source_status_evidence": detailed_values,
        "is_cancelled": "cancel" in current_normalized,
        "is_postponed": "postpon" in current_normalized,
        # Suspension remains a historical game attribute for compatibility with
        # resumed-game analysis; is_currently_suspended is the terminal-state gate.
        "is_suspended": "suspend" in normalized,
        "was_cancelled": "cancel" in normalized,
        "was_postponed": "postpon" in normalized,
        "was_suspended": "suspend" in normalized,
        "is_currently_suspended": "suspend" in current_normalized,
        "is_resumed": any(token in normalized for token in ("resume", "resumption")) or any(
            schedule.get(key) is not None for key in
            ("rescheduleGameDate", "resumeDate", "resumeGameDate", "resumedFrom")
        ),
        "game_type": schedule.get("gameType") or game_data.get("game", {}).get("type"),
    }


_RUNNER_ONLY_EVENTS = {"pickoff_1b", "pickoff_2b", "pickoff_3b", "pickoff_error_1b",
                       "pickoff_error_2b", "pickoff_error_3b", "pickoff_caught_stealing_2b",
                       "pickoff_caught_stealing_3b", "pickoff_caught_stealing_home",
                       "caught_stealing_2b", "caught_stealing_3b", "caught_stealing_home",
                       "other_advance", "wild_pitch", "stolen_base_2b",
                       "stolen_base_3b", "stolen_base_home"}

_INHERITED_WALK_COUNTS = {(2, 0), (2, 1), (3, 0), (3, 1), (3, 2)}
_INHERITED_WALK_RULE = "official_baseball_rules_2025_9.16(h)(1)"
_NON_AB_ERROR_CREDITS = {"f_interference", "f_defensive_shift_violation_error"}


def _is_runner_only_play(play: Mapping[str, Any], event_type: object) -> bool:
    if isinstance(event_type, str) and event_type.lower() in _RUNNER_ONLY_EVENTS:
        return True
    if not isinstance(event_type, str) or event_type.lower() != "other_out":
        return False
    matchup = play.get("matchup") if isinstance(play.get("matchup"), Mapping) else {}
    batter = matchup.get("batter") if isinstance(matchup.get("batter"), Mapping) else {}
    runners = play.get("runners") if isinstance(play.get("runners"), list) else []
    for runner in runners:
        if not isinstance(runner, Mapping):
            continue
        movement = runner.get("movement") if isinstance(runner.get("movement"), Mapping) else {}
        details = runner.get("details") if isinstance(runner.get("details"), Mapping) else {}
        person = details.get("runner") if isinstance(details.get("runner"), Mapping) else {}
        if (movement.get("isOut") is True and type(person.get("id")) is int
                and person.get("id") != batter.get("id")):
            return True
    return False


def _is_non_ab_error_award(play: Mapping[str, Any], event_type: object) -> bool:
    """Identify a structured first-base award that StatsAPI labels as a field error."""
    if not isinstance(event_type, str) or event_type.lower() != "field_error":
        return False
    matchup = play.get("matchup") if isinstance(play.get("matchup"), Mapping) else {}
    batter = matchup.get("batter") if isinstance(matchup.get("batter"), Mapping) else {}
    batter_id = batter.get("id")
    if type(batter_id) is not int:
        return False
    events = play.get("playEvents") if isinstance(play.get("playEvents"), list) else []
    has_shift_violation = any(
        isinstance(event, Mapping)
        and isinstance(event.get("details"), Mapping)
        and isinstance(event["details"].get("violation"), Mapping)
        and event["details"]["violation"].get("type") == "defensive_shift"
        for event in events
    )
    runners = play.get("runners") if isinstance(play.get("runners"), list) else []
    for runner in runners:
        if not isinstance(runner, Mapping):
            continue
        movement = runner.get("movement") if isinstance(runner.get("movement"), Mapping) else {}
        details = runner.get("details") if isinstance(runner.get("details"), Mapping) else {}
        person = details.get("runner") if isinstance(details.get("runner"), Mapping) else {}
        runner_id = person.get("id")
        if (type(runner_id) is not int or runner_id != batter_id
                or movement.get("originBase") is not None
                or movement.get("start") is not None or movement.get("end") != "1B"
                or movement.get("isOut") is not False):
            continue
        credits = runner.get("credits") if isinstance(runner.get("credits"), list) else []
        credit_values = [
            credit.get("credit") for credit in credits if isinstance(credit, Mapping)
        ]
        if "f_interference" in credit_values:
            return True
        if "f_defensive_shift_violation_error" in credit_values and has_shift_violation:
            return True
    return False


def _event_counts(event_type: object, *, play: Mapping[str, Any] | None = None) -> dict[str, int] | None:
    """Translate a completed StatsAPI result into auditable batting primitives."""
    if not isinstance(event_type, str) or not event_type:
        return None
    event = event_type.lower()
    hit_bases = {"single": 1, "double": 2, "triple": 3, "home_run": 4}
    non_ab = {"walk", "intent_walk", "hit_by_pitch", "sac_fly", "sac_fly_double_play",
              "sac_bunt", "sac_bunt_double_play",
              "catcher_interf", "catcher_interference"}
    at_bat_outs = {"field_out", "force_out", "ground_out", "grounded_into_double_play",
                   "double_play", "triple_play", "field_error", "fielders_choice",
                   "fielders_choice_out", "strikeout", "strikeout_double_play",
                   "batter_interference", "other_out"}
    if event in _RUNNER_ONLY_EVENTS:
        return None
    if event not in hit_bases and event not in non_ab and event not in at_bat_outs:
        return None
    bases = hit_bases.get(event, 0)
    is_non_ab = event in non_ab or (
        play is not None and _is_non_ab_error_award(play, event_type)
    )
    return {
        "plate_appearances": 1,
        "at_bats": 0 if is_non_ab else 1,
        "hits": int(event in hit_bases),
        "home_runs": int(event == "home_run"),
        "base_on_balls": int(event in {"walk", "intent_walk"}),
        "strike_outs": int(event in {"strikeout", "strikeout_double_play"}),
        "sac_flies": int(event in {"sac_fly", "sac_fly_double_play"}),
        "total_bases": bases,
    }


def _pitcher_charge(
    play: Mapping[str, Any], *, matchup_pitcher_id: str | None,
    prior_pitcher_id: str | None,
) -> tuple[str | None, str | None]:
    """Resolve official BF attribution without changing the physical matchup pitcher."""
    events = play.get("playEvents") if isinstance(play.get("playEvents"), list) else []
    substitutions = [
        event for event in events
        if isinstance(event, Mapping)
        and isinstance(event.get("details"), Mapping)
        and event["details"].get("eventType") == "pitching_substitution"
    ]
    if len(substitutions) > 1:
        result = play.get("result") if isinstance(play.get("result"), Mapping) else {}
        if result.get("eventType") == "intent_walk":
            raise IncompleteGamePayload("plate appearance has ambiguous multiple pitching substitutions")
        indices = [event.get("index") for event in substitutions]
        incoming_ids = [_person_id(event.get("player", {}).get("id"))
                        if isinstance(event.get("player"), Mapping) else None
                        for event in substitutions]
        if (any(type(index) is not int or index < 0 for index in indices)
                or indices != sorted(set(indices))
                or any(person is None for person in incoming_ids)
                or len(set(incoming_ids)) != len(incoming_ids)
                or incoming_ids[-1] != matchup_pitcher_id):
            raise IncompleteGamePayload("plate appearance has ambiguous multiple pitching substitutions")
        if result.get("eventType") != "walk":
            return matchup_pitcher_id, None

        terminal_count = play.get("count") if isinstance(play.get("count"), Mapping) else {}
        terminal_balls, terminal_strikes = terminal_count.get("balls"), terminal_count.get("strikes")
        if (terminal_balls != 4 or type(terminal_strikes) is not int
                or terminal_strikes < 0 or terminal_strikes > 2):
            raise IncompleteGamePayload("plate appearance has ambiguous multiple pitching substitutions")

        responsible_pitcher_id = prior_pitcher_id
        previous_count = (0, 0)
        for substitution, incoming_id in zip(substitutions, incoming_ids, strict=True):
            count = substitution.get("count") if isinstance(substitution.get("count"), Mapping) else {}
            balls, strikes = count.get("balls"), count.get("strikes")
            if (type(balls) is not int or balls < 0 or balls > 3
                    or type(strikes) is not int or strikes < 0 or strikes > 2
                    or balls < previous_count[0] or strikes < previous_count[1]):
                raise IncompleteGamePayload("plate appearance has ambiguous multiple pitching substitutions")
            inherited_count = (balls, strikes)
            if inherited_count in _INHERITED_WALK_COUNTS:
                if responsible_pitcher_id is None or responsible_pitcher_id == incoming_id:
                    raise IncompleteGamePayload("plate appearance has ambiguous multiple pitching substitutions")
            else:
                responsible_pitcher_id = incoming_id
            previous_count = inherited_count
        if terminal_balls < previous_count[0] or terminal_strikes < previous_count[1]:
            raise IncompleteGamePayload("plate appearance has ambiguous multiple pitching substitutions")
        if responsible_pitcher_id is None:
            raise IncompleteGamePayload("plate appearance has ambiguous multiple pitching substitutions")
        if responsible_pitcher_id == matchup_pitcher_id:
            return matchup_pitcher_id, None
        return responsible_pitcher_id, _INHERITED_WALK_RULE
    if not substitutions:
        return matchup_pitcher_id, None
    substitution = substitutions[0]
    incoming = substitution.get("player") if isinstance(substitution.get("player"), Mapping) else {}
    incoming_id = _person_id(incoming.get("id"))
    if incoming_id is None or incoming_id != matchup_pitcher_id:
        raise IncompleteGamePayload("pitching substitution lacks matching incoming pitcher identity")
    result = play.get("result") if isinstance(play.get("result"), Mapping) else {}
    count = substitution.get("count") if isinstance(substitution.get("count"), Mapping) else {}
    inherited_count = (count.get("balls"), count.get("strikes"))
    if result.get("eventType") != "walk" or inherited_count not in _INHERITED_WALK_COUNTS:
        return matchup_pitcher_id, None
    if prior_pitcher_id is None or prior_pitcher_id == matchup_pitcher_id:
        raise IncompleteGamePayload("inherited-count walk lacks outgoing pitcher identity")
    return prior_pitcher_id, _INHERITED_WALK_RULE


def normalize_game(schedule: Mapping[str, Any], fetched: GameFetch) -> dict[str, list[dict[str, Any]]]:
    """Normalize a complete game response into canonical records and primitive counts."""
    pk = schedule.get("gamePk")
    if type(pk) is not int or pk != fetched.game_pk:
        raise IncompleteGamePayload("schedule gamePk does not match fetch")
    game_data = fetched.live.get("gameData") if isinstance(fetched.live.get("gameData"), Mapping) else {}
    live_pk = game_data.get("game", {}).get("pk") if isinstance(game_data.get("game"), Mapping) else None
    if live_pk != pk:
        raise IncompleteGamePayload("live feed gamePk does not match schedule")
    teams = schedule.get("teams") if isinstance(schedule.get("teams"), Mapping) else {}
    home = teams.get("home") if isinstance(teams.get("home"), Mapping) else {}
    away = teams.get("away") if isinstance(teams.get("away"), Mapping) else {}
    home_external = home.get("team", {}).get("id") if isinstance(home.get("team"), Mapping) else None
    away_external = away.get("team", {}).get("id") if isinstance(away.get("team"), Mapping) else None
    home_id, away_id = _team_id(home_external), _team_id(away_external)
    if home_id is None or away_id is None:
        raise IncompleteGamePayload("schedule lacks home/away team identifiers")
    live_data = fetched.live.get("liveData") if isinstance(fetched.live.get("liveData"), Mapping) else {}
    plays = live_data.get("plays") if isinstance(live_data.get("plays"), Mapping) else {}
    all_plays = plays.get("allPlays")
    box_teams = fetched.boxscore.get("teams") if isinstance(fetched.boxscore.get("teams"), Mapping) else {}
    # A final game with no plays/box score is incomplete; cancelled/postponed games have no event expectation.
    live_status = game_data.get("status") if isinstance(game_data.get("status"), Mapping) else {}
    final_state = str(live_status.get("abstractGameState", "")).lower()
    status = _game_status(schedule, fetched.live)
    no_play_state = status["is_cancelled"] or status["is_postponed"]
    is_complete = final_state == "final" and not no_play_state and not status["is_currently_suspended"]
    has_observed_plays = isinstance(all_plays, list) and bool(all_plays)
    completion_status = ("not_played" if no_play_state else "terminal_final" if is_complete
                         else "partial" if has_observed_plays else "incomplete_no_play")
    if not no_play_state and (not isinstance(all_plays, list) or not isinstance(box_teams.get("home"), Mapping) or not isinstance(box_teams.get("away"), Mapping)):
        raise IncompleteGamePayload("non-cancelled game lacks play or boxscore payload")
    if final_state == "final" and (not isinstance(all_plays, list) or not all_plays):
        raise IncompleteGamePayload("final game lacks play events")

    game_id = f"game:{SOURCE_ID}:{pk}"
    datetime_info = game_data.get("datetime") if isinstance(game_data.get("datetime"), Mapping) else {}
    game = {
        "source_id": SOURCE_ID, "source_game_id": str(pk), "game_id": game_id,
        "season": schedule.get("season"), "official_date": schedule.get("officialDate"),
        "scheduled_at": _instant(schedule.get("gameDate")),
        "official_start_at": _instant(datetime_info.get("firstPitchTime")),
        "original_scheduled_at": _instant(schedule.get("gameDate")),
        "completion_at": _instant(datetime_info.get("endTime")),
        "resume_at": next((instant for instant in (
            _instant(schedule.get("resumeDate")), _instant(schedule.get("resumeGameDate")),
            _instant(schedule.get("rescheduleGameDate")),
        ) if instant is not None), None),
        "segment_evidence": [
            {"field": key, "instant": instant}
            for key in ("resumeDate", "resumeGameDate", "rescheduleGameDate", "rescheduledFromDate")
            if (instant := _instant(schedule.get(key))) is not None
        ],
        "home_team_id": home_id, "away_team_id": away_id,
        "doubleheader_number": schedule.get("gameNumber"),
        "is_complete": is_complete, "is_partial": completion_status == "partial",
        "completion_status": completion_status,
        "source_revisions": {"live": fetched.live_artifact["source_revision"], "boxscore": fetched.boxscore_artifact["source_revision"]},
        "raw_artifacts": [*fetched.schedule_artifacts, fetched.live_artifact, fetched.boxscore_artifact], **status,
    }
    team_games: list[dict[str, Any]] = []
    batting: list[dict[str, Any]] = []
    pitching: list[dict[str, Any]] = []
    stat_fields = {"plate_appearances": "plateAppearances", "at_bats": "atBats", "runs": "runs", "hits": "hits", "doubles": "doubles", "triples": "triples", "home_runs": "homeRuns", "rbi": "rbi", "base_on_balls": "baseOnBalls", "strike_outs": "strikeOuts", "stolen_bases": "stolenBases", "caught_stealing": "caughtStealing", "sac_flies": "sacFlies", "sac_bunts": "sacBunts", "total_bases": "totalBases"}
    for side, team_id in (("home", home_id), ("away", away_id)):
        team_box = box_teams.get(side)
        if not isinstance(team_box, Mapping):
            continue
        team_stats = team_box.get("teamStats") if isinstance(team_box.get("teamStats"), Mapping) else {}
        team_batting = team_stats.get("batting") if isinstance(team_stats.get("batting"), Mapping) else {}
        mandatory_batting = ("atBats", "hits", "homeRuns", "baseOnBalls", "strikeOuts", "sacFlies", "totalBases")
        if final_state == "final" and any(_number(team_batting.get(field)) is None for field in mandatory_batting):
            raise IncompleteGamePayload(f"final game lacks mandatory {side} team batting counts")
        team_games.append({"game_id": game_id, "team_id": team_id, "side": side,
                           "source_game_id": str(pk), **{key: _number(team_batting.get(value)) for key, value in stat_fields.items()},
                           "raw_artifact": fetched.boxscore_artifact["metadata_path"]})
        players = team_box.get("players")
        if not isinstance(players, Mapping):
            continue
        for player in players.values():
            if not isinstance(player, Mapping):
                continue
            person = player.get("person") if isinstance(player.get("person"), Mapping) else {}
            person_id = _person_id(person.get("id"))
            stats = player.get("stats") if isinstance(player.get("stats"), Mapping) else {}
            if person_id and isinstance(stats.get("batting"), Mapping) and stats["batting"]:
                line = stats["batting"]
                if final_state == "final" and any(_number(line.get(field)) is None for field in mandatory_batting):
                    raise IncompleteGamePayload("final game lacks mandatory player batting counts")
                batting.append({"game_id": game_id, "person_id": person_id, "team_id": team_id,
                                "source_game_id": str(pk), **{key: _number(line.get(value)) for key, value in stat_fields.items()},
                                "raw_artifact": fetched.boxscore_artifact["metadata_path"]})
            if person_id and isinstance(stats.get("pitching"), Mapping) and stats["pitching"]:
                line = stats["pitching"]
                if final_state == "final" and (_outs(line.get("inningsPitched")) is None or
                                                _number(line.get("battersFaced")) is None):
                    raise IncompleteGamePayload("final game lacks mandatory player pitching workload")
                pitching.append({"game_id": game_id, "person_id": person_id, "team_id": team_id, "stint": 1,
                                 "source_game_id": str(pk), "outs": _outs(line.get("inningsPitched")),
                                 "batters_faced": _number(line.get("battersFaced")), "hits": _number(line.get("hits")),
                                 "runs": _number(line.get("runs")), "earned_runs": _number(line.get("earnedRuns")),
                                 "base_on_balls": _number(line.get("baseOnBalls")), "strike_outs": _number(line.get("strikeOuts")),
                                 "home_runs": _number(line.get("homeRuns")), "raw_artifact": fetched.boxscore_artifact["metadata_path"]})
    pa_rows: list[dict[str, Any]] = []
    observed_half_outs: dict[tuple[object, object], int] = {}
    prior_pitcher_by_side: dict[str, str] = {}
    for play in all_plays if isinstance(all_plays, list) else []:
        if not isinstance(play, Mapping):
            raise IncompleteGamePayload("play event is not an object")
        about = play.get("about") if isinstance(play.get("about"), Mapping) else {}
        matchup = play.get("matchup") if isinstance(play.get("matchup"), Mapping) else {}
        at_bat = about.get("atBatIndex")
        batter = matchup.get("batter") if isinstance(matchup.get("batter"), Mapping) else {}
        pitcher = matchup.get("pitcher") if isinstance(matchup.get("pitcher"), Mapping) else {}
        physical_pitcher_id = _person_id(pitcher.get("id"))
        result = play.get("result") if isinstance(play.get("result"), Mapping) else {}
        count = play.get("count") if isinstance(play.get("count"), Mapping) else {}
        outs_after = _number(count.get("outs"))
        if type(outs_after) is int:
            half_key = (about.get("inning"), about.get("halfInning"))
            observed_half_outs[half_key] = max(observed_half_outs.get(half_key, 0), outs_after)
        is_complete = about.get("isComplete")
        if is_complete is not True:
            # A current in-progress PA is retained only in raw lineage. It is not a
            # canonical completed plate appearance and cannot inflate BF or outcomes.
            event_type = result.get("eventType")
            if (final_state == "final" and isinstance(event_type, str)
                    and event_type.lower() == "game_advisory"):
                continue
            if final_state == "final":
                raise IncompleteGamePayload("final game contains an unfinished plate appearance")
            continue
        if type(at_bat) is not int or _person_id(batter.get("id")) is None:
            raise IncompleteGamePayload("play lacks stable at-bat or batter identifier")
        event_type = result.get("eventType")
        outcome_counts = _event_counts(event_type, play=play)
        if _is_runner_only_play(play, event_type):
            side = str(about.get("halfInning", "")).lower()
            if physical_pitcher_id is not None and side in {"top", "bottom"}:
                prior_pitcher_by_side[side] = physical_pitcher_id
            continue
        if outcome_counts is None:
            raise IncompleteGamePayload("play lacks a recognized completed plate-appearance outcome")
        side = str(about.get("halfInning", "")).lower()
        charged_pitcher_id, charge_rule = _pitcher_charge(
            play, matchup_pitcher_id=physical_pitcher_id,
            prior_pitcher_id=prior_pitcher_by_side.get(side),
        )
        pa_row = {"game_id": game_id, "plate_appearance_id": str(at_bat), "person_id": _person_id(batter.get("id")),
                        "pitcher_person_id": physical_pitcher_id, "event_at": _instant(about.get("endTime")),
                        "inning": about.get("inning"), "half_inning": about.get("halfInning"),
                        "result_event_type": event_type, "is_complete": True,
                        "outs_after": outs_after, "outcome_counts": outcome_counts,
                        "bat_side": (matchup.get("batSide") or {}).get("code") if isinstance(matchup.get("batSide"), Mapping) else None,
                        "pitch_hand": (matchup.get("pitchHand") or {}).get("code") if isinstance(matchup.get("pitchHand"), Mapping) else None,
                        "raw_artifact": fetched.live_artifact["metadata_path"]}
        if charge_rule is not None:
            pa_row["charged_pitcher_person_id"] = charged_pitcher_id
            pa_row["pitcher_charge_rule"] = charge_rule
        pa_rows.append(pa_row)
        if physical_pitcher_id is not None and side in {"top", "bottom"}:
            prior_pitcher_by_side[side] = physical_pitcher_id
    game["observed_half_inning_outs"] = [
        {"inning": inning, "half_inning": half, "outs": outs}
        for (inning, half), outs in sorted(observed_half_outs.items(), key=lambda item: str(item[0]))
    ]
    for table, rows in (("game", [game]), ("team_game", team_games), ("player_game_batting", batting), ("player_game_pitching", pitching), ("plate_appearance", pa_rows)):
        validate_unique_rows(table, rows)
    records = {"game": [game], "team_game": team_games, "player_game_batting": batting,
               "player_game_pitching": pitching, "plate_appearance": pa_rows}
    if final_state == "final" and not no_play_state:
        reports = reconcile(records)
        if reports:
            raise IncompleteGamePayload(
                f"final game failed {len(reports)} reconciliation check(s)", reports=reports
            )
    return records


def reconcile(records: Mapping[str, Iterable[Mapping[str, Any]]]) -> list[dict[str, Any]]:
    """Report (rather than erase) primitive team/player disagreements."""
    reports: list[dict[str, Any]] = []
    rows = list(records.get("player_game_batting", []))
    fields = ("plate_appearances", "at_bats", "runs", "hits", "home_runs", "rbi", "base_on_balls", "strike_outs", "sac_flies", "total_bases")
    for team in records.get("team_game", []):
        matching = [row for row in rows if row["game_id"] == team["game_id"] and row["team_id"] == team["team_id"]]
        for field in fields:
            expected = team.get(field)
            observed_values = [row.get(field) for row in matching]
            observed = (None if not matching or any(value is None for value in observed_values)
                        else sum(observed_values))
            if expected is not None and observed is None:
                reports.append({"game_id": team["game_id"], "team_id": team["team_id"], "field": field,
                                "boxscore_total": expected, "player_sum": None, "status": "missing"})
                continue
            if expected is not None and observed is not None and expected != observed:
                reports.append({"game_id": team["game_id"], "team_id": team["team_id"], "field": field,
                                "boxscore_total": expected, "player_sum": observed, "status": "mismatch"})
    games = {row["game_id"]: row for row in records.get("game", [])}
    team_rows = list(records.get("team_game", []))
    pitching_rows = list(records.get("player_game_pitching", []))
    pa_rows = [row for row in records.get("plate_appearance", []) if row.get("is_complete", True)]
    for game_id, game in games.items():
        side_team = {"top": game.get("away_team_id"), "bottom": game.get("home_team_id")}
        team_by_id = {row["team_id"]: row for row in team_rows if row["game_id"] == game_id}
        outcome_fields = ("plate_appearances", "at_bats", "hits", "home_runs", "base_on_balls", "strike_outs", "sac_flies", "total_bases")
        derived: dict[str, dict[str, int]] = {
            team_id: {field: 0 for field in outcome_fields}
            for team_id in (game.get("away_team_id"), game.get("home_team_id"))
            if team_id is not None
        }
        pitcher_bf: dict[str, int] = {}
        for pa in (row for row in pa_rows if row["game_id"] == game_id):
            team_id = side_team.get(str(pa.get("half_inning", "")).lower())
            counts = pa.get("outcome_counts")
            if team_id is None or not isinstance(counts, Mapping):
                reports.append({"game_id": game_id, "team_id": team_id, "field": "plate_appearance_context",
                                "boxscore_total": None, "player_sum": None, "status": "missing"})
                continue
            bucket = derived.setdefault(team_id, {field: 0 for field in outcome_fields})
            for field in outcome_fields:
                value = counts.get(field)
                if type(value) is int:
                    bucket[field] += value
            charged_pitcher_id = pa.get("charged_pitcher_person_id")
            pitcher_id = (charged_pitcher_id if isinstance(charged_pitcher_id, str) and charged_pitcher_id
                          else pa.get("pitcher_person_id"))
            if pitcher_id is not None:
                pitcher_bf[pitcher_id] = pitcher_bf.get(pitcher_id, 0) + 1
        for team_id, totals in derived.items():
            team = team_by_id.get(team_id)
            if team is None:
                continue
            for field in outcome_fields:
                expected = team.get(field)
                if expected is not None and expected != totals[field]:
                    reports.append({"game_id": game_id, "team_id": team_id, "field": f"play_{field}",
                                    "boxscore_total": expected, "player_sum": totals[field], "status": "mismatch"})
        for pitcher in (row for row in pitching_rows if row["game_id"] == game_id):
            expected_bf = pitcher.get("batters_faced")
            observed_bf = pitcher_bf.get(pitcher.get("person_id"), 0)
            if expected_bf is not None and expected_bf != observed_bf:
                reports.append({"game_id": game_id, "team_id": pitcher["team_id"],
                                "person_id": pitcher.get("person_id"), "field": "play_batters_faced",
                                "boxscore_total": expected_bf, "player_sum": observed_bf, "status": "mismatch"})
        expected_outs = sum(row.get("outs") for row in pitching_rows
                            if row["game_id"] == game_id and row.get("outs") is not None)
        half_outs = game.get("observed_half_inning_outs")
        observed_outs = (sum(row["outs"] for row in half_outs
                             if isinstance(row, Mapping) and type(row.get("outs")) is int)
                         if isinstance(half_outs, list) and half_outs else None)
        if observed_outs is not None and expected_outs != observed_outs:
            reports.append({"game_id": game_id, "team_id": None, "field": "play_pitching_outs",
                            "boxscore_total": expected_outs, "player_sum": observed_outs, "status": "mismatch"})
    return reports


def records_hash(records: Mapping[str, Iterable[Mapping[str, Any]]]) -> str:
    payload = json.dumps({key: list(value) for key, value in sorted(records.items())}, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(payload).hexdigest()
