# Borealis

**Pluggable, zero-daemon atmospheric & context-aware wallpaper decision engine.**

Borealis analyzes your local wallpaper library (images, animated GIFs, and videos) in perceptual **OKLab** color space, merges live environmental and desktop signals via pluggable telemetry modules, scores candidates against your chosen policy (`adaptive`, `mirror`, `contrary`, or `palette`), and dispatches the result to your wallpaper renderer (`caelestia`, `awww`, `swww`, `hyprpaper`, custom command, or state file only).

Borealis is a **pure CLI engine** — zero background daemon, zero idle RAM. Schedule it with a `systemd --user` timer, `cron`, keybinds, or your desktop shell.

---

## Core Architecture

```
Signal Plugins (per-plugin SQLite TTL cache)
  → Policy Merger (adaptive / mirror / contrary / palette + optional [[rules]])
    → SQLite + FTS5 + OKLab Scorer (single-image & 5-frame video/GIF film palettes)
      → Target Dispatcher (auto / caelestia / awww / swww / hyprpaper / command / none)
        + Atomic State Files (~/.local/state/borealis/{current.json, current, path.txt})
```

### Built-in Signal Plugins
- **Environmental**: `location` (manual or IP geolocation, 24 h TTL), `solar` (UTC + longitude + equation of time), `lunar` (local phase math), `weather` (Open-Meteo), `air_quality` (Open-Meteo US/EU AQI, PM2.5, dust, UV), `space` (NOAA live Kp-index).
- **System & Context**: `system` (CPU/RAM/thermal stress, uptime, battery, hemisphere-aware season, screen-time fatigue), `desktop` (Hyprland workspace/fullscreen pause + Caelestia focus session), `music` (`playerctl` MPRIS state & local album-art palette echo).
- **External**: `[[plugins.external]]` runs any `argv` command returning JSON on its own TTL.

### Media Analysis & Metadata
- **Images**: Fast DCT-subsampled OKLab analysis (`brightness`, `warmth`, `chroma`, `busyness`, 5-color palette).
- **Videos (`.mp4`/`.webm`/`.mkv`/`.mov`) & Animated GIFs**: 5-frame film color-script sampling (`10%`, `30%`, `50%`, `70%`, `90%`) averaged in OKLab with a composite filmstrip palette. Videos are automatically skipped on targets that don't support video (`awww`, `swww`, `hyprpaper`) and on low battery.
- **Metadata & Multi-Axis Tags**: Content-hash-keyed `axis:value` tags in SQLite (`borealis tag` / `tags --axes` / `export` / `import`) that survive file moves and renames, plus optional `<file>.json` sidecars and `wallpapers.toml` / `manifest.toml` — indexed in SQLite FTS5 with zero folder or filename hacks.

---

## Quick Usage

```bash
borealis                      # Interactive Prism Control Center (browse DB, edit tags, toggle plugins/policy)
borealis status               # Live telemetry & scoring dashboard
borealis list                 # Indexed wallpapers table (OKLab metrics + tags)
borealis apply                # Smart rotation step (respects pause, pin, fullscreen, cooldown)
borealis pick --path          # Print best wallpaper path without applying (pipe-friendly)
borealis next                 # Immediately switch to next wallpaper
borealis prev                 # Revert to previous wallpaper in history
borealis set <path|tag|query> # Apply a specific wallpaper or match (--pin to lock)
borealis pause / resume       # Pause or resume automatic `apply`
borealis pin / unpin          # Lock current wallpaper until unpinned
borealis plugins toggle       # Interactive Prism UI to toggle signal plugins (alias: plugin)
borealis policy               # Interactive Prism UI to pick policy (adaptive/mirror/contrary/palette)
borealis target               # Interactive Prism UI to pick output target
borealis search <query>       # Full-text search with OKLab brightness, warmth, and palette
borealis tags                 # List indexed tags & counts
borealis index [--force]      # Sync SQLite visual & FTS5 catalog
borealis mcp                  # Run Model Context Protocol stdio server
```

### Scheduling (Outside Borealis)
- **Systemd user timer** (recommended on NixOS/Arch): trigger `borealis apply` every `10m` via a `Type=oneshot` unit + `.timer`.
- **Hyprland / Niri keybinds**: bind `borealis next`, `borealis prev`, `borealis pin`.
- **Shell / Script pipe**: `caelestia wallpaper -f "$(borealis pick --path)"`.

---

## Configuration

See [borealis.toml](borealis.toml) for all `[general]`, `[target]`, `[policy]`, `[plugins.*]`, and optional `[[rules]]` options.
