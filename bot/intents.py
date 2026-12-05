# изменено 2026-11-12 21:04
"""
Spihki — чистая логика: разбор JSON-команды от OpenAI, работа с датами,
форматирование сообщений. Без сети/Telegram/OpenAI — тестируется в tests/run.py
(тот же принцип, что parser/analyze.py у TaxiChat_BY).
"""

from __future__ import annotations

import calendar
import json
import re
from datetime import date, datetime, timedelta

ALLOWED_ACTIONS = {
    "add_task", "list_tasks", "complete_task", "reschedule_task",
    "cancel_task", "set_reminder", "direction_log", "direction_status", "help",
    "taxi_channel_add", "taxi_channel_list",
    "status_report",  # «как дела», «всё ли работает» — сводка по сервисам и проектам
    "chat",           # всё остальное: вопрос, просьба помочь с текстом, реплика — обычный ответ
}
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_MAX_REMINDER_MINUTES = 60 * 24 * 30  # не дальше месяца вперёд — подстраховка от бреда модели

# Направление → имя index-заметки в корне Vault. Ключи — ровно как папки бизнесов в
# claude.md «Бизнесы (фиксированный список)». Секретарь про себя (задачи/напоминания
# без направления) и про TaxiChat/Мета сюда не входят — они не бизнесы, свои через
# отдельные проекты (TaxiChat_BY-дайджест) или вообще без Vault-заметки (общие задачи).
VAULT_DIRECTIONS = {
    "АТК": "АТК.md",
    "Хозяйство-Любань": "Хозяйство-Любань.md",
    "EFT": "EFT.md",
    "TG-Studio": "TG-Studio.md",
    "Будни_BY": "Будни_BY.md",
}


def resolve_direction(raw: str | None) -> str | None:
    """Сырое значение от модели → канонический ключ VAULT_DIRECTIONS (регистронезависимо).
    Не совпало/не задано → None — вызывающий код решает, что делать (переспросить и т.п.)."""
    if not raw:
        return None
    raw = raw.strip()
    for key in VAULT_DIRECTIONS:
        if raw.lower() == key.lower():
            return key
    return None


def is_reasoning_model(model: str) -> bool:
    """gpt-5*/o1/o3/o4* — другой API: max_completion_tokens вместо max_tokens,
    temperature фиксирован (не принимает 0), плюс можно попросить reasoning_effort='minimal' —
    без него модель тратит сотни токенов на скрытые рассуждения даже для простой задачи."""
    return model.startswith(("gpt-5", "gpt-6", "o1", "o3", "o4"))


def reasoning_effort_for(model: str) -> str:
    """Самый «короткий» уровень рассуждений, который модель принимает: gpt-5/o-серия — minimal,
    новые gpt-5.x/gpt-6* — none (gpt-6-luna на minimal отвечает 400, проверено 2026-09-27)."""
    return "none" if model.startswith(("gpt-6", "gpt-5.")) else "minimal"


def resolve_date(raw: str | None, today: date) -> str | None:
    """'today'/'tomorrow'/'YYYY-MM-DD' → ISO-дата; всё остальное (включая мусор) → None."""
    if not raw:
        return None
    raw = raw.strip().lower()
    if raw == "today":
        return today.isoformat()
    if raw == "tomorrow":
        return (today + timedelta(days=1)).isoformat()
    if not _DATE_RE.match(raw):
        return None
    try:
        date.fromisoformat(raw)  # формат ГГГГ-ММ-ДД совпал, но дата может быть невалидной (13-й месяц и т.п.)
    except ValueError:
        return None
    return raw


def normalize_time(raw: str | None) -> str | None:
    """'HH:MM' в допустимом диапазоне → как есть; иначе None."""
    if not raw:
        return None
    raw = raw.strip()
    return raw if _TIME_RE.match(raw) else None


def normalize_minutes(raw) -> int | None:
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return None
    return n if 0 < n <= _MAX_REMINDER_MINUTES else None


# Повторяющиеся задачи: как повторяем → как это звучит в ответе.
REPEATS = {
    "daily": "каждый день",
    "weekdays": "по будням",
    "weekly": "каждую неделю",
    "monthly": "каждый месяц",
}


def normalize_repeat(raw) -> str | None:
    """Значение от модели → ключ REPEATS или None (мусор/«null»/не задано)."""
    r = str(raw or "").strip().lower()
    return r if r in REPEATS else None


def _add_month(d: date, day: int) -> date:
    y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    return date(y, m, min(day, calendar.monthrange(y, m)[1]))


def next_due(due_date: str | None, repeat: str | None, today: date) -> str | None:
    """Следующая дата повторяющейся задачи — строго ПОСЛЕ max(её дата, сегодня): закрыли
    просроченную «раз в неделю» в среду — следующая на ближайший её день недели, а не на
    вчера; закрыли заранее — не дублируем сегодняшний срок. monthly держит исходное число
    (31-го → в коротком месяце последний день, а в следующем снова 31-е)."""
    if repeat not in REPEATS:
        return None
    base = date.fromisoformat(due_date) if due_date else today
    floor, cur = max(base, today), base
    for _ in range(800):  # защита от бесконечного цикла; в норме 1–2 шага
        if repeat == "monthly":
            cur = _add_month(cur, base.day)
        elif repeat == "weekly":
            cur += timedelta(days=7)
        else:
            cur += timedelta(days=1)
            while repeat == "weekdays" and cur.weekday() >= 5:
                cur += timedelta(days=1)
        if cur > floor:
            return cur.isoformat()
    return None


def first_due(due_date: str | None, due_time: str | None, repeat: str | None, now: datetime) -> str | None:
    """Дата первой задачи, если владелец сказал «каждый день в 9» без даты: сегодня, если время
    ещё не прошло (и это будний день для «по будням»), иначе следующая по правилу."""
    if due_date or not repeat:
        return due_date
    today = now.date()
    ok_today = (not due_time) or due_time > now.strftime("%H:%M")
    if repeat == "weekdays" and today.weekday() >= 5:
        ok_today = False
    return today.isoformat() if ok_today else next_due(today.isoformat(), repeat, today)


def parse_intent(raw_json: str, today: date) -> dict:
    """Ответ OpenAI (JSON-строка) → нормализованный dict. Не падает на мусоре —
    неизвестное действие или невалидный JSON превращаются в action='chat': если модель не
    смогла разобрать фразу как команду, это скорее разговор, чем ошибка (раньше — справка
    «я понимаю такие команды» в ответ на любой вопрос, 2026-09-30)."""
    try:
        data = json.loads(raw_json)
    except (json.JSONDecodeError, TypeError):
        data = None
    if not isinstance(data, dict):
        data = {}
    action = data.get("action")
    if action not in ALLOWED_ACTIONS:
        action = "chat"
    return {
        "action": action,
        "repeat": normalize_repeat(data.get("repeat")),
        "text": str(data.get("text") or "").strip(),
        "date": resolve_date(data.get("date"), today),
        "time": normalize_time(data.get("time")),
        "minutes_from_now": normalize_minutes(data.get("minutes_from_now")),
        "direction": resolve_direction(data.get("direction")),
    }


def reminder_fire_at(date_str: str | None, time_str: str | None, minutes_from_now: int | None,
                      now: datetime) -> str:
    """Собирает момент срабатывания напоминания в ISO. 'через N минут' — от now;
    иначе дата (по умолчанию сегодня) + время (по умолчанию через час от now)."""
    if minutes_from_now:
        return (now + timedelta(minutes=minutes_from_now)).isoformat(timespec="seconds")
    if not date_str and not time_str:
        # ни даты, ни времени — просто через час. Раньше собиралось как "сегодня + (now+1ч).время",
        # и в 23:30 получалось "сегодня 00:30" — в прошлом, напоминание срабатывало сразу.
        return (now + timedelta(hours=1)).isoformat(timespec="seconds")
    d = date_str or now.date().isoformat()
    if time_str:
        t = time_str
    else:
        later = now + timedelta(hours=1)
        t = later.strftime("%H:%M")
    dt = datetime.fromisoformat(f"{d}T{t}:00").replace(tzinfo=now.tzinfo)
    return dt.isoformat(timespec="seconds")


def match_single(candidates: list[dict]) -> tuple[dict | None, bool]:
    """candidates — результат db.find_open_tasks_like(). (задача, ambiguous):
    ровно одна — она и False; ноль — (None, False); больше одной — (None, True)."""
    if len(candidates) == 1:
        return candidates[0], False
    return None, len(candidates) > 1


def _when_prefix(task: dict) -> str:
    d, t = task.get("due_date"), task.get("due_time")
    if not d and not t:
        return ""
    when = (d[5:] if d else "") + (f" {t}" if t else "")
    return f"[{when.strip()}] "


def format_task_line(task: dict) -> str:
    # номер задачи (#id из базы) — чтобы можно было ответить «готово 3», не повторяя текст
    num = f"#{task['id']} " if task.get("id") else ""
    loop = "🔁 " if task.get("repeat") else ""
    return f"• {num}{_when_prefix(task)}{loop}{task['text']}"


_WEEKDAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
_WEEKDAYS_FULL = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]


def weekday_name(d: date) -> str:
    """«среда» — модели для «в пятницу», «каждый понедельник» и ответов по-человечески."""
    return _WEEKDAYS_FULL[d.weekday()]


def format_day(date_str: str) -> str:
    """«пн 12.10» — коротко, для «следующая задача»."""
    d = date.fromisoformat(date_str)
    return f"{_WEEKDAYS[d.weekday()]} {d:%d.%m}"


def list_title(date_str: str | None, today: date) -> str:
    """Заголовок списка по-человечески: «Сегодня, 23.09 (ср)», а не «На 2026-09-23»."""
    if not date_str:
        return "Все открытые задачи"
    d = date.fromisoformat(date_str)
    day = f"{d:%d.%m} ({_WEEKDAYS[d.weekday()]})"
    label = {0: "Сегодня", 1: "Завтра", -1: "Вчера"}.get((d - today).days)
    return f"{label}, {day}" if label else day


def format_task_list(tasks: list[dict], title: str) -> str:
    if not tasks:
        return f"{title}\n\nПусто."
    return title + "\n\n" + "\n".join(format_task_line(t) for t in tasks)


def goal_line(goal: dict | None, today: date) -> str | None:
    """«🎯 До 01.11: первые $500–1000. Осталось 30 дн.» — цель из settings (goal_text/goal_end).
    Без цели или с кривой датой — None (план уходит как раньше)."""
    if not goal or not goal.get("text") or not goal.get("end"):
        return None
    try:
        end = date.fromisoformat(goal["end"])
    except ValueError:
        return None
    left = (end - today).days
    head = f"🎯 До {end:%d.%m}: {goal['text']}."
    if left > 1:
        return f"{head} Осталось {left} дн."
    if left == 1:
        return f"{head} Остался 1 день."
    if left == 0:
        return f"{head} Сегодня последний день."
    return f"{head} Срок прошёл — пора подвести итог."


def overdue_line(task: dict, today: date) -> str:
    """Просроченная задача + сколько дней висит: «• #3 (2 дн.) …» — висящее видно сразу."""
    days = (today - date.fromisoformat(task["due_date"])).days if task.get("due_date") else 0
    base = format_task_line(task)
    return base.replace(f"#{task['id']} ", f"#{task['id']} ({days} дн.) ", 1) if days > 0 and task.get("id") else base


def format_morning_brief(today_tasks: list[dict], overdue_tasks: list[dict], date_str: str,
                         reminders: list[dict] | None = None, pulse: str | None = None,
                         goal: str | None = None, today: date | None = None) -> str:
    parts = [f"☀️ Доброе утро! План на {date_str}"]
    if goal:
        parts.append(goal)
    if overdue_tasks:
        lines = [overdue_line(t, today) if today else format_task_line(t) for t in overdue_tasks]
        parts.append("⚠️ Просрочено:\n" + "\n".join(lines))
    parts.append(
        "Сегодня:\n" + "\n".join(format_task_line(t) for t in today_tasks)
        if today_tasks else "На сегодня задач нет."
    )
    # напоминания, привязанные к задаче, уже видны в «Сегодня» по времени — не дублируем
    loose = [r for r in (reminders or []) if not r.get("task_id")]
    if loose:
        parts.append("⏰ Напоминания:\n" + "\n".join(
            f"• {r['fire_at'][11:16]} {r['text']}" for r in loose))
    if overdue_tasks or today_tasks:
        parts.append("Отметить: «готово 3» (номер из списка).")
    if pulse:  # сводка по проектам и сервисам — после задач: сначала «что делать», потом «как дела»
        parts.append(pulse)
    return "\n\n".join(parts)


def format_evening_check(open_tasks: list[dict], done_today: list[dict], today: date,
                         goal: str | None = None, week_done: int | None = None) -> str:
    """Вечерний вопрос: что закрыто, что висит, что делать с висящим. Без модели — только код.
    open_tasks — всё открытое на сегодня и просроченное; на воскресенье — строка про разбор недели."""
    parts = [f"🌙 Вечер. Закрыто сегодня: {len(done_today)}."]
    if goal:
        parts.append(goal)
    if open_tasks:
        lines = [overdue_line(t, today) if t.get("due_date") and t["due_date"] < today.isoformat()
                 else format_task_line(t) for t in open_tasks]
        parts.append("Не закрыто:\n" + "\n".join(lines))
        parts.append("Что с ними? «готово 3», «перенеси 3 на завтра» — или просто напиши, что помешало: "
                     "я передам это на разборе недели.")
    else:
        parts.append("Всё закрыто. Задачи на завтра — скажи мне или напиши Claude.")
    if today.weekday() == 6:  # воскресенье
        wk = f" За неделю закрыто: {week_done}." if week_done is not None else ""
        parts.append("🗓 Воскресенье — разбор недели." + wk +
                     " Открой сессию с Claude: что сделано, что нет, план на следующую.")
    return "\n\n".join(parts)


def format_ambiguous(candidates: list[dict]) -> str:
    return "Нашёл несколько похожих задач — ответь номером, например «готово " + \
        str(candidates[0]["id"]) + "»:\n\n" + "\n".join(format_task_line(t) for t in candidates)


def format_added(task_id: int, text: str, due_date: str | None, due_time: str | None,
                 reminder_at: str | None = None, repeat: str | None = None) -> str:
    when = _when_prefix({"due_date": due_date, "due_time": due_time})
    out = f"✅ Добавил (#{task_id}): {when}{text}"
    if repeat in REPEATS:
        out += f"\n🔁 Повторяю {REPEATS[repeat]}"
    if reminder_at:
        out += f"\n⏰ Напомню {reminder_at[5:16].replace('T', ' в ')}"
    return out


def format_completed(task: dict) -> str:
    return f"☑️ Готово: {task['text']}"


def format_cancelled(task: dict) -> str:
    return f"🗑 Отменил: {task['text']}" + (" (повтор остановлен)" if task.get("repeat") else "")


def format_rescheduled(task: dict, due_date: str | None, due_time: str | None) -> str:
    when = _when_prefix({"due_date": due_date, "due_time": due_time}) or "без даты "
    return f"📅 Перенёс «{task['text']}» → {when.strip()}"


def format_reminder_set(text: str, fire_at: str) -> str:
    return f"⏰ Напомню {fire_at[5:16].replace('T', ' в ')}: {text}"


def format_direction_logged(direction: str, text: str) -> str:
    return f"📋 Записал по {direction}: {text}"


def format_taxi_channel_added(identifier: str) -> str:
    return f"🚕 Добавил канал в TaxiChat_BY: @{identifier} (заработает со следующего прогона)"


def format_taxi_channels_list(channels: list[dict]) -> str:
    if not channels:
        return "🚕 Каналов такси пока нет."
    lines = []
    for c in channels:
        mark = "•" if c["active"] else "• (выкл)"
        title = f" — {c['title']}" if c.get("title") else ""
        lines.append(f"{mark} @{c['identifier']}{title}")
    return "🚕 Каналы TaxiChat_BY:\n\n" + "\n".join(lines)


def _direction_line(entry: dict) -> str:
    when = entry["created_at"][5:16].replace("T", " ")  # ММ-ДД ЧЧ:ММ, минское — уже пришло таким
    return f"• {when} — {entry['text']}"


def format_direction_status(direction: str, entries: list[dict]) -> str:
    if not entries:
        return f"По {direction} пока ничего не записано."
    return f"📋 {direction} — последние записи:\n\n" + "\n".join(_direction_line(e) for e in entries)


def build_direction_context(direction: str, vault_text: str | None, entries: list[dict]) -> str | None:
    """Заметка Vault (VAULT_DIRECTIONS[direction]) + журнал → текст для синтеза ответа.
    None, если данных нет вообще (тогда синтез не нужен — честный format_direction_status
    обходится без лишнего вызова OpenAI)."""
    parts = []
    if vault_text:
        note_name = VAULT_DIRECTIONS.get(direction, f"{direction}.md")
        parts.append(f"=== Заметка {note_name} из Vault ===\n" + vault_text.strip())
    if entries:
        parts.append("=== Недавние записи оперативного журнала ===\n" +
                      "\n".join(_direction_line(e) for e in entries))
    return "\n\n".join(parts) if parts else None


_TASK_REF_RE = re.compile(r"^\s*(?:задач[ауи]?\s*)?(?:№|#|номер\s*)?\s*(\d{1,6})\s*$", re.IGNORECASE)


def parse_task_ref(text: str | None) -> int | None:
    """«3» / «#3» / «№3» / «задачу 3» → 3 (номер задачи из списка); иначе None — искать по тексту."""
    m = _TASK_REF_RE.match(text or "")
    return int(m.group(1)) if m else None


def task_reminder_at(due_date: str | None, due_time: str | None, now: datetime) -> str | None:
    """Задача со временем сама напоминает о себе в это время (раньше «позвонить в банк завтра
    в 12» молча висела в списке). Без времени — не напоминаем: хватает утреннего плана.
    Время уже прошло — тоже нет (иначе напоминание сработает мгновенно)."""
    if not due_time:
        return None
    d = due_date or now.date().isoformat()
    dt = datetime.fromisoformat(f"{d}T{due_time}:00").replace(tzinfo=now.tzinfo)
    return dt.isoformat(timespec="seconds") if dt > now else None


SNOOZE_OPTIONS = [("15", "+15 мин"), ("60", "+1 час"), ("tmrw", "Завтра 9:00")]


def snooze_fire_at(kind: str, now: datetime) -> str | None:
    if kind == "tmrw":
        t = (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
        return t.isoformat(timespec="seconds")
    if kind.isdigit() and 0 < int(kind) <= 24 * 60:
        return (now + timedelta(minutes=int(kind))).isoformat(timespec="seconds")
    return None


def parse_callback(data: str | None) -> tuple[str, int, str] | None:
    """callback_data кнопки → (действие, id, аргумент). Формат "действие:id[:арг]", ≤64 байт."""
    parts = (data or "").split(":")
    # "postpub"/"postdrop" — кнопки очереди публикации TaxiChat_BY (2026-09-23): свои префиксы,
    # не "cancel", чтобы не столкнуться с отменой ЗАДАЧИ секретаря на том же формате id.
    # "modban:<user_id>" — «Забанить» под отчётом модерации комментариев (2026-10-01).
    # "igp:<№>:<1|0>" — Instagram BY Taxi: опубликовать / пропустить (2026-11-12, bot/igpost.py).
    # "orp:<id>:<1|2|0>" — ответ на приглашение BY Taxi: вариант 1/2 или «не отвечать» (2026-10-20, bot/outreach_talk.py).
    if len(parts) < 2 or parts[0] not in ("done", "cancel", "snooze", "ok", "postpub", "postdrop", "modban", "orp", "krd", "igp") \
            or not parts[1].isdigit():
        return None
    return parts[0], int(parts[1]), parts[2] if len(parts) > 2 else ""


def publish_overdue(publish_at_utc: str, now_utc: datetime, giveup_min: int) -> bool:
    """publish_at — 'YYYY-MM-DD HH:MM:SS' в UTC (SQLite datetime('now')). True, если с момента,
    когда пост должен был выйти, прошло больше giveup_min минут — пора перестать повторять."""
    try:
        due = datetime.strptime(publish_at_utc, "%Y-%m-%d %H:%M:%S").replace(tzinfo=now_utc.tzinfo)
    except (TypeError, ValueError):
        return True  # непонятная дата — не крутим повторы вечно
    return now_utc - due > timedelta(minutes=giveup_min)


def reminder_keyboard(reminder_id: int, task_id: int | None) -> dict:
    row1 = [{"text": t, "callback_data": f"snooze:{reminder_id}:{k}"} for k, t in SNOOZE_OPTIONS]
    first = ({"text": "✅ Готово", "callback_data": f"done:{task_id}"} if task_id
             else {"text": "👌 Понял", "callback_data": f"ok:{reminder_id}"})
    return {"inline_keyboard": [[first], row1]}


def task_keyboard(task_id: int) -> dict:
    return {"inline_keyboard": [[
        {"text": "✅ Готово", "callback_data": f"done:{task_id}"},
        {"text": "🗑 Отменить", "callback_data": f"cancel:{task_id}"},
    ]]}


# Команды из меню бота (/today и т.п.) — разбираются локально, без OpenAI: мгновенно и бесплатно.
BOT_COMMANDS = [
    ("today", "Задачи на сегодня"),
    ("tomorrow", "Задачи на завтра"),
    ("tasks", "Все открытые задачи"),
    ("status", "Как дела: сервисы и проекты"),
    ("help", "Что я умею"),
]


def parse_slash_command(text: str, today: date) -> dict | None:
    """'/today' (и '/today@Spihki_bot') → готовый intent; не команда → None.
    Незнакомая команда (/start, /clear и т.п.) → help, а не запрос к модели."""
    t = (text or "").strip()
    if not t.startswith("/"):
        return None
    cmd = t[1:].split()[0].split("@")[0].lower() if len(t) > 1 else ""
    base = {"text": "", "date": None, "time": None, "minutes_from_now": None, "direction": None, "repeat": None}
    if cmd == "today":
        return dict(base, action="list_tasks", date=today.isoformat())
    if cmd == "tomorrow":
        return dict(base, action="list_tasks", date=(today + timedelta(days=1)).isoformat())
    if cmd == "tasks":
        return dict(base, action="list_tasks")
    if cmd == "status":
        return dict(base, action="status_report")
    if cmd == "help":
        return dict(base, action="help", text="full")   # полный список — только по /help
    return dict(base, action="help")


TELEGRAM_MSG_LIMIT = 4000  # чуть меньше реальных 4096 — запас


def chunk_text(text: str, limit: int = TELEGRAM_MSG_LIMIT) -> list[str]:
    """Длинный текст → куски под лимит sendMessage, режем по границе строки, если она
    есть в разумных пределах (тот же алгоритм, что parser/format.py у TaxiChat_BY)."""
    if len(text) <= limit:
        return [text] if text else []
    chunks = []
    while text:
        if len(text) <= limit:
            chunks.append(text)
            break
        cut = text.rfind("\n", 0, limit)
        if cut < limit * 0.5:
            cut = limit
        chunks.append(text[:cut])
        text = text[cut:].lstrip("\n")
    return chunks


def daily_due(now: datetime, last_date: str | None, hour: int) -> bool:
    """Пора ли слать утренний план: после `hour` и сегодня ещё не слали. Тот же принцип,
    что daily_due у TaxiChat_BY — пропущенный час догоняется на следующей проверке."""
    return now.hour >= hour and last_date != now.strftime("%Y-%m-%d")


SHORT_HELP = "Не понял. Скажи по-другому. Примеры — /help."   # 18.10 владелец: без длинного приветствия

HELP_TEXT = (
    "Пиши обычным текстом или голосовым, например:\n"
    "• «добавь задачу позвонить в банк завтра в 12» — в 12:00 сам напомню\n"
    "• «что у меня сегодня» / «что завтра»\n"
    "• «готово — позвонить в банк» или «готово 3» (номер из списка)\n"
    "• «перенеси звонок в банк на пятницу»\n"
    "• «каждый понедельник в 10 проверить пульт Будни» — повторяющаяся задача "
    "(каждый день / по будням / раз в неделю / раз в месяц)\n"
    "• «напомни через 20 минут проверить духовку» — под напоминанием кнопки «отложить»\n"
    "• «запиши по EFT: получен запрос депозита» — журнал направления\n"
    "• «что по EFT» — последние записи + читаю живую заметку из Vault\n"
    "• «напомни про EFT через 3 дня, если не будет ответа» — обычное напоминание\n"
    "• «добавь канал такси taxichat_by2» — источник для дайджеста TaxiChat_BY\n"
    "• «какие каналы такси» — список подключённых\n"
    "• «как дела» или /status — всё ли работает и что по проектам за сутки\n"
    "• всё остальное — просто отвечу как помощник (вопрос, набросать текст, посоветовать)\n\n"
    "📋 Ежедневник с галочками — кнопка «Пульт» слева от поля ввода → «Ежедневник» "
    "(или кнопка под утренним планом). Там и в чате — одни и те же задачи.\n\n"
    "Направления, которые знаю (журнал + чтение Vault): " + ", ".join(VAULT_DIRECTIONS) + "."
)
