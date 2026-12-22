"""Desktop context plugin: Hyprland workspace/fullscreen + Caelestia focus session."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict

from borealis.plugins.base import SignalPlugin


def _is_true_fullscreen(value: Any) -> bool:
    """Return True only for genuine fullscreen, not Hyprland maximize mode.

    Hyprland encodes fullscreen as either a legacy bool (pre-0.42) or an
    eFullscreenMode bitmask: 0=none, 1=maximized (keeps bar/gaps), 2=fullscreen,
    3=maximized+fullscreen.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return (value & 2) != 0
    return False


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

    def _workspace_has_true_fullscreen(self, ws_id: Any) -> bool:
        """Verify via hyprctl clients whether any visible client on ws_id is truly fullscreen.

        Hyprland sets workspace.hasfullscreen=True for maximized (fullscreen=1)
        windows too, so we inspect clients only when hasfullscreen is reported.
        """
        try:
            clients_res = subprocess.run(
                ["hyprctl", "clients", "-j"],
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            if clients_res.returncode != 0 or not clients_res.stdout.strip():
                return False
            clients = json.loads(clients_res.stdout)
            if not isinstance(clients, list):
                return False
            for client in clients:
                if not isinstance(client, dict):
                    continue
                if not client.get("mapped", True) or client.get("hidden", False):
                    continue
                if not client.get("visible", True):
                    continue
                c_ws = client.get("workspace") or {}
                if ws_id is not None and c_ws.get("id") != ws_id:
                    continue
                if _is_true_fullscreen(client.get("fullscreen", 0)):
                    return True
        except Exception:
            pass
        return False

    def _query_hyprland(self) -> Dict[str, Any]:
        if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") or not shutil.which("hyprctl"):
            return {}
        info: Dict[str, Any] = {"compositor": "hyprland", "is_fullscreen": False}
        ws_id: Any = None
        ws_has_fs = False
        try:
            ws_res = subprocess.run(
                ["hyprctl", "activeworkspace", "-j"],
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            if ws_res.returncode == 0 and ws_res.stdout.strip():
                ws = json.loads(ws_res.stdout)
                ws_id = ws.get("id")
                info["workspace"] = str(ws.get("name", ws_id if ws_id is not None else ""))
                ws_has_fs = bool(ws.get("hasfullscreen", False))
        except Exception:
            pass

        active_is_fs = False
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
                active_is_fs = _is_true_fullscreen(win.get("fullscreen", 0))
        except Exception:
            pass

        if active_is_fs:
            info["is_fullscreen"] = True
        elif ws_has_fs:
            info["is_fullscreen"] = self._workspace_has_true_fullscreen(ws_id)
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
