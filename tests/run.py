# изменено 2026-10-18 20:45
"""
Spihki — юнит-тесты чистых функций + SQLite-слоя (без сети, тот же принцип,
что у TaxiChat_BY).

    python3 -m tests.run
"""

from __future__ import annotations

import asyncio as _asyncio
import json
import os
import sys
import tempfile
import traceback
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_passed = 0
_failed = 0


def check(name: str, fn) -> None:
    global _passed, _failed
    try:
        fn()
        _passed += 1
        print(f"  ✓ {name}")
    except AssertionError as e:
        _failed += 1
        print(f"  ✗ {name} — {e}")
    except Exception as e:
        _failed += 1
        print(f"  ✗ {name} — {type(e).__name__}: {e}")
        traceback.print_exc()


def group(title: str) -> None:
    print(f"\n{title}")


MINSK_TZ = timezone(timedelta(hours=3))

# ──────────────────────────  bot.intents  ──────────────────────────

from bot import intents  # noqa: E402
from admin import taxi_db  # noqa: E402

group("bot.intents")

_TODAY = date(2026, 9, 22)


def _t_resolve_date():
    assert intents.resolve_date("today", _TODAY) == "2026-09-22"
    assert intents.resolve_date("tomorrow", _TODAY) == "2026-09-23"
    assert intents.resolve_date("2026-10-01", _TODAY) == "2026-10-01"
    assert intents.resolve_date(None, _TODAY) is None
    assert intents.resolve_date("послезавтра", _TODAY) is None  # модель не должна такое слать, но не падаем
    assert intents.resolve_date("2026-13-40", _TODAY) is None  # формат совпал, но дата невалидна — не пропускаем
check("resolve_date: today/tomorrow/ISO/мусор", _t_resolve_date)


def _t_normalize_time():
    assert intents.normalize_time("09:05") == "09:05"
    assert intents.normalize_time("23:59") == "23:59"
    assert intents.normalize_time("24:00") is None
    assert intents.normalize_time("9:5") is None
    assert intents.normalize_time(None) is None
    assert intents.normalize_time("") is None
check("normalize_time: строгий формат HH:MM", _t_normalize_time)


def _t_normalize_minutes():
    assert intents.normalize_minutes(20) == 20
    assert intents.normalize_minutes("45") == 45
    assert intents.normalize_minutes(0) is None
    assert intents.normalize_minutes(-5) is None
    assert intents.normalize_minutes(10**9) is None  # отсечка от бреда модели
    assert intents.normalize_minutes("не число") is None
    assert intents.normalize_minutes(None) is None
check("normalize_minutes: положительное и в разумных пределах", _t_normalize_minutes)


def _t_parse_intent_valid():
    raw = '{"action": "add_task", "text": " позвонить в банк ", "date": "tomorrow", "time": "12:00"}'
    r = intents.parse_intent(raw, _TODAY)
    assert r == {"action": "add_task", "text": "позвонить в банк", "date": "2026-09-23",
                 "time": "12:00", "minutes_from_now": None, "direction": None, "repeat": None}, r
check("parse_intent: нормальный JSON", _t_parse_intent_valid)


def _t_parse_intent_garbage():
    # непонятное — это разговор (chat), а не «команду не поняли»: справка на каждый вопрос раздражала
    assert intents.parse_intent("не json", _TODAY)["action"] == "chat"
    assert intents.parse_intent("[]", _TODAY)["action"] == "chat"
    assert intents.parse_intent('{"action": "delete_everything"}', _TODAY)["action"] == "chat"
    assert intents.parse_intent('{"action": "help"}', _TODAY)["action"] == "help"  # явная справка остаётся
    assert intents.parse_intent('{}', _TODAY) == {"action": "chat", "text": "", "date": None,
                                                    "time": None, "minutes_from_now": None, "direction": None,
                                                    "repeat": None}
check("parse_intent: мусор/неизвестное action → chat, не падает; явный help сохраняется", _t_parse_intent_garbage)


def _t_parse_intent_direction():
    raw = '{"action": "direction_log", "text": "запрос депозита", "direction": "eft"}'
    r = intents.parse_intent(raw, _TODAY)
    assert r["direction"] == "EFT", r  # регистронезависимо, канонический ключ
    assert intents.parse_intent('{"action": "direction_log", "direction": "марс"}', _TODAY)["direction"] is None
check("parse_intent: direction регистронезависимо → канонический ключ, мусор → None", _t_parse_intent_direction)


def _t_reminder_fire_at_relative():
    now = datetime(2026, 9, 22, 10, 0, 0, tzinfo=MINSK_TZ)
    got = intents.reminder_fire_at(None, None, 20, now)
    assert got == "2026-09-22T10:20:00+03:00", got
check("reminder_fire_at: 'через N минут' считает от now", _t_reminder_fire_at_relative)


def _t_reminder_fire_at_absolute():
    now = datetime(2026, 9, 22, 10, 0, 0, tzinfo=MINSK_TZ)
    assert intents.reminder_fire_at("2026-09-25", "15:30", None, now) == "2026-09-25T15:30:00+03:00"
    assert intents.reminder_fire_at(None, "18:00", None, now) == "2026-09-22T18:00:00+03:00"  # дата по умолчанию — сегодня
    # ни даты, ни времени — через час от now
    assert intents.reminder_fire_at(None, None, None, now) == "2026-09-22T11:00:00+03:00"
check("reminder_fire_at: дата по умолчанию сегодня, время по умолчанию 'через час'", _t_reminder_fire_at_absolute)


def _t_reminder_fire_at_near_midnight():
    # 23:30 без даты/времени — через час это уже завтра 00:30, а не "сегодня 00:30" (в прошлом)
    now = datetime(2026, 9, 22, 23, 30, tzinfo=MINSK_TZ)
    assert intents.reminder_fire_at(None, None, None, now) == "2026-09-23T00:30:00+03:00"
check("reminder_fire_at: около полуночи без даты — не в прошлом", _t_reminder_fire_at_near_midnight)


def _t_chunk_text():
    assert intents.chunk_text("") == []
    assert intents.chunk_text("коротко") == ["коротко"]
    long = "\n".join("строка %d " % i + "x" * 90 for i in range(200))
    parts = intents.chunk_text(long)
    assert len(parts) > 1 and all(len(p) <= intents.TELEGRAM_MSG_LIMIT for p in parts)
    assert "".join(parts).replace("\n", "") == long.replace("\n", "")
check("chunk_text: режет под лимит Telegram без потерь", _t_chunk_text)


def _t_py38_compat():
    # iMac — Python 3.8: asyncio.to_thread (3.9+) там нет, бот падал на каждом сообщении
    # (2026-09-23). Локально на свежем питоне это не видно — ловим по исходнику.
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for rel in ("bot/secretary.py", "admin/app.py", "obsidian/drive_client.py"):
        src = open(os.path.join(root, rel), encoding="utf-8").read()
        code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
        assert "asyncio.to_thread(" not in code, rel
check("совместимость с Python 3.8: нет asyncio.to_thread", _t_py38_compat)


def _t_task_ref():
    for t, n in [("3", 3), ("#3", 3), ("№ 12", 12), ("задачу 5", 5), (" 7 ", 7)]:
        assert intents.parse_task_ref(t) == n, t
    for t in ["позвонить в банк", "3 яблока", "", None]:
        assert intents.parse_task_ref(t) is None, t
check("parse_task_ref: номер задачи из текста, обычный текст — None", _t_task_ref)


def _t_task_reminder_at():
    now = datetime(2026, 9, 23, 14, 0, tzinfo=MINSK_TZ)
    assert intents.task_reminder_at("2026-09-24", "12:00", now) == "2026-09-24T12:00:00+03:00"
    assert intents.task_reminder_at(None, "18:30", now) == "2026-09-23T18:30:00+03:00"
    assert intents.task_reminder_at("2026-09-24", None, now) is None  # без времени — утренний план
    assert intents.task_reminder_at(None, "09:00", now) is None       # время уже прошло
check("task_reminder_at: задача со временем напоминает, без времени/в прошлом — нет", _t_task_reminder_at)


def _t_snooze_and_callback():
    now = datetime(2026, 9, 23, 22, 50, tzinfo=MINSK_TZ)
    assert intents.snooze_fire_at("15", now) == "2026-09-23T23:05:00+03:00"
    assert intents.snooze_fire_at("tmrw", now) == "2026-09-24T09:00:00+03:00"
    assert intents.snooze_fire_at("zzz", now) is None
    assert intents.parse_callback("snooze:12:60") == ("snooze", 12, "60")
    assert intents.parse_callback("done:5") == ("done", 5, "")
    assert intents.parse_callback("hack:1") is None and intents.parse_callback("done:x") is None
    kb = intents.reminder_keyboard(7, 3)
    datas = [b["callback_data"] for row in kb["inline_keyboard"] for b in row]
    assert "done:3" in datas and "snooze:7:tmrw" in datas
    assert all(len(d.encode()) <= 64 for d in datas)  # лимит Telegram на callback_data
    assert "ok:7" in [b["callback_data"] for row in intents.reminder_keyboard(7, None)["inline_keyboard"] for b in row]
check("snooze/кнопки: отложить на 15 мин/завтра, разбор callback_data", _t_snooze_and_callback)


def _t_slash_commands():
    today = date(2026, 9, 23)
    assert intents.parse_slash_command("/today", today)["date"] == "2026-09-23"
    assert intents.parse_slash_command("/tomorrow@Spihki_bot", today)["date"] == "2026-09-24"
    t = intents.parse_slash_command("/tasks", today)
    assert t["action"] == "list_tasks" and t["date"] is None
    assert intents.parse_slash_command("/start", today)["action"] == "help"
    assert intents.parse_slash_command("/clear", today)["action"] == "help"
    assert intents.parse_slash_command("/help", today)["text"] == "full" and intents.parse_slash_command("/start", today)["text"] == ""
    assert intents.parse_slash_command("добавь задачу", today) is None
check("slash-команды: /today /tomorrow /tasks локально, незнакомые → help", _t_slash_commands)


def _t_list_title_and_numbers():
    today = date(2026, 9, 23)
    assert intents.list_title("2026-09-23", today) == "Сегодня, 23.09 (ср)"
    assert intents.list_title("2026-09-24", today) == "Завтра, 24.09 (чт)"
    assert intents.list_title("2026-09-30", today) == "30.09 (ср)"
    assert intents.list_title(None, today) == "Все открытые задачи"
    assert intents.format_task_line({"id": 3, "text": "позвонить"}) == "• #3 позвонить"
    assert "готово 4" in intents.format_ambiguous([{"id": 4, "text": "a"}, {"id": 5, "text": "b"}])
check("list_title/номера: человеческий заголовок, #id в строке задачи", _t_list_title_and_numbers)


def _t_brief_with_reminders():
    out = intents.format_morning_brief(
        [{"id": 1, "text": "банк", "due_time": "12:00"}], [], "23.09.2026",
        [{"text": "выпить таблетку", "fire_at": "2026-09-23T10:00:00+03:00", "task_id": None},
         {"text": "банк", "fire_at": "2026-09-23T12:00:00+03:00", "task_id": 1}])
    assert "10:00 выпить таблетку" in out and out.count("банк") == 1  # напоминание задачи не дублируется
    assert "готово 3" in out
check("утренний план: отдельные напоминания дня, без дубля задачных", _t_brief_with_reminders)


def _t_publish_overdue():
    from datetime import timezone as _tz
    now = datetime(2026, 9, 23, 21, 0, tzinfo=_tz.utc)
    assert not intents.publish_overdue("2026-09-23 20:50:00", now, 30)  # 10 мин — ещё повторяем
    assert intents.publish_overdue("2026-09-23 20:20:00", now, 30)      # 40 мин — сдаёмся
    assert intents.publish_overdue("мусор", now, 30)
check("publish_overdue: повтор публикации до 30 мин, потом отмена", _t_publish_overdue)


def _t_normalize_channel():
    from admin import taxi_db
    for raw in ["taxichat_by", "@taxichat_by", "https://t.me/taxichat_by", "t.me/taxichat_by/",
                "https://t.me/s/taxichat_by/123", "telegram.me/taxichat_by?x=1", "  @taxichat_by "]:
        assert taxi_db.normalize_identifier(raw) == "taxichat_by", raw
    assert taxi_db.normalize_identifier("2047482625") == "2047482625"
check("normalize_identifier: @username и ссылки t.me → username", _t_normalize_channel)


def _t_add_channel_dedup():
    import os, sqlite3, tempfile
    from admin import taxi_db
    path = os.path.join(tempfile.mkdtemp(), "t.db")
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE channels (id INTEGER PRIMARY KEY, identifier TEXT NOT NULL UNIQUE, title TEXT, "
              "active INTEGER NOT NULL DEFAULT 1, last_msg_id INTEGER, added_at TEXT)")
    c.commit(); c.close()
    old = taxi_db.DB_PATH
    taxi_db.DB_PATH = path
    try:
        assert taxi_db.add_channel("Taxi_Chat", None) == "added"
        assert taxi_db.add_channel("Taxi_Chat", None) == "exists"
        assert taxi_db.add_channel("taxi_chat", None) == "exists"      # регистр не важен
        assert len(taxi_db.list_channels()) == 1
        assert taxi_db.deactivate_channel("Taxi_Chat")
        assert taxi_db.add_channel("taxi_chat", None) == "reactivated"  # выключенный можно включить
        assert taxi_db.list_channels()[0]["active"] == 1
    finally:
        taxi_db.DB_PATH = old
check("add_channel: повторная ссылка не добавляется (без учёта регистра)", _t_add_channel_dedup)


def _t_admin_token():
    from admin import auth
    assert auth.token_ok("abc", "abc")
    assert auth.token_ok(" abc ", "abc")
    assert not auth.token_ok("abd", "abc")
    assert not auth.token_ok(None, "abc") and not auth.token_ok("", "abc")
    assert not auth.token_ok("abc", "")  # токен на сервере не задан — запись закрыта для всех
check("admin.auth: токен на запись, fail-closed без SPIHKI_ADMIN_TOKEN", _t_admin_token)


def _t_format_direction():
    assert intents.format_direction_logged("EFT", "получен запрос депозита") == \
        "📋 Записал по EFT: получен запрос депозита"
    assert intents.format_direction_status("EFT", []) == "По EFT пока ничего не записано."
    out = intents.format_direction_status("EFT", [
        {"created_at": "2026-09-22T14:05:00+03:00", "text": "запрос депозита"},
        {"created_at": "2026-09-20T09:00:00+03:00", "text": "первая квота цен"},
    ])
    assert "09-22 14:05" in out and "запрос депозита" in out and "09-20 09:00" in out
check("format_direction_logged/format_direction_status: журнал по направлению", _t_format_direction)


def _t_taxi_channel_intent():
    assert intents.parse_intent('{"action": "taxi_channel_add", "text": "@new_taxi_chat"}', date(2026, 9, 23))["action"] == "taxi_channel_add"
    assert intents.parse_intent('{"action": "taxi_channel_list"}', date(2026, 9, 23))["action"] == "taxi_channel_list"
    assert intents.format_taxi_channel_added("taxichat_by2") == \
        "🚕 Добавил канал в TaxiChat_BY: @taxichat_by2 (заработает со следующего прогона)"
    assert intents.format_taxi_channels_list([]) == "🚕 Каналов такси пока нет."
    out = intents.format_taxi_channels_list([
        {"identifier": "taxichat_by", "title": "Основной чат", "active": 1},
        {"identifier": "old_chat", "title": None, "active": 0},
    ])
    assert "@taxichat_by — Основной чат" in out and "(выкл) @old_chat" in out, out
check("taxi_channel_add/list: разбор action + форматирование", _t_taxi_channel_intent)


def _t_vault_directions():
    assert intents.resolve_direction("eft") == "EFT"
    assert intents.resolve_direction("EFT") == "EFT"
    assert intents.resolve_direction("хозяйство-любань") == "Хозяйство-Любань"
    assert intents.resolve_direction("марс") is None
    assert intents.resolve_direction(None) is None
    assert set(intents.VAULT_DIRECTIONS) == {"АТК", "Хозяйство-Любань", "EFT", "TG-Studio", "Будни_BY"}
check("resolve_direction: регистронезависимо к фиксированному списку бизнесов claude.md", _t_vault_directions)


def _t_build_direction_context():
    assert intents.build_direction_context("EFT", None, []) is None
    ctx = intents.build_direction_context("EFT", "текст заметки Vault", [])
    assert "=== Заметка EFT.md из Vault ===" in ctx and "текст заметки Vault" in ctx
    ctx2 = intents.build_direction_context(
        "Будни_BY", None, [{"created_at": "2026-09-22T14:05:00+03:00", "text": "запись"}])
    assert "=== Недавние записи" in ctx2 and "запись" in ctx2
check("build_direction_context: заметка/журнал по отдельности и вместе, None если пусто",
      _t_build_direction_context)


def _t_is_reasoning_model():
    assert intents.is_reasoning_model("gpt-5-mini")
    assert intents.is_reasoning_model("gpt-5")
    assert intents.is_reasoning_model("o3-mini")
    assert intents.is_reasoning_model("o4-mini")
    assert not intents.is_reasoning_model("gpt-4o-mini")
    assert not intents.is_reasoning_model("gpt-4.1-mini")
    assert not intents.is_reasoning_model("gpt-3.5-turbo")
check("is_reasoning_model: gpt-5*/o1/o3/o4* да, gpt-4*/3.5 нет", _t_is_reasoning_model)


def _t_reasoning_effort_for():
    assert intents.is_reasoning_model("gpt-6-luna")
    assert intents.reasoning_effort_for("gpt-6-luna") == "none"
    assert intents.reasoning_effort_for("gpt-5.6-luna") == "none"
    assert intents.reasoning_effort_for("gpt-5-mini") == "minimal"
    assert intents.reasoning_effort_for("o4-mini") == "minimal"
check("reasoning_effort_for: gpt-6*/gpt-5.x — none, gpt-5/o — minimal", _t_reasoning_effort_for)


def _t_daily_due():
    d = lambda h, day="22": datetime(2026, 9, int(day), h, 0, tzinfo=MINSK_TZ)  # noqa: E731
    assert not intents.daily_due(d(6), None, 7)             # ещё рано
    assert intents.daily_due(d(7), None, 7)                 # пора, ещё не слали
    assert intents.daily_due(d(10), "2026-09-21", 7)        # пропустили утро — догоняем
    assert not intents.daily_due(d(12), "2026-09-22", 7)    # сегодня уже слали
check("daily_due: после часа и раз в сутки, пропуск догоняется", _t_daily_due)


def _t_match_single():
    assert intents.match_single([]) == (None, False)
    assert intents.match_single([{"id": 1}]) == ({"id": 1}, False)
    assert intents.match_single([{"id": 1}, {"id": 2}]) == (None, True)
check("match_single: ровно один / ноль / несколько", _t_match_single)


def _t_format_task_line():
    assert intents.format_task_line({"text": "просто текст"}) == "• просто текст"
    assert intents.format_task_line({"text": "со временем", "due_time": "09:30"}) == "• [09:30] со временем"
    assert intents.format_task_line(
        {"text": "с датой и временем", "due_date": "2026-09-25", "due_time": "14:00"}
    ) == "• [09-25 14:00] с датой и временем"
check("format_task_line: без даты/со временем/с датой и временем", _t_format_task_line)


def _t_format_task_list_empty():
    assert intents.format_task_list([], "Сегодня") == "Сегодня\n\nПусто."
check("format_task_list: пустой список — честно 'Пусто'", _t_format_task_list_empty)


def _t_format_morning_brief():
    today = [{"text": "А", "due_time": "10:00"}]
    overdue = [{"text": "Б", "due_date": "2026-09-20"}]
    out = intents.format_morning_brief(today, overdue, "22.09.2026")
    assert "Доброе утро" in out and "Просрочено" in out and "09-20" in out and "10:00" in out
check("format_morning_brief: просроченное и сегодняшнее вместе", _t_format_morning_brief)


def _t_format_morning_brief_empty():
    out = intents.format_morning_brief([], [], "22.09.2026")
    assert "На сегодня задач нет" in out and "Просрочено" not in out
check("format_morning_brief: пустой день не пишет 'Просрочено'", _t_format_morning_brief_empty)


# ──────────────────────────  obsidian.daily_note  ──────────────────────────

from obsidian import daily_note  # noqa: E402

group("obsidian.daily_note")


def _t_build_daily_note_full():
    fn, content = daily_note.build_daily_note(
        "2026-09-22",
        done=[{"text": "позвонить в банк"}],
        added=[{"text": "написать отчёт", "due_date": "2026-09-25"}],
        open_tasks=[{"text": "старая задача"}],
    )
    assert fn == "2026-09-22_Секретарь-итог-дня.md"
    assert content.startswith("---\ndate: 2026-09-22\nproject: Мета/Секретарь\n")
    assert "tags: [секретарь, ежедневник, итог-дня]" in content
    assert "## Сделано" in content and "позвонить в банк" in content
    assert "## Добавлено" in content and "написать отчёт (на 2026-09-25)" in content
    assert "## Осталось открытым" in content and "старая задача" in content
    assert content.endswith("[[Spihki_bot]]\n")
check("build_daily_note: все три раздела, дата в имени файла", _t_build_daily_note_full)


def _t_build_daily_note_empty():
    _, content = daily_note.build_daily_note("2026-09-22", [], [], [])
    assert "Без изменений — задач не было." in content
    assert "## Сделано" not in content and "## Добавлено" not in content
check("build_daily_note: пустой день — честно, без пустых разделов", _t_build_daily_note_empty)


# ──────────────────────────  db.db (только stdlib)  ──────────────────────────

group("db.db")

_tmpdir = tempfile.mkdtemp(prefix="secretary_test_")
os.environ["SECRETARY_DB_PATH"] = os.path.join(_tmpdir, "test.db")
from db import db  # noqa: E402


def _t_schema_and_ping():
    db.ensure_schema()
    assert db.ping() is True
check("ensure_schema + ping на свежей БД", _t_schema_and_ping)


def _t_settings_roundtrip():
    db.set_setting("last_update_id", "100")
    db.set_setting("last_update_id", "200")  # upsert
    assert db.get_setting("last_update_id") == "200"
    assert len(db.q("SELECT * FROM settings WHERE key='last_update_id'")) == 1
check("get_setting/set_setting: upsert, не дублирует", _t_settings_roundtrip)


def _t_tasks_roundtrip():
    tid = db.add_task("позвонить в банк", "2026-09-23", "12:00")
    assert db.open_tasks("2026-09-23") and db.open_tasks("2026-09-23")[0]["id"] == tid
    db.set_task_status(tid, "done")
    assert db.open_tasks("2026-09-23") == []
    assert db.q("SELECT status, completed_at FROM tasks WHERE id=?", (tid,))[0]["status"] == "done"
check("add_task/open_tasks/set_task_status: полный цикл", _t_tasks_roundtrip)


def _t_reschedule_and_find():
    tid = db.add_task("написать отчёт", None, None)
    matches = db.find_open_tasks_like("отчёт")
    assert len(matches) == 1 and matches[0]["id"] == tid
    db.reschedule_task(tid, "2026-09-30", "09:00")
    assert db.q("SELECT due_date, due_time FROM tasks WHERE id=?", (tid,))[0] == {
        "due_date": "2026-09-30", "due_time": "09:00"}
check("find_open_tasks_like + reschedule_task", _t_reschedule_and_find)


def _t_reminders():
    rid = db.add_reminder("проверить духовку", "2026-09-22T11:00:00+03:00")
    assert len(db.due_reminders("2026-09-22T11:00:00+03:00")) == 1
    assert db.due_reminders("2026-09-22T10:00:00+03:00") == []  # ещё не наступило
    db.mark_reminder_sent(rid)
    assert db.due_reminders("2026-09-22T12:00:00+03:00") == []  # уже отправлено
check("add_reminder/due_reminders/mark_reminder_sent", _t_reminders)


def _t_completed_created_on_timezone_boundary():
    # база в тестах общая (см. _tmpdir ниже) — другие тесты тоже создают задачи с реальным
    # datetime('now'), поэтому проверяем присутствие/отсутствие СВОЕЙ записи по тексту,
    # а не точный счёт строк на дату.

    # created_at хранится через datetime('now') — UTC. 20:30 UTC = 23:30 Минск, тот же день.
    db.execute("INSERT INTO tasks (text, status, created_at) VALUES (?, 'open', ?)",
               ("XYZ поздний вечер", "2026-09-22 20:30:00"))
    assert "XYZ поздний вечер" in [t["text"] for t in db.tasks_created_on("2026-09-22")]

    # 21:30 UTC = 00:30 Минск СЛЕДУЮЩИХ суток — именно тот сдвиг, что и ловили у TaxiChat_BY.
    db.execute("INSERT INTO tasks (text, status, created_at) VALUES (?, 'open', ?)",
               ("XYZ сразу после полуночи по Минску", "2026-09-22 21:30:00"))
    assert "XYZ сразу после полуночи по Минску" in [t["text"] for t in db.tasks_created_on("2026-09-23")]
    assert "XYZ сразу после полуночи по Минску" not in [t["text"] for t in db.tasks_created_on("2026-09-22")]

    tid = db.add_task("XYZ завершённая под полночь", None, None)
    db.execute("UPDATE tasks SET status='done', completed_at=? WHERE id=?", ("2026-09-22 21:15:00", tid))
    assert "XYZ завершённая под полночь" in [t["text"] for t in db.tasks_completed_on("2026-09-23")]
check("tasks_created_on/tasks_completed_on: сдвиг UTC→Минск на границе полуночи", _t_completed_created_on_timezone_boundary)


def _t_direction_log():
    db.add_direction_entry("EFT", "первая запись EFT", "2026-09-20T09:00:00+03:00")
    db.add_direction_entry("EFT", "вторая запись EFT", "2026-09-22T14:05:00+03:00")
    db.add_direction_entry("Будни_BY", "запись Будни", "2026-09-22T10:00:00+03:00")
    entries = db.recent_direction_entries("EFT")
    assert entries[0]["text"] == "вторая запись EFT"  # свежие первыми
    assert entries[1]["text"] == "первая запись EFT"
    assert len(db.recent_direction_entries("EFT", limit=1)) == 1
    # разные направления не путаются
    budni = db.recent_direction_entries("Будни_BY")
    assert len(budni) == 1 and budni[0]["text"] == "запись Будни"
check("add_direction_entry/recent_direction_entries: свежие первыми, лимит, направления не путаются",
      _t_direction_log)


def _t_project_status():
    assert db.get_project_status("EFT") is None
    db.set_project_status("EFT", "Сделано: A\nНадо: B", "2026-09-22T06:00:00+03:00")
    got = db.get_project_status("EFT")
    assert got["summary"] == "Сделано: A\nНадо: B" and got["updated_at"] == "2026-09-22T06:00:00+03:00"
    db.set_project_status("EFT", "Сделано: A2\nНадо: B2", "2026-09-23T06:00:00+03:00")  # upsert, не дублирует
    assert len(db.q("SELECT * FROM project_status WHERE direction='EFT'")) == 1
    assert db.get_project_status("EFT")["summary"] == "Сделано: A2\nНадо: B2"
    db.set_project_status("Будни_BY", "Сделано: C\nНадо: D", "2026-09-22T06:00:00+03:00")
    all_rows = db.all_project_status()
    assert {r["direction"] for r in all_rows} >= {"EFT", "Будни_BY"}
    db.set_project_status("Такси", "Статус: x", "2026-10-08T06:00:00+03:00")
    assert db.all_project_status()[0]["direction"] == "Такси", "Такси — первым в хабе"
check("set_project_status/get_project_status/all_project_status: upsert, не дублирует", _t_project_status)


def _t_heartbeat():
    db.heartbeat("secretary", "ok")
    db.heartbeat("secretary", "ok2")
    rows = db.q("SELECT * FROM heartbeats WHERE worker='secretary'")
    assert len(rows) == 1 and rows[0]["detail"] == "ok2"
check("heartbeat: upsert по worker", _t_heartbeat)


def _t_all_heartbeats_age():
    db.execute("DELETE FROM heartbeats")
    db.execute("INSERT INTO heartbeats (worker, beat_at, detail) VALUES (?, datetime('now'), ?)",
               ("fresh", "{}"))
    db.execute("INSERT INTO heartbeats (worker, beat_at, detail) VALUES (?, datetime('now', '-2 hours'), ?)",
               ("old", "{}"))
    rows = {r["worker"]: r for r in db.all_heartbeats()}
    assert rows["fresh"]["age_seconds"] < 5, rows["fresh"]
    assert 7100 < rows["old"]["age_seconds"] < 7300, rows["old"]  # ~2 часа с запасом на выполнение теста
check("all_heartbeats: считает возраст в секундах от UTC datetime('now')", _t_all_heartbeats_age)


def _t_task_reminders_db():
    tid = db.add_task("проверка напоминания", "2026-09-24", "12:00")
    db.add_reminder("проверка напоминания", "2026-09-24T12:00:00+03:00", tid)
    assert db.get_task(tid)["text"] == "проверка напоминания"
    assert len(db.pending_reminders_on("2026-09-24")) >= 1
    db.drop_pending_task_reminders(tid)
    assert not [r for r in db.pending_reminders_on("2026-09-24") if r["task_id"] == tid]
    rid = db.add_reminder("свободное", "2026-09-24T10:00:00+03:00")
    assert db.get_reminder(rid)["task_id"] is None
check("reminders: снятие напоминаний задачи, напоминания на дату", _t_task_reminders_db)


# ──────────────────────────  admin.taxi_db: channel_posts (очередь публикации)  ──────────

group("admin.taxi_db: channel_posts")

import sqlite3  # noqa: E402

_taxi_tmp = tempfile.mkdtemp(prefix="taxi_channel_posts_test_")
_taxi_db_path = os.path.join(_taxi_tmp, "taxidigest_test.db")
with sqlite3.connect(_taxi_db_path) as _c:
    _c.execute("""CREATE TABLE channel_posts (
        id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL DEFAULT (datetime('now')),
        slice_id INTEGER, text TEXT NOT NULL, draft_text TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending', publish_at TEXT NOT NULL,
        draft_message_id INTEGER, channel_message_id INTEGER)""")
taxi_db.DB_PATH = _taxi_db_path  # тест переставляет путь модуля напрямую — тот же приём,
                                 # что db.DB_PATH в тестах TaxiChat_BY (изолированная временная база)


def _insert_pending(publish_offset_minutes: int) -> int:
    with sqlite3.connect(_taxi_db_path) as c:
        cur = c.execute(
            "INSERT INTO channel_posts (text, draft_text, publish_at) VALUES (?, ?, datetime('now', ?))",
            ("текст в канал", "черновик владельцу", f"{publish_offset_minutes:+d} minutes"))
        return cur.lastrowid


def _t_taxi_db_channel_posts_basic():
    pid = _insert_pending(+15)  # ещё не пора
    assert taxi_db.get_channel_post(pid)["status"] == "pending"
    assert taxi_db.get_channel_post(999999) is None
    assert pid not in [r["id"] for r in taxi_db.due_channel_posts()]  # публикация через 15 мин — рано
check("get_channel_post/due_channel_posts: не публикуем раньше времени", _t_taxi_db_channel_posts_basic)


def _t_taxi_db_due_and_publish():
    pid = _insert_pending(-1)  # минута назад — пора
    due_ids = [r["id"] for r in taxi_db.due_channel_posts()]
    assert pid in due_ids, due_ids
    taxi_db.mark_channel_post_published(pid, 12345)
    row = taxi_db.get_channel_post(pid)
    assert row["status"] == "published" and row["channel_message_id"] == 12345
    assert pid not in [r["id"] for r in taxi_db.due_channel_posts()]  # опубликованный больше не всплывает
check("due_channel_posts/mark_channel_post_published: публикуем ровно один раз", _t_taxi_db_due_and_publish)


def _t_taxi_db_cancel_and_reply_lookup():
    pid = _insert_pending(+15)
    with sqlite3.connect(_taxi_db_path) as c:
        c.execute("UPDATE channel_posts SET draft_message_id=? WHERE id=?", (555, pid))
    assert taxi_db.find_pending_post_by_draft_message(555)["id"] == pid
    assert taxi_db.find_pending_post_by_draft_message(1) is None  # чужой message_id — не найден
    assert taxi_db.cancel_channel_post(pid) is True
    assert taxi_db.get_channel_post(pid)["status"] == "cancelled"
    assert taxi_db.cancel_channel_post(pid) is False  # повторная отмена — уже не pending, ничего не делает
    assert taxi_db.find_pending_post_by_draft_message(555) is None  # отменённый — реплаем уже не найдут
check("cancel_channel_post/find_pending_post_by_draft_message: только pending, идемпотентно", _t_taxi_db_cancel_and_reply_lookup)


def _t_taxi_db_update_text_resets_timer():
    pid = _insert_pending(+15)
    assert taxi_db.update_channel_post_text(pid, "новый текст", 15) is True
    row = taxi_db.get_channel_post(pid)
    assert row["text"] == "новый текст"
    pid2 = _insert_pending(-1)
    taxi_db.mark_channel_post_published(pid2, 1)
    assert taxi_db.update_channel_post_text(pid2, "поздно", 15) is False  # уже не pending — правка не проходит
    assert taxi_db.get_channel_post(pid2)["text"] != "поздно"
check("update_channel_post_text: правит только pending, таймер сдвигается заново", _t_taxi_db_update_text_resets_timer)


def _t_parse_callback_post_actions():
    assert intents.parse_callback("postpub:42") == ("postpub", 42, "")
    assert intents.parse_callback("postdrop:7") == ("postdrop", 7, "")
check("parse_callback: postpub/postdrop из очереди TaxiChat_BY", _t_parse_callback_post_actions)


# ──────────────────────────  хаб: вход через Telegram (admin/auth.py)  ──────────────────────────

import hashlib as _hashlib  # noqa: E402
import hmac as _hmac  # noqa: E402
import json as _json  # noqa: E402
import time as _time  # noqa: E402
import urllib.parse as _up  # noqa: E402

from admin import auth as _auth  # noqa: E402


def _signed_init_data(bot_token: str, user_id: int, auth_date: int) -> str:
    """initData, подписанная так же, как её подписывает Telegram."""
    fields = {"auth_date": str(auth_date), "query_id": "AAE",
              "user": _json.dumps({"id": user_id, "first_name": "владелец"}, ensure_ascii=False)}
    dcs = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = _hmac.new(b"WebAppData", bot_token.encode(), _hashlib.sha256).digest()
    fields["hash"] = _hmac.new(secret, dcs.encode(), _hashlib.sha256).hexdigest()
    return _up.urlencode(fields, quote_via=_up.quote)  # как Telegram: пробел → %20, не +


def _t_auth_init_data():
    now = int(_time.time())
    good = _signed_init_data("123:ABC", 42, now)
    assert _auth.verify_init_data(good, "123:ABC")["id"] == 42
    assert _auth.verify_init_data(good, "999:XYZ") is None, "чужой бот"
    assert _auth.verify_init_data(good.replace("42", "43"), "123:ABC") is None, "подменённый user"
    assert _auth.verify_init_data(_signed_init_data("123:ABC", 42, now - 2 * 86400), "123:ABC") is None, "протухла"
    assert _auth.is_admin(None, good, admin_id="42", bot_token="123:ABC")
    assert not _auth.is_admin(None, _signed_init_data("123:ABC", 7, now), admin_id="42", bot_token="123:ABC"), "не владелец"
    assert not _auth.is_admin(None, None, admin_id="42", bot_token="123:ABC")
    assert not _auth.is_admin(None, good, admin_id="", bot_token="123:ABC"), "без ADMIN_CHAT_ID — закрыто"


check("auth: initData — подпись, чужой бот/пользователь, срок, только id владельца", _t_auth_init_data)


def _t_auth_token():
    os.environ["SPIHKI_ADMIN_TOKEN"] = "секрет-1"
    try:
        assert _auth.is_admin("секрет-1", None, admin_id="42", bot_token="x")
        assert not _auth.is_admin("не-тот", None, admin_id="42", bot_token="x")
    finally:
        del os.environ["SPIHKI_ADMIN_TOKEN"]
    assert not _auth.token_ok("что-угодно"), "без SPIHKI_ADMIN_TOKEN — закрыто"


check("auth: токен из браузера (в т.ч. не-ASCII), без переменной — закрыто", _t_auth_token)


# ──────────────────────────  пульт ДронНовостей (admin/drones_db.py)  ──────────────────────────

import sqlite3 as _sqlite3  # noqa: E402

from admin import drones_db as _ddb  # noqa: E402

_DRONES_SCHEMA = """
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE items (unit_key TEXT PRIMARY KEY, msg_ids TEXT NOT NULL, text_msg_id INTEGER NOT NULL,
  source_date TEXT, title TEXT, preview TEXT, media TEXT, score INTEGER, tags TEXT, reason TEXT,
  status TEXT NOT NULL, publish_at TEXT, collected_at TEXT NOT NULL DEFAULT (datetime('now')),
  published_at TEXT, target_msg_ids TEXT, attempts INTEGER NOT NULL DEFAULT 0, error TEXT);
CREATE TABLE heartbeats (worker TEXT PRIMARY KEY, beat_at TEXT NOT NULL, detail TEXT);
"""


def _drones_db_fresh():
    path = os.path.join(tempfile.mkdtemp(), "dronenews.db")
    c = _sqlite3.connect(path)
    c.executescript(_DRONES_SCHEMA)
    for k, st, sc in (("a", "candidate", 5), ("b", "candidate", 8), ("r", "rejected", 2)):
        c.execute("INSERT INTO items(unit_key, msg_ids, text_msg_id, title, score, tags, status) "
                  "VALUES(?, '[1]', 1, ?, ?, '[\"#робот\"]', ?)", (k, k, sc, st))
    c.commit()
    c.close()
    _ddb.DB_PATH = path


def _t_drones_settings_validation():
    _drones_db_fresh()
    s = _ddb.update_settings({"publish_times": ["9:05", "18:00", "18:00"], "hashtags": ["агро дрон", "#робот"]})
    assert s["publish_times"] == ["09:05", "18:00"], s["publish_times"]
    assert s["hashtags"] == ["#агро_дрон", "#робот"], s["hashtags"]
    for bad in ({"publish_times": ["24:00"]}, {"collect_hour": 25}, {"filter": "x"},
                {"hashtags": ["#с-дефисом"]}, {"hashtags": []}, {"reserve_days": 0}):
        try:
            _ddb.update_settings(bad)
            raise AssertionError(f"пропустил {bad}")
        except _ddb.PultError:
            pass


check("drones: настройки пульта — нормализация и отказ на мусор", _t_drones_settings_validation)


def _t_drones_item_actions():
    _drones_db_fresh()
    _ddb.update_settings({"publish_times": ["23:59"]})
    now = _ddb.now_minsk()
    if now.hour == 23 and now.minute >= 58:
        return  # слот 23:59 уже прошёл — проверять нечего
    o = _ddb.item_action("a", "schedule")
    assert [i["unit_key"] for i in o["queue"]] == ["a"]
    try:
        _ddb.item_action("b", "schedule")
        raise AssertionError("второй пост в единственный слот")
    except _ddb.PultError:
        pass
    o = _ddb.item_action("b", "publish_now")
    assert {i["unit_key"] for i in o["queue"]} == {"a", "b"}
    o = _ddb.item_action("a", "remove")
    assert [i["unit_key"] for i in o["queue"]] == ["b"] and o["stats"]["counts"].get("removed") == 1
    o = _ddb.item_action("r", "restore")
    assert "r" in [i["unit_key"] for i in o["reserve"]]
    _ddb.request_collect()
    assert _ddb.settings()["collect_requested"]
    assert _ddb.hub_summary()["in_queue"] == 1


check("drones: в очередь/сейчас/убрать/вернуть, слот не занимается дважды", _t_drones_item_actions)


def _t_drones_approve_hold():
    _drones_db_fresh()
    c = _sqlite3.connect(_ddb.DB_PATH)
    fresh = datetime.now(timezone.utc).isoformat()
    old = (datetime.now(timezone.utc) - timedelta(days=60)).isoformat()
    for k, d in (("ruF", fresh), ("ruO", old)):
        c.execute("INSERT INTO items(unit_key, msg_ids, text_msg_id, title, score, tags, status, source_date) "
                  "VALUES(?, '[1]', 1, ?, 6, '[]', 'hold', ?)", (k, k, d))
    c.commit()
    c.close()
    o = _ddb.overview()
    assert {i["unit_key"] for i in o["hold"]} == {"ruF", "ruO"} and o["stats"]["hold"] == 2
    o = _ddb.item_action("ruF", "approve")
    assert "ruF" in [i["unit_key"] for i in o["reserve"]], "свежий → резерв"
    o = _ddb.item_action("ruO", "approve")
    assert "ruO" in [i["unit_key"] for i in o["archive"]], "старый → архив"
    try:
        _ddb.item_action("a", "approve")
        raise AssertionError("разрешил пост, который не ждал разрешения")
    except _ddb.PultError:
        pass


check("drones: «Разрешить» — свежий в резерв, старый в архив", _t_drones_approve_hold)



# ──────────────────────────  пульт такси (admin/taxi_db.py, 2026-09-27)  ──────────────────────────

_TAXI_PULT_SCHEMA = """
CREATE TABLE channels (id INTEGER PRIMARY KEY AUTOINCREMENT, identifier TEXT UNIQUE NOT NULL, title TEXT,
  active INTEGER NOT NULL DEFAULT 1, last_msg_id INTEGER, added_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE raw_messages (channel TEXT NOT NULL, msg_id INTEGER NOT NULL, posted_at TEXT NOT NULL, text TEXT,
  PRIMARY KEY (channel, msg_id));
CREATE TABLE slices (id INTEGER PRIMARY KEY AUTOINCREMENT, run_at TEXT NOT NULL DEFAULT (datetime('now')),
  from_at TEXT, to_at TEXT, message_count INTEGER NOT NULL, tension INTEGER, tension_note TEXT,
  alert INTEGER NOT NULL DEFAULT 0);
CREATE TABLE slice_items (id INTEGER PRIMARY KEY AUTOINCREMENT, slice_id INTEGER NOT NULL, section TEXT NOT NULL,
  text TEXT NOT NULL, is_alert INTEGER NOT NULL DEFAULT 0);
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE channel_posts (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL DEFAULT (datetime('now')),
  slice_id INTEGER, text TEXT NOT NULL, draft_text TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
  publish_at TEXT NOT NULL, draft_message_id INTEGER, channel_message_id INTEGER);
CREATE TABLE heartbeats (worker TEXT PRIMARY KEY, beat_at TEXT NOT NULL, detail TEXT);
"""


def _t_taxi_pult():
    saved = taxi_db.DB_PATH
    path = os.path.join(tempfile.mkdtemp(), "taxidigest.db")
    today = datetime.now(taxi_db.MINSK).date().isoformat()
    with sqlite3.connect(path) as c:
        c.executescript(_TAXI_PULT_SCHEMA)
        c.execute("INSERT INTO channels(identifier, title) VALUES('taxichat_by', 'Такси комьюнити')")
        for i in range(5):
            c.execute("INSERT INTO raw_messages VALUES('taxichat_by', ?, ?, 'x')", (i, f"{today}T1{i}:00:00+03:00"))
        c.execute("INSERT INTO raw_messages VALUES('taxichat_by', 99, '2000-01-01T10:00:00+03:00', 'старое')")
        c.execute("INSERT INTO slices(from_at, to_at, message_count, tension, tension_note, alert) "
                  "VALUES(?, ?, 5, 7, 'спор о кэфах', 1)", (f"{today}T10:00:00+03:00", f"{today}T14:00:00+03:00"))
        c.execute("INSERT INTO slice_items(slice_id, section, text) VALUES(1, 'tariffs', 'Кэф 1.4 вечером')")
        c.execute("INSERT INTO channel_posts(text, draft_text, publish_at) VALUES('🚕 Пост\nтекст', 'd', datetime('now','+10 minutes'))")
        c.execute("INSERT INTO channel_posts(text, draft_text, publish_at, status) VALUES('старый', 'd', datetime('now'), 'published')")
        c.execute("INSERT INTO heartbeats VALUES('digest', datetime('now'), '{}')")
    taxi_db.DB_PATH = path
    try:
        o = taxi_db.pult_overview()
        assert o["stats"]["messages_today"] == 5, o["stats"]
        assert o["stats"]["tension"] == 7 and o["stats"]["posts_today"] == 1, o["stats"]
        assert o["slices"][0]["items"][0]["section"] == "Кэфы, мотивация, тарифы"
        assert len(o["queue"]) == 1 and o["settings"]["daily_hour"] == 21 and o["settings"]["hourly_posts"] is True
        s = taxi_db.update_pult_settings({"hourly_posts": False, "daily_hour": 20, "alert_tension": 7,
                                          "channel_delay_min": 5, "daily_enabled": False})
        assert (s["hourly_posts"], s["daily_hour"], s["alert_tension"], s["channel_delay_min"], s["daily_enabled"]) \
            == (False, 20, 7, 5, False), s
        with sqlite3.connect(path) as c:  # ровно те ключи, что читает TaxiChat_BY (_cfg_int)
            keys = {r[0]: r[1] for r in c.execute("SELECT key, value FROM settings")}
        assert keys == {"cfg_hourly_posts": "0", "cfg_daily_hour": "20", "cfg_alert_tension": "7",
                        "cfg_channel_delay_min": "5", "cfg_daily_enabled": "0"}, keys
        for bad in ({"daily_hour": 24}, {"alert_tension": 3}, {"channel_delay_min": 500}):
            try:
                taxi_db.update_pult_settings(bad)
                raise AssertionError(f"пропустил {bad}")
            except taxi_db.PultError:
                pass
        pid = o["queue"][0]["id"]
        taxi_db.post_action(pid, "publish_now")
        assert [r["id"] for r in taxi_db.due_channel_posts()] == [pid], "«Сейчас» → секретарь опубликует на ближайшей проверке"
        o = taxi_db.post_action(pid, "cancel")
        assert not o["queue"] and not taxi_db.due_channel_posts()
        try:
            taxi_db.post_action(pid, "cancel")
            raise AssertionError("повторная отмена")
        except taxi_db.PultError:
            pass
        assert taxi_db.hub_summary()["messages_today"] == 5
    finally:
        taxi_db.DB_PATH = saved


check("taxi пульт: сводка дня, настройки cfg_* (ключи как у TaxiChat_BY), сейчас/отменить", _t_taxi_pult)


# ──────────────────────────  2026-09-30: повторы, разговор, сторож, пульс, доступ  ──────────────────────────

group("повторяющиеся задачи")


def _t_repeat_normalize():
    assert intents.normalize_repeat("Daily") == "daily" and intents.normalize_repeat(" weekdays ") == "weekdays"
    assert intents.normalize_repeat("weekly") == "weekly" and intents.normalize_repeat("monthly") == "monthly"
    assert intents.normalize_repeat("null") is None and intents.normalize_repeat(None) is None
    assert intents.normalize_repeat("hourly") is None and intents.normalize_repeat("") is None
    r = intents.parse_intent('{"action":"add_task","text":"пульт","repeat":"weekly","date":"2026-10-05"}', _TODAY)
    assert r["repeat"] == "weekly"
    assert intents.parse_intent('{"action":"add_task","text":"x","repeat":"вечно"}', _TODAY)["repeat"] is None
check("repeat: нормализация, мусор → None", _t_repeat_normalize)


def _t_next_due():
    d = lambda y, m, dd: date(y, m, dd)  # noqa: E731
    # заранее (в пт закрыли задачу на пн): следующая — через неделю после срока, а не тот же пн
    assert intents.next_due("2026-10-05", "weekly", d(2026, 10, 2)) == "2026-10-12"
    # просрочена (пн 21.09, сегодня ср 30.09): ближайший её день недели, не «вчера»
    assert intents.next_due("2026-09-21", "weekly", d(2026, 9, 30)) == "2026-10-05"
    assert intents.next_due("2026-09-30", "daily", d(2026, 9, 30)) == "2026-10-01"
    assert intents.next_due("2026-09-25", "daily", d(2026, 9, 30)) == "2026-10-01"  # просрочена — на завтра
    assert intents.next_due("2026-10-02", "weekdays", d(2026, 10, 2)) == "2026-10-05"  # пт → пн, выходные пропущены
    assert intents.next_due("2026-10-05", "weekdays", d(2026, 10, 5)) == "2026-10-06"
    assert intents.next_due("2026-01-31", "monthly", d(2026, 1, 31)) == "2026-02-28"  # короткий месяц
    assert intents.next_due("2026-12-15", "monthly", d(2026, 12, 15)) == "2027-01-15"  # переход года
    assert intents.next_due("2026-10-05", None, d(2026, 10, 5)) is None
    assert intents.next_due("2026-10-05", "yearly", d(2026, 10, 5)) is None
    assert intents.next_due(None, "daily", d(2026, 10, 5)) == "2026-10-06"  # без даты — от сегодня
check("next_due: неделя/день/будни/месяц, просрочка, заранее, конец года", _t_next_due)


def _t_first_due():
    now = datetime(2026, 10, 3, 10, 0, tzinfo=MINSK_TZ)  # суббота, 10:00
    assert intents.first_due("2026-10-07", "09:00", "daily", now) == "2026-10-07"  # дата задана — не трогаем
    assert intents.first_due(None, "09:00", None, now) is None
    assert intents.first_due(None, "18:00", "daily", now) == "2026-10-03"  # время ещё впереди — сегодня
    assert intents.first_due(None, "09:00", "daily", now) == "2026-10-04"  # уже прошло — завтра
    assert intents.first_due(None, None, "daily", now) == "2026-10-03"  # без времени — сегодня
    assert intents.first_due(None, "18:00", "weekdays", now) == "2026-10-05"  # суббота → понедельник
check("first_due: «каждый день в 9» без даты", _t_first_due)


def _t_repeat_format():
    line = intents.format_task_line({"id": 7, "text": "проверить пульт", "due_date": "2026-10-05",
                                     "due_time": "10:00", "repeat": "weekly"})
    assert line == "• #7 [10-05 10:00] 🔁 проверить пульт", line
    assert "🔁" not in intents.format_task_line({"id": 8, "text": "x", "due_date": None, "due_time": None, "repeat": None})
    assert "Повторяю каждую неделю" in intents.format_added(7, "x", "2026-10-05", "10:00", None, "weekly")
    assert "Повторяю" not in intents.format_added(7, "x", "2026-10-05", "10:00")
    assert intents.format_cancelled({"text": "x", "repeat": "daily"}).endswith("(повтор остановлен)")
    assert intents.format_cancelled({"text": "x"}) == "🗑 Отменил: x"
    assert intents.format_day("2026-10-12") == "пн 12.10"
    assert intents.weekday_name(date(2026, 9, 30)) == "среда"
check("repeat: 🔁 в списке, подпись «Повторяю…», отмена останавливает повтор", _t_repeat_format)


from bot import secretary as _sec  # noqa: E402


def _t_finish_task_repeating():
    now = datetime(2026, 10, 2, 9, 0, tzinfo=MINSK_TZ)  # пятница
    tid = db.add_task("проверить пульт", "2026-10-02", "10:00", "Будни_BY", "weekly")
    db.add_reminder("проверить пульт", "2026-10-02T10:00:00+03:00", tid)
    out = _sec._finish_task(db.get_task(tid), now)
    assert out.startswith("☑️ Готово: проверить пульт") and "🔁 Следующая: пт 09.10 10:00" in out, out
    assert db.get_task(tid)["status"] == "done"
    nxt = [t for t in db.open_tasks("2026-10-09") if t["text"] == "проверить пульт"]
    assert len(nxt) == 1 and nxt[0]["repeat"] == "weekly" and nxt[0]["due_time"] == "10:00" \
        and nxt[0]["direction"] == "Будни_BY", nxt
    assert not db.q("SELECT 1 FROM reminders WHERE task_id=? AND sent=0", (tid,)), "старое напоминание должно сняться"
    assert db.q("SELECT 1 FROM reminders WHERE task_id=? AND sent=0", (nxt[0]["id"],)), "у следующей — своё напоминание"
    # обычная задача следующую не порождает
    t2 = db.add_task("позвонить", "2026-10-02", None)
    out2 = _sec._finish_task(db.get_task(t2), now)
    assert "Следующая" not in out2 and not [t for t in db.open_tasks() if t["text"] == "позвонить"]
check("_finish_task: повторяющаяся порождает следующую с напоминанием, обычная — нет", _t_finish_task_repeating)


def _t_add_repeating_via_intent():
    now = datetime(2026, 10, 3, 10, 0, tzinfo=MINSK_TZ)  # суббота
    intent = {"action": "add_task", "text": "утренний обход пультов", "date": None, "time": "09:00",
              "minutes_from_now": None, "direction": None, "repeat": "weekdays"}
    reply, kb = _sec.act_on_intent(intent, now)
    assert "Повторяю по будням" in reply and kb, reply
    t = [x for x in db.open_tasks() if x["text"] == "утренний обход пультов"][0]
    assert t["repeat"] == "weekdays" and t["due_date"] == "2026-10-05", t  # суббота → понедельник
check("act_on_intent: «по будням в 9» без даты → первая задача в понедельник", _t_add_repeating_via_intent)


group("db: миграция repeat, история переписки")


def _t_db_migration():
    import sqlite3 as _s3
    saved = db.DB_PATH
    path = os.path.join(tempfile.mkdtemp(), "old.db")
    c = _s3.connect(path)  # база «до 2026-09-30»: таблица tasks без колонки repeat
    c.execute("CREATE TABLE tasks (id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, due_date TEXT, "
              "due_time TEXT, status TEXT NOT NULL DEFAULT 'open', direction TEXT, "
              "created_at TEXT NOT NULL DEFAULT (datetime('now')), completed_at TEXT)")
    c.execute("INSERT INTO tasks (text) VALUES ('старая задача')")
    c.commit(); c.close()
    db.DB_PATH = path
    try:
        db.ensure_schema(); db.ensure_schema()  # повторный прогон — без ошибок
        assert db.get_task(1)["repeat"] is None and db.get_task(1)["text"] == "старая задача"
        tid = db.add_task("новая", None, None, None, "daily")
        assert db.get_task(tid)["repeat"] == "daily"
    finally:
        db.DB_PATH = saved
check("db.ensure_schema: колонка repeat добавляется к старой базе, данные целы, идемпотентно", _t_db_migration)


def _t_recent_messages():
    for i in range(5):
        db.log_message("in" if i % 2 == 0 else "out", f"m{i}")
    got = db.recent_messages(3)
    assert [m["text"] for m in got] == ["m2", "m3", "m4"], got  # старые первыми
    assert got[0]["direction"] == "in" and got[1]["direction"] == "out"
check("db.recent_messages: последние N, старые первыми", _t_recent_messages)


group("разговор (chat) и «как дела»")


class _FakeMsg:
    def __init__(self, c): self.content = c


def _t_chat_sync():
    from unittest.mock import patch

    now = datetime(2026, 9, 30, 21, 0, tzinfo=MINSK_TZ)
    db.add_task("chat-тест задача", "2026-10-01", None)
    history = [{"direction": "in", "text": "привет"}]
    with patch.object(_sec.codex_chat, "answer", return_value="Готовый вариант поста.") as answer:
        assert _sec._chat_sync(None, "напиши пост про пятницу", history, now) == "Готовый вариант поста."
        message, passed_history, context = answer.call_args.args
        assert message == "напиши пост про пятницу" and passed_history == history
        assert "среда" in context and "chat-тест задача" in context
    with patch.object(_sec.codex_chat, "answer", side_effect=_sec.codex_chat.CodexUnavailable):
        assert _sec._chat_sync(None, "x", [], now) == _sec.codex_chat.UNAVAILABLE


check("_chat_sync: передаёт контекст Codex и обрабатывает недоступность", _t_chat_sync)


def _t_status_command():
    r = intents.parse_slash_command("/status", _TODAY)
    assert r["action"] == "status_report" and r["repeat"] is None
    assert intents.parse_slash_command("/status@Spihki_bot", _TODAY)["action"] == "status_report"
    assert "status" in [c for c, _ in intents.BOT_COMMANDS]
    assert intents.parse_intent('{"action":"status_report"}', _TODAY)["action"] == "status_report"
    assert "/status" in intents.HELP_TEXT and "повторяющаяся" in intents.HELP_TEXT
check("/status и status_report: команда, меню, справка", _t_status_command)


def _t_brief_with_pulse():
    brief = intents.format_morning_brief([], [], "01.10.2026", None, "📊 Проекты\n✅ Все сервисы на связи")
    assert brief.startswith("☀️") and brief.rstrip().endswith("✅ Все сервисы на связи"), brief
    assert "На сегодня задач нет." in brief
    assert "📊" not in intents.format_morning_brief([], [], "01.10.2026")
check("утренний план: сводка по проектам в конце, без неё — как раньше", _t_brief_with_pulse)


group("admin.health: сторож и пульс")

from admin import health as _health  # noqa: E402


def _item(project, worker, status, age=None, short="x"):
    return {"project": project, "worker": worker, "label": worker, "short": short, "status": status,
            "age_seconds": age, "beat_at": None, "max_age_seconds": 60}


def _t_watchdog_flow():
    W = {("Такси", "digest")}
    st, t0 = {}, 1_000_000.0
    assert _health.evaluate([_item("Такси", "digest", "ok", 100, "дайджест")], W, st, t0) == []
    # один плохой замер — ещё не тревога (запоздавший heartbeat)
    assert _health.evaluate([_item("Такси", "digest", "stale", 40000, "дайджест")], W, st, t0 + 300) == []
    m = _health.evaluate([_item("Такси", "digest", "stale", 40300, "дайджест")], W, st, t0 + 600)
    assert len(m) == 1 and m[0].startswith("⚠️ Такси · дайджест — нет сигнала 11 ч") and "by.taxidigest.run" in m[0], m
    # повтор не чаще раза в 12 ч; «нет данных» состояние не сбрасывает
    assert _health.evaluate([_item("Такси", "digest", "stale", 41000, "дайджест")], W, st, t0 + 900) == []
    assert _health.evaluate([_item("Такси", "digest", "unknown")], W, st, t0 + 1200) == []
    m = _health.evaluate([_item("Такси", "digest", "stale", 90000, "дайджест")], W, st, t0 + 600 + 12 * 3600)
    assert len(m) == 1 and m[0].startswith("⚠️ Всё ещё: Такси · дайджест"), m
    m = _health.evaluate([_item("Такси", "digest", "ok", 30, "дайджест")], W, st, t0 + 50000)
    assert m == ["✅ Такси · дайджест — снова на связи."], m
    assert _health.evaluate([_item("Такси", "digest", "ok", 30, "дайджест")], W, st, t0 + 50300) == []  # молчим дальше
check("сторож: 2 плохих замера → тревога, повтор через 12 ч, «нет данных» не сбрасывает, восстановление один раз", _t_watchdog_flow)


def _t_watchdog_scope():
    st = {}
    items = [_item("Будни_BY", "parser", "stale", 9999, "парсер"), _item("Дроны", "dronenews", "stale", 9999, "дроны")]
    msgs = []
    for k in range(3):  # Будни — не в WATCHED (у них свой watchdog): даже долгий сбой молчит
        msgs += _health.evaluate(items, {("Дроны", "dronenews")}, st, 1e6 + k * 300)
    assert list(st) == ["Дроны/dronenews"], st  # Будни в состояние вообще не попали
    assert len(msgs) == 1 and msgs[0].startswith("⚠️ Дроны"), msgs  # а по Дронам — ровно одна тревога
check("сторож: следит только за перечисленными воркерами (Будни исключены)", _t_watchdog_scope)


def _t_fmt_age():
    assert _health.fmt_age(30) == "1 мин" and _health.fmt_age(600) == "10 мин"
    assert _health.fmt_age(7200) == "2 ч" and _health.fmt_age(3 * 86400) == "3 дн" and _health.fmt_age(None) == "нет данных"
check("fmt_age: мин/ч/дн", _t_fmt_age)


def _t_watchdog_loop():
    """Один круг watchdog_loop целиком: состояние живёт в settings между запусками, а недоставленное
    сообщение состояние не двигает (иначе тревога пропала бы навсегда)."""
    sent, sleeps, deliver = [], [0], [True]

    async def fake_send(http, text, markup=None):
        sent.append(text)
        return deliver[0]

    async def fake_sleep(sec):
        sleeps[0] += 1
        if sleeps[0] % 2 == 0:  # 1-й сон — пауза после старта, 2-й — после круга: тут останавливаем
            raise _asyncio.CancelledError()

    stale = [_item("Дроны", "dronenews", "stale", 5000, "дроны")]
    real_sleep, real_send, real_collect = _sec.asyncio.sleep, _sec.send_message, _health.collect
    real_run_sync = _sec.run_sync

    async def inline(fn, *args):
        return fn(*args)

    _sec.run_sync = inline
    _sec.asyncio.sleep, _sec.send_message, _health.collect = fake_sleep, fake_send, lambda: stale
    db.delete_setting("watchdog_bot")

    def one_run():
        try:
            _asyncio.run(_sec.watchdog_loop(None))
        except _asyncio.CancelledError:
            pass
    try:
        one_run()  # замер 1 — тревоги ещё нет
        assert sent == [] and json.loads(db.get_setting("watchdog_bot"))["Дроны/dronenews"]["bad"] == 1
        deliver[0] = False
        one_run()  # замер 2 — тревога, но Telegram недоступен → состояние не сохраняем
        assert len(sent) == 1 and json.loads(db.get_setting("watchdog_bot"))["Дроны/dronenews"]["bad"] == 1
        deliver[0] = True
        one_run()  # повтор доставлен → теперь состояние сохранено
        assert len(sent) == 2 and json.loads(db.get_setting("watchdog_bot"))["Дроны/dronenews"]["alerted"] > 0
        one_run()  # уже сообщали — тишина
        assert len(sent) == 2
        assert db.get_setting("watchdog_bot") and any(h["worker"] == "secretary_watchdog" for h in db.all_heartbeats())
    finally:
        _sec.asyncio.sleep, _sec.send_message, _health.collect = real_sleep, real_send, real_collect
        _sec.run_sync = real_run_sync
        db.delete_setting("watchdog_bot")
check("watchdog_loop: состояние между запусками, недоставленная тревога повторяется, heartbeat пишется", _t_watchdog_loop)


def _t_collect():
    db.heartbeat("secretary_poll", "{}")
    items = {(i["project"], i["worker"]): i for i in _health.collect()}
    poll = items[("Секретарь", "secretary_poll")]
    assert poll["status"] == "ok" and poll["age_seconds"] <= 5 and poll["short"] == "бот", poll
    assert ("Секретарь", "secretary_project_status") in items  # новая плашка «обс»
    assert items[("Будни_BY", "parser")]["status"] == "unknown"  # источника нет → «нет данных», не «сбой»
check("collect: свежий heartbeat → ok, нет источника → unknown, есть плашка «обс»", _t_collect)


def _t_collect_google():
    assert ("Секретарь", "google") not in {(i["project"], i["worker"]) for i in _health.collect()}  # не настроен — плашки нет
    from obsidian.drive_client import token_fingerprint as _fp
    os.environ["GOOGLE_REFRESH_TOKEN"] = "tok"
    try:
        g = {(i["project"], i["worker"]): i for i in _health.collect()}[("Секретарь", "google")]
        assert g["status"] == "ok" and g["note"] == "доступ есть", g
        db.set_setting("google_bad_token", _fp("tok"))
        g = {(i["project"], i["worker"]): i for i in _health.collect()}[("Секретарь", "google")]
        assert g["status"] == "stale" and "токен отозван" in g["note"], g
        # сторож её не трогает (для Google своё сообщение с инструкцией), а сводка не дублирует строку
        assert _health.evaluate([g], {("Секретарь", "secretary_poll")}, {}, 1e6) == []
        assert _health.format_pulse([g], None, None, None, True).count("Google") == 1
    finally:
        os.environ.pop("GOOGLE_REFRESH_TOKEN", None)
        db.delete_setting("google_bad_token")
check("collect: плашка Google — ok/«токен отозван», сторож и сводка её не дублируют", _t_collect_google)


def _t_pulse():
    items = [_item("Такси", "digest", "ok", 100, "дайджест"), _item("Дроны", "dronenews", "unknown", None, "дроны")]
    budni = {"new_24h": 282, "published_24h": 251, "queue": 0, "new_users_24h": 1, "active_users_24h": 2,
             "users_total": 16, "channel_members": 451, "channel_delta": -1}
    taxi = {"messages_today": 476, "posts_today": 0, "tension": 3, "pending": 0, "hourly_posts": True}
    drones = {"active": True, "published_today": 2, "per_day": 3, "in_queue": 1}
    txt = _health.format_pulse(items, budni, taxi, drones)
    assert txt.splitlines()[0] == "📊 Как дела" and "✅ Все сервисы на связи" in txt, txt
    assert "💼 Будни: 282 новых вакансий за сутки, в канал ушло 251 · мини-апп: 2 активных, 1 новых, всего 16 · канал 451 (−1)" in txt, txt
    assert "🚕 Такси: сегодня 476 сообщений, 0 в канале, напряжённость 3/10" in txt
    assert "🚁 Дроны: сегодня 2 из 3, в очереди 1" in txt
    bad = _health.format_pulse([_item("Такси", "digest", "stale", 40000, "дайджест")], None, None, None, True, "📊 Проекты")
    assert bad.splitlines()[0] == "📊 Проекты"
    assert "⚠️ Не работает: Такси · дайджест (11 ч), Google/Obsidian (токен отозван)" in bad, bad
    assert len(bad.splitlines()) == 2, bad  # нет источников — строки пропущены, не падает
    off = _health.format_pulse([], None, dict(taxi, hourly_posts=False, pending=2), dict(drones, active=False))
    assert "в очереди 2" in off and "посты выключены" in off and "на паузе" in off, off
    assert _health._signed(3) == "+3" and _health._signed(0) == "±0" and _health._signed(None) == ""
check("format_pulse: строки проектов, проблемы, пропуск недоступных источников, паузы", _t_pulse)


group("Google: токен и авторизация")

from obsidian import drive_client as _dc  # noqa: E402


class _FakeHttp:
    def __init__(self, payload): self._p = payload

    async def post(self, url, data=None):
        class R:
            def __init__(s, p): s._p = p
            def json(s): return s._p
        return R(self._p)


def _t_google_auth_error():
    c = _dc.DriveClient("id", "secret", "refresh")
    try:
        _asyncio.run(c._ensure_token(_FakeHttp({"error": "invalid_grant", "error_description": "Token has been expired or revoked."})))
        raise AssertionError("должно быть GoogleAuthError")
    except _dc.GoogleAuthError:
        pass
    try:  # временный сбой — обычная ошибка, НЕ «токен мёртв» (иначе заблокируем рабочий токен)
        _asyncio.run(c._ensure_token(_FakeHttp({"error": "temporarily_unavailable"})))
        raise AssertionError("должна быть RuntimeError")
    except _dc.GoogleAuthError:
        raise AssertionError("временная ошибка не должна считаться мёртвым токеном")
    except RuntimeError:
        pass
    tok = _asyncio.run(c._ensure_token(_FakeHttp({"access_token": "A", "expires_in": 3600})))
    assert tok == "A"
check("DriveClient: invalid_grant → GoogleAuthError, временный сбой → обычная ошибка", _t_google_auth_error)


def _t_google_blocked():
    saved = _sec.GOOGLE_REFRESH_TOKEN
    try:
        _sec.GOOGLE_REFRESH_TOKEN = "old-token"
        assert not _sec.google_blocked()
        db.set_setting("google_bad_token", _dc.token_fingerprint("old-token"))
        assert _sec.google_blocked()
        os.environ["GOOGLE_REFRESH_TOKEN"] = "old-token"
        assert _health.google_broken()
        _sec.GOOGLE_REFRESH_TOKEN = "new-token"  # токен заменили → отпечаток другой → блокировка снята сама
        os.environ["GOOGLE_REFRESH_TOKEN"] = "new-token"
        assert not _sec.google_blocked() and not _health.google_broken()
        assert _dc.token_fingerprint("a") != _dc.token_fingerprint("b") and len(_dc.token_fingerprint("a")) == 12
        _sec.GOOGLE_REFRESH_TOKEN = ""
        assert not _sec.google_blocked()  # без токена — «не настроено», а не «мёртв»
    finally:
        _sec.GOOGLE_REFRESH_TOKEN = saved
        os.environ.pop("GOOGLE_REFRESH_TOKEN", None)
        db.delete_setting("google_bad_token")
check("google_blocked: по отпечатку токена; новый токен снимает блокировку сам", _t_google_blocked)


def _t_write_token():
    from obsidian import drive_auth as da
    path = os.path.join(tempfile.mkdtemp(), "secrets.sh")
    with open(path, "w", encoding="utf-8") as f:
        f.write('export A="1"\nexport GOOGLE_REFRESH_TOKEN="old"\nexport B="2"\n')
    da.write_token_to_secrets(path, "1//NEW-token_x")
    txt = open(path, encoding="utf-8").read()
    assert txt == 'export A="1"\nexport GOOGLE_REFRESH_TOKEN="1//NEW-token_x"\nexport B="2"\n', txt
    baks = [n for n in os.listdir(os.path.dirname(path)) if ".bak-" in n]
    assert len(baks) == 1 and 'GOOGLE_REFRESH_TOKEN="old"' in open(os.path.join(os.path.dirname(path), baks[0])).read()
    path2 = os.path.join(tempfile.mkdtemp(), "s2.sh")
    open(path2, "w").write('export A="1"')  # строки токена нет — дописываем
    da.write_token_to_secrets(path2, "T")
    assert open(path2).read() == 'export A="1"\nexport GOOGLE_REFRESH_TOKEN="T"\n'
check("drive_auth: новый токен заменяет строку в secrets.sh (копия рядом), а при её отсутствии — дописывается", _t_write_token)


group("админка: доступ")

try:
    os.environ["SPIHKI_NO_WATCHDOG"] = "1"
    from admin import app as _app  # noqa: E402
    from fastapi import HTTPException as _HTTPException  # noqa: E402
except ImportError as _e:  # системный python3 на iMac без fastapi — эти проверки идут в .venv
    _app = None
    print(f"  (пропуск: нет fastapi — {_e})")


def _t_app_access():
    os.environ["SPIHKI_ADMIN_TOKEN"] = "секрет-1"
    db.set_project_status("Тест", "Сделано: условия сделки", "2026-09-30T06:00:00+03:00")

    def denied(fn, *a):
        try:
            fn(*a)
        except _HTTPException as e:
            return e.status_code == 403
        return False
    # раньше эти два отдавались всем: условия сделок/зарплаты из Obsidian и id закрытого чата
    assert denied(_app.api_status, None, None), "/api/status без доступа должен быть 403"
    assert denied(_app.api_status, "не тот", None)
    assert denied(_app.api_taxi_channels_list, None, None), "GET /api/taxi/channels без доступа — 403"
    assert any(r["direction"] == "Тест" for r in _app.api_status("секрет-1", None))
    # счётчики без содержимого — по-прежнему открыты
    assert isinstance(_app.api_health(), list) and isinstance(_app.api_hub(), dict)
    os.environ.pop("SPIHKI_ADMIN_TOKEN", None)
    assert denied(_app.api_status, "любой", None), "токен не задан — закрыто для всех (fail-closed)"
if _app:
    check("/api/status и GET /api/taxi/channels требуют доступ; health/hub — открыты", _t_app_access)


# ──────────────────────────  ежедневник: bot.taskops + /api/tasks  ──────────────────────────

group("ежедневник (taskops, /api/tasks)")

from bot import taskops  # noqa: E402


def _clear_tasks():
    db.execute("DELETE FROM reminders")
    db.execute("DELETE FROM tasks")


def _t_board_groups():
    _clear_tasks()
    now = datetime(2026, 10, 7, 9, 0, tzinfo=MINSK_TZ)  # среда
    db.add_task("просроченная", "2026-10-05", "10:00")
    db.add_task("сегодня", "2026-10-07", None)
    db.add_task("завтра", "2026-10-08", "12:00")
    db.add_task("потом", "2026-10-10", None, None, "weekly")
    db.add_task("когда-нибудь", None, None)
    b = taskops.board(now)
    g = {k: [t["text"] for t in v] for k, v in b["groups"].items()}
    assert g == {"overdue": ["просроченная"], "today": ["сегодня"], "tomorrow": ["завтра"],
                 "later": ["потом"], "nodate": ["когда-нибудь"]}, g
    assert b["today_label"] == "Среда, 7 октября", b["today_label"]
    later = b["groups"]["later"][0]
    assert later["day_label"] == "суббота, 10 октября" and later["repeat_label"] == "каждую неделю", later
    c = taskops.counts(now)
    assert c == {"today": 1, "overdue": 1, "open": 5, "done_today": 0}, c
check("board: просрочено/сегодня/завтра/позже/без даты, подписи дней и повтора; counts — только числа", _t_board_groups)


def _t_reopen_undo():
    _clear_tasks()
    now = datetime(2026, 10, 7, 9, 0, tzinfo=MINSK_TZ)
    tid, _, fire = taskops.add("планёрка", "2026-10-07", "10:00", "daily", None, now)
    assert fire == "2026-10-07T10:00:00+03:00", fire
    _, next_id = taskops.finish(db.get_task(tid), now)
    assert next_id and db.get_task(next_id)["due_date"] == "2026-10-08"
    taskops.reopen(db.get_task(tid), next_id, now)
    assert db.get_task(tid)["status"] == "open" and db.get_task(tid)["completed_at"] is None
    assert db.get_task(next_id) is None, "случайная галочка не должна оставить лишнюю следующую"
    pend = db.q("SELECT * FROM reminders WHERE task_id=? AND sent=0", (tid,))
    assert len(pend) == 1 and pend[0]["fire_at"] == "2026-10-07T10:00:00+03:00", pend
    # чужую задачу по spawned_id не удаляем
    other = db.add_task("чужая", "2026-10-09", None)
    taskops.finish(db.get_task(tid), now)
    taskops.reopen(db.get_task(tid), other, now)
    assert db.get_task(other) is not None
check("reopen: «Вернуть» убирает порождённую следующую и возвращает напоминание; чужое не трогает", _t_reopen_undo)


def _t_api_tasks():
    _clear_tasks()
    os.environ["SPIHKI_ADMIN_TOKEN"] = "секрет-2"
    tok = "секрет-2"
    try:
        _app.api_tasks(None, None)
        assert False, "без доступа — 403"
    except _HTTPException as e:
        assert e.status_code == 403
    b = _app.api_tasks_add(_app.TaskIn(text="  купить   корм ", date="today", time="23:59"), tok, None)
    t = b["groups"]["today"][0]
    assert t["text"] == "купить корм" and t["due_time"] == "23:59" and b["added_id"] == t["id"], b
    # только время без дня — значит сегодня
    b = _app.api_tasks_add(_app.TaskIn(text="позвонить", time="23:58"), tok, None)
    assert any(x["text"] == "позвонить" for x in b["groups"]["today"]), b["groups"]
    for bad in (_app.TaskIn(text="   "), _app.TaskIn(text="x", date="вчера"), _app.TaskIn(text="x", time="25:00")):
        try:
            _app.api_tasks_add(bad, tok, None)
            assert False, bad
        except _HTTPException as e:
            assert e.status_code == 422
    tid = t["id"]
    b = _app.api_tasks_action(tid, _app.TaskActionIn(action="move", date="tomorrow"), tok, None)
    moved = [x for x in b["groups"]["tomorrow"] if x["id"] == tid]
    assert moved and moved[0]["due_time"] == "23:59", "перенос без времени сохраняет прежнее время"
    b = _app.api_tasks_action(tid, _app.TaskActionIn(action="move", date="tomorrow", time=""), tok, None)
    assert [x for x in b["groups"]["tomorrow"] if x["id"] == tid][0]["due_time"] is None
    _app.api_tasks_action(tid, _app.TaskActionIn(action="edit", text="купить корм кошке"), tok, None)
    assert db.get_task(tid)["text"] == "купить корм кошке"
    b = _app.api_tasks_action(tid, _app.TaskActionIn(action="done"), tok, None)
    assert any(x["id"] == tid for x in b["done_today"]) and b.get("next_id") is None
    try:
        _app.api_tasks_action(tid, _app.TaskActionIn(action="done"), tok, None)
        assert False, "повторная галочка по закрытой — 409"
    except _HTTPException as e:
        assert e.status_code == 409
    _app.api_tasks_action(tid, _app.TaskActionIn(action="reopen"), tok, None)
    assert db.get_task(tid)["status"] == "open"
    hub = _app.api_hub()
    assert set(hub["tasks"]) == {"today", "overdue", "open", "done_today"}, hub["tasks"]
    os.environ.pop("SPIHKI_ADMIN_TOKEN", None)
if _app:
    check("/api/tasks: доступ, добавление, перенос (время сохраняется/сбрасывается), правка, готово/вернуть, 409", _t_api_tasks)


def _t_webapp_keyboard():
    kb = _sec.webapp_keyboard()
    btn = kb["inline_keyboard"][-1][0]
    assert btn["web_app"]["url"].endswith("/tasks") and btn["web_app"]["url"].startswith("https://"), btn
    reply, markup = _sec.act_on_intent({"action": "list_tasks", "text": "", "date": None, "time": None,
                                        "minutes_from_now": None, "direction": None, "repeat": None},
                                       datetime(2026, 10, 7, 9, 0, tzinfo=MINSK_TZ))
    assert markup and "web_app" in markup["inline_keyboard"][-1][0], markup
check("бот: под списком задач — кнопка «Открыть ежедневник» (web_app → /tasks)", _t_webapp_keyboard)


# ──────────────────────────  блок «Сейчас»: obsidian.project_brief + _brief_one  ──────────────────────────

group("блок «Сейчас» (обс → хаб → опорная заметка)")

from obsidian import project_brief as pb  # noqa: E402


def _t_pick_recent():
    files = [{"name": "2026-09-29_Повторный-запрос.md", "modifiedTime": "2026-09-29T10:00:00Z"},
             {"name": "2026-07-01_Старое.md", "modifiedTime": "2026-09-22T10:00:00Z"},  # пересохранено, но старое
             {"name": "WR.md", "modifiedTime": "2026-09-25T10:00:00Z"},                 # без даты в имени — по modifiedTime
             {"name": "2026-09-28_Секретарь-итог-дня.md", "modifiedTime": "2026-09-28T19:00:00Z"},
             {"name": "файл.pdf", "modifiedTime": "2026-09-30T10:00:00Z"}]
    got = [f["name"] for f in pb.pick_recent(files, date(2026, 9, 30), ("итог-дня",))]
    assert got == ["2026-09-29_Повторный-запрос.md", "WR.md", "2026-07-01_Старое.md"], got  # тихий месяц → минимум 3
check("pick_recent: дата из имени важнее modifiedTime, исключения, минимум 3 заметки", _t_pick_recent)


def _t_normalize_block():
    raw = """```markdown
**Статус:** ждём ответ авиации

**Дальше:**
- Проверить реестр РЭС
- Подать на классификацию
- a
- b
- лишний пятый

**Ждём:**

**Готово:**
- PI получен
```"""
    got = pb.normalize_block(raw)
    assert got == ("**Статус:** ждём ответ авиации\n\n**Дальше:**\n- Проверить реестр РЭС\n- Подать на классификацию"
                   "\n- a\n- b\n\n**Готово:**\n- PI получен"), repr(got)
    assert pb.normalize_block("Сделано: всё хорошо") is None, "не по формату — None, старый блок остаётся"
    assert pb.normalize_block("**Статус:** ок") is None, "без «Дальше» — не блок"
    got2 = pb.normalize_block("**Статус:** тихо\n\n**Дальше:**\n- позвонить\n\n**Ждём:**\n- Данные не указаны\n- Нет открытых запросов")
    assert got2 == "**Статус:** тихо\n\n**Дальше:**\n- позвонить", repr(got2)  # заглушки → раздела нет
check("normalize_block: срезает обёртки, лимиты пунктов, пустые разделы; мусор → None", _t_normalize_block)


def _t_replace_now_block():
    note = "---\ntags: [x]\n---\n\n# EFT — индекс\n\nТекст владельца.\n"
    one = pb.replace_now_block(note, "**Статус:** A\n\n**Дальше:**\n- шаг", date(2026, 9, 30))
    assert one.index("# EFT") < one.index("## Сейчас (на 30.09.2026)") < one.index("Текст владельца."), one
    assert pb.block_of(one) == "**Статус:** A\n\n**Дальше:**\n- шаг"
    two = pb.replace_now_block(one, "**Статус:** B\n\n**Дальше:**\n- другой", date(2026, 10, 1))
    assert two.count("spihki:сейчас") == 2 and "Статус:** A" not in two and "Текст владельца." in two, two
    assert "Статус" not in pb.strip_now_block(two), "модель не должна видеть свой прошлый блок"
check("replace_now_block: вставка после заголовка, замена только между метками, текст владельца цел", _t_replace_now_block)


class _FakeDrive:
    def __init__(self):
        self.files = {"idx": "# EFT — индекс\n\nСуть.\n", "n1": "Ответ ГТК: НДС 20%."}
        self.writes = 0

    async def resolve_path(self, http, root, names):
        return "folder"

    async def find_child(self, http, parent, name, folder=False):
        return "idx"

    async def list_tree(self, http, folder_id, max_depth=3):
        return [{"id": "idx", "name": "EFT.md", "modifiedTime": "2026-09-30T10:00:00Z"},
                {"id": "n1", "name": "2026-09-15_Ответ-ГТК.md", "modifiedTime": "2026-09-16T10:00:00Z"}]

    async def download_text(self, http, fid):
        return self.files[fid]

    async def update_file(self, http, fid, content):
        self.files[fid] = content
        self.writes += 1


def _t_brief_one():
    fake, calls = _FakeDrive(), []
    saved_drive, saved_sum = _sec._drive_client, _sec._summarize_project_sync
    saved_run_sync = _sec.run_sync

    async def inline(fn, *args):
        return fn(*args)

    _sec.run_sync = inline
    _sec._drive_client = fake
    def fake_sum(oai, ctx):
        calls.append(ctx)
        return "**Статус:** ждём авиацию\n\n**Дальше:**\n- Проверить реестр РЭС"
    _sec._summarize_project_sync = fake_sum
    try:
        now = datetime(2026, 9, 30, 12, 0, tzinfo=MINSK_TZ)
        run = lambda force: _asyncio.run(_sec._brief_one(None, None, "EFT", force, now, None))
        assert run(False) == "updated"
        assert "Ответ ГТК" in calls[0] and "2026-09-15" in calls[0], "в контекст идут свежие заметки с датой"
        assert "ждём авиацию" in db.get_project_status("EFT")["summary"]
        assert "## Сейчас (на 30.09.2026)" in fake.files["idx"] and fake.writes == 1
        # ничего не поменялось (в т.ч. наша же запись блока в заметку) — модель не зовём
        assert run(False) == "same" and len(calls) == 1
        # новая запись в журнале направления — пересобираем; тот же блок — файл не переписываем
        db.add_direction_entry("EFT", "Получен ответ про фрахт", "2026-09-30T12:00:00+03:00")
        assert run(False) == "updated" and len(calls) == 2 and fake.writes == 1
        assert run(True) == "updated" and len(calls) == 3, "раз в сутки/по кнопке — всегда"
    finally:
        _sec._drive_client, _sec._summarize_project_sync = saved_drive, saved_sum
        _sec.run_sync = saved_run_sync
check("_brief_one: свежие заметки → блок в хаб и в заметку; без изменений модель не зовётся", _t_brief_one)


def _t_closed_projects():
    db.set_project_status("АТК", "старое", "2026-09-30T06:00:00+03:00")
    db.delete_project_status_except(list(_sec.BRIEF_PROJECTS))
    assert db.get_project_status("АТК") is None and "АТК" not in _sec.BRIEF_PROJECTS
    assert "АТК" in _sec.PROJECT_NOTES, "вопросы «что по АТК» по-прежнему читают заметку"
check("АТК закрыт: карточки нет, заметку бот не пишет, но читать по вопросу может", _t_closed_projects)


def _t_channel_post_bold():
    text = "🚕 Такси РБ · итог дня, 30.09\n\n⭐ Главное за день\n• пункт\n\n📍 Минск\n💰 Кэфы\n• кэф 1.5\n\n🌡 Настроение"
    u16 = text.encode("utf-16-le")
    got = [u16[e["offset"] * 2:(e["offset"] + e["length"]) * 2].decode("utf-16-le")
           for e in taxi_db.bold_entities(text)]
    assert got == ["🚕 Такси РБ · итог дня, 30.09", "⭐ Главное за день", "📍 Минск", "💰 Кэфы"], got
    draft = "📢 пост\n\n🚕 Такси РБ · Минск · 13:58\n\n🚧 МКАД\n\n🕒 Уйдёт в канал через 10 мин, если не отменишь. Ответом можно."
    assert taxi_db.draft_without_timer(draft) == "📢 пост\n\n🚕 Такси РБ · Минск · 13:58\n\n🚧 МКАД"
    assert taxi_db.draft_without_timer("без таймера") == "без таймера"
    held = "🔔 срочно\n\n🚓 ГАИ\n\n⏸ Со слов одного водителя — в канал только по кнопке. Через 3 ч отменится само."
    assert taxi_db.draft_without_timer(held) == "🔔 срочно\n\n🚓 ГАИ"
check("пост в канал: жирные заголовки (UTF-16), строка таймера убирается после публикации", _t_channel_post_bold)

group("модерация комментариев")

from bot import moderation  # noqa: E402


def _t_moderation_rules():
    u = {"id": 5, "first_name": "Тестовый пользователь", "username": "vasya"}
    m = lambda **kw: dict({"message_id": 1, "from": u, "chat": {"id": -100}}, **kw)  # noqa: E731
    # не трогаем: автопересылка поста канала, анонимный админ, владелец, служебное событие
    assert moderation.should_skip(m(text="пост", is_automatic_forward=True), "1")
    assert moderation.should_skip(m(text="x", sender_chat={"id": -1}), "1")
    assert moderation.should_skip(m(text="x"), "5")
    assert moderation.should_skip(m(new_chat_members=[u]), "1")
    assert not moderation.should_skip(m(text="Яндекс опять комиссию поднял"), "1")
    # явный спам без модели
    assert moderation.hard_spam_reason(m(text="заходи t.me/xxx")) == "ссылка"
    assert moderation.hard_spam_reason(m(text="тут", entities=[{"type": "text_link", "url": "http://a"}])) == "ссылка"
    assert moderation.hard_spam_reason(m(text="пиши @work_bot")) == "упоминание чужого аккаунта"
    assert moderation.hard_spam_reason(m(text="x", forward_origin={"type": "channel"})) == "пересылка из другого чата"
    assert moderation.hard_spam_reason(m(text="почта sample@example.invalid, цена 5.5 р")) is None
    assert moderation.hard_spam_reason(m(text="Яндекс опять комиссию поднял, бл…")) is None
    # ответ модели: только явное spam=true, мусор — не спам
    assert moderation.parse_spam_verdict('{"spam": true, "reason": "реклама"}') == (True, "реклама")
    assert moderation.parse_spam_verdict('{"spam": "yes"}') == (False, "")
    assert moderation.parse_spam_verdict("не json") == (False, "")
    assert intents.parse_callback("modban:777") == ("modban", 777, "")
    r = moderation.report_text(u, "купи\nкурс", "реклама", banned=False)
    assert "Тестовый пользователь (@vasya)" in r and "реклама" in r and "«купи курс»" in r
check("модерация: кого не трогаем, ссылки/упоминания/пересылки, вердикт модели, кнопка бана", _t_moderation_rules)


def _t_goal_line():
    from datetime import date
    g = {"text": "первые $500–1000", "end": "2026-11-01"}
    assert intents.goal_line(g, date(2026, 10, 2)) == "🎯 До 01.11: первые $500–1000. Осталось 30 дн."
    assert intents.goal_line(g, date(2026, 10, 31)) == "🎯 До 01.11: первые $500–1000. Остался 1 день."
    assert "последний день" in intents.goal_line(g, date(2026, 11, 1))
    assert "Срок прошёл" in intents.goal_line(g, date(2026, 11, 5))
    assert intents.goal_line(None, date(2026, 10, 2)) is None
    assert intents.goal_line({"text": None, "end": None}, date(2026, 10, 2)) is None  # цели в settings нет
    assert intents.goal_line({"text": "х", "end": "не дата"}, date(2026, 10, 2)) is None
check("goal_line: срок цели, последний день, прошёл, нет цели/кривая дата — None", _t_goal_line)


def _t_morning_brief_goal_overdue_days():
    from datetime import date
    overdue = [{"id": 3, "text": "Б", "due_date": "2026-10-01"}]
    out = intents.format_morning_brief([], overdue, "03.10.2026", goal="🎯 цель", today=date(2026, 10, 3))
    assert out.index("🎯 цель") < out.index("Просрочено")  # цель сразу под приветствием
    assert "#3 (2 дн.)" in out, out
    old = intents.format_morning_brief([], overdue, "03.10.2026")  # без today/goal — как раньше
    assert "(2 дн.)" not in old and "🎯" not in old
check("утренний план: цель под приветствием, у просроченного — сколько дней висит", _t_morning_brief_goal_overdue_days)


def _t_evening_check():
    from datetime import date
    open_t = [{"id": 5, "text": "Написать лидам", "due_date": "2026-10-02"},
              {"id": 4, "text": "Портфолио", "due_date": "2026-10-01"}]
    out = intents.format_evening_check(open_t, [{"id": 1}], date(2026, 10, 2), "🎯 цель")  # пятница
    assert "Закрыто сегодня: 1" in out and "🎯 цель" in out and "Не закрыто" in out
    assert "#5 [10-02] Написать лидам" in out and "#4 (1 дн.) [10-01] Портфолио" in out, out
    assert "что помешало" in out and "разбор недели" not in out
    sun = intents.format_evening_check([], [], date(2026, 10, 4), None, week_done=6)  # воскресенье
    assert "Всё закрыто" in sun and "разбор недели" in sun and "закрыто: 6" in sun, sun
check("вечерний вопрос: что висит и сколько дней, по воскресеньям — разбор недели", _t_evening_check)


def _t_evening_due_once_a_day():
    from datetime import datetime
    d = lambda h: datetime(2026, 10, 2, h, 0)
    assert not intents.daily_due(d(19), None, 20)
    assert intents.daily_due(d(20), "2026-10-01", 20)
    assert not intents.daily_due(d(22), "2026-10-02", 20)  # сегодня уже спрашивали
check("вечерний вопрос: после 20:00 и раз в сутки", _t_evening_due_once_a_day)




def _t_channel_no_dup():
    """19.11: 9 копий поста про ДТП — Telegram не ответил, а таймер повторял. Нет ответа — не повторять."""
    import asyncio
    sent, marked = [], []
    async def fake_tg(http, method, payload):
        sent.append(method)
        return None   # сеть: ответа нет
    old_tg, old_ch, old_mark = _sec.tg, _sec.TAXI_CHANNEL, _sec.taxi_db.mark_channel_post_published
    _sec.tg, _sec.TAXI_CHANNEL = fake_tg, "-100123"
    _sec.taxi_db.mark_channel_post_published = lambda *a: marked.append(a)
    try:
        res = asyncio.run(_sec.publish_channel_post(None, {"id": 1, "text": "🚕 Такси РБ · Минск · 06:55\n\nДТП"}))
    finally:
        _sec.tg, _sec.TAXI_CHANNEL, _sec.taxi_db.mark_channel_post_published = old_tg, old_ch, old_mark
    assert res is None and sent == ["sendMessage"] and not marked, (res, sent)
    assert _sec.publish_next_step(None, False) == "unknown"
    assert _sec.publish_next_step(False, False) == "retry"
    assert _sec.publish_next_step(False, True) == "giveup"
    assert _sec.publish_next_step(True, False) == "done"
check("канал: нет ответа Telegram — пост не повторяется (19.11, 9 копий)", _t_channel_no_dup)



def _t_brief_daily_one_error():
    """19.11: один проект с ошибкой (EFT 403) не должен оставлять суточную пересборку «несделанной»."""
    assert _sec.brief_daily_done({"Такси": "updated", "EFT": "error"})
    assert _sec.brief_daily_done({"Такси": "same", "Будни_BY": "same", "EFT": "error"})
    assert not _sec.brief_daily_done({"EFT": "error", "Такси": "missing"})
    assert not _sec.brief_daily_done({})
check("блок «Сейчас»: ошибка одного проекта не крутит модель каждую минуту (19.11)", _t_brief_daily_one_error)

print(f"\n{'─' * 40}")
print(f"пройдено: {_passed}   провалено: {_failed}")
sys.exit(1 if _failed else 0)
