from __future__ import annotations

import json
import hashlib
from datetime import datetime, timezone
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from baseball_core.contracts import (
    CANONICAL_TABLES,
    AvailabilityProvenance,
    CoverageRecord,
    EvidenceRecord,
    Missingness,
    PitchingWorkload,
    validate_unique_rows,
)


ROOT = Path(__file__).resolve().parents[2]


def _record(**changes: object) -> EvidenceRecord:
    values = {
        "record_id": "r1",
        "source_id": "mlb_statsapi",
        "source_revision": "v1",
        "payload_sha256": "a" * 64,
        "effective_at": datetime(2024, 5, 1, tzinfo=timezone.utc),
        "available_at": datetime(2024, 5, 2, tzinfo=timezone.utc),
        "retrieved_at": datetime(2024, 5, 3, tzinfo=timezone.utc),
        "availability_provenance": AvailabilityProvenance.EXACT_SOURCE_TIME,
        "metric": "plate_appearances",
        "value": 4,
        "unit": "count",
    }
    values.update(changes)
    return EvidenceRecord(**values)


def test_canonical_schema_names_and_document_are_frozen() -> None:
    schema = json.loads((ROOT / "schemas/canonical_contracts.json").read_text())
    instance = {
        "schema_version": "1.0.0",
        "tables": list(CANONICAL_TABLES),
        "evidence_fields": schema["properties"]["evidence_fields"]["const"],
        "missingness_states": [item.value for item in Missingness],
    }
    Draft202012Validator(schema).validate(instance)
    assert len(CANONICAL_TABLES) == 19


def test_t04_handoff_manifest_recomputes_artifact_hashes() -> None:
    evidence = json.loads((ROOT / "docs/evidence/t04_core_contracts.json").read_text())
    assert evidence["task_id"] == "T04"
    assert evidence["network_required"] is False
    assert evidence["expected_test_count"] == 40
    for artifact in evidence["artifacts"]:
        assert hashlib.sha256((ROOT / artifact["path"]).read_bytes()).hexdigest() == artifact["sha256"]


def test_evidence_rejects_naive_time_future_availability_and_unitless_values() -> None:
    with pytest.raises(ValidationError, match="timezone-aware"):
        _record(effective_at=datetime(2024, 5, 1))
    with pytest.raises(ValidationError, match="available_at cannot follow retrieved_at"):
        _record(available_at=datetime(2024, 5, 4, tzinfo=timezone.utc))
    with pytest.raises(ValidationError, match="explicit unit"):
        _record(unit=None)


def test_missing_is_not_zero_and_provider_metrics_remain_attributed() -> None:
    with pytest.raises(ValidationError, match="null value"):
        _record(value=0, missingness=Missingness.MISSING)
    with pytest.raises(ValidationError, match="numeric zero"):
        _record(value=1, missingness=Missingness.MEASURED_ZERO)
    with pytest.raises(ValidationError, match="provider metrics"):
        _record(provider_metric="xERA", method_version="local-1")
    assert _record(value=0, missingness=Missingness.MEASURED_ZERO).value == 0


def test_integer_outs_and_coverage_denominators() -> None:
    assert PitchingWorkload(outs=17, batters_faced=22).outs == 17
    assert PitchingWorkload(outs=1, batters_faced=0).outs == 1
    assert PitchingWorkload(outs=2, batters_faced=1).outs == 2
    with pytest.raises(ValidationError):
        PitchingWorkload(outs=5.2, batters_faced=22)
    with pytest.raises(ValidationError):
        PitchingWorkload(outs=True, batters_faced=22)
    with pytest.raises(ValidationError):
        PitchingWorkload(outs=-1, batters_faced=0)
    with pytest.raises(ValidationError, match="observed cannot exceed eligible"):
        CoverageRecord(source_id="s", season=2024, level="AAA", metric="ev", eligible=2, observed=3, missingness=Missingness.MISSING, lane="universal", lane_reason="uncovered")


def test_canonical_game_uniqueness_uses_source_ids_not_date_and_team() -> None:
    rows = [
        {"source_id": "mlb", "source_game_id": "doubleheader-1"},
        {"source_id": "mlb", "source_game_id": "doubleheader-2"},
    ]
    validate_unique_rows("game", rows)
    with pytest.raises(ValueError, match="duplicate game"):
        validate_unique_rows("game", rows + [dict(rows[0])])
