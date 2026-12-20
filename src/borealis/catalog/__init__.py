"""Wallpaper catalog: perceptual visual feature extraction and SQLite FTS5 storage."""

from borealis.catalog.features import (
    IMAGE_EXTENSIONS,
    VIDEO_EXTENSIONS,
    ImageFeatures,
    analyze_media,
    hex_to_oklab,
    oklab_distance,
    palette_distance,
)
from borealis.catalog.store import CatalogEntry, CatalogStore

__all__ = [
    "IMAGE_EXTENSIONS",
    "VIDEO_EXTENSIONS",
    "ImageFeatures",
    "CatalogEntry",
    "CatalogStore",
    "analyze_media",
    "hex_to_oklab",
    "oklab_distance",
    "palette_distance",
]
