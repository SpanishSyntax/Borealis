"""Tests for Borealis v0.2 signal plugins and TTL-aware SignalBus."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from borealis.catalog.store import CatalogStore
from borealis.plugins import (
    DesktopContextPlugin,
    ExternalScriptPlugin,
    LocationPlugin,
    LunarPlugin,
    SignalBus,
    SolarPlugin,
    SpaceWeatherPlugin,
    SystemPlugin,
)


def test_solar_plugin_uses_longitude():
    solar = SolarPlugin()
    west = solar.fetch({"location": {"latitude": 40.0, "longitude": -100.0}})
    east = solar.fetch({"location": {"latitude": 40.0, "longitude": 100.0}})
    assert west["elevation_deg"] != east["elevation_deg"]
    assert "solar_noon_offset_min" in west


def test_lunar_plugin():
    data = LunarPlugin().fetch({})
    assert 0.0 <= data["illumination"] <= 1.0
    assert data["phase"] in (
        "new_moon",
        "waxing_crescent",
        "first_quarter",
        "waxing_gibbous",
        "full_moon",
        "waning_gibbous",
        "last_quarter",
        "waning_crescent",
    )


def test_space_weather_classification():
    storm = SpaceWeatherPlugin._classify_kp(6.3)
    assert storm["is_storm"] is True
    assert storm["scale"] == "G2"
    quiet = SpaceWeatherPlugin._classify_kp(1.5)
    assert quiet["is_storm"] is False
    assert quiet["scale"] == "G0"


def test_system_plugin_hemisphere_and_screentime(tmp_path: Path):
    import datetime

    today = datetime.datetime.now().strftime("%Y-%m-%d")
    st_file = tmp_path / "screentime.json"
    st_file.write_text(
        json.dumps({"days": {today: {"totalSecs": 18000}}}),  # 5 hours
        encoding="utf-8",
    )
    plugin = SystemPlugin(options={"screentime_path": str(st_file), "fatigue_hours": 4.0})
    north = plugin.fetch({"location": {"latitude": 52.0}})
    south = plugin.fetch({"location": {"latitude": -33.8}})
    assert north["season"] != south["season"]
    assert north["today_screentime_hours"] == 5.0
    assert north["is_fatigued"] is True
    assert 0.0 <= north["machine_stress"] <= 1.0


def test_desktop_plugin_focus_session(tmp_path: Path):
    focus_file = tmp_path / "focus_session.json"
    focus_file.write_text(
        json.dumps(
            {
                "sessionActive": True,
                "running": True,
                "phase": "focus",
                "subject": "Control Theory",
                "dndEngaged": True,
            }
        ),
        encoding="utf-8",
    )
    plugin = DesktopContextPlugin(options={"focus_session_path": str(focus_file)})
    data = plugin.fetch({})
    assert data["focus_active"] is True
    assert data["focus_phase"] == "focus"
    assert data["focus_subject"] == "Control Theory"


def test_external_script_plugin():
    plugin = ExternalScriptPlugin(
        name="custom_hrv",
        command=[sys.executable, "-c", 'print(\'{"hrv": 42, "stressed": true}\')'],
        ttl=60,
    )
    data = plugin.fetch({})
    assert data["online"] is True
    assert data["hrv"] == 42
    assert data["stressed"] is True


def test_signal_bus_respects_location_ttl_on_force(tmp_path: Path):
    calls = {"loc": 0, "solar": 0}

    class CountingLocation(LocationPlugin):
        def fetch(self, context):
            calls["loc"] += 1
            return {"latitude": 52.0, "longitude": 4.35, "source": "manual", "online": True}

    class CountingSolar(SolarPlugin):
        def fetch(self, context):
            calls["solar"] += 1
            return super().fetch(context)

    store = CatalogStore(db_path=tmp_path / "cache.db")
    try:
        bus = SignalBus(plugins=[CountingLocation(ttl=86400), CountingSolar(ttl=60)], store=store)
        bus.collect(force=False)
        assert calls["loc"] == 1
        assert calls["solar"] == 1

        # Generic force=True refreshes solar without thrashing 24h location TTL
        bus.collect(force=True)
        assert calls["loc"] == 1
        assert calls["solar"] == 2
    finally:
        store.close()


def test_plugin_name_collision_namespaces_or_replaces():
    from borealis.plugins import build_plugins

    # Colliding external plugin without replace=True gets namespaced instead of silently overwriting
    plugins = build_plugins(
        external_configs=[
            {"name": "weather", "command": [sys.executable, "-c", "print('{}')"]}
        ]
    )
    names = [p.name for p in plugins]
    assert "weather" in names
    assert "external.weather" in names

    # With replace=True, external plugin cleanly replaces built-in
    replaced = build_plugins(
        external_configs=[
            {
                "name": "weather",
                "command": [sys.executable, "-c", "print('{}')"],
                "replace": True,
            }
        ]
    )
    rep_names = [p.name for p in replaced]
    assert rep_names.count("weather") == 1
    assert "external.weather" not in rep_names
    weather_p = next(p for p in replaced if p.name == "weather")
    assert isinstance(weather_p, ExternalScriptPlugin)


def test_theme_plugin_reads_caelestia_static_and_dynamic_schemes(tmp_path: Path):
    from borealis.plugins import ThemePlugin

    # Static theme (gruvbox) -> emits dark mode and representative palette
    static_file = tmp_path / "scheme_static.json"
    static_file.write_text(
        json.dumps(
            {
                "name": "gruvbox",
                "flavour": "soft",
                "mode": "dark",
                "colours": {
                    "primary": "ffb878",
                    "secondary": "e5bfa1",
                    "background": "18120e",
                },
            }
        ),
        encoding="utf-8",
    )
    t_static = ThemePlugin(options={"scheme_path": str(static_file)})
    d_static = t_static.fetch({})
    assert d_static["color_scheme"] == "dark"
    assert d_static["is_dark"] is True
    assert d_static["is_dynamic"] is False
    assert "#ffb878" in d_static["palette"]

    # Dynamic wallpaper-derived theme -> emits mode, skips palette to prevent feedback loop
    dyn_file = tmp_path / "scheme_dyn.json"
    dyn_file.write_text(
        json.dumps(
            {
                "name": "dynamic",
                "mode": "light",
                "colours": {"primary": "112233"},
            }
        ),
        encoding="utf-8",
    )
    t_dyn = ThemePlugin(options={"scheme_path": str(dyn_file)})
    d_dyn = t_dyn.fetch({})
    assert d_dyn["color_scheme"] == "light"
    assert d_dyn["is_dynamic"] is True
    assert d_dyn["palette"] == []


def test_taste_plugin_learns_keeps_and_quick_skips(tmp_path: Path):
    import time

    from PIL import Image

    from borealis.plugins import TastePlugin

    wp_dir = tmp_path / "walls"
    wp_dir.mkdir()
    liked = wp_dir / "monet.png"
    skipped = wp_dir / "hell.png"
    Image.new("RGB", (64, 64), (180, 190, 210)).save(liked, "PNG")
    Image.new("RGB", (64, 64), (30, 20, 15)).save(skipped, "PNG")

    store = CatalogStore(db_path=tmp_path / "taste.db")
    try:
        store.sync([wp_dir])
        store.update_tags(liked, add=["mood:calm"], artist="Monet")
        store.update_tags(skipped, add=["vibe:macabre"], artist="Bosch")

        now = time.time()
        # Insert chronological history: skipped replaced after 20s, liked kept for 900s
        cur = store._conn.cursor()
        cur.execute(
            "INSERT INTO history (path, mood, policy, score, shown_at) VALUES (?, ?, ?, ?, ?)",
            (str(skipped.resolve()), "daylight", "adaptive", 0.64, now - 1000.0),
        )
        cur.execute(
            "INSERT INTO history (path, mood, policy, score, shown_at) VALUES (?, ?, ?, ?, ?)",
            (str(liked.resolve()), "daylight", "adaptive", 0.72, now - 980.0),
        )
        cur.execute(
            "INSERT INTO history (path, mood, policy, score, shown_at) VALUES (?, ?, ?, ?, ?)",
            (str(liked.resolve()), "daylight", "manual", 1.0, now - 80.0),
        )
        store._conn.commit()

        plugin = TastePlugin(store=store, options={"min_observations": 2})
        data = plugin.fetch({})
        assert data["has_signal"] is True
        assert data["skip_events"] >= 1
        assert data["keep_events"] >= 1
        assert data["item_affinities"][str(liked.resolve())] > 0.0
        assert data["item_affinities"][str(skipped.resolve())] < 0.0
        assert data["artist_affinities"]["monet"] > 0.0
        assert data["artist_affinities"]["bosch"] < 0.0
    finally:
        store.close()


def test_solar_plugin_emits_sunrise_morning_progress():
    solar = SolarPlugin()
    data = solar.fetch({"location": {"latitude": 52.0, "longitude": 4.35}})
    assert data["time_of_day"] in (
        "night",
        "dawn",
        "sunrise",
        "morning",
        "midday",
        "afternoon",
        "sunset",
        "dusk",
    )
    assert 0.0 <= data["day_progress"] <= 1.0
    assert isinstance(data["is_morning"], bool)


def test_music_plugin_caches_remote_https_art_palette(tmp_path: Path, monkeypatch):
    import io

    from PIL import Image

    from borealis.plugins import MusicPlugin

    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (220, 120, 40)).save(buf, "PNG")
    png_bytes = buf.getvalue()

    class _DummyResp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, n=-1):
            return png_bytes

    calls = {"n": 0}

    def _fake_urlopen(req, timeout=2.5):
        calls["n"] += 1
        return _DummyResp()

    monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)
    plugin = MusicPlugin(options={"art_cache_dir": str(tmp_path / "art")})
    pal1 = plugin._palette_from_art("https://example.com/cover.png")
    pal2 = plugin._palette_from_art("https://example.com/cover.png")
    assert len(pal1) >= 1
    assert pal1 == pal2
    assert calls["n"] == 1  # second call hit JSON cache


def test_calendar_and_solar_zenith_and_plugin_affects():
    from borealis.plugins import BUILTIN_PLUGINS, CalendarPlugin

    north = CalendarPlugin().fetch({"location": {"latitude": 52.0}})
    south = CalendarPlugin().fetch({"location": {"latitude": -33.8}})
    assert north["season"] != south["season"]
    assert isinstance(north["is_weekend"], bool)

    sol = SolarPlugin().fetch({"location": {"latitude": 52.0, "longitude": 4.35}})
    assert abs((sol["elevation_deg"] + sol["zenith_deg"]) - 90.0) < 0.05
    assert 0.0 <= sol["azimuth_deg"] <= 360.0

    # Every built-in plugin exposes human-readable affects metadata
    for cls in BUILTIN_PLUGINS:
        assert cls.affects, f"{cls.__name__} missing affects metadata"


def test_music_plugin_ignores_browsers_by_default(monkeypatch):
    import types

    from borealis.plugins import MusicPlugin

    seen_cmds = []

    def _fake_run(cmd, capture_output=True, text=True, timeout=1.5):
        seen_cmds.append(cmd)
        return types.SimpleNamespace(
            returncode=0,
            stdout="Playing\tfirefox\tCorb\tF-35\t\t\t\n",
        )

    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/playerctl")
    monkeypatch.setattr("subprocess.run", _fake_run)

    plugin = MusicPlugin()
    data = plugin.fetch({})
    assert any("--ignore-player=" in arg and "firefox" in arg for arg in seen_cmds[0])
    assert data["is_playing"] is False  # filtered even if playerctl returned firefox


def test_desktop_plugin_ignores_hyprland_maximize_mode(monkeypatch):
    import types

    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "test-sig")
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/hyprctl" if name == "hyprctl" else None)

    def _make_runner(ws_payload, win_payload, clients_payload):
        def _fake_run(cmd, capture_output=True, text=True, timeout=1.5):
            sub = cmd[1]
            if sub == "activeworkspace":
                out = json.dumps(ws_payload)
            elif sub == "activewindow":
                out = json.dumps(win_payload)
            elif sub == "clients":
                out = json.dumps(clients_payload)
            else:
                out = "{}"
            return types.SimpleNamespace(returncode=0, stdout=out, stderr="")

        return _fake_run

    # Case 1: Hyprland maximized (fullscreen=1) sets workspace hasfullscreen=True, must NOT pause
    monkeypatch.setattr(
        "subprocess.run",
        _make_runner(
            {"id": 1, "name": "1", "hasfullscreen": True},
            {"class": "kitty", "fullscreen": 1},
            [
                {
                    "mapped": True,
                    "hidden": False,
                    "visible": True,
                    "workspace": {"id": 1},
                    "fullscreen": 1,
                }
            ],
        ),
    )
    data = DesktopContextPlugin().fetch({})
    assert data["is_fullscreen"] is False
    assert data["active_app"] == "kitty"

    # Case 2: Genuine fullscreen (fullscreen=2) triggers is_fullscreen=True
    monkeypatch.setattr(
        "subprocess.run",
        _make_runner(
            {"id": 1, "name": "1", "hasfullscreen": True},
            {"class": "mpv", "fullscreen": 2},
            [],
        ),
    )
    data_fs = DesktopContextPlugin().fetch({})
    assert data_fs["is_fullscreen"] is True

    # Case 3: Floating dialog focused over a visible fullscreen=2 window on the active workspace
    monkeypatch.setattr(
        "subprocess.run",
        _make_runner(
            {"id": 1, "name": "1", "hasfullscreen": True},
            {"class": "pavucontrol", "fullscreen": 0},
            [
                {
                    "mapped": True,
                    "hidden": False,
                    "visible": True,
                    "workspace": {"id": 1},
                    "fullscreen": 2,
                }
            ],
        ),
    )
    data_bg_fs = DesktopContextPlugin().fetch({})
    assert data_bg_fs["is_fullscreen"] is True




