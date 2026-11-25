"""SQLite persistence for conversations, cases, the audit trail and pipeline traces."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Optional

from .. import config

JSON_FIELDS = ("turns", "signals", "policy_checks", "kb_citations", "routing")


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def init(reset: bool = False) -> None:
    with _connect() as c:
        if reset:
            c.executescript("DROP TABLE IF EXISTS conversations; DROP TABLE IF EXISTS cases;"
                            "DROP TABLE IF EXISTS case_events; DROP TABLE IF EXISTS traces;")
        c.executescript("""
            CREATE TABLE IF NOT EXISTS conversations (
                conversation_id TEXT PRIMARY KEY, customer_id TEXT, order_id TEXT, channel TEXT,
                created_at TEXT, turns TEXT);
            CREATE TABLE IF NOT EXISTS cases (
                case_id TEXT PRIMARY KEY, conversation_id TEXT, customer_id TEXT, order_id TEXT,
                department TEXT, priority TEXT, sla_hours INTEGER, status TEXT, decision TEXT,
                required_permission TEXT, management_attention INTEGER, summary TEXT,
                signals TEXT, policy_checks TEXT, kb_citations TEXT, routing TEXT,
                created_at TEXT, updated_at TEXT);
            CREATE TABLE IF NOT EXISTS case_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT, ts TEXT, actor TEXT, role TEXT,
                action TEXT, from_status TEXT, to_status TEXT, note TEXT);
            CREATE TABLE IF NOT EXISTS traces (
                id INTEGER PRIMARY KEY AUTOINCREMENT, case_id TEXT, trace_id TEXT, stage TEXT,
                duration_ms REAL, status TEXT, detail TEXT);
        """)


def _row(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    for f in JSON_FIELDS:
        if f in d and isinstance(d[f], str):
            d[f] = json.loads(d[f])
    if "management_attention" in d:
        d["management_attention"] = bool(d["management_attention"])
    return d


def save_conversation(conv: dict[str, Any]) -> None:
    with _connect() as c:
        c.execute("INSERT OR REPLACE INTO conversations VALUES (?,?,?,?,?,?)",
                  (conv["conversation_id"], conv["customer_id"], conv.get("order_id"), conv["channel"],
                   conv["created_at"], json.dumps(conv["turns"])))


def get_conversation(conversation_id: str) -> Optional[dict[str, Any]]:
    with _connect() as c:
        r = c.execute("SELECT * FROM conversations WHERE conversation_id=?", (conversation_id,)).fetchone()
    return _row(r) if r else None


def save_case(case: dict[str, Any]) -> None:
    cols = ["case_id", "conversation_id", "customer_id", "order_id", "department", "priority", "sla_hours",
            "status", "decision", "required_permission", "management_attention", "summary", "signals",
            "policy_checks", "kb_citations", "routing", "created_at", "updated_at"]
    vals = [json.dumps(case[k]) if k in JSON_FIELDS else case.get(k) for k in cols]
    with _connect() as c:
        c.execute(f"INSERT OR REPLACE INTO cases ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals)


def get_case(case_id: str) -> Optional[dict[str, Any]]:
    with _connect() as c:
        r = c.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
    return _row(r) if r else None


def list_cases(departments: set[str], status: Optional[str] = None) -> list[dict[str, Any]]:
    q = f"SELECT * FROM cases WHERE department IN ({','.join('?' * len(departments))})"
    args: list[Any] = sorted(departments)
    if status:
        q += " AND status=?"
        args.append(status)
    q += " ORDER BY CASE priority WHEN 'P1' THEN 1 WHEN 'P2' THEN 2 ELSE 3 END, created_at"
    with _connect() as c:
        return [_row(r) for r in c.execute(q, args).fetchall()]


def all_cases() -> list[dict[str, Any]]:
    with _connect() as c:
        return [_row(r) for r in c.execute("SELECT * FROM cases").fetchall()]


def add_event(case_id: str, actor: str, role: str, action: str, from_status: Optional[str],
              to_status: Optional[str], note: str = "") -> None:
    with _connect() as c:
        c.execute("INSERT INTO case_events (case_id,ts,actor,role,action,from_status,to_status,note) "
                  "VALUES (?,?,?,?,?,?,?,?)", (case_id, now_iso(), actor, role, action, from_status, to_status, note))


def events(case_id: Optional[str] = None, limit: int = 500) -> list[dict[str, Any]]:
    with _connect() as c:
        if case_id:
            rows = c.execute("SELECT * FROM case_events WHERE case_id=? ORDER BY id", (case_id,)).fetchall()
        else:
            rows = c.execute("SELECT * FROM case_events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def add_traces(case_id: str, trace_id: str, spans: list[dict[str, Any]]) -> None:
    with _connect() as c:
        c.executemany("INSERT INTO traces (case_id,trace_id,stage,duration_ms,status,detail) VALUES (?,?,?,?,?,?)",
                      [(case_id, trace_id, s["stage"], s["duration_ms"], s["status"], s.get("detail", ""))
                       for s in spans])


def traces(case_id: Optional[str] = None) -> list[dict[str, Any]]:
    with _connect() as c:
        if case_id:
            rows = c.execute("SELECT * FROM traces WHERE case_id=? ORDER BY id", (case_id,)).fetchall()
        else:
            rows = c.execute("SELECT * FROM traces ORDER BY id").fetchall()
    return [dict(r) for r in rows]
