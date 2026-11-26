"""会话历史：SQLite 存多轮对话。"""
import sqlite3
import time
import uuid

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    created_at REAL
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT,
    role TEXT,
    content TEXT,
    sources TEXT,
    created_at REAL
);
"""


def connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def new_session(conn) -> str:
    sid = uuid.uuid4().hex[:12]
    conn.execute("INSERT INTO sessions VALUES (?, ?)", (sid, time.time()))
    conn.commit()
    return sid


def ensure_session(conn, sid: str | None) -> str:
    if sid:
        row = conn.execute("SELECT id FROM sessions WHERE id=?", (sid,)).fetchone()
        if row:
            return sid
    return new_session(conn)


def add_message(conn, sid: str, role: str, content: str, sources: str = "") -> None:
    conn.execute(
        "INSERT INTO messages (session_id, role, content, sources, created_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (sid, role, content, sources, time.time()),
    )
    conn.commit()


def get_history(conn, sid: str, limit: int = 20) -> list[dict]:
    rows = conn.execute(
        "SELECT role, content, sources FROM messages"
        " WHERE session_id=? ORDER BY id LIMIT ?",
        (sid, limit),
    ).fetchall()
    return [
        {"role": r, "content": c, "sources": s} for r, c, s in rows
    ]
