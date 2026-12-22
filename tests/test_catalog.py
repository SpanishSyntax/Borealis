"""Tests for OKLab visual feature extraction, SQLite + FTS5 catalog, and hash-keyed multi-axis tags."""

from __future__ import annotations

import json
import shutil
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


def test_catalog_sync_fts_and_sidecar_ignore_folder_and_filename_tags(tmp_path: Path):
    wp_dir = tmp_path / "walls"
    img1 = _make_png(wp_dir / "4k_downloads" / "starry_night [3840x2160].png", (10, 15, 35))
    img2 = _make_png(wp_dir / "random" / "amber_cabin.png", (210, 130, 60))

    # Sidecar metadata (fetcher Iceberg contract)
    Path(f"{img2}.json").write_text(
        json.dumps({"tags": ["subject:cabin", "weather:rain"], "artist": "Caspar", "source": "wallhaven"}),
        encoding="utf-8",
    )

    store = CatalogStore(db_path=tmp_path / "catalog.db")
    try:
        # Folder names and bracketed filename fragments never pollute tags
        stats = store.sync([wp_dir])
        assert stats["added"] == 2
        assert stats["total"] == 2

        entry1 = store.get_entry(img1)
        assert entry1 is not None
        assert "4k_downloads" not in entry1.tags
        assert "3840x2160" not in entry1.tags
        assert entry1.tags == set()

        # Incremental sync skips unchanged files
        stats2 = store.sync([wp_dir])
        assert stats2["added"] == 0
        assert stats2["unchanged"] == 2

        # FTS5 search across artist and axis:value tags
        res_artist = store.search("Caspar")
        assert len(res_artist) == 1
        assert res_artist[0].path == img2.resolve()

        res_axis = store.search("weather:rain")
        assert len(res_axis) == 1
        assert res_axis[0].path == img2.resolve()

        # History & previous lookup
        store.mark_shown(img1, mood="night", policy="adaptive", score=0.9)
        store.mark_shown(img2, mood="cozy", policy="contrary", score=0.85)
        assert store.get_previous_path(current_path=img2) == img1.resolve()

        # Persistent signal cache
        store.set_signal_cache("location", 12345.0, {"latitude": 52.0, "longitude": 4.35})
        cached = store.get_signal_cache("location")
        assert cached is not None and cached[1]["latitude"] == 52.0
    finally:
        store.close()


def test_multidimensional_tags_survive_file_move_and_export_import(tmp_path: Path):
    wp_dir = tmp_path / "walls"
    img = _make_png(wp_dir / "cabin.png", (180, 120, 60))

    store = CatalogStore(db_path=tmp_path / "cat.db")
    try:
        store.sync([wp_dir])
        # Add multi-axis tags
        updated = store.update_tags(
            img,
            add=["mood:cozy", "mood:warm", "weather:rain", "style:painting"],
            weight=1.8,
        )
        assert updated is not None
        assert {"mood:cozy", "mood:warm", "weather:rain", "style:painting"} <= updated.tags
        assert updated.weight == 1.8

        # Clear a single category (axis)
        after_axis = store.update_tags(img, clear_axes=["mood"])
        assert after_axis is not None
        assert "mood:cozy" not in after_axis.tags
        assert "mood:warm" not in after_axis.tags
        assert "weather:rain" in after_axis.tags
        assert "style:painting" in after_axis.tags

        # Move & rename the file -> tags MUST follow via content_hash!
        moved = wp_dir / "nested" / "renamed_cabin.png"
        moved.parent.mkdir(parents=True)
        shutil.move(str(img), str(moved))
        store.sync([wp_dir])
        moved_entry = store.get_entry(moved)
        assert moved_entry is not None
        assert "weather:rain" in moved_entry.tags
        assert "style:painting" in moved_entry.tags
        assert moved_entry.weight == 1.8

        # Export & import into a brand-new SQLite database
        exported = store.export_annotations()
        assert len(exported["items"]) == 1

        store2 = CatalogStore(db_path=tmp_path / "cat2.db")
        try:
            store2.sync([wp_dir])
            imported_n = store2.import_annotations(exported)
            assert imported_n == 1
            re_entry = store2.get_entry(moved)
            assert re_entry is not None
            assert "weather:rain" in re_entry.tags
            assert re_entry.weight == 1.8

            # Clear ALL tags
            cleared = store2.update_tags(moved, clear_all=True)
            assert cleared is not None
            assert cleared.tags == set()
        finally:
            store2.close()
    finally:
        store.close()


def test_catalog_sync_follows_symlinked_directories(tmp_path: Path):
    external = tmp_path / "external_pack"
    img = _make_png(external / "fjord.png", (40, 80, 120))
    wp_dir = tmp_path / "walls"
    wp_dir.mkdir()
    (wp_dir / "linked_pack").symlink_to(external)

    store = CatalogStore(db_path=tmp_path / "sym.db")
    try:
        stats = store.sync([wp_dir])
        assert stats["total"] == 1
        assert store.get_entry(img) is not None
    finally:
        store.close()


def test_folder_manifest_loads_and_reloads_on_mtime_change(tmp_path: Path):
    import os

    wp_dir = tmp_path / "collection"
    img_root = _make_png(wp_dir / "fjord.png", (40, 80, 120))
    img_nested = _make_png(wp_dir / "night" / "lantern.png", (190, 120, 45))

    manifest = wp_dir / "wallpapers.toml"
    manifest.write_text(
        """
[[wallpaper]]
file = "fjord.png"
artist = "Bierstadt"
tags = ["subject:mountain", "mood:calm"]
weight = 1.4

[[wallpaper]]
file = "night/lantern.png"
artist = "Hiroshige"
tags = ["time:night", "mood:cozy"]
weight = 1.6
""".strip()
        + "\n",
        encoding="utf-8",
    )

    store = CatalogStore(db_path=tmp_path / "manifest.db")
    try:
        stats = store.sync([wp_dir])
        assert stats["added"] == 2

        e1 = store.get_entry(img_root)
        e2 = store.get_entry(img_nested)
        assert e1 is not None and e2 is not None
        assert {"subject:mountain", "mood:calm"} <= e1.tags
        assert e1.artist == "Bierstadt"
        assert e1.weight == 1.4
        assert {"time:night", "mood:cozy"} <= e2.tags
        assert e2.artist == "Hiroshige"
        assert len(store.search("Bierstadt")) == 1

        # Edit manifest and bump mtime -> sync auto-reloads without force_reanalyze
        manifest.write_text(
            """
[[wallpaper]]
file = "fjord.png"
artist = "Turner"
tags = ["subject:sea", "weather:storm"]
weight = 1.9

[[wallpaper]]
file = "night/lantern.png"
artist = "Hiroshige"
tags = ["time:night", "mood:cozy"]
weight = 1.6
""".strip()
            + "\n",
            encoding="utf-8",
        )
        new_mtime = manifest.stat().st_mtime + 10.0
        os.utime(manifest, (new_mtime, new_mtime))

        stats2 = store.sync([wp_dir])
        assert stats2["updated"] >= 1
        e1_updated = store.get_entry(img_root)
        assert e1_updated is not None
        assert {"subject:sea", "weather:storm"} <= e1_updated.tags
        assert e1_updated.artist == "Turner"
        assert e1_updated.weight == 1.9
        assert len(store.search("Turner")) == 1
    finally:
        store.close()
