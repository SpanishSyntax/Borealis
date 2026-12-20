# Architecture

## Pipeline Overview

```
Signal Plugins (per-plugin SQLite TTL cache)
  → Criterion Groups & Two-Stage Arbitration (blend / priority / clamp)
    → OKLab Visual + Signed Tag + Palette + Recency Scorer (optional AST formula)
      → Target Dispatcher (safe argv presets) + Atomic State Files
```

## Signal Plugins & TTL Cache

Every signal plugin defines its own default TTL (overridable in `[plugins.<name>]`) and caches network payloads in SQLite `signal_cache` so rapid `borealis next` invocations run in ~20 ms without hammering APIs:

| Plugin | Source | Default TTL | Signals |
|---|---|---|---|
| `location` | Manual or `ipapi.co` / `ipwho.is` | 24 h | `latitude`, `longitude`, `city`, `country` |
| `solar` | Local UTC + longitude + Spencer EoT | 60 s | `elevation_deg`, `phase`, `estimated_lumens`, `is_day` |
| `lunar` | Local synodic math | 1 h | `illumination`, `phase`, `is_full_moon` |
| `weather` | Open-Meteo Forecast API | 15 m | `temperature`, `humidity`, `clouds`, `is_raining`, `is_snowing`, `is_stormy` |
| `air_quality` | Open-Meteo Air Quality API | 30 m | `us_aqi`, `european_aqi`, `pm2_5`, `dust`, `is_hazy` |
| `space` | NOAA SWPC `planetary_k_index_1m.json` | 15 m | `kp_index`, `scale` (`G0`–`G5`), `is_storm` |
| `system` | `/proc`, `/sys`, `screentime.json` | 15 s | `machine_stress`, `cpu_temp_c`, `uptime_hours`, `battery_percent`, `is_fatigued` |
| `desktop` | Hyprland IPC + `focus_session.json` | 5 s | `workspace`, `active_app`, `is_fullscreen`, `focus_active`, `focus_phase` |
| `music` | `playerctl` MPRIS + Pillow art | 10 s | `is_playing`, `artist`, `title`, `genre`, `palette` |

External plugins (`[[plugins.external]]`) are checked for name collisions: duplicates are safely namespaced as `external.<name>` unless `replace = true` is explicitly set.

## Criterion Groups & Arbitration

Plugins are organized into named `[groups.<name>]` with three arbitration strategies:

- **`blend`** (default for `environment`): weighted average across members, signed sum of tags.
- **`priority`** (default for `context`: `desktop`, `music`): highest-priority active member wins inside the group (e.g. active focus session cleanly beats metal music).
- **`clamp`** (default for `wellbeing`: `system`): projects the merged target vector into hard feasible bounds (`max_brightness`, `max_busyness`, `max_chroma`). Deep astronomical night also applies an eye-safety ceiling (`brightness <= 0.28`).

**Signed tags**: plugins emit both positive boosts (`calm: +0.9`) and negative vetoes (`dramatic: -1.0`, `sunny: -0.8`), so contradictory signals cancel out and actively penalize mismatched candidates.

## OKLab & 5-Frame Video Catalog

Wallpapers are incrementally indexed in SQLite (`~/.local/share/borealis/catalog.db`) with FTS5 full-text search:
- **Images**: DCT-subsampled decoding (`img.draft`) + perceptual OKLab `(brightness, warmth, chroma, busyness)` + 5-color median-cut palette.
- **Videos (`.mp4`, `.webm`, `.mkv`, `.mov`) & Animated GIFs**: 5 evenly spaced frames (`10%`, `30%`, `50%`, `70%`, `90%`) are sampled, averaged in OKLab, and stitched into a filmstrip for movie-palette quantization.

## Scoring & Custom Formulas

Candidates are ranked by:
- Configurable OKLab axis distance (`[policy.axes]`: `brightness`, `warmth`, `chroma`, `busyness`)
- Signed tag affinity (`[-1, +1]`)
- Symmetric OKLab palette distance (`[0, 1]`)
- Exponential recency decay (`recency_half_life`) and user `weight`
- Or any user-defined safe AST expression in `[policy] formula = "..."`.

## Output Targets

Borealis always atomically writes `~/.local/state/borealis/{current.json, current, path.txt}`, then runs the resolved target as a safe `argv` list (no `shell=True`):
- `auto`: detects running `caelestia-shell` → `caelestia`, else falls back to `awww` → `swww` → `hyprpaper` → `none`.
- Targets that do not support video (`awww`, `swww`, `hyprpaper`) automatically filter out video candidates.
