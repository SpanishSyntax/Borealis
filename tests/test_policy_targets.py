"""Tests for policy merging, visual scoring, target dispatcher, and apply cooldown."""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

from borealis.catalog.store import CatalogStore
from borealis.config import Config
from borealis.engine import BorealisEngine
from borealis.policy import WallpaperScorer, build_target_intent
from borealis.targets import StatePublisher, TargetDispatcher


def _make_png(path: Path, color: tuple[int, int, int]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (160, 90), color=color).save(path, "PNG")
    return path


def test_mirror_vs_contrary_and_focus_policy():
    ctx = {
        "solar": {"elevation_deg": 12.0, "sin_elevation": 0.21, "estimated_lumens": 180.0, "is_day": True},
        "weather": {"temperature": 2.0, "humidity": 88, "clouds": 95, "is_raining": True, "description": "Moderate rain"},
        "air_quality": {"us_aqi": 130, "is_hazy": True},
        "space": {"kp_index": 1.0, "is_storm": False},
        "system": {"machine_stress": 0.8, "is_fatigued": False, "is_low_battery": False},
        "desktop": {"is_fullscreen": False, "focus_active": False},
        "music": {"is_playing": True, "palette": ["#ffaa33"], "genre": "ambient"},
    }
    mirror = build_target_intent(ctx, mode="mirror")
    contrary = build_target_intent(ctx, mode="contrary")

    assert mirror.mood == "rain"
    assert contrary.mood == "cozy"
    assert contrary.warmth > mirror.warmth
    assert "#ffaa33" in mirror.palette

    # Active focus session shifts mood to focus & lowers busyness
    ctx_focus = dict(ctx)
    ctx_focus["desktop"] = {"is_fullscreen": False, "focus_active": True, "focus_phase": "focus"}
    focused = build_target_intent(ctx_focus, mode="adaptive")
    assert focused.mood == "focus"
    assert focused.busyness < mirror.busyness


def test_fullscreen_triggers_pause():
    ctx = {
        "solar": {"elevation_deg": 30.0, "is_day": True, "estimated_lumens": 500.0},
        "desktop": {"is_fullscreen": True},
    }
    intent = build_target_intent(ctx, mode="adaptive", policy_cfg={"pause_on_fullscreen": True})
    assert intent.pause is True


def test_scorer_matches_untagged_images_by_visual_vector(tmp_path: Path):
    wp_dir = tmp_path / "untagged"
    dark = _make_png(wp_dir / "a.png", (12, 18, 40))
    bright_warm = _make_png(wp_dir / "b.png", (240, 175, 70))

    store = CatalogStore(db_path=":memory:")
    store.sync([wp_dir])
    entries = store.list_entries()
    scorer = WallpaperScorer(temperature=0.0)

    night_intent = build_target_intent(
        {"solar": {"elevation_deg": -25.0, "is_day": False, "estimated_lumens": 0.0}},
        mode="adaptive",
    )
    picked_night = scorer.select(entries, night_intent, deterministic=True)
    assert picked_night is not None
    assert picked_night.entry.path == dark.resolve()

    day_intent = build_target_intent(
        {
            "solar": {"elevation_deg": 55.0, "is_day": True, "estimated_lumens": 900.0},
            "weather": {"temperature": 26.0, "humidity": 45, "clouds": 5},
        },
        mode="adaptive",
    )
    picked_day = scorer.select(entries, day_intent, deterministic=True)
    assert picked_day is not None
    assert picked_day.entry.path == bright_warm.resolve()
    store.close()


def test_target_dispatcher_safe_argv_and_state_publish(tmp_path: Path):
    tricky = _make_png(tmp_path / "Stag_at_Sharkey's; Paris Day.png", (100, 120, 140))
    out_file = tmp_path / "received.txt"
    state_dir = tmp_path / "state"

    dispatcher = TargetDispatcher(
        name="command",
        options={
            "command": [
                sys.executable,
                "-c",
                f"import sys, pathlib; pathlib.Path({str(out_file)!r}).write_text(sys.argv[1])",
                "{path}",
            ]
        },
        state_dir=state_dir,
    )
    ok = dispatcher.apply(tricky, payload={"mood": "high_noon"})
    assert ok is True
    assert out_file.read_text() == str(tricky.resolve())

    pub = StatePublisher(state_dir=state_dir)
    current = pub.read_current()
    assert current is not None
    assert current["wallpaper"] == str(tricky.resolve())
    assert (state_dir / "current").is_symlink()


def test_apply_cooldown_and_state_persistence(tmp_path: Path):
    wp_dir = tmp_path / "walls"
    _make_png(wp_dir / "cosmic_void" / "night1.png", (15, 20, 45))
    _make_png(wp_dir / "cosmic_void" / "night2.png", (20, 25, 55))

    cfg = Config(
        {
            "general": {
                "target": "none",
                "cooldown": 300,
                "wallpaper_dirs": [str(wp_dir)],
                "catalog_path": str(tmp_path / "cat.db"),
                "state_dir": str(tmp_path / "state"),
            },
            "location": {"latitude": 52.0, "longitude": 4.35},
            "plugins": {
                "weather": {"enabled": False},
                "air_quality": {"enabled": False},
                "space": {"enabled": False},
            },
        }
    )
    engine = BorealisEngine(cfg)
    try:
        # First apply succeeds
        r1 = engine.apply(offline=True)
        assert r1["applied"] is True

        # Second scheduled apply within cooldown is skipped
        r2 = engine.apply(offline=True)
        assert r2["status"] == "skipped"
        assert "cooldown" in r2["reason"]

        # Explicit next (force=True) bypasses cooldown
        r3 = engine.apply(force=True, offline=True)
        assert r3["applied"] is True
        assert r3["wallpaper"] != r1["wallpaper"]

        # Prev reverts back to r1
        prev = engine.step_previous()
        assert prev is not None
        assert str(prev) == r1["wallpaper"]
    finally:
        engine.catalog.close()


def test_group_arbitration_priority_clamp_and_signed_tag_veto(tmp_path: Path):
    # 1. Context group uses 'priority': active focus session (pri=75) beats metal music (pri=62)
    # 2. Wellbeing group uses 'clamp': fatigue imposes hard ceiling max_brightness=0.30, max_busyness=0.25
    ctx = {
        "solar": {"elevation_deg": 65.0, "is_day": True, "estimated_lumens": 950.0},
        "weather": {"temperature": 25.0, "humidity": 40, "clouds": 0, "description": "Clear sky"},
        "system": {"machine_stress": 0.2, "is_fatigued": True, "is_low_battery": False},
        "desktop": {"is_fullscreen": False, "focus_active": True, "focus_phase": "focus"},
        "music": {"is_playing": True, "palette": ["#ff0055"], "genre": "metal"},
    }
    intent = build_target_intent(ctx, mode="adaptive")

    # Clamp bound strictly enforced despite high noon solar brightness (~0.72)
    assert intent.brightness <= 0.30
    assert intent.busyness <= 0.25
    assert intent.mood == "focus"
    # Priority arbitration in context group meant metal's palette did not leak over focus
    assert "#ff0055" not in intent.palette
    # Signed tag veto: dramatic is negative, calm is positive
    assert intent.tags.get("calm", 0.0) > 0.0
    assert intent.tags.get("dramatic", 0.0) < 0.0

    # Verify scorer actively penalizes a 'vibe:dramatic' tagged image vs visually equivalent 'mood:calm' image
    wp_dir = tmp_path / "veto"
    calm_img = _make_png(wp_dir / "a.png", (60, 70, 80))
    dramatic_img = _make_png(wp_dir / "b.png", (60, 70, 81))
    store = CatalogStore(db_path=":memory:")
    store.sync([wp_dir])
    store.update_tags(calm_img, add=["mood:calm"])
    store.update_tags(dramatic_img, add=["vibe:dramatic"])
    scorer = WallpaperScorer(temperature=0.0)
    ranked = scorer.rank(store.list_entries(), intent)
    assert ranked[0].entry.path == calm_img.resolve()
    assert ranked[0].score > ranked[1].score
    assert ranked[1].breakdown["tags"] < 0.0
    store.close()


def test_custom_axis_weights_and_ast_score_formula(tmp_path: Path):
    wp_dir = tmp_path / "formula"
    dark = _make_png(wp_dir / "dark.png", (15, 15, 25))
    bright = _make_png(wp_dir / "bright.png", (245, 245, 240))

    store = CatalogStore(db_path=":memory:")
    store.sync([wp_dir])
    entries = store.list_entries()
    night_intent = build_target_intent(
        {"solar": {"elevation_deg": -20.0, "is_day": False}}, mode="adaptive"
    )

    # Custom formula that explicitly rewards high brightness overrides visual proximity
    bright_bias = WallpaperScorer(
        formula="brightness * 2.0",
        temperature=0.0,
    )
    picked = bright_bias.select(entries, night_intent, deterministic=True)
    assert picked is not None
    assert picked.entry.path == bright.resolve()

    # Custom axis weights putting 100% weight on brightness picks dark at night
    dark_axis = WallpaperScorer(
        axis_weights={"brightness": 1.0, "warmth": 0.0, "chroma": 0.0, "busyness": 0.0},
        temperature=0.0,
    )
    picked2 = dark_axis.select(entries, night_intent, deterministic=True)
    assert picked2 is not None
    assert picked2.entry.path == dark.resolve()
    store.close()


def test_external_plugin_direct_intent_emission():
    # External plugin directly emits an intent + hard ceiling without any [[rules]]
    ctx = {
        "solar": {"elevation_deg": 50.0, "is_day": True},
        "biometrics": {
            "online": True,
            "intent": {
                "mood": "recovery",
                "priority": 88,
                "max_brightness": 0.25,
                "warmth": 0.7,
                "tags": {"calm": 1.2, "dramatic": -0.9},
            },
        },
    }
    intent = build_target_intent(ctx, mode="adaptive")
    assert intent.mood == "recovery"
    assert intent.brightness <= 0.25
    assert intent.tags.get("calm", 0.0) > 0.0
    assert intent.tags.get("dramatic", 0.0) < 0.0
    assert "external:biometrics" in intent.contributors


def test_dynamic_active_weights_remove_untagged_ceiling(tmp_path: Path):
    wp_dir = tmp_path / "untagged_dyn"
    exact = _make_png(wp_dir / "exact.png", (95, 95, 95))

    store = CatalogStore(db_path=":memory:")
    store.sync([wp_dir])
    entries = store.list_entries()
    entry = entries[0]

    # Target matches entry's OKLab values exactly, with tags present on intent but NONE on catalog
    intent = build_target_intent(
        {"solar": {"elevation_deg": 20.0, "is_day": True}},
        mode="adaptive",
    )
    intent.brightness = entry.brightness
    intent.warmth = entry.warmth
    intent.chroma = entry.chroma
    intent.busyness = entry.busyness
    intent.contrast = entry.contrast

    scorer = WallpaperScorer(
        visual_weight=0.50,
        tag_weight=0.25,
        palette_weight=0.15,
        taste_weight=0.10,
        dynamic_weights=True,
        temperature=0.0,
    )
    eff, active = scorer.resolve_active_weights(entries, intent)
    assert active["tags"] is False
    assert active["palette"] is False
    assert active["taste"] is False
    assert eff["visual"] == 1.0

    ranked = scorer.rank(entries, intent)
    assert ranked[0].entry.path == exact.resolve()
    assert ranked[0].score > 0.95  # No artificial 0.706 cap!
    store.close()


def test_theme_audio_weather_wind_and_taste_scoring(tmp_path: Path):
    wp_dir = tmp_path / "rich"
    a = _make_png(wp_dir / "a.png", (70, 80, 90))
    b = _make_png(wp_dir / "b.png", (70, 80, 91))
    store = CatalogStore(db_path=":memory:")
    store.sync([wp_dir])
    store.update_tags(a, add=["mood:calm", "season:winter"], artist="Monet")
    store.update_tags(b, add=["vibe:macabre", "season:summer"], artist="Bosch")
    entries = store.list_entries()

    ctx = {
        "solar": {
            "elevation_deg": 5.0,
            "is_day": True,
            "is_morning": True,
            "time_of_day": "sunrise",
            "day_progress": 0.05,
        },
        "weather": {
            "temperature": 11.0,
            "apparent_temperature": 9.5,
            "clouds": 40,
            "precipitation_mm": 0.0,
            "wind_speed": 32.0,
            "wind_intensity": 0.55,
            "is_windy": True,
            "description": "Partly cloudy",
        },
        "system": {"season": "winter", "is_weekend": True, "machine_stress": 0.1},
        "theme": {"color_scheme": "dark", "is_dark": True, "is_dynamic": False, "palette": ["#46505a"]},
        "audio": {"in_call": True, "mic_active": True},
        "taste": {
            "has_signal": True,
            "observations": 5,
            "item_affinities": {str(a.resolve()): 0.85, str(b.resolve()): -0.80},
            "artist_affinities": {"monet": 0.7, "bosch": -0.7},
            "tag_affinities": {},
            "preferred_vector": {},
        },
    }
    intent = build_target_intent(ctx, mode="adaptive")
    assert intent.brightness <= 0.72  # theme dark soft ceiling
    assert intent.busyness <= 0.40  # audio in_call clamp
    assert intent.tags.get("winter", 0.0) > 0.0
    assert intent.tags.get("summer", 0.0) < 0.0
    assert intent.tags.get("macabre", 0.0) < 0.0
    assert "#46505a" in intent.palette
    assert intent.taste.get("has_signal") is True

    scorer = WallpaperScorer(temperature=0.0)
    eff, active = scorer.resolve_active_weights(entries, intent)
    assert all(active.values())  # visual, tags, palette, taste ALL active!
    assert abs(sum(eff.values()) - 1.0) < 1e-6

    ranked = scorer.rank(entries, intent)
    assert ranked[0].entry.path == a.resolve()
    assert ranked[0].breakdown["taste"] > 0.75
    assert ranked[1].breakdown["taste"] < 0.25
    assert ranked[0].score - ranked[1].score > 0.30
    store.close()


def test_orthogonal_weather_signals_stack_and_policy_owns_cozy():
    # Cold + snowing + foggy + windy in mirror mode -> ALL weather signals stack cleanly
    ctx = {
        "solar": {"elevation_deg": 18.0, "zenith_deg": 72.0, "is_day": True},
        "weather": {
            "temperature": -2.0,
            "apparent_temperature": -7.0,
            "humidity": 95,
            "clouds": 95,
            "visibility_m": 600.0,
            "fog_intensity": 0.9,
            "snowfall_cm": 2.0,
            "snow_intensity": 0.67,
            "wind_speed": 35.0,
            "wind_gusts": 48.0,
            "wind_compass": "NW",
            "wind_intensity": 0.65,
            "is_snowing": True,
            "is_foggy": True,
            "is_windy": True,
            "description": "Moderate snow",
        },
        "calendar": {"season": "winter", "is_weekend": False},
    }
    mirror = build_target_intent(ctx, mode="mirror")
    sources = {s["source"] for s in mirror.signal_log}
    assert "weather:thermal" in sources
    assert "weather:snow" in sources
    assert "weather:fog" in sources
    assert "weather:wind" in sources
    assert "calendar:rhythm" in sources
    assert mirror.tags.get("snow", 0.0) > 0.0
    assert mirror.tags.get("fog", 0.0) > 0.0
    assert mirror.tags.get("wind", 0.0) > 0.0

    # Adaptive mode attributes cozy counter-mood to policy, NOT weather sensor
    adaptive = build_target_intent(ctx, mode="adaptive")
    a_sources = {s["source"]: s["group"] for s in adaptive.signal_log}
    assert a_sources.get("policy:cozy_counter") == "policy"
    assert adaptive.mood == "cozy"


def test_reason_always_matches_mood_winner_not_music():
    ctx = {
        "solar": {"elevation_deg": -24.0, "zenith_deg": 114.0, "is_day": False},
        "music": {
            "is_playing": True,
            "artist": "Corb",
            "title": "F-35 Video",
            "palette": ["#2fa7da"],
            "genre": "",
        },
    }
    intent = build_target_intent(ctx, mode="adaptive")
    assert intent.mood == "night"
    assert "Sun night" in intent.reason
    assert "Now playing" not in intent.reason


def test_caelestia_target_uses_set_subcommand_and_legacy_fallback(tmp_path: Path, monkeypatch):
    import types

    wp = _make_png(tmp_path / "wall.png", (80, 100, 120))
    state_dir = tmp_path / "state"
    dispatcher = TargetDispatcher(
        name="caelestia",
        options={"no_smart": True},
        state_dir=state_dir,
    )

    # Primary command uses `caelestia wallpaper set --no-smart <path>`
    cmd = dispatcher._build_command("caelestia", wp, "daylight")
    assert cmd == ["caelestia", "wallpaper", "set", "--no-smart", str(wp.resolve())]

    # If legacy caelestia returns exit 2 on `set`, dispatcher retries with `-f`
    calls = []

    def _fake_run(argv, capture_output=True, text=True, timeout=15):
        calls.append(list(argv))
        if argv[2] == "set":
            return types.SimpleNamespace(returncode=2, stdout="", stderr="unrecognized arguments: set")
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/caelestia" if name == "caelestia" else None)
    monkeypatch.setattr("subprocess.run", _fake_run)

    ok = dispatcher.apply(wp, payload={"mood": "daylight"})
    assert ok is True
    assert calls[0] == ["caelestia", "wallpaper", "set", "--no-smart", str(wp.resolve())]
    assert calls[1] == ["caelestia", "wallpaper", "-f", str(wp.resolve()), "--no-smart"]


def test_palette_policy_mode_and_custom_rules_end_to_end(tmp_path: Path):
    from borealis.config import load_config

    wp_dir = tmp_path / "pal"
    cool_blue = _make_png(wp_dir / "cool_blue.png", (30, 40, 95))
    warm_orange = _make_png(wp_dir / "warm_orange.png", (235, 130, 40))

    cfg_file = tmp_path / "borealis.toml"
    cfg_file.write_text(
        f"""
[general]
target = "none"
wallpaper_dirs = ["{wp_dir}"]

[policy]
mode = "palette"
palette = ["#1e285f", "#89b4fa"]

[[rules]]
name = "aurora_alert"
when = "space.is_storm and not solar.is_day"
mood = "aurora_override"
priority = 100
weight = 1.5
tags = ["aurora", "cosmic"]
palette = ["#00ffaa"]
""".strip()
        + "\n",
        encoding="utf-8",
    )
    cfg = load_config(str(cfg_file))
    assert cfg.policy_mode == "palette"
    assert len(cfg.rules) == 1
    assert cfg.rules[0].name == "aurora_alert"

    # 1. Palette mode locks intent mood & palette when rule doesn't fire
    day_ctx = {
        "solar": {"elevation_deg": 40.0, "is_day": True},
        "space": {"kp_index": 1.0, "is_storm": False},
    }
    pal_intent = build_target_intent(
        day_ctx,
        mode=cfg.policy_mode,
        rules=cfg.rules,
        policy_cfg=cfg.policy_config,
    )
    assert pal_intent.mood == "palette"
    assert "#1e285f" in pal_intent.palette
    assert "policy:palette" in pal_intent.contributors

    store = CatalogStore(db_path=":memory:")
    try:
        store.sync([wp_dir])
        scorer = WallpaperScorer(
            visual_weight=0.1,
            palette_weight=0.9,
            temperature=0.0,
        )
        ranked = scorer.rank(store.list_entries(), pal_intent)
        assert ranked[0].entry.path == cool_blue.resolve()
        assert ranked[0].breakdown["palette"] > ranked[1].breakdown["palette"]
    finally:
        store.close()

    # 2. Custom [[rules]] overrides policy at priority 95 when condition matches
    storm_night_ctx = {
        "solar": {"elevation_deg": -20.0, "is_day": False},
        "space": {"kp_index": 7.0, "is_storm": True},
    }
    rule_intent = build_target_intent(
        storm_night_ctx,
        mode=cfg.policy_mode,
        rules=cfg.rules,
        policy_cfg=cfg.policy_config,
    )
    assert rule_intent.mood == "aurora_override"
    assert "rule:aurora_alert" in rule_intent.contributors
    assert rule_intent.tags.get("aurora", 0.0) > 0.0
    assert "#00ffaa" in rule_intent.palette


def test_solar_flare_signal_emits_solar_flare_intent():
    ctx = {
        "solar": {"elevation_deg": 30.0, "is_day": True},
        "space": {
            "kp_index": 2.1,
            "scale": "G0",
            "is_storm": False,
            "flare_level": 3,
            "flare_scale": "R3",
            "flare_activity": "strong",
            "is_flare": True,
            "radiation_level": 0,
            "radiation_scale": "S0",
        },
    }
    intent = build_target_intent(ctx, mode="adaptive")
    assert intent.mood == "solar_flare"
    assert any(s["source"] == "space:solar_flare" for s in intent.signal_log)
    assert intent.tags.get("solar", 0.0) > 0.0
    assert intent.tags.get("space", 0.0) > 0.0
    assert "Solar flare R3" in intent.reason






