"""TargetIntent, criterion groups, arbitration modes (blend/priority/clamp), and signed tags."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple


@dataclass
class GroupConfig:
    """Named criterion group with weight and intra-group arbitration strategy."""

    name: str
    members: List[str] = field(default_factory=list)
    weight: float = 1.0
    arbitration: str = "blend"  # "blend" | "priority" | "clamp"


DEFAULT_GROUPS: Dict[str, GroupConfig] = {
    "environment": GroupConfig(
        name="environment",
        members=["solar", "weather", "air_quality", "space", "lunar", "calendar"],
        weight=1.0,
        arbitration="blend",
    ),
    "appearance": GroupConfig(
        name="appearance",
        members=["theme"],
        weight=0.55,
        arbitration="blend",
    ),
    "context": GroupConfig(
        name="context",
        members=["desktop", "audio", "music"],
        weight=0.85,
        arbitration="priority",
    ),
    "wellbeing": GroupConfig(
        name="wellbeing",
        members=["system"],
        weight=1.0,
        arbitration="clamp",
    ),
}


@dataclass
class IntentContribution:
    """Single weighted preference vector or constraint emitted by a plugin or rule."""

    source: str
    plugin: str = ""
    priority: int = 50
    weight: float = 1.0
    mood: Optional[str] = None
    reason: Optional[str] = None
    brightness: Optional[float] = None  # 0.0 .. 1.0
    warmth: Optional[float] = None  # -1.0 .. +1.0
    chroma: Optional[float] = None  # 0.0 .. 1.0
    busyness: Optional[float] = None  # 0.0 .. 1.0
    contrast: Optional[float] = None  # 0.0 .. 1.0
    # Optional hard bounds (applied via feasible-box projection)
    min_brightness: Optional[float] = None
    max_brightness: Optional[float] = None
    max_busyness: Optional[float] = None
    max_chroma: Optional[float] = None
    palette: List[str] = field(default_factory=list)
    # Signed tag weights: positive boosts, negative suppresses/vetoes
    tags: Dict[str, float] = field(default_factory=dict)
    pause: bool = False
    allow_video: bool = True


@dataclass
class TargetIntent:
    """Merged & projected wallpaper selection intent consumed by WallpaperScorer."""

    mood: str = "daylight"
    policy: str = "adaptive"
    reason: str = "default"
    brightness: float = 0.5
    warmth: float = 0.0
    chroma: float = 0.4
    busyness: float = 0.45
    contrast: Optional[float] = None
    palette: List[str] = field(default_factory=list)
    tags: Dict[str, float] = field(default_factory=dict)
    taste: Dict[str, Any] = field(default_factory=dict)
    pause: bool = False
    allow_video: bool = True
    contributors: List[str] = field(default_factory=list)
    active_plugins: List[str] = field(default_factory=list)
    signal_log: List[Dict[str, Any]] = field(default_factory=list)
    bounds: Dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, object]:
        out: Dict[str, object] = {
            "mood": self.mood,
            "policy": self.policy,
            "reason": self.reason,
            "brightness": round(self.brightness, 3),
            "warmth": round(self.warmth, 3),
            "chroma": round(self.chroma, 3),
            "busyness": round(self.busyness, 3),
            "palette": list(self.palette),
            "tags": {k: round(v, 3) for k, v in self.tags.items()},
            "pause": self.pause,
            "allow_video": self.allow_video,
            "contributors": list(self.contributors),
            "active_plugins": list(self.active_plugins),
            "signal_log": list(self.signal_log),
            "bounds": {k: round(v, 3) for k, v in self.bounds.items()},
        }
        if self.contrast is not None:
            out["contrast"] = round(self.contrast, 3)
        if self.taste.get("has_signal"):
            out["taste_observations"] = int(self.taste.get("observations", 0))
        return out


class IntentMerger:
    """Two-stage intent arbiter: intra-group arbitration + inter-group merge + bound clamping."""

    @staticmethod
    def _weighted_axis(
        contribs: Sequence[IntentContribution], attr: str, default: Optional[float]
    ) -> Optional[float]:
        num = 0.0
        den = 0.0
        for c in contribs:
            val = getattr(c, attr)
            if val is not None and c.weight > 0:
                num += float(val) * c.weight
                den += c.weight
        return (num / den) if den > 0 else default

    @staticmethod
    def _merge_tags(contribs: Sequence[IntentContribution]) -> Dict[str, float]:
        merged: Dict[str, float] = {}
        for c in contribs:
            scale = max(0.1, c.weight)
            for tag, tw in c.tags.items():
                key = tag.strip().lower()
                if not key:
                    continue
                val = merged.get(key, 0.0) + float(tw) * scale
                merged[key] = max(-2.0, min(2.0, val))
        # Drop near-zero canceled tags
        return {k: v for k, v in merged.items() if abs(v) >= 0.05}

    @staticmethod
    def _merge_palette(contribs: Sequence[IntentContribution]) -> List[str]:
        palette: List[str] = []
        seen = set()
        for c in contribs:
            for hx in c.palette:
                norm = hx.strip().lower()
                if norm and norm not in seen:
                    seen.add(norm)
                    palette.append(norm)
        return palette[:6]

    @classmethod
    def _arbitrate_group(
        cls,
        group: GroupConfig,
        members: Sequence[IntentContribution],
    ) -> Tuple[Optional[IntentContribution], Dict[str, float]]:
        """Arbitrate contributions within a single criterion group."""
        ordered = sorted(members, key=lambda c: c.priority, reverse=True)
        pause = any(c.pause for c in ordered)
        allow_video = all(c.allow_video for c in ordered)

        # Collect any explicit hard bounds from group members
        bounds: Dict[str, float] = {}
        for c in ordered:
            if c.min_brightness is not None:
                bounds["min_brightness"] = max(
                    bounds.get("min_brightness", 0.0), float(c.min_brightness)
                )
            if c.max_brightness is not None:
                bounds["max_brightness"] = min(
                    bounds.get("max_brightness", 1.0), float(c.max_brightness)
                )
            if c.max_busyness is not None:
                bounds["max_busyness"] = min(
                    bounds.get("max_busyness", 1.0), float(c.max_busyness)
                )
            if c.max_chroma is not None:
                bounds["max_chroma"] = min(
                    bounds.get("max_chroma", 1.0), float(c.max_chroma)
                )

        arb = (group.arbitration or "blend").lower()

        if arb == "clamp":
            # Clamp groups enforce box constraints from member values + pass through signed tags/vetoes
            for c in ordered:
                if c.brightness is not None:
                    bounds["max_brightness"] = min(
                        bounds.get("max_brightness", 1.0), float(c.brightness)
                    )
                if c.busyness is not None:
                    bounds["max_busyness"] = min(
                        bounds.get("max_busyness", 1.0), float(c.busyness)
                    )
                if c.chroma is not None:
                    bounds["max_chroma"] = min(
                        bounds.get("max_chroma", 1.0), float(c.chroma)
                    )
            # Only warmth / tags / guards flow into the blend stage; brightness/busy/chroma act as clamps
            warmth = cls._weighted_axis(ordered, "warmth", None)
            tags = cls._merge_tags(ordered)
            clamp_contrib = IntentContribution(
                source=f"group:{group.name}(clamp)",
                priority=ordered[0].priority,
                weight=group.weight * 0.4,
                warmth=warmth,
                tags=tags,
                pause=pause,
                allow_video=allow_video,
            )
            return clamp_contrib, bounds

        if arb == "priority":
            # Highest-priority active non-guard member wins the group's axes & tags
            active = [
                c
                for c in ordered
                if (
                    c.brightness is not None
                    or c.warmth is not None
                    or c.chroma is not None
                    or c.busyness is not None
                    or c.contrast is not None
                    or c.tags
                    or c.palette
                )
            ]
            if not active:
                return (
                    IntentContribution(
                        source=f"group:{group.name}(priority)",
                        priority=ordered[0].priority,
                        weight=0.0,
                        pause=pause,
                        allow_video=allow_video,
                    ),
                    bounds,
                )
            winner = active[0]
            return (
                IntentContribution(
                    source=f"group:{group.name}->{winner.source}",
                    priority=winner.priority,
                    weight=winner.weight * group.weight,
                    mood=winner.mood,
                    reason=winner.reason,
                    brightness=winner.brightness,
                    warmth=winner.warmth,
                    chroma=winner.chroma,
                    busyness=winner.busyness,
                    contrast=winner.contrast,
                    palette=list(winner.palette),
                    tags=dict(winner.tags),
                    pause=pause,
                    allow_video=allow_video,
                ),
                bounds,
            )

        # Default: "blend" (weighted average across group members)
        mood_winner = next((c for c in ordered if c.mood), None)
        grp_reason = (
            mood_winner.reason
            if (mood_winner and mood_winner.reason)
            else next((c.reason for c in ordered if c.reason), None)
        )
        return (
            IntentContribution(
                source=f"group:{group.name}",
                priority=ordered[0].priority,
                weight=group.weight,
                mood=mood_winner.mood if mood_winner else None,
                reason=grp_reason,
                brightness=cls._weighted_axis(ordered, "brightness", None),
                warmth=cls._weighted_axis(ordered, "warmth", None),
                chroma=cls._weighted_axis(ordered, "chroma", None),
                busyness=cls._weighted_axis(ordered, "busyness", None),
                contrast=cls._weighted_axis(ordered, "contrast", None),
                palette=cls._merge_palette(ordered),
                tags=cls._merge_tags(ordered),
                pause=pause,
                allow_video=allow_video,
            ),
            bounds,
        )

    @classmethod
    def merge(
        cls,
        contributions: Sequence[IntentContribution],
        policy_name: str = "adaptive",
        groups: Optional[Dict[str, GroupConfig]] = None,
    ) -> TargetIntent:
        if not contributions:
            return TargetIntent(policy=policy_name)

        active_groups = groups if groups is not None else DEFAULT_GROUPS

        # Map plugin -> group name
        plugin_to_group: Dict[str, str] = {}
        for gname, gcfg in active_groups.items():
            for m in gcfg.members:
                plugin_to_group[m.strip().lower()] = gname

        grouped_buckets: Dict[str, List[IntentContribution]] = {}
        ungrouped: List[IntentContribution] = []
        global_bounds: Dict[str, float] = {}

        for c in contributions:
            # Explicit bounds on any contribution always apply
            if c.min_brightness is not None:
                global_bounds["min_brightness"] = max(
                    global_bounds.get("min_brightness", 0.0), float(c.min_brightness)
                )
            if c.max_brightness is not None:
                global_bounds["max_brightness"] = min(
                    global_bounds.get("max_brightness", 1.0), float(c.max_brightness)
                )
            if c.max_busyness is not None:
                global_bounds["max_busyness"] = min(
                    global_bounds.get("max_busyness", 1.0), float(c.max_busyness)
                )
            if c.max_chroma is not None:
                global_bounds["max_chroma"] = min(
                    global_bounds.get("max_chroma", 1.0), float(c.max_chroma)
                )

            gname = plugin_to_group.get(c.plugin.lower()) if c.plugin else None
            if gname:
                grouped_buckets.setdefault(gname, []).append(c)
            else:
                ungrouped.append(c)

        stage2: List[IntentContribution] = list(ungrouped)
        for gname, members in grouped_buckets.items():
            gcfg = active_groups[gname]
            arb_contrib, g_bounds = cls._arbitrate_group(gcfg, members)
            for k, v in g_bounds.items():
                if k == "min_brightness":
                    global_bounds[k] = max(global_bounds.get(k, 0.0), v)
                else:
                    global_bounds[k] = min(global_bounds.get(k, 1.0), v)
            if arb_contrib is not None:
                stage2.append(arb_contrib)

        ordered = sorted(stage2, key=lambda c: c.priority, reverse=True)
        mood_winner = next((c for c in ordered if c.mood), None)
        mood = mood_winner.mood if mood_winner and mood_winner.mood else "daylight"
        reason = (
            mood_winner.reason
            if (mood_winner and mood_winner.reason)
            else next((c.reason for c in ordered if c.reason), f"policy:{policy_name}")
        )

        brightness = cls._weighted_axis(ordered, "brightness", 0.5)
        warmth = cls._weighted_axis(ordered, "warmth", 0.0)
        chroma = cls._weighted_axis(ordered, "chroma", 0.4)
        busyness = cls._weighted_axis(ordered, "busyness", 0.45)
        contrast = cls._weighted_axis(ordered, "contrast", None)

        assert brightness is not None and warmth is not None
        assert chroma is not None and busyness is not None

        # Project final vector into feasible constraint box
        min_b = global_bounds.get("min_brightness", 0.0)
        max_b = global_bounds.get("max_brightness", 1.0)
        if min_b <= max_b:
            brightness = max(min_b, min(max_b, brightness))
        else:
            brightness = max(0.0, min(max_b, brightness))

        busyness = max(0.0, min(global_bounds.get("max_busyness", 1.0), busyness))
        chroma = max(0.0, min(global_bounds.get("max_chroma", 1.0), chroma))
        warmth = max(-1.0, min(1.0, warmth))
        if contrast is not None:
            contrast = max(0.0, min(1.0, contrast))

        voted_plugins: List[str] = []
        signal_log: List[Dict[str, Any]] = []
        for c in contributions:
            if c.plugin and c.plugin not in voted_plugins:
                voted_plugins.append(c.plugin)
            gname = plugin_to_group.get(c.plugin.lower()) if c.plugin else "policy"
            effects: List[str] = []
            if c.brightness is not None:
                effects.append(f"Bright {c.brightness:.2f}")
            if c.warmth is not None:
                effects.append(f"Warm {c.warmth:+.2f}")
            if c.chroma is not None:
                effects.append(f"Color {c.chroma:.2f}")
            if c.busyness is not None:
                effects.append(f"Detail {c.busyness:.2f}")
            if c.contrast is not None:
                effects.append(f"Contrast {c.contrast:.2f}")
            if c.max_brightness is not None:
                effects.append(f"Max Bright {c.max_brightness:.2f}")
            if c.min_brightness is not None:
                effects.append(f"Min Bright {c.min_brightness:.2f}")
            if c.max_busyness is not None:
                effects.append(f"Max Detail {c.max_busyness:.2f}")
            if c.palette:
                effects.append(f"Palette ({len(c.palette)} colors)")
            if c.tags:
                pos = [k for k, v in sorted(c.tags.items(), key=lambda kv: -kv[1]) if v > 0][:3]
                neg = [k for k, v in sorted(c.tags.items(), key=lambda kv: kv[1]) if v < 0][:2]
                tag_bits = [f"+{t}" for t in pos] + [f"-{t}" for t in neg]
                if tag_bits:
                    effects.append(" ".join(tag_bits))
            if c.pause:
                effects.append("Pause rotation")
            if not c.allow_video:
                effects.append("Disable video")

            signal_log.append(
                {
                    "source": c.source,
                    "plugin": c.plugin or "policy",
                    "group": gname or "policy",
                    "reason": c.reason or c.mood or c.source,
                    "effects": ", ".join(effects) if effects else "—",
                }
            )

        return TargetIntent(
            mood=mood,
            policy=policy_name,
            reason=reason,
            brightness=brightness,
            warmth=warmth,
            chroma=chroma,
            busyness=busyness,
            contrast=contrast,
            palette=cls._merge_palette(ordered),
            tags=cls._merge_tags(ordered),
            pause=any(c.pause for c in ordered),
            allow_video=all(c.allow_video for c in ordered),
            contributors=[c.source for c in ordered],
            active_plugins=voted_plugins,
            signal_log=signal_log,
            bounds=global_bounds,
        )
