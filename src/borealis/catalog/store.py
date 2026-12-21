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
    contrast: float = 0.4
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
                contrast REAL NOT NULL DEFAULT 0.4,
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

            CREATE TABLE IF NOT EXISTS item_annotations (
                content_hash TEXT PRIMARY KEY,
                tags_json TEXT NOT NULL DEFAULT '[]',
                weight REAL,
                artist TEXT,
                source TEXT
            );
            """
        )
        # Idempotent migration for existing catalog.db files created before contrast was added
        cols = {
            row["name"]
            for row in cur.execute("PRAGMA table_info(wallpapers)").fetchall()
        }
        if "contrast" not in cols:
            cur.execute(
                "ALTER TABLE wallpapers ADD COLUMN contrast REAL NOT NULL DEFAULT 0.4"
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
            contrast=float(row["contrast"]) if "contrast" in row.keys() else 0.4,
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

    def _load_manifest(self, root_dir: Path) -> Tuple[Dict[str, Dict[str, Any]], float]:
        manifest_meta: Dict[str, Dict[str, Any]] = {}
        manifest_mtime = 0.0
        for manifest_name in ("wallpapers.toml", "manifest.toml"):
            m_path = root_dir / manifest_name
            if m_path.is_file():
                try:
                    manifest_mtime = float(m_path.stat().st_mtime)
                    with open(m_path, "rb") as f:
                        data = tomllib.load(f)
                        for entry in data.get("wallpaper", []):
                            if isinstance(entry, dict) and "file" in entry:
                                manifest_meta[entry["file"]] = entry
                except Exception:
                    pass
                break
        return manifest_meta, manifest_mtime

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

    @staticmethod
    def _iter_media_files(root_dir: Path, allowed_exts: Set[str]) -> List[Path]:
        """Recursively yield media files under root_dir, following symlinked directories safely."""
        found: List[Path] = []
        visited_dirs: Set[Tuple[int, int]] = set()
        for dirpath, dirnames, filenames in os.walk(root_dir, followlinks=True):
            try:
                dst = os.stat(dirpath)
                key = (dst.st_dev, dst.st_ino)
            except OSError:
                dirnames[:] = []
                continue
            if key in visited_dirs:
                dirnames[:] = []
                continue
            visited_dirs.add(key)
            for fname in filenames:
                p = Path(dirpath) / fname
                if p.suffix.lower() in allowed_exts and p.is_file():
                    found.append(p)
        return found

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
        existing_meta: Dict[str, Tuple[float, int, str]] = {
            row["path"]: (float(row["mtime"]), int(row["size_bytes"]), str(row["content_hash"]))
            for row in cur.execute("SELECT path, mtime, size_bytes, content_hash FROM wallpapers")
        }
        annotations: Dict[str, Dict[str, Any]] = {}
        for arow in cur.execute("SELECT * FROM item_annotations"):
            try:
                atags = [str(t).lower() for t in json.loads(arow["tags_json"] or "[]")]
            except Exception:
                atags = []
            annotations[str(arow["content_hash"])] = {
                "tags": atags,
                "weight": arow["weight"],
                "artist": arow["artist"],
                "source": arow["source"],
            }

        seen_paths: Set[str] = set()
        added = 0
        updated = 0
        unchanged = 0

        for raw_root in root_dirs:
            root_dir = Path(raw_root).expanduser().resolve()
            if not root_dir.exists() or not root_dir.is_dir():
                continue

            manifest_meta, manifest_mtime = self._load_manifest(root_dir)
            mkey = f"manifest_mtime:{root_dir}"
            prev_manifest_mtime = float(self.get_state(mkey, 0.0) or 0.0)
            manifest_changed = manifest_mtime > 0.0 and abs(manifest_mtime - prev_manifest_mtime) > 1e-6

            for p in self._iter_media_files(root_dir, allowed_exts):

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
                    and not manifest_changed
                    and prev is not None
                    and abs(prev[0] - st.st_mtime) < 1e-6
                    and prev[1] == st.st_size
                ):
                    unchanged += 1
                    continue

                # Gather tags from manifest, sidecar, and hash-keyed user annotations
                tags: Set[str] = set()
                rel_path = p.relative_to(root_dir)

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

                features = analyze_media(resolved)
                content_hash = _fast_file_hash(resolved, st.st_size)

                # Merge persistent content_hash annotations (survives file moves & renames!)
                ann = annotations.get(content_hash)
                if ann:
                    for t in ann["tags"]:
                        if t:
                            tags.add(t)
                    if ann["weight"] is not None:
                        weight = float(ann["weight"])
                    if ann["artist"]:
                        artist = str(ann["artist"])
                    if ann["source"]:
                        source = str(ann["source"])

                # Preserve user state if updating an existing path
                cur.execute(
                    """
                    INSERT INTO wallpapers (
                        path, content_hash, mtime, size_bytes, media_type,
                        width, height, aspect_ratio, brightness, warmth,
                        chroma, busyness, contrast, palette_json, tags_json, weight,
                        source, artist, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                        contrast = excluded.contrast,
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
                        features.contrast,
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
                        self._fts_tag_text(tags),
                        resolved.stem.replace("_", " ").replace("-", " "),
                        artist,
                        source,
                    ),
                )

                if prev is None:
                    added += 1
                else:
                    updated += 1

            if manifest_changed:
                self.set_state(mkey, manifest_mtime)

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

    @staticmethod
    def _fts_tag_text(tags: Set[str]) -> str:
        """Flatten axis:value tags into searchable tokens (both 'mood_cozy' and 'mood cozy')."""
        tokens: List[str] = []
        for t in sorted(tags):
            tokens.append(t)
            if ":" in t:
                axis, val = t.split(":", 1)
                tokens.append(f"{axis}_{val}")
                tokens.append(axis)
                tokens.append(val)
        return " ".join(tokens)

    def resolve_item(self, ref: str) -> List[CatalogEntry]:
        """Resolve a wallpaper by exact path, exact filename, stem, or case-insensitive substring."""
        cand = Path(ref).expanduser()
        if cand.is_file():
            entry = self.get_entry(cand)
            if entry:
                return [entry]

        ref_lower = ref.strip().lower()
        entries = self.list_entries(include_excluded=True)
        exact_name = [e for e in entries if e.path.name.lower() == ref_lower]
        if exact_name:
            return exact_name
        exact_stem = [e for e in entries if e.path.stem.lower() == ref_lower]
        if exact_stem:
            return exact_stem
        substr = [e for e in entries if ref_lower in e.path.name.lower()]
        if substr:
            return substr
        return self.search(ref, limit=15)

    def update_tags(
        self,
        path: Path | str,
        add: Optional[Sequence[str]] = None,
        remove: Optional[Sequence[str]] = None,
        clear_axes: Optional[Sequence[str]] = None,
        clear_all: bool = False,
        weight: Optional[float] = None,
        artist: Optional[str] = None,
    ) -> Optional[CatalogEntry]:
        """Mutate multi-dimensional tags on an entry and persist by content_hash."""
        entry = self.get_entry(path)
        if not entry:
            return None

        tags = set() if clear_all else set(entry.tags)

        for axis in clear_axes or []:
            prefix = f"{axis.strip().lower()}:"
            tags = {t for t in tags if not t.startswith(prefix)}

        for r in remove or []:
            rc = r.strip().lower()
            if not rc:
                continue
            tags.discard(rc)
            # If user passed bare value '-dramatic', also remove any 'axis:dramatic'
            if ":" not in rc:
                tags = {t for t in tags if not t.endswith(f":{rc}")}

        for a in add or []:
            ac = a.strip().lower()
            if ac:
                tags.add(ac)

        new_weight = float(weight) if weight is not None else entry.weight
        new_artist = str(artist).strip() if artist is not None else entry.artist
        path_str = str(entry.path)
        cur = self._conn.cursor()

        cur.execute(
            """
            INSERT INTO item_annotations (content_hash, tags_json, weight, artist, source)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(content_hash) DO UPDATE SET
                tags_json = excluded.tags_json,
                weight = COALESCE(excluded.weight, item_annotations.weight),
                artist = COALESCE(excluded.artist, item_annotations.artist)
            """,
            (
                entry.content_hash,
                json.dumps(sorted(tags)),
                weight,
                new_artist or None,
                entry.source if entry.source != "local" else None,
            ),
        )
        cur.execute(
            "UPDATE wallpapers SET tags_json = ?, weight = ?, artist = ? WHERE content_hash = ?",
            (json.dumps(sorted(tags)), new_weight, new_artist, entry.content_hash),
        )
        # Update FTS for all paths sharing this content_hash
        for row in cur.execute(
            "SELECT path, artist, source FROM wallpapers WHERE content_hash = ?",
            (entry.content_hash,),
        ).fetchall():
            rp = Path(row["path"])
            cur.execute("DELETE FROM wallpapers_fts WHERE path = ?", (row["path"],))
            cur.execute(
                "INSERT INTO wallpapers_fts (path, tags, filename, artist, source) VALUES (?, ?, ?, ?, ?)",
                (
                    row["path"],
                    self._fts_tag_text(tags),
                    rp.stem.replace("_", " ").replace("-", " "),
                    row["artist"] or "",
                    row["source"] or "local",
                ),
            )
        self._conn.commit()
        return self.get_entry(path_str)

    def get_axes_summary(self) -> Dict[str, Dict[str, int]]:
        """Group all indexed tags by axis (e.g. {'mood': {'cozy': 4}, 'general': {'rain': 2}})."""
        axes: Dict[str, collections.Counter[str]] = collections.defaultdict(
            collections.Counter
        )
        for entry in self.list_entries():
            for tag in entry.tags:
                if ":" in tag:
                    axis, val = tag.split(":", 1)
                    axes[axis][val] += 1
                else:
                    axes["unscoped"][tag] += 1
        return {k: dict(v.most_common()) for k, v in sorted(axes.items())}

    def export_annotations(self) -> Dict[str, Any]:
        """Export all hash-keyed multi-dimensional tags & weights as portable JSON."""
        items: Dict[str, Any] = {}
        cur = self._conn.cursor()
        # Map hashes to sample filenames for human readability in exported JSON
        hash_names = {
            r["content_hash"]: Path(r["path"]).name
            for r in cur.execute("SELECT content_hash, path FROM wallpapers")
        }
        for row in cur.execute("SELECT * FROM item_annotations"):
            h = str(row["content_hash"])
            try:
                tags = json.loads(row["tags_json"] or "[]")
            except Exception:
                tags = []
            rec: Dict[str, Any] = {"tags": tags}
            if row["weight"] is not None:
                rec["weight"] = float(row["weight"])
            if row["artist"]:
                rec["artist"] = row["artist"]
            if row["source"]:
                rec["source"] = row["source"]
            if h in hash_names:
                rec["hint_filename"] = hash_names[h]
            items[h] = rec
        return {"version": 1, "items": items}

    def import_annotations(self, payload: Dict[str, Any]) -> int:
        """Import hash-keyed annotations and immediately apply to matching indexed files."""
        items = payload.get("items", {})
        if not isinstance(items, dict):
            return 0
        cur = self._conn.cursor()
        count = 0
        for content_hash, rec in items.items():
            if not isinstance(rec, dict):
                continue
            tags = sorted({str(t).strip().lower() for t in rec.get("tags", []) if str(t).strip()})
            weight = float(rec["weight"]) if rec.get("weight") is not None else None
            artist = str(rec["artist"]) if rec.get("artist") else None
            source = str(rec["source"]) if rec.get("source") else None
            cur.execute(
                """
                INSERT INTO item_annotations (content_hash, tags_json, weight, artist, source)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(content_hash) DO UPDATE SET
                    tags_json = excluded.tags_json,
                    weight = COALESCE(excluded.weight, item_annotations.weight),
                    artist = COALESCE(excluded.artist, item_annotations.artist),
                    source = COALESCE(excluded.source, item_annotations.source)
                """,
                (str(content_hash), json.dumps(tags), weight, artist, source),
            )
            # Apply immediately to any already-indexed wallpaper with this content_hash
            for row in cur.execute(
                "SELECT path, tags_json, weight, artist, source FROM wallpapers WHERE content_hash = ?",
                (str(content_hash),),
            ).fetchall():
                merged_tags = set(json.loads(row["tags_json"] or "[]")) | set(tags)
                new_w = weight if weight is not None else float(row["weight"])
                new_artist = artist or row["artist"] or ""
                new_source = source or row["source"] or "local"
                cur.execute(
                    "UPDATE wallpapers SET tags_json = ?, weight = ?, artist = ?, source = ? WHERE path = ?",
                    (json.dumps(sorted(merged_tags)), new_w, new_artist, new_source, row["path"]),
                )
                rp = Path(row["path"])
                cur.execute("DELETE FROM wallpapers_fts WHERE path = ?", (row["path"],))
                cur.execute(
                    "INSERT INTO wallpapers_fts (path, tags, filename, artist, source) VALUES (?, ?, ?, ?, ?)",
                    (
                        row["path"],
                        self._fts_tag_text(merged_tags),
                        rp.stem.replace("_", " ").replace("-", " "),
                        new_artist,
                        new_source,
                    ),
                )
            count += 1
        self._conn.commit()
        return count

    def search(self, query: str, limit: int = 25) -> List[CatalogEntry]:
        """Full-text search across tags (including axis:value), filename, artist, and source."""
        q = query.strip()
        if not q:
            return self.list_entries()[:limit]

        # Support axis:value queries cleanly by mapping 'axis:val' -> 'axis_val' token
        raw_tokens = q.split()
        tokens: List[str] = []
        for tok in raw_tokens:
            if ":" in tok:
                axis, val = tok.split(":", 1)
                a_clean = re.sub(r"[^a-zA-Z0-9_]", "", axis)
                v_clean = re.sub(r"[^a-zA-Z0-9_]", "", val)
                if a_clean and v_clean:
                    tokens.append(f"{a_clean}_{v_clean}")
                elif a_clean:
                    tokens.append(a_clean)
            else:
                clean = re.sub(r"[^a-zA-Z0-9_]", "", tok)
                if clean:
                    tokens.append(clean)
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
