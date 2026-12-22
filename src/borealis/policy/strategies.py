"""Pure continuous signal-to-OKLab selection policies with orthogonal weather, groups, vetoes, and bounds."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from borealis.policy.intent import (
    GroupConfig,
    IntentContribution,
    IntentMerger,
    TargetIntent,
)
from borealis.rules.evaluator import Rule, RuleEvaluator

_OPPOSITE_SEASON = {
    "winter": "summer",
    "summer": "winter",
    "spring": "autumn",
    "autumn": "spring",
}

_CODING_APPS = (
    "kitty",
    "alacritty",
    "foot",
    "wezterm",
    "ghostty",
    "neovim",
    "nvim",
    "code",
    "vscodium",
    "antigravity",
    "zed",
    "jetbrains",
    "emacs",
)


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _plugin_weight(plugin_configs: Optional[Dict[str, Any]], name: str, base: float) -> float:
    if not plugin_configs:
        return base
    pcfg = plugin_configs.get(name, {})
    if isinstance(pcfg, dict) and "weight" in pcfg:
        try:
            return max(0.0, float(pcfg["weight"]))
        except (TypeError, ValueError):
            pass
    return base


def build_target_intent(
    context: Dict[str, Any],
    mode: str = "adaptive",
    rules: Optional[List[Rule]] = None,
    policy_cfg: Optional[Dict[str, Any]] = None,
    groups: Optional[Dict[str, GroupConfig]] = None,
    plugin_configs: Optional[Dict[str, Any]] = None,
) -> TargetIntent:
    """Synthesize a continuous TargetIntent from raw sensor telemetry and policy interpretations."""
    policy_cfg = policy_cfg or {}
    mode_clean = (mode or "adaptive").strip().lower()
    contributions: List[IntentContribution] = []

    solar = context.get("solar", {})
    lunar = context.get("lunar", {})
    weather = context.get("weather", {})
    aqi = context.get("air_quality", {})
    space = context.get("space", {})
    calendar = context.get("calendar", {})
    system = context.get("system", {})
    theme = context.get("theme", {})
    desktop = context.get("desktop", {})
    audio = context.get("audio", {})
    music = context.get("music", {})
    taste = context.get("taste", {})

    # 1. Solar astronomy -> baseline luminance, warmth, contrast, and eye-safety night cap
    elev = float(solar.get("elevation_deg", 15.0) or 0.0)
    zenith = float(solar.get("zenith_deg", 90.0 - elev) or (90.0 - elev))
    clouds = float(weather.get("clouds", 0.0) or 0.0)
    cloud_frac = _clamp(clouds / 100.0, 0.0, 1.0)
    cloud_dim = 0.22 * (cloud_frac ** 2)
    night_max_bright: Optional[float] = None

    has_tod = "time_of_day" in solar or "day_progress" in solar or "is_morning" in solar
    is_morning = bool(
        solar.get("is_morning", float(solar.get("solar_noon_offset_min", 0.0) or 0.0) < 0.0)
    )
    day_progress = float(solar.get("day_progress", 0.5) or 0.5)

    if elev < -12.0:
        solar_mood = "night"
        solar_bright = 0.14
        solar_warmth = -0.25
        solar_chroma = 0.30
        solar_busy = 0.35
        solar_contrast = 0.58
        night_max_bright = 0.28  # Hard eye-safety ceiling at deep night
        solar_tags = {"night": 1.0, "nocturne": 0.9, "dark": 0.7, "daylight": -0.8, "sunny": -0.8}
    elif elev < -2.0:
        solar_mood = "dawn" if (has_tod and is_morning) else "blue_hour"
        solar_bright = 0.26 if solar_mood == "dawn" else 0.25
        solar_warmth = -0.18 if solar_mood == "dawn" else -0.30
        solar_chroma = 0.42 if solar_mood == "dawn" else 0.40
        solar_busy = 0.38
        solar_contrast = 0.50
        night_max_bright = 0.40
        if solar_mood == "dawn":
            solar_tags = {"dawn": 1.0, "twilight": 0.8, "morning": 0.6, "calm": 0.4, "macabre": -0.6}
        else:
            solar_tags = {"twilight": 1.0, "dusk": 0.8, "night": 0.5, "daylight": -0.5}
    elif elev <= 8.0:
        if has_tod and is_morning:
            solar_mood = "sunrise"
            solar_bright = max(0.28, 0.46 - cloud_dim * 0.6)
            solar_warmth = 0.42
            solar_chroma = 0.50
            solar_busy = 0.40
            solar_contrast = 0.46
            solar_tags = {
                "sunrise": 1.0,
                "morning": 0.8,
                "golden_hour": 0.7,
                "warm": 0.4,
                "daylight": 0.5,
                "night": -0.6,
                "macabre": -0.7,
            }
        else:
            solar_mood = "golden_hour"
            solar_bright = max(0.24, 0.42 - cloud_dim * 0.6)
            solar_warmth = 0.55
            solar_chroma = 0.55
            solar_busy = 0.45
            solar_contrast = 0.52
            solar_tags = {
                "golden_hour": 1.0,
                "twilight": 0.8,
                "sunset": 0.7,
                "warm": 0.5,
                "macabre": -0.5,
            }
    else:
        solar_bright = _clamp(0.45 + (elev / 90.0) * 0.38 - cloud_dim, 0.25, 0.82)
        solar_chroma = max(0.25, 0.52 - 0.18 * cloud_frac)
        solar_contrast = _clamp(0.46 - 0.14 * cloud_frac, 0.24, 0.60)
        if has_tod and day_progress < 0.35:
            solar_mood = "morning"
            solar_warmth = 0.08
            solar_busy = 0.40
            solar_tags = {
                "morning": 0.9,
                "daylight": 0.7,
                "calm": 0.4,
                "night": -0.7,
                "macabre": -0.8,
            }
        elif has_tod and day_progress > 0.68:
            solar_mood = "afternoon"
            solar_warmth = 0.24
            solar_busy = 0.45
            solar_tags = {
                "afternoon": 0.8,
                "daylight": 0.7,
                "warm": 0.3,
                "night": -0.6,
                "macabre": -0.6,
            }
        else:
            solar_mood = "daylight"
            solar_warmth = 0.15
            solar_busy = 0.45
            solar_tags = {
                "daylight": 0.8,
                "night": -0.7,
                "macabre": -0.7,
            }
            if clouds < 35.0:
                solar_tags["sunny"] = 0.4

    contributions.append(
        IntentContribution(
            source="solar",
            plugin="solar",
            priority=60,
            weight=_plugin_weight(plugin_configs, "solar", 1.0),
            mood=solar_mood,
            reason=f"Sun {solar_mood.replace('_', ' ')} (elev {elev:.1f}°, zenith {zenith:.1f}°)",
            brightness=solar_bright,
            warmth=solar_warmth,
            chroma=solar_chroma,
            busyness=solar_busy,
            contrast=solar_contrast,
            max_brightness=night_max_bright,
            tags=solar_tags,
        )
    )

    # 2. Orthogonal meteorological signals (thermal, precipitation, visibility/fog, wind)
    #    + distinct Policy counter-mood (kept separate from raw weather telemetry!)
    if weather:
        temp = float(weather.get("temperature", 15.0) or 15.0)
        apparent = float(weather.get("apparent_temperature", temp) or temp)
        feels_temp = 0.6 * apparent + 0.4 * temp
        humidity = float(weather.get("humidity", 50.0) or 50.0)
        visibility_m = float(weather.get("visibility_m", 15000.0) or 15000.0)
        fog_int = float(weather.get("fog_intensity", 0.0) or 0.0)
        if fog_int <= 0.0 and (weather.get("is_foggy") or humidity > 85.0):
            fog_int = 0.8 if weather.get("is_foggy") else _clamp((humidity - 82.0) / 18.0, 0.0, 0.7)

        precip_mm = float(weather.get("precipitation_mm", 0.0) or 0.0)
        rain_mm = float(weather.get("rain_mm", 0.0) or 0.0)
        snowfall_cm = float(weather.get("snowfall_cm", 0.0) or 0.0)
        rain_int = float(
            weather.get("rain_intensity", _clamp((rain_mm or precip_mm) / 8.0, 0.0, 1.0)) or 0.0
        )
        snow_int = float(
            weather.get("snow_intensity", _clamp(snowfall_cm / 3.0, 0.0, 1.0)) or 0.0
        )
        precip_int = float(
            weather.get("precip_intensity", max(rain_int, snow_int, _clamp(precip_mm / 8.0, 0.0, 1.0)))
            or 0.0
        )

        wind_speed = float(weather.get("wind_speed", 0.0) or 0.0)
        wind_gusts = float(weather.get("wind_gusts", wind_speed) or wind_speed)
        wind_compass = str(weather.get("wind_compass", "") or "")
        wind_int = float(
            weather.get(
                "wind_intensity",
                _clamp((max(wind_speed, wind_gusts * 0.75) - 10.0) / 40.0, 0.0, 1.0),
            )
            or 0.0
        )

        is_rain = bool(weather.get("is_raining", False))
        is_snow = bool(weather.get("is_snowing", False))
        is_fog = bool(weather.get("is_foggy", False)) or fog_int >= 0.35
        is_storm = bool(weather.get("is_stormy", False))
        is_windy = bool(weather.get("is_windy", wind_speed >= 25.0 or wind_gusts >= 40.0))
        is_cold = feels_temp < 8.0
        is_hot = feels_temp > 24.0
        is_gloomy = is_rain or is_snow or is_fog or is_storm or clouds >= 80.0

        w_base = _plugin_weight(plugin_configs, "weather", 0.75)
        counter_cozy = (mode_clean == "contrary" and (is_gloomy or is_cold)) or (
            mode_clean == "adaptive" and is_cold and is_gloomy
        )
        counter_crisp = mode_clean == "contrary" and is_hot and clouds < 35.0

        if counter_cozy:
            # Attributed to policy (not the weather sensor!) so telemetry stays honest
            cozy_boost = 0.10 * precip_int + 0.06 * wind_int
            contributions.append(
                IntentContribution(
                    source="policy:cozy_counter",
                    plugin="",
                    priority=70 if elev >= -6.0 else 50,
                    weight=0.85,
                    mood="cozy",
                    reason=f"Policy ({mode_clean}): warm comfort against {temp:.1f}°C {weather.get('description', 'cold/gloomy').lower()}",
                    warmth=_clamp(0.65 + cozy_boost, -1.0, 1.0),
                    chroma=0.45,
                    busyness=0.32,
                    contrast=0.44,
                    tags={
                        "cozy": 1.0,
                        "warm": 0.9,
                        "hearth": 0.7,
                        "interior": 0.5,
                        "pastoral": 0.4,
                        "cold": -0.6,
                        "storm": -0.5,
                        "macabre": -0.9,
                        "violent": -0.8,
                    },
                )
            )
        elif counter_crisp:
            contributions.append(
                IntentContribution(
                    source="policy:crisp_counter",
                    plugin="",
                    priority=65,
                    weight=0.75,
                    mood="crisp",
                    reason=f"Policy ({mode_clean}): cool clarity against heat ({temp:.1f}°C)",
                    warmth=-0.45,
                    chroma=0.35,
                    busyness=0.30,
                    contrast=0.40,
                    tags={
                        "cool": 0.9,
                        "clear": 0.8,
                        "snow": 0.6,
                        "mountain": 0.6,
                        "warm": -0.5,
                        "macabre": -0.6,
                    },
                )
            )
        else:
            # 2a. Thermal signal (temperature + windchill)
            temp_warmth = _clamp((feels_temp - 15.0) / 15.0, -1.0, 1.0) * 0.55
            t_tags: Dict[str, float] = {}
            t_mood: Optional[str] = None
            t_chroma: Optional[float] = None
            if is_cold:
                t_mood = "winter"
                t_tags = {"winter": 0.75, "cold": 0.70}
            elif is_hot and clouds < 35.0:
                t_mood = "sunny"
                t_chroma = 0.58
                t_tags = {"sunny": 0.90, "warm": 0.80, "summer": 0.60}
            contributions.append(
                IntentContribution(
                    source="weather:thermal",
                    plugin="weather",
                    priority=64 if (t_mood and elev >= -6.0) else 45,
                    weight=w_base * 0.65,
                    mood=t_mood,
                    reason=f"Temperature {temp:.1f}°C (feels {apparent:.1f}°C, clouds {int(clouds)}%)",
                    warmth=temp_warmth,
                    chroma=t_chroma,
                    tags=t_tags,
                )
            )

            # 2b. Precipitation signal (storm / snowfall / rain)
            if is_storm:
                contributions.append(
                    IntentContribution(
                        source="weather:storm",
                        plugin="weather",
                        priority=70 if elev >= -6.0 else 52,
                        weight=w_base * 0.90,
                        mood="storm",
                        reason=f"Storm ({weather.get('description', 'Storm')}, {precip_mm:.1f}mm, {wind_speed:.0f}km/h)",
                        brightness=_clamp(0.28 - 0.08 * precip_int, 0.16, 0.35),
                        warmth=-0.25,
                        chroma=0.40,
                        busyness=_clamp(0.68 + 0.14 * max(wind_int, precip_int), 0.55, 0.90),
                        contrast=0.68,
                        tags={"storm": 1.0, "rain": 0.7, "dramatic": 0.7, "wind": 0.5},
                    )
                )
            elif is_snow:
                snow_lbl = f"{snowfall_cm:.1f}cm" if snowfall_cm > 0 else weather.get("description", "Snow")
                contributions.append(
                    IntentContribution(
                        source="weather:snow",
                        plugin="weather",
                        priority=69 if elev >= -6.0 else 50,
                        weight=w_base * 0.85,
                        mood="snow",
                        reason=f"Snowfall ({snow_lbl})",
                        brightness=_clamp(0.62 - 0.10 * cloud_frac, 0.45, 0.75),
                        warmth=-0.50,
                        chroma=0.22,
                        busyness=0.32,
                        contrast=0.36,
                        tags={"snow": 1.0, "winter": 0.9, "cold": 0.7, "calm": 0.4},
                    )
                )
            elif is_rain:
                rain_lbl = f"{(rain_mm or precip_mm):.1f}mm" if (rain_mm or precip_mm) > 0 else weather.get("description", "Rain")
                r_tags = {"rain": 1.0, "mist": 0.55, "wet": 0.50, "overcast": 0.50}
                if rain_int >= 0.45:
                    r_tags["dramatic"] = 0.4
                contributions.append(
                    IntentContribution(
                        source="weather:rain",
                        plugin="weather",
                        priority=68 if elev >= -6.0 else 50,
                        weight=w_base * 0.85,
                        mood="rain",
                        reason=f"Rainfall ({rain_lbl})",
                        brightness=_clamp(0.38 - 0.12 * rain_int, 0.22, 0.45),
                        warmth=-0.20 - 0.10 * rain_int,
                        chroma=_clamp(0.32 - 0.10 * rain_int, 0.18, 0.35),
                        busyness=_clamp(0.40 + 0.16 * max(rain_int, wind_int), 0.35, 0.65),
                        contrast=_clamp(0.42 + 0.12 * rain_int, 0.35, 0.60),
                        tags=r_tags,
                    )
                )

            # 2c. Visibility / fog signal (stacks independently with temp, rain, snow!)
            if is_fog:
                vis_str = f"{visibility_m / 1000.0:.1f}km" if visibility_m >= 1000 else f"{int(visibility_m)}m"
                contributions.append(
                    IntentContribution(
                        source="weather:fog",
                        plugin="weather",
                        priority=66 if (not is_rain and not is_snow and not is_storm and elev >= -6.0) else 48,
                        weight=w_base * (0.45 + 0.35 * fog_int),
                        mood="fog" if (not is_rain and not is_snow and not is_storm) else None,
                        reason=f"Low visibility / mist ({vis_str}, humidity {int(humidity)}%)",
                        warmth=-0.10,
                        chroma=_clamp(0.24 - 0.10 * fog_int, 0.12, 0.26),
                        busyness=0.28,
                        contrast=_clamp(0.28 - 0.10 * fog_int, 0.15, 0.30),
                        tags={"fog": round(0.6 + 0.4 * fog_int, 2), "mist": 0.85, "calm": 0.4},
                    )
                )

            # 2d. Wind speed & gusts signal (stacks independently with temp, rain, snow, fog!)
            if is_windy or wind_int >= 0.30:
                gust_str = f" (gusts {wind_gusts:.0f})" if wind_gusts > wind_speed + 5 else ""
                dir_str = f" {wind_compass}" if wind_compass else ""
                contributions.append(
                    IntentContribution(
                        source="weather:wind",
                        plugin="weather",
                        priority=65 if (not is_rain and not is_snow and not is_storm and not is_fog and elev >= -6.0) else 46,
                        weight=w_base * (0.35 + 0.35 * wind_int),
                        mood="windy" if (is_windy and not is_rain and not is_snow and not is_storm and not is_fog) else None,
                        reason=f"Wind {wind_speed:.0f}km/h{dir_str}{gust_str}",
                        busyness=_clamp(0.50 + 0.22 * wind_int, 0.48, 0.78),
                        contrast=0.52,
                        tags={
                            "wind": round(0.5 + 0.5 * wind_int, 2),
                            "sea": round(0.3 + 0.3 * wind_int, 2),
                            "dramatic": round(0.2 + 0.3 * wind_int, 2),
                        },
                    )
                )

    # 3. Space weather (NOAA geomagnetic Kp storms & solar flares)
    kp = float(space.get("kp_index", 0.0) or 0.0)
    if kp >= 5.0:
        contributions.append(
            IntentContribution(
                source="space:geomagnetic",
                plugin="space",
                priority=85,
                weight=_plugin_weight(plugin_configs, "space", 0.75),
                mood="aurora",
                reason=f"Geomagnetic storm Kp={kp:.1f} ({space.get('scale', 'G1')})",
                chroma=0.72,
                busyness=0.65,
                contrast=0.65,
                tags={"aurora": 1.2, "space": 0.8, "cosmos": 0.7},
            )
        )

    flare_level = int(space.get("flare_level", 0) or 0)
    if flare_level >= 1 or space.get("is_flare"):
        flare_scale = str(space.get("flare_scale") or f"R{max(1, flare_level)}")
        flare_act = str(space.get("flare_activity") or "active")
        contributions.append(
            IntentContribution(
                source="space:solar_flare",
                plugin="space",
                priority=80,
                weight=_plugin_weight(plugin_configs, "space", 0.65),
                mood="solar_flare",
                reason=f"Solar flare {flare_scale} ({flare_act})",
                warmth=0.68,
                chroma=0.74,
                contrast=0.70,
                tags={"solar": 1.0, "space": 0.9, "cosmos": 0.8, "dramatic": 0.5},
            )
        )

    # 4. Lunar accent at night
    if not solar.get("is_day", True) and lunar and lunar.get("is_full_moon"):
        contributions.append(
            IntentContribution(
                source="lunar:full_moon",
                plugin="lunar",
                priority=45,
                weight=_plugin_weight(plugin_configs, "lunar", 0.25),
                reason=f"Full moon ({int(float(lunar.get('illumination', 1.0) or 1.0) * 100)}% lit)",
                brightness=0.24,
                warmth=-0.35,
                tags={"moon": 0.8, "night": 0.6, "nocturne": 0.6},
            )
        )

    # 5. Air quality / haze
    if aqi and aqi.get("is_hazy"):
        if mode_clean in ("contrary", "adaptive"):
            contributions.append(
                IntentContribution(
                    source="air_quality:haze_counter",
                    plugin="air_quality",
                    priority=50,
                    weight=_plugin_weight(plugin_configs, "air_quality", 0.45),
                    reason=f"Clear-air counter against haze (AQI {aqi.get('us_aqi', '-')})",
                    warmth=-0.35,
                    chroma=0.45,
                    tags={"clear": 0.8, "mountain": 0.6, "fog": -0.6},
                )
            )
        else:
            contributions.append(
                IntentContribution(
                    source="air_quality:haze",
                    plugin="air_quality",
                    priority=50,
                    weight=_plugin_weight(plugin_configs, "air_quality", 0.45),
                    reason=f"Hazy air (AQI {aqi.get('us_aqi', '-')})",
                    warmth=0.35,
                    chroma=0.20,
                    tags={"fog": 0.8, "mist": 0.7, "haze": 0.7},
                )
            )

    # 6. Calendar seasonal & weekend rhythm (uses CalendarPlugin, falling back to system dict if absent)
    cal_src = calendar if calendar else system
    season = str(cal_src.get("season", "")).strip().lower()
    is_weekend = bool(cal_src.get("is_weekend", False))
    rhythm_tags: Dict[str, float] = {}
    cal_reasons: List[str] = []
    if season in _OPPOSITE_SEASON:
        rhythm_tags[season] = 0.55
        rhythm_tags[_OPPOSITE_SEASON[season]] = -0.45
        cal_reasons.append(season)
    if is_weekend:
        rhythm_tags["pastoral"] = 0.35
        rhythm_tags["leisure"] = 0.35
        cal_reasons.append("weekend")
    if rhythm_tags:
        contributions.append(
            IntentContribution(
                source="calendar:rhythm",
                plugin="calendar" if calendar else "system",
                priority=35,
                weight=_plugin_weight(plugin_configs, "calendar", 0.35),
                reason=f"Seasonal rhythm ({', '.join(cal_reasons)})",
                tags=rhythm_tags,
            )
        )

    # 7. Hardware stress, eye fatigue & low battery (wellbeing clamp group)
    stress = float(system.get("machine_stress", 0.0) or 0.0)
    if stress >= 0.65:
        if mode_clean == "mirror":
            contributions.append(
                IntentContribution(
                    source="system:stress",
                    plugin="system",
                    priority=58,
                    weight=_plugin_weight(plugin_configs, "system", 0.45),
                    reason=f"High machine load ({int(stress * 100)}%)",
                    chroma=0.75,
                    busyness=0.80,
                    tags={"storm": 0.7, "dramatic": 0.6},
                )
            )
        else:
            contributions.append(
                IntentContribution(
                    source="system:stress",
                    plugin="system",
                    priority=58,
                    weight=_plugin_weight(plugin_configs, "system", 0.45),
                    reason=f"Calming clamp against high machine load ({int(stress * 100)}%)",
                    warmth=-0.25,
                    chroma=0.35,
                    busyness=0.25,
                    tags={"minimal": 0.8, "calm": 0.8, "dramatic": -0.7, "macabre": -0.8},
                )
            )

    if system.get("is_fatigued"):
        contributions.append(
            IntentContribution(
                source="system:fatigue",
                plugin="system",
                priority=72,
                weight=_plugin_weight(plugin_configs, "system", 0.55),
                reason=f"Eye-fatigue clamp ({system.get('today_screentime_hours', 0)}h screen time)",
                brightness=0.30,
                warmth=0.45,
                chroma=0.35,
                busyness=0.25,
                tags={"cozy": 0.6, "calm": 0.7, "dramatic": -0.8, "macabre": -0.9},
            )
        )

    if system.get("is_low_battery"):
        contributions.append(
            IntentContribution(
                source="system:battery",
                plugin="system",
                priority=78,
                weight=_plugin_weight(plugin_configs, "system", 0.45),
                reason=f"Low battery ({system.get('battery_percent')}%)",
                brightness=0.22,
                allow_video=False,
            )
        )

    # 8. Desktop theme polarity (XDG Portal + Caelestia static scheme palette)
    if theme and theme.get("color_scheme") in ("dark", "light"):
        is_dark = theme.get("color_scheme") == "dark"
        theme_pal = list(theme.get("palette", [])) if not theme.get("is_dynamic", True) else []
        sname = theme.get("scheme_name") or theme.get("source") or "system"
        if is_dark:
            contributions.append(
                IntentContribution(
                    source="theme:dark",
                    plugin="theme",
                    priority=45,
                    weight=_plugin_weight(plugin_configs, "theme", 0.55),
                    reason=f"Dark theme ({sname})",
                    brightness=0.34,
                    max_brightness=0.72,
                    palette=theme_pal,
                    tags={"dark": 0.30},
                )
            )
        else:
            contributions.append(
                IntentContribution(
                    source="theme:light",
                    plugin="theme",
                    priority=45,
                    weight=_plugin_weight(plugin_configs, "theme", 0.55),
                    reason=f"Light theme ({sname})",
                    brightness=0.68,
                    min_brightness=0.35,
                    palette=theme_pal,
                    tags={"bright": 0.45, "daylight": 0.30, "dark": -0.40},
                )
            )

    # 9. Desktop context: fullscreen pause, focus session, DND, and active app
    if desktop.get("is_fullscreen") and bool(policy_cfg.get("pause_on_fullscreen", True)):
        contributions.append(
            IntentContribution(
                source="desktop:fullscreen",
                plugin="desktop",
                priority=100,
                weight=0.0,
                reason="Fullscreen app active (pausing rotation)",
                pause=True,
            )
        )

    if desktop.get("focus_active"):
        phase = str(desktop.get("focus_phase", "")).lower()
        if phase == "focus":
            contributions.append(
                IntentContribution(
                    source="desktop:focus",
                    plugin="desktop",
                    priority=75,
                    weight=_plugin_weight(plugin_configs, "desktop", 0.65),
                    mood="focus",
                    reason="Active focus session",
                    chroma=0.25,
                    busyness=0.15,
                    max_busyness=0.30,
                    tags={
                        "minimal": 1.0,
                        "calm": 0.9,
                        "dramatic": -1.0,
                        "storm": -0.8,
                        "macabre": -1.0,
                    },
                )
            )
        elif phase == "break":
            contributions.append(
                IntentContribution(
                    source="desktop:break",
                    plugin="desktop",
                    priority=75,
                    weight=_plugin_weight(plugin_configs, "desktop", 0.45),
                    reason="Focus break",
                    warmth=0.35,
                    chroma=0.55,
                    tags={"nature": 0.8, "pastoral": 0.6, "warm": 0.6},
                )
            )
    elif desktop.get("dnd_engaged"):
        contributions.append(
            IntentContribution(
                source="desktop:dnd",
                plugin="desktop",
                priority=55,
                weight=_plugin_weight(plugin_configs, "desktop", 0.45),
                reason="Do Not Disturb active",
                busyness=0.25,
                tags={"calm": 0.7, "minimal": 0.6, "dramatic": -0.6, "macabre": -0.8},
            )
        )
    else:
        active_app = str(desktop.get("active_app", "")).lower()
        if active_app and any(tok in active_app for tok in _CODING_APPS):
            contributions.append(
                IntentContribution(
                    source="desktop:coding",
                    plugin="desktop",
                    priority=48,
                    weight=_plugin_weight(plugin_configs, "desktop", 0.35),
                    reason=f"Coding/terminal app ({active_app})",
                    busyness=0.34,
                    tags={"calm": 0.45, "study": 0.4, "chaotic": -0.5, "macabre": -0.6},
                )
            )

    # 10. Audio / call activity (PipeWire / PulseAudio)
    if audio and audio.get("in_call"):
        contributions.append(
            IntentContribution(
                source="audio:in_call",
                plugin="audio",
                priority=72,
                weight=_plugin_weight(plugin_configs, "audio", 0.60),
                reason="Active microphone / call stream",
                busyness=0.22,
                max_busyness=0.40,
                tags={
                    "calm": 0.8,
                    "minimal": 0.6,
                    "dramatic": -0.7,
                    "macabre": -0.9,
                    "violent": -0.9,
                },
            )
        )

    # 11. Music / MPRIS album-art palette echo & genre mood
    if music.get("is_playing"):
        music_palette = (
            list(music.get("palette", []))
            if bool(policy_cfg.get("music_palette_echo", True))
            else []
        )
        genre = str(music.get("genre", "")).lower()
        genre_tags: Dict[str, float] = {}
        music_busy: Optional[float] = None
        music_chroma: Optional[float] = None
        music_warmth: Optional[float] = None
        if any(g in genre for g in ("ambient", "classical", "piano", "lo-fi", "lofi", "jazz", "chamber")):
            music_busy = 0.25
            genre_tags = {"calm": 0.6, "minimal": 0.5, "pastoral": 0.3}
        elif any(g in genre for g in ("metal", "rock", "electronic", "dnb", "techno", "punk", "industrial")):
            music_busy = 0.72
            music_chroma = 0.68
            genre_tags = {"dramatic": 0.7, "storm": 0.5}
        elif any(g in genre for g in ("folk", "acoustic", "indie", "country", "bossa")):
            music_warmth = 0.35
            music_busy = 0.38
            genre_tags = {"pastoral": 0.7, "cozy": 0.5, "warm": 0.5}
        elif any(g in genre for g in ("synthwave", "vaporwave", "cyberpunk", "trance")):
            music_chroma = 0.75
            music_warmth = -0.20
            genre_tags = {"nocturne": 0.6, "dramatic": 0.5}
        elif any(g in genre for g in ("soul", "r&b", "rnb", "funk", "hip-hop", "hip hop")):
            music_warmth = 0.25
            music_chroma = 0.55
            genre_tags = {"warm": 0.5, "social": 0.5}

        if music_palette or genre_tags or music_busy is not None:
            track = f"{music.get('artist', '')} - {music.get('title', '')}".strip(" -")
            contributions.append(
                IntentContribution(
                    source="music:playing",
                    plugin="music",
                    priority=62,
                    weight=_plugin_weight(
                        plugin_configs, "music", float(policy_cfg.get("music_weight", 0.35))
                    ),
                    reason=f"Now playing ({track or genre or 'MPRIS'})",
                    warmth=music_warmth,
                    chroma=music_chroma,
                    busyness=music_busy,
                    palette=music_palette,
                    tags=genre_tags,
                )
            )

    # 12. External plugin direct intent emission (no [[rules]] required!)
    builtin_names = {
        "location",
        "solar",
        "lunar",
        "weather",
        "air_quality",
        "space",
        "calendar",
        "system",
        "theme",
        "desktop",
        "audio",
        "music",
        "taste",
    }
    intent_keys = (
        "brightness",
        "warmth",
        "chroma",
        "busyness",
        "contrast",
        "min_brightness",
        "max_brightness",
        "max_busyness",
        "max_chroma",
        "palette",
        "tags",
        "mood",
        "pause",
        "allow_video",
    )
    for ext_name, ext_data in context.items():
        if ext_name in builtin_names or not isinstance(ext_data, dict):
            continue
        payload = ext_data.get("intent") if isinstance(ext_data.get("intent"), dict) else ext_data
        if not any(k in payload for k in intent_keys):
            continue
        raw_tags = payload.get("tags", {})
        parsed_tags: Dict[str, float] = {}
        if isinstance(raw_tags, dict):
            for tk, tv in raw_tags.items():
                try:
                    parsed_tags[str(tk)] = float(tv)
                except (TypeError, ValueError):
                    pass
        elif isinstance(raw_tags, list):
            for tk in raw_tags:
                parsed_tags[str(tk)] = 1.0

        contributions.append(
            IntentContribution(
                source=f"external:{ext_name}",
                plugin=ext_name,
                priority=int(payload.get("priority", 65)),
                weight=_plugin_weight(
                    plugin_configs, ext_name, float(payload.get("weight", 0.7))
                ),
                mood=str(payload["mood"]) if payload.get("mood") else None,
                reason=str(payload["reason"]) if payload.get("reason") else f"External plugin '{ext_name}'",
                brightness=float(payload["brightness"]) if payload.get("brightness") is not None else None,
                warmth=float(payload["warmth"]) if payload.get("warmth") is not None else None,
                chroma=float(payload["chroma"]) if payload.get("chroma") is not None else None,
                busyness=float(payload["busyness"]) if payload.get("busyness") is not None else None,
                contrast=float(payload["contrast"]) if payload.get("contrast") is not None else None,
                min_brightness=float(payload["min_brightness"]) if payload.get("min_brightness") is not None else None,
                max_brightness=float(payload["max_brightness"]) if payload.get("max_brightness") is not None else None,
                max_busyness=float(payload["max_busyness"]) if payload.get("max_busyness") is not None else None,
                max_chroma=float(payload["max_chroma"]) if payload.get("max_chroma") is not None else None,
                palette=[str(c) for c in payload.get("palette", [])] if isinstance(payload.get("palette"), list) else [],
                tags=parsed_tags,
                pause=bool(payload.get("pause", False)),
                allow_video=bool(payload.get("allow_video", True)),
            )
        )

    # 13. Palette-locked policy or user target palette
    target_palette = policy_cfg.get("palette") or []
    if isinstance(target_palette, list) and target_palette:
        contributions.append(
            IntentContribution(
                source="policy:palette",
                plugin="",
                priority=90 if mode_clean == "palette" else 40,
                weight=0.85 if mode_clean == "palette" else 0.35,
                mood="palette" if mode_clean == "palette" else None,
                reason="Configured target palette",
                palette=[str(c) for c in target_palette],
            )
        )

    # 14. Optional user-defined [[rules]] (highest priority override when matched)
    if rules:
        matched_rule = RuleEvaluator(rules=rules).evaluate(context)
        if matched_rule is not None:
            contributions.append(
                IntentContribution(
                    source=f"rule:{matched_rule.name}",
                    plugin="",
                    priority=95,
                    weight=float(matched_rule.weight),
                    mood=matched_rule.mood,
                    reason=f"Matched rule '{matched_rule.name}'",
                    brightness=matched_rule.brightness,
                    warmth=matched_rule.warmth,
                    chroma=matched_rule.chroma,
                    busyness=matched_rule.busyness,
                    palette=list(matched_rule.palette),
                    tags={t: 1.2 for t in matched_rule.tags},
                )
            )

    intent = IntentMerger.merge(contributions, policy_name=mode_clean, groups=groups)

    # Attach learned taste preferences for the dedicated taste scoring factor
    if isinstance(taste, dict) and taste.get("has_signal"):
        obs = int(taste.get("observations", 0))
        keeps = int(taste.get("keep_events", 0))
        pins = int(taste.get("pin_events", 0))
        skips = int(taste.get("skip_events", 0))
        intent.taste = {
            "has_signal": True,
            "observations": obs,
            "item_affinities": dict(taste.get("item_affinities", {})),
            "artist_affinities": dict(taste.get("artist_affinities", {})),
            "tag_affinities": dict(taste.get("tag_affinities", {})),
            "preferred_vector": dict(taste.get("preferred_vector", {})),
        }
        if "plugin:taste" not in intent.contributors:
            intent.contributors.append("plugin:taste")
        if "taste" not in intent.active_plugins:
            intent.active_plugins.append("taste")
        intent.signal_log.append(
            {
                "source": "taste:history",
                "plugin": "taste",
                "group": "taste",
                "reason": f"Learned from {obs} history events ({keeps} keeps, {pins} pins, {skips} skips)",
                "effects": "Feeds Taste score column",
            }
        )

    return intent
