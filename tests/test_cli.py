"""Tests for Borealis CLI parsing, offline status, pick --path, tags, and plugins."""

import json
from pathlib import Path

from PIL import Image

from borealis import __version__
from borealis.cli import main


def test_cli_version(capsys):
    ret = main(["--version"])
    assert ret == 0
    captured = capsys.readouterr()
    assert f"v{__version__}" in captured.out


def test_cli_help(capsys):
    ret = main(["--help"])
    assert ret == 0
    captured = capsys.readouterr()
    assert "Atmospheric & Astronomical Dynamic Wallpaper Engine" in captured.out


def test_cli_status_offline(capsys, tmp_path: Path):
    cfg = tmp_path / "borealis.toml"
    cfg.write_text(
        f'[general]\ntarget = "none"\ncatalog_path = "{tmp_path / "cat.db"}"\n'
        f'state_dir = "{tmp_path / "state"}"\nwallpaper_dirs = ["{tmp_path}"]\n',
        encoding="utf-8",
    )
    ret = main(["-c", str(cfg), "--offline", "status"])
    assert ret == 0
    captured = capsys.readouterr()
    assert "BOREALIS TELEMETRY DASHBOARD" in captured.out


def test_cli_pick_path_tags_and_plugins(capsys, tmp_path: Path):
    img = tmp_path / "test_cabin.png"
    Image.new("RGB", (64, 64), color=(10, 15, 35)).save(img, "PNG")
    cfg = tmp_path / "borealis.toml"
    cfg.write_text(
        f'[general]\ntarget = "none"\ncatalog_path = "{tmp_path / "cat.db"}"\n'
        f'state_dir = "{tmp_path / "state"}"\nwallpaper_dirs = ["{tmp_path}"]\n',
        encoding="utf-8",
    )

    ret = main(["-c", str(cfg), "--offline", "pick", "--path"])
    assert ret == 0
    out = capsys.readouterr().out.strip()
    assert out == str(img.resolve())

    # Tag by filename (not full path!), add + remove + clear-axis + export/import
    assert main(["-c", str(cfg), "tag", "test_cabin.png", "+mood:cozy", "+weather:rain", "+vibe:storm"]) == 0
    assert main(["-c", str(cfg), "tag", "test_cabin.png", "-vibe:storm"]) == 0
    capsys.readouterr()

    assert main(["-c", str(cfg), "tags", "--axes"]) == 0
    axes_out = capsys.readouterr().out
    assert "mood" in axes_out and "weather" in axes_out

    export_file = tmp_path / "tags.json"
    assert main(["-c", str(cfg), "export", str(export_file)]) == 0
    assert export_file.is_file()
    assert main(["-c", str(cfg), "tag", "test_cabin.png", "--clear"]) == 0
    assert main(["-c", str(cfg), "import", str(export_file)]) == 0

    ret2 = main(["-c", str(cfg), "plugins"])
    assert ret2 == 0
    assert "air_quality" in capsys.readouterr().out

    ret4 = main(["-c", str(cfg), "--offline", "explain", "-n", "5"])
    assert ret4 == 0
    assert "BOREALIS SCORING EXPLAIN" in capsys.readouterr().out


def test_cli_agent_mode(capsys):
    ret = main(["--agent", "--help"])
    assert ret == 0
    captured = capsys.readouterr()
    assert "-A, --agent" in captured.out
    assert "\033[" not in captured.out


def test_cli_list_plugin_alias_and_interactive_hub(tmp_path: Path, monkeypatch, capsys):
    wp_dir = tmp_path / "walls"
    wp_dir.mkdir()
    img = wp_dir / "alpine_dawn.png"
    Image.new("RGB", (40, 40), (140, 170, 210)).save(img)

    cfg = tmp_path / "borealis.toml"
    cfg.write_text(
        f"""
[general]
target = "none"
policy = "adaptive"
catalog_path = "{tmp_path / 'cat.db'}"
state_dir = "{tmp_path / 'state'}"
wallpaper_dirs = ["{wp_dir}"]
""",
        encoding="utf-8",
    )

    # `borealis list --json`
    ret = main(["-c", str(cfg), "--offline", "list", "--json"])
    assert ret == 0
    data = json.loads(capsys.readouterr().out)
    assert data["count"] == 1
    assert data["items"][0]["name"] == "alpine_dawn.png"

    # Singular `borealis plugin list --json` alias
    ret = main(["-c", str(cfg), "--offline", "plugin", "list", "--json"])
    assert ret == 0
    pdata = json.loads(capsys.readouterr().out)
    assert any(p["name"] == "solar" for p in pdata["plugins"])

    # Interactive hub flow: open catalog -> pick wallpaper -> add tag -> back -> exit
    from borealis.config import load_config
    from borealis.engine import BorealisEngine
    from borealis.interactive import run_interactive_hub
    from borealis.cli import _persist_setting
    import borealis.interactive as inter

    select_seq = iter(["catalog", "add_tags", "back", "exit"])
    search_seq = iter([str(img.resolve()), None])
    prompt_seq = iter(["mood:serene time:dawn"])

    monkeypatch.setattr(inter, "_safe_select", lambda *a, **kw: next(select_seq))
    monkeypatch.setattr(inter, "_safe_searchbox", lambda *a, **kw: next(search_seq))
    monkeypatch.setattr(inter, "_safe_prompt", lambda *a, **kw: next(prompt_seq))

    loaded = load_config(str(cfg))
    eng = BorealisEngine(loaded)
    try:
        assert run_interactive_hub(eng, loaded, _persist_setting, offline=True) == 0
        entry = eng.catalog.get_entry(img)
        assert entry is not None
        assert "mood:serene" in entry.tags
        assert "time:dawn" in entry.tags
    finally:
        eng.catalog.close()
