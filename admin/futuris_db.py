# изменено 2026-10-21 14:30
"""
Пульт Футуриса в хабе Spihki — только чтение ~/futuris-demo/data/futuris.db (тот же принцип, что drones_db/taxi_db:
проекты изолированы, свой маленький sqlite3-хелпер). Сам ничего не пишет и в Telegram не ходит.
Живые люди — id > 0 (Telegram), демо-персонажи — id < 0 (их заявки тоже демо).
Путь — FUTURIS_DB_PATH. iMac-админка на Python 3.8.
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing

DB_PATH = os.environ.get("FUTURIS_DB_PATH", os.path.expanduser("~/futuris-demo/data/futuris.db"))
OPEN_STATUSES = ("new", "work")


def available() -> bool:
    return os.path.exists(DB_PATH)


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect("file:" + DB_PATH + "?mode=ro", uri=True, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def overview() -> dict:
    with closing(_conn()) as c:
        users = [dict(r) for r in c.execute("SELECT id, name, username, role, company, floor, office, created FROM users ORDER BY created DESC")]
        tickets = [dict(r) for r in c.execute(
            "SELECT t.id, t.kind, t.cat, t.title, t.urgent, t.author, t.status, t.created, t.taken, t.closed, t.rating, "
            "a.name AS author_name, w.name AS worker_name "
            "FROM tickets t LEFT JOIN users a ON a.id = t.author LEFT JOIN users w ON w.id = t.worker "
            "ORDER BY t.id DESC LIMIT 30")]
        by_status = {r["status"]: r["n"] for r in c.execute("SELECT status, COUNT(*) AS n FROM tickets GROUP BY status")}
        total = c.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
        events = [dict(r) for r in c.execute("SELECT ticket, at, text FROM events ORDER BY id DESC LIMIT 15")]
    live = [u for u in users if u["id"] > 0]
    with closing(_conn()) as c:
        try:
            vis = {r["uid"]: r for r in c.execute("SELECT uid, MIN(at) AS first, MAX(at) AS last, COUNT(*) AS n FROM visits GROUP BY uid")}
        except sqlite3.Error:
            vis = {}
    with closing(_conn()) as c:
        try:
            briefs = [dict(r) for r in c.execute("SELECT b.id, b.src, b.raw, b.structured, b.created, u.name AS author_name FROM briefs b LEFT JOIN users u ON u.id = b.author ORDER BY b.id DESC LIMIT 20")]
        except sqlite3.Error:
            briefs = []
    for u in live:
        v = vis.get(u["id"])
        u["first_visit"], u["last_visit"], u["visits"] = (v["first"], v["last"], v["n"]) if v else (u["created"], u["created"], 1)
    live.sort(key=lambda u: u["last_visit"] or "", reverse=True)
    for t in tickets:
        t["demo"] = bool(t["author"] is not None and t["author"] < 0)
    return {
        "stats": {"live": len(live), "demo": len(users) - len(live), "tickets": total,
                  "open": sum(by_status.get(s, 0) for s in OPEN_STATUSES), "by_status": by_status},
        "people": live,
        "tickets": tickets,
        "events": events,
        "briefs": briefs,
    }


def hub_summary():
    """Строка для плитки в хабе: None, если базы нет на этой машине."""
    if not available():
        return None
    try:
        s = overview()["stats"]
    except sqlite3.Error:
        return None
    return {"live": s["live"], "open": s["open"], "tickets": s["tickets"]}
