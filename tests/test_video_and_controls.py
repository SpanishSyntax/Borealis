"""Tests for 5-frame video/GIF film-palette analysis, target video gating, config editing, and CLI controls."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from PIL import Image

from borealis.catalog.features import analyze_media
from borealis.cli import main
from borealis.config import load_config, update_toml_setting
from borealis.engine import BorealisEngine
from borealis.targets import TargetDispatcher


def test_animated_gif_five_frame_film_palette(tmp_path: Path):
    gif_path = tmp_path / "filmstrip.gif"
    frame_colors = [
        (220, 40, 40),
        (240, 180, 40),
        (40, 200, 90),
        (40, 180, 220),
        (30, 50, 190),
    ]
    frames = [Image.new("RGB", (64, 64), color=c) for c in frame_colors]
    frames[0].save(
        gif_path,
        save_all=True,
        append_images=frames[1:],
        duration=100,
        loop=0,
    )

    feats = analyze_media(gif_path)
    assert feats.media_type == "image"
    assert feats.width == 64 and feats.height == 64
    assert len(feats.palette) >= 4
    assert 0.35 <= feats.brightness <= 0.85


def test_video_five_frame_analysis_with_ffmpeg(tmp_path: Path):
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        return

    vid_path = tmp_path / "loop.mp4"
    res = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=160x90:rate=10:duration=2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(vid_path),
        ],
        capture_output=True,
        timeout=15,
    )
    if res.returncode != 0 or not vid_path.is_file():
        return

    feats = analyze_media(vid_path)
    assert feats.media_type == "video"
    assert feats.width == 160 and feats.height == 90
    assert len(feats.palette) >= 3
    assert feats.brightness > 0.0


def test_target_video_gating(tmp_path: Path):
    assert TargetDispatcher("caelestia").supports_video() is True
    assert TargetDispatcher("none").supports_video() is True
    assert TargetDispatcher("awww").supports_video() is False
    assert TargetDispatcher("swww").supports_video() is False
    assert TargetDispatcher("hyprpaper").supports_video() is False

    wp_dir = tmp_path / "mix"
    wp_dir.mkdir()
    img = wp_dir / "still.png"
    Image.new("RGB", (64, 64), color=(50, 80, 120)).save(img, "PNG")
    (wp_dir / "clip.mp4").write_bytes(b"fake mp4")

    cfg_file = tmp_path / "borealis.toml"
    cfg_file.write_text(
        f'[general]\ntarget = "awww"\ninclude_videos = true\n'
        f'catalog_path = "{tmp_path / "cat.db"}"\n'
        f'state_dir = "{tmp_path / "state"}"\n'
        f'wallpaper_dirs = ["{wp_dir}"]\n',
        encoding="utf-8",
    )
    eng = BorealisEngine(load_config(str(cfg_file)))
    try:
        intent, picked, _ = eng.evaluate_and_pick(offline=True, deterministic=True)
        assert intent.allow_video is False
        assert picked is not None
        assert picked.entry.path == img.resolve()
    finally:
        eng.catalog.close()


def test_surgical_toml_updater_preserves_comments(tmp_path: Path):
    cfg = tmp_path / "borealis.toml"
    cfg.write_text(
        '# Top comment\n[general]\ntarget = "awww"\npolicy = "adaptive"\n',
        encoding="utf-8",
    )
    wrote, _ = update_toml_setting("general", "target", "caelestia", config_path=cfg)
    assert wrote is True
    wrote2, _ = update_toml_setting("plugins.music", "enabled", False, config_path=cfg)
    assert wrote2 is True

    text = cfg.read_text(encoding="utf-8")
    assert "# Top comment" in text
    parsed = load_config(str(cfg))
    assert parsed.target_name == "caelestia"
    assert parsed.plugin_configs["music"]["enabled"] is False


def test_cli_plugin_policy_target_and_pause_pin(tmp_path: Path, capsys):
    wp_dir = tmp_path / "walls"
    wp_dir.mkdir()
    img = wp_dir / "dark.png"
    Image.new("RGB", (64, 64), color=(15, 20, 40)).save(img, "PNG")

    cfg = tmp_path / "borealis.toml"
    cfg.write_text(
        f'[general]\ntarget = "none"\npolicy = "adaptive"\ncooldown = 0\n'
        f'catalog_path = "{tmp_path / "cat.db"}"\n'
        f'state_dir = "{tmp_path / "state"}"\n'
        f'wallpaper_dirs = ["{wp_dir}"]\n',
        encoding="utf-8",
    )

    assert main(["-c", str(cfg), "plugins", "disable", "music"]) == 0
    assert main(["-c", str(cfg), "policy", "contrary"]) == 0
    assert main(["-c", str(cfg), "target", "caelestia"]) == 0

    reloaded = load_config(str(cfg))
    assert reloaded.plugin_configs["music"]["enabled"] is False
    assert reloaded.policy_mode == "contrary"
    assert reloaded.target_name == "caelestia"

    # Switch target back to 'none' for sandboxed apply/pin tests
    assert main(["-c", str(cfg), "target", "none"]) == 0

    # Pause persists to SQLite so `apply` skips automatically
    assert main(["-c", str(cfg), "pause"]) == 0
    capsys.readouterr()
    assert main(["-c", str(cfg), "--offline", "--json", "apply"]) == 0
    res = json.loads(capsys.readouterr().out)
    assert res["status"] == "skipped"
    assert res["reason"] == "paused"

    assert main(["-c", str(cfg), "resume"]) == 0
    assert main(["-c", str(cfg), "pin", str(img)]) == 0
    capsys.readouterr()
    assert main(["-c", str(cfg), "--offline", "--json", "apply"]) == 0
    res2 = json.loads(capsys.readouterr().out)
    assert res2["status"] == "skipped"
    assert "pinned" in res2["reason"]

    assert main(["-c", str(cfg), "unpin"]) == 0
