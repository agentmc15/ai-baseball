from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
import pyarrow as pa
import pyarrow.parquet as pq

from baseball_app.data_pilot_revalidation import (
    DataPilotRevalidationError,
    build_data_pilot_revalidation,
)
import baseball_app.data_pilot_revalidation as revalidation
import baseball_app.cli as cli


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture(autouse=True)
def _bounded_semantic_fixture(monkeypatch: pytest.MonkeyPatch) -> None:
    def validate(repairs, *, repository_root, platform_root):
        replay_row = next(row for row in repairs if row["kind"] == "mlb_event_charge_replay")
        replay = json.loads((platform_root / replay_row["path"]).read_text())
        return ({"mlb_replay_games": 67, "mlb_charged_pitcher_rows": 1}, [], replay)
    monkeypatch.setattr(revalidation, "_validate_repair_proofs", validate)


def _inputs(tmp_path: Path) -> tuple[Path, Path, dict, list[dict[str, str]]]:
    repository = tmp_path / "repository"
    platform = tmp_path / "platform"
    repository.mkdir()
    platform.mkdir()
    contract = repository / "audit.py"
    contract.write_text("# current audit contract\n")
    for relative in (
        "src/baseball_app/data_pilot_revalidation.py",
        "tests/audits/test_data_pilot_revalidation.py",
    ):
        path = repository / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {relative}\n")
    frozen_path = repository / "phase02.json"
    frozen = {"provenance": "real", "summary": {"games": 95},
              "audit_contracts": [{"path": "old.py", "sha256": "0" * 64}]}
    frozen_path.write_text(json.dumps(frozen))
    fresh = {**frozen, "audit_contracts": [{"path": "audit.py", "sha256": _sha(contract)}]}
    historical = repository / "historical.json"
    mapping = repository / "mapping.json"
    mapping.write_text("{}")
    historical.write_text(json.dumps({
        "task_id": "T18", "additive_code_repairs": [],
        "mapping": {"path": mapping.name},
        "real_bounded_evidence": [
            {"season": 2010, "incomplete": 0, "quarantine": 0},
            {"season": 2019, "incomplete": 0, "quarantine": 0},
        ],
    }))
    event = repository / "event.json"
    focused = repository / "event_test.py"
    focused.write_text("# event repair test\n")
    event.write_text(json.dumps({
        "task_id": "T18", "implementation": {"files": []},
        "focused_test": {"path": focused.name},
        "serialization_repair": {"rejected_candidate_snapshot": "mlb-2025-2025-1e6a3619ed5135f6"},
    }))
    cli_path = repository / "src/baseball_app/cli.py"
    cli_path.parent.mkdir(parents=True, exist_ok=True)
    cli_path.write_text("# compatible cli\n")
    cli_test = repository / "cli_test.py"
    cli_test.write_text("# compatibility test\n")
    cli_successor = repository / "cli_successor.json"
    cli_successor.write_text(json.dumps({
        "code_successor": {"path": "src/baseball_app/cli.py"},
        "tests": {"files": [{"path": cli_test.name}]},
    }))
    lifecycle_test = repository / "lifecycle_test.py"
    lifecycle_test.write_text("# lifecycle test\n")
    lifecycle = repository / "lifecycle.json"
    lifecycle.write_text(json.dumps({
        "accepted_code_predecessor_proof": {"path": "phase02.json", "files": []},
        "tests": {"path": lifecycle_test.name},
        "source_snapshot": {"metadata_path": "source.json", "payload_path": "source.bin"},
    }))
    (platform / "source.json").write_text("{}")
    (platform / "source.bin").write_bytes(b"source")
    pa_path = platform / "plate_appearance.parquet"
    charged = {
        "game_id": "game:mlb_statsapi:778527", "plate_appearance_id": "49",
        "pitcher_person_id": "person-9e08e409-1120-57b1-9acd-d10651be49e6",
        "charged_pitcher_person_id": "person-5b717312-ce3b-55c7-b52c-738b0e22c3b5",
        "pitcher_charge_rule": "official_baseball_rules_2025_9.16(h)(1)",
    }
    rows = [charged, *({**charged, "plate_appearance_id": str(index),
                        "charged_pitcher_person_id": None, "pitcher_charge_rule": None}
                       for index in range(1, 5021))]
    pq.write_table(pa.Table.from_pylist(rows), pa_path)
    replay = platform / "manifest.json"
    replay.write_text(json.dumps({
        "snapshot_id": "mlb-2025-2025-cef7c583a75dcd51",
        "serialization_contract": "mlb_plate_appearance_pitcher_charge_v1",
        "normalized_game_count": 67, "incomplete_game_count": 0, "mismatch_count": 0,
        "artifacts": [{"table": "plate_appearance", "path": pa_path.name,
                       "row_count": 5021, "sha256": _sha(pa_path)}],
    }))
    evidence = [
        {"kind": "milb_historical_class", "scope": "repository", "path": historical.name,
         "sha256": _sha(historical)},
        {"kind": "mlb_event_charge", "scope": "repository", "path": event.name,
         "sha256": _sha(event)},
        {"kind": "mlb_event_charge_replay", "scope": "platform", "path": replay.name,
         "sha256": _sha(replay)},
        {"kind": "training_audit_cli", "scope": "repository", "path": cli_successor.name,
         "sha256": _sha(cli_successor)},
        {"kind": "milb_lifecycle", "scope": "repository", "path": lifecycle.name,
         "sha256": _sha(lifecycle)},
    ]
    return repository, platform, fresh, evidence


def test_revalidation_binds_frozen_facts_current_code_and_repair_proof(tmp_path: Path) -> None:
    repository, platform, fresh, evidence = _inputs(tmp_path)
    result = build_data_pilot_revalidation(
        frozen_report_path=repository / "phase02.json", fresh_report=fresh,
        repair_evidence=evidence, repository_root=repository, platform_root=platform,
    )
    assert result["declared_verdict"] == "pass"
    assert result["fresh_offline_audit"]["unchanged_from_frozen"] is True
    assert result["fresh_offline_audit"]["data_fields_sha256"] == result["frozen_report"]["data_fields_sha256"]
    assert {row["path"] for row in result["repository_members"]} == {
        "audit.py", "src/baseball_app/data_pilot_revalidation.py",
        "tests/audits/test_data_pilot_revalidation.py", "historical.json", "event.json",
        "mapping.json", "event_test.py",
        "cli_successor.json", "src/baseball_app/cli.py", "cli_test.py",
        "lifecycle.json", "lifecycle_test.py", "phase02.json",
    }
    assert {row["kind"] for row in result["source_repair_evidence"]} == {
        "milb_historical_class", "mlb_event_charge", "mlb_event_charge_replay",
        "training_audit_cli",
        "milb_lifecycle",
    }


def test_revalidation_rejects_changed_pilot_fact(tmp_path: Path) -> None:
    repository, platform, fresh, evidence = _inputs(tmp_path)
    fresh["summary"] = {"games": 94}
    with pytest.raises(DataPilotRevalidationError, match="summary"):
        build_data_pilot_revalidation(
            frozen_report_path=repository / "phase02.json", fresh_report=fresh,
            repair_evidence=evidence, repository_root=repository, platform_root=platform,
        )


@pytest.mark.parametrize("attack", ["code", "repair", "missing-kind"])
def test_revalidation_rejects_unverified_current_evidence(tmp_path: Path, attack: str) -> None:
    repository, platform, fresh, evidence = _inputs(tmp_path)
    if attack == "code":
        fresh["audit_contracts"][0]["sha256"] = "f" * 64
    elif attack == "repair":
        evidence[0]["sha256"] = "f" * 64
    else:
        evidence.pop()
    with pytest.raises(DataPilotRevalidationError):
        build_data_pilot_revalidation(
            frozen_report_path=repository / "phase02.json", fresh_report=fresh,
            repair_evidence=evidence, repository_root=repository, platform_root=platform,
        )


def test_training_audit_cli_addition_preserves_identity_mlb_and_milb_dispatch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: dict[str, dict] = {}

    def capture(name: str):
        def run(**kwargs):
            calls[name] = kwargs
            return {"snapshot_id": name}
        return run

    monkeypatch.setattr(cli, "run_identity_ingest", capture("identity"))
    monkeypatch.setattr(cli, "run_mlb_ingest", capture("mlb"))
    monkeypatch.setattr(cli, "run_milb_ingest", capture("milb"))
    monkeypatch.setattr(cli, "load_level_specs", lambda _path: ("historical",))
    monkeypatch.setattr(
        cli, "audit_training_readiness",
        lambda platform_root, input_index: {
            "verdict": "pass", "platform_root": str(platform_root),
            "input_index": str(input_index),
        },
    )
    root = str(tmp_path)
    assert cli.main(["ingest", "identities", "--season", "2019", "--history-from", "2010",
                     "--root", root, "--identity-config", "history.json", "--offline"]) == 0
    assert cli.main(["ingest", "mlb", "--seasons", "2019,2025", "--cutoff", "2025-08-31",
                     "--start-date", "2025-08-01", "--end-date", "2025-08-31",
                     "--team-ids", "111,112", "--game-pks", "1,2", "--root", root,
                     "--offline"]) == 0
    assert cli.main(["ingest", "milb", "--seasons", "2010,2019", "--cutoff", "2019-07-02",
                     "--start-date", "2019-07-01", "--end-date", "2019-07-02",
                     "--sport-ids", "11,12,13,14,15,16", "--team-ids", "501,502",
                     "--game-pks", "3,4", "--historical-level-config", "history.json",
                     "--affiliations", "affiliations.json", "--organizations", "organizations.json",
                     "--no-rosters", "--root", root, "--offline"]) == 0
    assert cli.main(["audit", "training-readiness", "--root", root,
                     "--input-index", "training/input-index.json"]) == 0
    assert calls["identity"]["history_from"] == 2010
    assert calls["identity"]["identity_config"] == Path("history.json")
    assert calls["mlb"]["seasons"] == (2019, 2025)
    assert calls["mlb"]["team_ids"] == (111, 112)
    assert calls["mlb"]["game_pks"] == (1, 2)
    assert calls["milb"]["seasons"] == (2010, 2019)
    assert calls["milb"]["sport_ids"] == (11, 12, 13, 14, 15, 16)
    assert calls["milb"]["level_config_path"] == Path("history.json")
    assert calls["milb"]["level_specs"] == ("historical",)
    assert calls["milb"]["include_rosters"] is False
    assert calls["milb"]["offline"] is True
    output = capsys.readouterr().out
    assert output.count("snapshot_id") == 3
    assert '"verdict": "pass"' in output


def test_successor_chain_allows_only_latest_tip_to_match_current_code(tmp_path: Path) -> None:
    parser = tmp_path / "src/mlb_engine/statsapi_games.py"
    parser.parent.mkdir(parents=True); parser.write_text("# september parser\n")
    march = tmp_path / "march.json"; march.write_text("{}")
    may_test = tmp_path / "may_test.py"; may_test.write_text("# may\n")
    august_test = tmp_path / "august_test.py"; august_test.write_text("# august\n")
    may = tmp_path / "may.json"
    may.write_text(json.dumps({
        "task_id": "T18", "previous_repair": {"path": "march.json", "sha256": _sha(march)},
        "code_successor": {"path": "src/mlb_engine/statsapi_games.py",
                           "previous_sha256": "1" * 64, "current_sha256": "2" * 64},
        "tests": {"path": "may_test.py", "sha256": _sha(may_test)},
    }))
    august = tmp_path / "august.json"
    august.write_text(json.dumps({
        "task_id": "T18", "previous_repair": {"path": "may.json", "sha256": _sha(may)},
        "code_successor": {"path": "src/mlb_engine/statsapi_games.py",
                           "previous_sha256": "2" * 64, "current_sha256": "3" * 64},
        "tests": {"path": "august_test.py", "sha256": _sha(august_test)},
    }))
    september_test = tmp_path / "september_test.py"; september_test.write_text("# september\n")
    september = tmp_path / "september.json"
    september.write_text(json.dumps({
        "task_id": "T18", "previous_repair": {"path": "august.json", "sha256": _sha(august)},
        "code_successor": {"path": "src/mlb_engine/statsapi_games.py",
                           "previous_sha256": "3" * 64, "current_sha256": _sha(parser)},
        "tests": {"path": "september_test.py", "sha256": _sha(september_test)},
    }))
    repairs = [
        {"kind": "mlb_event_charge", "path": "march.json", "sha256": _sha(march)},
        {"kind": "mlb_may_events", "path": "may.json", "sha256": _sha(may)},
        {"kind": "mlb_august_events", "path": "august.json", "sha256": _sha(august)},
        {"kind": "mlb_september_events", "path": "september.json", "sha256": _sha(september)},
    ]
    base = {"implementation": {"files": [{"path": "src/mlb_engine/statsapi_games.py",
                                             "t18_repair_sha256": "1" * 64}]}}
    chain = revalidation._successor_documents(repairs, repository_root=tmp_path, base_event=base)
    assert [kind for kind, _doc in chain] == [
        "mlb_may_events", "mlb_august_events", "mlb_september_events"
    ]
    assert chain[0][1]["code_successor"]["current_sha256"] != _sha(parser)


def test_successor_chain_rejects_skipped_predecessor(tmp_path: Path) -> None:
    parser = tmp_path / "src/mlb_engine/statsapi_games.py"
    parser.parent.mkdir(parents=True); parser.write_text("# parser\n")
    march = tmp_path / "march.json"; march.write_text("{}")
    test = tmp_path / "test.py"; test.write_text("# test\n")
    august = tmp_path / "august.json"
    august.write_text(json.dumps({
        "task_id": "T18", "previous_repair": {"path": "march.json", "sha256": _sha(march)},
        "code_successor": {"path": "src/mlb_engine/statsapi_games.py",
                           "previous_sha256": "2" * 64, "current_sha256": _sha(parser)},
        "tests": {"path": "test.py", "sha256": _sha(test)},
    }))
    repairs = [
        {"kind": "mlb_event_charge", "path": "march.json", "sha256": _sha(march)},
        {"kind": "mlb_august_events", "path": "august.json", "sha256": _sha(august)},
    ]
    base = {"implementation": {"files": [{"path": "src/mlb_engine/statsapi_games.py",
                                             "t18_repair_sha256": "1" * 64}]}}
    with pytest.raises(DataPilotRevalidationError, match="predecessor chain"):
        revalidation._successor_documents(repairs, repository_root=tmp_path, base_event=base)
