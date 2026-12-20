"""Configuration management: loads and surgically updates TOML config for Borealis v0.2."""

from __future__ import annotations

import os
import pathlib
import re
from typing import Any, Dict, List, Optional, Tuple

from borealis.policy.intent import DEFAULT_GROUPS, GroupConfig
from borealis.rules.evaluator import Rule

try:
    import tomllib
except ImportError:  # pragma: no cover
    import tomli as tomllib  # type: ignore


class Config:
    """Parsed Borealis v0.2 runtime configuration."""

    def __init__(
        self, raw: Dict[str, Any], config_path: Optional[pathlib.Path] = None
    ) -> None:
        self.config_path = config_path
        self.raw = raw

        gen = raw.get("general", {})
        self.target_name = str(gen.get("target", "auto")).lower()
        self.cooldown = max(0, int(gen.get("cooldown", 120)))
        self.telemetry_interval = int(gen.get("telemetry_interval", 900))
        self.include_videos = bool(
            gen.get("include_videos", self.target_name in ("auto", "caelestia"))
        )

        self.catalog_path: Optional[pathlib.Path] = (
            pathlib.Path(gen["catalog_path"]).expanduser()
            if gen.get("catalog_path")
            else None
        )
        self.state_dir: Optional[pathlib.Path] = (
            pathlib.Path(gen["state_dir"]).expanduser()
            if gen.get("state_dir")
            else None
        )

        # Wallpaper directories: config -> env -> fallback
        self.wallpaper_dirs: List[pathlib.Path] = []
        raw_dirs = (
            gen.get("wallpaper_dirs")
            or gen.get("wallpaper_dir")
            or os.environ.get("BOREALIS_WALLPAPER_DIR")
        )
        if raw_dirs:
            if isinstance(raw_dirs, list):
                self.wallpaper_dirs = [
                    pathlib.Path(d).expanduser().resolve() for d in raw_dirs
                ]
            elif isinstance(raw_dirs, str):
                parts = [raw_dirs]
                for delim in (",", ":"):
                    if delim in raw_dirs:
                        parts = [p.strip() for p in raw_dirs.split(delim)]
                        break
                self.wallpaper_dirs = [
                    pathlib.Path(p).expanduser().resolve() for p in parts if p.strip()
                ]

        if not self.wallpaper_dirs:
            pictures_wp = pathlib.Path.home() / "Pictures" / "Wallpapers"
            xdg_wp = pathlib.Path.home() / ".local" / "share" / "wallpapers"
            local_wp = pathlib.Path("wallpapers").resolve()
            if pictures_wp.is_dir():
                self.wallpaper_dirs = [pictures_wp]
            elif xdg_wp.is_dir():
                self.wallpaper_dirs = [xdg_wp]
            elif local_wp.is_dir():
                self.wallpaper_dirs = [local_wp]
            else:
                self.wallpaper_dirs = [pictures_wp]

        self.wallpaper_dir = (
            self.wallpaper_dirs[0] if self.wallpaper_dirs else pathlib.Path(".")
        )

        # [location]
        loc = raw.get("location", {})
        self.manual_lat = loc.get("latitude")
        self.manual_lon = loc.get("longitude")

        # [target]
        self.target_config = dict(raw.get("target", {}))

        # [policy] (including optional [policy.axes] and custom formula)
        pol = dict(raw.get("policy", {}))
        self.policy_mode = str(pol.get("mode") or gen.get("policy") or "adaptive").lower()
        self.policy_config = pol

        # [groups.*] criterion groups with arbitration modes (blend / priority / clamp)
        groups_raw = raw.get("groups")
        if isinstance(groups_raw, dict) and groups_raw:
            parsed_groups: Dict[str, GroupConfig] = {}
            for gname, gdata in groups_raw.items():
                if not isinstance(gdata, dict):
                    continue
                members = gdata.get("members", [])
                if not isinstance(members, list):
                    members = []
                arb = str(gdata.get("arbitration", "blend")).lower()
                if arb not in ("blend", "priority", "clamp"):
                    arb = "blend"
                parsed_groups[gname] = GroupConfig(
                    name=gname,
                    members=[str(m).strip().lower() for m in members if str(m).strip()],
                    weight=max(0.0, float(gdata.get("weight", 1.0))),
                    arbitration=arb,
                )
            self.groups = parsed_groups
        else:
            self.groups = dict(DEFAULT_GROUPS)

        # [plugins] and [[plugins.external]]
        plugins_raw = dict(raw.get("plugins", {}))
        ext_list = plugins_raw.pop("external", [])
        self.plugin_configs: Dict[str, Any] = plugins_raw
        self.external_plugins: List[Dict[str, Any]] = (
            list(ext_list) if isinstance(ext_list, list) else []
        )

        # Optional user-defined [[rules]] (empty by default; continuous policy handles scoring)
        self.rules: List[Rule] = []
        user_rules = raw.get("rules")
        if user_rules and isinstance(user_rules, list):
            for r in user_rules:
                if isinstance(r, dict) and "name" in r and "when" in r and "mood" in r:
                    self.rules.append(
                        Rule(
                            name=r["name"],
                            when=r["when"],
                            mood=r["mood"],
                            priority=int(r.get("priority", 50)),
                            tags=r.get("tags"),
                            weight=float(r.get("weight", 1.0)),
                            description=r.get("description", ""),
                            brightness=r.get("brightness"),
                            warmth=r.get("warmth"),
                            chroma=r.get("chroma"),
                            busyness=r.get("busyness"),
                            palette=r.get("palette"),
                        )
                    )


def default_user_config_path() -> pathlib.Path:
    xdg_config = os.environ.get("XDG_CONFIG_HOME")
    base = pathlib.Path(xdg_config) if xdg_config else (pathlib.Path.home() / ".config")
    return base / "borealis" / "borealis.toml"


def find_config_file(custom_path: Optional[str] = None) -> Optional[pathlib.Path]:
    """Locate candidate configuration file."""
    if custom_path:
        p = pathlib.Path(custom_path).expanduser().resolve()
        if p.is_file():
            return p

    env_path = os.environ.get("BOREALIS_CONFIG")
    if env_path:
        p = pathlib.Path(env_path).expanduser().resolve()
        if p.is_file():
            return p

    candidates = [
        pathlib.Path("borealis.toml"),
        pathlib.Path.home() / ".config" / "borealis" / "borealis.toml",
        pathlib.Path("/etc/borealis/borealis.toml"),
    ]
    xdg_config = os.environ.get("XDG_CONFIG_HOME")
    if xdg_config:
        candidates.insert(1, pathlib.Path(xdg_config) / "borealis" / "borealis.toml")

    for c in candidates:
        if c.is_file():
            return c.resolve()
    return None


def _format_toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, list):
        inner = ", ".join(_format_toml_value(v) for v in value)
        return f"[{inner}]"
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _is_writable_config(path: pathlib.Path) -> bool:
    """Return True if path (or its real symlink target) is writable and outside /nix/store."""
    try:
        resolved = path.resolve()
        if str(resolved).startswith("/nix/store/"):
            return False
        if resolved.exists():
            return os.access(resolved, os.W_OK)
        parent = resolved.parent
        while not parent.exists() and parent != parent.parent:
            parent = parent.parent
        return os.access(parent, os.W_OK)
    except OSError:
        return False


def update_toml_setting(
    section: str,
    key: str,
    value: Any,
    config_path: Optional[pathlib.Path] = None,
) -> Tuple[bool, pathlib.Path]:
    """Surgically update `[section] key = value` in a writable borealis.toml."""
    target = config_path or find_config_file(None) or default_user_config_path()
    if not _is_writable_config(target):
        return False, target

    resolved = target.resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    text = resolved.read_text(encoding="utf-8") if resolved.is_file() else ""
    lines = text.splitlines()

    header_re = re.compile(r"^\s*\[([^\[\]]+)\]\s*(?:#.*)?$")
    key_re = re.compile(rf"^(\s*{re.escape(key)}\s*=\s*)(.*)$")
    formatted = f"{key} = {_format_toml_value(value)}"

    section_start = -1
    section_end = len(lines)
    for idx, line in enumerate(lines):
        m = header_re.match(line)
        if m:
            sec_name = m.group(1).strip()
            if section_start == -1 and sec_name == section:
                section_start = idx
            elif section_start != -1:
                section_end = idx
                break

    if section_start != -1:
        replaced = False
        for idx in range(section_start + 1, section_end):
            if key_re.match(lines[idx]):
                lines[idx] = formatted
                replaced = True
                break
        if not replaced:
            insert_at = section_end
            while insert_at > section_start + 1 and not lines[insert_at - 1].strip():
                insert_at -= 1
            lines.insert(insert_at, formatted)
    else:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(f"[{section}]")
        lines.append(formatted)

    resolved.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return True, resolved


def deep_merge_dict(base: Dict[str, Any], extra: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(base)
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge_dict(out[k], v)
        else:
            out[k] = v
    return out


def load_config(
    custom_path: Optional[str] = None,
    overrides: Optional[Dict[str, Any]] = None,
) -> Config:
    """Load configuration from file, merge optional SQLite overrides, or return defaults."""
    cfg_file = find_config_file(custom_path)
    data: Dict[str, Any] = {}
    if cfg_file and cfg_file.is_file():
        try:
            with open(cfg_file, "rb") as f:
                data = tomllib.load(f)
        except Exception as e:
            print(f"Warning: Failed to parse {cfg_file}: {e}. Using default config.")

    if overrides:
        data = deep_merge_dict(data, overrides)

    return Config(data, config_path=cfg_file)
