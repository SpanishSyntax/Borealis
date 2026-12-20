# Getting Started

## Installation

### Arch Linux / Generic Linux (pip / uv)

```bash
uv tool install git+https://github.com/SpanishSyntax/Borealis.git
# or
pip install git+https://github.com/SpanishSyntax/Borealis.git
```

Optional runtime tools detected automatically on `PATH`:
- `caelestia` (`caelestia-cli` + Caelestia Shell) or `awww` / `swww` / `hyprctl`
- `ffmpeg` & `ffprobe` (for 5-frame film-palette analysis of `.mp4`/`.webm` video wallpapers)
- `playerctl` (for the `music` MPRIS plugin)

## Nix & Home Manager Setup

Add Borealis to your flake inputs:

```nix
inputs.borealis = {
  url = "github:SpanishSyntax/Borealis";
  inputs.nixpkgs.follows = "nixpkgs";
};
```

Enable the Home Manager module (installs `borealis` and a zero-idle-RAM `systemd --user` timer):

```nix
services.borealis = {
  enable = true;
  target = "auto";      # uses Caelestia Shell if running, else awww
  policy = "adaptive";  # adaptive | mirror | contrary | palette
  interval = "10m";     # systemd timer cadence
  cooldown = 120;       # seconds before timer overrides a manual `borealis next`
};
```

## Quick Start

```bash
borealis                    # Live telemetry dashboard
borealis plugins toggle     # Interactively enable/disable plugins (Prism UI)
borealis policy             # Pick selection policy (adaptive/mirror/contrary/palette)
borealis target             # Pick output target (auto/caelestia/awww/...)
borealis explain            # Inspect target vector, bounds, and top-N scores
borealis apply              # Smart rotation step (respects pause, pin, fullscreen, cooldown)
borealis next               # Immediately switch to next wallpaper
```
