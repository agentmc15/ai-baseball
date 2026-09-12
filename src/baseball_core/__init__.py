"""Shared contracts and boundary checks for the baseball platform."""

from .contracts import (
    CANONICAL_TABLES,
    TABLE_CONTRACTS,
    AvailabilityProvenance,
    CoverageRecord,
    EvidenceRecord,
    Missingness,
    PitchingWorkload,
)
from .layering import LayerViolation, validate_import_graph, validate_package_roots
from .paths import PLATFORM_ROOT_ENV, contained_path, resolve_platform_root
from .temporal import AsOfMode, eligible_at, label_is_mature, select_as_of

__all__ = [
    "AsOfMode",
    "AvailabilityProvenance",
    "CANONICAL_TABLES",
    "CoverageRecord",
    "EvidenceRecord",
    "LayerViolation",
    "Missingness",
    "PLATFORM_ROOT_ENV",
    "PitchingWorkload",
    "TABLE_CONTRACTS",
    "contained_path",
    "eligible_at",
    "label_is_mature",
    "resolve_platform_root",
    "select_as_of",
    "validate_import_graph",
    "validate_package_roots",
]
