from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker


def test_licensed_optional_import_schema_requires_version_grain_and_proof_clocks() -> None:
    schema = json.loads(Path("schemas/licensed_optional_import_manifest_v1.json").read_text())
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    value = {
        "provider": "Example", "source_id": "example", "source_product": "issued_projection",
        "provider_version": "2026-01", "artifact_type": "projection_snapshot",
        "snapshot_at": "2026-01-02T00:00:00Z", "issue_at": "2026-01-01T00:00:00Z",
        "issue_time_proof": {"proof_type": "archived_provider_release", "evidence_sha256": "a" * 64,
                             "source_observed_at": "2026-01-01T00:00:00Z", "verified_at": "2026-01-01T01:00:00Z"},
        "permitted_use": "local research", "payload_sha256": "b" * 64,
        "metric_namespace": "example.projection.v1", "provider_definition": "Example forecast",
        "row_grain": "player-season-vintage", "primary_key": ["player_id", "season", "vintage"],
        "required_columns": ["player_id", "season", "vintage", "value"],
        "reconstruction_flags": [],
    }
    assert list(validator.iter_errors(value)) == []
    del value["provider_version"]
    assert any(error.validator == "required" for error in validator.iter_errors(value))
