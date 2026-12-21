# Borealis

**Pluggable, zero-daemon atmospheric & context-aware wallpaper decision engine.**

Borealis analyzes your local wallpaper library (images, animated GIFs, and videos) in perceptual **OKLab** color space, collects live environmental, appearance, desktop, audio, music, wellbeing, and history signals through pluggable sensors, merges them via policy arbitration (`adaptive`, `mirror`, `contrary`, or `palette`), scores candidates dynamically across active factors (`Visual`, `Tags`, `Palette`, `Taste`), and dispatches the result to your renderer (`caelestia`, `awww`, `swww`, `hyprpaper`, custom command, or state files only).

Borealis is a **pure CLI engine** — zero background daemon, zero idle RAM. Schedule it with a `systemd --user` timer, `cron`, keybinds, or your desktop shell.

---

## Core Architecture

```
Raw Sensor Plugins (per-plugin SQLite TTL cache)
  → Policy & Signal Groups (blend / priority / clamp + optional [[rules]])
    → Dynamic Active-Factor Scorer (Visual + Tags + Palette + Taste − Recency)
      → Target Dispatcher (auto / caelestia / awww / swww / hyprpaper / command / none)
        + Atomic State Files (~/.local/state/borealis/{current.json, current, path.txt})
```

### Built-in Signal Plugins (13)
- **Environment**:
  - `location`: Manual coordinates or IP geolocation (24 h TTL; feeds solar, weather, AQI).
  - `solar`: UTC + longitude + Spencer EoT astronomy (`elevation`, `zenith`, `azimuth`, sunrise/morning/midday/afternoon/sunset progress, cloud-adjusted lumens, night eye-safety cap).
  - `weather`: Single-request Open-Meteo meteorology (`temperature`, `apparent_temperature`, `dew_point`, `visibility_m` / `fog_intensity`, separate `rain_mm` & `snowfall_cm`, `wind_speed` / `wind_gusts` / `wind_compass`, `surface_pressure`), mapped as orthogonal stacking signals (`thermal`, `rain`/`snow`/`storm`, `fog`, `wind`) plus policy-owned `cozy`/`crisp` counter-moods.
  - `air_quality`: Open-Meteo US/EU AQI, PM2.5, Sahara dust, and UV index.
  - `space`: Live NOAA SWPC geomagnetic Kp-index (`G0`–`G5`).
  - `lunar`: Local synodic moon phase & illumination.
  - `calendar`: Hemisphere-aware season and weekday/weekend rhythm.
- **Appearance**:
  - `theme`: XDG Desktop Portal `color-scheme` (`dark`/`light`) + Caelestia `scheme.json` static palette echo (automatically skips wallpaper-derived dynamic schemes to avoid feedback loops).
- **Context**:
  - `desktop`: Hyprland fullscreen pause & active app + Caelestia Focus/DND state.
  - `audio`: PipeWire (`wpctl`) / PulseAudio (`pactl`) active microphone/call detection.
  - `music`: `playerctl` MPRIS playback + cached local & `https://` album-art palette echo (ignores web browsers by default via `ignore_players`).
- **Wellbeing**:
  - `system`: CPU/RAM/thermal load, battery level, and screen-time eye-fatigue clamps.
- **History**:
  - `taste`: Implicit dwell-time, pin, and quick-skip preference learner backed by SQLite `history`.
- **External**: `[[plugins.external]]` runs any `argv` command returning JSON on its own TTL.

### Media Analysis & Dynamic Scoring
- **Images**: DCT-subsampled `96×96` OKLab analysis (`brightness`, `warmth`, `chroma`, `busyness`, luminance `contrast`, 5-color palette).
- **Videos (`.mp4`/`.webm`/`.mkv`/`.mov`) & Animated GIFs**: 5-frame film color-script sampling (`10%`, `30%`, `50%`, `70%`, `90%`) averaged in OKLab with a composite filmstrip palette. Videos are automatically skipped on non-video targets (`awww`, `swww`, `hyprpaper`) and on low battery.
- **Dynamic Active-Factor Scoring**: Configured relative weights (`[policy.factors]`: `50% Visual + 25% Tags + 15% Palette + 10% Taste` by default) automatically drop any inactive factor (e.g. untagged catalog, no palette, insufficient history) and renormalize active weights to `100%`, with configurable `visual_sharpness` (`γ = 1.8`) for crisp score separation.
- **Metadata & Multi-Axis Tags**: Content-hash-keyed `axis:value` tags in SQLite (`borealis tag` / `tags --axes` / `export` / `import`) that survive file moves and renames, plus optional `<file>.json` sidecars and `wallpapers.toml` / `manifest.toml` (auto-reloaded on manifest mtime change) — indexed in SQLite FTS5.

---

## Quick Usage

```bash
borealis                      # Interactive Prism Control Center (summary, explain, catalog, tags, plugins)
borealis explain [-n TOP]     # Plain-English Target Profile, Active Signals, Groups, and Top Candidates
borealis status               # Live telemetry & decision dashboard
borealis list                 # Indexed wallpapers table (score + tags)
borealis apply [--force]      # Smart rotation step (respects pause, pin, fullscreen, cooldown)
borealis pick --path          # Print best wallpaper path without applying (pipe-friendly)
borealis next                 # Immediately switch to next wallpaper
borealis prev                 # Revert to previous wallpaper in history
borealis set <path|tag|query> # Apply a specific wallpaper or match (--pin to lock)
borealis pause / resume       # Pause or resume automatic `apply`
borealis pin / unpin          # Lock current wallpaper until unpinned
borealis plugins [list|toggle]# Inspect what each plugin reads & controls, or toggle interactively
borealis policy               # Pick policy (adaptive / mirror / contrary / palette)
borealis target               # Pick output target
borealis search <query>       # Full-text search across catalog
borealis tags [--axes]        # List indexed tags grouped by category/axis
borealis index [--force]      # Sync SQLite visual & FTS5 catalog
borealis mcp                  # Run Model Context Protocol stdio server
```

### Scheduling (Outside Borealis)
- **Systemd user timer** (recommended on NixOS/Arch): trigger `borealis apply` every `10m` via a `Type=oneshot` unit + `.timer`.
- **Hyprland / Niri keybinds**: bind `borealis next`, `borealis prev`, `borealis pin`.
- **Shell / Script pipe**: `caelestia wallpaper -f "$(borealis pick --path)"`.

---

## Configuration

See [borealis.toml](borealis.toml) and [docs/](docs/README.md) for all `[general]`, `[target]`, `[policy]`, `[policy.factors]`, `[policy.axes]`, `[groups.*]`, `[plugins.*]`, and optional `[[rules]]` options.
