"""Player, matchup, and season forecast contracts.

T17 deliberately contains evaluation machinery only.  Training and inference are
owned by later tasks.
"""

from .evaluation import (
    EvaluationArtifact,
    EvaluationDecision,
    EvaluationSpec,
    Preregistration,
    preregistration_sha256,
)

__all__ = [
    "EvaluationArtifact",
    "EvaluationDecision",
    "EvaluationSpec",
    "Preregistration",
    "preregistration_sha256",
]
