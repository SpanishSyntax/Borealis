"""Audio & call-activity plugin via PipeWire (wpctl) / PulseAudio (pactl)."""

from __future__ import annotations

import re
import shutil
import subprocess
from typing import Any, Dict

from borealis.plugins.base import SignalPlugin

_IGNORED_CAPTURE_TOKENS = (
    "monitor",
    "loopback",
    "cava",
    "easyeffects",
    "peak detect",
    "pavucontrol",
    "pw-meter",
)


class AudioContextPlugin(SignalPlugin):
    """Detects active microphone/call streams and default sink volume via wpctl/pactl."""

    name = "audio"
    description = "PipeWire/PulseAudio active microphone/call detection and sink volume"
    affects = ["Detail Cap (In Call)", "Calm Tags"]
    default_ttl = 10
    capabilities = ["in_call", "mic_active", "sink_active", "volume", "muted", "backend"]
    network = False

    def _query_wpctl(self) -> Dict[str, Any]:
        info: Dict[str, Any] = {"backend": "pipewire"}
        try:
            vol_res = subprocess.run(
                ["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"],
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            if vol_res.returncode == 0 and vol_res.stdout:
                m = re.search(r"Volume:\s*([0-9.]+)", vol_res.stdout)
                if m:
                    info["volume"] = round(float(m.group(1)), 2)
                info["muted"] = "[MUTED]" in vol_res.stdout.upper()
        except Exception:
            pass

        try:
            st_res = subprocess.run(
                ["wpctl", "status"],
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            if st_res.returncode == 0 and st_res.stdout:
                in_streams = False
                mic_active = False
                sink_active = False
                for raw_line in st_res.stdout.splitlines():
                    line = raw_line.strip()
                    low = line.lower()
                    if "streams:" in low:
                        in_streams = True
                        continue
                    if in_streams and (
                        low.startswith("video")
                        or low.startswith("settings")
                        or low.startswith("clients")
                    ):
                        in_streams = False
                    if not in_streams:
                        continue
                    if "active" not in low:
                        continue
                    if "input_" in low or "capture" in low or "<" in line:
                        if not any(tok in low for tok in _IGNORED_CAPTURE_TOKENS):
                            mic_active = True
                    if "output_" in low or "playback" in low or ">" in line:
                        sink_active = True
                info["mic_active"] = mic_active
                info["sink_active"] = sink_active
                info["in_call"] = mic_active
        except Exception:
            pass
        return info

    def _query_pactl(self) -> Dict[str, Any]:
        info: Dict[str, Any] = {"backend": "pulse"}
        try:
            res = subprocess.run(
                ["pactl", "list", "short", "source-outputs"],
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            if res.returncode == 0:
                mic_active = False
                for line in res.stdout.splitlines():
                    low = line.strip().lower()
                    if low and not any(tok in low for tok in _IGNORED_CAPTURE_TOKENS):
                        mic_active = True
                        break
                info["mic_active"] = mic_active
                info["in_call"] = mic_active
        except Exception:
            pass

        try:
            res2 = subprocess.run(
                ["pactl", "list", "short", "sink-inputs"],
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            if res2.returncode == 0:
                info["sink_active"] = bool(res2.stdout.strip())
        except Exception:
            pass
        return info

    def fetch(self, context: Dict[str, Any]) -> Dict[str, Any]:
        if shutil.which("wpctl"):
            data = self._query_wpctl()
        elif shutil.which("pactl"):
            data = self._query_pactl()
        else:
            return {
                "in_call": False,
                "mic_active": False,
                "sink_active": False,
                "volume": None,
                "muted": False,
                "backend": "unavailable",
                "online": False,
            }

        return {
            "in_call": bool(data.get("in_call", False)),
            "mic_active": bool(data.get("mic_active", False)),
            "sink_active": bool(data.get("sink_active", False)),
            "volume": data.get("volume"),
            "muted": bool(data.get("muted", False)),
            "backend": str(data.get("backend", "unknown")),
            "online": True,
        }
