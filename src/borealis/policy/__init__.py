"""Policy layer: criterion groups, arbitration, continuous strategies, and customizable scorer."""

from borealis.policy.intent import (
    DEFAULT_GROUPS,
    GroupConfig,
    IntentContribution,
    IntentMerger,
    TargetIntent,
)
from borealis.policy.scorer import ScoredCandidate, WallpaperScorer
from borealis.policy.strategies import build_target_intent

__all__ = [
    "DEFAULT_GROUPS",
    "GroupConfig",
    "TargetIntent",
    "IntentContribution",
    "IntentMerger",
    "ScoredCandidate",
    "WallpaperScorer",
    "build_target_intent",
]
