# CLI and Operations

## Commands

| Command | Description |
|---|---|
| `borealis` | Interactive control center (live summary, explain view, catalog, tags, plugins, policy) |
| `borealis explain [-n TOP]` | Plain-English breakdown of the target look, active signals, groups, and top candidates |
| `borealis status` | Live dashboard of current sun, weather, theme, desktop, music, and taste signals |
| `borealis list [-n N]` | Table of indexed wallpapers with scores and tags (`ls`, `catalog` aliases) |
| `borealis apply [--force]` | Smart rotation step for timers (respects pause, pin, fullscreen, and cooldown) |
| `borealis pick [--path]` | Pick the best wallpaper without applying it (`--path` prints only the file path) |
| `borealis next [-q QUERY]` | Immediately switch to the next top wallpaper (ignores cooldown and pause) |
| `borealis prev` | Go back to the previous wallpaper in your history |
| `borealis set [item] [--pin]` | Apply a specific file path, tag, mood, or search query |
| `borealis pause` / `resume` | Pause or resume automatic wallpaper changes |
| `borealis pin [item]` / `unpin` | Lock the current or chosen wallpaper until you unpin it |
| `borealis plugins [subcmd]` | `list` (what each plugin reads and controls) \| `toggle` \| `enable <p>` \| `disable <p>` \| `interval <p> <sec>` |
| `borealis policy [mode]` | View or pick a policy (`adaptive`, `mirror`, `contrary`, `palette`) |
| `borealis target [name]` | View or pick a renderer (`auto`, `caelestia`, `awww`, `swww`, `hyprpaper`, `command`, `none`) |
| `borealis tag [item] [+t\|-t]` | Add or remove tags (`--current`, `--prev`, `--clear-axis`, `--clear`, `--weight`) |
| `borealis tags [--axes]` | List all tags grouped by category |
| `borealis export / import F` | Back up or restore your tags as JSON (survives file moves and renames) |
| `borealis search <query>` | Search across filenames, artists, and tags |
| `borealis index [--force]` | Refresh the wallpaper catalog (`wallpapers.toml` edits sync automatically without `--force`) |
| `borealis mcp` | Start the Model Context Protocol (MCP) server for AI assistants |

## Global Options

- `-c, --config PATH`: Use a specific `borealis.toml` file
- `-d, --dir DIR`: Add a wallpaper directory to index (can be passed multiple times)
- `-t, --target NAME`: Override the output renderer for this run
- `-p, --policy MODE`: Override the policy mode for this run
- `--offline`: Skip network requests and use cached/local signals only
- `--json` / `--toon` / `-A, --agent`: Machine-readable output for scripts or agents
- `-v, --verbose`: Show debug logs

## Inspecting Decisions

Run `borealis explain` whenever you want to know why Borealis chose a wallpaper. It shows the target **Brightness**, **Warmth**, **Color**, **Detail**, and **Contrast**, the active **Score Mix**, every signal that voted, and the exact breakdown for the top candidates:

```bash
borealis explain -n 10
borealis explain --policy contrary --json
```

## Tagging and Metadata

Borealis keeps your folder organization separate from tags. You can tag wallpapers in three ways:
1. **Built-in tagging (`borealis tag`)**: Stored by file content hash (`axis:value`, such as `mood:cozy`, `weather:rain`, `time:night`) so tags stay attached even if you move or rename files. Back them up anytime with `borealis export` and `borealis import`.
2. **Per-file JSON sidecar** (`<file>.json` or `<stem>.borealis.json`): `{"tags": [...], "artist": "...", "source": "...", "weight": 1.2}`.
3. **Folder manifest** (`wallpapers.toml` or `manifest.toml`): Define tags and artists for an entire folder in one file. Borealis automatically detects edits and updates the catalog on the next run.

## Scheduling

### Systemd User Timer (Arch / NixOS / Fedora)

`~/.config/systemd/user/borealis.service`:
```ini
[Unit]
Description=Borealis Wallpaper Apply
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
