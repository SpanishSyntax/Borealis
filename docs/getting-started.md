# Getting Started

## Installation

### Arch Linux / Generic Linux (`uv` or `pip`)

```bash
uv tool install git+https://github.com/SpanishSyntax/Borealis.git
# or
pip install git+https://github.com/SpanishSyntax/Borealis.git
```

Optional tools detected automatically if installed on your `PATH`:
- `caelestia` (`caelestia-cli` + Caelestia Shell), `awww`, `swww`, or `hyprctl` to set wallpapers
- `ffmpeg` and `ffprobe` to analyze `.mp4`, `.webm`, `.mkv`, and `.mov` video wallpapers
- `playerctl` to react to playing music and album art

## Nix and Home Manager

Add Borealis to your flake inputs:

```nix
inputs.borealis = {
  url = "github:SpanishSyntax/Borealis";
  inputs.nixpkgs.follows = "nixpkgs";
};
```

Enable the Home Manager module (installs `borealis` and a lightweight `systemd --user` timer):

```nix
services.borealis = {
  enable = true;
  target = "auto";      # uses Caelestia Shell if running, otherwise awww
  policy = "adaptive";  # adaptive | mirror | contrary | palette
  interval = "10m";     # how often to check for a new wallpaper
  cooldown = 120;       # seconds before the timer overrides a manual `borealis next`
};
```

## Quick Start

```bash
borealis                    # Open the interactive control center
borealis plugins toggle     # Turn individual plugins on or off
borealis policy             # Choose a mood policy (adaptive, mirror, contrary, palette)
borealis target             # Choose your wallpaper renderer
borealis explain            # See the target look, active signals, and top candidates
borealis apply              # Pick and apply a wallpaper (respects pause, pin, fullscreen, cooldown)
borealis next               # Immediately switch to the next best wallpaper
```
