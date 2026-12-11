import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

DB_PATH = os.getenv("REPORTS_DB", "reports.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reports_owner ON reports(owner);
"""


@dataclass
class Report:
    id: int
    owner: str
    conversation_id: str
    title: str
    body: str
    created_at: str


class ReportStore:
    def __init__(self, path: str = DB_PATH):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def save(self, owner: str, conversation_id: str, title: str, body: str) -> Report:
        created = datetime.now(timezone.utc).isoformat(timespec="seconds")
        cur = self.conn.execute(
            "INSERT INTO reports (owner, conversation_id, title, body, created_at) VALUES (?, ?, ?, ?, ?)",
            (owner, conversation_id, title, body, created),
        )
        self.conn.commit()
        return Report(cur.lastrowid, owner, conversation_id, title, body, created)

    def find(self, owner: str, text: str | None = None, conversation_id: str | None = None) -> list[Report]:
        # always filtered by owner, users only see their own reports
        sql = "SELECT * FROM reports WHERE owner = ?"
        args: list = [owner]
        if text:
            sql += " AND (title LIKE ? OR body LIKE ?)"
            args += [f"%{text}%", f"%{text}%"]
        if conversation_id:
            sql += " AND conversation_id = ?"
            args.append(conversation_id)
        rows = self.conn.execute(sql + " ORDER BY id", args).fetchall()
        return [Report(**dict(r)) for r in rows]

    def delete(self, owner: str, ids: list[int]) -> int:
        if not ids:
            return 0
        marks = ",".join("?" * len(ids))
        # owner check is here too, not only in find(), so a wrong id list can't touch other users
        cur = self.conn.execute(f"DELETE FROM reports WHERE owner = ? AND id IN ({marks})", [owner, *ids])
        self.conn.commit()
        return cur.rowcount
