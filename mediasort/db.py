"""SQLite index of every media file and its AI description."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS media (
    id          INTEGER PRIMARY KEY,
    path        TEXT UNIQUE NOT NULL,
    kind        TEXT NOT NULL,
    size        INTEGER,
    mtime       REAL,
    taken_at    TEXT,
    duration    REAL,
    width       INTEGER,
    height      INTEGER,
    has_audio   INTEGER,
    lat         REAL,
    lon         REAL,
    album       TEXT,
    description TEXT,
    thumb       TEXT,
    analysis    TEXT,
    model       TEXT,
    error       TEXT
);
CREATE INDEX IF NOT EXISTS media_taken ON media(taken_at);
"""


class DB:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def get(self, path: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM media WHERE path=?", (path,)).fetchone()

    def upsert(self, row: dict) -> None:
        if isinstance(row.get("analysis"), dict):
            row = {**row, "analysis": json.dumps(row["analysis"], ensure_ascii=False)}
        cols = list(row)
        sql = (f"INSERT INTO media ({','.join(cols)}) VALUES ({','.join('?' * len(cols))}) "
               f"ON CONFLICT(path) DO UPDATE SET {','.join(f'{c}=excluded.{c}' for c in cols if c != 'path')}")
        self.conn.execute(sql, [row[c] for c in cols])
        self.conn.commit()

    def analyzed(self, kind: str | None = None, since: str | None = None, until: str | None = None):
        q, args = "SELECT * FROM media WHERE analysis IS NOT NULL", []
        if kind:
            q += " AND kind=?"
            args.append(kind)
        if since:
            q += " AND taken_at >= ?"
            args.append(since)
        if until:
            q += " AND taken_at < ?"
            args.append(until)
        return self.conn.execute(q + " ORDER BY taken_at, path", args).fetchall()

    def stats(self) -> dict:
        r = self.conn.execute(
            "SELECT COUNT(*) total, SUM(analysis IS NOT NULL) done, SUM(error IS NOT NULL AND analysis IS NULL) failed, "
            "SUM(kind='video') videos, SUM(kind='image') images, MIN(taken_at) first, MAX(taken_at) last FROM media"
        ).fetchone()
        return dict(r)
