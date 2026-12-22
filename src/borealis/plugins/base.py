"""Base plugin interface and persistent TTL-aware SignalBus."""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, Callable, Dict, Iterable, List, Optional

from borealis.sources import SourceHub, build_default_sources

if TYPE_CHECKING:
    from borealis.catalog.store import CatalogStore

logger = logging.getLogger("borealis.plugins")


class SignalPlugin(ABC):
    """Abstract base class for a Borealis telemetry/context signal plugin."""

    name: str = "base"
    description: str = ""
    affects: List[str] = []
    default_ttl: int = 900
    capabilities: List[str] = []
    network: bool = False
    source_name: str = "local"

    def __init__(
        self,
        ttl: Optional[int] = None,
        enabled: bool = True,
        options: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.ttl = self.default_ttl if ttl is None else max(0, int(ttl))
        self.enabled = enabled
        self.options = options or {}
        self._last_fetched: float = 0.0
        self._cached: Dict[str, Any] = {}
        self.sources: Optional[SourceHub] = None
        self._current_force: bool = False
        self._current_offline: bool = False

    def get_source(
        self,
        name: str,
        params: Optional[Dict[str, Any]] = None,
        ttl: Optional[int] = None,
        http_get: Optional[Callable[[str, float], Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Read a shared upstream data source via the injected SourceHub."""
        hub = self.sources
        if hub is None:
            hub = SourceHub(sources=build_default_sources())
        return hub.get(
            name,
            params=params,
            ttl=ttl,
            force=self._current_force,
            offline=self._current_offline,
            http_get=http_get,
        )

    @abstractmethod
    def fetch(self, context: Dict[str, Any]) -> Dict[str, Any]:
        """Collect fresh signal data. Receives outputs of previously executed plugins."""

    def load_cache(self, fetched_at: float, payload: Dict[str, Any]) -> None:
        self._last_fetched = fetched_at
        self._cached = payload

    def update(
        self,
        context: Dict[str, Any],
        now: float,
        force: bool = False,
    ) -> Dict[str, Any]:
        """Return cached data if within this plugin's TTL, else fetch fresh."""
        if (
            not force
            and self._cached
            and self.ttl > 0
            and (now - self._last_fetched) < self.ttl
        ):
            return self._cached

        try:
            self._current_force = force
            data = self.fetch(context)
            if isinstance(data, dict):
                self._cached = data
                self._last_fetched = now
                return data
        except Exception as exc:
            logger.warning("Plugin '%s' failed: %s", self.name, exc)
        finally:
            self._current_force = False

        if self._cached:
            return self._cached
        return {"online": False, "error": f"plugin {self.name} unavailable"}

    def info(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "affects": list(self.affects),
            "enabled": self.enabled,
            "ttl": self.ttl,
            "network": self.network,
            "source": self.source_name,
            "capabilities": list(self.capabilities),
            "last_fetched": self._last_fetched,
        }


class SignalBus:
    """Coordinates enabled signal plugins with per-plugin TTL, shared SourceHub, and SQLite persistence."""

    def __init__(
        self,
        plugins: List[SignalPlugin],
        store: Optional["CatalogStore"] = None,
        sources: Optional[SourceHub] = None,
    ) -> None:
        self.plugins = plugins
        self.store = store
        self.sources = sources or SourceHub(
            sources=build_default_sources(),
            store=store,
        )
        for plugin in self.plugins:
            plugin.sources = self.sources
        self._load_persisted_caches()

    def _load_persisted_caches(self) -> None:
        if not self.store:
            return
        for plugin in self.plugins:
            cached = self.store.get_signal_cache(plugin.name)
            if cached:
                fetched_at, payload = cached
                plugin.load_cache(fetched_at, payload)

    def collect(
        self,
        force: bool = False,
        force_plugins: Optional[Iterable[str]] = None,
        offline: bool = False,
    ) -> Dict[str, Any]:
        """Collect merged context from all enabled plugins respecting per-plugin TTLs.

        Note: `force=True` refreshes non-location plugins (or explicit `force_plugins`),
        while honoring location's 24h TTL unless 'location' is explicitly forced.
        """
        now = time.time()
        forced_set = set(force_plugins) if force_plugins else set()
        context: Dict[str, Any] = {}
        self.sources.begin_run()

        for plugin in self.plugins:
            if not plugin.enabled:
                continue

            plugin._current_offline = offline
            if offline and plugin.network:
                if plugin._cached:
                    context[plugin.name] = plugin._cached
                else:
                    context[plugin.name] = {"online": False}
                continue

            should_force = (plugin.name in forced_set) or (
                force and plugin.name != "location"
            )
            prev_ts = plugin._last_fetched
            data = plugin.update(context, now, force=should_force)
            context[plugin.name] = data

            if self.store and plugin._last_fetched > prev_ts and plugin.ttl >= 30:
                try:
                    self.store.set_signal_cache(plugin.name, plugin._last_fetched, data)
                except Exception:
                    pass

        return context

    def list_plugins(self) -> List[Dict[str, Any]]:
        return [p.info() for p in self.plugins]
