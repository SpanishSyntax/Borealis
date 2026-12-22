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
    assert "Air Quality:" in captured.out
    assert "Space:" in captured.out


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
    assert "TARGET PROFILE" in capsys.readouterr().out


def test_cli_agent_mode(capsys):
    ret = main(["--agent", "--help"])
    assert ret == 0
    captured = capsys.readouterr()
    assert "-A, --agent" in captured.out
    assert "\033[" not in captured.out


def test_cli_list_plugin_alias_and_interactive_hub(tmp_path: Path, monkeypatch, capsys):
    wp_dir = tmp_path / "walls"
    wp_dir.mkdir()
    img1 = wp_dir / "alpine_dawn.png"
    img2 = wp_dir / "amber_dusk.png"
    Image.new("RGB", (40, 40), (140, 170, 210)).save(img1)
    Image.new("RGB", (40, 40), (200, 120, 60)).save(img2)

    cfg = tmp_path / "borealis.toml"
    cfg.write_text(
        f"""
[general]
target = "none"
policy = "adaptive"
cooldown = 0
catalog_path = "{tmp_path / 'cat.db'}"
state_dir = "{tmp_path / 'state'}"
wallpaper_dirs = ["{wp_dir}"]
""",
        encoding="utf-8",
    )

    # `borealis list` renders table ONCE (no duplicate table!)
    ret = main(["-c", str(cfg), "--offline", "list"])
    assert ret == 0
    list_out = capsys.readouterr().out
    assert list_out.count("BOREALIS CATALOG") == 1
    assert "alpine_dawn.png" in list_out

    # `borealis list --json` and `--toon`
    ret = main(["-c", str(cfg), "--offline", "list", "--json"])
    assert ret == 0
    data = json.loads(capsys.readouterr().out)
    assert data["count"] == 2

    ret = main(["-c", str(cfg), "--offline", "list", "--toon"])
    assert ret == 0
    toon_out = capsys.readouterr().out
    assert "alpine_dawn.png" in toon_out

    # Singular `borealis plugin list --json` alias + human table
    ret = main(["-c", str(cfg), "--offline", "plugin", "list", "--json"])
    assert ret == 0
    pdata = json.loads(capsys.readouterr().out)
    assert any(p["name"] == "solar" for p in pdata["plugins"])

    ret = main(["-c", str(cfg), "--offline", "plugins", "list"])
    assert ret == 0
    assert capsys.readouterr().out.count("BOREALIS SIGNAL PLUGINS") == 1

    # `borealis explain` renders groups + candidates tables ONCE with Chance and formula
    ret = main(["-c", str(cfg), "--offline", "explain", "-n", "2"])
    assert ret == 0
    exp_out = capsys.readouterr().out
    assert exp_out.count("SIGNAL GROUPS") == 1
    assert exp_out.count("TOP SCORED CANDIDATES") == 1
    assert "Chance" in exp_out
    assert "Visual" in exp_out

    # Test every playback & state CLI command
    assert main(["-c", str(cfg), "--offline", "next"]) == 0
    assert main(["-c", str(cfg), "--offline", "next"]) == 0
    assert main(["-c", str(cfg), "--offline", "prev"]) == 0
    assert main(["-c", str(cfg), "--offline", "set", str(img1)]) == 0
    assert main(["-c", str(cfg), "--offline", "pause"]) == 0
    assert main(["-c", str(cfg), "--offline", "resume"]) == 0
    assert main(["-c", str(cfg), "--offline", "pin"]) == 0
    assert main(["-c", str(cfg), "--offline", "unpin"]) == 0
    assert main(["-c", str(cfg), "--offline", "index"]) == 0
    assert main(["-c", str(cfg), "--offline", "status", "--toon"]) == 0
    capsys.readouterr()

    # Exhaustive interactive Control Center test: exercise EVERY SINGLE menu action!
    from borealis.cli import _persist_setting
    from borealis.config import load_config
    from borealis.engine import BorealisEngine
    from borealis.interactive import run_interactive_hub
    from borealis.ui import ui
    import borealis.interactive as inter

    ui.set_agent_mode(agent=False, json_output=False, toon_output=False)

    backup_file = tmp_path / "hub-tags.json"

    select_seq = iter(
        [
            # 1. Catalog -> edit item (apply, pin, add_tags, remove_tags, clear_axis, weight, clear_all, add_tags again for tags view, back)
            "catalog",
            "apply",
            "pin",
            "add_tags",
            "remove_tags",
            "clear_axis",
            "time",
            "weight",
            "clear_all",
            "add_tags",
            "back",
            # 2. Browse tags by axis -> drill into mood:serene -> cancel searchbox -> cancel tags
            "tags",
            # 3. Playback & scoring
            "next",
            "prev",
            "apply",
            "explain",
            # 4. Configuration toggles
            "plugins",
            "policy",
            "contrary",
            "target",
            "none",
            # 5. State toggles (pause/resume, unpin/pin)
            "pause_toggle",
            "pause_toggle",
            "pin_toggle",
            "pin_toggle",
            # 6. Status, export, import, index, exit
            "status",
            "backup",
            "export",
            "backup",
            "import",
            "index",
            "exit",
        ]
    )
    search_seq = iter(
        [
            str(img1.resolve()),  # pick img1 in catalog
            None,  # exit catalog
            "mood:serene",  # pick tag in tags view
            None,  # exit filtered catalog
            None,  # exit tags view
        ]
    )
    prompt_seq = iter(
        [
            "mood:serene weather:rain time:dawn",  # first add_tags
            "1.75",  # weight
            "mood:serene",  # re-add after clear_all so tags view has data
            str(backup_file),  # export path
            str(backup_file),  # import path
        ]
    )
    multiselect_seq = iter(
        [
            ["weather:rain"],  # remove_tags
            ["solar", "system"],  # plugins toggle
        ]
    )
    confirm_seq = iter(
        [
            True,  # clear_all confirm
            False,  # index force_reanalyze confirm
        ]
    )

    monkeypatch.setattr(inter, "_safe_select", lambda *a, **kw: next(select_seq))
    monkeypatch.setattr(inter, "_safe_searchbox", lambda *a, **kw: next(search_seq))
    monkeypatch.setattr(inter, "_safe_prompt", lambda *a, **kw: next(prompt_seq))
    monkeypatch.setattr(inter, "_safe_multiselect", lambda *a, **kw: next(multiselect_seq))
    monkeypatch.setattr(inter, "_safe_confirm", lambda *a, **kw: next(confirm_seq))

    loaded = load_config(str(cfg))
    eng = BorealisEngine(loaded)
    try:
        assert run_interactive_hub(eng, loaded, _persist_setting, offline=True) == 0
        hub_out = capsys.readouterr().out
        # No redundant catalog table printed above searchbox; explain once, tags once per loop pass (2 passes)
        assert "BOREALIS CATALOG" not in hub_out
        assert hub_out.count("TOP SCORED CANDIDATES") == 1
        assert hub_out.count("TAG CATEGORIES (AXES)") == 2
        entry = eng.catalog.get_entry(img1)
        assert entry is not None
        assert "mood:serene" in entry.tags
        assert entry.weight == 1.75
        assert backup_file.is_file()
        assert eng.config.policy_mode == "contrary"
    finally:
        eng.catalog.close()
