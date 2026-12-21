"""Desktop theme polarity (XDG Portal / GTK) and Caelestia scheme palette plugin."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from borealis.plugins.base import SignalPlugin

_DYNAMIC_SCHEME_NAMES = {"dynamic", "wallpaper", "material", "auto", "matugen"}


def _norm_hex(raw: Any) -> Optional[str]:
    if not isinstance(raw, str):
        return None
    h = raw.strip().lstrip("#").lower()
    if len(h) == 6 and all(c in "0123456789abcdef" for c in h):
        return f"#{h}"
    return None


class ThemePlugin(SignalPlugin):
    """Detects dark/light polarity via XDG Desktop Portal + Caelestia scheme.json."""

    name = "theme"
    description = "XDG Portal dark/light preference and Caelestia static scheme palette"
    affects = ["Brightness Bias/Cap", "Palette", "Dark/Bright Tags"]
    default_ttl = 15
    capabilities = [
        "color_scheme",
        "is_dark",
        "xdg_scheme",
        "scheme_name",
        "scheme_flavour",
        "is_dynamic",
        "palette",
        "source",
    ]
    network = False

    def _query_xdg_portal(self) -> Optional[str]:
        """Query org.freedesktop.portal.Settings for org.freedesktop.appearance color-scheme.

        Portal spec: 0 = no preference, 1 = prefer dark, 2 = prefer light.
        """
        if shutil.which("dbus-send"):
            try:
                res = subprocess.run(
                    [
                        "dbus-send",
                        "--session",
                        "--print-reply=literal",
                        "--dest=org.freedesktop.portal.Desktop",
                        "/org/freedesktop/portal/desktop",
                        "org.freedesktop.portal.Settings.Read",
                        "string:org.freedesktop.appearance",
                        "string:color-scheme",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=1.5,
                )
                if res.returncode == 0 and res.stdout:
                    m = re.search(r"uint32\s+(\d+)", res.stdout)
                    if m:
                        val = int(m.group(1))
                        if val == 1:
                            return "dark"
                        if val == 2:
                            return "light"
            except Exception:
                pass

        if shutil.which("gdbus"):
            try:
                res = subprocess.run(
                    [
                        "gdbus",
                        "call",
                        "--session",
                        "--dest",
                        "org.freedesktop.portal.Desktop",
                        "--object-path",
                        "/org/freedesktop/portal/desktop",
                        "--method",
                        "org.freedesktop.portal.Settings.Read",
                        "org.freedesktop.appearance",
                        "color-scheme",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=1.5,
                )
                if res.returncode == 0 and res.stdout:
                    m = re.search(r"uint32\s+(\d+)", res.stdout)
                    if m:
                        val = int(m.group(1))
                        if val == 1:
                            return "dark"
                        if val == 2:
                            return "light"
            except Exception:
                pass

        if shutil.which("gsettings"):
            try:
                res = subprocess.run(
                    [
                        "gsettings",
                        "get",
                        "org.gnome.desktop.interface",
                        "color-scheme",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=1.5,
                )
                if res.returncode == 0:
                    out = res.stdout.strip().lower()
                    if "dark" in out:
                        return "dark"
                    if "light" in out:
                        return "light"
            except Exception:
                pass

        gtk_theme = (os.environ.get("GTK_THEME") or "").lower()
        if "dark" in gtk_theme:
            return "dark"
        if "light" in gtk_theme:
            return "light"
        return None

    def _read_caelestia_scheme(self) -> Dict[str, Any]:
        scheme_path = Path(
            self.options.get(
                "scheme_path",
                Path.home() / ".local" / "state" / "caelestia" / "scheme.json",
            )
        ).expanduser()
        if not scheme_path.is_file():
            return {}
        try:
            data = json.loads(scheme_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return {}
        except Exception:
            return {}

        name = str(data.get("name", "")).strip().lower()
        flavour = str(data.get("flavour", "")).strip().lower()
        mode = str(data.get("mode", "")).strip().lower()
        if mode not in ("dark", "light"):
            mode = ""

        is_dynamic = name in _DYNAMIC_SCHEME_NAMES or not name
        palette: List[str] = []
        echo_palette = bool(self.options.get("palette_echo", True))
        colours = data.get("colours")
        if echo_palette and not is_dynamic and isinstance(colours, dict):
            # Pick representative accents & base tones without overwhelming chroma
            keys = (
                "primary",
                "secondary",
                "tertiary",
                "surface",
                "background",
                "primaryContainer",
            )
            seen = set()
            for k in keys:
                hx = _norm_hex(colours.get(k))
                if hx and hx not in seen:
                    seen.add(hx)
                    palette.append(hx)
                if len(palette) >= 5:
                    break

        return {
            "mode": mode,
            "scheme_name": name,
            "scheme_flavour": flavour,
            "is_dynamic": is_dynamic,
            "palette": palette,
        }

    def fetch(self, context: Dict[str, Any]) -> Dict[str, Any]:
        xdg = self._query_xdg_portal()
        cael = self._read_caelestia_scheme()

        # Prefer Caelestia mode when present (live shell state), else XDG portal
        cael_mode = cael.get("mode") or None
        if cael_mode in ("dark", "light"):
            color_scheme = cael_mode
            source = "caelestia+xdg" if xdg else "caelestia"
        elif xdg in ("dark", "light"):
            color_scheme = xdg
            source = "xdg_portal"
        else:
            color_scheme = "unknown"
            source = "none"

        return {
            "color_scheme": color_scheme,
            "is_dark": True if color_scheme == "dark" else (False if color_scheme == "light" else None),
            "xdg_scheme": xdg or "unknown",
            "scheme_name": cael.get("scheme_name", ""),
            "scheme_flavour": cael.get("scheme_flavour", ""),
            "is_dynamic": bool(cael.get("is_dynamic", True)),
            "palette": list(cael.get("palette", [])),
            "source": source,
            "online": color_scheme != "unknown" or bool(cael),
        }
