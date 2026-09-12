"""MLB descriptive analysis bound to accepted canonical snapshots."""

from baseball_core.descriptive import CanonicalAnalysisService


class MlbAnalysisService(CanonicalAnalysisService):
    def __init__(self, snapshot_dirs):
        super().__init__(snapshot_dirs, default_level="MLB")
