"""SQLite 저장소: 카카오 사용자 인증 상태와 최근 대화 기록."""

from __future__ import annotations

import sqlite3
import threading
import time

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    kakao_user_id TEXT PRIMARY KEY,
    client_code   TEXT NOT NULL,
    verified_at   REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    kakao_user_id TEXT NOT NULL,
    role          TEXT NOT NULL,
    content       TEXT NOT NULL,
    ts            REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_user ON messages(kakao_user_id, id);
"""


class Store:
    def __init__(self, db_path: str):
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    # ---- 인증 세션 ----

    def get_verified_client(self, user_id: str) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT client_code FROM sessions WHERE kakao_user_id = ?",
                (user_id,),
            ).fetchone()
        return row[0] if row else None

    def set_verified_client(self, user_id: str, client_code: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO sessions (kakao_user_id, client_code, verified_at) "
                "VALUES (?, ?, ?) "
                "ON CONFLICT(kakao_user_id) DO UPDATE SET "
                "client_code = excluded.client_code, verified_at = excluded.verified_at",
                (user_id, client_code, time.time()),
            )
            self._conn.commit()

    def clear_verification(self, user_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "DELETE FROM sessions WHERE kakao_user_id = ?", (user_id,))
            self._conn.commit()

    # ---- 대화 기록 ----

    def append_message(self, user_id: str, role: str, content: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO messages (kakao_user_id, role, content, ts) "
                "VALUES (?, ?, ?, ?)",
                (user_id, role, content, time.time()),
            )
            self._conn.commit()

    def recent_messages(self, user_id: str, limit: int = 10) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT role, content FROM messages "
                "WHERE kakao_user_id = ? ORDER BY id DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        return [{"role": r, "content": c} for r, c in reversed(rows)]
