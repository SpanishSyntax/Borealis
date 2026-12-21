# Borealis

![Borealis Banner](assets/banner.png)

**A context-aware wallpaper engine that matches your desktop to the time of day, weather, theme, music, and your habits.**

Borealis looks at your local wallpaper collection (images, animated GIFs, and videos), checks what is happening right now — sun position, weather, dark or light theme, active apps, playing music, and which wallpapers you actually keep — and picks the best fit for the moment. It hands the winner off to your wallpaper tool (`caelestia`, `awww`, `swww`, `hyprpaper`, or any custom command) and explains its exact reasoning whenever you ask.

## Highlights

- **Lightweight by design**: Runs on demand as a fast CLI command with no background process sitting in memory. Trigger it from a `systemd --user` timer, `cron`, keybinds, or your desktop shell.
- **Works out of the box**: Every wallpaper is automatically measured for brightness, warmth, color richness, visual detail, contrast, and color palette — including animated GIFs and videos. Tags are completely optional.
- **Transparent decisions**: Run `borealis explain` at any time to see the target look in plain English, every signal that voted, and why the top wallpapers won.
- **Learns your taste**: Quietly remembers which wallpapers you keep, pin, or skip quickly so your favorites naturally rise to the top.

Explore [Getting Started](getting-started.md), [How It Works](architecture.md), [Configuration](configuration.md), or [CLI Usage](usage.md).
