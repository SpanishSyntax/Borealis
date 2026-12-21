"""System, thermal/CPU stress, battery, uptime, and screen-time fatigue plugin."""

from __future__ import annotations

import datetime
import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

from borealis.plugins.base import SignalPlugin


class SystemPlugin(SignalPlugin):
    """Monitors host clock, hemisphere-aware season, stress (CPU/RAM/temp), uptime, battery, and fatigue."""

    name = "system"
    description = "CPU/RAM/thermal load, battery level, and screen-time eye-fatigue limits"
    affects = ["Wellbeing Caps (Brightness/Detail)", "Calm Tags", "Video Toggle"]
    default_ttl = 15
    capabilities = [
        "hour",
        "minute",
        "weekday",
        "is_weekend",
        "season",
        "uptime_hours",
        "cpu_load_ratio",
        "ram_percent",
        "cpu_temp_c",
        "machine_stress",
        "battery_percent",
        "is_charging",
        "is_low_battery",
        "today_screentime_hours",
        "is_fatigued",
    ]
    network = False

    def _read_uptime_hours(self) -> float:
        try:
            raw = Path("/proc/uptime").read_text(encoding="utf-8").split()[0]
            return round(float(raw) / 3600.0, 2)
        except Exception:
            return 0.0

    def _read_cpu_load_ratio(self) -> float:
        try:
            load_1m = os.getloadavg()[0]
            cpus = os.cpu_count() or 1
            return round(min(2.0, load_1m / cpus), 3)
        except Exception:
            return 0.0

    def _read_ram_percent(self) -> float:
        try:
            info: Dict[str, int] = {}
            for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
                parts = line.split(":")
                if len(parts) == 2:
                    key = parts[0].strip()
                    val = int(parts[1].strip().split()[0])
                    info[key] = val
            total = info.get("MemTotal", 0)
            avail = info.get("MemAvailable", info.get("MemFree", 0))
            if total > 0:
                return round(((total - avail) / total) * 100.0, 1)
        except Exception:
            pass
        return 0.0

    def _read_cpu_temp_c(self) -> Optional[float]:
        thermal_root = Path("/sys/class/thermal")
        if not thermal_root.is_dir():
            return None
        temps = []
        for zone in thermal_root.glob("thermal_zone*"):
            try:
                ztype = (zone / "type").read_text(encoding="utf-8").strip().lower()
                raw = int((zone / "temp").read_text(encoding="utf-8").strip())
                c = raw / 1000.0 if raw > 1000 else float(raw)
                if 10.0 <= c <= 125.0:
                    if any(k in ztype for k in ("x86_pkg", "cpu", "k10temp", "tctl", "core")):
                        return round(c, 1)
                    temps.append(c)
            except Exception:
                continue
        return round(max(temps), 1) if temps else None

    def _read_battery(self) -> tuple[Optional[int], Optional[bool]]:
        power_dir = Path("/sys/class/power_supply")
        if not power_dir.is_dir():
            return None, None
        for p in power_dir.iterdir():
            if p.name.startswith("BAT"):
                pct = None
                charging = None
                try:
                    pct = int((p / "capacity").read_text(encoding="utf-8").strip())
                except Exception:
                    pass
                try:
                    status = (p / "status").read_text(encoding="utf-8").strip().lower()
                    charging = status in ("charging", "full")
                except Exception:
                    pass
                return pct, charging
        return None, None

    def _read_screentime_hours(self, today_iso: str) -> float:
        state_path = Path(
            self.options.get(
                "screentime_path",
                Path.home() / ".local" / "state" / "caelestia" / "screentime.json",
            )
        ).expanduser()
        if not state_path.is_file():
            return 0.0
        try:
            data = json.loads(state_path.read_text(encoding="utf-8"))
            days = data.get("days", {})
            today = days.get(today_iso, {})
            secs = float(today.get("totalSecs", 0.0))
            return round(secs / 3600.0, 2)
        except Exception:
            return 0.0

    def fetch(self, context: Dict[str, Any]) -> Dict[str, Any]:
        now = datetime.datetime.now()
        month = now.month
        lat = float(context.get("location", {}).get("latitude", 1.0))
        southern = lat < 0.0

        if month in (12, 1, 2):
            season = "summer" if southern else "winter"
        elif month in (3, 4, 5):
            season = "autumn" if southern else "spring"
        elif month in (6, 7, 8):
            season = "winter" if southern else "summer"
        else:
            season = "spring" if southern else "autumn"

        uptime_h = self._read_uptime_hours()
        cpu_ratio = self._read_cpu_load_ratio()
        ram_pct = self._read_ram_percent()
        cpu_temp = self._read_cpu_temp_c()
        batt_pct, is_charging = self._read_battery()
        screentime_h = self._read_screentime_hours(now.strftime("%Y-%m-%d"))

        # Composite machine stress in [0.0, 1.0]
        temp_norm = 0.0
        if cpu_temp is not None:
            temp_norm = max(0.0, min(1.0, (cpu_temp - 45.0) / 45.0))
        cpu_norm = min(1.0, cpu_ratio)
        ram_norm = max(0.0, min(1.0, (ram_pct - 40.0) / 55.0))
        machine_stress = round(
            min(1.0, 0.45 * cpu_norm + 0.35 * temp_norm + 0.20 * ram_norm), 3
        )

        fatigue_threshold = float(self.options.get("fatigue_hours", 4.0))
        is_late_night = now.hour >= 23 or now.hour < 5
        is_fatigued = (screentime_h >= fatigue_threshold) or (
            is_late_night and uptime_h >= 2.0
        )

        return {
            "hour": now.hour,
            "minute": now.minute,
            "day": now.day,
            "month": month,
            "weekday": now.strftime("%A").lower(),
            "is_weekend": now.weekday() >= 5,
            "season": season,
            "uptime_hours": uptime_h,
            "cpu_load_ratio": cpu_ratio,
            "ram_percent": ram_pct,
            "cpu_temp_c": cpu_temp,
            "machine_stress": machine_stress,
            "battery_percent": batt_pct,
            "is_charging": is_charging,
            "is_low_battery": (
                batt_pct is not None and batt_pct < 20 and not is_charging
            ),
            "today_screentime_hours": screentime_h,
            "is_fatigued": is_fatigued,
        }
