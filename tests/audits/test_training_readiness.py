from __future__ import annotations

import gzip
import hashlib
import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from baseball_app.training_readiness_audit import (
    InputReference,
    TrainingReadinessAuditError,
    _Context,
    _compare_replayed_tables,
    _replay_milb,
    _verify_milb_pending_resolutions,
    _verify_annual_sources,
    _verify_identity,
    _verify_raw_lineage,
    _verify_cohort_contract_bindings,
    _verify_snapshot,
    _verify_spec_states,
    audit_training_readiness,
)
from baseball_core.storage import ImmutableRawStore
from baseball_core.identity import Affiliation, AffiliationRegistry, stable_internal_id
from baseball_core.contracts import TABLE_CONTRACTS
from baseball_core.milb_replay_compatibility import (
    CURRENT_GAME_SCHEMA,
    PINNED_LEGACY_MANIFEST_SHA256S,
    milb_normalizer_sha256,
    replay_compatibility_sha256,
)
from milb_engine.ingest import _coverage as milb_coverage, _deduplicate as milb_deduplicate
from milb_engine.statsapi_milb import (
    LevelSpec, discover_teams, schedule_games as milb_schedule_games,
)
from baseball_forecast.datasets import DatasetContractManifest
from baseball_forecast.evaluation import (
    CohortReadinessManifest, Preregistration, ReadinessEvidence, preregistration_sha256,
)
from baseball_forecast.readiness import SpecReadiness, TrainingReadinessManifest
from mlb_engine.game_ingest import TABLE_NAMES
from mlb_engine.game_ingest import _schedule_rank
from mlb_engine.statsapi_games import GameFetch, normalize_game


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _schedule_game(game_pk: int = 101) -> dict:
    return {
        "gamePk": game_pk,
        "season": "2025",
        "gameType": "R",
        "officialDate": "2025-03-15",
        "gameDate": "2025-03-15T18:00:00Z",
        "status": {"abstractGameState": "Final", "detailedState": "Final", "statusCode": "F"},
        "teams": {
            "home": {"team": {"id": 1}},
            "away": {"team": {"id": 2}},
        },
    }


def _snapshot(
    root: Path, *, games: list[dict] | None = None, canonical_ids: list[int] | None = None,
    month: int = 3,
) -> tuple[str, str]:
    # Synthetic source bytes exercise audit mechanics only.  This helper never writes an
    # accepted report, readiness artifact, or evidence-gate manifest.
    games = [_schedule_game()] if games is None else games
    canonical_ids = [int(game["gamePk"]) for game in games] if canonical_ids is None else canonical_ids
    start = f"2025-{month:02d}-01"
    end = f"2025-{month:02d}-{__import__('calendar').monthrange(2025, month)[1]:02d}"
    for game in games:
        game["officialDate"] = start
        game["gameDate"] = f"{start}T18:00:00Z"
    raw = (json.dumps({"totalGames": len(games), "dates": [] if not games else [{"date": start,
                 "totalGames": len(games), "games": games}]}) + "\n").encode()
    store = ImmutableRawStore(root)
    artifact = store.put(
        source_id="mlb_statsapi", payload=raw,
        retrieved_at=__import__("datetime").datetime(2026, 1, 2, tzinfo=__import__("datetime").timezone.utc),
        source_revision="synthetic-test", request_url=("https://statsapi.mlb.com/api/v1/schedule?"
            f"sportId=1&startDate={start}&endDate={end}&gameType=R%2CF%2CD%2CL%2CW"),
        content_type="application/json",
    )
    snapshot_id = f"synthetic-{month}"
    directory = root / "mlb/snapshots" / snapshot_id
    directory.mkdir(parents=True)
    lineage = {
        **asdict(artifact), "kind": "schedule",
        "request_scope": {"season": 2025, "start_date": start, "end_date": end, "team_id": None},
    }
    records = {name: [] for name in TABLE_NAMES}
    additional_lineages = []
    grouped = {int(game["gamePk"]): [row for row in games if row["gamePk"] == game["gamePk"]]
               for game in games}
    for game_pk, variants in grouped.items():
        game = max(variants, key=_schedule_rank)
        line = {"plateAppearances": 1, "atBats": 1, "runs": 0, "hits": 1, "doubles": 0,
                "triples": 0, "homeRuns": 0, "rbi": 0, "baseOnBalls": 0,
                "strikeOuts": 0, "stolenBases": 0, "caughtStealing": 0,
                "sacFlies": 0, "sacBunts": 0, "totalBases": 1}
        zero = {**line, "plateAppearances": 0, "atBats": 0, "hits": 0, "totalBases": 0}
        live_doc = {"gameData": {"game": {"pk": game_pk, "type": "R"},
            "datetime": {"firstPitchTime": f"{start}T18:00:00Z", "endTime": f"{start}T21:00:00Z"},
            "status": {"detailedState": "Final", "abstractGameState": "Final"}},
            "liveData": {"plays": {"allPlays": [{"about": {"atBatIndex": 0, "inning": 1,
                "halfInning": "top", "endTime": f"{start}T18:01:00Z", "isComplete": True},
                "count": {"outs": 0}, "matchup": {"batter": {"id": 101}, "pitcher": {"id": 201},
                "batSide": {"code": "R"}, "pitchHand": {"code": "R"}},
                "result": {"eventType": "single"}}]}}}
        box_doc = {"teams": {"away": {"teamStats": {"batting": line},
            "players": {"ID101": {"person": {"id": 101}, "stats": {"batting": line}}}},
            "home": {"teamStats": {"batting": zero}, "players": {
                "ID201": {"person": {"id": 201}, "stats": {"pitching": {"inningsPitched": "0.0",
                    "battersFaced": 1, "hits": 1, "runs": 0, "earnedRuns": 0,
                    "baseOnBalls": 0, "strikeOuts": 0, "homeRuns": 0}}},
                "ID301": {"person": {"id": 301}, "stats": {"batting": zero}}}}}}
        raw_rows = []
        for kind, document, url in (
            ("live", live_doc, f"https://statsapi.mlb.com/api/v1.1/game/{game_pk}/feed/live"),
            ("boxscore", box_doc, f"https://statsapi.mlb.com/api/v1/game/{game_pk}/boxscore"),
        ):
            stored = store.put(source_id="mlb_statsapi", payload=json.dumps(document).encode(),
                retrieved_at=__import__("datetime").datetime(2026, 1, 2, tzinfo=__import__("datetime").timezone.utc),
                source_revision="synthetic-test", request_url=url, content_type="application/json")
            raw_rows.append({**asdict(stored), "kind": kind, "request_scope": {"game_pk": game_pk}})
        normalized = normalize_game(game, GameFetch(game_pk=game_pk,
            schedule_artifacts=tuple(lineage for _ in variants),
            live_artifact=raw_rows[0], boxscore_artifact=raw_rows[1], live=live_doc, boxscore=box_doc))
        if game_pk in canonical_ids:
            for name in TABLE_NAMES:
                records[name].extend(normalized[name])
        # All raw inputs stay in the source manifest even in omission-attack fixtures.
        additional_lineages.extend(raw_rows)
    artifacts = []
    for name in TABLE_NAMES:
        keys = TABLE_CONTRACTS[name].unique
        records[name] = sorted(records[name], key=lambda row: tuple(row[key] for key in keys))
        path = directory / f"{name}.parquet"
        pq.write_table(pa.Table.from_pylist(records[name]) if records[name]
                       else pa.table({"_empty": pa.array([], type=pa.bool_())}), path)
        artifacts.append({"table": name, "path": str(path.relative_to(root)),
                          "row_count": len(records[name]), "sha256": _sha(path)})
    manifest = {
        "schema_version": "1.0.0", "snapshot_id": snapshot_id, "provenance": "real",
        "schedule_windows": [{"season": 2025, "start_date": start, "end_date": end, "team_id": None}],
        "scheduled_game_count": len(games), "normalized_game_count": len(canonical_ids),
        "incomplete_game_count": 0, "mismatch_count": 0,
        "request_scope": {"seasons": [2025], "cutoff": "2025-12-31", "team_ids": [None],
                          "start_date": start, "end_date": end, "game_pks": None},
        "source_lineages": [lineage, *additional_lineages],
        "artifacts": artifacts,
    }
    manifest_path = directory / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, sort_keys=True))
    return snapshot_id, _sha(manifest_path)


def _context(root: Path) -> _Context:
    repository = root / "repository"
    repository.mkdir(exist_ok=True)
    return _Context(root, repository)


def test_synthetic_raw_fixture_proves_a_canonical_month_without_publishing(tmp_path: Path) -> None:
    snapshot_id, digest = _snapshot(tmp_path)
    result = _verify_snapshot(_context(tmp_path), lane="mlb", season=2025, month=3,
                              snapshot_id=snapshot_id, expected_sha256=digest)
    assert result["normalized_game_count"] == 1
    assert result["_audit_raw_team_ids"] == ["1", "2"]


def test_absent_transitive_raw_payload_rejects(tmp_path: Path) -> None:
    snapshot_id, digest = _snapshot(tmp_path)
    manifest = json.loads((tmp_path / f"mlb/snapshots/{snapshot_id}/manifest.json").read_text())
    (tmp_path / manifest["source_lineages"][0]["payload_path"]).unlink()
    with pytest.raises(FileNotFoundError, match="raw payload is absent"):
        _verify_snapshot(_context(tmp_path), lane="mlb", season=2025, month=3,
                         snapshot_id=snapshot_id, expected_sha256=digest)


def test_wrong_raw_request_scope_rejects(tmp_path: Path) -> None:
    snapshot_id, _ = _snapshot(tmp_path)
    path = tmp_path / f"mlb/snapshots/{snapshot_id}/manifest.json"
    manifest = json.loads(path.read_text())
    manifest["source_lineages"][0]["request_scope"]["start_date"] = "2025-03-02"
    path.write_text(json.dumps(manifest, sort_keys=True))
    with pytest.raises(TrainingReadinessAuditError, match="request scope"):
        _verify_snapshot(_context(tmp_path), lane="mlb", season=2025, month=3,
                         snapshot_id=snapshot_id, expected_sha256=_sha(path))


def test_raw_lineage_cannot_omit_sidecar_timestamp_or_source_metadata(tmp_path: Path) -> None:
    snapshot_id, _ = _snapshot(tmp_path)
    path = tmp_path / f"mlb/snapshots/{snapshot_id}/manifest.json"
    manifest = json.loads(path.read_text())
    manifest["source_lineages"][0].pop("retrieved_at")
    path.write_text(json.dumps(manifest, sort_keys=True))
    with pytest.raises(TrainingReadinessAuditError, match="retrieved_at differs"):
        _verify_snapshot(_context(tmp_path), lane="mlb", season=2025, month=3,
                         snapshot_id=snapshot_id, expected_sha256=_sha(path))


def test_omitted_terminal_game_rejects(tmp_path: Path) -> None:
    snapshot_id, digest = _snapshot(tmp_path, canonical_ids=[])
    with pytest.raises(TrainingReadinessAuditError, match="omitted"):
        _verify_snapshot(_context(tmp_path), lane="mlb", season=2025, month=3,
                         snapshot_id=snapshot_id, expected_sha256=digest)


def test_early_manifest_cutoff_cannot_remove_final_game_from_denominator(tmp_path: Path) -> None:
    snapshot_id, _ = _snapshot(tmp_path, canonical_ids=[])
    path = tmp_path / f"mlb/snapshots/{snapshot_id}/manifest.json"
    manifest = json.loads(path.read_text())
    manifest["request_scope"]["cutoff"] = "2025-02-28"
    manifest["scheduled_game_count"] = 0
    path.write_text(json.dumps(manifest, sort_keys=True))
    with pytest.raises(TrainingReadinessAuditError, match="season-end outcome cutoff"):
        _verify_snapshot(_context(tmp_path), lane="mlb", season=2025, month=3,
                         snapshot_id=snapshot_id, expected_sha256=_sha(path))


def test_postponement_and_resumption_variants_resolve_to_one_game(tmp_path: Path) -> None:
    postponed = _schedule_game()
    postponed["status"] = {"abstractGameState": "Preview", "detailedState": "Postponed", "statusCode": "P"}
    resumed = _schedule_game()
    resumed["gameDate"] = "2025-03-20T00:00:00Z"
    snapshot_id, _ = _snapshot(tmp_path, games=[postponed, resumed], canonical_ids=[101])
    path = tmp_path / f"mlb/snapshots/{snapshot_id}/manifest.json"
    manifest = json.loads(path.read_text())
    manifest["scheduled_game_count"] = 1
    path.write_text(json.dumps(manifest, sort_keys=True))
    result = _verify_snapshot(_context(tmp_path), lane="mlb", season=2025, month=3,
                              snapshot_id=snapshot_id, expected_sha256=_sha(path))
    assert result["normalized_game_count"] == 1


def test_altered_raw_and_changed_canonical_both_reject(tmp_path: Path) -> None:
    raw_root = tmp_path / "raw-case"
    snapshot_id, digest = _snapshot(raw_root)
    manifest = json.loads((raw_root / f"mlb/snapshots/{snapshot_id}/manifest.json").read_text())
    payload_path = raw_root / manifest["source_lineages"][0]["payload_path"]
    payload_path.write_bytes(gzip.compress(b"altered", mtime=0))
    with pytest.raises(TrainingReadinessAuditError, match="immutable-store"):
        _verify_snapshot(_context(raw_root), lane="mlb", season=2025, month=3,
                         snapshot_id=snapshot_id, expected_sha256=digest)

    canonical_root = tmp_path / "canonical-case"
    snapshot_id, digest = _snapshot(canonical_root)
    game_path = canonical_root / f"mlb/snapshots/{snapshot_id}/game.parquet"
    pq.write_table(pa.Table.from_pylist([{"source_game_id": "999", "game_type": "R", "raw_artifacts": []}]), game_path)
    with pytest.raises(TrainingReadinessAuditError, match="altered platform artifact"):
        _verify_snapshot(_context(canonical_root), lane="mlb", season=2025, month=3,
                         snapshot_id=snapshot_id, expected_sha256=digest)


def test_rehashed_forged_primitive_counts_reject_against_raw_replay(tmp_path: Path) -> None:
    snapshot_id, _ = _snapshot(tmp_path)
    manifest_path = tmp_path / f"mlb/snapshots/{snapshot_id}/manifest.json"
    manifest = json.loads(manifest_path.read_text())
    artifact = next(row for row in manifest["artifacts"] if row.get("table") == "player_game_batting")
    path = tmp_path / artifact["path"]
    rows = pq.read_table(path).to_pylist()
    rows[0]["plate_appearances"] = rows[0]["hits"] = 999999
    pq.write_table(pa.Table.from_pylist(rows), path)
    artifact["sha256"] = _sha(path)
    manifest_path.write_text(json.dumps(manifest, sort_keys=True))
    with pytest.raises(TrainingReadinessAuditError, match="raw-source normalization replay"):
        _verify_snapshot(_context(tmp_path), lane="mlb", season=2025, month=3,
                         snapshot_id=snapshot_id, expected_sha256=_sha(manifest_path))


def test_canonical_schema_cannot_drop_replayed_pitcher_charge_fields(tmp_path: Path) -> None:
    path = tmp_path / "plate_appearance.parquet"
    ordinary = {"game_id": "g", "plate_appearance_id": "1", "pitcher_person_id": "new"}
    pq.write_table(pa.Table.from_pylist([ordinary]), path)
    manifest = {"artifacts": [{"table": "plate_appearance", "path": path.name,
                                "row_count": 1, "sha256": _sha(path)}]}
    replayed = {"plate_appearance": [{**ordinary, "charged_pitcher_person_id": "departed",
                                       "pitcher_charge_rule": "official_baseball_rules_2025_9.16(h)(1)"}]}
    with pytest.raises(TrainingReadinessAuditError, match="raw-source normalization replay"):
        _compare_replayed_tables(_context(tmp_path), manifest, replayed, ("plate_appearance",))


def test_current_milb_game_schema_replay_remains_semantically_strict(tmp_path: Path) -> None:
    directory = tmp_path / "milb/snapshots/current"
    directory.mkdir(parents=True)
    values = {
        name: (2025 if kind == "int64" else False if kind == "bool" else "value")
        for name, kind, _nullable in CURRENT_GAME_SCHEMA
    }
    values.update(
        completion_status="terminal_final",
        performance_status="completed_on_field",
        official_result_basis="on_field",
        official_result_reason=None,
        is_complete=True,
        is_partial=False,
        is_no_play=False,
    )
    path = directory / "game.parquet"
    pq.write_table(pa.Table.from_pylist([values]), path)
    manifest = {
        "artifacts": [{
            "table": "game",
            "path": str(path.relative_to(tmp_path)),
            "row_count": 1,
            "sha256": _sha(path),
        }]
    }
    replayed = {"game": [{**values, "source_status": "semantically changed"}]}
    with pytest.raises(TrainingReadinessAuditError, match="normalization replay"):
        _compare_replayed_tables(
            _context(tmp_path), manifest, replayed, ("game",), milb_game_replay=True
        )


def test_self_declared_exclusion_cannot_hide_omitted_schedule_game(tmp_path: Path) -> None:
    snapshot_id, _ = _snapshot(tmp_path, canonical_ids=[])
    manifest_path = tmp_path / f"mlb/snapshots/{snapshot_id}/manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["excluded_game_ids"] = ["101"]
    manifest_path.write_text(json.dumps(manifest, sort_keys=True))
    with pytest.raises(TrainingReadinessAuditError, match="declared exclusions"):
        _verify_snapshot(_context(tmp_path), lane="mlb", season=2025, month=3,
                         snapshot_id=snapshot_id, expected_sha256=_sha(manifest_path))


def test_team_filtered_schedule_cannot_claim_universal_scope(tmp_path: Path) -> None:
    snapshot_id, _ = _snapshot(tmp_path)
    manifest_path = tmp_path / f"mlb/snapshots/{snapshot_id}/manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["source_lineages"][0]["request_scope"]["team_id"] = 1
    manifest_path.write_text(json.dumps(manifest, sort_keys=True))
    with pytest.raises(TrainingReadinessAuditError, match="team-filtered"):
        _verify_snapshot(_context(tmp_path), lane="mlb", season=2025, month=3,
                         snapshot_id=snapshot_id, expected_sha256=_sha(manifest_path))


def test_actual_scope_bound_empty_month_is_proved_by_decoded_raw(tmp_path: Path) -> None:
    snapshot_id, digest = _snapshot(tmp_path, games=[], canonical_ids=[], month=1)
    result = _verify_snapshot(_context(tmp_path), lane="mlb", season=2025, month=1,
                              snapshot_id=snapshot_id, expected_sha256=digest)
    assert result["scheduled_game_count"] == result["normalized_game_count"] == 0


def test_structural_cancellation_requires_dated_no_play_proof(tmp_path: Path) -> None:
    store = ImmutableRawStore(tmp_path)
    raw_rows = []
    levels = ((11, "AAA"), (12, "AA"), (13, "High-A"), (14, "Single-A"),
              (15, "ShortSeasonA"), (16, "Rookie"))
    level_specs = tuple(LevelSpec(sport, level) for sport, level in levels)
    affiliations = []
    organizations = {stable_internal_id("org", "mlb_statsapi", org) for org in range(1, 31)}
    source_by_sport = {}
    for sport_id, level in levels:
        teams = []
        for org in range(1, 31):
            external_team = sport_id * 1000 + org
            teams.append({"id": external_team, "name": f"Team {external_team}",
                          "sport": {"id": sport_id}, "parentOrgId": org})
            affiliations.append(Affiliation(
                team_id=stable_internal_id("team", "mlb_statsapi", external_team),
                organization_id=stable_internal_id("org", "mlb_statsapi", org),
                level_id=level, league_id=f"league-{sport_id}", valid_from="2020-01-01",
                valid_through="2020-12-31", source_id="synthetic-test",
                source_revision="structural-proof",
            ))
        payload = (json.dumps({"totalItems": len(teams), "teams": teams}) + "\n").encode()
        raw = store.put(source_id="mlb_statsapi", payload=payload,
            retrieved_at=__import__("datetime").datetime(2026, 1, 2, tzinfo=__import__("datetime").timezone.utc),
            source_revision="synthetic-test",
            request_url=f"https://statsapi.mlb.com/api/v1/teams?sportId={sport_id}&season=2020",
            content_type="application/json")
        lineage = {**asdict(raw), "kind": "teams",
                   "request_scope": {"kind": "teams", "season": 2020, "sport_id": sport_id}}
        raw_rows.append(lineage)
        source_by_sport[sport_id] = payload
    registry = AffiliationRegistry(affiliations)
    canonical_teams = []
    for sport_id, _level in levels:
        discovered, quarantine = discover_teams(
            source_by_sport[sport_id], season=2020, sport_id=sport_id,
            observed_on=__import__("datetime").date(2020, 12, 31),
            affiliation_registry=registry, known_organization_ids=organizations,
            level_specs=level_specs,
        )
        assert not quarantine
        canonical_teams.extend(discovered)
    canonical_teams = milb_deduplicate(canonical_teams, ("team_id", "season"), "team")
    snapshot_id = "milb-2020-cancelled"
    directory = tmp_path / "milb/snapshots" / snapshot_id
    directory.mkdir(parents=True)
    artifacts = []
    for table in ("team", "game", "team_game", "player_game_batting", "player_game_pitching",
                  "player_season_batting", "player_season_pitching", "population"):
        table_path = directory / f"{table}.parquet"
        rows = canonical_teams if table == "team" else []
        arrow = pa.Table.from_pylist(rows) if rows else pa.table({"_empty": pa.array([], type=pa.bool_())})
        pq.write_table(arrow, table_path)
        artifacts.append({"table": table, "path": str(table_path.relative_to(tmp_path)),
                          "row_count": len(rows), "sha256": _sha(table_path)})
    requested_levels = {level for _sport, level in levels if level != "Rookie"} | {"Complex", "DSL"}
    coverage = milb_coverage(
        seasons=(2020,), teams=canonical_teams, games=[], team_games=[], roster_responses=set(),
        scheduled_games=[], requested_levels=requested_levels, quarantine=[], include_rosters=False,
        start_date=None, end_date=None, cutoff=__import__("datetime").date(2020, 12, 31),
    )
    coverage_path = directory / "coverage.json"
    coverage_path.write_text(json.dumps(coverage, sort_keys=True))
    artifacts.append({"path": str(coverage_path.relative_to(tmp_path)), "row_count": len(coverage),
                      "sha256": _sha(coverage_path)})
    manifest = {
        "snapshot_id": snapshot_id, "provenance": "real", "source_lineages": raw_rows,
        "request_scope": {"sport_ids": [11, 12, 13, 14, 15, 16], "team_ids": None,
                          "game_pks": None, "include_rosters": False, "cutoff": "2020-12-31",
                          "start_date": None, "end_date": None},
        "artifacts": artifacts, "no_play_periods": [{"season": 2020, "state": "structurally_unavailable",
        "reason": "cancelled_affiliated_season", "evidence_date": "2020-06-30",
        "evidence_url": "https://www.milb.com/news/2020-season-shelved"}],
    }
    path = directory / "manifest.json"
    path.write_text(json.dumps(manifest))
    identity = {"milb_sports": {11, 12, 13, 14, 15, 16}, "registry": registry,
                "organization_ids": organizations, "organization_count": 30,
                "affiliations": [row.model_dump(mode="json") for row in affiliations],
                "level_specs": level_specs}
    assert _verify_snapshot(_context(tmp_path), lane="milb", season=2020, month=None,
                            snapshot_id=snapshot_id, expected_sha256=_sha(path),
                            identity=identity)["no_play_periods"]


def test_missing_month_rejects_before_any_latest_discovery(tmp_path: Path) -> None:
    annual = tmp_path / "annual.json"
    annual.write_text(json.dumps({"lane": "mlb", "season": 2025, "state": "observed",
        "provenance": "real", "gaps": [],
        "observed_months": list(range(1, 12)), "monthly_snapshot_ids": [f"s{x}" for x in range(11)],
        "monthly_manifest_sha256s": [f"{x:064x}" for x in range(11)]}))
    with pytest.raises(TrainingReadinessAuditError, match="missing a calendar month"):
        _verify_annual_sources(_context(tmp_path), (annual,))


def test_same_pending_game_in_two_months_resolves_as_two_bound_observations() -> None:
    reference = [{"metadata_path": "raw/schedule.json", "payload_sha256": "a" * 64}]
    pending = {
        (4, 101): {"month": 4, "game_pk": 101, "reason": "successor_pending",
                   "expected_successor_at": "2025-05-01", "source_refs": reference},
        (5, 101): {"month": 5, "game_pk": 101, "reason": "successor_pending",
                   "expected_successor_at": "2025-06-01", "source_refs": reference},
    }
    resolutions = [
        {**row, "resolution": {"state": "annual_final", "game_id": "game:mlb_statsapi:101"}}
        for row in pending.values()
    ]
    _verify_milb_pending_resolutions(
        pending, resolutions, full_game_ids={"game:mlb_statsapi:101"},
        full_raw_metadata={"raw/schedule.json"},
    )
    resolutions[1] = {**resolutions[1], "reason": "rewritten"}
    with pytest.raises(TrainingReadinessAuditError, match="rewrites"):
        _verify_milb_pending_resolutions(
            pending, resolutions, full_game_ids={"game:mlb_statsapi:101"},
            full_raw_metadata={"raw/schedule.json"},
        )


def test_self_declared_level_denominator_without_identity_raw_rejects(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("baseball_app.training_readiness_audit._verify_snapshot", lambda *args, **kwargs: {})
    affiliations = [{"organization_id": f"org-{i}", "team_id": f"aaa-{i}", "level_id": "AAA",
                     "valid_from": "2025-01-01", "valid_through": "2025-12-31"} for i in range(30)]
    affiliations += [{"organization_id": f"org-{i}", "team_id": f"aa-{i}", "level_id": "AA",
                      "valid_from": "2025-01-01", "valid_through": "2025-12-31"} for i in range(30)]
    ap = tmp_path / "identity/affiliations.json"
    ap.parent.mkdir()
    ap.write_text(json.dumps(affiliations))
    ip = tmp_path / "identity/manifest.json"
    ip.write_text(json.dumps({"artifacts": [{"path": "identity/affiliations.json", "sha256": _sha(ap)}]}))
    team_path = tmp_path / "annual/team.parquet"
    team_path.parent.mkdir()
    pq.write_table(pa.Table.from_pylist([{"team_id": f"aaa-{i}", "canonical_level": "AAA"}
                                         for i in range(30)]), team_path)
    annual = tmp_path / "annual.json"
    annual.write_text(json.dumps({"lane": "milb", "season": 2025, "state": "observed",
        "provenance": "real", "gaps": [],
        "organization_count": 30, "observed_levels": ["AAA"], "observed_months": list(range(1, 13)),
        "monthly_snapshot_ids": [f"s{x}" for x in range(12)],
        "monthly_manifest_sha256s": [f"{x:064x}" for x in range(12)],
        "identity_manifests": [{"manifest_path": "identity/manifest.json", "sha256": _sha(ip)}],
        "artifacts": [{"table": "team", "path": "annual/team.parquet", "row_count": 30,
                       "sha256": _sha(team_path)}]}))
    with pytest.raises(TrainingReadinessAuditError, match="identity"):
        _verify_annual_sources(_context(tmp_path), (annual,))


def test_changed_code_fails_its_pinned_reference(tmp_path: Path) -> None:
    repository = tmp_path / "repository"
    repository.mkdir()
    code = repository / "audit.py"
    code.write_text("before\n")
    ref = InputReference(scope="repository", path="audit.py", sha256=_sha(code))
    code.write_text("after\n")
    with pytest.raises(TrainingReadinessAuditError, match="altered repository artifact"):
        _Context(tmp_path, repository).indexed(ref)


def test_fabricated_cohort_count_rejects_even_with_valid_sha_shapes() -> None:
    digest = "a" * 64
    cohort = CohortReadinessManifest(schema_version="1.0.0", preregistration_sha256=digest,
        observed_row_counts={"s": 999}, training_rows_sha256={"s": digest},
        evaluation_rows_sha256={"s": digest}, training_follow_up_sha256={"s": digest},
        source_snapshot_sha256={"s": digest})
    ready = {"s": SimpleNamespace(observed_row_count=1)}
    contract = SimpleNamespace(train_rows_sha256=digest, evaluation_rows_sha256=digest,
                               training_follow_up_sha256=digest)
    with pytest.raises(TrainingReadinessAuditError, match="fabricated count"):
        _verify_cohort_contract_bindings(ready, cohort, {("s", "s-final"): contract})


def test_one_ready_spec_cannot_hide_incomplete_mandatory_annual_baselines() -> None:
    repository = Path(__file__).resolve().parents[2]
    prereg = Preregistration.model_validate_json(
        (repository / "config/evaluation/forecast_preregistration.v1.json").read_text()
    )
    rows = []
    first_annual = True
    for spec in prereg.specs:
        owners = {row.owner_task for row in spec.prerequisites}
        if owners != {"T18"}:
            state, count, gaps = "deferred_other_task", 0, ("owned by another task",)
        elif spec.target_family.value in {"count", "rate"}:
            state, count, gaps = (("incomplete", 0, ("missing annual support",)) if first_annual
                                  else ("ready", 1000, ()))
            first_annual = False
        else:
            state, count, gaps = "unsupported", 0, ("no eligible mature rows",)
        rows.append(SimpleNamespace(spec_id=spec.spec_id, state=state,
                                    observed_row_count=count, gaps=gaps))
    with pytest.raises(TrainingReadinessAuditError, match="mandatory annual baseline"):
        _verify_spec_states(prereg, tuple(rows))


def test_public_complete_audit_fixture_exercises_pass_orchestration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # This is a public, deterministic orchestration fixture. Raw replay is exercised
    # independently above and by the local actual-source probes below; this fixture is
    # never written to the repository or represented as accepted real evidence.
    repository = Path(__file__).resolve().parents[2]
    prereg_path = repository / "config/evaluation/forecast_preregistration.v1.json"
    t17_path = repository / "docs/evidence/t17_forecast_evaluation_handoff.json"
    source_registry = repository / "config/sources.yaml"
    acquisition = repository / "config/sources.t18.v1.yaml"
    historical = repository / "config/identity_mappings.t18.v1.json"
    prereg = Preregistration.model_validate_json(prereg_path.read_text())
    prereg_sha = preregistration_sha256(prereg)
    states = []
    ready_ids = []
    for spec in prereg.specs:
        owners = {row.owner_task for row in spec.prerequisites}
        if owners != {"T18"}:
            state, count, gaps = "deferred_other_task", 0, ("owned by another task",)
        elif spec.target_family.value in {"count", "rate"}:
            state, count, gaps = "ready", 1000, ()
            ready_ids.append(spec.spec_id)
        else:
            state, count, gaps = "unsupported", 0, ("complete history produced no eligible mature rows",)
        states.append(SpecReadiness(spec_id=spec.spec_id, owner_task=",".join(sorted(owners)),
            state=state, observed_row_count=count, requested_windows=("fixture",),
            observed_windows=("fixture",) if state == "ready" else (), gaps=gaps))
    annual = tmp_path / "training/annual/mlb/fixture/manifest.json"
    annual.parent.mkdir(parents=True)
    annual.write_text("{}")
    identity = tmp_path / "identity/fixture.json"
    identity.parent.mkdir()
    identity.write_text("{}")
    feature_refs, label_refs, contract_refs = [], [], []
    train_hashes, eval_hashes, follow_hashes = {}, {}, {}
    for spec_id in ready_ids:
        members = {}
        for name in ("train", "evaluation", "follow", "population", "inputs", "preprocessor"):
            path = tmp_path / f"training/fixture/{spec_id}/{name}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('[{"fixture":true}]')
            members[name] = (str(path.relative_to(tmp_path)), _sha(path))
        manifests = {}
        for kind in ("features", "labels"):
            data = tmp_path / f"training/{kind}/{spec_id}/{kind}.json"
            data.parent.mkdir(parents=True, exist_ok=True)
            data.write_text("[]")
            manifest_path = data.parent / "manifest.json"
            manifest_path.write_text(json.dumps({"data_path": str(data.relative_to(tmp_path)),
                                                  "data_sha256": _sha(data)}))
            manifests[kind] = (str(manifest_path.relative_to(tmp_path)), _sha(manifest_path))
        feature_refs.append({"scope": "platform", "path": manifests["features"][0],
                             "sha256": manifests["features"][1]})
        label_refs.append({"scope": "platform", "path": manifests["labels"][0],
                           "sha256": manifests["labels"][1]})
        contract = DatasetContractManifest(dataset_id=f"fixture-{spec_id}", spec_id=spec_id,
            fold_id=f"{spec_id}-final", preregistration_sha256=prereg_sha,
            feature_manifest_path=manifests["features"][0], feature_manifest_sha256=manifests["features"][1],
            label_manifest_path=manifests["labels"][0], label_manifest_sha256=manifests["labels"][1],
            train_rows_path=members["train"][0], train_rows_sha256=members["train"][1],
            evaluation_rows_path=members["evaluation"][0], evaluation_rows_sha256=members["evaluation"][1],
            training_follow_up_path=members["follow"][0], training_follow_up_sha256=members["follow"][1],
            population_evidence_path=members["population"][0], population_evidence_sha256=members["population"][1],
            cohort_inputs_path=members["inputs"][0], cohort_inputs_sha256=members["inputs"][1],
            preprocessor_path=members["preprocessor"][0], preprocessor_sha256=members["preprocessor"][1],
            source_manifests={str(annual.relative_to(tmp_path)): _sha(annual)},
            identity_manifests={str(identity.relative_to(tmp_path)): _sha(identity)})
        contract_path = tmp_path / f"training/contracts/{spec_id}/manifest.json"
        contract_path.parent.mkdir(parents=True)
        contract_path.write_text(contract.model_dump_json())
        contract_refs.append({"scope": "platform", "path": str(contract_path.relative_to(tmp_path)),
                              "sha256": _sha(contract_path)})
        train_hashes[spec_id] = contract.train_rows_sha256
        eval_hashes[spec_id] = contract.evaluation_rows_sha256
        follow_hashes[spec_id] = contract.training_follow_up_sha256
    cohort = CohortReadinessManifest(schema_version="1.0.0", preregistration_sha256=prereg_sha,
        observed_row_counts={key: 1000 for key in ready_ids}, training_rows_sha256=train_hashes,
        evaluation_rows_sha256=eval_hashes, training_follow_up_sha256=follow_hashes,
        source_snapshot_sha256={key: hashlib.sha256(b"").hexdigest() for key in ready_ids})
    cohort_path = tmp_path / "training/readiness/cohort.json"
    cohort_path.parent.mkdir(parents=True)
    cohort_path.write_text(cohort.model_dump_json())
    evidence = ReadinessEvidence(schema_version="1.0.0", preregistration_sha256=prereg_sha,
        manifest_sha256=_sha(cohort_path), verified=True, ready_spec_ids=tuple(ready_ids),
        observed_row_counts={key: 1000 for key in ready_ids})
    evidence_path = cohort_path.parent / "compatible.json"
    evidence_path.write_text(evidence.model_dump_json())
    rich = TrainingReadinessManifest(preregistration_sha256=prereg_sha,
        frozen_t17_handoff_sha256=_sha(t17_path), source_config_sha256=_sha(acquisition),
        generated_at=datetime(2026, 9, 5, tzinfo=timezone.utc), specs=tuple(states), annual_coverage=(),
        compatible_payload_sha256=_sha(evidence_path))
    rich_path = cohort_path.parent / "rich.json"
    rich_path.write_text(rich.model_dump_json())
    required_code = {
        "src/baseball_forecast/readiness.py", "src/baseball_forecast/datasets.py",
        "src/baseball_forecast/annual_rollup.py", "src/baseball_forecast/pipeline.py",
        "src/baseball_forecast/features.py", "src/baseball_forecast/labels.py",
        "src/baseball_forecast/snapshot_inputs.py", "src/mlb_engine/game_ingest.py",
        "src/mlb_engine/statsapi_games.py", "src/baseball_core/contracts.py",
        "src/baseball_core/milb_replay_compatibility.py",
        "src/milb_engine/ingest.py", "src/milb_engine/statsapi_milb.py",
        "src/mlb_engine/identity_ingest.py", "src/mlb_engine/statsapi_identity.py",
        "src/baseball_core/identity.py", "src/baseball_core/storage.py",
    }
    def ref(path: Path) -> dict[str, str]:
        return {"scope": "repository", "path": str(path.relative_to(repository)), "sha256": _sha(path)}
    index = {
        "schema_version": "1.0.0", "task_id": "T18", "provenance": "real",
        "preregistration": ref(prereg_path), "frozen_t17_handoff": ref(t17_path),
        "source_registry": ref(source_registry), "acquisition_config": ref(acquisition),
        "historical_identity_config": ref(historical),
        "readiness_manifest": {"scope": "platform", "path": str(rich_path.relative_to(tmp_path)), "sha256": _sha(rich_path)},
        "cohort_manifest": {"scope": "platform", "path": str(cohort_path.relative_to(tmp_path)), "sha256": _sha(cohort_path)},
        "readiness_evidence": {"scope": "platform", "path": str(evidence_path.relative_to(tmp_path)), "sha256": _sha(evidence_path)},
        "annual_manifests": [{"scope": "platform", "path": str(annual.relative_to(tmp_path)), "sha256": _sha(annual)}],
        "feature_manifests": feature_refs, "label_manifests": label_refs,
        "contract_manifests": contract_refs,
        "producing_code": [ref(repository / path) for path in sorted(required_code)],
        "validating_code": [ref(repository / path) for path in
                            ("src/baseball_app/training_readiness_audit.py", "tests/audits/test_training_readiness.py")],
        "transform_proofs": [],
    }
    index_path = tmp_path / "training/readiness/input.json"
    index_path.write_text(json.dumps(index))
    monkeypatch.setattr("baseball_app.training_readiness_audit.build_verified_readiness",
                        lambda **kwargs: rich.model_copy(update={"compatible_payload_sha256": None}))
    monkeypatch.setattr("baseball_app.training_readiness_audit.load_dataset_contract",
                        lambda *args, **kwargs: {"evaluation_rows": [{"fixture": True}]})
    monkeypatch.setattr("baseball_app.training_readiness_audit._verify_annual_sources",
                        lambda *args, **kwargs: {"monthly_snapshots": 192, "raw_team_observations": 30})
    report = audit_training_readiness(tmp_path, index_path, repository_root=repository)
    assert report["verdict"] == "pass", report["issues"]
    assert report["summary"]["readiness_state"] == "ready-for-mandatory-annual-baselines"
    replay_check = next(
        row for row in report["checks"]
        if row["check_id"] == "raw-source-normalization-replay"
    )
    assert replay_check["milb_normalizer_sha256"] == milb_normalizer_sha256()
    assert (
        replay_check["milb_replay_compatibility_sha256"]
        == replay_compatibility_sha256()
    )


def test_missing_actual_index_is_explicit_insufficient_evidence(tmp_path: Path) -> None:
    result = audit_training_readiness(tmp_path, Path("training/readiness/input_index.v1.json"),
                                      repository_root=tmp_path)
    assert result["verdict"] == "insufficient-evidence"
    assert result["provenance"] == "unverified"
    assert result["issues"] == ["actual immutable training-readiness input index is absent"]


@pytest.mark.parametrize("month,expected", [(1, 0), (8, 421)])
def test_actual_mlb_helper_probe_replays_archived_raw_when_present(month: int, expected: int) -> None:
    repository = Path(__file__).resolve().parents[2]
    root = repository / "var/mlb-platform"
    record_path = root / f"training/acquisition/mlb/2025-{month:02}.record.json"
    if not record_path.is_file():
        pytest.skip("local authorized T18 acquisition is not present")
    record = json.loads(record_path.read_text())
    result = _verify_snapshot(_Context(root, repository), lane="mlb", season=2025, month=month,
        snapshot_id=record["snapshot_id"], expected_sha256=record["manifest_sha256"])
    assert result["scheduled_game_count"] == result["normalized_game_count"] == expected


def test_actual_2010_milb_bounded_probe_replays_but_cannot_claim_a_month() -> None:
    repository = Path(__file__).resolve().parents[2]
    root = repository / "var/mlb-platform"
    snapshot_id = "milb-2010-2010-9a8b0bc1c36e292e"
    manifest_path = root / f"milb/snapshots/{snapshot_id}/manifest.json"
    identity_path = root / "identity/snapshots/identity-2010-262f0f61e1d33922/manifest.json"
    if not manifest_path.is_file() or not identity_path.is_file():
        pytest.skip("local authorized 2010 MiLB route probe is not present")
    context = _Context(root, repository)
    manifest = json.loads(manifest_path.read_text())
    assert _sha(manifest_path) == PINNED_LEGACY_MANIFEST_SHA256S[snapshot_id]
    with pytest.raises(TrainingReadinessAuditError, match="exact full calendar scope"):
        _verify_snapshot(context, lane="milb", season=2010, month=7, snapshot_id=snapshot_id,
                         expected_sha256=_sha(manifest_path))
    context = _Context(root, repository)
    context.add("platform", manifest_path, expected=_sha(manifest_path))
    for artifact in manifest["artifacts"]:
        context.add("platform", root / artifact["path"], expected=artifact["sha256"])
    lineages, hits, effective = {}, {}, {}
    store = ImmutableRawStore(root)
    for lineage in manifest["source_lineages"]:
        payload = _verify_raw_lineage(context, store, lineage)
        lineages[lineage["metadata_path"]] = lineage
        if lineage.get("kind") == "schedule":
            games = milb_schedule_games(payload, expected_start=__import__("datetime").date(2010, 7, 1),
                expected_end=__import__("datetime").date(2010, 7, 1), sport_id=15)
            for game in games:
                game_id = str(game["gamePk"])
                hits.setdefault(game_id, []).append((dict(game), lineage))
                effective[game_id] = dict(game)
    identity = _verify_identity(context, identity_path, expected_sha256=_sha(identity_path), season=2010)
    identity["milb_sports"] = {15}
    replayed = _replay_milb(context, manifest, hits, effective, lineages, identity=identity,
                            season=2010, expected_end="2010-07-01")
    assert {name: len(rows) for name, rows in replayed.items()} == manifest["counts"]
