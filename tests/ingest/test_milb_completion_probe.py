"""Offline contract tests for the bounded historical completion probe."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import runpy
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from baseball_core.identity import stable_internal_id
from baseball_core.storage import ImmutableRawStore
from milb_engine.statsapi_milb import normalize_game

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts/probe_milb_completion_history.py"


@pytest.fixture()
def module():
    return runpy.run_path(str(SCRIPT))


def test_real_cache_dry_run_authenticates_exact_three_without_writes(module, capsys, monkeypatch):
    root = REPO / "var/mlb-platform"
    before = {path: hashlib.sha256(path.read_bytes()).hexdigest()
              for path in (root / "training/chronology").rglob("*") if path.is_file()}
    selections = module["authenticated_selections"](root)
    assert [(row["game_pk"], row["season"], row["sport_id"]) for row in selections] == [
        (275381, 2010, 15), (578203, 2019, 15), (780034, 2025, 11),
    ]
    monkeypatch.setattr(module["sys"], "argv", [str(SCRIPT)])
    module["main"]()
    rendered = json.loads(capsys.readouterr().out)
    assert rendered["dry_run"] is True and rendered["network"] is False
    assert rendered["writes"] is False and rendered["training_ready"] is False
    assert len(rendered["selections"]) == 3
    after = {path: hashlib.sha256(path.read_bytes()).hexdigest()
             for path in (root / "training/chronology").rglob("*") if path.is_file()}
    assert after == before


def test_rejects_tampered_canonical_raw_binding(module, monkeypatch):
    original = module["_artifact_map"]

    def tampered(store, metadata_path):
        value = original(store, metadata_path)
        value["request_url"] = "https://statsapi.mlb.com/api/v1/game/999/boxscore"
        return value

    monkeypatch.setitem(module["authenticated_selections"].__globals__, "_artifact_map", tampered)
    with pytest.raises(ValueError, match="raw source binding"):
        module["authenticated_selections"](REPO / "var/mlb-platform")


def test_rejects_rehashed_manifest_or_declared_artifact_attack(module, monkeypatch):
    manifest = REPO / "var/mlb-platform/milb/snapshots/milb-2010-2010-9a8b0bc1c36e292e/manifest.json"
    original = manifest.read_bytes()
    altered = json.loads(original)
    altered["artifacts"][0]["sha256"] = "0" * 64
    rehashed = json.dumps(altered, sort_keys=True).encode()
    original_read = Path.read_bytes

    def attacked_read(path):
        return rehashed if path == manifest else original_read(path)

    monkeypatch.setattr(Path, "read_bytes", attacked_read)
    with pytest.raises(ValueError, match="independent pin"):
        module["authenticated_selections"](REPO / "var/mlb-platform")


def test_rejects_wrong_season_sport_and_missing_game(module, monkeypatch):
    rows = [{"season": 2010, "source_game_id": "275381", "source_id": "mlb_statsapi",
             "raw_artifact": "unused"}]

    class Table:
        def to_pylist(self):
            return rows

    monkeypatch.setattr(module["pq"], "read_table", lambda path: Table())
    monkeypatch.setitem(module["authenticated_selections"].__globals__, "_artifact_map", lambda *args: {
        "source_id": "mlb_statsapi", "request_url": "https://statsapi.mlb.com/api/v1/game/275381/boxscore"})
    monkeypatch.setitem(module["authenticated_selections"].__globals__, "_schedule_sport", lambda *args: 99)
    with pytest.raises(ValueError, match="sport differs"):
        module["authenticated_selections"](REPO / "var/mlb-platform")
    monkeypatch.setitem(module["authenticated_selections"].__globals__, "_schedule_sport", lambda *args: 15)
    rows.clear()
    with pytest.raises(ValueError, match="lacks a real game identifier"):
        module["authenticated_selections"](REPO / "var/mlb-platform")


@pytest.mark.parametrize("body, message", [
    (b"not json", "malformed"),
    (b"[]", "malformed"),
    (b'{"gamePk": 2, "gameData": []}', "malformed"),
    (b'{"gamePk": 1, "gameData": {"game": {"season": "2010"}}}', "game differs"),
    (b'{"gamePk": 2, "gameData": {"game": {"season": "2011"}}}', "season differs"),
    (b'{"gamePk": 2, "gameData": {"game": {"season": "2010"}}}', "dated team identity"),
])
def test_rejects_malformed_or_wrong_feed_response(module, body, message):
    with pytest.raises(ValueError, match=message):
        module["_parse_feed"](body, {"game_pk": 2, "season": 2010, "sport_id": 15})


def _selections():
    return tuple({"game_pk": game, "season": season, "sport_id": sport,
                  "feed_url": f"https://statsapi.mlb.com/api/v1.1/game/{game}/feed/live",
                  "snapshot_id": f"fixture-{game}", "canonical_manifest": {"path": "x", "sha256": "a" * 64},
                  "canonical_game_artifact": {"path": "x", "sha256": "b" * 64},
                  "canonical_raw": {"metadata_path": "x"}, "_snapshot_path": Path("fixture"),
                  "_canonical_game": {"source_game_id": str(game)}}
                 for game, season, sport in ((1, 2010, 15), (2, 2019, 15), (3, 2025, 11)))


def _feed(selection: dict, *, state: str = "Final", timed: bool = True) -> bytes:
    about = {"atBatIndex": 0, "isComplete": True, "endTime": "2026-09-05T00:00:00Z"}
    if not timed:
        about.pop("endTime")
    teams = {side: {"id": team_id, "season": selection["season"],
                    "sport": {"id": selection["sport_id"]}}
             for side, team_id in (("away", 10), ("home", 20))}
    return json.dumps({"gamePk": selection["game_pk"], "gameData": {"game": {
        "season": str(selection["season"])}, "teams": teams,
        "status": {"abstractGameState": "Final" if state == "Final" else "Live",
                   "detailedState": state}}, "liveData": {"plays": {
        "allPlays": [{"about": about}], "currentPlay": {"about": about}}}}).encode()


def _consumer_fixtures(root: Path) -> tuple[tuple[dict, ...], tuple[bytes, ...]]:
    """Build three tiny canonical snapshots and matching source-shaped live feeds."""
    fixture = json.loads((REPO / "tests/fixtures/milb/source_shaped_game.json").read_text())
    team_rows = [
        {"source_id": "mlb_statsapi", "source_team_id": str(source_id),
         "team_id": stable_internal_id("team", "mlb_statsapi", source_id),
         "organization_id": None, "canonical_level": "High-A"}
        for source_id in (10, 20)
    ]
    team_index = {row["source_team_id"]: row for row in team_rows}
    selections, payloads = [], []
    for game_pk in (1, 2, 3):
        schedule = deepcopy(fixture["schedule"])
        schedule["gamePk"] = game_pk
        boxscore = deepcopy(fixture["boxscore"])
        normalized = normalize_game(
            schedule, boxscore, team_index=team_index, artifact={"metadata_path": "fixture"})
        snapshot = root / "milb/snapshots" / f"fixture-{game_pk}"
        snapshot.mkdir(parents=True)
        for table, rows in {
            "team": team_rows,
            "game": normalized["game"],
            "team_game": normalized["team_game"],
            "player_game_batting": normalized["player_game_batting"],
            "player_game_pitching": normalized["player_game_pitching"],
        }.items():
            pq.write_table(pa.Table.from_pylist(rows), snapshot / f"{table}.parquet")
        selection = {
            "game_pk": game_pk,
            "season": 2025,
            "sport_id": 13,
            "feed_url": f"https://statsapi.mlb.com/api/v1.1/game/{game_pk}/feed/live",
            "snapshot_id": f"fixture-{game_pk}",
            "canonical_manifest": {"path": "x", "sha256": "a" * 64},
            "canonical_game_artifact": {"path": "x", "sha256": "b" * 64},
            "canonical_raw": {"metadata_path": "x"},
            "_snapshot_path": snapshot,
            "_canonical_game": normalized["game"][0],
        }
        about = {"atBatIndex": 0, "isComplete": True,
                 "endTime": "2026-09-05T00:00:00Z"}
        feed = {
            "gamePk": game_pk,
            "gameData": {
                "game": {"season": "2025", "type": "R"},
                "datetime": {"officialDate": schedule["officialDate"]},
                "status": schedule["status"],
                "teams": {
                    "away": {"id": 10, "season": 2025, "sport": {"id": 13}},
                    "home": {"id": 20, "season": 2025, "sport": {"id": 13}},
                },
            },
            "liveData": {
                "boxscore": boxscore,
                "plays": {"allPlays": [{"about": about}],
                          "currentPlay": {"about": about}},
            },
        }
        selections.append(selection)
        payloads.append(json.dumps(feed).encode())
    return tuple(selections), tuple(payloads)


def _cached_feeds(root: Path, selections: tuple[dict, ...], payloads: tuple[bytes, ...]) -> tuple[str, ...]:
    store = ImmutableRawStore(root)
    result = []
    for selection, payload in zip(selections, payloads, strict=True):
        artifact = store.put(source_id="mlb_statsapi", payload=payload,
            retrieved_at=datetime(2026, 9, 6, tzinfo=timezone.utc), source_revision="fixture",
            request_url=selection["feed_url"], content_type="application/json")
        result.append(artifact.metadata_path)
    return tuple(result)


def test_offline_replay_is_network_free_capped_and_immutable(module, monkeypatch, tmp_path):
    selections, payloads = _consumer_fixtures(tmp_path)
    cached = _cached_feeds(tmp_path, selections, payloads)
    monkeypatch.setitem(module["execute"].__globals__, "authenticated_selections", lambda root: selections)
    calls = []
    from baseball_core.transport import HttpxNetwork, PolicyTransport
    original = PolicyTransport.fetch

    monkeypatch.setattr(HttpxNetwork, "request", lambda *args, **kwargs:
                        pytest.fail("offline replay attempted a network request"))

    def observed(self, source_id, endpoint_id, url, **kwargs):
        calls.append((source_id, endpoint_id, url, kwargs))
        return original(self, source_id, endpoint_id, url, **kwargs)

    monkeypatch.setattr(PolicyTransport, "fetch", observed)
    first = module["execute"](tmp_path, run=False, offline=True, cache_metadata=cached)
    second = module["execute"](tmp_path, run=False, offline=True, cache_metadata=cached)
    assert len(calls) == 6
    assert all(call[3]["cache_metadata"] for call in calls)
    assert first == second
    index = tmp_path / first["source_index"]["path"]
    receipt = tmp_path / first["receipt"]["path"]
    assert hashlib.sha256(index.read_bytes()).hexdigest() == first["source_index"]["sha256"]
    assert hashlib.sha256(receipt.read_bytes()).hexdigest() == first["receipt"]["sha256"]
    value = json.loads(index.read_text())
    assert set(value) == {"schema_version", "provenance", "source_vintage", "training_ready",
                          "source_policy", "acquisition_code", "sources"}
    assert value["training_ready"] is False and len(value["sources"]) == 3
    assert json.loads(receipt.read_text())["gaps"] == []


def test_nonfinal_and_incomplete_feeds_are_immutable_receipt_gaps(module, monkeypatch, tmp_path):
    selections = _selections()
    cached = _cached_feeds(tmp_path, selections, (
        _feed(selections[0], state="Live"),
        json.dumps({"gamePk": 2, "gameData": {"game": {"season": "2019"}, "teams": {
                    "away": {"season": 2019, "sport": {"id": 15}},
                    "home": {"season": 2019, "sport": {"id": 15}},
                }, "status": {"abstractGameState": "Final", "detailedState": "Final"}}}).encode(),
        _feed(selections[2], timed=False)))
    monkeypatch.setitem(module["execute"].__globals__, "authenticated_selections", lambda root: selections)
    result = module["execute"](tmp_path, run=False, offline=True, cache_metadata=cached)
    index = json.loads((tmp_path / result["source_index"]["path"]).read_text())
    receipt = json.loads((tmp_path / result["receipt"]["path"]).read_text())
    assert index["sources"] == []
    assert [row["reason"] for row in receipt["gaps"]] == [
        "not_terminal_final", "missing_completed_play_history",
        "incomplete_or_untimed_play_history"]


def test_identity_only_and_missing_play_history_are_not_success_sources(module):
    selection = _selections()[0]
    identity_only = module["_parse_feed"](
        json.dumps({"gamePk": 1, "gameData": {"game": {
            "season": "2010"}, "teams": {
                "away": {"season": 2010, "sport": {"id": 15}},
                "home": {"season": 2010, "sport": {"id": 15}},
            }}}).encode(), selection)
    assert module["_completion_gap"](identity_only) == "not_terminal_final"
    terminal_without_plays = json.loads(_feed(selection))
    del terminal_without_plays["liveData"]
    assert module["_completion_gap"](terminal_without_plays) == "missing_completed_play_history"
    malformed = json.loads(_feed(selection))
    malformed["liveData"]["plays"] = []
    with pytest.raises(ValueError, match="malformed"):
        module["_completion_gap"](malformed)


def test_dated_team_scope_is_required_and_accepts_actual_archived_shape(module):
    """Portable regression for the 2010 feed shape: no game.sportId exists."""
    selection = _selections()[0]
    actual_shape = {
        "gamePk": 1,
        "gameData": {
            "game": {"season": "2010", "type": "R"},
            "teams": {
                "away": {"id": 461, "season": 2010, "sport": {"id": 15}},
                "home": {"id": 435, "season": 2010, "sport": {"id": 15}},
            },
        },
    }
    assert "sportId" not in actual_shape["gameData"]["game"]
    assert module["_parse_feed"](json.dumps(actual_shape).encode(), selection) == actual_shape
    for side, field, value, message in (
        ("away", "season", 2011, "team season differs"),
        ("home", "sport", {"id": 11}, "sport differs"),
        ("away", "sport", None, "sport differs"),
    ):
        attacked = deepcopy(actual_shape)
        attacked["gameData"]["teams"][side][field] = value
        with pytest.raises(ValueError, match=message):
            module["_parse_feed"](json.dumps(attacked).encode(), selection)


def test_archived_2010_payload_passes_parser_and_actual_consumer(module):
    root = REPO / "var/mlb-platform"
    metadata = (root / "raw/mlb_statsapi/2026/09/06/a2/"
                "a255e1b148a1b3b492556cab97f32038f0cf678a91a24c325397fce890dd2323"
                ".a3f80a4546c50756378b.json")
    if not metadata.is_file():
        pytest.skip("archived authorized response is not present in this checkout")
    selection = module["authenticated_selections"](root)[0]
    store = ImmutableRawStore(root)
    artifact = store.load(str(metadata.relative_to(root)))
    assert artifact.payload_sha256 == (
        "a255e1b148a1b3b492556cab97f32038f0cf678a91a24c325397fce890dd2323")
    payload = store.read(artifact)
    assert "sportId" not in json.loads(payload)["gameData"]["game"]
    feed = module["_parse_feed"](payload, selection)
    import baseball_forecast.chronology as chronology
    completion = chronology._reconcile_feed(
        selection["_snapshot_path"], selection["_canonical_game"], feed, artifact)
    assert completion[0] <= datetime.fromisoformat(artifact.retrieved_at)


@pytest.mark.parametrize("mutation, message", [
    ("official_date", "official date"),
    ("away_team", "team is absent"),
    ("counts", "unreconciled away batting plateAppearances"),
])
def test_valid_terminal_feed_uses_real_consumer_reconciliation(
        module, tmp_path, mutation, message):
    selections, payloads = _consumer_fixtures(tmp_path)
    cached = _cached_feeds(tmp_path, selections, payloads)
    store = ImmutableRawStore(tmp_path)
    artifact = store.load(cached[0])
    feed = json.loads(payloads[0])
    import baseball_forecast.chronology as chronology

    completion = chronology._reconcile_feed(
        selections[0]["_snapshot_path"], selections[0]["_canonical_game"], feed, artifact)
    assert completion[0].isoformat() == "2026-09-05T00:00:00+00:00"
    attacked = deepcopy(feed)
    if mutation == "official_date":
        attacked["gameData"]["datetime"]["officialDate"] = "2025-07-11"
    elif mutation == "away_team":
        attacked["gameData"]["teams"]["away"]["id"] = 999
    else:
        attacked["liveData"]["boxscore"]["teams"]["away"]["teamStats"]["batting"][
            "plateAppearances"] += 1
    with pytest.raises(ValueError, match=message):
        chronology._reconcile_feed(
            selections[0]["_snapshot_path"], selections[0]["_canonical_game"], attacked, artifact)


def test_transport_failures_become_honest_gaps_and_replay_as_archived(module, monkeypatch, tmp_path):
    selections = _selections()
    monkeypatch.setitem(module["execute"].__globals__, "authenticated_selections", lambda root: selections)
    from baseball_core.transport import HttpStatusError, PolicyTransport, TransportError
    calls = []

    def unavailable(self, source_id, endpoint_id, url, **kwargs):
        calls.append(url)
        game_pk = int(url.split("/")[-3])
        if game_pk == 1:
            raise HttpStatusError(404)
        if game_pk == 2:
            try:
                raise HttpStatusError(503)
            except HttpStatusError as cause:
                raise TransportError("request exhausted bounded retry policy after 3 attempts") from cause
        raise TransportError("request exhausted elapsed-time policy")

    monkeypatch.setattr(PolicyTransport, "fetch", unavailable)
    acquired = module["execute"](tmp_path, run=True, offline=False, cache_metadata=())
    assert len(calls) == 3
    index = json.loads((tmp_path / acquired["source_index"]["path"]).read_text())
    receipt = json.loads((tmp_path / acquired["receipt"]["path"]).read_text())
    assert index["sources"] == []
    assert [gap["artifact"] for gap in receipt["gaps"]] == [None, None, None]
    assert not (tmp_path / "raw").exists()
    assert [gap["transport_error"].get("status_code") for gap in receipt["gaps"]] == [404, 503, None]
    assert all(gap["evidence_basis"] == "observed_network_attempt" for gap in receipt["gaps"])

    calls.clear()
    replayed = module["execute"](
        tmp_path, run=False, offline=True, cache_metadata=(),
        failure_receipt=acquired["receipt"]["path"])
    repeated = module["execute"](
        tmp_path, run=False, offline=True, cache_metadata=(),
        failure_receipt=acquired["receipt"]["path"])
    assert calls == [] and replayed == repeated
    replay_receipt = json.loads((tmp_path / replayed["receipt"]["path"]).read_text())
    assert all(gap["reason"] == "transport_failure" for gap in replay_receipt["gaps"])
    assert all(gap["evidence_basis"] == "archived_failed_attempt"
               and gap["availability_at_replay"] == "not_observed"
               and gap["origin_receipt"]["sha256"] == acquired["receipt"]["sha256"]
               for gap in replay_receipt["gaps"])


def test_request_cap_and_malformed_cached_response_reject(module, monkeypatch, tmp_path):
    selections = _selections()
    monkeypatch.setitem(module["execute"].__globals__, "authenticated_selections", lambda root: (*selections, selections[0]))
    with pytest.raises(ValueError, match="request cap"):
        module["execute"](tmp_path, run=True, offline=False, cache_metadata=())
    cached = _cached_feeds(tmp_path, selections, (b"not json", _feed(selections[1]), _feed(selections[2])))
    monkeypatch.setitem(module["execute"].__globals__, "authenticated_selections", lambda root: selections)
    with pytest.raises(ValueError, match="malformed"):
        module["execute"](tmp_path, run=False, offline=True, cache_metadata=cached)


def test_default_and_offline_missing_cache_never_open_network(module, monkeypatch, tmp_path):
    selections = _selections()
    monkeypatch.setitem(module["main"].__globals__, "authenticated_selections", lambda root: selections)
    monkeypatch.setattr(module["sys"], "argv", [str(SCRIPT), "--root", str(tmp_path)])
    module["main"]()
    with pytest.raises(ValueError, match="exactly three"):
        module["execute"](tmp_path, run=False, offline=True, cache_metadata=())
