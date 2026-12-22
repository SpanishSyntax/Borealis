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


class RateLimitError(RuntimeError):
    """Raised when an upstream HTTP source responds with 429 / 503 rate limiting."""

    def __init__(self, message: str = "rate limited", retry_after: Optional[float] = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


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
        base_backoff: float = 60.0,
        max_backoff: float = 3600.0,
    ) -> None:
        self._sources: Dict[str, DataSource] = {}
        for src in sources or []:
            self.register(src)
        self.store = store
        self.base_backoff = max(1.0, float(base_backoff))
        self.max_backoff = max(self.base_backoff, float(max_backoff))
        # Per-process cache: (source_name, params_key) -> (fetched_at, wrapper)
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

    def _read_entry(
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
            self._mem_cache[(name, params_key)] = (fetched_at, wrapper)
            return fetched_at, wrapper
        except Exception:
            pass
        return None

    def _write_entry(
        self,
        name: str,
        params_key: str,
        fetched_at: float,
        payload: Optional[Dict[str, Any]],
        failures: int = 0,
        retry_after_ts: float = 0.0,
        persist: bool = True,
    ) -> None:
        wrapper: Dict[str, Any] = {
            "_params_key": params_key,
            "payload": payload,
            "failures": int(failures),
            "retry_after_ts": float(retry_after_ts),
        }
        self._mem_cache[(name, params_key)] = (fetched_at, wrapper)
        if not persist or not self.store:
            return
        try:
            self.store.set_signal_cache(
                self._cache_key(name),
                fetched_at,
                wrapper,
            )
        except Exception:
            pass

    def _record_failure(
        self,
        name: str,
        params_key: str,
        now: float,
        existing_fetched_at: float,
        stale_payload: Optional[Dict[str, Any]],
        prev_failures: int,
        retry_after: Optional[float] = None,
    ) -> None:
        failures = prev_failures + 1
        exp_delay = min(self.max_backoff, self.base_backoff * (2 ** (failures - 1)))
        delay = max(exp_delay, float(retry_after)) if retry_after is not None else exp_delay
        delay = min(self.max_backoff, max(self.base_backoff, delay))
        self._write_entry(
            name=name,
            params_key=params_key,
            fetched_at=existing_fetched_at,
            payload=stale_payload,
            failures=failures,
            retry_after_ts=now + delay,
            persist=True,
        )
        logger.debug(
            "Source '%s' backing off for %.0fs (failure #%d)",
            name,
            delay,
            failures,
        )

    def get(
        self,
        name: str,
        params: Optional[Dict[str, Any]] = None,
        ttl: Optional[int] = None,
        force: bool = False,
        offline: bool = False,
        http_get: Optional[HttpGetFn] = None,
    ) -> Optional[Dict[str, Any]]:
        """Fetch or reuse a cached payload for `name` with single-run dedup & failure backoff."""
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
        entry = self._read_entry(name, params_key)
        fetched_at = entry[0] if entry is not None else 0.0
        wrapper = entry[1] if entry is not None else {}
        stale_payload = wrapper.get("payload") if isinstance(wrapper.get("payload"), dict) else None
        prev_failures = int(wrapper.get("failures", 0) or 0)
        retry_after_ts = float(wrapper.get("retry_after_ts", 0.0) or 0.0)

        # 2. Offline guard for network sources: return cached payload or None
        if offline and source.network:
            self._run_cache[cache_id] = stale_payload
            return stale_payload

        # 3. Active persistent backoff guard (prevents hammering 429 / down APIs across CLI runs)
        if not force and retry_after_ts > now:
            self._run_cache[cache_id] = stale_payload
            return stale_payload

        # 4. Serve fresh TTL cache unless forced
        if (
            not force
            and stale_payload is not None
            and effective_ttl > 0
            and (now - fetched_at) < effective_ttl
        ):
            self._run_cache[cache_id] = stale_payload
            return stale_payload

        # 5. Perform upstream poll once
        retry_hint: Optional[float] = None
        try:
            fresh = source.fetch(params_dict, http_get=http_get)
            if isinstance(fresh, dict):
                self._write_entry(
                    name=name,
                    params_key=params_key,
                    fetched_at=now,
                    payload=fresh,
                    failures=0,
                    retry_after_ts=0.0,
                    persist=(effective_ttl >= 30),
                )
                self._run_cache[cache_id] = fresh
                return fresh
        except RateLimitError as exc:
            retry_hint = exc.retry_after
            logger.warning("Source '%s' rate-limited: %s", name, exc)
        except Exception as exc:
            logger.warning("Source '%s' failed: %s", name, exc)

        # 6. Record persistent exponential backoff and serve stale fallback
        if source.network:
            self._record_failure(
                name=name,
                params_key=params_key,
                now=now,
                existing_fetched_at=fetched_at,
                stale_payload=stale_payload,
                prev_failures=prev_failures,
                retry_after=retry_hint,
            )
        self._run_cache[cache_id] = stale_payload
        return stale_payload

    def list_sources(self) -> List[Dict[str, Any]]:
        now = time.time()
        out: List[Dict[str, Any]] = []
        for src in self._sources.values():
            meta = src.info()
            failures = 0
            backoff_rem = 0.0
            for (sname, _), (_, wrap) in self._mem_cache.items():
                if sname == src.name:
                    failures = max(failures, int(wrap.get("failures", 0) or 0))
                    rem = float(wrap.get("retry_after_ts", 0.0) or 0.0) - now
                    if rem > backoff_rem:
                        backoff_rem = rem
            meta["failures"] = failures
            meta["backoff_remaining"] = round(backoff_rem, 1)
            out.append(meta)
        return out
