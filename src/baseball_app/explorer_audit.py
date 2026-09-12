"""Fresh, offline red-team audit of the M1 league explorer."""

from __future__ import annotations

import hashlib
import gzip
import json
import math
from pathlib import Path
from typing import Any

import duckdb
from fastapi.testclient import TestClient

from baseball_core.paths import contained_path
from baseball_core.metrics import LabeledMetric
from .api import create_app
from .legacy import check_manifest
from .read_service import AnalysisReadService

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
EXPECTED_RELEASE = "data-pilot-2026-09-05-86a856ec09ee"
ANALYTICAL_KINDS = {
    "identity_manifest", "mlb_manifest", "milb_manifest",
    "historical_manifest", "tracking_manifest",
}
PROBE_KINDS = {"mlb_cutoff_probe_manifest", "milb_cutoff_probe_manifest"}
HANDOFFS = [
    "docs/evidence/t11_data_pilot_handoff.json",
    "docs/evidence/t12_baseball_analysis_handoff.json",
    "docs/evidence/t13_park_context_handoff.json",
    "docs/evidence/t14_query_api_handoff.json",
    "docs/evidence/t15_streamlit_explorer_handoff.json",
]


class ExplorerAuditError(RuntimeError):
    pass


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _observed_int(values: dict[str, Any], field: str, context: str) -> int:
    value = values.get(field)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ExplorerAuditError(f"missing or invalid observed {field} in {context}")
    return value


def _contracts(repository_root: Path) -> list[dict[str, str]]:
    paths = [
        "src/baseball_app/explorer_audit.py",
        "src/baseball_app/read_service.py",
        "src/baseball_app/api.py",
        "src/baseball_app/streamlit_app.py",
        "src/baseball_app/evidence.py",
        "tests/audits/test_phase03.py",
        *HANDOFFS,
    ]
    for handoff_path in HANDOFFS[1:]:
        handoff = _json(contained_path(repository_root, handoff_path))
        for owned in handoff.get("owned_files", []):
            path = owned.get("path")
            digest = owned.get("sha256")
            if not isinstance(path, str) or not isinstance(digest, str):
                raise ExplorerAuditError(f"invalid owned-file contract in {handoff_path}")
            actual = _sha(contained_path(repository_root, path))
            if actual != digest:
                raise ExplorerAuditError(f"accepted contract drift: {path}")
            paths.append(path)
    return [
        {"path": p, "sha256": _sha(contained_path(repository_root, p))}
        for p in dict.fromkeys(paths)
    ]


def audit_explorer(
    *, platform_root: Path, repository_root: Path = REPOSITORY_ROOT,
    expected_release: str = EXPECTED_RELEASE,
) -> dict[str, Any]:
    """Recompute semantic M1 evidence from the accepted local publication."""
    platform_root = platform_root.resolve(strict=False)
    repository_root = repository_root.resolve(strict=False)
    current_path = contained_path(platform_root, "publications/phase02/CURRENT.json")
    current = _json(current_path)
    release_id = current.get("release_id")
    if release_id != expected_release:
        raise ExplorerAuditError(f"CURRENT release {release_id!r} is not the audited release {expected_release!r}")
    release = contained_path(platform_root, f"publications/phase02/releases/{release_id}")
    release_manifest = _json(release / "manifest.json")
    if release_manifest.get("provenance") != "real":
        raise ExplorerAuditError("synthetic or mixed publication cannot be presented as real")
    audit = _json(release / "audit.json")
    if audit.get("provenance") != "real" or audit.get("declared_verdict") != "pass":
        raise ExplorerAuditError("publication audit does not establish real accepted evidence")
    artifact_hash = {x["path"]: x["sha256"] for x in release_manifest.get("artifacts", [])}
    if artifact_hash.get("audit.json") != _sha(release / "audit.json"):
        raise ExplorerAuditError("publication audit hash mismatch")

    refs = release_manifest.get("source_snapshot_manifests", [])
    kinds = {x.get("kind") for x in refs}
    if kinds != ANALYTICAL_KINDS | PROBE_KINDS or len(refs) != 7:
        raise ExplorerAuditError("publication must reference five analytical manifests and two cutoff probes")
    source_inventory = []
    analytical_members = 0
    for ref in refs:
        path = contained_path(platform_root, ref["path"])
        if _sha(path) != ref["sha256"]:
            raise ExplorerAuditError(f"source manifest hash mismatch: {ref['kind']}")
        manifest = _json(path)
        if manifest.get("provenance") != "real":
            raise ExplorerAuditError(f"non-real source manifest: {ref['kind']}")
        member_count = 0
        for member in manifest.get("artifacts", []):
            member_path = contained_path(platform_root, member["path"])
            if _sha(member_path) != member["sha256"]:
                raise ExplorerAuditError(f"source member hash mismatch: {member['path']}")
            member_count += 1
        if ref["kind"] in ANALYTICAL_KINDS:
            analytical_members += member_count
        source_inventory.append({**ref, "role": "diagnostic_probe" if ref["kind"] in PROBE_KINDS else "analysis", "verified_member_count": member_count})

    service = AnalysisReadService(platform_root)
    client = TestClient(create_app(platform_root))
    org_direct = service.organizations(release_id, season=2025, limit=200)
    org_api_response = client.get("/api/v1/organizations", params={"snapshot_id": release_id, "season": 2025, "limit": 200})
    if org_api_response.status_code != 200:
        raise ExplorerAuditError("organization API journey failed")
    org_api = org_api_response.json()
    direct_ids = {x["organization_id"] for x in org_direct["data"]}
    api_ids = {x["organization_id"] for x in org_api["data"]}
    declared_denominator = audit.get("summary", {}).get("expected_organization_count")
    if len(direct_ids) != 30 or api_ids != direct_ids or declared_denominator != len(direct_ids):
        raise ExplorerAuditError("all-organization denominator is omitted or incorrect")

    affiliate_rows = 0
    filtered_orgs = 0
    for organization_id in sorted(direct_ids):
        affiliates = service.affiliates(organization_id, release_id, season=2025, limit=200)
        if not affiliates["data"] or any(x["organization_id"] != organization_id for x in affiliates["data"]):
            raise ExplorerAuditError(f"organization filter failed: {organization_id}")
        affiliate_rows += len(affiliates["data"])
        filtered_orgs += 1

    sources = org_api["metadata"]["source"]
    source_kinds = {x["kind"] for x in sources}
    if source_kinds != ANALYTICAL_KINDS or any("cutoff_probe" in x["kind"] for x in sources):
        raise ExplorerAuditError("API attribution must name exactly the five analytical sources")
    for item in sources:
        if _sha(contained_path(platform_root, item["path"])) != item["sha256"]:
            raise ExplorerAuditError("API source attribution hash does not resolve")

    scope = audit.get("scope", {})
    expected_scope = {
        "mlb_window": ["2025-07-07", "2025-07-13"],
        "milb_window": ["2025-07-10", "2025-07-10"],
        "historical_window": ["2019-07-08", "2019-07-14"],
    }
    if any(scope.get(k) != v for k, v in expected_scope.items()):
        raise ExplorerAuditError("stale or mislabeled observed window")
    if not str(current.get("published_at", "")).startswith("2026-09-05"):
        raise ExplorerAuditError("publication time is mislabeled")
    pages = [
        org_direct,
        service.leaderboard("home_runs", release_id, season=2025, level="MLB", limit=20),
        service.parks(release_id, limit=20),
        service.data_health(release_id, limit=20),
    ]
    for page in pages:
        meta = page["metadata"]
        if meta["snapshot"]["id"] != release_id or meta["data_window"] != scope:
            raise ExplorerAuditError("cross-page snapshot or cutoff drift")

    manifests = {x["kind"]: contained_path(platform_root, x["path"]).parent for x in refs if x["kind"] in ANALYTICAL_KINDS}
    identity = manifests["identity_manifest"]
    external_ids = _json(identity / "external_ids.json")
    providers = {str(x.get("provider")) for x in external_ids}
    providers.update(
        str(_json(contained_path(platform_root, x["path"])).get("source_id"))
        for x in refs if x["kind"] in ANALYTICAL_KINDS
    )
    if len(providers) < 2:
        raise ExplorerAuditError("provider namespaces are not represented independently")
    duplicate_provider_keys = len(external_ids) - len({(x.get("provider"), x.get("external_id")) for x in external_ids})
    if duplicate_provider_keys:
        raise ExplorerAuditError("duplicate provider-namespaced identity keys")
    provider_metric = LabeledMetric("WAR", 1.0, "provider", source="independent-provider")
    local_metric = LabeledMetric("normalized_offense", 100.0, "local", method_version="local-v1")
    namespace_separation_checks = int(provider_metric.source is not None) + int(local_metric.method_version is not None)
    try:
        LabeledMetric("WAR", 1.0, "provider")
    except ValueError:
        namespace_separation_checks += 1
    else:
        raise ExplorerAuditError("unattributed provider metric was accepted")
    unsupported_provider_metrics = 0
    for metric in ("war", "wrc_plus", "xwoba"):
        response = client.get("/api/v1/leaderboards", params={"snapshot_id": release_id, "metric": metric, "season": 2025, "level": "MLB"})
        if response.status_code != 422:
            raise ExplorerAuditError(f"unsupported provider metric {metric} entered the product namespace")
        unsupported_provider_metrics += 1

    rangers = next(x for x in org_direct["data"] if x["name"] == "Texas Rangers")
    rangers_affiliates = service.affiliates(rangers["organization_id"], release_id, season=2025, limit=200)["data"]
    rangers_mlb = next(x for x in rangers_affiliates if x["level_id"] == "MLB")["team_id"]
    mlb_batting = manifests["mlb_manifest"] / "player_game_batting.parquet"
    mlb_manifest = _json(manifests["mlb_manifest"] / "manifest.json")
    source_counts = {name: {"hits": 0, "at_bats": 0, "total_bases": 0, "home_runs": 0} for name in ("Texas Rangers", "Chicago White Sox")}
    source_players: dict[str, dict[str, dict[str, int]]] = {name: {} for name in source_counts}
    source_games = {name: 0 for name in source_counts}
    for lineage in mlb_manifest.get("source_lineages", []):
        if lineage.get("kind") != "boxscore":
            continue
        payload = contained_path(platform_root, lineage["payload_path"])
        decoded = gzip.decompress(payload.read_bytes())
        if hashlib.sha256(decoded).hexdigest() != lineage["payload_sha256"]:
            raise ExplorerAuditError("decoded raw boxscore hash mismatch")
        box = json.loads(decoded)
        for side in ("home", "away"):
            team = box.get("teams", {}).get(side, {})
            name = team.get("team", {}).get("name")
            if name in source_counts:
                stats = team.get("teamStats", {}).get("batting", {})
                for canonical, raw in (("hits", "hits"), ("at_bats", "atBats"), ("total_bases", "totalBases"), ("home_runs", "homeRuns")):
                    source_counts[name][canonical] += _observed_int(stats, raw, f"{name} team boxscore")
                for player in team.get("players", {}).values():
                    external_id = str(player.get("person", {}).get("id", ""))
                    batting = player.get("stats", {}).get("batting", {})
                    if not external_id or not batting:
                        continue
                    bucket = source_players[name].setdefault(external_id, {"hits": 0, "at_bats": 0, "total_bases": 0, "home_runs": 0})
                    for canonical, raw in (("hits", "hits"), ("at_bats", "atBats"), ("total_bases", "totalBases"), ("home_runs", "homeRuns")):
                        bucket[canonical] += _observed_int(batting, raw, f"{name} player {external_id}")
                source_games[name] += 1
    person_by_external = {x["external_id"]: x["person_id"] for x in external_ids if x["provider"] == "mlb_statsapi"}
    canonical_counts = {}
    displayed_counts = {}
    api_counts = {}
    player_rate_checks = 0
    raw_player_checks = 0
    team_rows = {}
    for name in source_counts:
        team_id = next(x["team_id"] for x in _json(identity / "teams.json") if x.get("name") == name and x.get("level_id") == "MLB")
        canonical = duckdb.connect(":memory:").execute(
            "select person_id,sum(hits) hits,sum(at_bats) at_bats,sum(total_bases) total_bases,sum(home_runs) home_runs,count(*) row_count from read_parquet(?) where team_id=? group by person_id", [str(mlb_batting), team_id]
        ).fetchdf().to_dict("records")
        canonical_by_person = {x["person_id"]: x for x in canonical}
        service_result = service.leaderboard("home_runs", release_id, season=2025, level="MLB", team_id=team_id, limit=200)
        response = client.get("/api/v1/leaderboards", params={"snapshot_id": release_id, "metric": "home_runs", "season": 2025, "level": "MLB", "team_id": team_id, "limit": 200})
        if response.status_code != 200:
            raise ExplorerAuditError(f"leaderboard API failed for {name}")
        api_result = response.json()
        displayed_by_person = {x["person_id"]: x for x in service_result["data"]}
        api_by_person = {x["person_id"]: x for x in api_result["data"]}
        if displayed_by_person.keys() != canonical_by_person.keys() or api_by_person != displayed_by_person:
            raise ExplorerAuditError(f"displayed/API player population drift for {name}")
        for person_id, expected in canonical_by_person.items():
            shown = displayed_by_person[person_id]
            for field in ("hits", "at_bats", "total_bases", "home_runs"):
                if int(shown[field]) != int(expected[field]):
                    raise ExplorerAuditError(f"displayed {field} differs from canonical rows for {name}/{person_id}")
            denominator = int(expected["at_bats"])
            expected_avg = int(expected["hits"]) / denominator if denominator else None
            expected_slg = int(expected["total_bases"]) / denominator if denominator else None
            for field, value in (("avg", expected_avg), ("slg", expected_slg)):
                actual = shown["rates"].get(field)
                if (value is None and actual is not None) or (value is not None and (actual is None or not math.isclose(actual, value, rel_tol=0, abs_tol=1e-12))):
                    raise ExplorerAuditError(f"displayed {field} rate/exposure mismatch for {name}/{person_id}")
            player_rate_checks += 2
        for external_id, expected in source_players[name].items():
            person_id = person_by_external.get(external_id)
            if person_id not in canonical_by_person:
                continue
            for field in expected:
                if int(canonical_by_person[person_id][field]) != expected[field]:
                    raise ExplorerAuditError(f"original boxscore {field} differs for {name}/{external_id}")
            raw_player_checks += 1
        canonical_counts[name] = {field: sum(int(x[field]) for x in canonical) for field in source_counts[name]}
        displayed_counts[name] = {field: sum(int(x[field]) for x in service_result["data"]) for field in source_counts[name]}
        api_counts[name] = {field: sum(int(x[field]) for x in api_result["data"]) for field in source_counts[name]}
        team_rows[name] = sum(int(x["row_count"]) for x in canonical)
    if source_counts != canonical_counts or displayed_counts != canonical_counts or api_counts != canonical_counts or not all(source_games.values()):
        raise ExplorerAuditError("pilot organization count lineage differs across source/canonical/service/API")
    missing = service.leaderboard("obp", release_id, season=2025, level="MLB", team_id=rangers_mlb, limit=200)
    missing_obp = sum(x["value"] is None for x in missing["data"])
    if missing_obp != len(missing["data"]):
        raise ExplorerAuditError("missing OBP inputs were presented as measured values")
    legacy_failures = check_manifest(repository_root / "docs/legacy_inventory.json", repository_root)
    if legacy_failures:
        raise ExplorerAuditError("legacy preservation failed: " + "; ".join(legacy_failures))

    contracts = _contracts(repository_root)
    summary = {
        "organization_denominator": len(direct_ids), "api_organization_count": len(api_ids),
        "organization_filters_exercised": filtered_orgs, "affiliate_rows_examined": affiliate_rows,
        "analytical_source_count": 5, "diagnostic_probe_count": 2,
        "verified_analytical_member_count": analytical_members,
        "cross_page_context_count": len(pages), "provider_namespace_count": len(providers),
        "provider_key_duplicates": duplicate_provider_keys, "metric_namespace_separation_checks": namespace_separation_checks,
        "unsupported_provider_metrics_rejected": unsupported_provider_metrics,
        "canonical_player_game_rows_by_pilot_organization": team_rows,
        "original_boxscore_counts": source_counts, "canonical_counts_by_pilot_organization": canonical_counts,
        "displayed_counts_by_pilot_organization": displayed_counts, "api_counts_by_pilot_organization": api_counts,
        "original_boxscore_games_by_pilot_organization": source_games,
        "player_rate_checks": player_rate_checks, "original_boxscore_player_checks": raw_player_checks,
        "explicit_missing_obp_rows": missing_obp, "legacy_failure_count": 0,
        "hard_findings_open": 0,
    }
    return {
        "schema_version": "1.0.0", "audit_id": "phase03-explorer-2026-09-05",
        "provenance": "real", "declared_verdict": "pass", "release_id": release_id,
        "scope": scope, "publication": current, "source_inventory": source_inventory,
        "summary": summary, "audit_contracts": contracts,
        "executions": [{"command": "offline-phase03-explorer-audit", "exit_code": 0,
                        "tests": ["api-journey", "raw-count-lineage", "all-organizations", "cutoff-consistency", "missing-metrics", "source-attribution", "provider-namespaces", "legacy-preservation"]}],
        "limitations": ["Bounded retrospective 2025 pilot; no forecasts or full-season claims.", "MiLB tracking remains unavailable; park output is configuration-only."],
    }


def write_explorer_audit(report: dict[str, Any], *, json_path: Path, markdown_path: Path) -> None:
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    s = report["summary"]
    markdown_path.write_text(
        "# Phase 3 league-explorer audit\n\n"
        "Verdict: **PASS** on the immutable real-data release `" + report["release_id"] + "`.\n\n"
        f"The fresh audit matched Texas and Chicago hits, at-bats, total bases and home runs across decoded archived boxscores, canonical player-game rows, the read service and API, including {s['player_rate_checks']} per-player AVG/SLG exposure checks. It exercised all {s['organization_filters_exercised']} organization filters and verified {s['verified_analytical_member_count']} analytical source members. The two cutoff probes remain diagnostic evidence and are excluded from analysis responses.\n\n"
        "Reproduce from the repository root:\n\n```bash\n"
        ".venv/bin/python -m pytest tests/audits/test_phase03.py -q\n"
        ".venv/bin/python -m baseball_app evidence check --gate explorer --root var/mlb-platform --require-real --offline\n"
        ".venv/bin/python -m baseball_app legacy check --manifest docs/legacy_inventory.json\n```\n\n"
        "Limits: bounded retrospective MLB July 7–13, 2025; MiLB July 10, 2025; historical MLB July 8–14, 2019. Publication and evidence freeze on September 5, 2026 are separate timestamps. No forecasts are audited.\n",
        encoding="utf-8",
    )


__all__ = ["ExplorerAuditError", "audit_explorer", "write_explorer_audit"]
