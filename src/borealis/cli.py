"""CLI entrypoint for Borealis v0.2 — pure, zero-daemon wallpaper decision engine."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any, List, Optional, Tuple

from borealis import __app_name__, __version__
from borealis.config import load_config, update_toml_setting
from borealis.engine import BorealisEngine
from borealis.targets import TargetDispatcher
from borealis.ui import (
    add_agent_args,
    add_color_args,
    handle_agent_args,
    handle_color_args,
    ui,
)

POLICY_DESCRIPTIONS: List[Tuple[str, str]] = [
    ("adaptive", "adaptive  — mirror nice weather, contrary on cold/haze/stress/fatigue"),
    ("mirror", "mirror    — strictly match weather, AQI, stress, and light"),
    ("contrary", "contrary  — offset gloomy/cold/stressful conditions with warm calm tones"),
    ("palette", "palette   — lock selection to your configured hex color palette"),
]

TARGET_DESCRIPTIONS: List[Tuple[str, str]] = [
    ("auto", "auto      — Caelestia Shell when running, else awww fallback"),
    ("caelestia", "caelestia — native Quickshell GPU shader + video + Material You"),
    ("awww", "awww      — Wayland awww-daemon (images & animated GIFs)"),
    ("swww", "swww      — Wayland swww-daemon"),
    ("hyprpaper", "hyprpaper — Hyprland native hyprpaper (auto-unloads old frames)"),
    ("command", "command   — custom safe argv template in [target]"),
    ("none", "none      — state files only (~/.local/state/borealis/current.json)"),
]


def setup_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def _persist_setting(
    engine: BorealisEngine,
    section: str,
    key: str,
    value: Any,
) -> Tuple[str, str]:
    """Write setting to writable borealis.toml, or fall back to SQLite kv_state overrides."""
    wrote, path = update_toml_setting(
        section=section,
        key=key,
        value=value,
        config_path=engine.config.config_path,
    )
    if wrote:
        return ("toml", str(path))

    overrides = engine.catalog.get_state("overrides") or {}
    if not isinstance(overrides, dict):
        overrides = {}
    parts = section.split(".")
    cursor = overrides
    for part in parts:
        if not isinstance(cursor.get(part), dict):
            cursor[part] = {}
        cursor = cursor[part]
    cursor[key] = value
    engine.catalog.set_state("overrides", overrides)
    return ("sqlite", str(engine.catalog.db_path))


def print_help() -> None:
    if ui.is_agent:
        print(
            f"""Borealis v{__version__} - Atmospheric & Astronomical Dynamic Wallpaper Engine
Usage: borealis [command] [options]

Commands:
  (no args)              Open interactive Prism Control Center (or status when non-TTY/--json)
  status                 Display live telemetry & scoring dashboard
  list / ls              Show indexed wallpapers table (supports -n LIMIT)
  apply                  Smart rotation step (respects pause, pin, fullscreen, cooldown; --force)
  pick                   Evaluate & pick without applying (--path, --json, -q QUERY)
  next                   Immediately switch to next scored wallpaper (-q QUERY)
  prev                   Revert to previous wallpaper in history
  set [target]           Apply wallpaper by path, tag, mood, or search query (--pin)
  pause / resume         Pause or resume automatic 'apply'
  pin [target] / unpin   Lock current or specified wallpaper until unpinned
  plugins [subcmd]       list | toggle | enable <p> | disable <p> | interval <p> <sec> (alias: plugin)
  policy [mode]          Inspect or change policy (adaptive, mirror, contrary, palette)
  target [name]          Inspect or change output target (auto, caelestia, awww, ...)
  search <query>         Full-text search across indexed wallpapers with OKLab metrics
  explain [-n TOP]       Show merged intent, bounds, and top-N candidate score breakdowns
  tag [item] [+t|-t...]  View or edit multi-axis tags (--current, --prev, --clear, --clear-axis)
  tags [--axes]          List indexed tags grouped by category/axis
  export / import FILE   Backup or restore hash-keyed multi-dimensional tags JSON
  index                  Sync SQLite visual & FTS5 catalog (--force)
  mcp                    Run Model Context Protocol (MCP) stdio server

Options:
  -A, --agent            Compact machine/agent friendly output mode
  --json                 Structured JSON output mode
  -c, --config PATH      Path to borealis.toml configuration file
  -d, --dir DIR          Wallpaper directory to index (repeatable)
  -t, --target NAME      Override output target (auto, caelestia, awww, swww, hyprpaper, command, none)
  -p, --policy MODE      Override policy (adaptive, mirror, contrary, palette)
  --offline              Skip network signal plugins (use cached/local values)
  -v, --verbose          Enable verbose debug logging
  -h, --help             Show this help message and exit
  -V, --version          Show version and exit
"""
        )
        return

    print(
        f"""{ui.badge()} {ui.bold("Atmospheric & Astronomical Dynamic Wallpaper Engine")}

{ui.blue("Usage:")}
  borealis                           Open interactive Control Center (catalog, tags, plugins, policy)
  borealis status [options]          Display live telemetry dashboard
  borealis <command> [options]

{ui.blue("Selection & Playback:")}
  apply [--force]     Smart rotation step for timers/cron (respects pause, pin, fullscreen, cooldown)
  pick [--path]       Evaluate & pick without applying (pipe with --path or --json)
  next [-q QUERY]     Immediately switch to next scored wallpaper
  prev                Revert to previous wallpaper in history
  set [target]        Apply by image path, tag, mood, or search query (--pin)
  pause / resume      Pause or resume automatic 'apply'
  pin [target]        Pin current (or chosen) wallpaper; 'unpin' to release

{ui.blue("Configuration (Prism UI):")}
  plugins [toggle|enable|disable|interval]   Configure signal plugins & TTLs
  policy [mode]                              Pick policy (adaptive / mirror / contrary / palette)
  target [name]                              Pick output target (auto / caelestia / awww / ...)

{ui.blue("Catalog & Agent:")}
  list [-n LIMIT]     Display indexed wallpapers table (aliases: ls, catalog)
  search <query>      Full-text search with OKLab brightness, warmth, and palette
  explain [-n TOP]    Inspect merged intent, bounds, and top-N candidate score breakdown
  tag [item] [tags]   Add/remove multi-axis tags (+mood:cozy -storm --clear --clear-axis --prev)
  tags [--axes]       View tags grouped by category/axis
  export / import F   Export or import hash-keyed tags JSON (portable across moves/rebuilds)
  index [--force]     Sync SQLite visual & 5-frame video/GIF catalog
  mcp                 Run Model Context Protocol (MCP) stdio server

{ui.blue("Options:")}
  -c, --config PATH          Path to borealis.toml
  -d, --dir DIR              Wallpaper directory to index (repeatable)
  -t, --target NAME          Target: auto, caelestia, awww, swww, hyprpaper, command, none
  -p, --policy MODE          Policy: adaptive, mirror, contrary, palette
  --offline                  Use cached/local plugins only (skip network)
  -v, --verbose              Verbose debug logging
  -h, --help                 Show this help message and exit
  -V, --version              Show version and exit
"""
    )


def main(argv: Optional[List[str]] = None) -> int:
    raw_args = list(argv) if argv is not None else sys.argv[1:]
    handle_agent_args(raw_args)
    handle_color_args(raw_args)

    if any(a in ("-h", "--help", "help") for a in raw_args):
        print_help()
        return 0

    if ui.handle_version_arg(raw_args, __version__):
        return 0

    parser = argparse.ArgumentParser(prog=__app_name__, add_help=False)
    parser.add_argument("-c", "--config", type=str, default=None)
    parser.add_argument("-d", "--dir", dest="dirs", action="append", type=str)
    parser.add_argument(
        "-t", "--target", type=str, choices=list(TargetDispatcher.VALID_TARGETS)
    )
    parser.add_argument(
        "-p", "--policy", type=str, choices=["adaptive", "mirror", "contrary", "palette"]
    )
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("-v", "--verbose", action="store_true")
    add_color_args(parser)
    add_agent_args(parser)
    parser.add_argument("-V", "--version", action="store_true")

    subparsers = parser.add_subparsers(dest="command")

    for cmd_name in (
        "status",
        "prev",
        "pause",
        "resume",
        "unpin",
        "mcp",
    ):
        sp = subparsers.add_parser(cmd_name)
        add_color_args(sp)
        add_agent_args(sp)

    p_tags = subparsers.add_parser("tags")
    p_tags.add_argument("--axes", action="store_true")
    add_color_args(p_tags)
    add_agent_args(p_tags)

    p_tag = subparsers.add_parser("tag")
    p_tag.add_argument("--current", action="store_true")
    p_tag.add_argument("--prev", action="store_true")
    p_tag.add_argument("-a", "--add", action="append", default=[])
    p_tag.add_argument("-r", "--remove", action="append", default=[])
    p_tag.add_argument("--clear-axis", action="append", default=[])
    p_tag.add_argument("--clear", action="store_true")
    p_tag.add_argument("--weight", type=float, default=None)
    p_tag.add_argument("tokens", nargs="*")
    add_color_args(p_tag)
    add_agent_args(p_tag)

    p_export = subparsers.add_parser("export")
    p_export.add_argument("file", type=str)
    add_color_args(p_export)
    add_agent_args(p_export)

    p_import = subparsers.add_parser("import")
    p_import.add_argument("file", type=str)
    add_color_args(p_import)
    add_agent_args(p_import)

    p_apply = subparsers.add_parser("apply")
    p_apply.add_argument("--force", "-f", action="store_true")
    p_apply.add_argument("-q", "--query", type=str, default=None)
    add_color_args(p_apply)
    add_agent_args(p_apply)

    p_pick = subparsers.add_parser("pick")
    p_pick.add_argument("--path", action="store_true")
    p_pick.add_argument("-q", "--query", type=str, default=None)
    add_color_args(p_pick)
    add_agent_args(p_pick)

    p_next = subparsers.add_parser("next")
    p_next.add_argument("-q", "--query", type=str, default=None)
    add_color_args(p_next)
    add_agent_args(p_next)

    p_set = subparsers.add_parser("set")
    p_set.add_argument("item", nargs="?", default=None)
    p_set.add_argument("--pin", action="store_true")
    add_color_args(p_set)
    add_agent_args(p_set)

    p_pin = subparsers.add_parser("pin")
    p_pin.add_argument("item", nargs="?", default=None)
    add_color_args(p_pin)
    add_agent_args(p_pin)

    p_plugins = subparsers.add_parser("plugins", aliases=["plugin"])
    p_plugins.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=["list", "toggle", "enable", "disable", "interval"],
    )
    p_plugins.add_argument("plugin_name", nargs="?", default=None)
    p_plugins.add_argument("seconds", nargs="?", type=int, default=None)
    add_color_args(p_plugins)
    add_agent_args(p_plugins)

    p_list = subparsers.add_parser("list", aliases=["ls", "catalog"])
    p_list.add_argument("-n", "--limit", type=int, default=30)
    add_color_args(p_list)
    add_agent_args(p_list)

    p_policy = subparsers.add_parser("policy")
    p_policy.add_argument(
        "mode",
        nargs="?",
        default=None,
        choices=["adaptive", "mirror", "contrary", "palette"],
    )
    add_color_args(p_policy)
    add_agent_args(p_policy)

    p_target = subparsers.add_parser("target")
    p_target.add_argument(
        "name",
        nargs="?",
        default=None,
        choices=list(TargetDispatcher.VALID_TARGETS),
    )
    add_color_args(p_target)
    add_agent_args(p_target)

    p_search = subparsers.add_parser("search")
    p_search.add_argument("query", nargs="+")
    p_search.add_argument("-n", "--limit", type=int, default=15)
    add_color_args(p_search)
    add_agent_args(p_search)

    p_explain = subparsers.add_parser("explain")
    p_explain.add_argument("-n", "--limit", type=int, default=8)
    p_explain.add_argument("-q", "--query", type=str, default=None)
    add_color_args(p_explain)
    add_agent_args(p_explain)

    p_index = subparsers.add_parser("index")
    p_index.add_argument("--force", "-f", action="store_true")
    add_color_args(p_index)
    add_agent_args(p_index)

    # Allow `borealis tag <file> -mood:dark` shorthand without argparse treating `-mood:dark` as an unknown flag
    known_tag_flags = {
        "--current",
        "--prev",
        "-a",
        "--add",
        "-r",
        "--remove",
        "--clear-axis",
        "--clear",
        "--weight",
        "--json",
        "-A",
        "--agent",
        "--no-color",
        "--color",
        "-v",
        "--verbose",
        "--offline",
        "-c",
        "--config",
        "-d",
        "--dir",
        "-t",
        "--target",
        "-p",
        "--policy",
    }
    extra_remove_tags: List[str] = []
    if "tag" in raw_args:
        tag_idx = raw_args.index("tag")
        cleaned = list(raw_args[: tag_idx + 1])
        i = tag_idx + 1
        while i < len(raw_args):
            tok = raw_args[i]
            if (
                tok.startswith("-")
                and len(tok) > 1
                and not tok.startswith("--")
                and tok not in known_tag_flags
                and tok != "-a"
                and tok != "-r"
            ):
                extra_remove_tags.append(tok[1:])
            else:
                cleaned.append(tok)
            i += 1
        raw_args = cleaned

    args = parser.parse_args(raw_args)
    if args.version:
        ui.version(__version__)
        return 0

    setup_logging(args.verbose)
    raw_command = args.command
    if raw_command == "plugin":
        command = "plugins"
    elif raw_command in ("ls", "catalog"):
        command = "list"
    else:
        command = raw_command

    if command == "mcp":
        from borealis.mcp import StdioMCPServer

        StdioMCPServer().run()
        return 0

    config = load_config(args.config)
    if args.dirs:
        config.wallpaper_dirs = [Path(d).expanduser().resolve() for d in args.dirs]
        config.wallpaper_dir = config.wallpaper_dirs[0]
    if args.target:
        config.target_name = args.target
    if args.policy:
        config.policy_mode = args.policy

    engine = BorealisEngine(config)
    try:
        if command is None:
            if (
                sys.stdin.isatty()
                and not ui.is_json
                and not ui.is_agent
                and not getattr(ui, "is_toon", False)
            ):
                from borealis.interactive import run_interactive_hub

                return run_interactive_hub(
                    engine=engine,
                    config=config,
                    persist_setting=_persist_setting,
                    offline=args.offline,
                )
            engine.print_status_dashboard(offline=args.offline)
            return 0

        if command == "status":
            engine.print_status_dashboard(offline=args.offline)
            return 0

        if command == "list":
            entries = sorted(
                engine.catalog.list_entries(), key=lambda e: e.path.name.lower()
            )
            if ui.is_json or ui.is_agent:
                print(
                    json.dumps(
                        {
                            "count": len(entries),
                            "items": [
                                {
                                    "path": str(e.path),
                                    "name": e.path.name,
                                    "media_type": e.media_type,
                                    "brightness": e.brightness,
                                    "warmth": e.warmth,
                                    "weight": e.weight,
                                    "tags": sorted(e.tags),
                                }
                                for e in entries[: args.limit]
                            ],
                        },
                        indent=2,
                    )
                )
                return 0
            if not entries:
                ui.warn(
                    f"Catalog is empty. Put images/videos in {', '.join(str(d) for d in config.wallpaper_dirs)}."
                )
                return 0
            from borealis.interactive import render_catalog_table

            print(
                render_catalog_table(
                    entries,
                    current_path=engine.current_path,
                    limit=args.limit,
                )
            )
            return 0

        if command == "apply":
            res = engine.apply(
                force=args.force,
                offline=args.offline,
                policy_override=args.policy,
                query=args.query,
            )
            if ui.is_json:
                print(json.dumps(res, indent=2))
            elif res.get("status") == "skipped":
                ui.info(f"Skipped: {res.get('reason')}")
            elif res.get("applied") and res.get("wallpaper"):
                ui.success(
                    f"Applied {ui.bold(Path(res['wallpaper']).name)} | Mood: {ui.cyan(str(res.get('mood')))} | Score: {res.get('score')}"
                )
            else:
                ui.error(f"Apply failed: {res.get('reason') or res.get('wallpaper')}")
                return 1
            return 0

        if command == "pick":
            res = engine.pick(
                offline=args.offline,
                policy_override=args.policy,
                query=args.query,
            )
            if args.path:
                if res.get("wallpaper"):
                    print(res["wallpaper"])
                    return 0
                return 1
            if ui.is_json:
                print(json.dumps(res, indent=2))
            elif res.get("wallpaper"):
                ui.success(
                    f"Picked {ui.bold(Path(res['wallpaper']).name)} | Mood: {ui.cyan(str(res.get('mood')))} | Score: {res.get('score')}"
                )
            else:
                ui.error(str(res.get("reason", "No wallpaper found")))
                return 1
            return 0

        if command == "next":
            res = engine.apply(
                force=True,
                offline=args.offline,
                policy_override=args.policy,
                query=args.query,
            )
            if ui.is_json:
                print(json.dumps(res, indent=2))
            elif res.get("applied") and res.get("wallpaper"):
                ui.success(
                    f"Switched to {ui.bold(Path(res['wallpaper']).name)} (Mood: {ui.cyan(str(res.get('mood')))})"
                )
            else:
                ui.error(f"Failed to switch wallpaper: {res}")
                return 1
            return 0

        if command == "prev":
            prev = engine.step_previous()
            if ui.is_json:
                print(json.dumps({"status": "ok" if prev else "error", "wallpaper": str(prev) if prev else None}))
            elif prev:
                ui.success(f"Reverted to {ui.bold(prev.name)}")
            else:
                ui.error("No previous wallpaper in history.")
            return 0 if prev else 1

        if command == "pause":
            res = engine.pause()
            if ui.is_json:
                print(json.dumps(res, indent=2))
            else:
                ui.success("Paused automatic wallpaper rotation.")
            return 0

        if command == "resume":
            res = engine.resume()
            if ui.is_json:
                print(json.dumps(res, indent=2))
            else:
                ui.success("Resumed automatic wallpaper rotation.")
            return 0

        if command == "pin":
            res = engine.pin(target=args.item)
            if ui.is_json:
                print(json.dumps(res, indent=2))
            elif res.get("status") == "ok":
                ui.success(f"Pinned wallpaper: {ui.bold(str(res.get('pinned')))}")
            else:
                ui.error(str(res.get("error", "Pin failed")))
            return 0 if res.get("status") == "ok" else 1

        if command == "unpin":
            res = engine.unpin()
            if ui.is_json:
                print(json.dumps(res, indent=2))
            else:
                ui.success("Unpinned wallpaper.")
            return 0

        if command == "set":
            tag = args.item
            if not tag:
                if sys.stdin.isatty():
                    tags = engine.catalog.get_tag_counts()
                    if tags:
                        options = [
                            (t, f"{t:<20} ({c} wallpapers)") for t, c in tags.items()
                        ]
                        tag = ui.select("Select wallpaper tag or mood:", options)
                    else:
                        ui.error("No wallpaper tags indexed.")
                        return 1
                else:
                    ui.error("Missing target argument for 'borealis set'.")
                    return 1
            path = engine.set_wallpaper(tag, pin=args.pin)
            if path:
                ui.success(f"Applied {ui.bold(path.name)} for '{ui.cyan(tag)}'")
                return 0
            ui.error(f"No wallpapers found matching '{tag}'.")
            return 1

        if command == "plugins":
            plist = engine.bus.list_plugins()
            valid_names = {p["name"] for p in plist}

            if args.action == "list":
                if ui.is_json or ui.is_agent:
                    print(json.dumps({"plugins": plist}, indent=2))
                    return 0
                lines = []
                for p in plist:
                    state = ui.green("ON ") if p["enabled"] else ui.dim("OFF")
                    net = "net" if p["network"] else "loc"
                    lines.append(
                        f"[{state}] {ui.cyan(p['name']):<14} ttl={p['ttl']:>5}s ({net}) — {ui.dim(p['description'])}"
                    )
                ui.panel("BOREALIS SIGNAL PLUGINS", lines)
                return 0

            if args.action == "toggle":
                if not sys.stdin.isatty():
                    ui.error("Interactive 'plugins toggle' requires a TTY. Use 'plugins enable|disable <name>'.")
                    return 1
                options = [
                    (p["name"], f"{p['name']:<14} (ttl={p['ttl']}s) — {p['description']}")
                    for p in plist
                ]
                preselected = {p["name"] for p in plist if p["enabled"]}
                selected = set(
                    ui.multiselect(
                        "Toggle Borealis Signal Plugins (Space to toggle, Enter to save):",
                        options,
                        preselected=preselected,
                    )
                )
                where = ""
                for p in plist:
                    want = p["name"] in selected
                    if want != p["enabled"]:
                        where, _ = _persist_setting(
                            engine, f"plugins.{p['name']}", "enabled", want
                        )
                if where:
                    ui.success(f"Updated enabled plugins ({where}).")
                else:
                    ui.info("No plugin changes made.")
                return 0

            if args.action in ("enable", "disable"):
                pname = args.plugin_name
                if not pname or pname not in valid_names:
                    ui.error(f"Unknown plugin '{pname}'. Valid: {', '.join(sorted(valid_names))}")
                    return 1
                want = args.action == "enable"
                where, loc = _persist_setting(engine, f"plugins.{pname}", "enabled", want)
                if ui.is_json:
                    print(json.dumps({"status": "ok", "plugin": pname, "enabled": want, "storage": where, "path": loc}))
                else:
                    ui.success(f"Plugin '{ui.cyan(pname)}' {'enabled' if want else 'disabled'} ({where}: {loc})")
                return 0

            if args.action == "interval":
                pname = args.plugin_name
                if not pname or pname not in valid_names or args.seconds is None:
                    ui.error("Usage: borealis plugins interval <plugin_name> <seconds>")
                    return 1
                where, loc = _persist_setting(
                    engine, f"plugins.{pname}", "interval", max(0, int(args.seconds))
                )
                ui.success(f"Plugin '{ui.cyan(pname)}' interval set to {args.seconds}s ({where}: {loc})")
                return 0

        if command == "policy":
            mode = args.mode
            if not mode:
                if sys.stdin.isatty() and not ui.is_json:
                    idx = next(
                        (i for i, (k, _) in enumerate(POLICY_DESCRIPTIONS) if k == engine.config.policy_mode),
                        0,
                    )
                    mode = ui.select(
                        "Select Borealis Selection Policy:",
                        POLICY_DESCRIPTIONS,
                        default_index=idx,
                    )
                else:
                    if ui.is_json:
                        print(json.dumps({"policy": engine.config.policy_mode}))
                    else:
                        ui.info(f"Active policy: {ui.cyan(engine.config.policy_mode)}")
                    return 0
            where, loc = _persist_setting(engine, "general", "policy", mode)
            _persist_setting(engine, "policy", "mode", mode)
            if ui.is_json:
                print(json.dumps({"status": "ok", "policy": mode, "storage": where, "path": loc}))
            else:
                ui.success(f"Policy set to '{ui.cyan(mode)}' ({where}: {loc})")
            return 0

        if command == "target":
            tname = args.name
            if not tname:
                if sys.stdin.isatty() and not ui.is_json:
                    idx = next(
                        (i for i, (k, _) in enumerate(TARGET_DESCRIPTIONS) if k == engine.config.target_name),
                        0,
                    )
                    tname = ui.select(
                        f"Select Output Target (auto resolves to '{engine.target.resolve_target()}'):",
                        TARGET_DESCRIPTIONS,
                        default_index=idx,
                    )
                else:
                    if ui.is_json:
                        print(
                            json.dumps(
                                {
                                    "configured_target": engine.config.target_name,
                                    "resolved_target": engine.target.resolve_target(),
                                    "supports_video": engine.target.supports_video(),
                                }
                            )
                        )
                    else:
                        ui.info(
                            f"Target: {ui.cyan(engine.config.target_name)} (resolves to {ui.bold(engine.target.resolve_target())})"
                        )
                    return 0
            where, loc = _persist_setting(engine, "general", "target", tname)
            if ui.is_json:
                print(json.dumps({"status": "ok", "target": tname, "storage": where, "path": loc}))
            else:
                ui.success(f"Target set to '{ui.cyan(tname)}' ({where}: {loc})")
            return 0

        if command == "search":
            q = " ".join(args.query)
            matches = engine.catalog.search(q, limit=args.limit)
            if ui.is_json or ui.is_agent:
                print(
                    json.dumps(
                        {
                            "query": q,
                            "count": len(matches),
                            "results": [
                                {
                                    "path": str(m.path),
                                    "media_type": m.media_type,
                                    "tags": sorted(m.tags),
                                    "brightness": m.brightness,
                                    "warmth": m.warmth,
                                    "chroma": m.chroma,
                                    "palette": m.palette,
                                }
                                for m in matches
                            ],
                        },
                        indent=2,
                    )
                )
                return 0
            if not matches:
                ui.warn(f"No wallpapers matched '{q}'.")
                return 0
            lines = [
                f"{ui.bold(m.path.name):<42} [{m.media_type[:3]}] L={m.brightness:.2f} W={m.warmth:+.2f} {ui.dim(' '.join(m.palette[:3]))}"
                for m in matches
            ]
            ui.panel(f"SEARCH RESULTS: '{q}' ({len(matches)})", lines)
            return 0

        if command == "explain":
            data = engine.explain(
                limit=args.limit,
                offline=args.offline,
                policy_override=args.policy,
                query=args.query,
            )
            if ui.is_json or ui.is_agent:
                print(json.dumps(data, indent=2))
                return 0
            intent = data["intent"]
            bounds_str = (
                ", ".join(f"{k}={v}" for k, v in intent.get("bounds", {}).items())
                or "none"
            )
            tags_str = (
                ", ".join(f"{k}:{v:+.1f}" for k, v in intent.get("tags", {}).items())
                or "none"
            )
            lines = [
                f"{ui.bold('Policy / Mood:')}  {ui.magenta(str(intent['mood']))} via {ui.cyan(str(data['policy']))} ({ui.dim(str(intent['reason']))})",
                f"{ui.bold('Target Vector:')}  L={intent['brightness']} W={intent['warmth']:+} C={intent['chroma']} B={intent['busyness']}",
                f"{ui.bold('Clamp Bounds:')}   {ui.dim(bounds_str)}",
                f"{ui.bold('Signed Tags:')}    {ui.dim(tags_str)}",
                f"{ui.bold('Contributors:')}   {ui.dim(', '.join(intent.get('contributors', [])))}",
                f"{ui.bold('Formula:')}        {ui.dim(str(data['formula']))}",
                "",
                f"{ui.bold('#   SCORE  VIS   TAG   PAL   REC   NAME')}",
                ui.dim("-" * 72),
            ]
            for item in data["top"]:
                bd = item["breakdown"]
                nm = item["name"][:36]
                score_str = f"{item['score']:.3f}"
                lines.append(
                    f"{item['rank']:<3} {ui.green(score_str)}  "
                    f"{bd['visual']:.2f}  {bd['tags']:+.2f}  {bd['palette']:.2f}  "
                    f"-{bd['recency_penalty']:.2f}  {nm}"
                )
            ui.panel(
                f"BOREALIS SCORING EXPLAIN ({data['total_candidates']} candidates)",
                lines,
            )
            return 0

        if command == "index":
            stats = engine.sync_catalog(force_reanalyze=args.force)
            if ui.is_json:
                print(json.dumps(stats, indent=2))
            else:
                ui.success(
                    f"Catalog synced: {stats['total']} total ({stats['added']} added, {stats['updated']} updated, {stats['unchanged']} unchanged, {stats['removed']} removed)"
                )
            return 0

        if command == "tag":
            # Determine target wallpaper item and tag tokens
            tokens = list(args.tokens)
            item_ref: Optional[str] = None
            target_entry = None

            if args.current:
                if engine.current_path:
                    target_entry = engine.catalog.get_entry(engine.current_path)
            elif args.prev:
                prev_p = engine.catalog.get_previous_path(engine.current_path)
                if prev_p:
                    target_entry = engine.catalog.get_entry(prev_p)
            else:
                # First token is the item reference if it does not start with '+'
                if tokens and not tokens[0].startswith("+"):
                    item_ref = tokens.pop(0)
                    matches = engine.catalog.resolve_item(item_ref)
                    if len(matches) == 1:
                        target_entry = matches[0]
                    elif len(matches) > 1:
                        if sys.stdin.isatty() and not ui.is_json:
                            opts = [(str(m.path), m.path.name) for m in matches[:15]]
                            picked_p = ui.select(
                                f"Multiple wallpapers matched '{item_ref}':", opts
                            )
                            target_entry = engine.catalog.get_entry(picked_p)
                        else:
                            ui.error(
                                f"Ambiguous item '{item_ref}' ({len(matches)} matches). Pass a more specific filename or full path."
                            )
                            return 1
                    else:
                        ui.error(f"No indexed wallpaper matched '{item_ref}'.")
                        return 1
                elif engine.current_path:
                    target_entry = engine.catalog.get_entry(engine.current_path)
                elif sys.stdin.isatty() and not ui.is_json:
                    hist = engine.catalog.recent_history(limit=10)
                    if hist:
                        opts = [(h["path"], Path(h["path"]).name) for h in hist]
                        picked_p = ui.select("Select a recent wallpaper to tag:", opts)
                        target_entry = engine.catalog.get_entry(picked_p)

            if target_entry is None:
                ui.error(
                    "No wallpaper specified (and no active/previous wallpaper found). Example: borealis tag cabin.jpg +mood:cozy"
                )
                return 1

            add_list = list(args.add)
            rem_list = list(args.remove) + extra_remove_tags
            for tok in tokens:
                if tok.startswith("+"):
                    add_list.append(tok[1:])
                elif tok.startswith("-"):
                    rem_list.append(tok[1:])
                else:
                    add_list.append(tok)

            has_mutation = bool(
                add_list or rem_list or args.clear_axis or args.clear or args.weight is not None
            )
            if has_mutation:
                updated = engine.catalog.update_tags(
                    target_entry.path,
                    add=add_list,
                    remove=rem_list,
                    clear_axes=args.clear_axis,
                    clear_all=args.clear,
                    weight=args.weight,
                )
                assert updated is not None
                target_entry = updated

            grouped: dict[str, list[str]] = {}
            for t in sorted(target_entry.tags):
                if ":" in t:
                    ax, val = t.split(":", 1)
                    grouped.setdefault(ax, []).append(val)
                else:
                    grouped.setdefault("unscoped", []).append(t)

            if ui.is_json or ui.is_agent:
                print(
                    json.dumps(
                        {
                            "status": "ok",
                            "path": str(target_entry.path),
                            "content_hash": target_entry.content_hash,
                            "weight": target_entry.weight,
                            "tags": sorted(target_entry.tags),
                            "axes": grouped,
                        },
                        indent=2,
                    )
                )
                return 0

            lines = [
                f"{ui.bold('File:')}    {ui.cyan(target_entry.path.name)}",
                f"{ui.bold('Hash:')}    {ui.dim(target_entry.content_hash)} | Weight: {target_entry.weight}",
                "",
            ]
            if grouped:
                for ax, vals in sorted(grouped.items()):
                    lines.append(f"{ui.magenta(ax):<16} {', '.join(vals)}")
            else:
                lines.append(ui.dim("(no tags — scored purely by OKLab visual signature)"))
            ui.panel("WALLPAPER TAGS", lines)
            return 0

        if command == "export":
            out_path = Path(args.file).expanduser()
            payload = engine.catalog.export_annotations()
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
            if ui.is_json:
                print(json.dumps({"status": "ok", "file": str(out_path), "items": len(payload["items"])}))
            else:
                ui.success(f"Exported {len(payload['items'])} hash-keyed tag records to {ui.cyan(str(out_path))}")
            return 0

        if command == "import":
            in_path = Path(args.file).expanduser()
            if not in_path.is_file():
                ui.error(f"File not found: {in_path}")
                return 1
            payload = json.loads(in_path.read_text(encoding="utf-8"))
            count = engine.catalog.import_annotations(payload)
            if ui.is_json:
                print(json.dumps({"status": "ok", "file": str(in_path), "imported": count}))
            else:
                ui.success(f"Imported {count} hash-keyed tag records from {ui.cyan(str(in_path))}")
            return 0

        if command == "tags":
            axes_map = engine.catalog.get_axes_summary()
            tags = engine.catalog.get_tag_counts()
            if ui.is_agent or ui.is_json or getattr(ui, "is_toon", False):
                if args.axes:
                    print(json.dumps({"axes": axes_map}, indent=2))
                else:
                    ui.data(
                        data=[{"tag": t, "count": c} for t, c in tags.items()],
                        title="Borealis Wallpaper Tags",
                        headers=["tag", "count"],
                        rows=[[t, c] for t, c in tags.items()],
                    )
                return 0
            dirs_str = ", ".join(str(d) for d in config.wallpaper_dirs)
            lines = [
                f"{ui.bold('Total Wallpapers:')}  {engine.indexed_count} indexed",
                f"{ui.bold('Repositories:')}      {ui.dim(dirs_str)}",
                "",
            ]
            if args.axes:
                for ax, vals in axes_map.items():
                    total_uses = sum(vals.values())
                    preview = ", ".join(f"{v}({c})" for v, c in list(vals.items())[:6])
                    lines.append(f"{ui.magenta(ax):<16} {total_uses:>3} uses — {ui.dim(preview)}")
                ui.panel("BOREALIS TAG CATEGORIES (AXES)", lines)
            else:
                if not axes_map:
                    lines.append(ui.dim("No tags yet. Use `borealis tag <file> +mood:cozy +weather:rain` to tag wallpapers."))
                else:
                    for ax, vals in axes_map.items():
                        lines.append(ui.bold(f"[{ax}]"))
                        for v, c in vals.items():
                            lines.append(f"  {ui.cyan(v):<28} {c}")
                ui.panel("BOREALIS WALLPAPER TAGS", lines)
            return 0

        print_help()
        return 1
    finally:
        engine.catalog.close()


if __name__ == "__main__":
    sys.exit(main())
