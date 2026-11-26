from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path


class Storage:
    def __init__(self, db_path: str, schema_path: str, max_rows: int = 50000, eviction_policy: str = "oldest_unsynced") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.schema_path = Path(schema_path)
        self.max_rows = max_rows
        self.eviction_policy = eviction_policy
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self._init_db()

    def _init_db(self) -> None:
        schema = self.schema_path.read_text(encoding="utf-8")
        with self._lock, self.conn:
            self.conn.executescript(schema)

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    def insert_reading(self, node_id: str, seq: int, ts_ms: int, payload: dict) -> int:
        payload_json = json.dumps(payload, separators=(",", ":"))
        now_ms = int(time.time() * 1000)
        with self._lock, self.conn:
            cur = self.conn.execute(
                "INSERT INTO readings(seq,node_id,ts_ms,payload_json,synced,created_at_ms) VALUES(?,?,?,?,0,?)",
                (seq, node_id, ts_ms, payload_json, now_ms),
            )
            row_id = int(cur.lastrowid)
            self._evict_if_needed()
            return row_id

    def _evict_if_needed(self) -> int:
        count = self.conn.execute("SELECT COUNT(*) AS c FROM readings").fetchone()["c"]
        overflow = count - self.max_rows
        if overflow <= 0:
            return 0
        if self.eviction_policy == "oldest_unsynced":
            cur = self.conn.execute(
                """
                DELETE FROM readings WHERE id IN (
                    SELECT id FROM readings WHERE synced=0 ORDER BY ts_ms ASC, id ASC LIMIT ?
                )
                """,
                (overflow,),
            )
        elif self.eviction_policy == "drop_new":
            # keep DB bounded by removing newest unsynced rows (least preferable for evidence)
            cur = self.conn.execute(
                """
                DELETE FROM readings WHERE id IN (
                    SELECT id FROM readings WHERE synced=0 ORDER BY ts_ms DESC, id DESC LIMIT ?
                )
                """,
                (overflow,),
            )
        else:
            raise ValueError(f"Unknown eviction_policy: {self.eviction_policy}")
        return cur.rowcount if cur.rowcount is not None else 0

    def get_unsynced(self, limit: int = 100) -> list[dict]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT id,node_id,seq,ts_ms,payload_json FROM readings WHERE synced=0 ORDER BY ts_ms ASC, id ASC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def mark_synced(self, ids: list[int]) -> int:
        if not ids:
            return 0
        now_ms = int(time.time() * 1000)
        q = ",".join("?" for _ in ids)
        with self._lock, self.conn:
            cur = self.conn.execute(
                f"UPDATE readings SET synced=1, synced_at_ms=? WHERE id IN ({q}) AND synced=0",
                [now_ms, *ids],
            )
            return cur.rowcount if cur.rowcount is not None else 0

    def stats(self) -> dict:
        with self._lock:
            row = self.conn.execute(
                """
                SELECT
                  COUNT(*) AS total,
                  SUM(CASE WHEN synced=0 THEN 1 ELSE 0 END) AS unsynced,
                  SUM(CASE WHEN synced=1 THEN 1 ELSE 0 END) AS synced,
                  MIN(ts_ms) AS min_ts_ms,
                  MAX(ts_ms) AS max_ts_ms
                FROM readings
                """
            ).fetchone()
        return {k: (row[k] if row[k] is not None else 0) for k in row.keys()}
