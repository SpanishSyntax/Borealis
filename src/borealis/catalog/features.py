"""Perceptual image & 5-frame film-palette feature extraction using OKLab color space."""

from __future__ import annotations

import math
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

try:
    from PIL import Image

    # Museum-grade scans (e.g. Google Art Project) routinely exceed Pillow's 89MP default cap.
    Image.MAX_IMAGE_PIXELS = 350_000_000
    HAS_PIL = True
except ImportError:  # pragma: no cover - optional fallback
    Image = None  # type: ignore
    HAS_PIL = False

IMAGE_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".bmp",
    ".gif",
    ".tif",
    ".tiff",
    ".avif",
}
VIDEO_EXTENSIONS = {".mp4", ".webm", ".mkv", ".mov"}

VIDEO_SAMPLE_FRAMES = 5
VIDEO_SAMPLE_FRACTIONS = (0.10, 0.30, 0.50, 0.70, 0.90)


@dataclass
class ImageFeatures:
    """Extracted perceptual and geometric properties of a wallpaper asset."""

    media_type: str = "image"
    width: int = 0
    height: int = 0
    aspect_ratio: float = 0.0
    brightness: float = 0.5  # 0.0 (pitch dark) .. 1.0 (blinding bright)
    warmth: float = 0.0  # -1.0 (cool blue/cyan) .. +1.0 (warm amber/red)
    chroma: float = 0.35  # 0.0 (monochrome/muted) .. 1.0 (highly vivid)
    busyness: float = 0.4  # 0.0 (minimalist/flat) .. 1.0 (high edge density)
    contrast: float = 0.4  # 0.0 (flat luminance) .. 1.0 (high chiaroscuro contrast)
    palette: List[str] = field(default_factory=list)


def _srgb_to_linear(c: float) -> float:
    if c <= 0.04045:
        return c / 12.92
    return ((c + 0.055) / 1.055) ** 2.4


def rgb_to_oklab(r: int, g: int, b: int) -> Tuple[float, float, float]:
    """Convert 8-bit sRGB tuple to perceptual OKLab (L in [0,1], a, b)."""
    rl = _srgb_to_linear(r / 255.0)
    gl = _srgb_to_linear(g / 255.0)
    bl = _srgb_to_linear(b / 255.0)

    l_ = 0.4122214708 * rl + 0.5363325363 * gl + 0.0514459929 * bl
    m_ = 0.2119034982 * rl + 0.6806995451 * gl + 0.1073969566 * bl
    s_ = 0.0883024619 * rl + 0.2817188376 * gl + 0.6299787005 * bl

    l_c = math.copysign(abs(l_) ** (1.0 / 3.0), l_)
    m_c = math.copysign(abs(m_) ** (1.0 / 3.0), m_)
    s_c = math.copysign(abs(s_) ** (1.0 / 3.0), s_)

    L = 0.2104542553 * l_c + 0.7936177850 * m_c - 0.0040720468 * s_c
    a = 1.9779984951 * l_c - 2.4285922050 * m_c + 0.4505937099 * s_c
    b_val = 0.0259040371 * l_c + 0.7827717662 * m_c - 0.8086757660 * s_c
    return (L, a, b_val)


def hex_to_oklab(hex_color: str) -> Optional[Tuple[float, float, float]]:
    """Parse '#rrggbb' or 'rrggbb' into OKLab coordinates."""
    h = hex_color.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    if len(h) != 6:
        return None
    try:
        r = int(h[0:2], 16)
        g = int(h[2:4], 16)
        b = int(h[4:6], 16)
    except ValueError:
        return None
    return rgb_to_oklab(r, g, b)


def oklab_distance(
    c1: Tuple[float, float, float], c2: Tuple[float, float, float]
) -> float:
    """Euclidean distance in OKLab space (roughly perceptual Delta-E)."""
    return math.sqrt(
        (c1[0] - c2[0]) ** 2 + (c1[1] - c2[1]) ** 2 + (c1[2] - c2[2]) ** 2
    )


def palette_distance(palette_a: Iterable[str], palette_b: Iterable[str]) -> float:
    """Symmetric minimum-match OKLab distance between two hex color palettes."""
    labs_a = [c for c in (hex_to_oklab(h) for h in palette_a) if c is not None]
    labs_b = [c for c in (hex_to_oklab(h) for h in palette_b) if c is not None]
    if not labs_a or not labs_b:
        return 0.5

    d_b_to_a = sum(min(oklab_distance(cb, ca) for ca in labs_a) for cb in labs_b) / len(
        labs_b
    )
    d_a_to_b = sum(min(oklab_distance(ca, cb) for cb in labs_b) for ca in labs_a) / len(
        labs_a
    )
    return min(1.0, (d_b_to_a + d_a_to_b) * 0.5)


def extract_palette(img: "Image.Image", count: int = 5) -> List[str]:
    """Extract top N representative hex colors via Pillow median-cut quantization."""
    try:
        quantized = img.quantize(colors=count, method=Image.Quantize.MEDIANCUT)
        raw_palette = quantized.getpalette()
        if not raw_palette:
            return []
        color_counts = quantized.getcolors() or []
        color_counts.sort(key=lambda item: item[0], reverse=True)
        hex_colors: List[str] = []
        for _, idx in color_counts[:count]:
            base = idx * 3
            if base + 2 < len(raw_palette):
                r, g, b = raw_palette[base], raw_palette[base + 1], raw_palette[base + 2]
                hex_colors.append(f"#{r:02x}{g:02x}{b:02x}")
        return hex_colors
    except Exception:
        return []


def _analyze_rgb_thumbnail(thumb: "Image.Image") -> Tuple[float, float, float, float, float]:
    """Compute (brightness, warmth, chroma, busyness, contrast) for an RGB thumbnail."""
    if hasattr(thumb, "get_flattened_data"):
        pixels = list(thumb.get_flattened_data())
    else:
        pixels = list(thumb.getdata())
    if not pixels:
        return (0.5, 0.0, 0.35, 0.4, 0.4)

    l_vals: List[float] = []
    warm_sum = 0.0
    chroma_sum = 0.0

    for r, g, b in pixels:
        L, a, b_val = rgb_to_oklab(r, g, b)
        l_vals.append(L)
        chroma_sum += math.sqrt(a * a + b_val * b_val)
        warm_sum += 0.45 * a + 0.85 * b_val

    n = len(pixels)
    mean_l = max(0.0, min(1.0, sum(l_vals) / n))
    mean_chroma = max(0.0, min(1.0, (chroma_sum / n) / 0.22))
    mean_warmth = max(-1.0, min(1.0, (warm_sum / n) / 0.12))

    # OKLab luminance standard deviation -> normalized perceptual contrast / chiaroscuro
    var_l = sum((lv - mean_l) ** 2 for lv in l_vals) / n
    contrast = max(0.0, min(1.0, math.sqrt(var_l) / 0.28))

    grad_sum = 0.0
    w_t, h_t = thumb.size
    for y in range(h_t - 1):
        row_off = y * w_t
        next_off = (y + 1) * w_t
        for x in range(w_t - 1):
            c = l_vals[row_off + x]
            grad_sum += abs(c - l_vals[row_off + x + 1]) + abs(c - l_vals[next_off + x])
    mean_grad = grad_sum / max(1, (w_t - 1) * (h_t - 1) * 2)
    busyness = max(0.0, min(1.0, mean_grad / 0.14))

    return (mean_l, mean_warmth, mean_chroma, busyness, contrast)


def _merge_frame_thumbnails(
    thumbs: Sequence["Image.Image"],
    media_type: str,
    width: int,
    height: int,
) -> ImageFeatures:
    """Average OKLab metrics across N frames and build a filmstrip signature palette."""
    aspect = round(width / height, 4) if height > 0 else 0.0
    if not thumbs:
        return ImageFeatures(
            media_type=media_type, width=width, height=height, aspect_ratio=aspect
        )

    metrics = [_analyze_rgb_thumbnail(t) for t in thumbs]
    count = len(metrics)
    avg_bright = sum(m[0] for m in metrics) / count
    avg_warmth = sum(m[1] for m in metrics) / count
    avg_chroma = sum(m[2] for m in metrics) / count
    avg_busy = sum(m[3] for m in metrics) / count
    avg_contrast = sum(m[4] for m in metrics) / count

    # Stitch all sampled frames into a filmstrip for classic movie-palette quantization
    if len(thumbs) == 1:
        composite = thumbs[0]
    else:
        tw, th = thumbs[0].size
        composite = Image.new("RGB", (tw * len(thumbs), th))
        for idx, t in enumerate(thumbs):
            composite.paste(t, (idx * tw, 0))

    palette = extract_palette(composite, count=5)
    return ImageFeatures(
        media_type=media_type,
        width=width,
        height=height,
        aspect_ratio=aspect,
        brightness=round(avg_bright, 4),
        warmth=round(avg_warmth, 4),
        chroma=round(avg_chroma, 4),
        busyness=round(avg_busy, 4),
        contrast=round(avg_contrast, 4),
        palette=palette,
    )


def _probe_video(path: Path) -> Tuple[int, int, float]:
    """Query video (width, height, duration_sec) via ffprobe."""
    if not shutil.which("ffprobe"):
        return (0, 0, 0.0)
    try:
        out = subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height:format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=0",
                str(path),
            ],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5.0,
        )
        width, height, duration = 0, 0, 0.0
        for line in out.splitlines():
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.strip()
            if k == "width" and v.isdigit():
                width = int(v)
            elif k == "height" and v.isdigit():
                height = int(v)
            elif k == "duration":
                try:
                    duration = float(v)
                except ValueError:
                    pass
        return (width, height, duration)
    except Exception:
        return (0, 0, 0.0)


def _analyze_video(path: Path) -> ImageFeatures:
    """Sample 5 evenly spaced frames across a video to compute its film-palette signature."""
    width, height, duration = _probe_video(path)
    aspect = round(width / height, 4) if height > 0 else 0.0

    if not HAS_PIL or not shutil.which("ffmpeg") or not path.is_file():
        return ImageFeatures(
            media_type="video", width=width, height=height, aspect_ratio=aspect
        )

    thumbs: List["Image.Image"] = []
    try:
        with tempfile.TemporaryDirectory(prefix="borealis_vid_") as tmpdir:
            tmp = Path(tmpdir)
            frame_paths: List[Path] = []

            if duration >= 1.0:
                # Fast input-seeking at 10%, 30%, 50%, 70%, 90% avoids black fade-in frames
                for i, frac in enumerate(VIDEO_SAMPLE_FRACTIONS):
                    ts = max(0.0, duration * frac)
                    out_png = tmp / f"frame_{i}.png"
                    res = subprocess.run(
                        [
                            "ffmpeg",
                            "-v",
                            "error",
                            "-y",
                            "-ss",
                            f"{ts:.3f}",
                            "-i",
                            str(path),
                            "-frames:v",
                            "1",
                            "-vf",
                            "scale=64:-2",
                            str(out_png),
                        ],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=6.0,
                    )
                    if res.returncode == 0 and out_png.is_file():
                        frame_paths.append(out_png)

            # Fallback for very short clips or containers without duration metadata
            if not frame_paths:
                pattern = str(tmp / "seq_%02d.png")
                subprocess.run(
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-y",
                        "-i",
                        str(path),
                        "-vf",
                        "scale=64:-2",
                        "-frames:v",
                        str(VIDEO_SAMPLE_FRAMES),
                        pattern,
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=8.0,
                )
                frame_paths = sorted(tmp.glob("seq_*.png"))

            for fp in frame_paths:
                try:
                    with Image.open(fp) as fimg:
                        if width == 0 or height == 0:
                            width, height = fimg.size
                        thumbs.append(
                            fimg.convert("RGB").resize((48, 48), Image.Resampling.BILINEAR)
                        )
                except Exception:
                    continue
    except Exception:
        pass

    return _merge_frame_thumbnails(thumbs, media_type="video", width=width, height=height)


def analyze_media(path: Path) -> ImageFeatures:
    """Compute perceptual visual features for an image, animated GIF, or video."""
    ext = path.suffix.lower()
    if ext in VIDEO_EXTENSIONS:
        return _analyze_video(path)

    if not HAS_PIL or not path.is_file():
        return ImageFeatures(media_type="image")

    try:
        with Image.open(path) as img:
            width, height = img.size
            n_frames = getattr(img, "n_frames", 1)

            if n_frames and n_frames > 1:
                # Sample up to 5 evenly spaced frames for animated GIF/WebP
                sample_indices = sorted(
                    {
                        min(n_frames - 1, max(0, int(round(f * (n_frames - 1)))))
                        for f in VIDEO_SAMPLE_FRACTIONS
                    }
                )
                thumbs: List["Image.Image"] = []
                for idx in sample_indices:
                    try:
                        img.seek(idx)
                        thumbs.append(
                            img.convert("RGB").resize((48, 48), Image.Resampling.BILINEAR)
                        )
                    except EOFError:
                        break
                if thumbs:
                    return _merge_frame_thumbnails(
                        thumbs, media_type="image", width=width, height=height
                    )

            # Single-frame static image: DCT subsampled JPEG decoding for massive artwork
            try:
                img.draft("RGB", (256, 256))
            except Exception:
                pass

            thumb = img.convert("RGB").resize((96, 96), Image.Resampling.BILINEAR)
            return _merge_frame_thumbnails(
                [thumb], media_type="image", width=width, height=height
            )
    except Exception:
        return ImageFeatures(media_type="image")
