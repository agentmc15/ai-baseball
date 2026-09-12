"""Offline T18 acquisition planning and restartable completion ledger."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from baseball_core.paths import contained_path
from baseball_core.storage import WriterLock


@dataclass(frozen=True)
class AcquisitionBatch:
    batch_id: str
    lane: str
    season: int
    state: str
    prerequisite: str | None = None
    month: int | None = None


def acquisition_worker(root: Path) -> WriterLock:
    """The shared process-local lock used across MLB, MiLB, and optional lanes."""
    return WriterLock(root, "t18_acquisition")


def validate_acquisition_config(repository_root: Path, config_path: Path) -> dict[str, Any]:
    """Validate T18's plan bindings; this is deliberately not a source registry."""
    value = json.loads(config_path.read_text(encoding="utf-8"))
    if value.get("task_id") != "T18" or value.get("schema_version") != "1.0.0":
        raise ValueError("invalid T18 acquisition plan")
    for path_key, hash_key in (("base_registry", "base_registry_sha256"),
                               ("historical_identity_config", "historical_identity_config_sha256")):
        path = contained_path(repository_root, value[path_key])
        if hashlib.sha256(path.read_bytes()).hexdigest() != value[hash_key]:
            raise ValueError(f"{path_key} hash differs from acquisition plan")
    if value.get("process_local_throttles", {}).get("global_acquisition_workers") != 1:
        raise ValueError("T18 acquisition plan must declare one global worker")
    return value


def build_acquisition_queue(*, first_season: int = 2010, last_season: int = 2025) -> tuple[AcquisitionBatch, ...]:
    """Describe all required annual work without opening a network connection."""
    if first_season > last_season:
        raise ValueError("acquisition season window is reversed")
    rows: list[AcquisitionBatch] = []
    for season in range(first_season, last_season + 1):
        for month in range(1, 13):
            rows.append(AcquisitionBatch(f"mlb-{season}-{month:02d}", "mlb_aggregates_events",
                                         season, "pending", month=month))
        if season == 2020:
            rows.append(AcquisitionBatch("milb-2020", "milb_aggregates", season,
                                         "structurally_unavailable", "cancelled_affiliated_season"))
        else:
            for month in range(1, 13):
                rows.append(AcquisitionBatch(f"milb-{season}-{month:02d}", "milb_aggregates",
                                             season, "pending", month=month))
    return tuple(rows)


def write_acquisition_ledger(root: Path, batches: Iterable[AcquisitionBatch], *, config_path: Path) -> Path:
    """Create or verify the immutable requested-work ledger; acquisition updates live elsewhere."""
    config = config_path.read_bytes()
    rows = [row.__dict__ for row in batches]
    payload: dict[str, Any] = {"schema_version": "1.0.0", "task_id": "T18",
        "network_side_effects": False, "source_config_sha256": hashlib.sha256(config).hexdigest(),
        "batches": rows,
        "annual_rollups": [{"lane": lane, "season": season,
            "completion_rule": ("structurally_unavailable" if lane == "milb_aggregates" and season == 2020
                                else "all_12_months_validated_then_deduplicated")}
            for lane in ("mlb_aggregates_events", "milb_aggregates")
            for season in range(2010, 2026)]}
    encoded = (json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode()
    target = contained_path(root, "training/acquisition/requested.v1.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and target.read_bytes() != encoded:
        raise FileExistsError("immutable T18 acquisition request ledger differs")
    target.write_bytes(encoded)
    return target
