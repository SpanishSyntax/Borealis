"""SQLite + FTS5 wallpaper catalog, history log, and persistent signal cache."""

from __future__ import annotations

import collections
import hashlib
import json
import os
import re
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from borealis.catalog.features import (
    IMAGE_EXTENSIONS,
    VIDEO_EXTENSIONS,
    analyze_media,
)

try:
    import tomllib
except ImportError:  # pragma: no cover
    import tomli as tomllib  # type: ignore


def default_catalog_path() -> Path:
    xdg_data = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg_data) if xdg_data else (Path.home() / ".local" / "share")
    return base / "borealis" / "catalog.db"


@dataclass
class CatalogEntry:
    """Single indexed wallpaper record from SQLite."""

    path: Path
    content_hash: str
    media_type: str
    width: int
    height: int
    aspect_ratio: float
    brightness: float
    warmth: float
    chroma: float
    busyness: float
    palette: List[str] = field(default_factory=list)
    tags: Set[str] = field(default_factory=set)
    weight: float = 1.0
    pinned: bool = False
    excluded: bool = False
    source: str = "local"
    artist: str = ""
    last_shown_at: float = 0.0
    show_count: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)

    def matches(self, target_tags: Set[str]) -> bool:
        return bool(self.tags.intersection({t.lower() for t in target_tags}))


def _fast_file_hash(path: Path, size_bytes: int) -> str:
    """Fast content fingerprint using head/tail chunks + size for large media."""
    h = hashlib.blake2b(digest_size=16)
    h.update(str(size_bytes).encode("ascii"))
    try:
        with open(path, "rb") as f:
            head = f.read(65536)
            h.update(head)
            if size_bytes > 131072:
                f.seek(max(0, size_bytes - 65536))
                h.update(f.read(65536))
    except OSError:
        h.update(str(path).encode("utf-8", errors="ignore"))
    return h.hexdigest()


class CatalogStore:
    """Persistent SQLite + FTS5 store for wallpapers, history, and sensor cache."""

    def __init__(self, db_path: Optional[Path | str] = None) -> None:
        if db_path == ":memory:":
            self.db_path: Path | str = ":memory:"
        else:
            p = Path(db_path).expanduser() if db_path else default_catalog_path()
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                self.db_path = p
            except OSError:
                self.db_path = ":memory:"

        self._conn = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,
            timeout=10.0,
        )
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass

    def _init_schema(self) -> None:
        cur = self._conn.cursor()
        cur.executescript(
            """
            PRAGMA journal_mode = WAL;
            PRAGMA synchronous = NORMAL;

            CREATE TABLE IF NOT EXISTS wallpapers (
                path TEXT PRIMARY KEY,
                content_hash TEXT NOT NULL,
                mtime REAL NOT NULL,
                size_bytes INTEGER NOT NULL,
                media_type TEXT NOT NULL DEFAULT 'image',
                width INTEGER NOT NULL DEFAULT 0,
                height INTEGER NOT NULL DEFAULT 0,
                aspect_ratio REAL NOT NULL DEFAULT 0.0,
                brightness REAL NOT NULL DEFAULT 0.5,
                warmth REAL NOT NULL DEFAULT 0.0,
                chroma REAL NOT NULL DEFAULT 0.35,
                busyness REAL NOT NULL DEFAULT 0.4,
                palette_json TEXT NOT NULL DEFAULT '[]',
                tags_json TEXT NOT NULL DEFAULT '[]',
                weight REAL NOT NULL DEFAULT 1.0,
                pinned INTEGER NOT NULL DEFAULT 0,
                excluded INTEGER NOT NULL DEFAULT 0,
                source TEXT NOT NULL DEFAULT 'local',
                artist TEXT NOT NULL DEFAULT '',
                last_shown_at REAL NOT NULL DEFAULT 0.0,
                show_count INTEGER NOT NULL DEFAULT 0,
                metadata_json TEXT NOT NULL DEFAULT '{}'
            );

            CREATE VIRTUAL TABLE IF NOT EXISTS wallpapers_fts USING fts5(
                path UNINDEXED,
                tags,
                filename,
                artist,
                source
            );

            CREATE TABLE IF NOT EXISTS history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                path TEXT NOT NULL,
                mood TEXT NOT NULL DEFAULT '',
                policy TEXT NOT NULL DEFAULT '',
                score REAL NOT NULL DEFAULT 0.0,
                shown_at REAL NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_history_shown_at ON history(shown_at DESC);

            CREATE TABLE IF NOT EXISTS signal_cache (
                plugin TEXT PRIMARY KEY,
                fetched_at REAL NOT NULL,
                payload_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS kv_state (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL
            );
            """
        )
        self._conn.commit()

    def _row_to_entry(self, row: sqlite3.Row) -> CatalogEntry:
        try:
            palette = json.loads(row["palette_json"] or "[]")
        except Exception:
            palette = []
        try:
            tags = {str(t).lower() for t in json.loads(row["tags_json"] or "[]")}
        except Exception:
            tags = set()
        try:
            metadata = json.loads(row["metadata_json"] or "{}")
        except Exception:
            metadata = {}

        return CatalogEntry(
            path=Path(row["path"]),
            content_hash=row["content_hash"],
            media_type=row["media_type"],
            width=int(row["width"]),
            height=int(row["height"]),
            aspect_ratio=float(row["aspect_ratio"]),
            brightness=float(row["brightness"]),
            warmth=float(row["warmth"]),
            chroma=float(row["chroma"]),
            busyness=float(row["busyness"]),
            palette=palette,
            tags=tags,
            weight=float(row["weight"]),
            pinned=bool(row["pinned"]),
            excluded=bool(row["excluded"]),
            source=row["source"] or "local",
            artist=row["artist"] or "",
            last_shown_at=float(row["last_shown_at"]),
            show_count=int(row["show_count"]),
            metadata=metadata,
        )

    def _load_manifest(self, root_dir: Path) -> Dict[str, Dict[str, Any]]:
        manifest_meta: Dict[str, Dict[str, Any]] = {}
        for manifest_name in ("wallpapers.toml", "manifest.toml"):
            m_path = root_dir / manifest_name
            if m_path.is_file():
                try:
                    with open(m_path, "rb") as f:
                        data = tomllib.load(f)
                        for entry in data.get("wallpaper", []):
                            if isinstance(entry, dict) and "file" in entry:
                                manifest_meta[entry["file"]] = entry
                except Exception:
                    pass
                break
        return manifest_meta

    def _load_sidecar(self, media_path: Path) -> Dict[str, Any]:
        """Load optional per-file JSON sidecar (<file>.json or <stem>.borealis.json)."""
        for cand in (
            Path(f"{media_path}.json"),
            media_path.with_suffix(".borealis.json"),
        ):
            if cand.is_file():
                try:
                    data = json.loads(cand.read_text(encoding="utf-8"))
                    if isinstance(data, dict):
                        return data
                except Exception:
                    pass
        return {}

    def sync(
        self,
        root_dirs: Sequence[Path],
        include_videos: bool = False,
        force_reanalyze: bool = False,
    ) -> Dict[str, int]:
        """Incrementally index wallpapers from root_dirs into SQLite + FTS5."""
        allowed_exts = set(IMAGE_EXTENSIONS)
        if include_videos:
            allowed_exts |= VIDEO_EXTENSIONS

        cur = self._conn.cursor()
        existing_meta: Dict[str, Tuple[float, int]] = {
            row["path"]: (float(row["mtime"]), int(row["size_bytes"]))
            for row in cur.execute("SELECT path, mtime, size_bytes FROM wallpapers")
        }

        seen_paths: Set[str] = set()
        added = 0
        updated = 0
        unchanged = 0

        for raw_root in root_dirs:
            root_dir = Path(raw_root).expanduser().resolve()
            if not root_dir.exists() or not root_dir.is_dir():
                continue

            manifest_meta = self._load_manifest(root_dir)

            for p in root_dir.rglob("*"):
                if not p.is_file() or p.suffix.lower() not in allowed_exts:
                    continue

                resolved = p.resolve()
                path_str = str(resolved)
                if path_str in seen_paths:
                    continue
                seen_paths.add(path_str)

                try:
                    st = resolved.stat()
                except OSError:
                    continue

                prev = existing_meta.get(path_str)
                if (
                    not force_reanalyze
                    and prev is not None
                    and abs(prev[0] - st.st_mtime) < 1e-6
                    and prev[1] == st.st_size
                ):
                    unchanged += 1
                    continue

                # Gather tags from clean metadata sources: folder path, manifest, and JSON sidecar
                tags: Set[str] = set()
                rel_path = p.relative_to(root_dir)
                if len(rel_path.parts) > 1:
                    for part in rel_path.parts[:-1]:
                        tags.add(part.lower())

                weight = 1.0
                source = "local"
                artist = ""
                extra_meta: Dict[str, Any] = {}

                meta = manifest_meta.get(p.name) or manifest_meta.get(str(rel_path))
                if meta:
                    for t in meta.get("tags", []):
                        if str(t).strip():
                            tags.add(str(t).strip().lower())
                    weight = float(meta.get("weight", weight))
                    source = str(meta.get("source", source))
                    artist = str(meta.get("artist", artist))

                sidecar = self._load_sidecar(resolved)
                if sidecar:
                    for t in sidecar.get("tags", []):
                        if str(t).strip():
                            tags.add(str(t).strip().lower())
                    weight = float(sidecar.get("weight", weight))
                    source = str(sidecar.get("source", source))
                    artist = str(sidecar.get("artist", artist))
                    extra_meta = {
                        k: v
                        for k, v in sidecar.items()
                        if k not in ("tags", "weight", "source", "artist")
                    }

                if not tags:
                    tags.add("general")

                features = analyze_media(resolved)
                content_hash = _fast_file_hash(resolved, st.st_size)

                # Preserve user state if updating an existing path
                cur.execute(
                    """
                    INSERT INTO wallpapers (
                        path, content_hash, mtime, size_bytes, media_type,
                        width, height, aspect_ratio, brightness, warmth,
                        chroma, busyness, palette_json, tags_json, weight,
                        source, artist, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(path) DO UPDATE SET
                        content_hash = excluded.content_hash,
                        mtime = excluded.mtime,
                        size_bytes = excluded.size_bytes,
                        media_type = excluded.media_type,
                        width = excluded.width,
                        height = excluded.height,
                        aspect_ratio = excluded.aspect_ratio,
                        brightness = excluded.brightness,
                        warmth = excluded.warmth,
                        chroma = excluded.chroma,
                        busyness = excluded.busyness,
                        palette_json = excluded.palette_json,
                        tags_json = excluded.tags_json,
                        weight = excluded.weight,
                        source = excluded.source,
                        artist = excluded.artist,
                        metadata_json = excluded.metadata_json
                    """,
                    (
                        path_str,
                        content_hash,
                        st.st_mtime,
                        st.st_size,
                        features.media_type,
                        features.width,
                        features.height,
                        features.aspect_ratio,
                        features.brightness,
                        features.warmth,
                        features.chroma,
                        features.busyness,
                        json.dumps(features.palette),
                        json.dumps(sorted(tags)),
                        weight,
                        source,
                        artist,
                        json.dumps(extra_meta),
                    ),
                )

                cur.execute("DELETE FROM wallpapers_fts WHERE path = ?", (path_str,))
                cur.execute(
                    "INSERT INTO wallpapers_fts (path, tags, filename, artist, source) VALUES (?, ?, ?, ?, ?)",
                    (
                        path_str,
                        " ".join(sorted(tags)),
                        resolved.stem.replace("_", " ").replace("-", " "),
                        artist,
                        source,
                    ),
                )

                if prev is None:
                    added += 1
                else:
                    updated += 1

        # Prune entries no longer present in the configured root_dirs
        stale = set(existing_meta.keys()) - seen_paths
        removed = 0
        for stale_path in stale:
            cur.execute("DELETE FROM wallpapers WHERE path = ?", (stale_path,))
            cur.execute("DELETE FROM wallpapers_fts WHERE path = ?", (stale_path,))
            removed += 1

        self._conn.commit()
        return {
            "added": added,
            "updated": updated,
            "unchanged": unchanged,
            "removed": removed,
            "total": len(seen_paths),
        }

    def list_entries(self, include_excluded: bool = False) -> List[CatalogEntry]:
        sql = "SELECT * FROM wallpapers"
        if not include_excluded:
            sql += " WHERE excluded = 0"
        rows = self._conn.execute(sql).fetchall()
        return [self._row_to_entry(r) for r in rows]

    def get_entry(self, path: Path | str) -> Optional[CatalogEntry]:
        p = str(Path(path).expanduser().resolve())
        row = self._conn.execute(
            "SELECT * FROM wallpapers WHERE path = ?", (p,)
        ).fetchone()
        return self._row_to_entry(row) if row else None

    def search(self, query: str, limit: int = 25) -> List[CatalogEntry]:
        """Full-text search across tags, filename, artist, and source via FTS5."""
        q = query.strip()
        if not q:
            return self.list_entries()[:limit]

        # Escape FTS5 special characters into clean prefix token query
        tokens = [re.sub(r"[^a-zA-Z0-9_]", "", tok) for tok in q.split()]
        tokens = [t for t in tokens if t]
        if not tokens:
            return []

        fts_query = " ".join(f"{t}*" for t in tokens)
        try:
            rows = self._conn.execute(
                """
                SELECT w.* FROM wallpapers w
                JOIN wallpapers_fts f ON w.path = f.path
                WHERE wallpapers_fts MATCH ? AND w.excluded = 0
                ORDER BY bm25(wallpapers_fts)
                LIMIT ?
                """,
                (fts_query, limit),
            ).fetchall()
            return [self._row_to_entry(r) for r in rows]
        except sqlite3.OperationalError:
            like = f"%{q.lower()}%"
            rows = self._conn.execute(
                """
                SELECT * FROM wallpapers
                WHERE excluded = 0 AND (lower(path) LIKE ? OR lower(tags_json) LIKE ? OR lower(artist) LIKE ?)
                LIMIT ?
                """,
                (like, like, like, limit),
            ).fetchall()
            return [self._row_to_entry(r) for r in rows]

    def get_tag_counts(self) -> Dict[str, int]:
        counts: collections.Counter[str] = collections.Counter()
        for entry in self.list_entries():
            for tag in entry.tags:
                counts[tag] += 1
        return dict(counts.most_common())

    def mark_shown(
        self,
        path: Path | str,
        mood: str = "",
        policy: str = "",
        score: float = 0.0,
    ) -> None:
        now = time.time()
        p = str(Path(path).expanduser().resolve())
        cur = self._conn.cursor()
        cur.execute(
            "UPDATE wallpapers SET last_shown_at = ?, show_count = show_count + 1 WHERE path = ?",
            (now, p),
        )
        cur.execute(
            "INSERT INTO history (path, mood, policy, score, shown_at) VALUES (?, ?, ?, ?, ?)",
            (p, mood, policy, score, now),
        )
        # Keep history bounded to latest 500 entries
        cur.execute(
            "DELETE FROM history WHERE id NOT IN (SELECT id FROM history ORDER BY id DESC LIMIT 500)"
        )
        self._conn.commit()

    def recent_history(self, limit: int = 20) -> List[Dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT path, mood, policy, score, shown_at FROM history ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_previous_path(self, current_path: Optional[Path | str] = None) -> Optional[Path]:
        """Return the most recent wallpaper in history different from current_path."""
        cur_str = str(Path(current_path).expanduser().resolve()) if current_path else None
        rows = self._conn.execute(
            "SELECT path FROM history ORDER BY id DESC LIMIT 30"
        ).fetchall()
        for r in rows:
            p = r["path"]
            if cur_str and p == cur_str:
                continue
            cand = Path(p)
            if cand.is_file():
                return cand
        return None

    # --- Persistent signal cache ---

    def get_signal_cache(self, plugin_name: str) -> Optional[Tuple[float, Dict[str, Any]]]:
        row = self._conn.execute(
            "SELECT fetched_at, payload_json FROM signal_cache WHERE plugin = ?",
            (plugin_name,),
        ).fetchone()
        if not row:
            return None
        try:
            return float(row["fetched_at"]), json.loads(row["payload_json"])
        except Exception:
            return None

    def set_signal_cache(
        self, plugin_name: str, fetched_at: float, payload: Dict[str, Any]
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO signal_cache (plugin, fetched_at, payload_json)
            VALUES (?, ?, ?)
            ON CONFLICT(plugin) DO UPDATE SET
                fetched_at = excluded.fetched_at,
                payload_json = excluded.payload_json
            """,
            (plugin_name, fetched_at, json.dumps(payload)),
        )
        self._conn.commit()

    # --- Persistent key-value state (pause, pin, read-only Nix fallback overrides) ---

    def get_state(self, key: str, default: Any = None) -> Any:
        row = self._conn.execute(
            "SELECT value_json FROM kv_state WHERE key = ?", (key,)
        ).fetchone()
        if not row:
            return default
        try:
            return json.loads(row["value_json"])
        except Exception:
            return default

    def set_state(self, key: str, value: Any) -> None:
        self._conn.execute(
            """
            INSERT INTO kv_state (key, value_json)
            VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json
            """,
            (key, json.dumps(value)),
        )
        self._conn.commit()
