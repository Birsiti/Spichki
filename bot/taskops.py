# изменено 2026-09-30 19:40
"""
Spihki — операции с задачами, общие для бота (bot/secretary.py) и ежедневника в Mini App
(admin/app.py → /tasks). Раньше «готово», перенос и напоминание задачи жили только в
secretary.py; админка — отдельный процесс, и чтобы кнопка в Mini App вела себя ровно как
«готово 3» в чате (повтор → следующая задача, снятие/постановка напоминания), логика
вынесена сюда. Без сети и без OpenAI — только db + intents, тестируется в tests/run.py.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from db import db
from bot import intents


def schedule_reminder(task_id: int, text: str, due_date: str | None, due_time: str | None,
                      now: datetime) -> str | None:
    """Снимает старое несработавшее напоминание задачи и ставит новое на её время (если оно есть)."""
    db.drop_pending_task_reminders(task_id)
    fire_at = intents.task_reminder_at(due_date, due_time, now)
    if fire_at:
        db.add_reminder(text, fire_at, task_id)
    return fire_at


def add(text: str, due_date: str | None, due_time: str | None, repeat: str | None,
        direction: str | None, now: datetime) -> tuple[int, str | None, str | None]:
    """(id, итоговая дата, момент напоминания). «Каждый день в 9» без даты → first_due."""
    due_date = intents.first_due(due_date, due_time, repeat, now)
    tid = db.add_task(text, due_date, due_time, direction, repeat)
    return tid, due_date, schedule_reminder(tid, text, due_date, due_time, now)


def finish(task: dict, now: datetime) -> tuple[str, int | None]:
    """Закрыть задачу как выполненную → (текст ответа, id следующей повторяющейся или None).
    Единая точка для «готово 3» в чате, кнопки «Готово» под сообщением и галочки в Mini App."""
    db.set_task_status(task["id"], "done")
    db.drop_pending_task_reminders(task["id"])
    out = intents.format_completed(task)
    nxt = intents.next_due(task.get("due_date"), task.get("repeat"), now.date())
    next_id = None
    if nxt:
        next_id = db.add_task(task["text"], nxt, task.get("due_time"), task.get("direction"), task["repeat"])
        schedule_reminder(next_id, task["text"], nxt, task.get("due_time"), now)
        out += f"\n🔁 Следующая: {intents.format_day(nxt)}" + (f" {task['due_time']}" if task.get("due_time") else "")
    return out, next_id


def cancel(task: dict) -> None:
    db.set_task_status(task["id"], "cancelled")
    db.drop_pending_task_reminders(task["id"])


def reschedule(task: dict, due_date: str | None, due_time: str | None, now: datetime) -> str | None:
    db.reschedule_task(task["id"], due_date, due_time)
    return schedule_reminder(task["id"], task["text"], due_date, due_time, now)


def reopen(task: dict, spawned_id: int | None, now: datetime) -> None:
    """«Вернуть» после случайной галочки в Mini App. Если галочка породила следующую
    повторяющуюся задачу — убираем её (только пока она открыта и того же текста: чужое не трогаем)."""
    if spawned_id:
        sp = db.get_task(spawned_id)
        if sp and sp["status"] == "open" and sp["text"] == task["text"]:
            db.delete_task(spawned_id)
    db.reopen_task(task["id"])
    schedule_reminder(task["id"], task["text"], task.get("due_date"), task.get("due_time"), now)


# ──────────────────────────  доска ежедневника для Mini App  ──────────────────────────

_MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
           "сентября", "октября", "ноября", "декабря"]


def human_day(d: date, today: date) -> str:
    """«Сегодня» / «Завтра» / «пт, 3 октября» — для подписей в Mini App."""
    diff = (d - today).days
    if diff == 0:
        return "Сегодня"
    if diff == 1:
        return "Завтра"
    if diff == -1:
        return "Вчера"
    return f"{intents.weekday_name(d)}, {d.day} {_MONTHS[d.month - 1]}"


def _public(t: dict) -> dict:
    return {"id": t["id"], "text": t["text"], "due_date": t.get("due_date"), "due_time": t.get("due_time"),
            "repeat": t.get("repeat"), "repeat_label": intents.REPEATS.get(t.get("repeat") or ""),
            "direction": t.get("direction")}


def board(now: datetime) -> dict:
    """Открытые задачи по группам (минская дата) + сделанное сегодня — всё, что рисует /tasks."""
    today = now.date()
    t0, t1 = today.isoformat(), (today + timedelta(days=1)).isoformat()
    groups = {"overdue": [], "today": [], "tomorrow": [], "later": [], "nodate": []}
    for t in db.open_tasks():
        d = t.get("due_date")
        key = ("nodate" if not d else "overdue" if d < t0 else "today" if d == t0
               else "tomorrow" if d == t1 else "later")
        item = _public(t)
        if d:
            item["day_label"] = human_day(date.fromisoformat(d), today)
        groups[key].append(item)
    done = [_public(t) for t in db.tasks_completed_on(t0)]
    return {
        "today": t0,
        "today_label": f"{intents.weekday_name(today).capitalize()}, {today.day} {_MONTHS[today.month - 1]}",
        "tomorrow": t1,
        "now": now.strftime("%H:%M"),
        "groups": groups,
        "done_today": done,
    }


def counts(now: datetime) -> dict:
    """Только числа — для плитки хаба (/api/hub открыт без входа, текстов задач там быть не должно)."""
    t0 = now.date().isoformat()
    rows = db.open_tasks()
    return {
        "today": sum(1 for t in rows if t.get("due_date") == t0),
        "overdue": sum(1 for t in rows if t.get("due_date") and t["due_date"] < t0),
        "open": len(rows),
        "done_today": len(db.tasks_completed_on(t0)),
    }
