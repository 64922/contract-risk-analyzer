from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

_CAP_MICRO_YUAN = 20_000_000


class Budget:
    def __init__(self, storage_root: Path):
        self._path = storage_root / "runtime" / "deepseek-budget.sqlite3"

    def reserve(self, maximum: int) -> int | None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self._path, timeout=1)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""
                CREATE TABLE IF NOT EXISTS deepseek_budget (
                    id INTEGER PRIMARY KEY,
                    cost INTEGER NOT NULL CHECK (cost BETWEEN 0 AND 20000000),
                    settled INTEGER NOT NULL DEFAULT 0 CHECK (settled IN (0, 1))
                )
            """)
            current, = db.execute("SELECT COALESCE(SUM(cost), 0) FROM deepseek_budget").fetchone()
            if current + maximum > _CAP_MICRO_YUAN:
                return None
            cursor = db.execute("INSERT INTO deepseek_budget (cost) VALUES (?)", (maximum,))
            return cursor.lastrowid

    def settle(self, reservation: int, cost: int) -> bool:
        with closing(sqlite3.connect(self._path, timeout=1)) as db, db:
            cursor = db.execute(
                "UPDATE deepseek_budget SET cost = ?, settled = 1 "
                "WHERE id = ? AND settled = 0 AND cost >= ?",
                (cost, reservation, cost),
            )
            return cursor.rowcount == 1
