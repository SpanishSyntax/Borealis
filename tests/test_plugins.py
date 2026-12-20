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
