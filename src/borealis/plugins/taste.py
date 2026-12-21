"""Implicit taste & dwell-time feedback learner backed by Borealis SQLite history."""

from __future__ import annotations

import math
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Optional

from borealis.plugins.base import SignalPlugin

if TYPE_CHECKING:
    from borealis.catalog.store import CatalogStore


class TastePlugin(SignalPlugin):
    """Infers wallpaper, artist, tag, and visual preferences from SQLite history & pins."""

    name = "taste"
    description = "Implicit dwell-time, pin, and quick-skip preference learner from catalog.db"
    affects = ["Taste Score (Item, Artist & Tag Affinity)"]
    default_ttl = 60
    capabilities = [
        "has_signal",
        "observations",
        "keep_events",
        "skip_events",
        "pin_events",
        "item_affinities",
        "artist_affinities",
        "tag_affinities",
        "preferred_vector",
    ]
    network = False

    def __init__(
        self,
        store: Optional["CatalogStore"] = None,
        ttl: Optional[int] = None,
        enabled: bool = True,
        options: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(ttl=ttl, enabled=enabled, options=options)
        self.store = store

    def fetch(self, context: Dict[str, Any]) -> Dict[str, Any]:
        if self.store is None:
            return {
                "has_signal": False,
                "observations": 0,
                "keep_events": 0,
                "skip_events": 0,
                "pin_events": 0,
                "item_affinities": {},
                "artist_affinities": {},
                "tag_affinities": {},
                "preferred_vector": {},
                "online": False,
            }

        keep_sec = float(self.options.get("keep_seconds", 420.0))
        skip_sec = float(self.options.get("skip_seconds", 90.0))
        half_life_days = max(1.0, float(self.options.get("half_life_days", 14.0)))
        half_life_sec = half_life_days * 86400.0
        min_obs = max(1, int(self.options.get("min_observations", 2)))
        max_hist = max(20, int(self.options.get("max_history", 250)))

        # Chronological history (oldest -> newest)
        recent = list(reversed(self.store.recent_history(limit=max_hist)))
        entries = self.store.list_entries()
        by_path = {str(e.path.resolve()): e for e in entries}
        pinned_raw = self.store.get_state("pinned_path")
        pinned_res = str(Path(str(pinned_raw)).expanduser().resolve()) if pinned_raw else None

        now = time.time()
        item_raw: Dict[str, float] = {}
        artist_raw: Dict[str, float] = {}
        artist_counts: Dict[str, int] = {}
        tag_raw: Dict[str, float] = {}
        tag_counts: Dict[str, int] = {}

        # Positive weighted OKLab centroid
        vec_num = {"brightness": 0.0, "warmth": 0.0, "chroma": 0.0, "busyness": 0.0}
        vec_den = 0.0

        keep_events = 0
        skip_events = 0
        pin_events = 0
        observations = 0

        def _record(path_str: str, weight: float, age_sec: float) -> None:
            nonlocal vec_den
            decay = math.exp(-max(0.0, age_sec) / half_life_sec)
            val = weight * decay
            item_raw[path_str] = item_raw.get(path_str, 0.0) + val

            entry = by_path.get(path_str)
            if entry is None:
                return

            if entry.artist:
                akey = entry.artist.strip().lower()
                if akey:
                    artist_raw[akey] = artist_raw.get(akey, 0.0) + val
                    artist_counts[akey] = artist_counts.get(akey, 0) + 1

            for t in entry.tags:
                tkey = t.strip().lower()
                if tkey:
                    tag_raw[tkey] = tag_raw.get(tkey, 0.0) + val * 0.7
                    tag_counts[tkey] = tag_counts.get(tkey, 0) + 1

            if val > 0:
                vec_num["brightness"] += entry.brightness * val
                vec_num["warmth"] += entry.warmth * val
                vec_num["chroma"] += entry.chroma * val
                vec_num["busyness"] += entry.busyness * val
                vec_den += val

        for idx, row in enumerate(recent):
            p_str = str(row.get("path", ""))
            if not p_str:
                continue
            shown_at = float(row.get("shown_at", 0.0) or 0.0)
            policy = str(row.get("policy", "")).lower()
            age_sec = max(0.0, now - shown_at)

            if idx + 1 < len(recent):
                next_ts = float(recent[idx + 1].get("shown_at", shown_at) or shown_at)
                dwell = max(0.0, next_ts - shown_at)
            else:
                dwell = max(0.0, now - shown_at)

            if policy == "manual" and dwell >= 120.0:
                _record(p_str, 0.9, age_sec)
                keep_events += 1
                observations += 1
            elif dwell >= keep_sec:
                _record(p_str, 0.55, age_sec)
                keep_events += 1
                observations += 1
            elif idx + 1 < len(recent) and dwell < skip_sec:
                # Only treat as a quick-skip if another wallpaper replaced it quickly
                _record(p_str, -0.85, age_sec)
                skip_events += 1
                observations += 1

        # Pins are strong explicit positive signals
        for p_str, entry in by_path.items():
            if entry.pinned or (pinned_res and p_str == pinned_res):
                _record(p_str, 1.15, 0.0)
                pin_events += 1
                observations += 1

        def _squash(raw: Dict[str, float], scale: float = 1.0) -> Dict[str, float]:
            out: Dict[str, float] = {}
            for k, v in raw.items():
                s = math.tanh(v / max(0.25, scale))
                if abs(s) >= 0.03:
                    out[k] = round(s, 3)
            return out

        item_aff = _squash(item_raw, scale=1.2)
        artist_aff = _squash(
            {k: v for k, v in artist_raw.items() if artist_counts.get(k, 0) >= 1},
            scale=1.5,
        )
        tag_aff = _squash(
            {k: v for k, v in tag_raw.items() if tag_counts.get(k, 0) >= 2},
            scale=2.0,
        )

        pref_vec: Dict[str, float] = {}
        if vec_den > 0.0:
            pref_vec = {k: round(v / vec_den, 3) for k, v in vec_num.items()}

        has_signal = observations >= min_obs and bool(item_aff or artist_aff or tag_aff)
        return {
            "has_signal": has_signal,
            "observations": observations,
            "keep_events": keep_events,
            "skip_events": skip_events,
            "pin_events": pin_events,
            "item_affinities": item_aff,
            "artist_affinities": artist_aff,
            "tag_affinities": tag_aff,
            "preferred_vector": pref_vec,
            "online": True,
        }
