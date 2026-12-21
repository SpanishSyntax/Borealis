"""Interactive Prism Control Center & Catalog Editor for bare `borealis`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from borealis.catalog.store import CatalogEntry
from borealis.config import Config
from borealis.engine import BorealisEngine
from borealis.policy import build_target_intent
from borealis.targets import TargetDispatcher
from borealis.ui import ui

PersistFn = Callable[[BorealisEngine, str, str, Any], Tuple[str, str]]

POLICY_OPTIONS: List[Tuple[str, str, str]] = [
    ("adaptive", "adaptive", "Mirror pleasant weather, counter cold/stress"),
    ("mirror", "mirror", "Strictly match ambient signals"),
    ("contrary", "contrary", "Counter gloomy or stressful conditions"),
    ("palette", "palette", "Lock to configured hex palette"),
]

TARGET_OPTIONS: List[Tuple[str, str, str]] = [
    ("auto", "auto", "caelestia if running, else awww"),
    ("caelestia", "caelestia", "Quickshell GPU shader + video + Material You"),
    ("awww", "awww", "awww-daemon (images & GIFs)"),
    ("swww", "swww", "swww-daemon"),
    ("hyprpaper", "hyprpaper", "Hyprland native"),
    ("command", "command", "Custom argv template"),
    ("none", "none", "State files only"),
]


def _safe_select(
    title: str, options: Sequence[Any], default_index: int = 0
) -> Optional[str]:
    try:
        return ui.select(title, options, default_index=default_index)
    except (KeyboardInterrupt, SystemExit):
        return None


def _safe_multiselect(
    title: str,
    options: Sequence[Any],
    preselected: Optional[set[str]] = None,
) -> Optional[List[str]]:
    try:
        return list(ui.multiselect(title, options, preselected=preselected or set()))
    except (KeyboardInterrupt, SystemExit):
        return None


def _safe_searchbox(
    title: str,
    options: Sequence[Any],
    prompt: str = "❯ ",
    placeholder: str = "Filter...",
    limit: int = 12,
) -> Optional[str]:
    if not options:
        return None
    try:
        if hasattr(ui, "searchbox"):
            return ui.searchbox(
                title=title,
                options=options,
                prompt=prompt,
                placeholder=placeholder,
                limit=limit,
            )
        return ui.select(title, options)
    except (KeyboardInterrupt, SystemExit):
        return None


def _safe_prompt(message: str, default: str = "") -> Optional[str]:
    try:
        return ui.prompt(message, default=default)
    except (KeyboardInterrupt, SystemExit):
        return None


def _safe_confirm(message: str, default: bool = False) -> bool:
    try:
        return bool(ui.confirm(message, default=default))
    except (KeyboardInterrupt, SystemExit):
        return False


def _format_tags_compact(tags: Sequence[str], max_items: int = 4) -> str:
    ordered = sorted(tags)
    if not ordered:
        return "—"
    if len(ordered) <= max_items:
        return ", ".join(ordered)
    return ", ".join(ordered[:max_items]) + f" +{len(ordered) - max_items}"


def _group_tags_by_axis(tags: Sequence[str]) -> Dict[str, List[str]]:
    grouped: Dict[str, List[str]] = {}
    for raw in sorted(tags):
        if ":" in raw:
            ax, val = raw.split(":", 1)
        else:
            ax, val = "unscoped", raw
        grouped.setdefault(ax, []).append(val)
    return grouped


def score_catalog_entries(
    engine: BorealisEngine,
    entries: Sequence[CatalogEntry],
    offline: bool = True,
) -> Dict[Path, float]:
    """Compute each entry's live final selection score using cached/local signals."""
    if not entries:
        return {}
    context = engine.bus.collect(force=False, offline=offline)
    intent = build_target_intent(
        context=context,
        mode=engine.config.policy_mode.lower(),
        rules=engine.config.rules,
        policy_cfg=engine.config.policy_config,
        groups=engine.config.groups,
        plugin_configs=engine.config.plugin_configs,
    )
    if not engine.target.supports_video():
        intent.allow_video = False
    ranked = engine.scorer.rank(entries, intent, exclude_path=None)
    return {c.entry.path.resolve(): float(c.score) for c in ranked}


def format_item_meta(entry: CatalogEntry, score: Optional[float] = None) -> str:
    """Compact gray metadata: media type + final live score (plus weight only if non-default)."""
    mtype = "VID" if entry.media_type == "video" else ("GIF" if entry.media_type == "gif" else "IMG")
    parts = [mtype]
    if score is not None:
        parts.append(f"{score:.2f}")
    if abs(entry.weight - 1.0) > 1e-3:
        parts.append(f"×{entry.weight:.1f}")
    return "  ".join(parts)


def display_catalog_table(
    entries: Sequence[CatalogEntry],
    title: str = "BOREALIS CATALOG",
    current_path: Optional[Path] = None,
    scores: Optional[Dict[Path, float]] = None,
    limit: int = 25,
) -> None:
    """Display a single Prism table of catalog entries (writes directly via ui.table)."""
    rows: List[List[str]] = []
    cur_res = current_path.resolve() if current_path else None
    for e in entries[:limit]:
        marker = "★ " if cur_res and e.path.resolve() == cur_res else ""
        mtype = "VID" if e.media_type == "video" else ("GIF" if e.media_type == "gif" else "IMG")
        sc = scores.get(e.path.resolve()) if scores else None
        score_str = f"{sc:.2f}" if sc is not None else "—"
        rows.append(
            [
                f"{marker}{e.path.name}",
                mtype,
                score_str,
                _format_tags_compact(list(e.tags), max_items=4),
            ]
        )
    header_title = f"{title} ({len(entries)} items{f', showing {limit}' if len(entries) > limit else ''})"
    if hasattr(ui, "table"):
        ui.table(
            headers=["Wallpaper", "Type", "Score", "Tags"],
            rows=rows,
            alignments=["left", "center", "right", "left"],
            title=header_title,
        )
    else:
        for r in rows:
            print(f"{r[0]:<44} {r[1]:<4} {r[2]:>5}  {r[3]}")


def display_explain(data: Dict[str, Any]) -> None:
    """Render scoring formula, criterion groups table, and ranked top-N candidates with odds."""
    intent = data["intent"]
    axes = data.get("axes", {})
    sampling = data.get("sampling", {})
    bounds = intent.get("bounds", {})
    tags = intent.get("tags", {})

    axes_str = (
        f"L:{axes.get('brightness', 0.34):.2f}  "
        f"W:{axes.get('warmth', 0.25):.2f}  "
        f"C:{axes.get('chroma', 0.16):.2f}  "
        f"B:{axes.get('busyness', 0.14):.2f}  "
        f"K:{axes.get('contrast', 0.11):.2f}"
    )
    formula_str = str(data.get("formula_display") or data.get("formula") or "default")
    sharpness = data.get("visual_sharpness", 1.8)
    top_k = sampling.get("top_k", 8)
    temp = sampling.get("temperature", 0.12)

    target_k = f"  K={intent['contrast']}" if intent.get("contrast") is not None else ""
    lines = [
        f"{ui.bold('Mood:')}      {ui.magenta(str(intent['mood']))} via {ui.cyan(str(data['policy']))}  {ui.dim(str(intent['reason']))}",
        f"{ui.bold('Target:')}    L={intent['brightness']}  W={intent['warmth']:+}  C={intent['chroma']}  B={intent['busyness']}{target_k}",
        f"{ui.bold('Formula:')}   {ui.cyan(formula_str)}  {ui.dim(f'(γ={sharpness})')}",
        f"{ui.bold('OKLab:')}     {ui.dim(axes_str)}  |  {ui.bold('Softmax:')} top {top_k}, T={temp}",
    ]
    if bounds:
        bounds_str = ", ".join(f"{k}={v}" for k, v in bounds.items())
        lines.append(f"{ui.bold('Clamps:')}    {ui.yellow(bounds_str)}")
    if tags:
        tags_str = ", ".join(f"{k}:{v:+.1f}" for k, v in tags.items())
        lines.append(f"{ui.bold('Tags:')}      {ui.dim(tags_str)}")

    ui.panel(f"SCORING ENGINE ({data['total_candidates']} candidates)", lines)

    groups = data.get("groups", [])
    if groups:
        g_rows = []
        for g in groups:
            active_set = set(g.get("active_members", g.get("members", [])))
            members_str = ", ".join(
                m if m in active_set else f"{m}(off)" for m in g.get("members", [])
            )
            g_rows.append(
                [
                    str(g["name"]),
                    str(g["arbitration"]),
                    f"{float(g['weight']):.2f}",
                    members_str or "—",
                ]
            )
        if hasattr(ui, "table"):
            ui.table(
                headers=["Group", "Mode", "Weight", "Members"],
                rows=g_rows,
                alignments=["left", "center", "right", "left"],
                title="CRITERION GROUPS",
            )
        else:
            for r in g_rows:
                print(f"{r[0]:<14} {r[1]:<10} {r[2]:>5}  {r[3]}")

    top = data.get("top", [])
    if top:
        rows = []
        for item in top:
            bd = item["breakdown"]
            prob = float(item.get("probability", 0.0))
            odds_str = f"{prob * 100:.0f}%" if prob > 0.004 else "—"
            rows.append(
                [
                    str(item["rank"]),
                    odds_str,
                    f"{item['score']:.3f}",
                    f"{bd['visual']:.2f}",
                    f"{bd['tags']:+.2f}",
                    f"{bd['palette']:.2f}",
                    f"{bd.get('taste', 0.5):.2f}",
                    f"-{bd['recency_penalty']:.2f}",
                    item["name"],
                ]
            )
        if hasattr(ui, "table"):
            ui.table(
                headers=["#", "Odds", "Score", "Vis", "Tag", "Pal", "Tst", "Rec", "Wallpaper"],
                rows=rows,
                alignments=["right", "right", "right", "right", "right", "right", "right", "right", "left"],
                title="TOP SCORED CANDIDATES",
            )
        else:
            for r in rows:
                print(f"{r[0]:<3} {r[1]:>4} {r[2]}  {r[3]}  {r[4]}  {r[5]}  {r[6]}  {r[7]}  {r[8]}")


def _render_item_card(entry: CatalogEntry, is_current: bool, is_pinned: bool) -> None:
    badges: List[str] = []
    if is_current:
        badges.append(ui.bold_green("ACTIVE"))
    if is_pinned:
        badges.append(ui.yellow("PINNED"))
    badge_str = f"  [{' · '.join(badges)}]" if badges else ""

    dim_str = f"{entry.width}x{entry.height}" if entry.width and entry.height else "unknown"
    shown_str = f"  ·  shown {entry.show_count}×" if entry.show_count else ""
    pal_str = " ".join(entry.palette[:5]) if entry.palette else "—"

    lines = [
        f"{ui.bold('File:')}     {ui.bold_cyan(entry.path.name)}{badge_str}",
        f"{ui.bold('Media:')}    {entry.media_type} ({dim_str})  ·  weight ×{entry.weight:.2f}{shown_str}",
        f"{ui.bold('OKLab:')}    L={entry.brightness:.2f}  W={entry.warmth:+.2f}  C={entry.chroma:.2f}  B={entry.busyness:.2f}  K={entry.contrast:.2f}",
        f"{ui.bold('Palette:')}  {ui.dim(pal_str)}",
    ]

    grouped = _group_tags_by_axis(list(entry.tags))
    if not grouped:
        lines.append(f"{ui.bold('Tags:')}     {ui.dim('none')}")
    else:
        for ax, vals in sorted(grouped.items()):
            lines.append(f"  {ui.magenta(ax):<12} {', '.join(vals)}")

    ui.panel("WALLPAPER", lines)


def _inspect_and_edit_item(engine: BorealisEngine, path: Path) -> None:
    """Interactive loop to inspect, apply, pin, and edit multi-axis tags on one wallpaper."""
    while True:
        entry = engine.catalog.get_entry(path)
        if entry is None:
            ui.warn(f"Wallpaper no longer in catalog: {path.name}")
            return

        is_current = engine.current_path is not None and engine.current_path.resolve() == entry.path.resolve()
        is_pinned = engine.pinned_path is not None and engine.pinned_path.resolve() == entry.path.resolve()
        print()
        _render_item_card(entry, is_current=is_current, is_pinned=is_pinned)

        grouped = _group_tags_by_axis(list(entry.tags))
        actions: List[Tuple[str, str, str]] = [
            ("apply", "Apply", "Set as active wallpaper"),
            ("pin", "Pin", "Apply and lock"),
            ("add_tags", "Add Tags", "e.g. mood:cozy weather:rain"),
        ]
        if entry.tags:
            actions.append(("remove_tags", "Remove Tags", f"{len(entry.tags)} tags"))
            actions.append(("clear_axis", "Clear Axis", ", ".join(sorted(grouped))))
            actions.append(("clear_all", "Clear All Tags", "Wipe all tags"))
        actions.append(("weight", "Weight", f"×{entry.weight:.2f}"))
        actions.append(("back", "Back", ""))

        choice = _safe_select(entry.path.name, actions)
        if not choice or choice == "back":
            return

        if choice == "apply":
            chosen = engine.set_wallpaper(str(entry.path), pin=False)
            if chosen:
                ui.success(f"Applied {ui.bold(chosen.name)}")
            else:
                ui.error(f"Failed to apply {entry.path.name}")
        elif choice == "pin":
            chosen = engine.set_wallpaper(str(entry.path), pin=True)
            if chosen:
                ui.success(f"Pinned {ui.bold(chosen.name)}")
            else:
                ui.error(f"Failed to pin {entry.path.name}")
        elif choice == "add_tags":
            raw = _safe_prompt("Tags (space-separated, e.g. mood:cozy weather:rain)")
            if raw and raw.strip():
                tokens = [
                    tok.lstrip("+").strip()
                    for tok in raw.replace(",", " ").split()
                    if tok.lstrip("+").strip()
                ]
                if tokens:
                    engine.catalog.update_tags(entry.path, add=tokens)
                    ui.success(f"Added: {', '.join(tokens)}")
        elif choice == "remove_tags":
            tag_opts = [(t, t) for t in sorted(entry.tags)]
            to_rm = _safe_multiselect("Remove Tags", tag_opts, preselected=set())
            if to_rm:
                engine.catalog.update_tags(entry.path, remove=to_rm)
                ui.success(f"Removed: {', '.join(to_rm)}")
        elif choice == "clear_axis":
            ax_opts = [(ax, ax, ", ".join(vals)) for ax, vals in sorted(grouped.items())]
            ax = _safe_select("Clear Axis", ax_opts)
            if ax:
                engine.catalog.update_tags(entry.path, clear_axes=[ax])
                ui.success(f"Cleared axis [{ax}]")
        elif choice == "clear_all":
            if _safe_confirm(f"Remove all {len(entry.tags)} tags from {entry.path.name}?", default=False):
                engine.catalog.update_tags(entry.path, clear_all=True)
                ui.success("Cleared all tags.")
        elif choice == "weight":
            raw_w = _safe_prompt("Weight", default=f"{entry.weight:.2f}")
            if raw_w and raw_w.strip():
                try:
                    w = max(0.05, float(raw_w.strip()))
                    engine.catalog.update_tags(entry.path, weight=w)
                    ui.success(f"Weight set to ×{w:.2f}")
                except ValueError:
                    ui.error(f"Invalid number: {raw_w}")


def _browse_catalog(
    engine: BorealisEngine,
    filter_tag: Optional[str] = None,
) -> None:
    """Interactive DB catalog browser: single live fuzzy searchbox + item editor."""
    while True:
        if filter_tag:
            entries = engine.catalog.search(filter_tag, limit=500)
            title = f"Catalog ({filter_tag})"
        else:
            entries = engine.catalog.list_entries()
            title = "Catalog"

        if not entries:
            ui.warn(
                f"No wallpapers found{f' matching {filter_tag!r}' if filter_tag else ''}."
            )
            return

        scores = score_catalog_entries(engine, entries, offline=True)
        cur_res = engine.current_path.resolve() if engine.current_path else None
        entries = sorted(
            entries,
            key=lambda e: (
                0 if (cur_res and e.path.resolve() == cur_res) else 1,
                -scores.get(e.path.resolve(), -1.0),
                e.path.name.lower(),
            ),
        )

        options: List[Tuple[str, str, str]] = []
        for e in entries:
            is_cur = cur_res is not None and e.path.resolve() == cur_res
            prefix = "★ " if is_cur else ""
            desc = format_item_meta(e, scores.get(e.path.resolve()))
            options.append((str(e.path), f"{prefix}{e.path.name}", desc))

        picked = _safe_searchbox(
            title=title,
            options=options,
            prompt="❯ ",
            placeholder="Filter wallpapers...",
            limit=14,
        )
        if not picked:
            return
        _inspect_and_edit_item(engine, Path(picked))


def _browse_tags(engine: BorealisEngine) -> None:
    """Display tag categories table once and drill into any tag."""
    while True:
        axes_map = engine.catalog.get_axes_summary()
        if not axes_map:
            ui.info("No tags yet. Open Catalog to tag wallpapers.")
            return

        rows: List[List[str]] = []
        search_opts: List[Tuple[str, str, str]] = []
        for ax, vals in axes_map.items():
            total_uses = sum(vals.values())
            preview = ", ".join(f"{v}({c})" for v, c in list(vals.items())[:6])
            rows.append([ax, str(len(vals)), str(total_uses), preview])
            for val, count in vals.items():
                full_tag = val if ax == "unscoped" else f"{ax}:{val}"
                search_opts.append((full_tag, full_tag, f"{count} items"))

        print()
        if hasattr(ui, "table"):
            ui.table(
                headers=["Axis", "Unique", "Uses", "Values"],
                rows=rows,
                alignments=["left", "right", "right", "left"],
                title="TAG CATEGORIES (AXES)",
            )
        else:
            ui.panel(
                "TAG CATEGORIES (AXES)",
                [f"{r[0]:<14} {r[2]:>3} uses — {r[3]}" for r in rows],
            )

        picked_tag = _safe_searchbox(
            title="Tags",
            options=search_opts,
            prompt="❯ ",
            placeholder="Filter tags...",
            limit=12,
        )
        if not picked_tag:
            return
        _browse_catalog(engine, filter_tag=picked_tag)


def _toggle_plugins(engine: BorealisEngine, persist_setting: PersistFn) -> None:
    plist = engine.bus.list_plugins()
    options = [
        (p["name"], p["name"], f"{p['ttl']}s · {p['description']}")
        for p in plist
    ]
    preselected = {p["name"] for p in plist if p["enabled"]}
    selected = _safe_multiselect("Plugins", options, preselected=preselected)
    if selected is None:
        return
    sel_set = set(selected)
    where = ""
    for p_obj in engine.bus.plugins:
        want = p_obj.name in sel_set
        if want != p_obj.enabled:
            p_obj.enabled = want
            where, _ = persist_setting(engine, f"plugins.{p_obj.name}", "enabled", want)
    if where:
        ui.success(f"Updated plugins ({where}).")
    else:
        ui.info("No plugin changes.")


def _choose_policy(engine: BorealisEngine, persist_setting: PersistFn) -> None:
    idx = next(
        (i for i, (k, _, _) in enumerate(POLICY_OPTIONS) if k == engine.config.policy_mode),
        0,
    )
    mode = _safe_select("Policy", POLICY_OPTIONS, default_index=idx)
    if not mode:
        return
    engine.config.policy_mode = mode
    where, loc = persist_setting(engine, "general", "policy", mode)
    persist_setting(engine, "policy", "mode", mode)
    ui.success(f"Policy set to '{ui.cyan(mode)}' ({where}: {loc})")


def _choose_target(engine: BorealisEngine, persist_setting: PersistFn) -> None:
    idx = next(
        (i for i, (k, _, _) in enumerate(TARGET_OPTIONS) if k == engine.config.target_name),
        0,
    )
    tname = _safe_select("Target", TARGET_OPTIONS, default_index=idx)
    if not tname:
        return
    engine.config.target_name = tname
    engine.target = TargetDispatcher(
        name=tname,
        options=engine.config.target_config,
        state_dir=engine.config.state_dir,
    )
    where, loc = persist_setting(engine, "general", "target", tname)
    ui.success(f"Target set to '{ui.cyan(tname)}' ({where}: {loc})")


def _backup_or_restore_tags(engine: BorealisEngine) -> None:
    action = _safe_select(
        "Backup",
        [
            ("export", "Export", "Save hash-keyed tags to JSON"),
            ("import", "Import", "Restore tags from JSON"),
            ("back", "Back", ""),
        ],
    )
    if not action or action == "back":
        return
    default_file = str(Path.home() / "borealis-tags.json")
    raw_path = _safe_prompt("JSON path", default=default_file)
    if not raw_path or not raw_path.strip():
        return
    file_path = Path(raw_path.strip()).expanduser()
    if action == "export":
        payload = engine.catalog.export_annotations()
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        ui.success(f"Exported {len(payload['items'])} records to {ui.cyan(str(file_path))}")
    elif action == "import":
        if not file_path.is_file():
            ui.error(f"File not found: {file_path}")
            return
        payload = json.loads(file_path.read_text(encoding="utf-8"))
        count = engine.catalog.import_annotations(payload)
        ui.success(f"Imported {count} records from {ui.cyan(str(file_path))}")


def _quick_mood_line(engine: BorealisEngine) -> str:
    """Fast cached mood + formula summary for the welcome box."""
    ctx = engine.bus.collect(force=False, offline=True)
    intent = build_target_intent(
        context=ctx,
        mode=engine.config.policy_mode.lower(),
        rules=engine.config.rules,
        policy_cfg=engine.config.policy_config,
        groups=engine.config.groups,
        plugin_configs=engine.config.plugin_configs,
    )
    return f"{ui.magenta(intent.mood)} via {ui.cyan(intent.policy)}  {ui.dim(intent.reason)}"


def run_interactive_hub(
    engine: BorealisEngine,
    config: Config,
    persist_setting: PersistFn,
    offline: bool = False,
) -> int:
    """Interactive Prism Control Center launched by bare `borealis`."""
    while True:
        cur_name = engine.current_path.name if engine.current_path else "none"
        resolved_target = engine.target.resolve_target()
        target_desc = (
            f"{resolved_target} ({engine.config.target_name})"
            if engine.config.target_name != resolved_target
            else resolved_target
        )
        plist = engine.bus.list_plugins()
        enabled_n = sum(1 for p in plist if p["enabled"])
        axes_map = engine.catalog.get_axes_summary()
        tag_count = sum(len(v) for v in axes_map.values())
        tags_desc = f"{len(axes_map)} axes · {tag_count} tags" if axes_map else "no tags yet"

        state_bits: List[str] = []
        if engine.paused:
            state_bits.append(ui.yellow("PAUSED"))
        if engine.pinned_path:
            state_bits.append(ui.yellow("PINNED"))
        state_str = " · ".join(state_bits) if state_bits else ui.green("ACTIVE")

        print()
        ui.panel(
            "BOREALIS CONTROL CENTER",
            [
                f"{ui.bold('Active:')}   {ui.bold_cyan(cur_name)}  [{state_str}]",
                f"{ui.bold('Mood:')}     {_quick_mood_line(engine)}",
                f"{ui.bold('Target:')}   {ui.cyan(target_desc)}  ·  {engine.indexed_count} assets",
            ],
            border_color="1;36",
        )

        actions: List[Tuple[str, str, str]] = [
            ("catalog", "Catalog", f"{engine.indexed_count} wallpapers"),
            ("tags", "Tags", tags_desc),
            ("next", "Next", "Switch now"),
            ("prev", "Previous", "Last shown"),
            ("apply", "Apply", "Guarded step"),
            ("explain", "Explain", "Formula, groups & odds"),
            ("plugins", "Plugins", f"{enabled_n}/{len(plist)} enabled"),
            ("policy", "Policy", engine.config.policy_mode),
            ("target", "Target", target_desc),
            ("pause_toggle", "Rotation", "paused" if engine.paused else "active"),
            ("pin_toggle", "Pin", "pinned" if engine.pinned_path else "unpinned"),
            ("status", "Telemetry", "Live signals"),
            ("backup", "Backup", "Export / import tags"),
            ("index", "Index", "Rescan catalog"),
            ("exit", "Exit", ""),
        ]

        choice = _safe_select("Borealis", actions)
        if not choice or choice == "exit":
            return 0

        if choice == "catalog":
            _browse_catalog(engine)
        elif choice == "tags":
            _browse_tags(engine)
        elif choice == "next":
            res = engine.apply(force=True, offline=offline)
            if res.get("applied") and res.get("wallpaper"):
                ui.success(
                    f"Switched to {ui.bold(Path(res['wallpaper']).name)}  ({ui.cyan(str(res.get('mood')))}, score {res.get('score')})"
                )
            else:
                ui.error(f"Failed to switch: {res.get('reason') or res}")
        elif choice == "prev":
            prev_p = engine.step_previous()
            if prev_p:
                ui.success(f"Reverted to {ui.bold(prev_p.name)}")
            else:
                ui.warn("No previous wallpaper in history.")
        elif choice == "apply":
            res = engine.apply(force=False, offline=offline)
            if res.get("status") == "skipped":
                ui.info(f"Skipped: {res.get('reason')}")
            elif res.get("applied") and res.get("wallpaper"):
                ui.success(
                    f"Applied {ui.bold(Path(res['wallpaper']).name)}  ({ui.cyan(str(res.get('mood')))}, score {res.get('score')})"
                )
            else:
                ui.warn(str(res.get("reason") or res))
        elif choice == "explain":
            print()
            display_explain(engine.explain(limit=10, offline=offline))
        elif choice == "plugins":
            _toggle_plugins(engine, persist_setting)
        elif choice == "policy":
            _choose_policy(engine, persist_setting)
        elif choice == "target":
            _choose_target(engine, persist_setting)
        elif choice == "pause_toggle":
            if engine.paused:
                engine.resume()
                ui.success("Rotation resumed.")
            else:
                engine.pause()
                ui.warn("Rotation paused.")
        elif choice == "pin_toggle":
            if engine.pinned_path:
                engine.unpin()
                ui.success("Wallpaper unpinned.")
            elif engine.current_path:
                res = engine.pin(str(engine.current_path))
                if res.get("status") == "ok":
                    ui.success(f"Pinned {ui.bold(engine.current_path.name)}")
                else:
                    ui.error(str(res.get("error", "Pin failed")))
            else:
                ui.warn("No active wallpaper to pin.")
        elif choice == "status":
            print()
            engine.print_status_dashboard(offline=offline)
        elif choice == "backup":
            _backup_or_restore_tags(engine)
        elif choice == "index":
            force = _safe_confirm("Force full visual re-analysis?", default=False)
            stats = engine.sync_catalog(force_reanalyze=force)
            ui.success(
                f"Indexed {stats['total']} assets (+{stats['added']} / ~{stats['updated']} / -{stats['removed']})."
            )
