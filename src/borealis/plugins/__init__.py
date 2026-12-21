"""Signal plugin registry and factory for Borealis v0.2."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Set, Type

from borealis.plugins.audio import AudioContextPlugin
from borealis.plugins.base import SignalBus, SignalPlugin
from borealis.plugins.calendar import CalendarPlugin
from borealis.plugins.desktop import DesktopContextPlugin
from borealis.plugins.environmental import (
    AirQualityPlugin,
    LocationPlugin,
    LunarPlugin,
    SolarPlugin,
    SpaceWeatherPlugin,
    WeatherPlugin,
)
from borealis.plugins.external import ExternalScriptPlugin
from borealis.plugins.music import MusicPlugin
from borealis.plugins.system import SystemPlugin
from borealis.plugins.taste import TastePlugin
from borealis.plugins.theme import ThemePlugin

if TYPE_CHECKING:
    from borealis.catalog.store import CatalogStore

logger = logging.getLogger("borealis.plugins")

# Execution order matters: location -> weather/air_quality/space -> solar/lunar/calendar -> system -> theme -> desktop/audio/music -> taste
BUILTIN_PLUGINS: List[Type[SignalPlugin]] = [
    LocationPlugin,
    WeatherPlugin,
    AirQualityPlugin,
    SpaceWeatherPlugin,
    SolarPlugin,
    LunarPlugin,
    CalendarPlugin,
    SystemPlugin,
    ThemePlugin,
    DesktopContextPlugin,
    AudioContextPlugin,
    MusicPlugin,
    TastePlugin,
]


def build_plugins(
    plugin_configs: Optional[Dict[str, Any]] = None,
    external_configs: Optional[List[Dict[str, Any]]] = None,
    manual_lat: Optional[float] = None,
    manual_lon: Optional[float] = None,
    default_telemetry_ttl: int = 900,
    store: Optional["CatalogStore"] = None,
) -> List[SignalPlugin]:
    """Instantiate built-in and external signal plugins with collision protection."""
    plugin_configs = plugin_configs or {}
    instances: List[SignalPlugin] = []
    by_name: Dict[str, int] = {}

    for cls in BUILTIN_PLUGINS:
        pcfg = plugin_configs.get(cls.name, {})
        if not isinstance(pcfg, dict):
            pcfg = {}
        enabled = bool(pcfg.get("enabled", True))
        ttl = pcfg.get("interval", pcfg.get("ttl"))
        if ttl is None and cls.name in ("weather", "space"):
            ttl = default_telemetry_ttl

        if cls is LocationPlugin:
            inst: SignalPlugin = LocationPlugin(
                manual_lat=manual_lat,
                manual_lon=manual_lon,
                ttl=ttl,
                enabled=enabled,
                options=pcfg,
            )
        elif cls is TastePlugin:
            inst = TastePlugin(
                store=store,
                ttl=ttl,
                enabled=enabled,
                options=pcfg,
            )
        else:
            inst = cls(ttl=ttl, enabled=enabled, options=pcfg)
        by_name[inst.name] = len(instances)
        instances.append(inst)

    seen_external: Set[str] = set()
    for ext in external_configs or []:
        if not isinstance(ext, dict):
            continue
        raw_name = str(ext.get("name", "")).strip()
        cmd = ext.get("command")
        if not raw_name or not isinstance(cmd, list) or not cmd:
            continue

        replace = bool(ext.get("replace", False))
        final_name = raw_name

        if raw_name in by_name and not replace:
            final_name = f"external.{raw_name}"
            logger.warning(
                "External plugin '%s' collides with built-in plugin; namespacing as '%s' (set replace = true to override).",
                raw_name,
                final_name,
            )
        elif final_name in seen_external:
            suffix = 2
            while f"{final_name}_{suffix}" in seen_external:
                suffix += 1
            logger.warning(
                "Duplicate external plugin name '%s'; renaming to '%s_%d'.",
                final_name,
                final_name,
                suffix,
            )
            final_name = f"{final_name}_{suffix}"

        ext_inst = ExternalScriptPlugin(
            name=final_name,
            command=[str(c) for c in cmd],
            ttl=int(ext.get("interval", ext.get("ttl", 300))),
            timeout=float(ext.get("timeout", 5.0)),
            description=str(ext.get("description", "")),
            enabled=bool(ext.get("enabled", True)),
            options=ext,
        )

        if raw_name in by_name and replace:
            instances[by_name[raw_name]] = ext_inst
        else:
            by_name[final_name] = len(instances)
            instances.append(ext_inst)
        seen_external.add(final_name)

    return instances


__all__ = [
    "SignalPlugin",
    "SignalBus",
    "LocationPlugin",
    "SolarPlugin",
    "LunarPlugin",
    "WeatherPlugin",
    "AirQualityPlugin",
    "SpaceWeatherPlugin",
    "CalendarPlugin",
    "SystemPlugin",
    "ThemePlugin",
    "DesktopContextPlugin",
    "AudioContextPlugin",
    "MusicPlugin",
    "TastePlugin",
    "ExternalScriptPlugin",
    "BUILTIN_PLUGINS",
    "build_plugins",
]
