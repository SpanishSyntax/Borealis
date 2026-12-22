# How It Works

## Pipeline Overview

Every time Borealis runs, it follows four simple steps:

```
1. Gather live signals     (sun, weather, theme, desktop, music, wellbeing, history)
2. Merge into a target     (combine signals by group + policy into a target look and tags)
3. Score your wallpapers   (rank candidates by Visual match, Tags, Palette, Taste, and Recency)
4. Apply the winner        (send the file to your renderer + write current state files)
```

## Built-in Plugins

Plugins report **raw facts** about your environment and desktop — they never invent moods on their own. Decisions like "it's cold and gloomy outside, so pick something warm and cozy" are handled in the policy layer.

Each plugin reads from a shared, lazy **`sources` layer** cached in SQLite — sources are only polled on demand when an enabled plugin's TTL expires, deduplicated within each run, and automatically backed off exponentially (honoring HTTP `429` `Retry-After` headers) so Borealis stays fast and never hammers upstream APIs. Run `borealis plugins` to inspect sources, refresh intervals, or toggle any plugin.

| Plugin | Source | Refresh | What It Reads | What It Controls |
|---|---|---|---|---|
| `location` | Manual coordinates or IP lookup | 24 h | Latitude, longitude, city, country | Feeds `solar`, `weather`, `air_quality` |
| `solar` | Local clock + coordinates | 1 min | Sun elevation, zenith, azimuth, time of day, estimated light | Brightness, Warmth, Contrast, Time Tags, Night Brightness Cap |
| `weather` | Open-Meteo Forecast API | 15 min | Temperature, feels-like, dew point, visibility/fog, rain, snow, wind speed/gusts/direction, pressure | Warmth, Brightness, Color, Detail, Contrast, Weather Tags |
| `air_quality` | Open-Meteo Air Quality API | 30 min | US/EU AQI, PM2.5, dust, UV index | Warmth, Color, Haze/Clear Tags |
| `space` | NOAA SWPC (`noaa_swpc`) | 15 min | Geomagnetic storms (`G0`–`G5`, Kp), solar flares (`R0`–`R5`), solar radiation (`S0`–`S5`) | Color, Detail, Contrast, Aurora & Solar Flare Tags |
| `lunar` | Local moon phase math | 1 h | Moon illumination and phase | Night Warmth, Brightness, Moon Tags |
| `calendar` | Local clock + hemisphere | 5 min | Day of week, weekend, current season | Seasonal Tags, Weekend Mood |
| `theme` | XDG Desktop Portal + Caelestia scheme | 15 s | Dark/light mode, active theme name, static theme palette | Brightness Bias/Cap, Theme Palette, Dark/Bright Tags |
| `desktop` | Hyprland IPC + Caelestia Focus/DND | 5 s | Active window, fullscreen state, focus timer, Do Not Disturb | Detail Cap, Calm/Focus Tags, Fullscreen Pause |
| `audio` | PipeWire (`wpctl`) / PulseAudio (`pactl`) | 10 s | Active microphone/call, playback state, volume | Detail Cap during calls, Calm Tags |
| `music` | `playerctl` + cached album art | 10 s | Track, artist, genre, album art colors (skips browsers by default) | Album-Art Palette, Detail, Color, Genre Tags |
| `system` | `/proc`, `/sys`, screen-time log | 15 s | CPU/RAM load, temperature, battery, screen time | Wellbeing Caps (Brightness/Detail), Calm Tags, Video Toggle |
| `taste` | Local wallpaper history + pins | 1 min | Keeps, pins, and quick skips | Feeds the `Taste` score |

You can also plug in your own scripts via `[[plugins.external]]`. If a custom plugin shares a name with a built-in plugin, Borealis safely namespaces it as `external.<name>` unless you set `replace = true`.

## Weather Signals and Policy Modes

Weather measurements are split into independent signals that stack naturally instead of overriding each other:
- **Temperature** (`weather:thermal`): freezing, chilly, mild, or hot
- **Precipitation** (`weather:rain`, `weather:snow`, `weather:storm`): rain/showers, snowfall, or thunderstorms
- **Fog** (`weather:fog`): measured from visibility distance and dew-point spread
- **Wind** (`weather:wind`): measured from sustained wind speed and gusts

Your **policy** decides how Borealis responds to these signals:
- **`adaptive`** (default): Mirrors pleasant weather, but counters gloomy or freezing days with warm, cozy wallpapers (`policy:cozy_counter`) and counters extreme heat with cool, crisp ones (`policy:crisp_counter`).
- **`mirror`**: Always reflects what is actually happening outside.
- **`contrary`**: Actively pushes back against dreary or harsh weather.
- **`palette`**: Prioritizes matching a fixed color palette (your configured colors, theme palette, or album art).

Plugins are grouped into four categories with clear rules for how they combine:
- **`blend`** (`environment`, `appearance`): Weighted average across active plugins in the group.
- **`priority`** (`context`: `desktop`, `audio`, `music`): The most important active context takes precedence (`focus > in-call > music > dnd > coding`).
- **`clamp`** (`wellbeing`: `system`): Sets hard comfort limits (maximum brightness, detail, or color saturation). Deep night also applies an eye-safety brightness cap.

Signals vote with both **boost tags** (like `night +1.0`, `cozy +0.8`) and **veto tags** (like `daylight -0.8`, `macabre -0.9`), so mismatched wallpapers are actively pushed down.

## Wallpaper Analysis

Borealis indexes your folders into a local SQLite catalog (`~/.local/share/borealis/catalog.db`) so scoring is instant:
- **Images**: Analyzed in human-perceptual color space (OKLab) for five traits — **Brightness**, **Warmth**, **Color**, **Detail**, and **Contrast** — plus a 5-color palette.
- **Videos (`.mp4`, `.webm`, `.mkv`, `.mov`) & Animated GIFs**: Borealis samples 5 evenly spaced frames across the clip (`10%`, `30%`, `50%`, `70%`, `90%`), averages their visual traits, and builds a combined color palette.
- **Automatic manifest sync**: Whenever you edit `wallpapers.toml` or `manifest.toml` in a wallpaper folder, Borealis detects the change and refreshes tags and artists automatically on the next run.

## How Wallpapers Are Scored

Each candidate wallpaper is scored across up to four factors (configurable in `[policy.factors]`):

| Factor | Default Weight | What It Measures |
|---|---|---|
| **Visual** | 50% | How closely the wallpaper matches the target Brightness (34%), Warmth (25%), Color (16%), Detail (14%), and Contrast (11%). |
| **Tags** | 25% | How well the wallpaper's tags match the active boost and veto tags. |
| **Palette** | 15% | How closely the wallpaper's colors harmonize with the active theme, music album art, or custom palette. |
| **Taste** | 10% | How much you tend to keep, pin, or skip this wallpaper, artist, or its tags. |

- **Automatic rebalancing**: If a factor isn't active right now (for example, your wallpapers aren't tagged, no palette is active, or you don't have enough history yet), Borealis drops it from the formula and scales the remaining weights to 100%.
- **Sharpness & variety**: `visual_sharpness` (`1.8` by default) widens the gap between great matches and mediocre ones. Borealis then picks randomly from the top candidates (`top_k = 8`) weighted by score, while applying a **Recent** cooldown penalty so the same wallpaper doesn't repeat right away.
- **Custom formula**: Power users can replace the built-in scorer with a custom math expression in `[policy] formula`.

## Output Renderers

Every time a wallpaper is applied, Borealis updates `~/.local/state/borealis/{current.json, current, path.txt}` and invokes your configured renderer directly (without spawning a shell):
- **`auto`**: Uses `caelestia` if `caelestia-shell` is running, otherwise falls back to `awww` → `swww` → `hyprpaper` → `none`.
- **Video safety**: Renderers that only support static images (`awww`, `swww`, `hyprpaper`) automatically skip video files.
