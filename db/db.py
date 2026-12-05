# изменено 2026-10-08 15:40
"""
Spihki (личный секретарь) — единый слой доступа к SQLite (тот же паттерн,
что db/db.py у TaxiChat_BY: коннект открывается и закрывается на каждый вызов).

Путь к базе — SECRETARY_DB_PATH, по умолчанию spihki.db в корне проекта.
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing

DB_PATH = os.environ.get(
    "SECRETARY_DB_PATH",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "spihki.db"),
)
_SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql")


def conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA foreign_keys=ON")
    return c


def ensure_schema() -> None:
    with closing(conn()) as c, open(_SCHEMA_PATH, encoding="utf-8") as f:
        c.executescript(f.read())
        # Миграции колонок: CREATE TABLE IF NOT EXISTS уже существующую таблицу не меняет.
        cols = {r["name"] for r in c.execute("PRAGMA table_info(tasks)")}
        if "repeat" not in cols:  # повторяющиеся задачи (2026-09-30): daily/weekdays/weekly/monthly
            c.execute("ALTER TABLE tasks ADD COLUMN repeat TEXT")
        c.commit()


def q(sql: str, params: tuple = ()) -> list[dict]:
    with closing(conn()) as c:
        rows = c.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def execute(sql: str, params: tuple = ()) -> int | None:
    with closing(conn()) as c:
        cur = c.execute(sql, params)
        c.commit()
        return cur.lastrowid


def ping() -> bool:
    try:
        return q("SELECT 1 AS ok")[0]["ok"] == 1
    except Exception:
        return False


# ──────────────────────────  settings + heartbeat  ──────────────────────────

def get_setting(key: str, default: str | None = None) -> str | None:
    rows = q("SELECT value FROM settings WHERE key = ?", (key,))
    return rows[0]["value"] if rows else default


def set_setting(key: str, value: str) -> None:
    execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def delete_setting(key: str) -> None:
    execute("DELETE FROM settings WHERE key = ?", (key,))


def heartbeat(worker: str, detail: str = "") -> None:
    execute(
        "INSERT INTO heartbeats (worker, beat_at, detail) VALUES (?, datetime('now'), ?) "
        "ON CONFLICT(worker) DO UPDATE SET beat_at = datetime('now'), detail = excluded.detail",
        (worker, detail),
    )


def all_heartbeats() -> list[dict]:
    """beat_at — UTC (datetime('now') в SQLite), age_seconds считаем здесь, а не в SQL,
    чтобы не дублировать ловушку часового пояса ещё и тут — питоновский utcnow() однозначен."""
    from datetime import datetime, timezone
    rows = q("SELECT worker, beat_at, detail FROM heartbeats")
    now = datetime.now(timezone.utc)
    for r in rows:
        beat = datetime.strptime(r["beat_at"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        r["age_seconds"] = int((now - beat).total_seconds())
    return rows


# ──────────────────────────  tasks  ──────────────────────────

def add_task(text: str, due_date: str | None, due_time: str | None, direction: str | None = None,
             repeat: str | None = None) -> int:
    return execute(
        "INSERT INTO tasks (text, due_date, due_time, direction, repeat) VALUES (?, ?, ?, ?, ?)",
        (text, due_date, due_time, direction, repeat),
    )


def open_tasks(due_date: str | None = None) -> list[dict]:
    if due_date:
        return q(
            "SELECT * FROM tasks WHERE status='open' AND due_date = ? ORDER BY due_time IS NULL, due_time, id",
            (due_date,),
        )
    return q(
        "SELECT * FROM tasks WHERE status='open' ORDER BY due_date IS NULL, due_date, due_time IS NULL, due_time, id"
    )


def tasks_completed_on(date_str: str) -> list[dict]:
    """Задачи, завершённые в минскую дату date_str. completed_at хранится через
    datetime('now') — это UTC, поэтому сдвигаем на +3 часа перед сравнением дат
    (та же ловушка, что с heartbeat у TaxiChat_BY — иначе около полуночи дата съезжает)."""
    return q("SELECT * FROM tasks WHERE status='done' AND date(completed_at, '+3 hours') = ? "
              "ORDER BY completed_at", (date_str,))


def tasks_created_on(date_str: str) -> list[dict]:
    """Задачи, созданные в минскую дату date_str — тот же сдвиг +3 часа, что и выше."""
    return q("SELECT * FROM tasks WHERE date(created_at, '+3 hours') = ? ORDER BY created_at", (date_str,))


def get_task(task_id: int) -> dict | None:
    rows = q("SELECT * FROM tasks WHERE id=?", (task_id,))
    return rows[0] if rows else None


def find_open_tasks_like(text: str) -> list[dict]:
    return q("SELECT * FROM tasks WHERE status='open' AND text LIKE ? ORDER BY id DESC", (f"%{text}%",))


def set_task_status(task_id: int, status: str) -> None:
    if status == "done":
        execute("UPDATE tasks SET status=?, completed_at=datetime('now') WHERE id=?", (status, task_id))
    else:
        execute("UPDATE tasks SET status=? WHERE id=?", (status, task_id))


def reschedule_task(task_id: int, due_date: str | None, due_time: str | None) -> None:
    execute("UPDATE tasks SET due_date=?, due_time=? WHERE id=?", (due_date, due_time, task_id))


def reopen_task(task_id: int) -> None:
    """«Вернуть» из Mini App — случайная галочка/отмена."""
    execute("UPDATE tasks SET status='open', completed_at=NULL WHERE id=?", (task_id,))


def delete_task(task_id: int) -> None:
    """Только для отката: следующая повторяющаяся, порождённая случайной галочкой."""
    execute("DELETE FROM reminders WHERE task_id=?", (task_id,))
    execute("DELETE FROM tasks WHERE id=?", (task_id,))


def update_task_text(task_id: int, text: str) -> None:
    execute("UPDATE tasks SET text=? WHERE id=?", (text, task_id))


# ──────────────────────────  reminders  ──────────────────────────

def add_reminder(text: str, fire_at: str, task_id: int | None = None) -> int:
    return execute(
        "INSERT INTO reminders (task_id, text, fire_at) VALUES (?, ?, ?)",
        (task_id, text, fire_at),
    )


def get_reminder(reminder_id: int) -> dict | None:
    rows = q("SELECT * FROM reminders WHERE id=?", (reminder_id,))
    return rows[0] if rows else None


def drop_pending_task_reminders(task_id: int) -> None:
    """Задачу закрыли/отменили/перенесли — её ещё не сработавшее напоминание больше не нужно."""
    execute("DELETE FROM reminders WHERE task_id=? AND sent=0", (task_id,))


def pending_reminders_on(date_str: str) -> list[dict]:
    """Несработавшие напоминания на минскую дату (fire_at хранится с +03:00 — префикс даты минский)."""
    return q("SELECT * FROM reminders WHERE sent=0 AND substr(fire_at, 1, 10)=? ORDER BY fire_at", (date_str,))


def due_reminders(now_iso: str) -> list[dict]:
    return q("SELECT * FROM reminders WHERE sent=0 AND fire_at <= ? ORDER BY fire_at", (now_iso,))


def mark_reminder_sent(reminder_id: int) -> None:
    execute("UPDATE reminders SET sent=1 WHERE id=?", (reminder_id,))


# ──────────────────────────  messages_log  ──────────────────────────

def log_message(direction: str, text: str) -> None:
    execute("INSERT INTO messages_log (direction, text) VALUES (?, ?)", (direction, text))


def recent_messages(limit: int = 8) -> list[dict]:
    """Последние сообщения переписки, СТАРЫЕ СНАЧАЛА (контекст для обычного разговора)."""
    rows = q("SELECT direction, text, created_at FROM messages_log ORDER BY id DESC LIMIT ?", (limit,))
    return rows[::-1]


# ──────────────────────────  direction_log  ──────────────────────────

def add_direction_entry(direction: str, text: str, created_at: str) -> int:
    return execute("INSERT INTO direction_log (direction, text, created_at) VALUES (?, ?, ?)",
                    (direction, text, created_at))


def recent_direction_entries(direction: str, limit: int = 10) -> list[dict]:
    return q("SELECT * FROM direction_log WHERE direction=? ORDER BY id DESC LIMIT ?", (direction, limit))


# ──────────────────────────  project_status  ──────────────────────────

def set_project_status(direction: str, summary: str, updated_at: str) -> None:
    execute(
        "INSERT INTO project_status (direction, summary, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(direction) DO UPDATE SET summary=excluded.summary, updated_at=excluded.updated_at",
        (direction, summary, updated_at),
    )


HUB_FIRST = "Такси"  # главный проект до запуска BY-TAXI.BY (владелец, 2026-10-08) — карточка первой в хабе


def all_project_status() -> list[dict]:
    return q("SELECT * FROM project_status ORDER BY direction <> ?, direction", (HUB_FIRST,))


def delete_project_status_except(directions: list[str]) -> None:
    """Проект закрыт/убран из списка (АТК, 2026-09-30) — его карточка уходит из хаба."""
    marks = ",".join("?" for _ in directions) or "''"
    execute(f"DELETE FROM project_status WHERE direction NOT IN ({marks})", tuple(directions))


def get_project_status(direction: str) -> dict | None:
    rows = q("SELECT * FROM project_status WHERE direction=?", (direction,))
    return rows[0] if rows else None


if __name__ == "__main__":
    ensure_schema()
    print("DB_PATH:", DB_PATH)
    print("ping:", ping())
    print("открытых задач:", len(open_tasks()))
