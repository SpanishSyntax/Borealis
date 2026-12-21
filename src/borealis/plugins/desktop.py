"""Desktop context plugin: Hyprland workspace/fullscreen + Caelestia focus session."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict

from borealis.plugins.base import SignalPlugin


class DesktopContextPlugin(SignalPlugin):
    """Reads live Hyprland workspace/fullscreen state and Caelestia focus_session.json."""

    name = "desktop"
    description = "Hyprland fullscreen/active app and Caelestia Focus/DND state"
    affects = ["Detail Cap", "Calm/Focus Tags", "Fullscreen Pause"]
    default_ttl = 5
    capabilities = [
        "compositor",
        "workspace",
        "active_app",
        "is_fullscreen",
        "focus_active",
        "focus_phase",
        "focus_subject",
        "dnd_engaged",
    ]
    network = False

    def _query_hyprland(self) -> Dict[str, Any]:
        if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") or not shutil.which("hyprctl"):
            return {}
        info: Dict[str, Any] = {"compositor": "hyprland"}
        try:
            ws_res = subprocess.run(
                ["hyprctl", "activeworkspace", "-j"],
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            if ws_res.returncode == 0 and ws_res.stdout.strip():
                ws = json.loads(ws_res.stdout)
                info["workspace"] = str(ws.get("name", ws.get("id", "")))
                info["has_fullscreen"] = bool(ws.get("hasfullscreen", False))
        except Exception:
            pass

        try:
            win_res = subprocess.run(
                ["hyprctl", "activewindow", "-j"],
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            if win_res.returncode == 0 and win_res.stdout.strip():
                win = json.loads(win_res.stdout)
                info["active_app"] = str(
                    win.get("class") or win.get("initialClass") or ""
                ).lower()
                # Hyprland fullscreen can be bool or int (0=none, 1=maximize, 2=fullscreen)
                fs = win.get("fullscreen", 0)
                info["is_fullscreen"] = bool(fs) or bool(info.get("has_fullscreen"))
        except Exception:
            pass
        return info

    def _read_focus_session(self) -> Dict[str, Any]:
        focus_path = Path(
            self.options.get(
                "focus_session_path",
                Path.home() / ".local" / "state" / "caelestia" / "focus_session.json",
            )
        ).expanduser()
        if not focus_path.is_file():
            return {}
        try:
            data = json.loads(focus_path.read_text(encoding="utf-8"))
            return {
                "focus_active": bool(data.get("sessionActive")) and bool(data.get("running")),
                "focus_phase": str(data.get("phase", "")),
                "focus_subject": str(data.get("subject", "")),
                "dnd_engaged": bool(data.get("dndEngaged", False)),
            }
        except Exception:
            return {}

    def fetch(self, context: Dict[str, Any]) -> Dict[str, Any]:
        hypr = self._query_hyprland()
        focus = self._read_focus_session()
        compositor = hypr.get(
            "compositor",
            (os.environ.get("XDG_CURRENT_DESKTOP") or "unknown").lower(),
        )

        return {
            "compositor": compositor,
            "workspace": hypr.get("workspace", ""),
            "active_app": hypr.get("active_app", ""),
            "is_fullscreen": bool(hypr.get("is_fullscreen", False)),
            "focus_active": bool(focus.get("focus_active", False)),
            "focus_phase": focus.get("focus_phase", ""),
            "focus_subject": focus.get("focus_subject", ""),
            "dnd_engaged": bool(focus.get("dnd_engaged", False)),
        }
