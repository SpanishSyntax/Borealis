"""Multi-factor wallpaper scorer with signed tag vetoes, configurable OKLab axes, and AST formula."""

from __future__ import annotations

import logging
import math
import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from borealis.catalog.features import palette_distance
from borealis.catalog.store import CatalogEntry
from borealis.policy.intent import TargetIntent
from borealis.rules.evaluator import safe_eval_expr

logger = logging.getLogger("borealis.scorer")

DEFAULT_AXIS_WEIGHTS: Dict[str, float] = {
    "brightness": 0.38,
    "warmth": 0.28,
    "chroma": 0.18,
    "busyness": 0.16,
}


@dataclass
class ScoredCandidate:
    """Wallpaper entry with its composite match score and per-factor breakdown."""

    entry: CatalogEntry
    score: float
    breakdown: Dict[str, float] = field(default_factory=dict)


class WallpaperScorer:
    """Scores and samples catalog entries against a TargetIntent."""

    def __init__(
        self,
        visual_weight: float = 0.60,
        tag_weight: float = 0.25,
        palette_weight: float = 0.15,
        axis_weights: Optional[Dict[str, float]] = None,
        formula: Optional[str] = None,
        recency_half_life_sec: float = 3600.0,
        temperature: float = 0.12,
        top_k: int = 8,
        min_width: int = 0,
        min_height: int = 0,
        prefer_landscape: bool = False,
    ) -> None:
        self.visual_weight = float(visual_weight)
        self.tag_weight = float(tag_weight)
        self.palette_weight = float(palette_weight)

        raw_axes = dict(DEFAULT_AXIS_WEIGHTS)
        if isinstance(axis_weights, dict):
            for k in DEFAULT_AXIS_WEIGHTS:
                if k in axis_weights:
                    raw_axes[k] = max(0.0, float(axis_weights[k]))
        axis_sum = sum(raw_axes.values()) or 1.0
        self.axis_weights = {k: v / axis_sum for k, v in raw_axes.items()}

        self.formula = formula.strip() if isinstance(formula, str) and formula.strip() else None
        self.recency_half_life_sec = max(60.0, float(recency_half_life_sec))
        self.temperature = max(0.0, float(temperature))
        self.top_k = max(1, int(top_k))
        self.min_width = int(min_width)
        self.min_height = int(min_height)
        self.prefer_landscape = bool(prefer_landscape)

    def _filter_entries(
        self,
        entries: Sequence[CatalogEntry],
        intent: TargetIntent,
        exclude_path: Optional[Path] = None,
    ) -> List[CatalogEntry]:
        eligible: List[CatalogEntry] = []
        for e in entries:
            if e.excluded:
                continue
            if e.media_type == "video" and not intent.allow_video:
                continue
            if self.min_width > 0 and e.width > 0 and e.width < self.min_width:
                continue
            if self.min_height > 0 and e.height > 0 and e.height < self.min_height:
                continue
            eligible.append(e)

        if not eligible:
            eligible = [
                e
                for e in entries
                if not e.excluded and (intent.allow_video or e.media_type != "video")
            ]

        if exclude_path is not None and len(eligible) > 1:
            ex_resolved = exclude_path.resolve()
            without_last = [e for e in eligible if e.path.resolve() != ex_resolved]
            if without_last:
                eligible = without_last

        return eligible

    def score_entry(
        self,
        entry: CatalogEntry,
        intent: TargetIntent,
        now: float,
    ) -> ScoredCandidate:
        # 1. Visual OKLab proximity in [0, 1] using configurable axis weights
        d_bright = abs(entry.brightness - intent.brightness)
        d_warm = abs(entry.warmth - intent.warmth) / 2.0
        d_chroma = abs(entry.chroma - intent.chroma)
        d_busy = abs(entry.busyness - intent.busyness)
        visual_dist = (
            self.axis_weights["brightness"] * d_bright
            + self.axis_weights["warmth"] * d_warm
            + self.axis_weights["chroma"] * d_chroma
            + self.axis_weights["busyness"] * d_busy
        )
        visual_sim = max(0.0, 1.0 - visual_dist)

        # 2. Signed tag affinity in [-1, 1] with axis:value awareness
        # Scoped intent tags ('weather:rain') match exact scoped tags; bare tags ('rain') match either 'rain' or '*:rain'.
        tag_sim = 0.0
        if intent.tags and entry.tags:
            bare_values = {t.split(":", 1)[1] for t in entry.tags if ":" in t}
            pos_sum = 0.0
            neg_sum = 0.0
            for t, w in intent.tags.items():
                matched = (t in entry.tags) if ":" in t else (t in entry.tags or t in bare_values)
                if matched:
                    if w >= 0:
                        pos_sum += w
                    else:
                        neg_sum += w
            max_pos = max((w for w in intent.tags.values() if w > 0), default=1.0)
            max_neg = max((abs(w) for w in intent.tags.values() if w < 0), default=1.0)
            pos_norm = min(1.0, pos_sum / max(1.0, max_pos))
            neg_norm = max(-1.0, neg_sum / max(1.0, max_neg))
            tag_sim = max(-1.0, min(1.0, pos_norm + neg_norm))

        # 3. Palette proximity in [0, 1]
        if intent.palette and entry.palette:
            pal_sim = max(0.0, 1.0 - palette_distance(entry.palette, intent.palette))
            w_pal = self.palette_weight
        else:
            pal_sim = 0.5
            w_pal = 0.0

        # 4. Soft aspect preference & recency decay
        aspect_mod = 0.0
        if self.prefer_landscape and entry.aspect_ratio > 0:
            aspect_mod = 0.04 if entry.aspect_ratio >= 1.2 else -0.08

        recency_pen = 0.0
        if entry.last_shown_at > 0:
            age = max(0.0, now - entry.last_shown_at)
            recency_pen = 0.35 * math.exp(-age / self.recency_half_life_sec)

        weight_mult = max(0.1, min(5.0, entry.weight))

        # 5. Final score via user custom AST formula OR default normalized weighted combination
        final_score: Optional[float] = None
        if self.formula:
            env = {
                "math": math,
                "visual": visual_sim,
                "tags": tag_sim,
                "palette": pal_sim,
                "recency": recency_pen,
                "weight": weight_mult,
                "aspect": aspect_mod,
                "brightness": entry.brightness,
                "warmth": entry.warmth,
                "chroma": entry.chroma,
                "busyness": entry.busyness,
                "width": entry.width,
                "height": entry.height,
                "aspect_ratio": entry.aspect_ratio,
                "target_brightness": intent.brightness,
                "target_warmth": intent.warmth,
                "target_chroma": intent.chroma,
                "target_busyness": intent.busyness,
            }
            try:
                val = float(safe_eval_expr(self.formula, env))
                if math.isfinite(val):
                    final_score = max(0.0, val)
            except Exception as exc:
                logger.warning("Custom scoring formula failed (%s): %s", self.formula, exc)

        if final_score is None:
            w_sum = (self.visual_weight + self.tag_weight + w_pal) or 1.0
            w_vis = self.visual_weight / w_sum
            w_tag = self.tag_weight / w_sum
            w_p = w_pal / w_sum
            base_score = w_vis * visual_sim + w_tag * tag_sim + w_p * pal_sim
            final_score = max(0.0, (base_score + aspect_mod) * weight_mult - recency_pen)

        return ScoredCandidate(
            entry=entry,
            score=round(final_score, 4),
            breakdown={
                "visual": round(visual_sim, 3),
                "tags": round(tag_sim, 3),
                "palette": round(pal_sim, 3),
                "recency_penalty": round(recency_pen, 3),
                "weight": round(weight_mult, 2),
            },
        )

    def rank(
        self,
        entries: Sequence[CatalogEntry],
        intent: TargetIntent,
        exclude_path: Optional[Path] = None,
        now: Optional[float] = None,
    ) -> List[ScoredCandidate]:
        ts = time.time() if now is None else now
        eligible = self._filter_entries(entries, intent, exclude_path=exclude_path)
        scored = [self.score_entry(e, intent, ts) for e in eligible]
        scored.sort(key=lambda c: c.score, reverse=True)
        return scored

    def formula_display(self) -> str:
        """Human-readable formula string (custom expression or expanded default)."""
        if self.formula:
            return self.formula
        w_sum = self.visual_weight + self.tag_weight + self.palette_weight
        if w_sum <= 0:
            w_sum = 1.0
        wv = self.visual_weight / w_sum
        wt = self.tag_weight / w_sum
        wp = self.palette_weight / w_sum
        return f"({wv:.2f}·vis + {wt:.2f}·tag + {wp:.2f}·pal + aspect) × w - rec"

    def sampling_probabilities(
        self, ranked: Sequence[ScoredCandidate]
    ) -> Dict[Path, float]:
        """Exact softmax pick probabilities for the top-k pool."""
        if not ranked:
            return {}
        if self.temperature <= 0.0 or len(ranked) == 1:
            return {ranked[0].entry.path.resolve(): 1.0}
        pool = ranked[: self.top_k]
        max_s = pool[0].score
        raw = [math.exp((c.score - max_s) / self.temperature) for c in pool]
        total = sum(raw) or 1.0
        return {
            c.entry.path.resolve(): round(w / total, 4)
            for c, w in zip(pool, raw)
        }

    def select(
        self,
        entries: Sequence[CatalogEntry],
        intent: TargetIntent,
        exclude_path: Optional[Path] = None,
        deterministic: bool = False,
    ) -> Optional[ScoredCandidate]:
        ranked = self.rank(entries, intent, exclude_path=exclude_path)
        if not ranked:
            return None

        if deterministic or self.temperature <= 0.0 or len(ranked) == 1:
            return ranked[0]

        pool = ranked[: self.top_k]
        max_s = pool[0].score
        weights = [math.exp((c.score - max_s) / self.temperature) for c in pool]
        return random.choices(pool, weights=weights, k=1)[0]
