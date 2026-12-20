"""Tests for Borealis v0.2 configuration loader."""

from pathlib import Path

from borealis.config import load_config


def test_load_config_defaults():
    cfg = load_config(None)
    assert cfg.target_name in ("auto", "caelestia", "awww", "swww", "hyprpaper", "command", "none")
    assert cfg.policy_mode in ("adaptive", "mirror", "contrary", "palette")
    assert cfg.cooldown >= 0
    assert cfg.rules == []
    assert len(cfg.wallpaper_dirs) >= 1


def test_load_config_custom(tmp_path: Path):
    cfg_file = tmp_path / "borealis.toml"
    cfg_file.write_text(
        '[general]\ntarget = "caelestia"\ncooldown = 180\nwallpaper_dirs = ["/tmp/wallpapers"]\n'
        '[policy]\nmode = "contrary"\n',
        encoding="utf-8",
    )
    cfg = load_config(str(cfg_file))
    assert cfg.target_name == "caelestia"
    assert cfg.policy_mode == "contrary"
    assert cfg.cooldown == 180
    assert Path("/tmp/wallpapers") in cfg.wallpaper_dirs
