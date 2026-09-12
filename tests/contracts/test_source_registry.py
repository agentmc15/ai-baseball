from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from baseball_core.source_registry import SourceRegistryError, load_registry, validate_registry


ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "config" / "sources.yaml"
SCHEMA = ROOT / "schemas" / "source_registry.json"
EVIDENCE = ROOT / "tests" / "fixtures" / "sources" / "probe_evidence.json"


def _write_case(tmp_path: Path, registry: dict, evidence: dict | None = None) -> Path:
    config = tmp_path / "config"
    schemas = tmp_path / "schemas"
    fixtures = tmp_path / "tests" / "fixtures" / "sources"
    config.mkdir(parents=True)
    schemas.mkdir(parents=True)
    fixtures.mkdir(parents=True)
    (schemas / "source_registry.json").write_text(SCHEMA.read_text(encoding="utf-8"))
    (fixtures / "probe_evidence.json").write_text(
        json.dumps(evidence if evidence is not None else json.loads(EVIDENCE.read_text())),
        encoding="utf-8",
    )
    path = config / "sources.yaml"
    path.write_text(json.dumps(registry), encoding="utf-8")
    return path


def _source(registry: dict, source_id: str) -> dict:
    return next(source for source in registry["sources"] if source["id"] == source_id)


def test_registry_covers_plan_and_required_routes_with_saved_probes() -> None:
    registry = load_registry(REGISTRY)
    result = validate_registry(REGISTRY, require_probe_evidence=True)

    assert result.source_count == 13
    assert result.admitted_count == 8
    assert set(registry["planned_source_families"]) == {
        source["id"] for source in registry["sources"]
    }
    statsapi = _source(registry, "mlb_statsapi")
    assert statsapi["provides_required_routes"] == ["mlb_universal", "milb_universal"]
    assert "Retrosheet" in _source(registry, "retrosheet")["rights"]["attribution"]


def test_missing_endpoint_policy_is_rejected(tmp_path: Path) -> None:
    registry = copy.deepcopy(load_registry(REGISTRY))
    del _source(registry, "mlb_statsapi")["endpoints"][0]["policy"]
    path = _write_case(tmp_path, registry)

    with pytest.raises(SourceRegistryError, match="policy.*required"):
        validate_registry(path)


def test_unlimited_retries_are_rejected(tmp_path: Path) -> None:
    registry = copy.deepcopy(load_registry(REGISTRY))
    retry = _source(registry, "mlb_statsapi")["endpoints"][0]["policy"]["retry"]
    retry["max_attempts"] = 999
    path = _write_case(tmp_path, registry)

    with pytest.raises(SourceRegistryError, match="max_attempts|bounded at five"):
        validate_registry(path)


def test_unsupported_coverage_window_is_rejected(tmp_path: Path) -> None:
    registry = copy.deepcopy(load_registry(REGISTRY))
    coverage = _source(registry, "mlb_statsapi")["coverage"][0]
    coverage["earliest_tested_season"] = 2026
    coverage["latest_tested_season"] = 2010
    path = _write_case(tmp_path, registry)

    with pytest.raises(SourceRegistryError, match="unsupported coverage window"):
        validate_registry(path)


def test_false_exact_issue_timestamp_is_rejected(tmp_path: Path) -> None:
    registry = copy.deepcopy(load_registry(REGISTRY))
    publication = _source(registry, "baseball_savant_mlb")["publication_time"]
    publication["reliability"] = "exact_issue_time"
    publication["issue_time_proof"] = False
    path = _write_case(tmp_path, registry)

    with pytest.raises(SourceRegistryError, match="exact issue time asserted without proof"):
        validate_registry(path)


def test_required_probe_must_exist_and_be_successful(tmp_path: Path) -> None:
    registry = copy.deepcopy(load_registry(REGISTRY))
    evidence = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    evidence["probes"] = [
        probe for probe in evidence["probes"] if probe["id"] != "statsapi_sports"
    ]
    path = _write_case(tmp_path, registry, evidence)

    with pytest.raises(SourceRegistryError, match="statsapi_sports.*not found"):
        validate_registry(path, require_probe_evidence=True)


def test_deferred_or_excluded_source_cannot_be_enabled(tmp_path: Path) -> None:
    registry = copy.deepcopy(load_registry(REGISTRY))
    _source(registry, "sports_reference")["decision"]["enabled"] = True
    path = _write_case(tmp_path, registry)

    with pytest.raises(SourceRegistryError, match="cannot be enabled"):
        validate_registry(path)


def test_probe_from_another_source_cannot_support_required_route(tmp_path: Path) -> None:
    registry = copy.deepcopy(load_registry(REGISTRY))
    statsapi = _source(registry, "mlb_statsapi")
    statsapi["probe_ids"] = ["open_meteo_single_run"]
    statsapi["required_route_evidence"]["mlb_universal"]["probe_ids"] = [
        "open_meteo_single_run"
    ]
    path = _write_case(tmp_path, registry)

    with pytest.raises(SourceRegistryError, match="belongs to|matching successful probe"):
        validate_registry(path, require_probe_evidence=True)


def test_required_route_needs_real_endpoint_evidence(tmp_path: Path) -> None:
    registry = copy.deepcopy(load_registry(REGISTRY))
    _source(registry, "mlb_statsapi")["endpoints"] = []
    path = _write_case(tmp_path, registry)

    with pytest.raises(SourceRegistryError, match="no valid endpoint evidence"):
        validate_registry(path, require_probe_evidence=True)


def test_tested_bounds_and_levels_need_matching_probe_summary(tmp_path: Path) -> None:
    registry = copy.deepcopy(load_registry(REGISTRY))
    coverage = _source(registry, "mlb_statsapi")["coverage"][0]
    coverage["earliest_tested_season"] = 1900
    coverage["latest_tested_season"] = 2099
    coverage["levels"] = ["MLB", "invented-level"]
    path = _write_case(tmp_path, registry)

    with pytest.raises(SourceRegistryError, match="not supported by matching probe summaries"):
        validate_registry(path, require_probe_evidence=True)


def test_exact_issue_time_boolean_without_linked_evidence_is_rejected(tmp_path: Path) -> None:
    registry = copy.deepcopy(load_registry(REGISTRY))
    publication = _source(registry, "baseball_savant_mlb")["publication_time"]
    publication["reliability"] = "exact_issue_time"
    publication["issue_time_proof"] = True
    path = _write_case(tmp_path, registry)

    with pytest.raises(SourceRegistryError, match="exact issue time asserted without proof"):
        validate_registry(path, require_probe_evidence=True)


def test_all_zero_probe_digest_is_rejected(tmp_path: Path) -> None:
    registry = copy.deepcopy(load_registry(REGISTRY))
    evidence = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    next(probe for probe in evidence["probes"] if probe["id"] == "statsapi_sports")[
        "response"
    ]["sha256"] = "0" * 64
    path = _write_case(tmp_path, registry, evidence)

    with pytest.raises(SourceRegistryError, match="invalid response sha256|was not successful"):
        validate_registry(path, require_probe_evidence=True)


@pytest.mark.parametrize("malformed_probes", [{}, "wrong", [None]])
def test_malformed_probe_evidence_raises_registry_error(
    tmp_path: Path, malformed_probes: object
) -> None:
    registry = copy.deepcopy(load_registry(REGISTRY))
    evidence = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    evidence["probes"] = malformed_probes
    path = _write_case(tmp_path, registry, evidence)

    with pytest.raises(SourceRegistryError, match="probe evidence"):
        validate_registry(path, require_probe_evidence=True)


def test_all_denial_and_throttle_statuses_are_required(tmp_path: Path) -> None:
    registry = copy.deepcopy(load_registry(REGISTRY))
    policy = _source(registry, "mlb_statsapi")["endpoints"][0]["policy"]
    policy["stop_on_status"] = [401]
    path = _write_case(tmp_path, registry)

    with pytest.raises(SourceRegistryError, match="include 401, 403 and 429"):
        validate_registry(path)


@pytest.mark.parametrize(
    ("field", "value"),
    [("response", None), ("coverage_claims", [{"dataset": "mlb_universal"}])],
)
def test_malformed_probe_members_raise_registry_error(
    tmp_path: Path, field: str, value: object
) -> None:
    registry = copy.deepcopy(load_registry(REGISTRY))
    evidence = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    evidence["probes"][0][field] = value
    path = _write_case(tmp_path, registry, evidence)

    with pytest.raises(SourceRegistryError, match="probe statsapi_sports"):
        validate_registry(path, require_probe_evidence=True)


def test_schema_errors_do_not_crash_semantic_validation(tmp_path: Path) -> None:
    registry = copy.deepcopy(load_registry(REGISTRY))
    registry["sources"] = {"not": "an array"}
    path = _write_case(tmp_path, registry)

    with pytest.raises(SourceRegistryError, match="sources.*array"):
        validate_registry(path, require_probe_evidence=True)


@pytest.mark.parametrize("location", ["registry", "source_evidence"])
def test_invalid_checked_at_date_is_rejected(tmp_path: Path, location: str) -> None:
    registry = copy.deepcopy(load_registry(REGISTRY))
    if location == "registry":
        registry["checked_at"] = "2026-99-99"
    else:
        _source(registry, "mlb_statsapi")["evidence"][0]["checked_at"] = "not-a-date"
    path = _write_case(tmp_path, registry)

    with pytest.raises(SourceRegistryError, match="checked_at.*date"):
        validate_registry(path)
