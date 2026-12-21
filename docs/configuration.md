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

## Dynamic Scoring, Axes & Signal Groups

```toml
[policy]
mode = "adaptive"
pause_on_fullscreen = true
music_palette_echo = true
music_weight = 0.35
dynamic_weights = true      # mask inactive factors & renormalize active weights to 100%
visual_sharpness = 1.8      # nonlinear OKLab visual contrast curve (1.0 = linear)
temperature = 0.12
top_k = 8
recency_half_life = 3600
prefer_landscape = false
# palette = ["#1e1e2e", "#89b4fa", "#cba6f7"]
# formula = "(0.50 * visual + 0.25 * tags + 0.15 * palette + 0.10 * taste + aspect) * weight - recency"

# Relative weights across active scoring factors (set all to 1.0 for an equal split)
[policy.factors]
visual = 0.50
tags = 0.25
palette = 0.15
taste = 0.10

# Visual axis weights (normalized to 100%)
[policy.axes]
brightness = 0.34
warmth = 0.25
chroma = 0.16
busyness = 0.14
contrast = 0.11

[groups.environment]
members = ["solar", "weather", "air_quality", "space", "lunar", "calendar"]
weight = 1.0
arbitration = "blend"

[groups.appearance]
members = ["theme"]
weight = 0.55
arbitration = "blend"

[groups.context]
members = ["desktop", "audio", "music"]
weight = 0.85
arbitration = "priority"

[groups.wellbeing]
members = ["system"]
weight = 1.0
arbitration = "clamp"
```

Available variables inside `[policy] formula`:
`visual`, `tags`, `palette`, `taste`, `recency`, `weight`, `aspect`, `brightness`, `warmth`, `chroma`, `busyness`, `contrast`, `width`, `height`, `aspect_ratio`, `target_brightness`, `target_warmth`, `target_chroma`, `target_busyness`, `target_contrast`, plus `min`, `max`, `abs`, `round`, `math.*`.

## Notable Plugin Options

```toml
[plugins.calendar]
enabled = true
interval = 300

[plugins.theme]
enabled = true
interval = 15
palette_echo = true         # automatically ignored for dynamic wallpaper-derived schemes

[plugins.audio]
enabled = true
interval = 10

[plugins.music]
enabled = true
interval = 10
cache_remote_art = true     # download & cache https:// album art in ~/.cache/borealis/art/
ignore_players = ["firefox", "chromium", "chrome", "brave", "vivaldi", "zen", "librewolf"]

[plugins.taste]
enabled = true
interval = 60
keep_seconds = 420          # dwell >= 7 min counts as positive keep
skip_seconds = 90           # replaced in < 90s counts as quick-skip
half_life_days = 14
```

## External Script Plugins

Any executable printing a JSON object on stdout can be plugged in:

```toml
[[plugins.external]]
name = "biometrics"
command = ["my-hrv-script", "--json"]
interval = 300
# replace = false   # set true to intentionally replace a built-in plugin of the same name
```

An external plugin can either emit raw fields for `[[rules]]`, **or** directly emit an `"intent"` object (or top-level `brightness`, `warmth`, `chroma`, `busyness`, `contrast`, `max_brightness`, `max_busyness`, `palette`, `tags`, `mood`, `pause`) to participate natively in `[groups.*]` arbitration with zero rules required.

## Optional Declarative Rules

`[[rules]]` default to empty (`[]`) and run at highest priority (`95`) when present:

```toml
[[rules]]
name = "late_night_coding"
priority = 95
when = "desktop.active_app == 'kitty' and calendar.hour >= 23"
mood = "focus"
brightness = 0.15
busyness = 0.15
tags = ["minimal", "dark"]
```

## Home Manager & NixOS

In Frost (`frost.home.desktop.tools.borealis`):
- Set `manageConfig = true` to symlink `~/.config/borealis` out-of-store via `mkSource` so `borealis plugins toggle` / `policy` / `target` edit your live dotfile directly.
- Set `timer = { enable = true; interval = "10m"; }` for zero-idle-RAM systemd scheduling (with UWSM `EnvironmentFile = "-%t/uwsm/env_session.conf"`).
