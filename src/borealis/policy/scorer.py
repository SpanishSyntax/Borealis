"""Dynamic multi-factor wallpaper scorer with active-factor renormalization, OKLab sharpness, and taste."""

from __future__ import annotations

import logging
import math
import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from borealis.catalog.features import palette_distance
from borealis.catalog.store import CatalogEntry
from borealis.policy.intent import TargetIntent
from borealis.rules.evaluator import safe_eval_expr

logger = logging.getLogger("borealis.scorer")

DEFAULT_AXIS_WEIGHTS: Dict[str, float] = {
    "brightness": 0.34,
    "warmth": 0.25,
    "chroma": 0.16,
    "busyness": 0.14,
    "contrast": 0.11,
}


@dataclass
class ScoredCandidate:
    """Wallpaper entry with its composite match score and per-factor breakdown."""

    entry: CatalogEntry
    score: float
    breakdown: Dict[str, float] = field(default_factory=dict)


class WallpaperScorer:
    """Scores and samples catalog entries against a TargetIntent with dynamic active factors."""

    def __init__(
        self,
        visual_weight: float = 0.50,
        tag_weight: float = 0.25,
        palette_weight: float = 0.15,
        taste_weight: float = 0.10,
        axis_weights: Optional[Dict[str, float]] = None,
        formula: Optional[str] = None,
        dynamic_weights: bool = True,
        visual_sharpness: float = 1.8,
        recency_half_life_sec: float = 3600.0,
        temperature: float = 0.12,
        top_k: int = 8,
        min_width: int = 0,
        min_height: int = 0,
        prefer_landscape: bool = False,
    ) -> None:
        self.visual_weight = max(0.0, float(visual_weight))
        self.tag_weight = max(0.0, float(tag_weight))
        self.palette_weight = max(0.0, float(palette_weight))
        self.taste_weight = max(0.0, float(taste_weight))
        self.dynamic_weights = bool(dynamic_weights)
        self.visual_sharpness = max(0.5, float(visual_sharpness))

        raw_axes = dict(DEFAULT_AXIS_WEIGHTS)
        if isinstance(axis_weights, dict):
            # If user supplied explicit weights for the classic 4 axes without contrast, keep contrast proportional or 0
            for k in DEFAULT_AXIS_WEIGHTS:
                if k in axis_weights:
                    raw_axes[k] = max(0.0, float(axis_weights[k]))
                elif k == "contrast" and any(ax in axis_weights for ax in ("brightness", "warmth", "chroma", "busyness")):
                    raw_axes[k] = 0.0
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

    def resolve_active_weights(
        self,
        entries: Sequence[CatalogEntry],
        intent: TargetIntent,
    ) -> Tuple[Dict[str, float], Dict[str, bool]]:
        """Determine which scoring factors are active for this run and renormalize weights to 1.0."""
        has_catalog_tags = any(bool(e.tags) for e in entries)
        has_catalog_palettes = any(bool(e.palette) for e in entries)

        active: Dict[str, bool] = {
            "visual": self.visual_weight > 0.0,
            "tags": self.tag_weight > 0.0 and bool(intent.tags) and (has_catalog_tags or not self.dynamic_weights),
            "palette": self.palette_weight > 0.0 and bool(intent.palette) and has_catalog_palettes,
            "taste": self.taste_weight > 0.0 and bool(intent.taste.get("has_signal")),
        }

        raw = {
            "visual": self.visual_weight if active["visual"] else 0.0,
            "tags": self.tag_weight if active["tags"] else 0.0,
            "palette": self.palette_weight if active["palette"] else 0.0,
            "taste": self.taste_weight if active["taste"] else 0.0,
        }

        total = sum(raw.values())
        if total <= 0.0:
            return ({"visual": 1.0, "tags": 0.0, "palette": 0.0, "taste": 0.0}, active)

        eff = {k: v / total for k, v in raw.items()}
        return eff, active

    @staticmethod
    def _score_taste(entry: CatalogEntry, intent: TargetIntent) -> float:
        """Return entry's taste affinity in [0.0, 1.0] (0.5 = neutral, >0.5 liked, <0.5 skipped)."""
        taste = intent.taste
        if not taste or not taste.get("has_signal"):
            return 0.5

        item_affs = taste.get("item_affinities") or {}
        artist_affs = taste.get("artist_affinities") or {}
        tag_affs = taste.get("tag_affinities") or {}

        p_str = str(entry.path.resolve())
        signal = 0.0
        w_sum = 0.0

        if p_str in item_affs:
            signal += 0.55 * float(item_affs[p_str])
            w_sum += 0.55

        if entry.artist:
            akey = entry.artist.strip().lower()
            if akey in artist_affs:
                signal += 0.25 * float(artist_affs[akey])
                w_sum += 0.25

        if entry.tags and tag_affs:
            matched_t = [float(tag_affs[t]) for t in entry.tags if t in tag_affs]
            if matched_t:
                signal += 0.20 * (sum(matched_t) / len(matched_t))
                w_sum += 0.20

        if w_sum <= 0.0:
            return 0.5

        # Dampened combination mapped from [-1, +1] -> [0.0, 1.0]
        # Scale by partial coverage so a lone weak tag hit doesn't saturate at 1.0
        combined = signal / max(0.55, w_sum)
        return max(0.0, min(1.0, 0.5 + 0.5 * combined))

    def score_entry(
        self,
        entry: CatalogEntry,
        intent: TargetIntent,
        now: float,
        effective_weights: Optional[Dict[str, float]] = None,
    ) -> ScoredCandidate:
        # 1. Visual OKLab proximity in [0, 1] using configurable axis weights + sharpness
        d_bright = abs(entry.brightness - intent.brightness)
        d_warm = abs(entry.warmth - intent.warmth) / 2.0
        d_chroma = abs(entry.chroma - intent.chroma)
        d_busy = abs(entry.busyness - intent.busyness)

        ax = self.axis_weights
        if intent.contrast is not None and ax.get("contrast", 0.0) > 0.0:
            d_contrast = abs(entry.contrast - intent.contrast)
            visual_dist = (
                ax["brightness"] * d_bright
                + ax["warmth"] * d_warm
                + ax["chroma"] * d_chroma
                + ax["busyness"] * d_busy
                + ax["contrast"] * d_contrast
            )
        else:
            sub_sum = (ax["brightness"] + ax["warmth"] + ax["chroma"] + ax["busyness"]) or 1.0
            visual_dist = (
                ax["brightness"] * d_bright
                + ax["warmth"] * d_warm
                + ax["chroma"] * d_chroma
                + ax["busyness"] * d_busy
            ) / sub_sum

        linear_sim = max(0.0, 1.0 - visual_dist)
        visual_sim = linear_sim ** self.visual_sharpness

        # 2. Signed tag affinity in [-1, 1] with axis:value awareness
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
        else:
            pal_sim = 0.5

        # 4. Implicit DB taste affinity in [0, 1]
        taste_sim = self._score_taste(entry, intent)

        # 5. Soft aspect preference & recency decay
        aspect_mod = 0.0
        if self.prefer_landscape and entry.aspect_ratio > 0:
            aspect_mod = 0.04 if entry.aspect_ratio >= 1.2 else -0.08

        recency_pen = 0.0
        if entry.last_shown_at > 0:
            age = max(0.0, now - entry.last_shown_at)
            recency_pen = 0.35 * math.exp(-age / self.recency_half_life_sec)

        weight_mult = max(0.1, min(5.0, entry.weight))

        # 6. Final score via user custom AST formula OR dynamic active-factor weighted sum
        final_score: Optional[float] = None
        if self.formula:
            env = {
                "math": math,
                "visual": visual_sim,
                "tags": tag_sim,
                "palette": pal_sim,
                "taste": taste_sim,
                "recency": recency_pen,
                "weight": weight_mult,
                "aspect": aspect_mod,
                "brightness": entry.brightness,
                "warmth": entry.warmth,
                "chroma": entry.chroma,
                "busyness": entry.busyness,
                "contrast": entry.contrast,
                "width": entry.width,
                "height": entry.height,
                "aspect_ratio": entry.aspect_ratio,
                "target_brightness": intent.brightness,
                "target_warmth": intent.warmth,
                "target_chroma": intent.chroma,
                "target_busyness": intent.busyness,
                "target_contrast": intent.contrast if intent.contrast is not None else 0.4,
            }
            try:
                val = float(safe_eval_expr(self.formula, env))
                if math.isfinite(val):
                    final_score = max(0.0, val)
            except Exception as exc:
                logger.warning("Custom scoring formula failed (%s): %s", self.formula, exc)

        if final_score is None:
            if effective_weights is None:
                eff, _ = self.resolve_active_weights([entry], intent)
            else:
                eff = effective_weights
            base_score = (
                eff["visual"] * visual_sim
                + eff["tags"] * tag_sim
                + eff["palette"] * pal_sim
                + eff["taste"] * taste_sim
            )
            final_score = max(0.0, (base_score + aspect_mod) * weight_mult - recency_pen)

        return ScoredCandidate(
            entry=entry,
            score=round(final_score, 4),
            breakdown={
                "visual": round(visual_sim, 3),
                "tags": round(tag_sim, 3),
                "palette": round(pal_sim, 3),
                "taste": round(taste_sim, 3),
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
        eff_weights, _ = self.resolve_active_weights(eligible, intent)
        scored = [self.score_entry(e, intent, ts, effective_weights=eff_weights) for e in eligible]
        scored.sort(key=lambda c: c.score, reverse=True)
        return scored

    def formula_display(
        self, effective_weights: Optional[Dict[str, float]] = None
    ) -> str:
        """Human-readable formula string reflecting live active factor weights."""
        if self.formula:
            return self.formula
        if effective_weights is None:
            total = (
                self.visual_weight
                + self.tag_weight
                + self.palette_weight
                + self.taste_weight
            ) or 1.0
            eff = {
                "visual": self.visual_weight / total,
                "tags": self.tag_weight / total,
                "palette": self.palette_weight / total,
                "taste": self.taste_weight / total,
            }
        else:
            eff = effective_weights

        labels = [
            ("visual", "Visual"),
            ("tags", "Tags"),
            ("palette", "Palette"),
            ("taste", "Taste"),
        ]
        terms = [
            f"{round(eff[k] * 100)}% {name}"
            for k, name in labels
            if eff.get(k, 0.0) > 1e-4
        ]
        if not terms:
            terms = ["100% Visual"]
        return " + ".join(terms)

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
