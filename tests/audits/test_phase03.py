import json
from pathlib import Path

import pytest

from baseball_app.explorer_audit import ExplorerAuditError, audit_explorer
from baseball_app.evidence import Verdict, check_gate

ROOT = Path(__file__).parents[2]
PLATFORM = ROOT / "var/mlb-platform"


def test_fresh_explorer_audit_traces_real_product_to_sources():
    report = audit_explorer(platform_root=PLATFORM)
    assert report["summary"]["organization_denominator"] == 30
    assert report["summary"]["original_boxscore_counts"] == report["summary"]["canonical_counts_by_pilot_organization"]
    assert report["summary"]["displayed_counts_by_pilot_organization"] == report["summary"]["canonical_counts_by_pilot_organization"]
    assert report["summary"]["api_counts_by_pilot_organization"] == report["summary"]["canonical_counts_by_pilot_organization"]
    assert report["summary"]["player_rate_checks"] > 0
    assert report["summary"]["metric_namespace_separation_checks"] == 3
    assert report["summary"]["explicit_missing_obp_rows"] > 0
    assert [x["role"] for x in report["source_inventory"]].count("diagnostic_probe") == 2


@pytest.mark.parametrize("attack", ["rate", "count"])
def test_semantic_audit_rejects_display_corruption(monkeypatch, attack):
    from baseball_app.read_service import AnalysisReadService
    original = AnalysisReadService.leaderboard
    def corrupted(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        if args and args[0] == "home_runs" and result["data"]:
            if attack == "rate":
                result["data"][0]["rates"]["avg"] = 999
                result["data"][0]["rates"]["slg"] = -7
            else:
                result["data"][0]["hits"] += 1
        return result
    monkeypatch.setattr(AnalysisReadService, "leaderboard", corrupted)
    with pytest.raises(ExplorerAuditError):
        audit_explorer(platform_root=PLATFORM)


@pytest.mark.parametrize("attack", ["stale-window", "omitted-organization", "missing-metric"])
def test_semantic_audit_rejects_valid_shape_product_corruption(monkeypatch, attack):
    from baseball_app.read_service import AnalysisReadService
    if attack == "omitted-organization":
        original = AnalysisReadService.organizations
        def corrupted(self, *args, **kwargs):
            result = original(self, *args, **kwargs); result["data"] = result["data"][:-1]; result["pagination"]["total"] -= 1; return result
        monkeypatch.setattr(AnalysisReadService, "organizations", corrupted)
    elif attack == "stale-window":
        original = AnalysisReadService.parks
        def corrupted(self, *args, **kwargs):
            result = original(self, *args, **kwargs); result["metadata"]["data_window"] = {**result["metadata"]["data_window"], "mlb_window": ["2025-07-01", "2025-07-06"]}; return result
        monkeypatch.setattr(AnalysisReadService, "parks", corrupted)
    else:
        original = AnalysisReadService.leaderboard
        def corrupted(self, *args, **kwargs):
            result = original(self, *args, **kwargs)
            if args and args[0] == "obp" and result["data"]: result["data"][0]["value"] = 0
            return result
        monkeypatch.setattr(AnalysisReadService, "leaderboard", corrupted)
    with pytest.raises(ExplorerAuditError):
        audit_explorer(platform_root=PLATFORM)


def test_saved_report_is_freshly_reproducible():
    saved = json.loads((ROOT / "reports/audits/phase03.json").read_text())
    assert audit_explorer(platform_root=PLATFORM) == saved


@pytest.mark.parametrize("attack", ["stale", "synthetic", "denominator", "omitted-org"])
def test_audit_rejects_required_release_attacks(tmp_path, attack):
    target = tmp_path / "platform"
    import shutil
    shutil.copytree(PLATFORM, target, symlinks=True)
    current = target / "publications/phase02/CURRENT.json"
    pointer = json.loads(current.read_text())
    release = target / "publications/phase02/releases" / pointer["release_id"]
    if attack == "stale":
        pointer["release_id"] = "data-pilot-stale"
        current.write_text(json.dumps(pointer))
    else:
        audit_path = release / "audit.json"
        audit = json.loads(audit_path.read_text())
        if attack == "synthetic": audit["provenance"] = "synthetic"
        elif attack == "denominator": audit["summary"]["expected_organization_count"] = 29
        else:
            identity_ref = next(x for x in json.loads((release / "manifest.json").read_text())["source_snapshot_manifests"] if x["kind"] == "identity_manifest")
            org_path = target / Path(identity_ref["path"]).parent / "organizations.json"
            organizations = json.loads(org_path.read_text()); org_path.write_text(json.dumps(organizations[:-1]))
        audit_path.write_text(json.dumps(audit))
    with pytest.raises(ExplorerAuditError):
        audit_explorer(platform_root=target)


def test_registered_real_gate_passes():
    result = check_gate("explorer", platform_root=PLATFORM, require_real=True)
    assert result.verdict is Verdict.PASS, result.issues
