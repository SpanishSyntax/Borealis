# Borealis

**A context-aware wallpaper engine that matches your desktop to the time of day, weather, theme, music, and your habits.**

Borealis looks at your local wallpaper collection (images, animated GIFs, and videos), reads live signals from your environment and desktop, merges them through your chosen policy (`adaptive`, `mirror`, `contrary`, or `palette`), scores candidates across `Visual`, `Tags`, `Palette`, and `Taste`, and sends the winner to your wallpaper renderer (`caelestia`, `awww`, `swww`, `hyprpaper`, custom command, or state files only).

Borealis is a **lightweight CLI tool** — no background process sitting in memory. Run it on a `systemd --user` timer, `cron`, keybinds, or from your desktop shell.

---

## How It Works

```
1. Gather live signals     (sun, weather, theme, desktop, music, wellbeing, history)
2. Merge into a target     (combine signals by group + policy into a target look and tags)
3. Score your wallpapers   (rank candidates by Visual match, Tags, Palette, Taste, and Recency)
4. Apply the winner        (send to your renderer + update ~/.local/state/borealis/)
```

### Built-in Plugins (13)
- **Environment**:
  - `location`: Manual coordinates or IP lookup (cached 24 h; feeds `solar`, `weather`, `air_quality`).
  - `solar`: Sun elevation, zenith, azimuth, sunrise/midday/sunset progression, estimated light, and night eye-safety brightness cap.
  - `weather`: Temperature, feels-like, dew point, visibility/fog, separate rain and snowfall, wind speed/gusts/direction, and pressure — split into independent stacking signals (`thermal`, `rain`/`snow`/`storm`, `fog`, `wind`) while policy decides whether to mirror or counter gloomy weather with cozy warmth.
  - `air_quality`: US/EU AQI, PM2.5, dust, and UV index.
  - `space`: Live NOAA geomagnetic storms (`G0`–`G5`), solar flares (`R0`–`R5`), and solar radiation (`S0`–`S5`) via the shared `sources` layer.
  - `lunar`: Local moon phase and illumination.
  - `calendar`: Hemisphere-aware season and weekday/weekend rhythm.
- **Appearance**:
  - `theme`: XDG Desktop Portal dark/light preference + static Caelestia theme palette (automatically skips wallpaper-derived schemes to avoid feedback loops).
- **Context**:
  - `desktop`: Hyprland fullscreen pause, active window, and Caelestia Focus/DND state.
  - `audio`: PipeWire (`wpctl`) / PulseAudio (`pactl`) active microphone and call detection.
  - `music`: `playerctl` playback and cached local or `https://` album-art colors (skips web browsers by default).
- **Wellbeing**:
  - `system`: CPU/RAM/thermal load, battery level, and screen-time eye-fatigue limits.
- **History**:
  - `taste`: Learns from which wallpapers you keep, pin, or skip quickly.
- **Custom Scripts**: `[[plugins.external]]` runs any command printing JSON on its own refresh interval.

### Analysis & Scoring
- **Images**: Automatically measured for **Brightness**, **Warmth**, **Color**, **Detail**, **Contrast**, and a 5-color palette.
- **Videos (`.mp4`/`.webm`/`.mkv`/`.mov`) & Animated GIFs**: Samples 5 evenly spaced frames (`10%`, `30%`, `50%`, `70%`, `90%`) to build an average visual profile and combined palette. Videos are automatically skipped on static renderers (`awww`, `swww`, `hyprpaper`) and on low battery.
- **Dynamic Factor Weighting**: Relative weights (`50% Visual + 25% Tags + 15% Palette + 10% Taste` by default) automatically drop any inactive factor (for instance, untagged wallpapers or no active palette) and rescale the rest to `100%`.
- **Flexible Tagging**: Tag wallpapers with `borealis tag` (tracked by content hash so tags survive moves and renames), per-file JSON sidecars, or folder-level `wallpapers.toml` manifests (auto-reloaded whenever edited).

---

## Quick Usage

```bash
borealis                      # Open the interactive control center
borealis explain [-n TOP]     # Plain-English Target Profile, Active Signals, Groups, and Top Candidates
borealis status               # Live signal & decision dashboard
borealis list                 # Table of indexed wallpapers with scores and tags
borealis apply [--force]      # Smart rotation step (respects pause, pin, fullscreen, cooldown)
borealis pick --path          # Print best wallpaper path without applying (pipe-friendly)
borealis next                 # Immediately switch to the next wallpaper
borealis prev                 # Revert to the previous wallpaper in history
borealis set <path|tag|query> # Apply a specific wallpaper or match (--pin to lock)
borealis pause / resume       # Pause or resume automatic `apply`
borealis pin / unpin          # Lock current wallpaper until unpinned
borealis plugins [list|toggle]# See what each plugin reads & controls, or toggle interactively
borealis policy               # Pick policy (adaptive / mirror / contrary / palette)
borealis target               # Pick output renderer
borealis search <query>       # Search across filenames, artists, and tags
borealis tags [--axes]        # List indexed tags grouped by category
borealis index [--force]      # Refresh the wallpaper catalog
borealis mcp                  # Run Model Context Protocol (MCP) server
```

### Scheduling
- **Systemd user timer** (recommended on NixOS/Arch): trigger `borealis apply` every `10m` via a `Type=oneshot` service + timer.
- **Hyprland / Niri keybinds**: bind `borealis next`, `borealis prev`, and `borealis pin`.
- **Shell / Script pipe**: `caelestia wallpaper set "$(borealis pick --path)"`.

---

## Documentation & Configuration

Read the full documentation at [spanishsyntax.github.io/Borealis](https://spanishsyntax.github.io/Borealis/), or see [borealis.toml](borealis.toml) and [docs/](docs/README.md).
