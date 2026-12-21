# Configuration

Borealis looks for `borealis.toml` in `./borealis.toml`, `$XDG_CONFIG_HOME/borealis/borealis.toml`, `~/.config/borealis/borealis.toml`, and `/etc/borealis/borealis.toml`.

## Config File

```toml
[general]
target = "auto"             # auto | caelestia | awww | swww | hyprpaper | command | none
policy = "adaptive"         # adaptive | mirror | contrary | palette
cooldown = 120              # minimum seconds before a timer overrides a manual switch
telemetry_interval = 900    # default cache lifetime (seconds) for network plugins
include_videos = true       # index .mp4/.webm/.mkv/.mov (auto-skipped on static renderers)
# wallpaper_dirs = ["~/Pictures/Wallpapers"]

[location]
# Optional manual coordinates (otherwise detected automatically via IP and cached for 24h)
# latitude = 52.0116
# longitude = 4.3571

[target]
transition_type = "fade"
transition_step = 90
no_smart = false            # for caelestia: keep your current light/dark scheme
# command = ["swaybg", "-i", "{path}", "-m", "fill"]
```

## Scoring and Signal Groups

```toml
[policy]
mode = "adaptive"
pause_on_fullscreen = true
music_palette_echo = true
music_weight = 0.35
dynamic_weights = true      # drop inactive factors and scale active weights to 100%
visual_sharpness = 1.8      # higher values widen the gap between close and average matches (1.0 = linear)
temperature = 0.12          # higher values add more variety among the top picks
top_k = 8                   # number of top candidates eligible for weighted random pick
recency_half_life = 3600    # seconds until a recently shown wallpaper's penalty fades by half
prefer_landscape = false
# palette = ["#1e1e2e", "#89b4fa", "#cba6f7"]
# formula = "(0.50 * visual + 0.25 * tags + 0.15 * palette + 0.10 * taste + aspect) * weight - recency"

# Relative weights for active scoring factors (set all to 1.0 for an equal split)
[policy.factors]
visual = 0.50
tags = 0.25
palette = 0.15
taste = 0.10

# Visual trait weights (automatically scaled to 100%)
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

If you set a custom `[policy] formula`, these variables are available:
`visual`, `tags`, `palette`, `taste`, `recency`, `weight`, `aspect`, `brightness`, `warmth`, `chroma`, `busyness`, `contrast`, `width`, `height`, `aspect_ratio`, `target_brightness`, `target_warmth`, `target_chroma`, `target_busyness`, `target_contrast`, plus `min`, `max`, `abs`, `round`, and `math.*`.

## Plugin Options

Every built-in plugin supports `enabled = true/false` and `interval = <seconds>`. Several plugins offer extra settings:

```toml
[plugins.calendar]
enabled = true
interval = 300

[plugins.theme]
enabled = true
interval = 15
palette_echo = true         # automatically ignored when your theme is generated from the wallpaper

[plugins.audio]
enabled = true
interval = 10

[plugins.music]
enabled = true
interval = 10
cache_remote_art = true     # download and cache https:// album art in ~/.cache/borealis/art/
ignore_players = ["firefox", "chromium", "chrome", "brave", "vivaldi", "zen", "librewolf"]

[plugins.taste]
enabled = true
interval = 60
keep_seconds = 420          # keeping a wallpaper for 7+ minutes counts as a positive vote
skip_seconds = 90           # skipping within 90 seconds counts as a negative vote
half_life_days = 14
```

## Custom Script Plugins

Any command that prints a JSON object to stdout can be added as a plugin:

```toml
[[plugins.external]]
name = "biometrics"
command = ["my-hrv-script", "--json"]
interval = 300
# replace = false   # set true to intentionally override a built-in plugin of the same name
```

Your script can either output raw fields for `[[rules]]`, or return an `"intent"` object (with fields like `brightness`, `warmth`, `chroma`, `busyness`, `contrast`, `max_brightness`, `max_busyness`, `palette`, `tags`, `mood`, `pause`) to vote directly alongside built-in plugins.

## Custom Rules

Optional `[[rules]]` let you override the target look whenever a condition matches. They run at highest priority (`95`) by default:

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

## Home Manager and NixOS

In Frost (`frost.home.desktop.tools.borealis`):
- Set `manageConfig = true` to symlink `~/.config/borealis` out-of-store so interactive commands like `borealis plugins toggle`, `borealis policy`, and `borealis target` update your live config file directly.
- Set `timer = { enable = true; interval = "10m"; }` to schedule periodic `borealis apply` runs via a `systemd --user` timer (with UWSM session environment support).
