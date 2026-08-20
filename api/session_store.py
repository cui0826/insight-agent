"""Insight Agent 的轻量会话持久化存储。

使用标准库 sqlite3，不引入额外依赖。这里只保存任务快照和事件，
生成文件仍由 output/session_<thread_id> 目录管理。
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional


class SessionStore:
    def __init__(self, db_path: Optional[Path] = None):
        project_root = Path(__file__).resolve().parents[1]
        self.db_path = db_path or (project_root / "data" / "deep_search_sessions.sqlite3")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(
            self.db_path,
            check_same_thread=False,
            timeout=10,
        )
        self._connection.execute(
            """
            CREATE TABLE IF NOT EXISTS task_snapshots (
                thread_id TEXT PRIMARY KEY,
                updated_at TEXT NOT NULL,
                payload TEXT NOT NULL
            )
            """
        )
        self._connection.commit()

    def save(self, state: Dict[str, Any]) -> None:
        thread_id = str(state.get("thread_id") or "").strip()
        if not thread_id:
            return
        payload = json.dumps(state, ensure_ascii=False, default=str)
        updated_at = str(state.get("updated_at") or "")
        with self._lock:
            self._connection.execute(
                """
                INSERT INTO task_snapshots(thread_id, updated_at, payload)
                VALUES (?, ?, ?)
                ON CONFLICT(thread_id) DO UPDATE SET
                    updated_at=excluded.updated_at,
                    payload=excluded.payload
                """,
                (thread_id, updated_at, payload),
            )
            self._connection.commit()

    def get(self, thread_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._connection.execute(
                "SELECT payload FROM task_snapshots WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()
        if not row:
            return None
        try:
            value = json.loads(row[0])
            return value if isinstance(value, dict) else None
        except (TypeError, json.JSONDecodeError):
            return None

    def load_all(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT payload FROM task_snapshots ORDER BY updated_at DESC"
            ).fetchall()
        results: List[Dict[str, Any]] = []
        for row in rows:
            try:
                value = json.loads(row[0])
            except (TypeError, json.JSONDecodeError):
                continue
            if isinstance(value, dict) and value.get("thread_id"):
                results.append(value)
        return results

    def close(self) -> None:
        with self._lock:
            self._connection.close()

