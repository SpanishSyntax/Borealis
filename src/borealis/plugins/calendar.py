"""Calendar & seasonal rhythm plugin (hemisphere-aware season, weekday, weekend)."""

from __future__ import annotations

import datetime
from typing import Any, Dict

from borealis.plugins.base import SignalPlugin


class CalendarPlugin(SignalPlugin):
    """Provides local date, weekday/weekend rhythm, and hemisphere-aware season."""

    name = "calendar"
    description = "Local date, weekday/weekend rhythm, and hemisphere-aware season"
    affects = ["Seasonal Tags", "Weekend Mood"]
    default_ttl = 300
    capabilities = ["hour", "minute", "day", "month", "weekday", "is_weekend", "season"]
    network = False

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

        return {
            "hour": now.hour,
            "minute": now.minute,
            "day": now.day,
            "month": month,
            "weekday": now.strftime("%A").lower(),
            "is_weekend": now.weekday() >= 5,
            "season": season,
            "online": True,
        }
