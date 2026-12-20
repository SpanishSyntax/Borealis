# Configuration Guide

Borealis searches for `borealis.toml` in `./borealis.toml`, `$XDG_CONFIG_HOME/borealis/borealis.toml`, `~/.config/borealis/borealis.toml`, and `/etc/borealis/borealis.toml`.

## `borealis.toml` Reference

```toml
[general]
target = "auto"             # auto | caelestia | awww | swww | hyprpaper | command | none
policy = "adaptive"         # adaptive | mirror | contrary | palette
cooldown = 120              # min seconds between automatic `borealis apply` switches
telemetry_interval = 900    # default network plugin TTL
include_videos = true       # index .mp4/.webm/.mkv/.mov (auto-skipped on non-video targets)
# wallpaper_dirs = ["~/Pictures/Wallpapers"]

[location]
# latitude = 52.0116
# longitude = 4.3571

[target]
transition_type = "fade"
transition_step = 90
no_smart = false            # for caelestia: skip automatic light/dark scheme flip
# command = ["swaybg", "-i", "{path}", "-m", "fill"]
```

## Groups & Formula Tuning

```toml
[policy]
mode = "adaptive"
pause_on_fullscreen = true
music_palette_echo = true
visual_weight = 0.60
tag_weight = 0.25
palette_weight = 0.15
temperature = 0.12
top_k = 8
recency_half_life = 3600
# palette = ["#1e1e2e", "#89b4fa", "#cba6f7"]
# formula = "(0.60 * visual + 0.25 * tags + 0.15 * palette + aspect) * weight - recency"

[policy.axes]
brightness = 0.38
warmth = 0.28
chroma = 0.18
busyness = 0.16

[groups.environment]
members = ["solar", "weather", "air_quality", "space", "lunar"]
weight = 1.0
arbitration = "blend"

[groups.context]
members = ["desktop", "music"]
weight = 0.85
arbitration = "priority"

[groups.wellbeing]
members = ["system"]
weight = 1.0
arbitration = "clamp"
```

Available variables inside `[policy] formula`:
`visual`, `tags`, `palette`, `recency`, `weight`, `aspect`, `brightness`, `warmth`, `chroma`, `busyness`, `width`, `height`, `aspect_ratio`, `target_brightness`, `target_warmth`, `target_chroma`, `target_busyness`, plus `min`, `max`, `abs`, `round`, `math.*`.

## External Script Plugins

Any executable printing a JSON object on stdout can be plugged in:

```toml
[[plugins.external]]
name = "biometrics"
command = ["my-hrv-script", "--json"]
interval = 300
# replace = false   # set true to intentionally replace a built-in plugin of the same name
```

An external plugin can either emit raw fields for `[[rules]]`, **or** directly emit an `"intent"` object (or top-level `brightness`, `warmth`, `chroma`, `busyness`, `max_brightness`, `max_busyness`, `palette`, `tags`, `mood`, `pause`) to participate natively in `[groups.*]` arbitration with zero rules required.

## Optional Declarative Rules

`[[rules]]` default to empty (`[]`) and run at highest priority (`95`) when present:

```toml
[[rules]]
name = "late_night_coding"
priority = 95
when = "desktop.active_app == 'kitty' and system.hour >= 23"
mood = "focus"
brightness = 0.15
busyness = 0.15
tags = ["minimal", "dark"]
```

## Home Manager & NixOS

In Frost (`frost.home.desktop.tools.borealis`):
- Set `manageConfig = true` to symlink `~/.config/borealis` out-of-store via `mkSource` so `borealis plugins toggle` / `policy` / `target` edit your live dotfile directly.
- Set `timer = { enable = true; interval = "10m"; }` for zero-idle-RAM systemd scheduling (with UWSM `EnvironmentFile = "-%t/uwsm/env_session.conf"`).
