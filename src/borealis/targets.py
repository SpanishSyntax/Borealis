"""Declarative target dispatcher and atomic state publisher (no shell=True)."""

from __future__ import annotations

import json
import logging
import os
import shlex
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("borealis.targets")


def default_state_dir() -> Path:
    xdg_state = os.environ.get("XDG_STATE_HOME")
    base = Path(xdg_state) if xdg_state else (Path.home() / ".local" / "state")
    return base / "borealis"


class StatePublisher:
    """Atomically writes Borealis state JSON and current wallpaper symlink."""

    def __init__(self, state_dir: Optional[Path | str] = None) -> None:
        self.state_dir = (
            Path(state_dir).expanduser() if state_dir else default_state_dir()
        )

    def publish(self, image_path: Path, payload: Dict[str, Any]) -> Path:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        resolved = image_path.expanduser().resolve()

        # 1. Atomic write of current.json
        json_path = self.state_dir / "current.json"
        tmp_path = self.state_dir / ".current.json.tmp"
        out = dict(payload)
        out["wallpaper"] = str(resolved)
        tmp_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
        os.replace(tmp_path, json_path)

        # 2. Atomic update of 'current' symlink
        link_path = self.state_dir / "current"
        tmp_link = self.state_dir / ".current.tmp"
        try:
            if tmp_link.exists() or tmp_link.is_symlink():
                tmp_link.unlink()
            tmp_link.symlink_to(resolved)
            os.replace(tmp_link, link_path)
        except OSError:
            pass

        # 3. Plain path.txt for simple FileView / script consumers
        (self.state_dir / "path.txt").write_text(str(resolved) + "\n", encoding="utf-8")
        return json_path

    def read_current(self) -> Optional[Dict[str, Any]]:
        json_path = self.state_dir / "current.json"
        if not json_path.is_file():
            return None
        try:
            return json.loads(json_path.read_text(encoding="utf-8"))
        except Exception:
            return None


def _is_process_running(pattern: str) -> bool:
    if shutil.which("pgrep") is None:
        return False
    try:
        res = subprocess.run(
            ["pgrep", "-f", pattern],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=1.5,
        )
        return res.returncode == 0
    except Exception:
        return False


def _detect_auto_target() -> str:
    """Choose the best active wallpaper target on the current desktop session."""
    if shutil.which("caelestia") and (
        _is_process_running("caelestia-shell")
        or _is_process_running("quickshell.*caelestia")
    ):
        return "caelestia"
    if shutil.which("awww"):
        return "awww"
    if shutil.which("swww"):
        return "swww"
    if shutil.which("hyprctl") and os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return "hyprpaper"
    return "none"


class TargetDispatcher:
    """Applies wallpaper decisions via safe argv presets and always publishes state."""

    VALID_TARGETS = ("auto", "caelestia", "awww", "swww", "hyprpaper", "command", "none")

    def __init__(
        self,
        name: str = "auto",
        options: Optional[Dict[str, Any]] = None,
        state_dir: Optional[Path | str] = None,
    ) -> None:
        self.name = (name or "auto").lower()
        self.options = options or {}
        self.publisher = StatePublisher(state_dir=state_dir)
        self._last_hyprpaper_path: Optional[str] = None

    def resolve_target(self) -> str:
        if self.name == "auto":
            return _detect_auto_target()
        return self.name

    def supports_video(self, resolved: Optional[str] = None) -> bool:
        """Return True if the resolved output target natively supports video wallpapers."""
        target = resolved or self.resolve_target()
        return target in ("caelestia", "command", "none")

    def _ensure_daemon(self, cli: str, daemon: str) -> None:
        if shutil.which(cli):
            try:
                chk = subprocess.run(
                    [cli, "query"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=2,
                )
                if chk.returncode == 0:
                    return
            except Exception:
                pass
        if _is_process_running(daemon):
            return
        if shutil.which(daemon):
            try:
                subprocess.Popen(
                    [daemon],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                time.sleep(0.8)
            except Exception:
                pass

    def _build_command(self, target: str, image_path: Path, mood: str) -> Optional[List[str]]:
        p = str(image_path.expanduser().resolve())
        transition_type = str(self.options.get("transition_type", "fade"))
        transition_step = str(int(self.options.get("transition_step", 90)))
        transition_fps = self.options.get("transition_fps")
        transition_duration = self.options.get("transition_duration")

        if target == "none":
            return None

        if target == "caelestia":
            cmd = ["caelestia", "wallpaper", "set"]
            if bool(self.options.get("no_smart", False)):
                cmd.append("--no-smart")
            cmd.append(p)
            return cmd

        if target == "awww":
            self._ensure_daemon("awww", "awww-daemon")
            cmd = [
                "awww",
                "img",
                p,
                "--transition-type",
                transition_type,
                "--transition-step",
                transition_step,
            ]
            if transition_fps is not None:
                cmd.extend(["--transition-fps", str(int(transition_fps))])
            if transition_duration is not None:
                cmd.extend(["--transition-duration", str(transition_duration)])
            return cmd

        if target == "swww":
            self._ensure_daemon("swww", "swww-daemon")
            return [
                "swww",
                "img",
                p,
                "--transition-type",
                transition_type,
                "--transition-step",
                transition_step,
            ]

        if target == "command":
            raw_cmd = self.options.get("command")
            if isinstance(raw_cmd, list) and raw_cmd:
                return [
                    str(arg).replace("{path}", p).replace("{mood}", mood)
                    for arg in raw_cmd
                ]
            template = str(self.options.get("command_template", "")).strip()
            if template:
                # Safe tokenization without shell=True
                tokens = shlex.split(template)
                return [
                    tok.replace("{path}", p).replace("{mood}", mood) for tok in tokens
                ]
            return None

        return None

    def _apply_hyprpaper(self, image_path: Path) -> bool:
        if not shutil.which("hyprctl"):
            return False
        p = str(image_path.expanduser().resolve())
        try:
            subprocess.run(
                ["hyprctl", "hyprpaper", "preload", p],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=4,
            )
            res = subprocess.run(
                ["hyprctl", "hyprpaper", "wallpaper", f",{p}"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=4,
            )
            # Unload previous wallpaper so hyprpaper does not leak RAM
            if self._last_hyprpaper_path and self._last_hyprpaper_path != p:
                subprocess.run(
                    ["hyprctl", "hyprpaper", "unload", self._last_hyprpaper_path],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=3,
                )
            if res.returncode == 0:
                self._last_hyprpaper_path = p
                return True
            return False
        except Exception:
            return False

    def apply(
        self,
        image_path: Path,
        payload: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Publish state and dispatch the resolved target command."""
        resolved_path = image_path.expanduser().resolve()
        active_target = self.resolve_target()
        mood = str((payload or {}).get("mood", ""))

        # Always publish state file so reactive consumers stay in sync
        meta = dict(payload or {})
        meta["target"] = active_target
        try:
            self.publisher.publish(resolved_path, meta)
        except Exception as exc:
            logger.warning("Failed to publish Borealis state file: %s", exc)

        if active_target == "none":
            return True

        if active_target == "hyprpaper":
            return self._apply_hyprpaper(resolved_path)

        cmd = self._build_command(active_target, resolved_path, mood)
        if not cmd:
            return active_target == "none"

        if not shutil.which(cmd[0]) and not Path(cmd[0]).is_file():
            logger.warning("Target binary '%s' not found in PATH", cmd[0])
            return False

        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=15,
            )
            if (
                res.returncode == 2
                and active_target == "caelestia"
                and len(cmd) >= 3
                and cmd[2] == "set"
            ):
                # Fallback for legacy caelestia-cli (< v2) using `-f <path>`
                legacy_cmd = ["caelestia", "wallpaper", "-f", str(resolved_path)]
                if bool(self.options.get("no_smart", False)):
                    legacy_cmd.append("--no-smart")
                res = subprocess.run(
                    legacy_cmd,
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
            if res.returncode != 0:
                logger.warning(
                    "Target '%s' exited %d: %s",
                    active_target,
                    res.returncode,
                    res.stderr.strip(),
                )
                return False
            return True
        except Exception as exc:
            logger.warning("Target '%s' failed: %s", active_target, exc)
            return False
