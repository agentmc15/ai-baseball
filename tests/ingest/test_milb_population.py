from __future__ import annotations

import hashlib
import json
from urllib.parse import parse_qs, urlparse
from datetime import date, datetime, timezone
from pathlib import Path

from baseball_core.storage import ImmutableRawStore
from baseball_core.transport import HttpResponse, PolicyTransport, SourcePolicies
from milb_engine.ingest import run_milb_ingest
from baseball_core.identity import Affiliation, AffiliationRegistry, stable_internal_id
from milb_engine.statsapi_milb import (StatsApiMilbClient, arrival_eligibility, discover_teams,
    normalize_game, normalize_roster, union_population)

REGISTRY = Path("config/sources.yaml")
DAY = date(2025, 7, 10)

def _line(pa, ab, hits):
    return {"plateAppearances": pa, "atBats": ab, "runs": 0, "hits": hits, "doubles": 0,
        "triples": 0, "homeRuns": 0, "rbi": 0, "baseOnBalls": pa-ab, "strikeOuts": 0,
        "stolenBases": 0, "caughtStealing": 0, "sacFlies": 0, "sacBunts": 0, "totalBases": hits}

class Network:
    def __init__(self, revision="v1", fail_box=False):
        self.revision, self.fail_box, self.urls = revision, fail_box, []
    def request(self, method, url, *, headers, timeout_seconds):
        self.urls.append(url)
        if "/teams?" in url:
            sport = int(parse_qs(urlparse(url).query)["sportId"][0])
            season = int(parse_qs(urlparse(url).query)["season"][0])
            first_id, second_id = (10, 20) if season == 2025 else (sport * 100 + 10, sport * 100 + 20)
            level_name = {11: "Triple-A", 12: "Double-A", 13: "High-A", 14: "Single-A", 16: "Rookie"}[sport]
            body = {"totalItems": 2, "teams": [
                {"id": first_id, "name": "Arizona Complex Pine Foxes" if sport == 16 else "Pine Foxes", "sport": {"id": sport, "name": level_name},
                 "league": {"id": 100, "name": "South Atlantic League"}, "parentOrg": {"id": 1}},
                {"id": second_id, "name": "DSL Lake Owls" if sport == 16 else "Lake Owls", "sport": {"id": sport, "name": level_name},
                 "league": {"id": 100, "name": "South Atlantic League"}, "parentOrg": {"id": 2}}]}
        elif "/schedule?" in url:
            game = {"gamePk": 77, "season": "2025", "officialDate": DAY.isoformat(), "gameType": "R",
                "sport": {"id": 13}, "status": {"abstractGameState": "Final", "detailedState": "Final"},
                "teams": {"away": {"team": {"id": 10}}, "home": {"team": {"id": 20}}}}
            body = {"totalGames": 1, "dates": [{"date": DAY.isoformat(), "totalGames": 1, "games": [game]}]}
        elif "/roster?" in url:
            team = 10 if "/10/" in url else 20
            roster_person = 111 if team == 10 else 201
            body = {"roster": [{"person": {"id": roster_person, "fullName": "Historical Player"},
                "position": {"code": "1"}, "status": {"description": "Released"}}]}
        elif url.endswith("/boxscore"):
            if self.fail_box:
                raise OSError("simulated interrupted boxscore")
            away, home = _line(1, 1, 1), _line(1, 1, 0)
            body = {"teams": {
                "away": {"teamStats": {"batting": away, "pitching": {"inningsPitched": "0.1",
                    "battersFaced": 1, "hits": 0, "runs": 0, "earnedRuns": 0, "baseOnBalls": 0,
                    "strikeOuts": 0, "homeRuns": 0}}, "players": {
                    "ID101": {"person": {"id": 101, "fullName": "Result Only"}, "stats": {"batting": away,
                        "pitching": {"inningsPitched": "0.1", "battersFaced": 1, "hits": 0, "runs": 0,
                            "earnedRuns": 0, "baseOnBalls": 0, "strikeOuts": 0, "homeRuns": 0}}}}},
                "home": {"teamStats": {"batting": home, "pitching": {"inningsPitched": "0.0",
                    "battersFaced": 1, "hits": 1, "runs": 0, "earnedRuns": 0, "baseOnBalls": 0,
                    "strikeOuts": 0, "homeRuns": 0}}, "players": {
                    "ID201": {"person": {"id": 201, "fullName": "Roster And Result"}, "stats": {"batting": home,
                        "pitching": {"inningsPitched": "0.0", "battersFaced": 1, "hits": 1, "runs": 0,
                            "earnedRuns": 0, "baseOnBalls": 0, "strikeOuts": 0, "homeRuns": 0}}}}}}}
        else:
            raise AssertionError(url)
        encoded = json.dumps(body).encode()
        return HttpResponse(200, {"content-type": "application/json", "etag": self.revision,
            "content-length": str(len(encoded))}, encoded, url)

def _client(root, network, *, offline=False, refresh=False, second=0):
    transport = PolicyTransport(SourcePolicies.from_file(REGISTRY), ImmutableRawStore(root),
        network=network, offline=offline, now=lambda: datetime(2025, 7, 11, 0, 0, second, tzinfo=timezone.utc),
        sleep=lambda _: None)
    return StatsApiMilbClient(transport, refresh=refresh)

def _organizations(root):
    path = root / "accepted-organizations.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([{"organization_id": __import__("baseball_core.identity", fromlist=["stable_internal_id"])
        .stable_internal_id("org", "mlb_statsapi", value)} for value in (1, 2)]))
    return path

def _run(root, client, **kwargs):
    return run_milb_ingest(root=root, source_registry=REGISTRY, seasons=[2025], cutoff=DAY,
        sport_ids=[13], team_ids=[10, 20], start_date=DAY, end_date=DAY,
        organizations=_organizations(root), _client=client, **kwargs)

def test_rosters_and_results_union_includes_released_and_result_only_players():
    team = {"team_id": "team", "organization_id": "org", "canonical_level": "High-A"}
    roster, quarantine = normalize_roster({"roster": [{"person": {"id": 1, "fullName": "Released"},
        "status": {"description": "Released"}}, {"person": {"id": 2, "fullName": "Veteran", "mlbDebutDate": "2020-01-01"}}]},
        team=team, season=2025, artifact={})
    assert not quarantine and roster[0]["roster_status"] == "Released"
    assert roster[1]["prospect_arrival_eligible"] is False
    result = [{"person_id": "result-only", "team_id": "team", "season": 2025,
               "population_source": "game_result"}]
    population = union_population(roster, result)
    assert len(population) == 3
    assert {source for row in population for source in row["population_sources"]} == {"full_season_roster", "game_result"}

def test_population_union_preserves_conflicting_status_eligibility_and_every_lineage():
    base = {"person_id": "p", "team_id": "t", "season": 2025, "organization_id": "o", "level_id": "AAA"}
    population = union_population(
        [{**base, "population_source": "full_season_roster", "roster_status": "Rehab Assignment",
          "prospect_arrival_eligible": False, "arrival_exclusion_reason": "rehab_assignment", "raw_artifact": "raw/roster-a.json"}],
        [{**base, "population_source": "full_season_roster", "roster_status": "Released",
          "prospect_arrival_eligible": True, "raw_artifact": "raw/roster-b.json"}],
        [{**base, "population_source": "game_result", "raw_artifact": "raw/box.json"}],
    )[0]
    assert population["source_lineages"] == ["raw/box.json", "raw/roster-a.json", "raw/roster-b.json"]
    assert len(population["observations"]) == 3 and len(population["status_evidence"]) == 2
    assert population["roster_status"] is None and population["roster_status_conflict"] is True
    assert population["prospect_arrival_eligible"] is None
    assert population["arrival_exclusion_reason"] == "conflicting_eligibility_evidence"

def test_invalid_person_ids_are_quarantined_with_coverage_dimensions():
    team = {"team_id": "team", "source_team_id": "10", "organization_id": "org", "canonical_level": "High-A"}
    roster, quarantine = normalize_roster({"roster": [{"person": {"id": 0}}, {"person": {"id": "7"}}]},
        team=team, season=2025, artifact={"metadata_path": "raw/roster.json"}, observed_on=DAY)
    assert roster == [] and len(quarantine) == 2
    assert all(row["season"] == 2025 and row["organization_id"] == "org" and
               row["level_id"] == "High-A" and row["source_team_id"] == "10" and
               row["raw_artifact"] == "raw/roster.json" for row in quarantine)

def test_roster_affiliation_and_frozen_t03_statuses_use_actual_observation_date():
    fixture = json.loads(Path("tests/fixtures/baseball/synthetic/entities.json").read_text())
    source_ids = json.loads(Path("tests/fixtures/milb/t03_source_ids.json").read_text())
    people = {row["person_id"]: row for row in fixture["people"]}
    team_ids = {name: stable_internal_id("team", "mlb_statsapi", value)
                for name, value in source_ids["teams"].items()}
    affiliations = []
    for row in fixture["affiliate_periods"]:
        affiliations.append(Affiliation(team_id=team_ids[row["team_id"]], organization_id=row["organization_id"],
            level_id="High-A", league_id="fixture-league", valid_from=date.fromisoformat(row["valid_from"]),
            valid_through=date.fromisoformat(row["valid_through"]) if row["valid_through"] else None,
            source_id="mlb_statsapi", source_revision="frozen-t03"))
    registry = AffiliationRegistry(affiliations)
    source_teams = {"totalItems": 2, "teams": [
        {"id": source_ids["teams"]["river-cats"], "name": "River Cats", "sport": {"id": 13},
         "classification": "Class A Advanced", "league": {"id": 100, "name": "Fixture League"}},
        {"id": source_ids["teams"]["pine-foxes"], "name": "Pine Foxes", "sport": {"id": 13},
         "classification": "Class A Advanced", "league": {"id": 100, "name": "Fixture League"}},
    ]}
    old_teams, _ = discover_teams(source_teams, season=2019, sport_id=13,
        affiliation_registry=registry, observed_on=date(2019, 7, 1))
    new_teams, _ = discover_teams(source_teams, season=2025, sport_id=13,
        affiliation_registry=registry, observed_on=DAY)
    assert {row["team_name"]: row["organization_id"] for row in old_teams} == {
        "River Cats": "org-mesa", "Pine Foxes": "org-harbor"}
    assert {row["team_name"]: row["organization_id"] for row in new_teams} == {
        "River Cats": "org-harbor", "Pine Foxes": "org-mesa"}

    event_types = {person_key: {row["event_type"] for row in fixture["roster_events"]
                               if row["person_id"] == person_key} for person_key in people}
    roster_entries = []
    for person_key, person in people.items():
        status = "Rehab Assignment" if "rehab_assignment" in event_types[person_key] else "Active"
        roster_entries.append({"person": {"id": source_ids["people"][person_key], "fullName": person["display_name"],
            "mlbDebutDate": person["mlb_debut"]}, "status": {"description": status}})
    river = next(row for row in new_teams if row["team_name"] == "River Cats")
    roster, quarantine = normalize_roster({"roster": roster_entries}, team=river, season=2025,
        artifact={"metadata_path": "raw/t03-roster-active.json"}, observed_on=DAY,
        affiliation_registry=registry)
    assert not quarantine and len(roster) == len(people)
    by_source = {row["source_person_id"]: row for row in roster}
    assert by_source[str(source_ids["people"]["person-trade-rehab"])]["prospect_arrival_eligible"] is False
    assert by_source[str(source_ids["people"]["person-nondebut"])]["prospect_arrival_eligible"] is None
    assert by_source[str(source_ids["people"]["person-incomplete"])]["prospect_arrival_eligible"] is None

    reentry_id = source_ids["people"]["person-reentry"]
    released, _ = normalize_roster({"roster": [{"person": {"id": reentry_id,
        "fullName": people["person-reentry"]["display_name"], "mlbDebutDate": people["person-reentry"]["mlb_debut"]},
        "status": {"description": "Released"}}]}, team=river, season=2025,
        artifact={"metadata_path": "raw/t03-roster-released.json"}, observed_on=date(2025, 1, 1),
        affiliation_registry=registry)

    player_keys = list(people)
    away_keys = [*player_keys[:3], "person-reentry"]
    home_keys = [key for key in player_keys if key not in away_keys]
    schedule = {"gamePk": 88001, "season": "2025", "officialDate": DAY.isoformat(), "gameType": "R",
        "status": {"abstractGameState": "Final", "detailedState": "Final"},
        "teams": {"away": {"team": {"id": 10}}, "home": {"team": {"id": 20}}}}
    def side_box(keys, faced):
        team_pitching = {"inningsPitched": "0.0", "battersFaced": faced, "hits": faced,
            "runs": 0, "earnedRuns": 0, "baseOnBalls": 0, "strikeOuts": 0, "homeRuns": 0}
        players = {
            f"ID{source_ids['people'][key]}": {"person": {"id": source_ids["people"][key],
                "fullName": people[key]["display_name"]}, "stats": {"batting": _line(1, 1, 1)}} for key in keys}
        first = f"ID{source_ids['people'][keys[0]]}"
        players[first]["stats"]["pitching"] = dict(team_pitching)
        return {"teamStats": {"batting": _line(len(keys), len(keys), len(keys)), "pitching": team_pitching},
                "players": players}
    result = normalize_game(schedule, {"teams": {"away": side_box(away_keys, len(home_keys)),
        "home": side_box(home_keys, len(away_keys))}},
        team_index={row["source_team_id"]: row for row in new_teams}, artifact={"metadata_path": "raw/t03-box.json"},
        affiliation_registry=registry)
    population = union_population(roster, released, result["population"])
    assert len({row["person_id"] for row in population}) == len(people)
    reentry = next(row for row in population if row["source_person_id"] == str(reentry_id))
    assert reentry["roster_status"] is None and reentry["roster_status_conflict"] is True
    assert {row["raw_artifact"] for row in reentry["observations"]} == {
        "raw/t03-roster-active.json", "raw/t03-roster-released.json", "raw/t03-box.json"}

def test_veteran_rehab_is_not_prospect_arrival_and_unknown_followup_is_not_zero():
    assert arrival_eligibility(mlb_debut="2020-01-01", observed_on=DAY) == (False, "mlb_debut_precedes_milb_observation")
    assert arrival_eligibility(mlb_debut=None, observed_on=DAY) == (None, "mlb_debut_unknown_requires_followup")
    assert arrival_eligibility(mlb_debut=None, observed_on=DAY, assignment_kind="rehab") == (False, "rehab_assignment")

def test_resumable_idempotent_workflow_publishes_denominators_and_lineage(tmp_path):
    first = _run(tmp_path, _client(tmp_path, Network()))
    replay = _run(tmp_path, _client(tmp_path, Network(), offline=True), offline=True)
    assert first == replay and first["completeness_status"] == "complete"
    assert first["counts"]["population"] == 3
    assert {row["kind"] for row in first["source_lineages"]} == {"teams", "schedule", "roster", "boxscore"}
    coverage_path = next(tmp_path / row["path"] for row in first["artifacts"] if row["path"].endswith("coverage.json"))
    coverage = json.loads(coverage_path.read_text())
    assert sum(row["expected_team_game_count"] for row in coverage) == 2
    assert sum(row["observed_team_game_count"] for row in coverage) == 2
    batting_path = next(tmp_path / row["path"] for row in first["artifacts"] if row.get("table") == "player_season_batting")
    batting = __import__("pyarrow.parquet", fromlist=["read_table"]).read_table(batting_path).to_pylist()
    assert all(row["aggregation_scope"] == "partial_requested_window" and row["season_outcome_complete"] is False
               for row in batting)
    for artifact in first["artifacts"]:
        path = tmp_path / artifact["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == artifact["sha256"]

def test_interrupted_boxscore_resumes_from_validated_request_checkpoints(tmp_path):
    interrupted = _run(tmp_path, _client(tmp_path, Network(fail_box=True)))
    assert interrupted["completeness_status"] == "incomplete" and interrupted["incomplete_count"] == 1
    state = json.loads((tmp_path / "ingest/milb/state.json").read_text())
    assert {row["request_scope"]["kind"] for row in state["requests"].values()} == {"teams", "schedule", "roster"}
    resumed = _run(tmp_path, _client(tmp_path, Network()))
    assert resumed["completeness_status"] == "complete" and resumed["counts"]["game"] == 1

def test_revision_changes_snapshot_and_2020_is_documented_no_play(tmp_path):
    first = _run(tmp_path, _client(tmp_path, Network("v1"), refresh=True), refresh=True)
    second = _run(tmp_path, _client(tmp_path, Network("v2"), refresh=True, second=1), refresh=True)
    assert first["snapshot_id"] != second["snapshot_id"]
    no_play = run_milb_ingest(root=tmp_path / "no-play", source_registry=REGISTRY,
        seasons=[2020], cutoff=date(2020, 12, 31), sport_ids=[11, 16],
        organizations=_organizations(tmp_path / "no-play"), _client=_client(tmp_path / "no-play", Network()))
    assert no_play["completeness_status"] == "complete"
    assert no_play["no_play_periods"][0]["reason"] == "cancelled_affiliated_season"
    coverage_path = next(tmp_path / "no-play" / row["path"] for row in no_play["artifacts"] if row["path"].endswith("coverage.json"))
    coverage = json.loads(coverage_path.read_text())
    assert {row["level_id"] for row in coverage} == {"AAA", "Complex", "DSL"}
    assert {row["organization_id"] for row in coverage if row["organization_id"] is not None} == {
        __import__("baseball_core.identity", fromlist=["stable_internal_id"]).stable_internal_id("org", "mlb_statsapi", value)
        for value in (1, 2)}
    assert all(row["state"] == "structurally_unavailable" and row["observed_game_denominator"] == 0 for row in coverage)
