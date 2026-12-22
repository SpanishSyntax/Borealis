"""Base DataSource interface and shared, deduplicated SourceHub polling layer."""

from __future__ import annotations

import json
import logging
import time
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Tuple

if TYPE_CHECKING:
    from borealis.catalog.store import CatalogStore

logger = logging.getLogger("borealis.sources")

HttpGetFn = Callable[[str, float], Any]


def _normalize_params_key(params: Optional[Dict[str, Any]]) -> str:
    if not params:
        return ""
    try:
        return json.dumps(params, sort_keys=True, separators=(",", ":"))
    except Exception:
        return str(sorted(params.items()))


class DataSource(ABC):
    """Raw upstream data source (HTTP API, system feed, etc.) decoupled from plugins."""

    name: str = "base"
    description: str = ""
    network: bool = True
    default_ttl: int = 900

    def __init__(self, ttl: Optional[int] = None) -> None:
        self.ttl = self.default_ttl if ttl is None else max(0, int(ttl))

    @abstractmethod
    def fetch(
        self,
        params: Dict[str, Any],
        http_get: Optional[HttpGetFn] = None,
    ) -> Optional[Dict[str, Any]]:
        """Perform the raw upstream fetch and return a JSON-serializable dict, or None."""

    def info(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "network": self.network,
            "ttl": self.ttl,
        }


class SourceHub:
    """Shared polling & caching layer so multiple plugins reuse upstream sources without re-polling."""

    def __init__(
        self,
        sources: Optional[List[DataSource]] = None,
        store: Optional["CatalogStore"] = None,
    ) -> None:
        self._sources: Dict[str, DataSource] = {}
        for src in sources or []:
            self.register(src)
        self.store = store
        # Per-process cache: (source_name, params_key) -> (fetched_at, payload)
        self._mem_cache: Dict[Tuple[str, str], Tuple[float, Dict[str, Any]]] = {}
        # Single-run dedup cache cleared on begin_run()
        self._run_cache: Dict[Tuple[str, str], Optional[Dict[str, Any]]] = {}

    def register(self, source: DataSource) -> None:
        self._sources[source.name] = source

    def has(self, name: str) -> bool:
        return name in self._sources

    def begin_run(self) -> None:
        """Reset single-run deduplication cache before a SignalBus.collect() pass."""
        self._run_cache.clear()

    def _cache_key(self, name: str) -> str:
        return f"source:{name}"

    def _read_cached(
        self, name: str, params_key: str
    ) -> Optional[Tuple[float, Dict[str, Any]]]:
        mem = self._mem_cache.get((name, params_key))
        if mem is not None:
            return mem
        if not self.store:
            return None
        try:
            persisted = self.store.get_signal_cache(self._cache_key(name))
            if not persisted:
                return None
            fetched_at, wrapper = persisted
            if not isinstance(wrapper, dict):
                return None
            if wrapper.get("_params_key", "") != params_key:
                return None
            payload = wrapper.get("payload")
            if isinstance(payload, dict):
                self._mem_cache[(name, params_key)] = (fetched_at, payload)
                return fetched_at, payload
        except Exception:
            pass
        return None

    def _write_cached(
        self, name: str, params_key: str, fetched_at: float, payload: Dict[str, Any]
    ) -> None:
        self._mem_cache[(name, params_key)] = (fetched_at, payload)
        if not self.store:
            return
        try:
            self.store.set_signal_cache(
                self._cache_key(name),
                fetched_at,
                {"_params_key": params_key, "payload": payload},
            )
        except Exception:
            pass

    def get(
        self,
        name: str,
        params: Optional[Dict[str, Any]] = None,
        ttl: Optional[int] = None,
        force: bool = False,
        offline: bool = False,
        http_get: Optional[HttpGetFn] = None,
    ) -> Optional[Dict[str, Any]]:
        """Fetch or reuse a cached payload for `name` with single-run deduplication."""
        source = self._sources.get(name)
        if source is None:
            logger.warning("Requested unknown source '%s'", name)
            return None

        params_dict = dict(params or {})
        params_key = _normalize_params_key(params_dict)
        cache_id = (name, params_key)

        # 1. Deduplicate within a single collect() pass even when force=True
        if cache_id in self._run_cache:
            return self._run_cache[cache_id]

        now = time.time()
        effective_ttl = source.ttl if ttl is None else max(0, int(ttl))
        cached = self._read_cached(name, params_key)

        # 2. Offline guard for network sources: return cached payload or None
        if offline and source.network:
            result = cached[1] if cached is not None else None
            self._run_cache[cache_id] = result
            return result

        # 3. Serve fresh TTL cache unless forced
        if (
            not force
            and cached is not None
            and effective_ttl > 0
            and (now - cached[0]) < effective_ttl
        ):
            self._run_cache[cache_id] = cached[1]
            return cached[1]

        # 4. Perform upstream poll once
        try:
            fresh = source.fetch(params_dict, http_get=http_get)
            if isinstance(fresh, dict):
                if effective_ttl >= 30:
                    self._write_cached(name, params_key, now, fresh)
                else:
                    self._mem_cache[cache_id] = (now, fresh)
                self._run_cache[cache_id] = fresh
                return fresh
        except Exception as exc:
            logger.warning("Source '%s' failed: %s", name, exc)

        # 5. Stale fallback if upstream failed
        fallback = cached[1] if cached is not None else None
        self._run_cache[cache_id] = fallback
        return fallback

    def list_sources(self) -> List[Dict[str, Any]]:
        return [src.info() for src in self._sources.values()]
