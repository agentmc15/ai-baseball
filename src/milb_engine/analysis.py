"""MiLB descriptive analysis bound to admitted levels in canonical snapshots."""

from baseball_core.descriptive import CanonicalAnalysisService


class MilbAnalysisService(CanonicalAnalysisService):
    def __init__(self, snapshot_dirs):
        super().__init__(snapshot_dirs)
