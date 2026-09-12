"""The intentionally small, dependency-light command-line entry point."""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path
from typing import Sequence

from .evidence import EvidenceError, Verdict, check_gate
from .legacy import LegacyManifestError, check_manifest
from baseball_core.paths import resolve_platform_root
from baseball_core.source_registry import SourceRegistryError, validate_registry
from mlb_engine.identity_ingest import run_identity_ingest
from mlb_engine.game_ingest import run_mlb_ingest
from mlb_engine.statcast import run_mlb_statcast_ingest
from milb_engine.ingest import run_milb_ingest
from milb_engine.statsapi_milb import load_level_specs
from milb_engine.statcast import run_milb_statcast_import
from baseball_core.licensed_imports import LicensedImportError, import_licensed_file
from mlb_engine.retrosheet import import_retrosheet_bulk
from .data_pilot import DataPilotAuditError, audit_data_pilot, publish_audit, write_audit
from .training_readiness_audit import (
    audit_training_readiness,
    write_training_readiness_report,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="baseball", description="Local baseball analysis platform")
    subparsers = parser.add_subparsers(dest="command")
    legacy = subparsers.add_parser("legacy", help="verify preserved legacy research artifacts")
    legacy_subparsers = legacy.add_subparsers(dest="legacy_command")
    check = legacy_subparsers.add_parser("check", help="compare files with a preservation manifest")
    check.add_argument("--manifest", required=True, type=Path, help="path to legacy_inventory.json")
    sources = subparsers.add_parser("sources", help="inspect source admission policy")
    sources_subparsers = sources.add_subparsers(dest="sources_command")
    validate = sources_subparsers.add_parser("validate", help="validate the source registry")
    validate.add_argument("--registry", required=True, type=Path, help="path to sources.yaml")
    validate.add_argument(
        "--require-probe-evidence",
        action="store_true",
        help="require successful saved probes for probe-gated sources",
    )
    evidence = subparsers.add_parser("evidence", help="verify offline evidence gates")
    evidence_subparsers = evidence.add_subparsers(dest="evidence_command")
    evidence_check = evidence_subparsers.add_parser(
        "check", help="recompute a typed gate verdict from immutable artifacts"
    )
    evidence_check.add_argument("--gate", required=True, help="registered evidence gate name")
    evidence_check.add_argument("--root", type=Path, help="explicit platform artifact root")
    evidence_check.add_argument(
        "--require-real", action="store_true", help="reject synthetic or mixed provenance"
    )
    evidence_check.add_argument(
        "--offline",
        action="store_true",
        help="confirm that the verifier must use local artifacts only",
    )
    ingest = subparsers.add_parser("ingest", help="run admitted data ingestion")
    ingest_subparsers = ingest.add_subparsers(dest="ingest_command")
    identities = ingest_subparsers.add_parser(
        "identities", help="ingest organization, affiliate and full-season roster identities"
    )
    identities.add_argument("--season", required=True, type=int)
    identities.add_argument("--history-from", type=int)
    identities.add_argument("--root", type=Path)
    identities.add_argument("--source-registry", type=Path, default=Path("config/sources.yaml"))
    identities.add_argument("--identity-config", type=Path, default=Path("config/identity_mappings.json"))
    identities.add_argument("--organizations-only", action="store_true")
    identities.add_argument(
        "--as-of", type=date.fromisoformat,
        help="inclusive YYYY-MM-DD transaction cutoff",
    )
    identities.add_argument(
        "--offline", action="store_true",
        help="reuse only verified archived responses; never access the network",
    )
    identities.add_argument(
        "--refresh", action="store_true",
        help="fetch current revisions and preserve prior archived responses",
    )
    mlb = ingest_subparsers.add_parser("mlb", help="ingest bounded MLB schedules, box scores and play events")
    mlb.add_argument("--seasons", required=True, help="comma-separated explicit seasons, e.g. 2024,2025")
    mlb.add_argument("--cutoff", required=True, type=date.fromisoformat, help="inclusive YYYY-MM-DD schedule cutoff")
    mlb.add_argument("--root", type=Path)
    mlb.add_argument("--source-registry", type=Path, default=Path("config/sources.yaml"))
    mlb.add_argument("--team-ids", help="optional comma-separated MLBAM team IDs; omitted requests the league schedule once")
    mlb.add_argument("--start-date", type=date.fromisoformat, help="optional inclusive lower bound for a small admitted run")
    mlb.add_argument("--end-date", type=date.fromisoformat, help="optional inclusive upper bound for a small admitted run")
    mlb.add_argument("--game-pks", help="optional comma-separated game IDs selected from the bounded schedules")
    mlb.add_argument("--offline", action="store_true", help="reuse only verified archived responses")
    mlb.add_argument("--refresh", action="store_true", help="fetch current revisions and preserve prior archived responses")
    milb = ingest_subparsers.add_parser(
        "milb", help="ingest bounded affiliated MiLB teams, rosters, games and aggregates"
    )
    milb.add_argument("--seasons", required=True, help="comma-separated admitted seasons (2010-2025)")
    milb.add_argument("--cutoff", required=True, type=date.fromisoformat, help="inclusive YYYY-MM-DD schedule cutoff")
    milb.add_argument("--root", type=Path)
    milb.add_argument("--source-registry", type=Path, default=Path("config/sources.yaml"))
    milb.add_argument("--historical-level-config", type=Path,
                      help="opt in to a versioned historical classification mapping")
    milb.add_argument("--sport-ids", help="optional subset admitted by the selected level mapping")
    milb.add_argument("--team-ids", help="optional comma-separated MLBAM affiliate IDs")
    milb.add_argument("--start-date", type=date.fromisoformat, help="optional inclusive bounded lower date")
    milb.add_argument("--end-date", type=date.fromisoformat, help="optional inclusive bounded upper date")
    milb.add_argument("--game-pks", help="optional comma-separated games selected from validated schedules")
    milb.add_argument("--affiliations", type=Path, help="optional accepted identity affiliations.json")
    milb.add_argument("--organizations", type=Path, help="accepted identity organizations.json paired with --affiliations")
    milb.add_argument("--no-rosters", action="store_true", help="skip roster requests for a game-only bounded probe")
    milb.add_argument("--offline", action="store_true", help="reuse only verified archived responses")
    milb.add_argument("--refresh", action="store_true", help="fetch current revisions and preserve prior archived responses")
    statcast = ingest_subparsers.add_parser(
        "statcast", help="ingest optional MLB or explicitly covered MiLB Savant tracking"
    )
    statcast_subparsers = statcast.add_subparsers(dest="statcast_command")
    statcast_mlb = statcast_subparsers.add_parser(
        "mlb", help="fetch a bounded MLB Savant detail CSV with adaptive date splitting"
    )
    statcast_mlb.add_argument("--seasons", required=True, help="comma-separated subset of 2015-2026")
    statcast_mlb.add_argument("--start-date", required=True, type=date.fromisoformat)
    statcast_mlb.add_argument("--end-date", required=True, type=date.fromisoformat)
    statcast_mlb.add_argument("--team-codes", help="optional comma-separated uppercase Savant club filters")
    statcast_mlb.add_argument("--root", type=Path)
    statcast_mlb.add_argument("--source-registry", type=Path, default=Path("config/sources.yaml"))
    statcast_mlb.add_argument("--canonical-games", type=Path, help="optional canonical game JSON/Parquet")
    statcast_mlb.add_argument("--canonical-plate-appearances", type=Path, help="optional canonical PA JSON/Parquet")
    statcast_mlb.add_argument("--expected-game-ids", help="comma-separated canonical source game IDs in the actual request scope")
    statcast_mlb.add_argument("--expected-totals", type=Path, help="canonical JSON mapping game IDs to expected pitch/PA totals")
    statcast_mlb.add_argument("--offline", action="store_true", help="reuse exact archived requests only")
    statcast_mlb.add_argument("--refresh", action="store_true", help="archive fresh source revisions")
    statcast_milb = statcast_subparsers.add_parser(
        "milb", help="import a user-created, manifested covered-venue MiLB Savant CSV"
    )
    statcast_milb.add_argument("--input", required=True, type=Path, help="user-created Savant MiLB CSV")
    statcast_milb.add_argument("--import-manifest", required=True, type=Path)
    statcast_milb.add_argument("--root", type=Path)
    statcast_milb.add_argument("--canonical-games", type=Path, help="optional canonical game JSON/Parquet")
    statcast_milb.add_argument("--canonical-plate-appearances", type=Path, help="optional canonical PA JSON/Parquet")
    statcast_milb.add_argument("--canonical-teams", required=True, type=Path, help="T08 canonical team JSON/Parquet used to verify level and venue")
    statcast_milb.add_argument("--expected-totals", type=Path, help="canonical JSON mapping game IDs to expected pitch/PA totals")
    history = ingest_subparsers.add_parser("history", help="import admitted local historical or provider files")
    history_subparsers = history.add_subparsers(dest="history_command")
    history_file = history_subparsers.add_parser("file", help="archive one policy-gated licensed local file")
    history_file.add_argument("--input", required=True, type=Path)
    history_file.add_argument("--manifest", required=True, type=Path)
    history_file.add_argument("--root", type=Path)
    history_file.add_argument("--source-registry", type=Path, default=Path("config/sources.yaml"))
    retrosheet = history_subparsers.add_parser("retrosheet", help="import an admitted Retrosheet event bulk file")
    retrosheet.add_argument("--input", required=True, type=Path)
    retrosheet.add_argument("--manifest", required=True, type=Path)
    retrosheet.add_argument("--root", type=Path)
    retrosheet.add_argument("--source-registry", type=Path, default=Path("config/sources.yaml"))
    retrosheet.add_argument("--canonical-games", type=Path, help="canonical StatsAPI game/count JSON")
    retrosheet.add_argument("--canonical-snapshot", type=Path, help="accepted T07 snapshot manifest")
    retrosheet.add_argument("--team-crosswalk", type=Path, help="versioned team crosswalk JSON")
    audit = subparsers.add_parser("audit", help="run offline independent audit workflows")
    audit_subparsers = audit.add_subparsers(dest="audit_command")
    data_pilot = audit_subparsers.add_parser("data-pilot", help="audit the bounded real Phase 2 snapshot")
    data_pilot.add_argument("--root", required=True, type=Path)
    data_pilot.add_argument("--source-registry", required=True, type=Path)
    data_pilot.add_argument("--identity-manifest", required=True, type=Path)
    data_pilot.add_argument("--mlb-manifest", required=True, type=Path)
    data_pilot.add_argument("--milb-manifest", required=True, type=Path)
    data_pilot.add_argument("--historical-manifest", required=True, type=Path)
    data_pilot.add_argument("--tracking-manifest", required=True, type=Path)
    data_pilot.add_argument("--mlb-cutoff-probe-manifest", required=True, type=Path)
    data_pilot.add_argument("--milb-cutoff-probe-manifest", required=True, type=Path)
    data_pilot.add_argument("--json-report", type=Path, default=Path("reports/audits/phase02.json"))
    data_pilot.add_argument("--markdown-report", type=Path, default=Path("reports/audits/phase02.md"))
    training_readiness = audit_subparsers.add_parser(
        "training-readiness",
        help="audit byte-pinned real T18 training readiness without fetching or training",
    )
    training_readiness.add_argument("--root", required=True, type=Path)
    training_readiness.add_argument(
        "--input-index", required=True, type=Path,
        help="platform-relative immutable T18 audit input index",
    )
    training_readiness.add_argument("--json-report", type=Path)
    training_readiness.add_argument("--markdown-report", type=Path)
    serve = subparsers.add_parser("serve", help="serve the read-only local analysis API")
    serve.add_argument("--root", type=Path, help="explicit platform artifact root")
    serve.add_argument("--host", default="127.0.0.1", help="local bind address (default: 127.0.0.1)")
    serve.add_argument("--port", type=int, default=8000, help="local port (default: 8000)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "serve":
        if args.host not in {"127.0.0.1", "localhost", "::1"}:
            print("serve only permits a local bind address")
            return 2
        if not 1 <= args.port <= 65535:
            print("serve port must be 1..65535")
            return 2
        import uvicorn
        from .api import create_app
        uvicorn.run(create_app(resolve_platform_root(args.root)), host=args.host, port=args.port)
        return 0
    if args.command == "audit" and args.audit_command == "data-pilot":
        try:
            report = audit_data_pilot(
                platform_root=resolve_platform_root(args.root),
                source_registry=args.source_registry,
                identity_manifest=args.identity_manifest,
                mlb_manifest=args.mlb_manifest,
                milb_manifest=args.milb_manifest,
                historical_manifest=args.historical_manifest,
                tracking_manifest=args.tracking_manifest,
                mlb_cutoff_probe_manifest=args.mlb_cutoff_probe_manifest,
                milb_cutoff_probe_manifest=args.milb_cutoff_probe_manifest,
            )
            write_audit(report, json_path=args.json_report, markdown_path=args.markdown_report)
            pointer = publish_audit(report, platform_root=resolve_platform_root(args.root))
        except (DataPilotAuditError, OSError, ValueError) as exc:
            print(f"data-pilot audit failed: {exc}")
            return 1
        print(__import__("json").dumps({**report["summary"], "published_release_id": pointer["release_id"]}, sort_keys=True))
        return 0
    if args.command == "audit" and args.audit_command == "training-readiness":
        platform_root = resolve_platform_root(args.root)
        report = audit_training_readiness(platform_root, args.input_index)
        if args.json_report is not None:
            write_training_readiness_report(
                report, json_path=args.json_report, markdown_path=args.markdown_report,
            )
        elif args.markdown_report is not None:
            print("--markdown-report requires --json-report")
            return 2
        print(__import__("json").dumps(report, sort_keys=True))
        return 0 if report["verdict"] == "pass" else 1
    if args.command == "legacy" and args.legacy_command == "check":
        try:
            failures = check_manifest(args.manifest)
        except LegacyManifestError as exc:
            print(f"legacy manifest error: {exc}")
            return 2
        if failures:
            print("legacy preservation check failed:")
            for failure in failures:
                print(f"- {failure}")
            return 1
        print("legacy preservation check passed")
        return 0
    if args.command == "sources" and args.sources_command == "validate":
        try:
            result = validate_registry(
                args.registry,
                require_probe_evidence=args.require_probe_evidence,
            )
        except SourceRegistryError as exc:
            print(exc)
            return 1
        print(
            "source registry validation passed: "
            f"{result.source_count} decisions, {result.admitted_count} enabled, "
            f"{result.probe_count} saved probes"
        )
        return 0
    if args.command == "evidence" and args.evidence_command == "check":
        if not args.offline:
            print("evidence check requires --offline; verification never fetches or trains")
            return 2
        try:
            result = check_gate(
                args.gate,
                platform_root=resolve_platform_root(args.root),
                require_real=args.require_real,
            )
        except EvidenceError as exc:
            print(f"evidence manifest error: {exc}")
            return 2
        print(__import__("json").dumps(result.as_dict(), sort_keys=True))
        return 0 if result.verdict is Verdict.PASS else 1
    if args.command == "ingest" and args.ingest_command == "identities":
        try:
            result = run_identity_ingest(
                root=resolve_platform_root(args.root),
                source_registry=args.source_registry,
                identity_config=args.identity_config,
                season=args.season,
                history_from=args.history_from,
                include_rosters=not args.organizations_only,
                as_of=args.as_of,
                offline=args.offline,
                refresh=args.refresh,
            )
        except (OSError, RuntimeError, ValueError) as exc:
            print(f"identity ingestion failed: {exc}")
            return 1
        print(__import__("json").dumps(result, sort_keys=True))
        return 0
    if args.command == "ingest" and args.ingest_command == "mlb":
        try:
            seasons = tuple(int(value) for value in args.seasons.split(",") if value)
            team_ids = None if not args.team_ids else tuple(int(value) for value in args.team_ids.split(",") if value)
            game_pks = None if not args.game_pks else tuple(int(value) for value in args.game_pks.split(",") if value)
            result = run_mlb_ingest(root=resolve_platform_root(args.root), source_registry=args.source_registry,
                                    seasons=seasons, cutoff=args.cutoff, team_ids=team_ids,
                                    start_date=args.start_date, end_date=args.end_date, game_pks=game_pks,
                                    offline=args.offline, refresh=args.refresh)
        except (OSError, RuntimeError, ValueError) as exc:
            print(f"MLB ingestion failed: {exc}")
            return 1
        print(__import__("json").dumps(result, sort_keys=True))
        return 0
    if args.command == "ingest" and args.ingest_command == "milb":
        try:
            integers = lambda value: None if not value else tuple(int(item) for item in value.split(",") if item)
            result = run_milb_ingest(
                root=resolve_platform_root(args.root), source_registry=args.source_registry,
                seasons=integers(args.seasons) or (), cutoff=args.cutoff,
                sport_ids=integers(args.sport_ids), team_ids=integers(args.team_ids),
                start_date=args.start_date, end_date=args.end_date,
                game_pks=integers(args.game_pks), include_rosters=not args.no_rosters,
                affiliations=args.affiliations, organizations=args.organizations,
                level_specs=(load_level_specs(args.historical_level_config)
                             if args.historical_level_config else None),
                level_config_path=args.historical_level_config,
                offline=args.offline, refresh=args.refresh,
            )
        except (OSError, RuntimeError, ValueError) as exc:
            print(f"MiLB ingestion failed: {exc}")
            return 1
        print(__import__("json").dumps(result, sort_keys=True))
        return 0
    if (args.command == "ingest" and args.ingest_command == "statcast" and
            args.statcast_command == "mlb"):
        try:
            integers = lambda value: None if not value else tuple(int(item) for item in value.split(",") if item)
            result = run_mlb_statcast_ingest(
                root=resolve_platform_root(args.root),
                source_registry=args.source_registry,
                seasons=integers(args.seasons) or (),
                start_date=args.start_date,
                end_date=args.end_date,
                team_codes=(None if not args.team_codes else
                            tuple(item for item in args.team_codes.split(",") if item)),
                canonical_games=args.canonical_games,
                canonical_plate_appearances=args.canonical_plate_appearances,
                expected_game_ids=(None if not args.expected_game_ids else
                                   tuple(item for item in args.expected_game_ids.split(",") if item)),
                expected_totals=args.expected_totals,
                offline=args.offline,
                refresh=args.refresh,
            )
        except (OSError, RuntimeError, ValueError) as exc:
            print(f"MLB Statcast ingestion failed: {exc}")
            return 1
        print(__import__("json").dumps(result, sort_keys=True))
        return 0
    if args.command == "ingest" and args.ingest_command == "history":
        try:
            root = resolve_platform_root(args.root)
            if args.history_command == "file":
                result = import_licensed_file(root=root, source_registry=args.source_registry,
                                               input_path=args.input, manifest_path=args.manifest)
            elif args.history_command == "retrosheet":
                result = import_retrosheet_bulk(root=root, source_registry=args.source_registry,
                                                 input_path=args.input, manifest_path=args.manifest,
                                                 canonical_games=args.canonical_games,
                                                 canonical_snapshot=args.canonical_snapshot,
                                                 team_crosswalk=args.team_crosswalk)
            else:
                build_parser().print_help(); return 2
        except (OSError, RuntimeError, ValueError, LicensedImportError) as exc:
            print(f"history import failed: {exc}")
            return 1
        print(__import__("json").dumps(result, sort_keys=True))
        return 0
    if (args.command == "ingest" and args.ingest_command == "statcast" and
            args.statcast_command == "milb"):
        try:
            result = run_milb_statcast_import(
                root=resolve_platform_root(args.root),
                export_path=args.input,
                import_manifest=args.import_manifest,
                canonical_games=args.canonical_games,
                canonical_plate_appearances=args.canonical_plate_appearances,
                canonical_teams=args.canonical_teams,
                expected_totals=args.expected_totals,
            )
        except (OSError, RuntimeError, ValueError) as exc:
            print(f"MiLB Statcast import failed: {exc}")
            return 1
        print(__import__("json").dumps(result, sort_keys=True))
        return 0
    build_parser().print_help()
    return 2
