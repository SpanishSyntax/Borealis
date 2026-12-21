# CLI & Operations

## CLI Commands

| Command | Description |
|---|---|
| `borealis` | Interactive Prism Control Center (live plain-English summary, explain, catalog, tags, plugins, policy) |
| `borealis explain [-n TOP]` | Plain-English `TARGET PROFILE`, `ACTIVE SIGNALS`, `SIGNAL GROUPS`, and `TOP SCORED CANDIDATES` |
| `borealis status` | Live telemetry & decision dashboard (sun zenith/azimuth, visibility/dew point, rain/snowfall, wind, theme, desktop, taste) |
| `borealis list [-n N]` | Tabular view of indexed wallpapers (`ls`, `catalog` aliases) |
| `borealis apply [--force]` | Smart rotation step for timers/cron (respects `pause`, `pin`, fullscreen, `cooldown`) |
| `borealis pick [--path]` | Evaluate & pick without applying (`--path` prints bare path for scripts) |
| `borealis next [-q QUERY]` | Immediately switch to the next scored wallpaper (bypasses cooldown/pause) |
| `borealis prev` | Revert to the previous wallpaper in SQLite history |
| `borealis set [item] [--pin]` | Apply a specific file path, tag, mood, or FTS5 search query |
| `borealis pause` / `resume` | Pause or resume automatic `apply` (persisted in SQLite) |
| `borealis pin [item]` / `unpin` | Lock current or specified wallpaper until unpinned |
| `borealis plugins [subcmd]` | `list` (shows what each plugin reads & controls) \| `toggle` \| `enable <p>` \| `disable <p>` \| `interval <p> <sec>` |
| `borealis policy [mode]` | Inspect or pick policy (`adaptive`, `mirror`, `contrary`, `palette`) |
| `borealis target [name]` | Inspect or pick target (`auto`, `caelestia`, `awww`, `swww`, `hyprpaper`, `command`, `none`) |
| `borealis tag [item] [+t\|-t]` | Add/remove multi-axis tags (`--current`, `--prev`, `--clear-axis`, `--clear`, `--weight`) |
| `borealis tags [--axes]` | List indexed tags grouped by category/axis |
| `borealis export / import F` | Backup or restore hash-keyed tags JSON (survives file moves & OS rebuilds) |
| `borealis search <query>` | Full-text search across catalog with OKLab brightness, warmth, and palette |
| `borealis index [--force]` | Sync SQLite visual & 5-frame video/GIF catalog (`wallpapers.toml` edits auto-sync without `--force`) |
| `borealis mcp` | Run Model Context Protocol (MCP) stdio server |

## Options Reference

- `-c, --config PATH`: Explicit `borealis.toml` path
- `-d, --dir DIR`: Wallpaper directory to index (repeatable)
- `-t, --target NAME`: Override output target
- `-p, --policy MODE`: Override policy mode
- `--offline`: Skip network plugins (use cached/local signals)
- `--json` / `--toon` / `-A, --agent`: Structured machine/agent output
- `-v, --verbose`: Debug logging

## Explain & Diagnostics

Use `borealis explain` to see the plain-English target look (`Brightness`, `Warmth`, `Color`, `Detail`, `Contrast`), live active factor weights (`Visual`, `Tags`, `Palette`, `Taste`), every signal that voted right now, and per-candidate score breakdowns:

```bash
borealis explain -n 10
borealis explain --policy contrary --json
```

## Metadata & Multi-Axis Tags

Borealis keeps folders and filenames completely separate from semantic tags:
1. **Multi-dimensional DB annotations (`borealis tag`)**: Keyed by content hash (`axis:value`, e.g. `mood:cozy`, `weather:rain`, `time:night`, `vibe:macabre`) so tags and weights survive moving or renaming files across any nested folder layout. Export/restore anytime with `borealis export` / `borealis import`.
2. **Per-file JSON sidecar** (`<file>.json` or `<stem>.borealis.json`): `{"tags": [...], "artist": "...", "source": "...", "weight": 1.2}` for external fetchers or curators.
3. **Directory manifest** (`wallpapers.toml` or `manifest.toml`): Bulk metadata per directory — Borealis tracks manifest mtime and automatically refreshes tags & artists on the next run.

## Scheduling Recipes

### Systemd User Timer (Arch / NixOS / Fedora)

`~/.config/systemd/user/borealis.service`:
```ini
[Unit]
Description=Borealis Atmospheric Wallpaper Apply
After=graphical-session.target caelestia.service
ConditionEnvironment=!XDG_CURRENT_DESKTOP=GNOME

[Service]
Type=oneshot
EnvironmentFile=-%t/uwsm/env_session.conf
ExecStart=/usr/bin/env borealis apply
```

`~/.config/systemd/user/borealis.timer`:
```ini
[Unit]
Description=Borealis Periodic Wallpaper Timer
PartOf=graphical-session.target

[Timer]
OnStartupSec=15s
OnUnitActiveSec=10m
Unit=borealis.service

[Install]
WantedBy=graphical-session.target
```

### Hyprland Keybinds

```ini
bind = SUPER, W, exec, borealis next
bind = SUPER SHIFT, W, exec, borealis prev
bind = SUPER ALT, W, exec, borealis pin
```
