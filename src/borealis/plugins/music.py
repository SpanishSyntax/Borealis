"""Music / MPRIS plugin via playerctl with local + cached HTTPS album-art palette echo."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List

from borealis.catalog.features import analyze_media
from borealis.plugins.base import SignalPlugin

_USER_AGENT = "Borealis-Wallpaper-Engine/0.2.0"
_MAX_ART_BYTES = 4 * 1024 * 1024
DEFAULT_IGNORE_PLAYERS: List[str] = [
    "firefox",
    "chromium",
    "chrome",
    "brave",
    "vivaldi",
    "zen",
    "librewolf",
]


def _art_cache_dir() -> Path:
    xdg_cache = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg_cache) if xdg_cache else (Path.home() / ".cache")
    return base / "borealis" / "art"


class MusicPlugin(SignalPlugin):
    """Queries MPRIS playback state via playerctl and extracts album-art palette."""

    name = "music"
    description = "MPRIS playback metadata and local/HTTPS album-art palette echo"
    affects = ["Palette (Album Art)", "Detail", "Color", "Genre Tags"]
    default_ttl = 10
    capabilities = [
        "status",
        "is_playing",
        "player",
        "artist",
        "title",
        "album",
        "genre",
        "art_url",
        "palette",
    ]
    network = False

    def _palette_from_remote_art(self, art_url: str) -> List[str]:
        if not bool(self.options.get("cache_remote_art", True)):
            return []
        cache_dir = Path(self.options.get("art_cache_dir", _art_cache_dir())).expanduser()
        key = hashlib.sha256(art_url.encode("utf-8", errors="ignore")).hexdigest()[:20]
        pal_file = cache_dir / f"{key}.json"
        if pal_file.is_file():
            try:
                cached = json.loads(pal_file.read_text(encoding="utf-8"))
                if isinstance(cached, list):
                    return [str(c) for c in cached[:4]]
            except Exception:
                pass

        img_file = cache_dir / f"{key}.img"
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            req = urllib.request.Request(art_url, headers={"User-Agent": _USER_AGENT})
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                if getattr(resp, "status", 200) != 200:
                    return []
                raw = resp.read(_MAX_ART_BYTES + 1)
                if not raw or len(raw) > _MAX_ART_BYTES:
                    return []
            img_file.write_bytes(raw)
            feats = analyze_media(img_file)
            palette = feats.palette[:4]
            if palette:
                pal_file.write_text(json.dumps(palette), encoding="utf-8")
            try:
                img_file.unlink(missing_ok=True)
            except OSError:
                pass
            return palette
        except Exception:
            try:
                img_file.unlink(missing_ok=True)
            except OSError:
                pass
            return []

    def _palette_from_art(self, art_url: str) -> List[str]:
        if not art_url:
            return []
        if art_url.startswith("file://"):
            try:
                parsed = urllib.parse.urlparse(art_url)
                art_path = Path(urllib.parse.unquote(parsed.path))
                if art_path.is_file():
                    feats = analyze_media(art_path)
                    return feats.palette[:4]
            except Exception:
                pass
            return []
        if art_url.startswith(("https://", "http://")):
            return self._palette_from_remote_art(art_url)
        return []

    def _ignored_players(self) -> List[str]:
        raw = self.options.get("ignore_players", DEFAULT_IGNORE_PLAYERS)
        if isinstance(raw, list):
            return [str(p).strip().lower() for p in raw if str(p).strip()]
        if isinstance(raw, str):
            return [p.strip().lower() for p in raw.split(",") if p.strip()]
        return []

    def fetch(self, context: Dict[str, Any]) -> Dict[str, Any]:
        empty = {
            "status": "stopped",
            "is_playing": False,
            "player": "",
            "artist": "",
            "title": "",
            "album": "",
            "genre": "",
            "art_url": "",
            "palette": [],
        }
        if not shutil.which("playerctl"):
            return {**empty, "status": "unavailable"}

        try:
            fmt = "{{status}}\t{{playerName}}\t{{artist}}\t{{title}}\t{{album}}\t{{xesam:genre}}\t{{mpris:artUrl}}"
            cmd = ["playerctl"]
            ignored = self._ignored_players()
            if ignored:
                cmd.append(f"--ignore-player={','.join(ignored)}")
            cmd.extend(["metadata", "--format", fmt])
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            if res.returncode != 0 or not res.stdout.strip():
                return empty

            parts = (res.stdout.strip().split("\t") + [""] * 7)[:7]
            status, player, artist, title, album, genre, art_url = [p.strip() for p in parts]
            player_low = player.lower()
            if any(ig in player_low for ig in ignored):
                return empty

            is_playing = status.lower() == "playing"
            palette = self._palette_from_art(art_url) if is_playing else []

            return {
                "status": status.lower(),
                "is_playing": is_playing,
                "player": player_low,
                "artist": artist,
                "title": title,
                "album": album,
                "genre": genre.lower(),
                "art_url": art_url,
                "palette": palette,
            }
        except Exception:
            return empty
