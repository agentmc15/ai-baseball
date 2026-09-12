from __future__ import annotations

from copy import deepcopy
from datetime import date
import hashlib
import json
from pathlib import Path

import pytest

from milb_engine.ingest import run_milb_ingest
from milb_engine.statsapi_milb import IncompleteMilbPayload, resolve_schedule_lifecycles, schedule_games
from baseball_core.storage import ImmutableRawStore
from test_milb_population import Network, REGISTRY, _client, _organizations


_REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
_JULY_2025_SCHEDULE_BINDINGS = {
    11: {
        "metadata_path": "raw/mlb_statsapi/2026/09/06/07/07e1946ce7a620f8ecb4329fa9db5797664c7c46ac072bdbf6685d5906f771ed.54ed31606399c4404d33.json",
        "payload_sha256": "07e1946ce7a620f8ecb4329fa9db5797664c7c46ac072bdbf6685d5906f771ed",
        "metadata_sha256": "03d607b54ac3b6faef5a8bba2f118363ed46472db8f594a69384736e0a0d7f23",
        "compressed_payload_sha256": "b0482a0a588c66247e4782ab8b0f7db761b924b76f574308e43e067086ca3787",
    },
    12: {
        "metadata_path": "raw/mlb_statsapi/2026/09/06/f2/f2ef2faf75d2200ed18d6c0646d36ffa4c2e467b6895f20c270dd946a10178e7.705695d8ff13ef39a020.json",
        "payload_sha256": "f2ef2faf75d2200ed18d6c0646d36ffa4c2e467b6895f20c270dd946a10178e7",
        "metadata_sha256": "6566e68c4a1aaec8927823d25a596145678ae41f33907ff56dfc1af27c8e2612",
        "compressed_payload_sha256": "c27d20163ac022c704e52228a5c2e4684d9556978906cf1199861b8f7739d6b2",
    },
    13: {
        "metadata_path": "raw/mlb_statsapi/2026/09/06/5f/5f83cc57a196ddfb848464aab5070e0049dde52a57a543972382d9fc46545a14.4732b39328a1406234ed.json",
        "payload_sha256": "5f83cc57a196ddfb848464aab5070e0049dde52a57a543972382d9fc46545a14",
        "metadata_sha256": "29906f61c6eae279deccbc9a3d92db319695eeecdab3463ca1679176128daeb5",
        "compressed_payload_sha256": "e8f26b9bfa44b53270b8d8065347f1c12dc67c24d1de470f6013653a556d740f",
    },
    14: {
        "metadata_path": "raw/mlb_statsapi/2026/09/06/cd/cda53f283183c0b2053dcd1f1f2c44ab29f0adb6c65bd1372288131d6755a92a.e4c3bd497e1a8d8c595d.json",
        "payload_sha256": "cda53f283183c0b2053dcd1f1f2c44ab29f0adb6c65bd1372288131d6755a92a",
        "metadata_sha256": "b3d2b6a58c1063c956db32fcd45482ac717a8d5f55d495d5810046a40fa465cd",
        "compressed_payload_sha256": "d23270254612d7e959fb5fb852cb757c4ebb2c178b5e3d54f47ad5cf5c15e04e",
    },
    16: {
        "metadata_path": "raw/mlb_statsapi/2026/09/06/86/862c2bb339688646fed225c76e3e2a6498e5a59ad086f68e15587d4a1d906d2b.c86e09607ffa9b5211cf.json",
        "payload_sha256": "862c2bb339688646fed225c76e3e2a6498e5a59ad086f68e15587d4a1d906d2b",
        "metadata_sha256": "3017a0719924695749298c773dc25397ab6f2189a11c37da4632c6e5a6fdd0b9",
        "compressed_payload_sha256": "c3ed9a6d42fa11461086c096318c71dff6a0be056f95fae95105af013879b4a3",
    },
}

_GAME_774353_SCHEDULE_BINDINGS = {
    "2024-07": {
        "metadata_path": "raw/mlb_statsapi/2026/09/06/c7/c721954fdc67d7af02313804c1b187ddfe7cf37b14940ee8e674043963341e2f.df79e0cf2adc472cb983.json",
        "payload_sha256": "c721954fdc67d7af02313804c1b187ddfe7cf37b14940ee8e674043963341e2f",
        "metadata_sha256": "a572e41d842a56d45a0af6218ce655c331facfbd8b2d8adb2751fe8ea98c7666",
        "compressed_payload_sha256": "04c7334439fa48dad89438fce9b426fba716fcbcb98203ec7c56e9527441a902",
    },
    "2024-08": {
        "metadata_path": "raw/mlb_statsapi/2026/09/06/6d/6da47a2c399d817ba7ae50bb6b3ae005f573c95861ad8892e21a7395a983becc.67d3bfda9963d5f03c5e.json",
        "payload_sha256": "6da47a2c399d817ba7ae50bb6b3ae005f573c95861ad8892e21a7395a983becc",
        "metadata_sha256": "8fa200a66f24f09c6661f11614d04b1fed51a7bb70958cf73192d6536b8098cb",
        "compressed_payload_sha256": "c9b54575d31da8b58fc0e5fea12d28e91f10ebb7f0d720294bfaad555d6f6f85",
    },
}


def _authenticated_july_2025_variants(game_pk: int) -> list[tuple[dict, dict]]:
    """Load only the preserved schedule inputs after binding state, metadata and payload."""
    raw_root = _REPOSITORY_ROOT / "var/mlb-platform"
    store = ImmutableRawStore(raw_root)
    state = json.loads((raw_root / "ingest/milb/state.json").read_text())["requests"]
    variants = []
    for sport_id, expected in _JULY_2025_SCHEDULE_BINDINGS.items():
        key = f"schedule:2025:{sport_id}:2025-07-01:2025-07-31"
        reference = state[key]
        assert reference["metadata_path"] == expected["metadata_path"]
        assert reference["payload_sha256"] == expected["payload_sha256"]
        assert reference["source_revision"] == f"sha256:{expected['payload_sha256']}"
        assert reference["request_scope"] == {
            "kind": "schedule", "season": 2025, "sport_id": sport_id,
            "start_date": "2025-07-01", "end_date": "2025-07-31",
        }
        metadata_path = raw_root / reference["metadata_path"]
        assert hashlib.sha256(metadata_path.read_bytes()).hexdigest() == expected["metadata_sha256"]
        artifact = store.load(reference["metadata_path"])
        assert artifact.payload_sha256 == expected["payload_sha256"]
        assert hashlib.sha256((raw_root / artifact.payload_path).read_bytes()).hexdigest() == expected["compressed_payload_sha256"]
        assert artifact.source_revision == reference["source_revision"]
        assert artifact.request_url == (
            "https://statsapi.mlb.com/api/v1/schedule?"
            f"sportId={sport_id}&startDate=2025-07-01&endDate=2025-07-31&gameType=R%2CF%2CD%2CL%2CW"
        )
        rows = schedule_games(store.read(artifact), expected_start=date(2025, 7, 1),
                              expected_end=date(2025, 7, 31), sport_id=sport_id)
        variants.extend((row, reference) for row in rows if row["gamePk"] == game_pk)
    return variants


def _authenticated_774353_variants() -> list[tuple[dict, dict]]:
    """Bind the two preserved monthly schedule sources containing game 774353."""
    raw_root = _REPOSITORY_ROOT / "var/mlb-platform"
    store = ImmutableRawStore(raw_root)
    state = json.loads((raw_root / "ingest/milb/state.json").read_text())["requests"]
    variants = []
    for month, expected in _GAME_774353_SCHEDULE_BINDINGS.items():
        start = f"{month}-01"
        end = "2024-07-31" if month == "2024-07" else "2024-08-31"
        reference = state[f"schedule:2024:16:{start}:{end}"]
        assert reference["metadata_path"] == expected["metadata_path"]
        assert reference["payload_sha256"] == expected["payload_sha256"]
        assert reference["source_revision"] == f"sha256:{expected['payload_sha256']}"
        assert reference["request_scope"] == {
            "kind": "schedule", "season": 2024, "sport_id": 16,
            "start_date": start, "end_date": end,
        }
        metadata_path = raw_root / reference["metadata_path"]
        assert hashlib.sha256(metadata_path.read_bytes()).hexdigest() == expected["metadata_sha256"]
        artifact = store.load(reference["metadata_path"])
        assert artifact.payload_sha256 == expected["payload_sha256"]
        assert hashlib.sha256((raw_root / artifact.payload_path).read_bytes()).hexdigest() == expected["compressed_payload_sha256"]
        assert artifact.source_revision == reference["source_revision"]
        assert artifact.request_url == (
            "https://statsapi.mlb.com/api/v1/schedule?"
            f"sportId=16&startDate={start}&endDate={end}&gameType=R%2CF%2CD%2CL%2CW"
        )
        rows = schedule_games(store.read(artifact), expected_start=date.fromisoformat(start),
                              expected_end=date.fromisoformat(end), sport_id=16)
        variants.extend((row, reference) for row in rows if row["gamePk"] == 774353)
    return variants


def _row(game_date: str, detail: str, *, game_pk: int = 781381) -> dict:
    code = "F" if detail in {"Final", "Completed Early"} else "D"
    return {
        "gamePk": game_pk,
        "gameGuid": "2dfd7ad8-7e4c-471c-a63d-310a3651ce1e",
        "season": "2025",
        "gameType": "R",
        "gameDate": game_date,
        "officialDate": "2025-04-03",
        "sport": {"id": 11},
        "status": {"abstractGameCode": code, "abstractGameState": "Final", "codedGameState": code,
                   "statusCode": code, "detailedState": detail},
        "teams": {"away": {"team": {"id": 451}}, "home": {"team": {"id": 484}}},
    }


def _ref(name: str) -> dict:
    return {"metadata_path": f"raw/{name}.json", "payload_sha256": name * 64,
            "source_revision": name, "request_scope": {"kind": "schedule", "season": 2025,
            "sport_id": 11, "start_date": "2025-04-01", "end_date": "2025-04-30"}}


def _linked_pair() -> tuple[dict, dict]:
    postponed = _row("2025-04-02T22:35:00Z", "Postponed")
    final = _row("2025-04-03T16:35:00Z", "Final")
    postponed["rescheduleDate"] = final["gameDate"]
    final["rescheduledFrom"] = postponed["gameDate"]
    return postponed, final


def _final_alias_pair() -> tuple[dict, dict]:
    first = _row("2025-04-02T22:35:00Z", "Final")
    second = _row("2025-04-03T16:35:00Z", "Final")
    for row in (first, second):
        row["teams"]["away"].update(score=5, isWinner=False)
        row["teams"]["home"].update(score=9, isWinner=True)
        row.update(isTie=False, scheduledInnings=7, tiebreaker="N")
    return first, second


def test_actual_781381_chain_is_source_linked_and_permutation_stable():
    postponed, final = _linked_pair()
    expected = resolve_schedule_lifecycles(
        [(postponed, _ref("a")), (final, _ref("b")), (postponed, _ref("c"))],
        requested_end=date(2025, 4, 30), outcome_cutoff=date(2025, 12, 31))
    reversed_result = resolve_schedule_lifecycles(
        [(postponed, _ref("c")), (final, _ref("b")), (postponed, _ref("a"))],
        requested_end=date(2025, 4, 30), outcome_cutoff=date(2025, 12, 31))
    assert expected == reversed_result
    assert expected.selected[0].game == final
    assert expected.pending == ()
    assert len(expected.evidence) == 1
    assert [row["status"] for row in expected.evidence[0]["variants"]] == ["Postponed", "Final"]
    assert expected.evidence[0]["variants"][0]["played_terminal"] is False
    assert expected.evidence[0]["variants"][1]["played_terminal"] is True
    assert len(expected.selected[0].source_refs) == 3


def test_cached_july_807472_final_alias_retains_raw_timing_and_is_permutation_stable():
    """Equivalent final rows coalesce without selecting either scheduled timestamp."""
    variants = _authenticated_july_2025_variants(807472)
    assert len(variants) == 2
    first, second = (row for row, _reference in variants)
    assert first["gameDate"] == "2025-07-02T14:05:00Z"
    assert second["gameDate"] == "2025-07-19T14:05:00Z"
    assert second["description"] == "Makeup of 7/2ppd"
    assert not any(key in first for key in ("rescheduleDate", "rescheduledFrom", "resumeDate", "resumedFrom"))
    assert not any(key in second for key in ("rescheduleDate", "rescheduledFrom", "resumeDate", "resumedFrom"))
    result = resolve_schedule_lifecycles(variants, requested_end=date(2025, 7, 31),
                                         outcome_cutoff=date(2025, 12, 31))
    reversed_result = resolve_schedule_lifecycles(list(reversed(variants)), requested_end=date(2025, 7, 31),
                                                  outcome_cutoff=date(2025, 12, 31))
    assert result == reversed_result
    assert result.selected[0].game["officialDate"] == "2025-07-19"
    assert "gameDate" not in result.selected[0].game
    assert result.selected[0].game["teams"]["away"]["score"] == 5
    assert result.selected[0].game["teams"]["home"]["score"] == 9
    assert result.evidence[0]["resolution_kind"] == "final_state_alias"
    assert result.evidence[0]["selected_row_sha256"] is None
    assert {row["game_date"] for row in result.evidence[0]["variants"]} == {
        "2025-07-02T14:05:00Z", "2025-07-19T14:05:00Z"}


def test_authenticated_774353_self_references_coalesce_and_retain_both_sources():
    variants = _authenticated_774353_variants()
    assert len(variants) == 2
    july, august = (row for row, _reference in variants)
    assert july["resumeDate"] == july["gameDate"] == "2024-08-05T14:00:00Z"
    assert august["resumedFrom"] == august["gameDate"] == "2024-08-05T14:00:00Z"

    result = resolve_schedule_lifecycles(variants, requested_end=date(2024, 8, 31),
                                         outcome_cutoff=date(2024, 12, 31))
    reversed_result = resolve_schedule_lifecycles(list(reversed(variants)), requested_end=date(2024, 8, 31),
                                                  outcome_cutoff=date(2024, 12, 31))

    assert result == reversed_result
    assert result.pending == ()
    assert "gameDate" not in result.selected[0].game
    assert result.evidence[0]["resolution_kind"] == "final_state_alias"
    assert result.evidence[0]["selected_row_sha256"] is None
    assert result.evidence[0]["links"] == []
    expected_refs = tuple(sorted((
        {field: reference[field] for field in
         ("metadata_path", "payload_sha256", "source_revision", "request_scope")}
        for _row, reference in variants
    ), key=lambda ref: json.dumps(ref, sort_keys=True, separators=(",", ":"))))
    assert result.selected[0].source_refs == expected_refs


@pytest.mark.parametrize("mutation", [
    lambda first, second: first["status"].update(codedGameState="D", detailedState="Suspended", statusCode="D"),
    lambda first, second: second["teams"]["home"].update(score=14),
    lambda first, second: second["teams"]["home"]["team"].update(id=999),
    lambda first, second: first.update(resumeDate="2024-08-05T10:00:00-04:00"),
    lambda first, second: (first.update(gameDate="not-a-timestamp", resumeDate="not-a-timestamp"),
                           second.update(gameDate="not-a-timestamp", resumedFrom="not-a-timestamp")),
])
def test_self_referential_alias_variants_fail_closed(mutation):
    first, second = _final_alias_pair()
    second["gameDate"] = first["gameDate"]
    first["resumeDate"] = first["gameDate"]
    second["resumedFrom"] = second["gameDate"]
    mutation(first, second)
    with pytest.raises(IncompleteMilbPayload):
        resolve_schedule_lifecycles([(first, _ref("a")), (second, _ref("b"))],
                                    requested_end=date(2025, 4, 30),
                                    outcome_cutoff=date(2025, 12, 31))


def test_makeup_description_cannot_turn_unlinked_same_identity_variants_into_a_lifecycle_edge():
    first, second = _linked_pair()
    first.pop("rescheduleDate")
    second.pop("rescheduledFrom")
    second["description"] = "Makeup of 4/2ppd"
    with pytest.raises(IncompleteMilbPayload):
        resolve_schedule_lifecycles([(first, _ref("a")), (second, _ref("b"))],
                                    requested_end=date(2025, 4, 30),
                                    outcome_cutoff=date(2025, 12, 31))


@pytest.mark.parametrize("guid_mutation", [
    lambda row: row.pop("gameGuid"),
    lambda row: row.update(gameGuid=None),
    lambda row: row.update(gameGuid=""),
    lambda row: row.update(gameGuid="   "),
    lambda row: row.update(gameGuid=807472),
])
def test_final_alias_requires_nonempty_string_game_guid(guid_mutation):
    first, second = _final_alias_pair()
    guid_mutation(second)
    with pytest.raises(IncompleteMilbPayload):
        resolve_schedule_lifecycles([(first, _ref("a")), (second, _ref("b"))],
                                    requested_end=date(2025, 4, 30),
                                    outcome_cutoff=date(2025, 12, 31))


@pytest.mark.parametrize("mutation", [
    lambda row: row.update(officialDate="2025-04-04"),
    lambda row: row["teams"]["away"].update(score=7),
    lambda row: row["teams"]["home"].update(isWinner=False),
    lambda row: row["status"].update(detailedState="Completed Early"),
])
def test_final_alias_rejects_any_official_date_or_final_result_conflict(mutation):
    first, second = _final_alias_pair()
    mutation(second)
    with pytest.raises(IncompleteMilbPayload, match="unlinked, branched, or cyclic"):
        resolve_schedule_lifecycles([(first, _ref("a")), (second, _ref("b"))],
                                    requested_end=date(2025, 4, 30), outcome_cutoff=date(2025, 12, 31))


@pytest.mark.parametrize("mutation", [
    lambda row: row.pop("officialDate"),
    lambda row: row.update(officialDate="not-a-date"),
    lambda row: row["teams"]["away"].pop("score"),
    lambda row: row["teams"]["away"].update(score=True),
    lambda row: row["teams"]["home"].update(isWinner=1),
    lambda row: row.pop("isTie"),
    lambda row: row.update(scheduledInnings=0),
    lambda row: row.update(tiebreaker="unknown"),
])
def test_final_alias_requires_complete_typed_final_result_proof(mutation):
    first, second = _final_alias_pair()
    mutation(second)
    with pytest.raises(IncompleteMilbPayload, match="unlinked, branched, or cyclic"):
        resolve_schedule_lifecycles([(first, _ref("a")), (second, _ref("b"))],
                                    requested_end=date(2025, 4, 30), outcome_cutoff=date(2025, 12, 31))


@pytest.mark.parametrize("mutation", [
    lambda row: row["teams"]["away"].update(isWinner=True),
    lambda row: row["teams"]["home"].update(isWinner=False),
    lambda row: row.update(isTie=True),
    lambda row: (row["teams"]["away"].update(score=5, isWinner=False),
                 row["teams"]["home"].update(score=5, isWinner=False)),
    lambda row: (row["teams"]["away"].update(score=5, isWinner=True),
                 row["teams"]["home"].update(score=5, isWinner=False), row.update(isTie=True)),
])
def test_final_alias_rejects_incoherent_score_winner_and_tie_states(mutation):
    first, second = _final_alias_pair()
    mutation(first); mutation(second)
    with pytest.raises(IncompleteMilbPayload, match="unlinked, branched, or cyclic"):
        resolve_schedule_lifecycles([(first, _ref("a")), (second, _ref("b"))],
                                    requested_end=date(2025, 4, 30), outcome_cutoff=date(2025, 12, 31))


def test_final_alias_accepts_coherent_tied_final():
    first, second = _final_alias_pair()
    for row in (first, second):
        row["teams"]["away"].update(score=5, isWinner=False)
        row["teams"]["home"].update(score=5, isWinner=False)
        row["isTie"] = True
    result = resolve_schedule_lifecycles([(first, _ref("a")), (second, _ref("b"))],
                                         requested_end=date(2025, 4, 30), outcome_cutoff=date(2025, 12, 31))
    assert result.evidence[0]["resolution_kind"] == "final_state_alias"
    assert result.selected[0].game["isTie"] is True


def test_postponed_cancelled_completed_and_resumed_chains_select_the_unique_tail():
    for terminal in ("Cancelled", "Completed Early"):
        first, last = _linked_pair()
        last["status"].update(detailedState=terminal, codedGameState="D" if terminal == "Cancelled" else "F",
                              statusCode="D" if terminal == "Cancelled" else "F")
        result = resolve_schedule_lifecycles([(first, _ref("a")), (last, _ref("b"))],
            requested_end=date(2025, 4, 30), outcome_cutoff=date(2025, 12, 31))
        assert result.selected[0].game["status"]["detailedState"] == terminal
        assert not result.pending

    first = _row("2025-04-23T00:05:00Z", "Final", game_pk=779873)
    resumed = _row("2025-04-23T22:30:00Z", "Final", game_pk=779873)
    first["resumeDate"] = resumed["gameDate"]
    resumed["resumedFrom"] = first["gameDate"]
    result = resolve_schedule_lifecycles([(resumed, _ref("b")), (first, _ref("a"))],
        requested_end=date(2025, 4, 30), outcome_cutoff=date(2025, 12, 31))
    assert result.selected[0].game == resumed
    assert result.evidence[0]["links"][0]["kind"] == "resume"


def test_multi_hop_postponement_selects_final_and_exact_duplicates_do_not_branch():
    first = _row("2025-04-24T18:00:00Z", "Postponed", game_pk=781071)
    second = _row("2025-04-25T18:00:00Z", "Postponed", game_pk=781071)
    final = _row("2025-04-26T18:00:00Z", "Final", game_pk=781071)
    first["rescheduleDate"] = second["gameDate"]
    second["rescheduledFrom"] = first["gameDate"]
    second["rescheduleDate"] = final["gameDate"]
    final["rescheduledFrom"] = second["gameDate"]
    result = resolve_schedule_lifecycles(
        [(second, _ref("b")), (first, _ref("a")), (second, _ref("c")), (final, _ref("d"))],
        requested_end=date(2025, 4, 30), outcome_cutoff=date(2025, 12, 31))
    assert result.selected[0].game == final
    assert len(result.evidence[0]["variants"]) == 3
    assert len(result.evidence[0]["links"]) == 2


@pytest.mark.parametrize("mutation", [
    lambda row: row.update(season=2025),
    lambda row: row.update(gameGuid="different"),
    lambda row: row["teams"]["home"]["team"].update(id=999),
    lambda row: row["sport"].update(id=12),
])
def test_typed_identity_conflicts_are_rejected_without_numeric_coercion(mutation):
    first, final = _linked_pair()
    mutation(final)
    with pytest.raises(IncompleteMilbPayload, match="conflict"):
        resolve_schedule_lifecycles([(first, _ref("a")), (final, _ref("b"))],
            requested_end=date(2025, 4, 30), outcome_cutoff=date(2025, 12, 31))


@pytest.mark.parametrize(("scope_mutation", "match"), [
    (lambda scope: scope.update(season=2024), "season conflicts with its source scope"),
    (lambda scope: scope.update(kind="teams"), "invalid source request scope"),
    (lambda scope: scope.update(season="2025"), "source scope has invalid season"),
])
def test_source_request_scope_must_be_typed_schedule_scope_matching_row_season(scope_mutation, match):
    row = _row("2025-04-03T16:35:00Z", "Final")
    reference = _ref("a")
    scope_mutation(reference["request_scope"])
    with pytest.raises(IncompleteMilbPayload, match=match):
        resolve_schedule_lifecycles([(row, reference)], requested_end=date(2025, 4, 30),
                                    outcome_cutoff=date(2025, 12, 31))


def test_unlinked_conflicting_finals_branch_and_cycle_are_hard_errors():
    first, final = _linked_pair()
    unlinked = deepcopy(final); unlinked["gameDate"] = "2025-04-04T16:35:00Z"
    with pytest.raises(IncompleteMilbPayload, match="unlinked, branched, or cyclic"):
        resolve_schedule_lifecycles([(first, _ref("a")), (unlinked, _ref("b"))],
            requested_end=date(2025, 4, 30), outcome_cutoff=date(2025, 12, 31))

    branch = deepcopy(final); branch["gameDate"] = final["gameDate"]
    branch["status"] = {**branch["status"], "detailedState": "Completed Early"}
    branch["rescheduledFrom"] = first["gameDate"]
    with pytest.raises(IncompleteMilbPayload, match="unlinked, branched, or cyclic"):
        resolve_schedule_lifecycles([(first, _ref("a")), (final, _ref("b")), (branch, _ref("c"))],
            requested_end=date(2025, 4, 30), outcome_cutoff=date(2025, 12, 31))

    final["resumeDate"] = first["gameDate"]
    first["resumedFrom"] = final["gameDate"]
    with pytest.raises(IncompleteMilbPayload, match="not chronological"):
        resolve_schedule_lifecycles([(first, _ref("a")), (final, _ref("b"))],
            requested_end=date(2025, 4, 30), outcome_cutoff=date(2025, 12, 31))


def test_missing_successor_is_pending_only_when_explicitly_beyond_requested_window():
    postponed = _row("2025-04-29T18:00:00Z", "Postponed", game_pk=781604)
    postponed["rescheduleDate"] = "2025-05-01T16:10:00Z"
    result = resolve_schedule_lifecycles([(postponed, _ref("a"))],
        requested_end=date(2025, 4, 30), outcome_cutoff=date(2025, 12, 31))
    assert result.pending == ({"game_pk": 781604,
        "reason": "lifecycle_successor_outside_requested_window",
        "expected_successor_at": "2025-05-01T16:10:00Z", "source_refs": [_ref("a")]},)
    assert result.evidence[0]["pending_reason"] == "lifecycle_successor_outside_requested_window"

    postponed["rescheduleDate"] = "2025-04-30T16:10:00Z"
    with pytest.raises(IncompleteMilbPayload, match="lacks its in-window lifecycle successor"):
        resolve_schedule_lifecycles([(postponed, _ref("a"))],
            requested_end=date(2025, 4, 30), outcome_cutoff=date(2025, 12, 31))


class PendingNetwork(Network):
    def request(self, method, url, *, headers, timeout_seconds):
        response = super().request(method, url, headers=headers, timeout_seconds=timeout_seconds)
        if "/schedule?" not in url:
            return response
        payload = json.loads(response.body)
        game = payload["dates"][0]["games"][0]
        game.update(gameDate="2025-07-10T18:00:00Z")
        game["status"] = {"abstractGameState": "Final", "codedGameState": "D",
                          "statusCode": "D", "detailedState": "Postponed"}
        game["rescheduleDate"] = "2025-07-12T18:00:00Z"
        body = json.dumps(payload).encode()
        return type(response)(response.status_code,
            {**response.headers, "content-length": str(len(body))}, body, response.url)


def test_ingest_emits_typed_pending_inventory_without_fetching_a_boxscore(tmp_path):
    network = PendingNetwork()
    manifest = run_milb_ingest(root=tmp_path, source_registry=REGISTRY, seasons=[2025],
        cutoff=date(2025, 12, 31), sport_ids=[13], team_ids=[10, 20],
        start_date=date(2025, 7, 10), end_date=date(2025, 7, 10), include_rosters=False,
        organizations=_organizations(tmp_path), _client=_client(tmp_path, network))
    assert not any(url.endswith("/77/boxscore") for url in network.urls)
    assert manifest["completeness_status"] == "incomplete"
    assert manifest["request_scope"]["lifecycle_resolution_basis"] == (
        "strict_linked_source_lifecycle_or_equivalent_final_state_alias")
    assert manifest["incomplete_count"] == 0
    assert manifest["lifecycle_pending_count"] == 1
    assert manifest["lifecycle_pending"][0]["game_pk"] == 77
    source_ref = manifest["lifecycle_pending"][0]["source_refs"][0]
    assert any(all(lineage.get(key) == value for key, value in source_ref.items())
               for lineage in manifest["source_lineages"])
    lifecycle = next(tmp_path / row["path"] for row in manifest["artifacts"]
                     if row["path"].endswith("lifecycle.json"))
    assert json.loads(lifecycle.read_text())[0]["game_pk"] == 77
