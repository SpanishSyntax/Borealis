"""Tests for OKLab visual feature extraction and SQLite + FTS5 catalog."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from borealis.catalog.features import analyze_media, palette_distance
from borealis.catalog.store import CatalogStore


def _make_png(path: Path, color: tuple[int, int, int], size: tuple[int, int] = (160, 90)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", size, color=color)
    img.save(path, "PNG")
    return path


def test_oklab_feature_extraction(tmp_path: Path):
    dark_blue = _make_png(tmp_path / "dark_blue.png", (15, 25, 60))
    warm_gold = _make_png(tmp_path / "warm_gold.png", (235, 165, 55))

    f_dark = analyze_media(dark_blue)
    f_warm = analyze_media(warm_gold)

    assert f_dark.width == 160 and f_dark.height == 90
    assert f_dark.brightness < 0.30
    assert f_dark.warmth < 0.0
    assert f_warm.brightness > 0.65
    assert f_warm.warmth > 0.3
    assert len(f_warm.palette) >= 1
    assert palette_distance(f_dark.palette, f_warm.palette) > 0.2


def test_catalog_sync_fts_sidecar_and_history(tmp_path: Path):
    wp_dir = tmp_path / "walls"
    # Verify bracketed dimensions like [3840x2160] are NOT polluted into tags
    img1 = _make_png(wp_dir / "night" / "starry_night [3840x2160].png", (10, 15, 35))
    img2 = _make_png(wp_dir / "cozy" / "amber_cabin.png", (210, 130, 60))

    # Sidecar metadata (fetcher Iceberg contract)
    Path(f"{img2}.json").write_text(
        json.dumps({"tags": ["cabin", "fireplace"], "artist": "Caspar", "source": "wallhaven"}),
        encoding="utf-8",
    )

    store = CatalogStore(db_path=tmp_path / "catalog.db")
    try:
        stats = store.sync([wp_dir])
        assert stats["added"] == 2
        assert stats["total"] == 2

        entry1 = store.get_entry(img1)
        assert entry1 is not None
        assert "3840x2160" not in entry1.tags
        assert "night" in entry1.tags

        # Incremental sync should skip unchanged files
        stats2 = store.sync([wp_dir])
        assert stats2["added"] == 0
        assert stats2["unchanged"] == 2

        # FTS5 search across tags, artist, and source
        res_artist = store.search("Caspar")
        assert len(res_artist) == 1
        assert res_artist[0].path == img2.resolve()
        assert "fireplace" in res_artist[0].tags
        assert res_artist[0].source == "wallhaven"

        res_tag = store.search("night")
        assert len(res_tag) == 1
        assert res_tag[0].path == img1.resolve()

        # History & previous lookup
        store.mark_shown(img1, mood="night", policy="adaptive", score=0.9)
        store.mark_shown(img2, mood="cozy", policy="contrary", score=0.85)
        prev = store.get_previous_path(current_path=img2)
        assert prev == img1.resolve()

        # Persistent signal cache
        store.set_signal_cache("location", 12345.0, {"latitude": 52.0, "longitude": 4.35})
        cached = store.get_signal_cache("location")
        assert cached is not None
        assert cached[0] == 12345.0
        assert cached[1]["latitude"] == 52.0
    finally:
        store.close()
