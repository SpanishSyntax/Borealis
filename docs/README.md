# Borealis v0.2

![Borealis Banner](assets/banner.png)

**Pluggable, zero-daemon atmospheric & context-aware wallpaper decision engine.**

Borealis indexes your local wallpapers (images, animated GIFs, and videos) in perceptual **OKLab** color space, merges live environmental and desktop telemetry through criterion groups (`blend`, `priority`, `clamp`), scores candidates with configurable weights or a custom AST formula, and dispatches the winner to your preferred renderer (`caelestia`, `awww`, `swww`, `hyprpaper`, custom command, or state files only).

## Why v0.2 is Zero-Daemon

- **0 MB idle RAM**: Borealis is a fast stateless-process CLI backed by SQLite (`catalog.db` stores visual vectors, FTS5 search, history, pause/pin state, and per-plugin HTTP TTL caches).
- **External scheduling**: Trigger `borealis apply` from a `systemd --user` timer, `cron`, Hyprland/Niri keybinds, or a desktop shell plugin.
- **Universal media support**: Every untagged wallpaper works out of the box via OKLab analysis — including 5-frame film color-script palettes for `.mp4`/`.webm`/`.mkv`/`.mov` and animated GIFs.

Explore [Getting Started](getting-started.md), [Architecture](architecture.md), [Configuration](configuration.md), or [CLI Usage](usage.md).
