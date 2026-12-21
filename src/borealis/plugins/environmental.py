"""Environmental & astronomical plugins: location, solar, lunar, weather, AQI, space."""

from __future__ import annotations

import datetime
import json
import math
import urllib.request
from typing import Any, Dict, Optional

from borealis.plugins.base import SignalPlugin

USER_AGENT = "Borealis-Wallpaper-Engine/0.2.0"

# WMO Weather Interpretation Codes (Open-Meteo)
WMO_DESCRIPTIONS: Dict[int, str] = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    56: "Light freezing drizzle",
    57: "Dense freezing drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Light freezing rain",
    67: "Heavy freezing rain",
    71: "Slight snow",
    73: "Moderate snow",
    75: "Heavy snow",
    77: "Snow grains",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}


def _http_get_json(url: str, timeout: float = 5.0) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if resp.status == 200:
            return json.loads(resp.read().decode("utf-8"))
    return None


class LocationPlugin(SignalPlugin):
    """Determines geographical coordinates via manual config or IP geolocation."""

    name = "location"
    description = "Geographic coordinates (manual override or IP geolocation)"
    default_ttl = 86400
    capabilities = ["latitude", "longitude", "city", "country", "source"]
    network = True

    def __init__(
        self,
        manual_lat: Optional[float] = None,
        manual_lon: Optional[float] = None,
        fallback_lat: float = 0.0,
        fallback_lon: float = 0.0,
        ttl: Optional[int] = None,
        enabled: bool = True,
        options: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(ttl=ttl, enabled=enabled, options=options)
        self.manual_lat = (
            manual_lat if manual_lat is not None else self.options.get("latitude")
        )
        self.manual_lon = (
            manual_lon if manual_lon is not None else self.options.get("longitude")
        )
        self.fallback_lat = float(self.options.get("fallback_lat", fallback_lat))
        self.fallback_lon = float(self.options.get("fallback_lon", fallback_lon))
        if self.manual_lat is not None and self.manual_lon is not None:
            self.network = False

    def fetch(self, context: Dict[str, Any]) -> Dict[str, Any]:
        if self.manual_lat is not None and self.manual_lon is not None:
            return {
                "latitude": float(self.manual_lat),
                "longitude": float(self.manual_lon),
                "city": str(self.options.get("city", "Configured")),
                "country": str(self.options.get("country", "Configured")),
                "source": "manual",
                "online": True,
            }

        # Primary: ipapi.co
        try:
            payload = _http_get_json("https://ipapi.co/json/", timeout=4.0)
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
        except Exception:
            pass

        # Secondary fallback: ipwho.is (HTTPS, no key, generous limit)
        try:
            payload = _http_get_json("https://ipwho.is/", timeout=4.0)
            if isinstance(payload, dict) and payload.get("success"):
                return {
                    "latitude": float(payload["latitude"]),
                    "longitude": float(payload["longitude"]),
                    "city": payload.get("city", "Unknown"),
                    "country": payload.get("country", "Unknown"),
                    "source": "ipwhois",
                    "online": True,
                }
        except Exception:
            pass

        return {
            "latitude": self.fallback_lat,
            "longitude": self.fallback_lon,
            "city": "Fallback",
            "country": "Fallback",
            "source": "fallback",
            "online": False,
        }


class SolarPlugin(SignalPlugin):
    """Astronomical solar elevation using UTC, longitude, and equation of time."""

    name = "solar"
    description = "True astronomical solar elevation, golden/blue hour, and cloud-adjusted lumens"
    default_ttl = 60
    capabilities = [
        "elevation_deg",
        "sin_elevation",
        "estimated_lumens",
        "phase",
        "time_of_day",
        "day_progress",
        "is_day",
        "is_morning",
        "is_afternoon",
        "is_crepuscular",
        "solar_noon_offset_min",
    ]
    network = False

    def fetch(self, context: Dict[str, Any]) -> Dict[str, Any]:
        location = context.get("location", {})
        lat = float(location.get("latitude", 0.0))
        lon = float(location.get("longitude", 0.0))
        lat_rad = math.radians(lat)

        now_utc = datetime.datetime.now(datetime.timezone.utc)
        day_of_year = now_utc.timetuple().tm_yday
        utc_hours = (
            now_utc.hour + now_utc.minute / 60.0 + now_utc.second / 3600.0
        )

        # Fractional year gamma (radians) - Spencer (1971)
        gamma = (2.0 * math.pi / 365.0) * (day_of_year - 1 + (utc_hours - 12.0) / 24.0)

        # Equation of time (minutes)
        eq_time = 229.18 * (
            0.000075
            + 0.001868 * math.cos(gamma)
            - 0.032077 * math.sin(gamma)
            - 0.014615 * math.cos(2 * gamma)
            - 0.040849 * math.sin(2 * gamma)
        )

        # Solar declination (radians)
        declination = (
            0.006918
            - 0.399912 * math.cos(gamma)
            + 0.070257 * math.sin(gamma)
            - 0.006758 * math.cos(2 * gamma)
            + 0.000907 * math.sin(2 * gamma)
            - 0.002697 * math.cos(3 * gamma)
            + 0.00148 * math.sin(3 * gamma)
        )

        # True solar time (minutes) incorporating longitude (4 min per degree East)
        true_solar_min = (utc_hours * 60.0 + eq_time + 4.0 * lon) % 1440.0
        hour_angle_deg = (true_solar_min / 4.0) - 180.0
        hour_angle_rad = math.radians(hour_angle_deg)

        sin_elevation = math.sin(lat_rad) * math.sin(declination) + math.cos(
            lat_rad
        ) * math.cos(declination) * math.cos(hour_angle_rad)

        clamped_sin = max(-1.0, min(1.0, sin_elevation))
        elevation_deg = math.degrees(math.asin(clamped_sin))

        if elevation_deg < -18.0:
            phase = "astronomical_night"
        elif elevation_deg < -12.0:
            phase = "nautical_twilight"
        elif elevation_deg < -6.0:
            phase = "civil_twilight"
        elif elevation_deg < 0.0:
            phase = "blue_hour"
        elif elevation_deg < 6.0:
            phase = "crepuscular"
        elif elevation_deg < 20.0:
            phase = "early_day"
        else:
            phase = "high_day"

        is_day = elevation_deg > 0.0
        solar_noon_offset_min = true_solar_min - 720.0
        is_morning = solar_noon_offset_min < 0.0
        is_afternoon = not is_morning

        # Analytical day progress in [0.0 (sunrise), 0.5 (noon), 1.0 (sunset)]
        cos_h0 = -math.tan(lat_rad) * math.tan(declination)
        if cos_h0 <= -1.0:
            # Midnight sun
            half_day_min = 720.0
        elif cos_h0 >= 1.0:
            # Polar night
            half_day_min = 0.0
        else:
            half_day_min = math.degrees(math.acos(cos_h0)) * 4.0

        if half_day_min > 1.0 and is_day:
            day_progress = max(
                0.0, min(1.0, (solar_noon_offset_min + half_day_min) / (2.0 * half_day_min))
            )
        else:
            day_progress = 0.0 if is_morning else 1.0

        if elevation_deg < -12.0:
            time_of_day = "night"
        elif elevation_deg < -2.0:
            time_of_day = "dawn" if is_morning else "dusk"
        elif elevation_deg <= 8.0:
            time_of_day = "sunrise" if is_morning else "sunset"
        elif day_progress < 0.35:
            time_of_day = "morning"
        elif day_progress <= 0.68:
            time_of_day = "midday"
        else:
            time_of_day = "afternoon"

        weather = context.get("weather", {})
        cloud_percent = float(weather.get("clouds", 0.0))

        if sin_elevation > 0.0:
            cloud_factor = 1.0 - 0.75 * math.pow(cloud_percent / 100.0, 3)
            estimated_lumens = 1361.0 * sin_elevation * max(0.0, cloud_factor)
        else:
            estimated_lumens = 0.0

        return {
            "latitude_rad": round(lat_rad, 5),
            "declination": round(declination, 5),
            "sin_elevation": round(clamped_sin, 5),
            "elevation_deg": round(elevation_deg, 2),
            "estimated_lumens": round(estimated_lumens, 1),
            "phase": phase,
            "time_of_day": time_of_day,
            "day_progress": round(day_progress, 3),
            "is_day": is_day,
            "is_morning": is_morning,
            "is_afternoon": is_afternoon,
            "is_crepuscular": (-4.0 <= elevation_deg <= 8.0),
            "solar_noon_offset_min": round(solar_noon_offset_min, 1),
        }


class LunarPlugin(SignalPlugin):
    """Pure-math lunar cycle phase and illumination."""

    name = "lunar"
    description = "Local astronomical lunar phase and illumination fraction"
    default_ttl = 3600
    capabilities = ["illumination", "age_days", "phase", "is_full_moon", "is_new_moon"]
    network = False

    # Known New Moon reference epoch: 2000-01-06 18:14 UTC
    _EPOCH = datetime.datetime(2000, 1, 6, 18, 14, tzinfo=datetime.timezone.utc)
    _SYNODIC_MONTH = 29.53058867

    def fetch(self, context: Dict[str, Any]) -> Dict[str, Any]:
        now = datetime.datetime.now(datetime.timezone.utc)
        days = (now - self._EPOCH).total_seconds() / 86400.0
        age = days % self._SYNODIC_MONTH
        frac = age / self._SYNODIC_MONTH
        illumination = 0.5 * (1.0 - math.cos(2.0 * math.pi * frac))

        if frac < 0.0625 or frac >= 0.9375:
            phase = "new_moon"
        elif frac < 0.1875:
            phase = "waxing_crescent"
        elif frac < 0.3125:
            phase = "first_quarter"
        elif frac < 0.4375:
            phase = "waxing_gibbous"
        elif frac < 0.5625:
            phase = "full_moon"
        elif frac < 0.6875:
            phase = "waning_gibbous"
        elif frac < 0.8125:
            phase = "last_quarter"
        else:
            phase = "waning_crescent"

        return {
            "illumination": round(illumination, 3),
            "age_days": round(age, 2),
            "phase": phase,
            "is_full_moon": phase == "full_moon",
            "is_new_moon": phase == "new_moon",
        }


class WeatherPlugin(SignalPlugin):
    """Real-time terrestrial weather via Open-Meteo (free, no API key)."""

    name = "weather"
    description = "Real-time weather via Open-Meteo (temp, humidity, clouds, rain/snow/storm, wind)"
    default_ttl = 900
    capabilities = [
        "temperature",
        "apparent_temperature",
        "humidity",
        "clouds",
        "precipitation_mm",
        "precip_intensity",
        "wind_speed",
        "wind_intensity",
        "wmo_code",
        "description",
        "is_raining",
        "is_snowing",
        "is_foggy",
        "is_stormy",
        "is_windy",
    ]
    network = True

    def fetch(self, context: Dict[str, Any]) -> Dict[str, Any]:
        location = context.get("location", {})
        lat = float(location.get("latitude", 0.0))
        lon = float(location.get("longitude", 0.0))

        url = (
            f"https://api.open-meteo.com/v1/forecast?"
            f"latitude={lat:.4f}&longitude={lon:.4f}"
            f"&current=temperature_2m,relative_humidity_2m,apparent_temperature,"
            f"precipitation,weather_code,cloud_cover,wind_speed_10m"
        )
        try:
            data = _http_get_json(url, timeout=5.0)
            if isinstance(data, dict) and "current" in data:
                cur = data["current"]
                temp = float(cur.get("temperature_2m", 15.0))
                apparent = float(cur.get("apparent_temperature", temp))
                humidity = int(cur.get("relative_humidity_2m", 50))
                clouds = int(cur.get("cloud_cover", 0))
                precip = float(cur.get("precipitation", 0.0))
                wind = float(cur.get("wind_speed_10m", 0.0))
                code = int(cur.get("weather_code", 0))
                desc = WMO_DESCRIPTIONS.get(code, f"WMO {code}")

                is_raining = precip > 0.1 or code in {
                    51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99
                }
                is_snowing = code in {71, 73, 75, 77, 85, 86}
                is_foggy = code in {45, 48}
                is_stormy = code in {95, 96, 99} or wind >= 50.0
                is_windy = wind >= 25.0
                precip_intensity = round(max(0.0, min(1.0, precip / 8.0)), 3)
                wind_intensity = round(max(0.0, min(1.0, (wind - 10.0) / 40.0)), 3)

                return {
                    "temperature": round(temp, 1),
                    "apparent_temperature": round(apparent, 1),
                    "humidity": humidity,
                    "clouds": clouds,
                    "precipitation_mm": round(precip, 2),
                    "precip_intensity": precip_intensity,
                    "wind_speed": round(wind, 1),
                    "wind_intensity": wind_intensity,
                    "wmo_code": code,
                    "description": desc,
                    "is_raining": is_raining,
                    "is_snowing": is_snowing,
                    "is_foggy": is_foggy,
                    "is_stormy": is_stormy,
                    "is_windy": is_windy,
                    "online": True,
                }
        except Exception:
            pass

        return {
            "temperature": 15.0,
            "apparent_temperature": 15.0,
            "humidity": 50,
            "clouds": 0,
            "precipitation_mm": 0.0,
            "precip_intensity": 0.0,
            "wind_speed": 0.0,
            "wind_intensity": 0.0,
            "wmo_code": 0,
            "description": "Default / Offline",
            "is_raining": False,
            "is_snowing": False,
            "is_foggy": False,
            "is_stormy": False,
            "is_windy": False,
            "online": False,
        }


class AirQualityPlugin(SignalPlugin):
    """Air quality (US/EU AQI, PM2.5, dust, UV) via Open-Meteo Air Quality API."""

    name = "air_quality"
    description = "Local air quality, PM2.5, Sahara dust, and UV index via Open-Meteo"
    default_ttl = 1800
    capabilities = [
        "us_aqi",
        "european_aqi",
        "pm2_5",
        "pm10",
        "dust",
        "uv_index",
        "category",
        "is_hazy",
    ]
    network = True

    def fetch(self, context: Dict[str, Any]) -> Dict[str, Any]:
        location = context.get("location", {})
        lat = float(location.get("latitude", 0.0))
        lon = float(location.get("longitude", 0.0))

        url = (
            f"https://air-quality-api.open-meteo.com/v1/air-quality?"
            f"latitude={lat:.4f}&longitude={lon:.4f}"
            f"&current=us_aqi,european_aqi,pm2_5,pm10,dust,uv_index"
        )
        try:
            data = _http_get_json(url, timeout=5.0)
            if isinstance(data, dict) and "current" in data:
                cur = data["current"]
                us_aqi = int(cur.get("us_aqi") or 0)
                eu_aqi = int(cur.get("european_aqi") or 0)
                pm2_5 = float(cur.get("pm2_5") or 0.0)
                pm10 = float(cur.get("pm10") or 0.0)
                dust = float(cur.get("dust") or 0.0)
                uv = float(cur.get("uv_index") or 0.0)

                if us_aqi <= 50:
                    cat = "good"
                elif us_aqi <= 100:
                    cat = "moderate"
                elif us_aqi <= 150:
                    cat = "unhealthy_sensitive"
                elif us_aqi <= 200:
                    cat = "unhealthy"
                else:
                    cat = "hazardous"

                return {
                    "us_aqi": us_aqi,
                    "european_aqi": eu_aqi,
                    "pm2_5": round(pm2_5, 1),
                    "pm10": round(pm10, 1),
                    "dust": round(dust, 1),
                    "uv_index": round(uv, 1),
                    "category": cat,
                    "is_hazy": us_aqi > 100 or dust > 40.0 or pm2_5 > 35.0,
                    "online": True,
                }
        except Exception:
            pass

        return {
            "us_aqi": 25,
            "european_aqi": 20,
            "pm2_5": 5.0,
            "pm10": 10.0,
            "dust": 0.0,
            "uv_index": 0.0,
            "category": "good",
            "is_hazy": False,
            "online": False,
        }


class SpaceWeatherPlugin(SignalPlugin):
    """Fixed NOAA SWPC geomagnetic Kp-index and storm scale parser."""

    name = "space"
    description = "Live geomagnetic Kp-index and NOAA G-scale solar storms"
    default_ttl = 900
    capabilities = ["kp_index", "scale", "activity", "is_storm"]
    network = True

    @staticmethod
    def _classify_kp(kp: float) -> Dict[str, Any]:
        if kp >= 9.0:
            scale, activity = "G5", "extreme_storm"
        elif kp >= 8.0:
            scale, activity = "G4", "severe_storm"
        elif kp >= 7.0:
            scale, activity = "G3", "strong_storm"
        elif kp >= 6.0:
            scale, activity = "G2", "moderate_storm"
        elif kp >= 5.0:
            scale, activity = "G1", "minor_storm"
        elif kp >= 4.0:
            scale, activity = "G0", "unsettled"
        else:
            scale, activity = "G0", "quiet"

        return {
            "kp_index": round(kp, 2),
            "scale": scale,
            "activity": activity,
            "is_storm": kp >= 5.0,
            "online": True,
        }

    def fetch(self, context: Dict[str, Any]) -> Dict[str, Any]:
        # Primary: real-time 1-minute planetary K-index list
        try:
            data = _http_get_json(
                "https://services.swpc.noaa.gov/json/planetary_k_index_1m.json",
                timeout=5.0,
            )
            if isinstance(data, list) and data:
                latest = data[-1]
                if isinstance(latest, dict):
                    kp = float(
                        latest.get("estimated_kp", latest.get("kp_index", 0.0))
                    )
                    return self._classify_kp(kp)
        except Exception:
            pass

        # Fallback: noaa-scales.json (dict keyed by "0" -> {"G": {"Scale": "0"}})
        try:
            data = _http_get_json(
                "https://services.swpc.noaa.gov/products/noaa-scales.json",
                timeout=5.0,
            )
            if isinstance(data, dict) and "0" in data:
                current = data["0"]
                if isinstance(current, dict) and isinstance(current.get("G"), dict):
                    g_scale = int(current["G"].get("Scale") or 0)
                    # Map G1..G5 to approximate Kp 5..9
                    kp = float(g_scale + 4) if g_scale > 0 else 1.0
                    return self._classify_kp(kp)
        except Exception:
            pass

        return {
            "kp_index": 0.0,
            "scale": "G0",
            "activity": "quiet",
            "is_storm": False,
            "online": False,
        }
