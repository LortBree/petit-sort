"""SQLite transaction history repository for audit logs and undo."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Any


class HistoryRepo:
    """Stores every file move in SQLite WAL mode for undo and dashboard telemetry."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS moves (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    batch_id TEXT NOT NULL,
                    src_path TEXT NOT NULL,
                    dst_path TEXT NOT NULL,
                    category TEXT NOT NULL,
                    method TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    moved_at TEXT NOT NULL,
                    undone_at TEXT
                )
                """
            )

    def log_move(
        self,
        batch_id: str,
        src_path: str,
        dst_path: str,
        category: str,
        method: str,
        confidence: float,
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO moves (batch_id, src_path, dst_path, category, method, confidence, moved_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (batch_id, src_path, dst_path, category, method, float(confidence), now),
            )
            return int(cur.lastrowid)

    def list_moves(self, limit: int = 50, include_undone: bool = False) -> list[dict[str, Any]]:
        query = (
            "SELECT * FROM moves ORDER BY id DESC LIMIT ?"
            if include_undone
            else "SELECT * FROM moves WHERE undone_at IS NULL ORDER BY id DESC LIMIT ?"
        )
        with self._connect() as conn:
            rows = conn.execute(query, (int(limit),)).fetchall()
        return [dict(r) for r in rows]

    def get_move(self, tx_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM moves WHERE id = ?", (int(tx_id),)).fetchone()
        return dict(row) if row else None

    def get_last_active_batch(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT batch_id FROM moves WHERE undone_at IS NULL ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if not row:
                return []
            rows = conn.execute(
                "SELECT * FROM moves WHERE batch_id = ? AND undone_at IS NULL ORDER BY id DESC",
                (row["batch_id"],),
            ).fetchall()
        return [dict(r) for r in rows]

    def mark_undone(self, tx_id: int) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                "UPDATE moves SET undone_at = ? WHERE id = ?",
                (now, int(tx_id)),
            )
