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


def _describe_brightness(val: float) -> str:
    if val <= 0.22:
        return "very dark"
    if val <= 0.38:
        return "dark"
    if val <= 0.58:
        return "balanced"
    if val <= 0.76:
        return "bright"
    return "very bright"


def _describe_warmth(val: float) -> str:
    if val <= -0.40:
        return "cool blue"
    if val <= -0.12:
        return "slightly cool"
    if val < 0.12:
        return "neutral"
    if val < 0.40:
        return "slightly warm"
    return "warm amber"


def _describe_chroma(val: float) -> str:
    if val <= 0.22:
        return "subtle"
    if val <= 0.42:
        return "muted & earthy"
    if val <= 0.65:
        return "balanced color"
    return "vivid"


def _describe_busyness(val: float) -> str:
    if val <= 0.26:
        return "minimalist"
    if val <= 0.44:
        return "calm"
    if val <= 0.62:
        return "moderate detail"
    return "rich & busy"


def _describe_contrast(val: float) -> str:
    if val <= 0.28:
        return "soft & flat"
    if val <= 0.46:
        return "gentle contrast"
    if val <= 0.62:
        return "dramatic light/shadow"
    return "high chiaroscuro"


def _wrap_tokens(tokens: Sequence[str], max_len: int = 56) -> List[str]:
    """Wrap comma-separated tokens into lines that fit cleanly inside a Prism panel."""
    lines: List[str] = []
    cur = ""
    for tok in tokens:
        sep = ", " if cur else ""
        if cur and len(cur) + len(sep) + len(tok) > max_len:
            lines.append(cur)
            cur = tok
        else:
            cur = f"{cur}{sep}{tok}"
    if cur:
        lines.append(cur)
    return lines


def display_explain(data: Dict[str, Any]) -> None:
    """Render spacious, plain-English target profile, active signal votes, groups, and top candidates."""
    intent = data["intent"]
    axes = data.get("axes", {})
    sampling = data.get("sampling", {})
    bounds = intent.get("bounds", {})
    tags = intent.get("tags", {})
    active_factors = data.get("active_factors", {})
    palette = intent.get("palette", [])

    formula_str = str(data.get("formula_display") or data.get("formula") or "default")
    sharpness = data.get("visual_sharpness", 1.8)
    top_k = sampling.get("top_k", 8)
    temp = sampling.get("temperature", 0.12)

    b_val = float(intent["brightness"])
    w_val = float(intent["warmth"])
    c_val = float(intent["chroma"])
    d_val = float(intent["busyness"])
    k_val = intent.get("contrast")

    b_lim = ""
    if "max_brightness" in bounds:
        b_lim = f" · ≤ {bounds['max_brightness']}"
    elif "min_brightness" in bounds:
        b_lim = f" · ≥ {bounds['min_brightness']}"
    d_lim = f" · ≤ {bounds['max_busyness']}" if "max_busyness" in bounds else ""
    c_lim = f" · ≤ {bounds['max_chroma']}" if "max_chroma" in bounds else ""

    b_pct = round(axes.get("brightness", 0.34) * 100)
    w_pct = round(axes.get("warmth", 0.25) * 100)
    c_pct = round(axes.get("chroma", 0.16) * 100)
    d_pct = round(axes.get("busyness", 0.14) * 100)
    k_pct = round(axes.get("contrast", 0.11) * 100)
    policy_label = f"(policy: {data['policy']})"

    lines = [
        f"{ui.bold('Mood:')}        {ui.magenta(str(intent['mood']))}  {ui.dim(policy_label)}",
        f"{ui.bold('Why:')}         {ui.dim(str(intent['reason']))}",
        "",
        f"{ui.bold('Brightness:')}  {b_val:>5.2f}  {_describe_brightness(b_val):<21} {ui.dim(f'({b_pct}%{b_lim})')}",
        f"{ui.bold('Warmth:')}      {w_val:>+5.2f}  {_describe_warmth(w_val):<21} {ui.dim(f'({w_pct}%)')}",
        f"{ui.bold('Color:')}       {c_val:>5.2f}  {_describe_chroma(c_val):<21} {ui.dim(f'({c_pct}%{c_lim})')}",
        f"{ui.bold('Detail:')}      {d_val:>5.2f}  {_describe_busyness(d_val):<21} {ui.dim(f'({d_pct}%{d_lim})')}",
    ]
    if k_val is not None:
        kv = float(k_val)
        lines.append(
            f"{ui.bold('Contrast:')}    {kv:>5.2f}  {_describe_contrast(kv):<21} {ui.dim(f'({k_pct}%)')}"
        )

    lines.append("")
    lines.append(f"{ui.bold('Score Mix:')}   {ui.cyan(formula_str)}")
    lines.append(
        f"{ui.bold('Selection:')}   Weighted pick from top {top_k}  {ui.dim(f'(variety {temp}, sharpness {sharpness})')}"
    )

    inactive_labels = {
        "tags": "Tags (no tagged wallpapers or intent tags)",
        "palette": "Palette (no playing music or static theme)",
        "taste": "Taste (need more history)",
    }
    inactive = [
        inactive_labels[k]
        for k in ("tags", "palette", "taste")
        if k in active_factors and not active_factors[k]
    ]
    if inactive:
        lines.append(f"{ui.bold('Inactive:')}    {ui.dim(', '.join(inactive))}")

    if palette:
        lines.append(f"{ui.bold('Palette:')}     {ui.dim('  '.join(palette[:5]))}")

    if tags:
        boosts = [f"{k} ({v:+.1f})" for k, v in sorted(tags.items(), key=lambda kv: -kv[1]) if v > 0]
        vetoes = [f"{k} ({v:+.1f})" for k, v in sorted(tags.items(), key=lambda kv: kv[1]) if v < 0]
        if boosts:
            for i, chunk in enumerate(_wrap_tokens(boosts)):
                lbl = ui.bold("Boost Tags: ") if i == 0 else "            "
                lines.append(f"{lbl} {ui.green(chunk)}")
        if vetoes:
            for i, chunk in enumerate(_wrap_tokens(vetoes)):
                lbl = ui.bold("Veto Tags:  ") if i == 0 else "            "
                lines.append(f"{lbl} {ui.dim(chunk)}")

    ui.panel(f"TARGET PROFILE ({data['total_candidates']} candidates)", lines)

    signal_log = intent.get("signal_log", [])
    if signal_log:
        group_short = {
            "environment": "env",
            "appearance": "theme",
            "context": "ctx",
            "wellbeing": "health",
            "policy": "policy",
            "taste": "taste",
        }
        s_rows = []
        for s in signal_log:
            src = str(s.get("source", ""))
            grp = str(s.get("group", ""))
            gtag = group_short.get(grp, grp)
            sig_label = src if src.startswith(f"{grp}:") or src == grp else f"{src} ({gtag})"
            why = str(s.get("reason", ""))
            if len(why) > 40:
                why = why[:37] + "..."
            eff = str(s.get("effects", "—"))
            s_rows.append([sig_label, why, eff])
        if hasattr(ui, "table"):
            ui.table(
                headers=["Signal", "Why It Fired", "Contribution"],
                rows=s_rows,
                alignments=["left", "left", "left"],
                title="ACTIVE SIGNALS (WHAT VOTED RIGHT NOW)",
            )
        else:
            for r in s_rows:
                print(f"{r[0]:<26} {r[1]:<40} {r[2]}")

    groups = data.get("groups", [])
    if groups:
        g_rows = []
        for g in groups:
            active_set = set(g.get("active_members", g.get("members", [])))
            voted = g.get("voted_members", [])
            members_str = ", ".join(
                m if m in active_set else f"{m}(off)" for m in g.get("members", [])
            )
            g_rows.append(
                [
                    str(g["name"]),
                    str(g["arbitration"]),
                    f"{float(g['weight']):.2f}",
                    ", ".join(voted) if voted else "—",
                    members_str or "—",
                ]
            )
        if hasattr(ui, "table"):
            ui.table(
                headers=["Group", "Mode", "Weight", "Voted Now", "Plugins"],
                rows=g_rows,
                alignments=["left", "center", "right", "left", "left"],
                title="SIGNAL GROUPS",
            )
        else:
            for r in g_rows:
                print(f"{r[0]:<14} {r[1]:<10} {r[2]:>5}  {r[3]:<18}  {r[4]}")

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
                headers=["#", "Chance", "Score", "Visual", "Tags", "Palette", "Taste", "Recent", "Wallpaper"],
                rows=rows,
                alignments=["right", "right", "right", "right", "right", "right", "right", "right", "left"],
                title="TOP SCORED CANDIDATES",
            )
        else:
            for r in rows:
                print(f"{r[0]:<3} {r[1]:>6} {r[2]}  {r[3]}  {r[4]}  {r[5]}  {r[6]}  {r[7]}  {r[8]}")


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
        f"{ui.bold('File:')}       {ui.bold_cyan(entry.path.name)}{badge_str}",
        f"{ui.bold('Artist:')}     {entry.artist or ui.dim('unspecified')}",
        f"{ui.bold('Media:')}      {entry.media_type} ({dim_str})  ·  weight ×{entry.weight:.2f}{shown_str}",
        f"{ui.bold('Brightness:')} {entry.brightness:.2f} ({_describe_brightness(entry.brightness)})   {ui.bold('Warmth:')} {entry.warmth:+.2f} ({_describe_warmth(entry.warmth)})",
        f"{ui.bold('Color:')}      {entry.chroma:.2f} ({_describe_chroma(entry.chroma)})   {ui.bold('Detail:')} {entry.busyness:.2f} ({_describe_busyness(entry.busyness)})",
        f"{ui.bold('Contrast:')}   {entry.contrast:.2f} ({_describe_contrast(entry.contrast)})",
        f"{ui.bold('Palette:')}    {ui.dim(pal_str)}",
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
        (
            p["name"],
            p["name"],
            f"{p.get('source', 'local')} · {p['ttl']}s · {p['description']}",
        )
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


def _hub_summary_lines(engine: BorealisEngine) -> List[str]:
    """Rich plain-English mood, target look, active weights, and voted plugins for the hub."""
    ctx = engine.bus.collect(force=False, offline=True)
    intent = build_target_intent(
        context=ctx,
        mode=engine.config.policy_mode.lower(),
        rules=engine.config.rules,
        policy_cfg=engine.config.policy_config,
        groups=engine.config.groups,
        plugin_configs=engine.config.plugin_configs,
    )
    entries = engine.catalog.list_entries()
    eff, _ = engine.scorer.resolve_active_weights(entries, intent)
    look_words = [
        _describe_brightness(intent.brightness),
        _describe_warmth(intent.warmth),
        _describe_chroma(intent.chroma),
        _describe_busyness(intent.busyness),
    ]
    if intent.contrast is not None:
        look_words.append(_describe_contrast(intent.contrast))

    voted = ", ".join(intent.active_plugins) if intent.active_plugins else "none"
    return [
        f"{ui.bold('Mood:')}      {ui.magenta(intent.mood)} ({ui.cyan(intent.policy)}) — {ui.dim(intent.reason)}",
        f"{ui.bold('Looking:')}   {' · '.join(look_words)}",
        f"{ui.bold('Weights:')}   {ui.cyan(engine.scorer.formula_display(eff))}",
        f"{ui.bold('Voted:')}     {ui.dim(voted)}",
    ]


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
        tags_desc = f"{len(axes_map)} categories · {tag_count} tags" if axes_map else "no tags yet"

        state_bits: List[str] = []
        if engine.paused:
            state_bits.append(ui.yellow("PAUSED"))
        if engine.pinned_path:
            state_bits.append(ui.yellow("PINNED"))
        state_str = " · ".join(state_bits) if state_bits else ui.green("ACTIVE")

        summary = [
            f"{ui.bold('Wallpaper:')} {ui.bold_cyan(cur_name)}  [{state_str}]",
            *_hub_summary_lines(engine),
            f"{ui.bold('Output:')}    {ui.cyan(target_desc)}  ·  {engine.indexed_count} indexed assets",
        ]

        print()
        ui.panel(
            "BOREALIS CONTROL CENTER",
            summary,
            border_color="1;36",
        )

        actions: List[Tuple[str, str, str]] = [
            ("explain", "Explain Decision", "See why each wallpaper scored what it did"),
            ("status", "Live Telemetry", "Inspect raw weather, sun, theme, desktop & taste data"),
            ("catalog", "Browse Catalog", f"Search & edit tags across {engine.indexed_count} wallpapers"),
            ("tags", "Browse Tags", tags_desc),
            ("next", "Next Wallpaper", "Immediately pick and apply a fresh wallpaper"),
            ("prev", "Previous Wallpaper", "Revert to the last shown wallpaper"),
            ("apply", "Run Rotation Step", "Guarded apply (respects pause, pin, cooldown, fullscreen)"),
            ("plugins", "Configure Plugins", f"{enabled_n}/{len(plist)} enabled — toggle sensors on/off"),
            ("policy", "Selection Policy", f"Current: {engine.config.policy_mode} (adaptive / mirror / contrary / palette)"),
            ("target", "Output Target", f"Current: {target_desc}"),
            ("pause_toggle", "Rotation Toggle", "Currently paused" if engine.paused else "Currently active"),
            ("pin_toggle", "Pin Current", "Currently pinned" if engine.pinned_path else "Not pinned"),
            ("backup", "Backup Tags", "Export or import portable tags JSON"),
            ("index", "Re-index Library", "Scan wallpaper folders & recompute visual metrics"),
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
