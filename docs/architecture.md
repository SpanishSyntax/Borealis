# Architecture

## Pipeline Overview

```
Raw Sensor Plugins (per-plugin SQLite TTL cache)
  → Policy & Signal Groups (blend / priority / clamp + orthogonal weather & policy counter-moods)
    → Dynamic Active-Factor Scorer (Visual + Tags + Palette + Taste − Recency, optional AST formula)
      → Target Dispatcher (safe argv presets) + Atomic State Files
```

## Raw Sensor Plugins & TTL Cache

Sensors emit **pure physical or system measurements** — aesthetic interpretations (like flipping cold & overcast weather into a `cozy` counter-mood) live cleanly in the policy layer (`strategies.py`), never inside raw sensors.

Every plugin defines its own default TTL (overridable in `[plugins.<name>]`), human-readable `affects` metadata (shown in `borealis plugins`), and caches network payloads in SQLite `signal_cache`:

| Plugin | Source | Default TTL | Raw Signals | Controls |
|---|---|---|---|---|
| `location` | Manual or `ipapi.co` / `ipwho.is` | 24 h | `latitude`, `longitude`, `city`, `country` | Feeds `solar`, `weather`, `air_quality` |
| `solar` | Local UTC + longitude + Spencer EoT | 60 s | `elevation_deg`, `zenith_deg`, `azimuth_deg`, `time_of_day`, `day_progress`, `estimated_lumens` | Brightness, Warmth, Contrast, Time Tags, Night Cap |
| `weather` | Open-Meteo Forecast API (single call) | 15 m | `temperature`, `apparent_temperature`, `dew_point`, `visibility_m`, `fog_intensity`, `rain_mm`, `snowfall_cm`, `wind_speed`, `wind_gusts`, `wind_compass`, `surface_pressure` | Warmth, Brightness, Color, Detail, Contrast, Weather Tags |
| `air_quality` | Open-Meteo Air Quality API | 30 m | `us_aqi`, `european_aqi`, `pm2_5`, `dust`, `uv_index`, `is_hazy` | Warmth, Color, Haze/Clear Tags |
| `space` | NOAA SWPC `planetary_k_index_1m.json` | 15 m | `kp_index`, `scale` (`G0`–`G5`), `is_storm` | Color, Detail, Contrast, Aurora Tags |
| `lunar` | Local synodic math | 1 h | `illumination`, `phase`, `is_full_moon` | Night Warmth, Brightness, Moon Tags |
| `calendar` | Local clock + hemisphere latitude | 5 m | `weekday`, `is_weekend`, `season` | Seasonal Tags, Weekend Mood |
| `theme` | XDG Portal `color-scheme` + Caelestia `scheme.json` | 15 s | `color_scheme`, `is_dark`, `scheme_name`, `is_dynamic`, `palette` | Brightness Bias/Cap, Static Palette, Dark/Bright Tags |
| `desktop` | Hyprland IPC + `focus_session.json` | 5 s | `workspace`, `active_app`, `is_fullscreen`, `focus_active`, `focus_phase`, `dnd_engaged` | Detail Cap, Calm/Focus Tags, Fullscreen Pause |
| `audio` | PipeWire (`wpctl`) / PulseAudio (`pactl`) | 10 s | `in_call`, `mic_active`, `sink_active`, `volume`, `muted` | Detail Cap (In Call), Calm Tags |
| `music` | `playerctl` MPRIS + local/HTTPS art cache | 10 s | `is_playing`, `player`, `artist`, `title`, `genre`, `palette` | Album-Art Palette, Detail, Color, Genre Tags |
| `system` | `/proc`, `/sys`, `screentime.json` | 15 s | `machine_stress`, `cpu_temp_c`, `battery_percent`, `today_screentime_hours`, `is_fatigued` | Wellbeing Caps (Brightness/Detail), Calm Tags, Video Toggle |
| `taste` | SQLite `history` + `pins` dwell times | 60 s | `observations`, `keep_events`, `skip_events`, `pin_events`, `item/artist/tag_affinities` | Dedicated `Taste` score factor |

External plugins (`[[plugins.external]]`) are checked for name collisions: duplicates are safely namespaced as `external.<name>` unless `replace = true` is explicitly set.

## Orthogonal Weather Signals & Signal Groups

In `mirror` / normal daylight mode, raw `weather` telemetry splits into independent additive signals — `weather:thermal`, `weather:rain`/`snow`/`storm`, `weather:fog` (from `visibility_m` + dew point), and `weather:wind` (from speed + gusts) — so freezing, foggy, snowy, and windy conditions all stack cleanly instead of competing in a single `if/elif`. In `adaptive` / `contrary` modes, cold & gloomy conditions emit a policy-owned `policy:cozy_counter` signal (explicitly attributed to `policy`, not the weather server).

Plugins are organized into named `[groups.<name>]` with three arbitration strategies:

- **`blend`** (`environment`, `appearance`): weighted average across members, signed sum of tags.
- **`priority`** (`context`: `desktop`, `audio`, `music`): highest-priority active member wins inside the group (`focus > in-call > music > dnd > coding`).
- **`clamp`** (`wellbeing`: `system`): projects the merged target vector into hard feasible bounds (`max_brightness`, `max_busyness`, `max_chroma`). Deep astronomical night also applies an eye-safety ceiling (`brightness <= 0.28`).

`IntentMerger` always pairs `reason` with the contribution that won `mood` and records a full `signal_log` of every signal that voted, shown in `borealis explain`.

**Signed tags**: signals emit both positive boosts (`calm: +0.9`, `night: +1.0`) and negative vetoes (`macabre: -0.9`, `daylight: -0.8`), so contradictory signals cancel out and actively penalize mismatched candidates.

## OKLab & 5-Frame Video Catalog

Wallpapers are incrementally indexed in SQLite (`~/.local/share/borealis/catalog.db`) with FTS5 full-text search:
- **Images**: DCT-subsampled `96×96` perceptual OKLab analysis (`brightness`, `warmth`, `chroma`, `busyness`, luminance `contrast`) + 5-color median-cut palette.
- **Videos (`.mp4`, `.webm`, `.mkv`, `.mov`) & Animated GIFs**: 5 evenly spaced frames (`10%`, `30%`, `50%`, `70%`, `90%`) are sampled, averaged in OKLab, and stitched into a filmstrip for movie-palette quantization.
- **Manifest Auto-Sync**: Editing `wallpapers.toml` or `manifest.toml` automatically refreshes catalog tags and artists on the next run via tracked `manifest_mtime`.

## Dynamic Active-Factor Scoring

Candidates are graded across up to four factors configured in `[policy.factors]` (defaults: `visual = 0.50`, `tags = 0.25`, `palette = 0.15`, `taste = 0.10`):
- **Automatic active renormalization (`dynamic_weights = true`)**: Run-level inactive factors (e.g., no tags in catalog, no active palette, or fewer than `min_observations` history events) are masked to `0` and active weights renormalize to `1.0`, eliminating artificial score ceilings.
- **Visual sharpness (`visual_sharpness = 1.8`)**: Computes `(1 - weighted_OKLab_distance)^γ` across `Brightness (34%)`, `Warmth (25%)`, `Color (16%)`, `Detail (14%)`, and `Contrast (11%)`.
- **Signed tag affinity** (`[-1, +1]`), **symmetric OKLab palette distance** (`[0, 1]`), **learned taste affinity** (`[0, 1]`, neutral `0.5`), and **exponential recency decay** (`recency_half_life`).
- Or any user-defined safe AST expression in `[policy] formula = "..."`.

## Output Targets

Borealis always atomically writes `~/.local/state/borealis/{current.json, current, path.txt}`, then runs the resolved target as a safe `argv` list (no `shell=True`):
- `auto`: detects running `caelestia-shell` → `caelestia`, else falls back to `awww` → `swww` → `hyprpaper` → `none`.
- Targets that do not support video (`awww`, `swww`, `hyprpaper`) automatically filter out video candidates.
