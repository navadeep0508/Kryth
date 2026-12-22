"""Persistent per-workspace memory backed by SQLite FTS5."""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from config.loader import get_data_dir


class PersistentMemoryStore:
    def __init__(self, workspace_root: str | Path, data_root: str | Path | None = None) -> None:
        self.workspace_root = str(Path(workspace_root).resolve())
        root = Path(data_root).resolve() if data_root is not None else get_data_dir()
        self.db_path = root / "memory" / (hashlib_sha256(self.workspace_root) + ".sqlite")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        try:
            conn = self._connect()
            try:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS memories ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                    "text TEXT NOT NULL, "
                    "tags TEXT, "
                    "created_at REAL NOT NULL"
                    ")"
                )
                self._migrate_key_column(conn)
                try:
                    conn.execute(
                        "CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts "
                        "USING fts5(text, content='memories', content_rowid='id')"
                    )
                except sqlite3.OperationalError:
                    pass
                try:
                    conn.execute(
                        "CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN "
                        "INSERT INTO memories_fts(rowid, text) VALUES (new.id, new.text); END;"
                    )
                    conn.execute(
                        "CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN "
                        "INSERT INTO memories_fts(memories_fts, rowid, text) VALUES('delete', old.id, old.text); END;"
                    )
                except sqlite3.OperationalError:
                    pass
                conn.commit()
            finally:
                conn.close()
        except Exception:
            pass

    @staticmethod
    def _normalize(text: str) -> str:
        """Stable identity for duplicate detection."""

        return " ".join((text or "").split()).strip().lower()

    def _migrate_key_column(self, conn: sqlite3.Connection) -> None:
        """Add the dedupe key column, collapse historical duplicates, index it."""

        try:
            columns = {
                row[1] for row in conn.execute("PRAGMA table_info(memories)")
            }
            if "text_key" not in columns:
                conn.execute("ALTER TABLE memories ADD COLUMN text_key TEXT")
            if "updated_at" not in columns:
                conn.execute("ALTER TABLE memories ADD COLUMN updated_at REAL")
            conn.execute(
                "UPDATE memories SET text_key = lower(trim(text)) "
                "WHERE text_key IS NULL OR text_key = ''"
            )
            # Collapse duplicates that predate deduplication, keeping the oldest.
            conn.execute(
                "DELETE FROM memories WHERE id NOT IN ("
                "SELECT MIN(id) FROM memories GROUP BY text_key)"
            )
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_memories_text_key "
                "ON memories(text_key)"
            )
            conn.commit()
        except Exception:
            pass

    def add(
        self,
        text: str,
        tags: str | None = None,
        *,
        dedupe: bool = True,
    ) -> int | None:
        """Insert a memory, or refresh an existing identical one.

        Identical text (case- and whitespace-insensitive) is stored once. A
        repeat updates the timestamp and tags instead of appending a copy, so
        retrieval cannot fill the system prompt with duplicates.
        """

        text = (text or "").strip()
        if not text:
            return None
        key = self._normalize(text)
        if not key:
            return None
        try:
            conn = self._connect()
            try:
                now = time.time()
                if dedupe:
                    row = conn.execute(
                        "SELECT id FROM memories WHERE text_key = ? LIMIT 1",
                        (key,),
                    ).fetchone()
                    if row is not None:
                        conn.execute(
                            "UPDATE memories SET created_at = ?, updated_at = ?, "
                            "tags = COALESCE(?, tags) WHERE id = ?",
                            (now, now, tags, int(row[0])),
                        )
                        conn.commit()
                        return int(row[0])
                cur = conn.execute(
                    "INSERT INTO memories (text, tags, created_at, text_key, updated_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (text, tags, now, key, now),
                )
                conn.commit()
                return int(cur.lastrowid)
            finally:
                conn.close()
        except Exception:
            return None

    def search(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        query = (query or "").strip()
        if not query:
            return self.recent(limit)
        try:
            conn = self._connect()
            try:
                try:
                    rows = conn.execute(
                        "SELECT m.id, m.text, m.tags, m.created_at "
                        "FROM memories_fts f JOIN memories m ON m.id = f.rowid "
                        "WHERE memories_fts MATCH ? ORDER BY rank LIMIT ?",
                        (query, int(limit)),
                    ).fetchall()
                except Exception:
                    rows = conn.execute(
                        "SELECT id, text, tags, created_at FROM memories "
                        "WHERE text LIKE ? ORDER BY created_at DESC LIMIT ?",
                        (f"%{query}%", int(limit)),
                    ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()
        except Exception:
            return []

    def recent(self, limit: int = 5) -> list[dict[str, Any]]:
        try:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT id, text, tags, created_at FROM memories "
                    "ORDER BY created_at DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()
        except Exception:
            return []

    def delete(self, memory_id: int) -> bool:
        try:
            conn = self._connect()
            try:
                conn.execute("DELETE FROM memories WHERE id = ?", (int(memory_id),))
                conn.commit()
                return True
            finally:
                conn.close()
        except Exception:
            return False

    def clear(self) -> None:
        try:
            conn = self._connect()
            try:
                conn.execute("DELETE FROM memories")
                conn.commit()
            finally:
                conn.close()
        except Exception:
            pass

    def close(self) -> None:
        pass


def hashlib_sha256(value: str) -> str:
    import hashlib

    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:24]