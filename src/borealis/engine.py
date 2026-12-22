"""Core Borealis v0.2 decision engine: plugin bus, SQLite visual catalog, policy scorer, and targets."""

from __future__ import annotations

import datetime
import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from borealis.catalog.store import CatalogStore
from borealis.config import Config, deep_merge_dict
from borealis.plugins import SignalBus, build_plugins
from borealis.policy import (
    DEFAULT_GROUPS,
    ScoredCandidate,
    TargetIntent,
    WallpaperScorer,
    build_target_intent,
)
from borealis.targets import TargetDispatcher
from borealis.ui import ui

logger = logging.getLogger("borealis")


class BorealisEngine:
    """Stateless-process decision engine backed by SQLite catalog, history, and TTL signal cache."""

    def __init__(
        self,
        config: Config,
        catalog_path: Optional[Path | str] = None,
        state_dir: Optional[Path | str] = None,
    ) -> None:
        self.config = config
        self.paused = False
        self.pinned_path: Optional[Path] = None
        self.current_path: Optional[Path] = None

        # 1. SQLite Catalog, History & Persistent State
        db_path = catalog_path if catalog_path is not None else config.catalog_path
        self.catalog = CatalogStore(db_path=db_path)

        # Merge fallback overrides (used only when borealis.toml is read-only)
        persisted_overrides = self.catalog.get_state("overrides")
        if isinstance(persisted_overrides, dict) and persisted_overrides:
            merged_raw = deep_merge_dict(config.raw, persisted_overrides)
            merged_cfg = Config(merged_raw, config_path=config.config_path)
            merged_cfg.wallpaper_dirs = config.wallpaper_dirs
            merged_cfg.wallpaper_dir = config.wallpaper_dir
            self.config = merged_cfg
            config = merged_cfg

        self.paused = bool(self.catalog.get_state("paused", False))
        saved_pin = self.catalog.get_state("pinned_path")
        if saved_pin and Path(str(saved_pin)).is_file():
            self.pinned_path = Path(str(saved_pin))

        self.sync_stats = self.catalog.sync(
            config.wallpaper_dirs,
            include_videos=config.include_videos,
        )

        # 2. Signal Plugin Bus (per-plugin persistent TTLs + DB store for TastePlugin)
        plugins = build_plugins(
            plugin_configs=config.plugin_configs,
            external_configs=config.external_plugins,
            manual_lat=config.manual_lat,
            manual_lon=config.manual_lon,
            default_telemetry_ttl=config.telemetry_interval,
            store=self.catalog,
        )
        self.bus = SignalBus(plugins=plugins, store=self.catalog)

        # 3. Dynamic Multi-factor Scorer (configurable OKLab axes, sharpness & optional AST formula)
        pol = config.policy_config
        raw_factors = pol.get("factors")
        factors: Dict[str, Any] = raw_factors if isinstance(raw_factors, dict) else {}
        self.scorer = WallpaperScorer(
            visual_weight=float(factors.get("visual", pol.get("visual_weight", 0.50))),
            tag_weight=float(factors.get("tags", pol.get("tag_weight", 0.25))),
            palette_weight=float(factors.get("palette", pol.get("palette_weight", 0.15))),
            taste_weight=float(factors.get("taste", pol.get("taste_weight", 0.10))),
            axis_weights=pol.get("axes") if isinstance(pol.get("axes"), dict) else None,
            formula=pol.get("formula"),
            dynamic_weights=bool(pol.get("dynamic_weights", True)),
            visual_sharpness=float(pol.get("visual_sharpness", 1.8)),
            recency_half_life_sec=float(pol.get("recency_half_life", 3600.0)),
            temperature=float(pol.get("temperature", 0.12)),
            top_k=int(pol.get("top_k", 8)),
            min_width=int(pol.get("min_width", 0)),
            min_height=int(pol.get("min_height", 0)),
            prefer_landscape=bool(pol.get("prefer_landscape", False)),
        )

        # 4. Target Dispatcher + Atomic State Publisher
        st_dir = state_dir if state_dir is not None else config.state_dir
        self.target = TargetDispatcher(
            name=config.target_name,
            options=config.target_config,
            state_dir=st_dir,
        )

        prev_state = self.target.publisher.read_current()
        if prev_state and prev_state.get("wallpaper"):
            p = Path(prev_state["wallpaper"])
            if p.is_file():
                self.current_path = p

    @property
    def indexed_count(self) -> int:
        return len(self.catalog.list_entries())

    def sync_catalog(self, force_reanalyze: bool = False) -> Dict[str, int]:
        self.sync_stats = self.catalog.sync(
            self.config.wallpaper_dirs,
            include_videos=self.config.include_videos,
            force_reanalyze=force_reanalyze,
        )
        return dict(self.sync_stats)

    def evaluate_and_pick(
        self,
        offline: bool = False,
        policy_override: Optional[str] = None,
        query: Optional[str] = None,
        deterministic: bool = False,
    ) -> Tuple[TargetIntent, Optional[ScoredCandidate], Dict[str, Any]]:
        """Collect signals, compute merged TargetIntent, and score catalog candidates."""
        context = self.bus.collect(force=False, offline=offline)
        policy_mode = (policy_override or self.config.policy_mode).lower()
        intent = build_target_intent(
            context=context,
            mode=policy_mode,
            rules=self.config.rules,
            policy_cfg=self.config.policy_config,
            groups=self.config.groups,
            plugin_configs=self.config.plugin_configs,
        )
        if not self.target.supports_video():
            intent.allow_video = False

        entries = (
            self.catalog.search(query, limit=100)
            if query
            else self.catalog.list_entries()
        )
        picked = self.scorer.select(
            entries=entries,
            intent=intent,
            exclude_path=self.current_path,
            deterministic=deterministic,
        )
        return intent, picked, context

    def _apply_candidate(
        self,
        path: Path,
        intent: TargetIntent,
        score: float = 1.0,
        breakdown: Optional[Dict[str, float]] = None,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        entry = self.catalog.get_entry(path)
        payload: Dict[str, Any] = {
            "status": "ok",
            "wallpaper": str(path),
            "mood": intent.mood,
            "policy": intent.policy,
            "reason": intent.reason,
            "tags": sorted(intent.tags.keys()),
            "score": score,
            "breakdown": breakdown or {},
            "intent": intent.to_dict(),
            "palette": entry.palette if entry else [],
            "timestamp": datetime.datetime.now().isoformat(),
            "applied": False,
            "paused": self.paused,
            "pinned": str(self.pinned_path) if self.pinned_path else None,
        }
        if not dry_run:
            ok = self.target.apply(path, payload=payload)
            payload["applied"] = ok
            if ok:
                self.current_path = path
                self.catalog.mark_shown(
                    path, mood=intent.mood, policy=intent.policy, score=score
                )
            else:
                logger.warning(
                    "Target '%s' failed to apply wallpaper: %s",
                    self.target.resolve_target(),
                    path,
                )
        return payload

    def _within_cooldown(self) -> Optional[float]:
        """Return remaining cooldown seconds if switched too recently, else None."""
        if self.config.cooldown <= 0:
            return None
        hist = self.catalog.recent_history(limit=1)
        if not hist:
            return None
        elapsed = time.time() - float(hist[0]["shown_at"])
        if 0.0 <= elapsed < self.config.cooldown:
            return round(self.config.cooldown - elapsed, 1)
        return None

    def apply(
        self,
        force: bool = False,
        offline: bool = False,
        policy_override: Optional[str] = None,
        query: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Smart rotation step: respects paused, pinned, cooldown, and fullscreen unless force=True."""
        if not force:
            if self.paused:
                return {
                    "status": "skipped",
                    "reason": "paused",
                    "applied": False,
                    "wallpaper": str(self.current_path) if self.current_path else None,
                }
            if self.pinned_path is not None:
                return {
                    "status": "skipped",
                    "reason": f"pinned ({self.pinned_path.name})",
                    "applied": False,
                    "wallpaper": str(self.pinned_path),
                }
            rem = self._within_cooldown()
            if rem is not None:
                return {
                    "status": "skipped",
                    "reason": f"cooldown ({rem:.0f}s remaining)",
                    "applied": False,
                    "wallpaper": str(self.current_path) if self.current_path else None,
                }

        intent, picked, _ = self.evaluate_and_pick(
            offline=offline,
            policy_override=policy_override,
            query=query,
        )

        if intent.pause and not force:
            return {
                "status": "skipped",
                "reason": "fullscreen active",
                "mood": intent.mood,
                "applied": False,
                "wallpaper": str(self.current_path) if self.current_path else None,
            }

        if picked is None:
            return {
                "status": "empty",
                "reason": "no matching wallpapers indexed",
                "mood": intent.mood,
                "tags": sorted(intent.tags.keys()),
                "applied": False,
                "wallpaper": None,
            }

        return self._apply_candidate(
            path=picked.entry.path,
            intent=intent,
            score=picked.score,
            breakdown=picked.breakdown,
            dry_run=False,
        )

    def pick(
        self,
        offline: bool = False,
        policy_override: Optional[str] = None,
        query: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Evaluate and return the best wallpaper without applying it."""
        intent, picked, _ = self.evaluate_and_pick(
            offline=offline,
            policy_override=policy_override,
            query=query,
        )
        if picked is None:
            return {
                "status": "empty",
                "reason": "no matching wallpapers indexed",
                "mood": intent.mood,
                "tags": sorted(intent.tags.keys()),
                "applied": False,
                "wallpaper": None,
            }
        return self._apply_candidate(
            path=picked.entry.path,
            intent=intent,
            score=picked.score,
            breakdown=picked.breakdown,
            dry_run=True,
        )

    def pause(self) -> Dict[str, Any]:
        self.paused = True
        self.catalog.set_state("paused", True)
        return {"status": "ok", "paused": True}

    def resume(self) -> Dict[str, Any]:
        self.paused = False
        self.catalog.set_state("paused", False)
        return {"status": "ok", "paused": False}

    def pin(self, target: Optional[str] = None) -> Dict[str, Any]:
        if target:
            p = self.set_wallpaper(target, pin=True)
            return (
                {"status": "ok", "pinned": str(p)}
                if p
                else {"status": "error", "error": f"No wallpaper matched '{target}'"}
            )
        if self.current_path:
            self.pinned_path = self.current_path
            self.catalog.set_state("pinned_path", str(self.pinned_path))
            return {"status": "ok", "pinned": str(self.pinned_path)}
        return {"status": "error", "error": "No active wallpaper to pin"}

    def unpin(self) -> Dict[str, Any]:
        self.pinned_path = None
        self.catalog.set_state("pinned_path", None)
        return {"status": "ok", "pinned": None}

    def set_wallpaper(self, target: str, pin: bool = False) -> Optional[Path]:
        """Apply a wallpaper by explicit path, tag, mood, or FTS5 search query."""
        cand = Path(target).expanduser()
        chosen: Optional[Path] = None
        if cand.is_file():
            chosen = cand.resolve()
        else:
            target_clean = target.strip().lower()
            entries = self.catalog.list_entries()
            exact = [e for e in entries if target_clean in e.tags]
            pool = exact or self.catalog.search(target, limit=25)
            if not pool:
                return None
            intent = TargetIntent(
                mood=target_clean,
                policy="manual",
                reason=f"manual:{target}",
                tags={target_clean: 1.5},
            )
            if not self.target.supports_video():
                intent.allow_video = False
            picked = self.scorer.select(
                pool, intent=intent, exclude_path=self.current_path
            )
            if picked:
                chosen = picked.entry.path

        if not chosen:
            return None

        if pin:
            self.pinned_path = chosen
            self.catalog.set_state("pinned_path", str(chosen))
        intent = TargetIntent(
            mood=target,
            policy="manual",
            reason=f"manual:{target}",
            tags={target.lower(): 1.0},
        )
        res = self._apply_candidate(chosen, intent=intent, score=1.0, dry_run=False)
        return chosen if res.get("applied") else None

    def step_previous(self) -> Optional[Path]:
        """Revert to the most recently shown prior wallpaper in SQLite history."""
        prev = self.catalog.get_previous_path(self.current_path)
        if not prev:
            return None
        intent = TargetIntent(mood="previous", policy="history", reason="history:prev")
        res = self._apply_candidate(prev, intent=intent, score=1.0, dry_run=False)
        return prev if res.get("applied") else None

    def explain(
        self,
        limit: int = 8,
        offline: bool = False,
        policy_override: Optional[str] = None,
        query: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Return full arbitration intent and ranked top-N candidate score breakdowns."""
        context = self.bus.collect(force=False, offline=offline)
        policy_mode = (policy_override or self.config.policy_mode).lower()
        intent = build_target_intent(
            context=context,
            mode=policy_mode,
            rules=self.config.rules,
            policy_cfg=self.config.policy_config,
            groups=self.config.groups,
            plugin_configs=self.config.plugin_configs,
        )
        if not self.target.supports_video():
            intent.allow_video = False

        entries = (
            self.catalog.search(query, limit=100)
            if query
            else self.catalog.list_entries()
        )
        ranked = self.scorer.rank(entries, intent, exclude_path=self.current_path)
        eligible = self.scorer._filter_entries(entries, intent, exclude_path=self.current_path)
        eff_weights, active_factors = self.scorer.resolve_active_weights(eligible, intent)
        probs = self.scorer.sampling_probabilities(ranked)

        raw_groups = self.config.groups if self.config.groups is not None else DEFAULT_GROUPS
        enabled_plugins = {p.name for p in self.bus.plugins if p.enabled}
        groups_info = []
        for gname, gcfg in raw_groups.items():
            if isinstance(gcfg, dict):
                arb = str(gcfg.get("arbitration", "blend"))
                wt = float(gcfg.get("weight", 1.0))
                members = [str(m) for m in gcfg.get("members", [])]
            else:
                arb = str(gcfg.arbitration)
                wt = float(gcfg.weight)
                members = [str(m) for m in gcfg.members]
            groups_info.append(
                {
                    "name": gname,
                    "arbitration": arb,
                    "weight": round(wt, 2),
                    "members": members,
                    "active_members": [m for m in members if m in enabled_plugins],
                    "voted_members": [m for m in members if m in intent.active_plugins],
                }
            )

        return {
            "status": "ok",
            "policy": intent.policy,
            "formula": self.scorer.formula or "default",
            "formula_display": self.scorer.formula_display(eff_weights),
            "dynamic_weights": self.scorer.dynamic_weights,
            "visual_sharpness": round(self.scorer.visual_sharpness, 2),
            "weights": {
                "visual": round(self.scorer.visual_weight, 3),
                "tags": round(self.scorer.tag_weight, 3),
                "palette": round(self.scorer.palette_weight, 3),
                "taste": round(self.scorer.taste_weight, 3),
            },
            "effective_weights": {k: round(v, 3) for k, v in eff_weights.items()},
            "active_factors": active_factors,
            "sampling": {
                "top_k": self.scorer.top_k,
                "temperature": self.scorer.temperature,
            },
            "axes": {k: round(v, 3) for k, v in self.scorer.axis_weights.items()},
            "groups": groups_info,
            "intent": intent.to_dict(),
            "total_candidates": len(ranked),
            "top": [
                {
                    "rank": idx + 1,
                    "path": str(c.entry.path),
                    "name": c.entry.path.name,
                    "media_type": c.entry.media_type,
                    "score": c.score,
                    "probability": probs.get(c.entry.path.resolve(), 0.0),
                    "breakdown": c.breakdown,
                    "visual_vector": {
                        "brightness": c.entry.brightness,
                        "warmth": c.entry.warmth,
                        "chroma": c.entry.chroma,
                        "busyness": c.entry.busyness,
                        "contrast": c.entry.contrast,
                    },
                    "palette": c.entry.palette[:3],
                }
                for idx, c in enumerate(ranked[: max(1, limit)])
            ],
        }

    def get_status_payload(self, offline: bool = False) -> Dict[str, Any]:
        intent, picked, ctx = self.evaluate_and_pick(
            offline=offline,
            deterministic=True,
        )
        return {
            "status": "ok",
            "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "mood": intent.mood,
            "policy": intent.policy,
            "reason": intent.reason,
            "tags": sorted(intent.tags.keys()),
            "intent": intent.to_dict(),
            "current_wallpaper": str(self.current_path) if self.current_path else None,
            "target_wallpaper": str(picked.entry.path) if picked else None,
            "target_score": picked.score if picked else None,
            "target_breakdown": picked.breakdown if picked else {},
            "active_target": self.target.resolve_target(),
            "configured_target": self.config.target_name,
            "cooldown": self.config.cooldown,
            "paused": self.paused,
            "pinned": str(self.pinned_path) if self.pinned_path else None,
            "indexed_wallpapers": self.indexed_count,
            "context": ctx,
        }

    def print_status_dashboard(self, offline: bool = False) -> None:
        data = self.get_status_payload(offline=offline)
        if getattr(ui, "is_toon", False):
            ui.toon(data)
            return
        if ui.is_json or ui.is_agent:
            print(json.dumps(data, indent=2))
            return

        ctx = data.get("context", {})
        loc = ctx.get("location", {})
        sol = ctx.get("solar", {})
        lun = ctx.get("lunar", {})
        wth = ctx.get("weather", {})
        aqi = ctx.get("air_quality", {})
        spc = ctx.get("space", {})
        cal = ctx.get("calendar", {})
        sys_ctx = ctx.get("system", {})
        thm = ctx.get("theme", {})
        desk = ctx.get("desktop", {})
        aud = ctx.get("audio", {})
        mus = ctx.get("music", {})
        tst = ctx.get("taste", {})
        intent = data.get("intent", {})

        batt_str = ""
        if sys_ctx.get("battery_percent") is not None:
            ch = "Charging" if sys_ctx.get("is_charging") else "Discharging"
            batt_str = f" · Battery {sys_ctx.get('battery_percent')}% ({ch})"

        stress_pct = int(float(sys_ctx.get("machine_stress", 0.0) or 0.0) * 100)
        temp_str = (
            f" · CPU {sys_ctx.get('cpu_temp_c')}°C"
            if sys_ctx.get("cpu_temp_c") is not None
            else ""
        )
        screen_h = sys_ctx.get("today_screentime_hours", 0.0)
        fatigue_flag = " [EYE FATIGUE CAP]" if sys_ctx.get("is_fatigued") else ""

        tod = sol.get("time_of_day") or sol.get("phase", "")
        zenith = sol.get("zenith_deg")
        zen_str = f", zenith {zenith}°" if zenith is not None else ""
        az = sol.get("azimuth_deg")
        az_str = f", az {az}°" if az is not None else ""

        # Rich meteorological summary
        vis_m = float(wth.get("visibility_m", 15000.0) or 15000.0)
        vis_str = f"{vis_m / 1000.0:.1f}km" if vis_m >= 1000.0 else f"{int(vis_m)}m"
        dew_str = (
            f" · Dew {wth.get('dew_point')}°C"
            if wth.get("dew_point") is not None
            else ""
        )
        precip_bits = []
        if float(wth.get("rain_mm", 0.0) or 0.0) > 0.0:
            precip_bits.append(f"Rain {wth.get('rain_mm')}mm")
        if float(wth.get("snowfall_cm", 0.0) or 0.0) > 0.0:
            precip_bits.append(f"Snow {wth.get('snowfall_cm')}cm")
        elif not precip_bits and float(wth.get("precipitation_mm", 0.0) or 0.0) > 0.0:
            precip_bits.append(f"Precip {wth.get('precipitation_mm')}mm")
        precip_str = f" · {' / '.join(precip_bits)}" if precip_bits else ""

        wind_spd = float(wth.get("wind_speed", 0.0) or 0.0)
        wind_gust = float(wth.get("wind_gusts", wind_spd) or wind_spd)
        wind_dir = str(wth.get("wind_compass", "") or "")
        gust_str = f" (gusts {wind_gust:.0f})" if wind_gust > wind_spd + 4 else ""
        wind_line = f"{wind_spd:.1f} km/h {wind_dir}{gust_str}".strip()
        press_str = (
            f" · {wth.get('surface_pressure')} hPa"
            if wth.get("surface_pressure") is not None
            else ""
        )

        cal_src = cal if cal else sys_ctx
        wkday = str(cal_src.get("weekday", "")).capitalize()
        season = str(cal_src.get("season", ""))

        aqi_pm = f" · PM2.5 {aqi.get('pm2_5')}" if aqi.get("pm2_5") is not None else ""
        aqi_dust = (
            f" · Dust {aqi.get('dust')}"
            if float(aqi.get("dust", 0.0) or 0.0) > 0.0
            else ""
        )
        spc_act = str(spc.get("activity") or "quiet").replace("_", " ")
        spc_flare = str(spc.get("flare_scale") or "R0")
        spc_rad = str(spc.get("radiation_scale") or "S0")

        lines = [
            f"{ui.bold('Location:')}      {loc.get('city', 'Unknown')}, {loc.get('country', '')} ({loc.get('latitude')}, {loc.get('longitude')}) [{ui.dim(str(loc.get('source', '')))}]",
            f"{ui.bold('Sun:')}           {sol.get('elevation_deg')}° ({ui.dim(str(tod))}{zen_str}{az_str}) · {sol.get('estimated_lumens', 0)} lm",
            f"{ui.bold('Moon:')}          {lun.get('phase', 'n/a')} ({int(float(lun.get('illumination', 0) or 0) * 100)}% illuminated)",
            f"{ui.bold('Weather:')}       {wth.get('temperature', 0)}°C (feels {wth.get('apparent_temperature', wth.get('temperature', 0))}°C) · {wth.get('description', 'N/A')} · Clouds {wth.get('clouds', 0)}%",
            f"{ui.bold('Atmosphere:')}    Visibility {vis_str} · Humidity {wth.get('humidity', 0)}%{dew_str}{precip_str}",
            f"{ui.bold('Wind & Press:')}  {wind_line}{press_str}",
            f"{ui.bold('Air Quality:')}   AQI {aqi.get('us_aqi', '-')} ({aqi.get('category', 'n/a')}){aqi_pm}{aqi_dust} · UV {aqi.get('uv_index', 0)}",
            f"{ui.bold('Space:')}         Kp {spc.get('kp_index', 0)} ({spc.get('scale', 'G0')} {ui.dim(spc_act)}) · Solar Flares {spc_flare} · Radiation {spc_rad}",
            f"{ui.bold('Calendar:')}      {wkday} {cal_src.get('hour', 0)}:{int(cal_src.get('minute', 0)):02d} · Season: {season}",
            f"{ui.bold('Wellbeing:')}     Load {stress_pct}%{temp_str} · Screen {screen_h}h{fatigue_flag}{batt_str}",
        ]

        if thm and thm.get("color_scheme") in ("dark", "light"):
            sname = thm.get("scheme_name") or thm.get("source", "")
            dyn_tag = " [dynamic — palette echo off]" if thm.get("is_dynamic") else ""
            pal = " ".join(thm.get("palette", [])[:4])
            lines.append(
                f"{ui.bold('Theme:')}         {thm.get('color_scheme')} ({sname}{dyn_tag}) {ui.dim(pal)}"
            )
        if desk:
            focus_str = (
                f" · Focus: {desk.get('focus_phase')}"
                if desk.get("focus_active")
                else ""
            )
            fs_str = " [FULLSCREEN]" if desk.get("is_fullscreen") else ""
            call_str = " [IN CALL]" if aud.get("in_call") else ""
            lines.append(
                f"{ui.bold('Desktop:')}       {desk.get('compositor', '')} · workspace {desk.get('workspace') or '-'} · app {desk.get('active_app') or '-'}{fs_str}{focus_str}{call_str}"
            )
        if mus and mus.get("is_playing"):
            pal = " ".join(mus.get("palette", []))
            lines.append(
                f"{ui.bold('Music:')}         {mus.get('artist', '')} - {mus.get('title', '')} {ui.dim(pal)}"
            )
        if tst and tst.get("has_signal"):
            lines.append(
                f"{ui.bold('Taste History:')} {tst.get('observations', 0)} events ({tst.get('keep_events', 0)} keeps, {tst.get('pin_events', 0)} pins, {tst.get('skip_events', 0)} skips)"
            )

        state_flags = []
        if data.get("paused"):
            state_flags.append("PAUSED")
        if data.get("pinned"):
            state_flags.append(f"PINNED:{Path(data['pinned']).name}")
        flag_str = f" [{', '.join(state_flags)}]" if state_flags else ""

        contrast_str = (
            f"  Contrast {intent.get('contrast')}"
            if intent.get("contrast") is not None
            else ""
        )
        lines.extend(
            [
                "",
                f"{ui.bold('Decision:')}      {ui.magenta(str(data.get('mood')))} ({ui.cyan(str(data.get('policy')))}) — {ui.dim(str(data.get('reason')))}{flag_str}",
                f"{ui.bold('Target Look:')}   Bright {intent.get('brightness')}  Warm {intent.get('warmth'):+}  Color {intent.get('chroma')}  Detail {intent.get('busyness')}{contrast_str}",
                f"{ui.bold('Output:')}        {ui.cyan(str(data.get('active_target')))} (configured: {data.get('configured_target')}) · {data.get('indexed_wallpapers', 0)} wallpapers",
            ]
        )
        if data.get("current_wallpaper"):
            lines.append(
                f"{ui.bold('Active Wall:')}   {ui.green(str(data['current_wallpaper']))}"
            )
        if data.get("target_wallpaper"):
            lines.append(
                f"{ui.bold('Top Match:')}     {ui.dim(str(data['target_wallpaper']))} (score {data.get('target_score')})"
            )

        ui.panel(f"BOREALIS TELEMETRY DASHBOARD | {data.get('timestamp', '')}", lines)
