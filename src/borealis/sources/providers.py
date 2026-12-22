"""Built-in upstream telemetry data sources (IP geolocation, Open-Meteo, NOAA SWPC)."""

from __future__ import annotations

import email.utils
import json
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from borealis.sources.base import DataSource, HttpGetFn, RateLimitError

USER_AGENT = "Borealis-Wallpaper-Engine/0.2.0"


def _parse_retry_after(raw: Optional[str]) -> Optional[float]:
    if not raw:
        return None
    text = raw.strip()
    try:
        return max(0.0, float(text))
    except ValueError:
        pass
    try:
        dt = email.utils.parsedate_to_datetime(text)
        return max(0.0, dt.timestamp() - time.time())
    except Exception:
        return None


def http_get_json(url: str, timeout: float = 5.0) -> Any:
    """Fetch JSON over HTTPS with Borealis User-Agent and 429 Retry-After detection."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (429, 503):
            retry_after = _parse_retry_after(
                exc.headers.get("Retry-After") if exc.headers else None
            )
            raise RateLimitError(
                f"HTTP {exc.code} from {url}", retry_after=retry_after
            ) from exc
        raise
    return None


class IPGeolocationSource(DataSource):
    """Resolves approximate geographic coordinates via ipapi.co -> ipwho.is."""

    name = "ip_geolocation"
    description = "IP-based geolocation (ipapi.co with ipwho.is fallback)"
    network = True
    default_ttl = 86400

    def fetch(
        self,
        params: Dict[str, Any],
        http_get: Optional[HttpGetFn] = None,
    ) -> Optional[Dict[str, Any]]:
        getter = http_get or http_get_json

        rate_err: Optional[RateLimitError] = None

        # Primary: ipapi.co
        try:
            payload = getter("https://ipapi.co/json/", 4.0)
            if (
                isinstance(payload, dict)
                and "latitude" in payload
                and "longitude" in payload
                and not payload.get("error")
            ):
                return {
                    "latitude": float(payload["latitude"]),
                    "longitude": float(payload["longitude"]),
                    "city": payload.get("city", "Unknown"),
                    "country": payload.get("country_name", "Unknown"),
                    "source": "ipapi",
                    "online": True,
                }
        except RateLimitError as exc:
            rate_err = exc
        except Exception:
            pass

        # Secondary fallback: ipwho.is
        try:
            payload = getter("https://ipwho.is/", 4.0)
            if isinstance(payload, dict) and payload.get("success"):
                return {
                    "latitude": float(payload["latitude"]),
                    "longitude": float(payload["longitude"]),
                    "city": payload.get("city", "Unknown"),
                    "country": payload.get("country", "Unknown"),
                    "source": "ipwhois",
                    "online": True,
                }
        except RateLimitError as exc:
            rate_err = exc
        except Exception:
            pass

        if rate_err is not None:
            raise rate_err
        return None


class OpenMeteoWeatherSource(DataSource):
    """Fetches current meteorological observations from Open-Meteo Forecast API."""

    name = "open_meteo_weather"
    description = "Open-Meteo real-time meteorology (temp, precip, visibility, wind, pressure)"
    network = True
    default_ttl = 900

    _FULL_FIELDS = (
        "temperature_2m,relative_humidity_2m,apparent_temperature,dew_point_2m,"
        "precipitation,rain,showers,snowfall,weather_code,cloud_cover,visibility,"
        "wind_speed_10m,wind_gusts_10m,wind_direction_10m,surface_pressure"
    )
    _BASIC_FIELDS = (
        "temperature_2m,relative_humidity_2m,apparent_temperature,"
        "precipitation,weather_code,cloud_cover,wind_speed_10m"
    )

    def fetch(
        self,
        params: Dict[str, Any],
        http_get: Optional[HttpGetFn] = None,
    ) -> Optional[Dict[str, Any]]:
        getter = http_get or http_get_json
        lat = float(params.get("latitude", 0.0))
        lon = float(params.get("longitude", 0.0))

        for fields in (self._FULL_FIELDS, self._BASIC_FIELDS):
            url = (
                f"https://api.open-meteo.com/v1/forecast?"
                f"latitude={lat:.4f}&longitude={lon:.4f}&current={fields}"
            )
            try:
                cand = getter(url, 5.0)
                if isinstance(cand, dict) and isinstance(cand.get("current"), dict):
                    return cand
            except RateLimitError:
                raise
            except Exception:
                continue
        return None


class OpenMeteoAirQualitySource(DataSource):
    """Fetches current AQI, PM2.5/PM10, dust, and UV index from Open-Meteo Air Quality API."""

    name = "open_meteo_air_quality"
    description = "Open-Meteo air quality (US/EU AQI, PM2.5, PM10, dust, UV)"
    network = True
    default_ttl = 1800

    def fetch(
        self,
        params: Dict[str, Any],
        http_get: Optional[HttpGetFn] = None,
    ) -> Optional[Dict[str, Any]]:
        getter = http_get or http_get_json
        lat = float(params.get("latitude", 0.0))
        lon = float(params.get("longitude", 0.0))
        url = (
            f"https://air-quality-api.open-meteo.com/v1/air-quality?"
            f"latitude={lat:.4f}&longitude={lon:.4f}"
            f"&current=us_aqi,european_aqi,pm2_5,pm10,dust,uv_index"
        )
        try:
            cand = getter(url, 5.0)
            if isinstance(cand, dict) and isinstance(cand.get("current"), dict):
                return cand
        except RateLimitError:
            raise
        except Exception:
            pass
        return None


class NoaaSwpcSource(DataSource):
    """Shared NOAA Space Weather Prediction Center feed: Kp-index + R/S/G scales."""

    name = "noaa_swpc"
    description = "NOAA SWPC live geomagnetic Kp-index, solar flares (R0-R5), and radiation (S0-S5)"
    network = True
    default_ttl = 900

    def fetch(
        self,
        params: Dict[str, Any],
        http_get: Optional[HttpGetFn] = None,
    ) -> Optional[Dict[str, Any]]:
        getter = http_get or http_get_json

        kp_val: Optional[float] = None
        g_scale: Optional[int] = None
        r_scale: Optional[int] = None
        s_scale: Optional[int] = None
        g_text = ""
        r_text = ""
        s_text = ""

        rate_err: Optional[RateLimitError] = None

        # 1. NOAA R/S/G official scales (single JSON gives flares, radiation, geomagnetic)
        try:
            scales = getter(
                "https://services.swpc.noaa.gov/products/noaa-scales.json", 5.0
            )
            if isinstance(scales, dict) and isinstance(scales.get("0"), dict):
                current = scales["0"]
                for key in ("G", "R", "S"):
                    block = current.get(key)
                    if not isinstance(block, dict):
                        continue
                    try:
                        val = int(block.get("Scale") or 0)
                    except (TypeError, ValueError):
                        val = 0
                    txt = str(block.get("Text") or "").strip().lower()
                    if key == "G":
                        g_scale, g_text = val, txt
                    elif key == "R":
                        r_scale, r_text = val, txt
                    elif key == "S":
                        s_scale, s_text = val, txt
        except RateLimitError as exc:
            rate_err = exc
        except Exception:
            pass

        # 2. Precise 1-minute planetary K-index
        try:
            k_data = getter(
                "https://services.swpc.noaa.gov/json/planetary_k_index_1m.json", 5.0
            )
            if isinstance(k_data, list) and k_data:
                latest = k_data[-1]
                if isinstance(latest, dict):
                    kp_val = float(
                        latest.get("estimated_kp", latest.get("kp_index", 0.0))
                    )
        except RateLimitError as exc:
            rate_err = exc
        except Exception:
            pass

        if kp_val is None and g_scale is None and r_scale is None and s_scale is None:
            if rate_err is not None:
                raise rate_err
            return None

        if kp_val is None:
            kp_val = float(g_scale + 4) if (g_scale and g_scale > 0) else 1.0

        return {
            "kp_index": round(kp_val, 2),
            "g_level": int(g_scale or 0),
            "r_level": int(r_scale or 0),
            "s_level": int(s_scale or 0),
            "g_text": g_text,
            "r_text": r_text,
            "s_text": s_text,
            "online": True,
        }


def build_default_sources() -> List[DataSource]:
    """Instantiate all built-in shared upstream telemetry sources."""
    return [
        IPGeolocationSource(),
        OpenMeteoWeatherSource(),
        OpenMeteoAirQualitySource(),
        NoaaSwpcSource(),
    ]
