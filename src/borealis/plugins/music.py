"""Music / MPRIS plugin via playerctl with optional album-art palette echo."""

from __future__ import annotations

import shutil
import subprocess
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List

from borealis.catalog.features import analyze_media
from borealis.plugins.base import SignalPlugin


class MusicPlugin(SignalPlugin):
    """Queries MPRIS playback state via playerctl and extracts album-art palette."""

    name = "music"
    description = "MPRIS playback state, track metadata, and local album-art palette echo"
    default_ttl = 10
    capabilities = [
        "status",
        "is_playing",
        "artist",
        "title",
        "album",
        "genre",
        "art_url",
        "palette",
    ]
    network = False

    def _palette_from_art(self, art_url: str) -> List[str]:
        if not art_url.startswith("file://"):
            return []
        try:
            parsed = urllib.parse.urlparse(art_url)
            art_path = Path(urllib.parse.unquote(parsed.path))
            if art_path.is_file():
                feats = analyze_media(art_path)
                return feats.palette[:3]
        except Exception:
            pass
        return []

    def fetch(self, context: Dict[str, Any]) -> Dict[str, Any]:
        if not shutil.which("playerctl"):
            return {
                "status": "unavailable",
                "is_playing": False,
                "artist": "",
                "title": "",
                "album": "",
                "genre": "",
                "art_url": "",
                "palette": [],
            }

        try:
            fmt = "{{status}}\t{{artist}}\t{{title}}\t{{album}}\t{{xesam:genre}}\t{{mpris:artUrl}}"
            res = subprocess.run(
                ["playerctl", "metadata", "--format", fmt],
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            if res.returncode != 0 or not res.stdout.strip():
                return {
                    "status": "stopped",
                    "is_playing": False,
                    "artist": "",
                    "title": "",
                    "album": "",
                    "genre": "",
                    "art_url": "",
                    "palette": [],
                }

            parts = (res.stdout.strip().split("\t") + [""] * 6)[:6]
            status, artist, title, album, genre, art_url = [p.strip() for p in parts]
            is_playing = status.lower() == "playing"
            palette = self._palette_from_art(art_url) if is_playing else []

            return {
                "status": status.lower(),
                "is_playing": is_playing,
                "artist": artist,
                "title": title,
                "album": album,
                "genre": genre.lower(),
                "art_url": art_url,
                "palette": palette,
            }
        except Exception:
            return {
                "status": "stopped",
                "is_playing": False,
                "artist": "",
                "title": "",
                "album": "",
                "genre": "",
                "art_url": "",
                "palette": [],
            }
