# изменено 2026-10-27 17:09
"""
Лёгкий доступ к БД TaxiChat_BY (taxidigest.db) из админки Spihki — таблицы
channels (управление источниками), heartbeats (health-виджет, читает
последний прогон парсера) и channel_posts (очередь публикации в публичный
канал — второй этап часовых постов, 2026-09-23: секретарь публикует по
таймеру/кнопке, TaxiChat_BY только кладёт черновики).

Намеренно НЕ импортирует taxichat-digest/db/db.py — проекты изолированы
(отдельные репо/венв/деплой, тот же принцип, что и остальные направления в
этой сессии), поэтому здесь свой маленький sqlite3-хелпер, а не общий модуль.
Путь к базе — TAXICHAT_DB_PATH, на iMac по умолчанию ~/taxichat-digest/taxidigest.db.
"""

from __future__ import annotations

import os
import re
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone

DB_PATH = os.environ.get(
    "TAXICHAT_DB_PATH",
    os.path.expanduser("~/taxichat-digest/taxidigest.db"),
)


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def available() -> bool:
    """False на локальной машине разработчика, где taxidigest.db просто нет рядом —
    эндпоинты каналов в этом случае отвечают понятной ошибкой, а не падают."""
    return os.path.exists(DB_PATH)


_TME_RE = re.compile(r"^(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me)/(?:s/)?", re.IGNORECASE)


def normalize_identifier(raw: str) -> str:
    """Что вставил владелец → identifier для channels: '@taxichat_by', 'https://t.me/taxichat_by',
    't.me/s/taxichat_by/123' → 'taxichat_by'. Числовой id и прочее — как есть."""
    s = _TME_RE.sub("", (raw or "").strip()).strip().lstrip("@")
    return s.split("?")[0].split("/")[0].strip()


def list_channels() -> list[dict]:
    """Источники + читается ли каждый (2026-10-08): ok / error (бан, приватный, вышли) / new (ещё не читали),
    сообщений за сутки и всего, последнее сообщение, номер аккаунта, которым читаем (settings.reader_phone)."""
    with closing(_conn()) as c:
        cols = {r[1] for r in c.execute("PRAGMA table_info(channels)").fetchall()}
        extra = ", ".join(x if x in cols else f"NULL AS {x}" for x in ("last_ok_at", "last_error", "last_error_at", "account"))
        rm = {r[1] for r in c.execute("PRAGMA table_info(raw_messages)").fetchall()}   # в тестовой базе может не быть
        day = ("(SELECT count(*) FROM raw_messages r WHERE r.channel = ch.identifier "
               "AND r.fetched_at > datetime('now', '-1 day'))" if "fetched_at" in rm else "0")
        total = "(SELECT count(*) FROM raw_messages r WHERE r.channel = ch.identifier)" if rm else "0"
        last = "(SELECT max(posted_at) FROM raw_messages r WHERE r.channel = ch.identifier)" if "posted_at" in rm else "NULL"
        rows = c.execute(
            f"SELECT id, identifier, title, active, last_msg_id, added_at, {extra}, {day} AS day, {total} AS total, "
            f"{last} AS last_msg_at FROM channels ch ORDER BY id"
        ).fetchall()
        has_settings = c.execute("SELECT 1 FROM sqlite_master WHERE name = 'settings'").fetchone()
        phone = c.execute("SELECT value FROM settings WHERE key = 'reader_phone'").fetchone() if has_settings else None
    out = []
    for r in rows:
        d = dict(r)
        err = d["last_error_at"] and (not d["last_ok_at"] or d["last_error_at"] > d["last_ok_at"])
        d["status"] = "error" if err else ("ok" if d["last_ok_at"] else "new")
        d["phone"] = phone[0] if phone and not d["account"] else d["account"]
        out.append(d)
    return out


def add_channel(identifier: str, title: str | None) -> str:
    """'added' — новый; 'reactivated' — был выключен, включён снова; 'exists' — уже подключён
    (ничего не меняем). Сравнение без учёта регистра: @TaxiChat_BY и taxichat_by — один канал."""
    with closing(_conn()) as c:
        row = c.execute(
            "SELECT identifier, active FROM channels WHERE identifier = ? COLLATE NOCASE", (identifier,)
        ).fetchone()
        if row is None:
            c.execute("INSERT INTO channels (identifier, title, active) VALUES (?, ?, 1)", (identifier, title))
            status = "added"
        elif row["active"]:
            return "exists"
        else:
            c.execute(
                "UPDATE channels SET active=1, title=COALESCE(?, title) WHERE identifier=?",
                (title, row["identifier"]),
            )
            status = "reactivated"
        c.commit()
    return status


_TARGETS_DDL = (
    "CREATE TABLE IF NOT EXISTS digest_targets ("
    " id INTEGER PRIMARY KEY AUTOINCREMENT, identifier TEXT NOT NULL UNIQUE, title TEXT,"
    " active INTEGER NOT NULL DEFAULT 1, from_at TEXT NOT NULL DEFAULT (datetime('now')),"
    " added_at TEXT NOT NULL DEFAULT (datetime('now')))",
    "CREATE TABLE IF NOT EXISTS target_sends ("
    " post_id INTEGER NOT NULL, target_id INTEGER NOT NULL, message_id INTEGER,"
    " sent_at TEXT NOT NULL DEFAULT (datetime('now')), PRIMARY KEY (post_id, target_id))",
)


def _ensure_targets(c: sqlite3.Connection) -> None:
    for ddl in _TARGETS_DDL:  # тот же DDL, что в taxichat-digest/db/schema.sql (проекты изолированы)
        c.execute(ddl)


def list_targets() -> list[dict]:
    """Куда, кроме канала, уходит вечерний итог дня (чаты через Telethon-аккаунт владельца)."""
    with closing(_conn()) as c:
        _ensure_targets(c)
        rows = c.execute(
            "SELECT t.id, t.identifier, t.title, t.active, t.from_at, "
            "(SELECT max(sent_at) FROM target_sends s WHERE s.target_id = t.id) AS last_sent_at "
            "FROM digest_targets t ORDER BY t.id").fetchall()
    return [dict(r) for r in rows]


def add_target(identifier: str, title: str | None) -> str:
    """'added' | 'reactivated' | 'exists'. Новая цель (и включённая заново) получает только будущие
    сводки: from_at = сейчас, старые задним числом не досылаются."""
    with closing(_conn()) as c:
        _ensure_targets(c)
        row = c.execute("SELECT active FROM digest_targets WHERE identifier = ? COLLATE NOCASE",
                        (identifier,)).fetchone()
        if row is None:
            c.execute("INSERT INTO digest_targets (identifier, title, active) VALUES (?, ?, 1)",
                      (identifier, title))
            status = "added"
        elif not row["active"]:
            c.execute("UPDATE digest_targets SET active = 1, from_at = datetime('now'), "
                      "title = COALESCE(?, title) WHERE identifier = ? COLLATE NOCASE", (title, identifier))
            status = "reactivated"
        else:
            status = "exists"
        c.commit()
    return status


def deactivate_target(identifier: str) -> bool:
    with closing(_conn()) as c:
        _ensure_targets(c)
        cur = c.execute("UPDATE digest_targets SET active = 0 WHERE identifier = ? COLLATE NOCASE", (identifier,))
        c.commit()
        return cur.rowcount > 0


def deactivate_channel(identifier: str) -> bool:
    """True, если канал реально существовал и был выключен."""
    with closing(_conn()) as c:
        cur = c.execute("UPDATE channels SET active=0 WHERE identifier=?", (identifier,))
        c.commit()
        return cur.rowcount > 0


def list_heartbeats() -> list[dict]:
    """beat_at — UTC (SQLite datetime('now')), age_seconds считаем в Python."""
    with closing(_conn()) as c:
        rows = c.execute("SELECT worker, beat_at, detail FROM heartbeats").fetchall()
    now = datetime.now(timezone.utc)
    out = []
    for r in rows:
        d = dict(r)
        beat = datetime.strptime(d["beat_at"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        d["age_seconds"] = int((now - beat).total_seconds())
        out.append(d)
    return out


# ──────────────────────────  channel_posts (очередь публикации)  ──────────────────────────

def get_channel_post(post_id: int) -> dict | None:
    with closing(_conn()) as c:
        row = c.execute("SELECT * FROM channel_posts WHERE id=?", (post_id,)).fetchone()
    return dict(row) if row else None


def find_pending_post_by_draft_message(message_id: int) -> dict | None:
    """Реплай владельца на черновик → соответствующий ещё не решённый пост, если есть."""
    with closing(_conn()) as c:
        row = c.execute(
            "SELECT * FROM channel_posts WHERE draft_message_id=? AND status='pending'", (message_id,)
        ).fetchone()
    return dict(row) if row else None


def due_channel_posts() -> list[dict]:
    """Посты, чьё время публикации настало и которые ещё не отменили/не опубликовали."""
    with closing(_conn()) as c:
        rows = c.execute(
            "SELECT * FROM channel_posts WHERE status='pending' AND publish_at <= datetime('now') ORDER BY id"
        ).fetchall()
    return [dict(r) for r in rows]


def cancel_channel_post(post_id: int) -> bool:
    """True, только если пост реально был pending (не жмём дважды одну и ту же отмену)."""
    with closing(_conn()) as c:
        cur = c.execute("UPDATE channel_posts SET status='cancelled' WHERE id=? AND status='pending'", (post_id,))
        c.commit()
        return cur.rowcount > 0


def mark_channel_post_published(post_id: int, channel_message_id: int) -> None:
    with closing(_conn()) as c:
        c.execute(
            "UPDATE channel_posts SET status='published', channel_message_id=? WHERE id=?",
            (channel_message_id, post_id),
        )
        c.commit()


def _utf16_len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def bold_entities(text: str) -> list[dict]:
    """Жирные заголовки поста для sendMessage/editMessageText (поле entities, 2026-09-30). Копия
    taxichat-digest/parser/format.py::bold_entities — проекты изолированы, код не импортируется;
    правило одно: первая строка, строки «🚕 …»/«📍 …»/«⭐ …» и строка без буллета прямо над «• …».
    По структуре текста, а не по сохранённой разметке — поэтому и правка владельца реплаем остаётся
    с жирными заголовками. Смещения — в UTF-16, как требует Telegram."""
    lines = text.split("\n")
    out, pos = [], 0
    for i, ln in enumerate(lines):
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        is_head = ln.strip() and not ln.startswith("• ") and (
            i == 0 or ln.startswith(("🚕 ", "📍 ", "⭐ ")) or nxt.startswith("• "))
        if is_head:
            out.append({"type": "bold", "offset": pos, "length": _utf16_len(ln)})
        pos += _utf16_len(ln) + 1
    return out


def draft_without_timer(draft_text: str) -> str:
    """Черновик без строки «🕒 Уйдёт в канал через N мин…» / «⏸ … только по кнопке» — после
    публикации/отмены она врёт."""
    return re.sub(r"\n*(?:🕒 Уйдёт в канал|⏸ )[^\n]*(\n[^\n]+)*$", "", draft_text or "").rstrip()


def channel_delay_min(default: int) -> int:
    """Задержка публикации из пульта (cfg_channel_delay_min) — та же, что ставит TaxiChat_BY."""
    try:
        return int(pult_settings().get("channel_delay_min") or default)
    except Exception:  # noqa: BLE001 — чужая база занята/нет таблицы: умолчание
        return default


def update_channel_post_text(post_id: int, new_text: str, publish_in_minutes: int) -> bool:
    """владелец поправил черновик реплаем — новый текст в канал и таймер публикации заново
    (чтобы правку снова было видно 15 минут, а не публиковать её тут же не глядя).
    True, только если пост ещё был pending — иначе поздно редактировать."""
    with closing(_conn()) as c:
        cur = c.execute(
            "UPDATE channel_posts SET text=?, publish_at=datetime('now', ?) WHERE id=? AND status='pending'",
            (new_text, f"+{int(publish_in_minutes)} minutes", post_id),
        )
        c.commit()
        return cur.rowcount > 0



# ──────────────────────────  пульт такси в хабе (2026-09-27)  ──────────────────────────
# Настройки лежат в settings с ключами cfg_* — их читает сам TaxiChat_BY
# (~/taxichat-digest/parser/fetch_and_digest.py: alert_tension()/daily_hour()/…); нет ключа —
# значение по умолчанию из его окружения. Значения ниже = его умолчания на iMac.

from datetime import timedelta as _td  # noqa: E402

MINSK = timezone(_td(hours=3))
CFG_DEFAULTS = {"cfg_hourly_posts": 1, "cfg_daily_enabled": 1, "cfg_daily_hour": 21,
                "cfg_alert_tension": 8, "cfg_channel_delay_min": 10}
# те же названия, что в канале (taxichat-digest/parser/analyze.py SECTIONS, 2026-09-30)
SECTION_TITLES = {"alert": "Срочное", "incidents": "Дороги и ГАИ", "tariffs": "Кэфы, мотивация, тарифы",
                  "rules": "Правила сервисов", "cars": "Авто, аренда, зарядки", "jobs": "Работа", "other": "Разное"}


class PultError(ValueError):
    """Понятная владельцу ошибка действия пульта (→ HTTP 400 с этим текстом)."""


def pult_settings() -> dict:
    with closing(_conn()) as c:
        rows = {r["key"]: r["value"] for r in c.execute(
            "SELECT key, value FROM settings WHERE key LIKE 'cfg_%' OR key='last_daily_date'")}
    out = {}
    for k, d in CFG_DEFAULTS.items():
        try:
            out[k[4:]] = int(rows[k]) if k in rows else d
        except ValueError:
            out[k[4:]] = d
    out["hourly_posts"] = out["hourly_posts"] == 1
    out["daily_enabled"] = out["daily_enabled"] == 1
    out["last_daily_date"] = rows.get("last_daily_date")
    return out


def update_pult_settings(data: dict) -> dict:
    vals = {}
    if "hourly_posts" in data:
        vals["cfg_hourly_posts"] = 1 if data["hourly_posts"] else 0
    if "daily_enabled" in data:
        vals["cfg_daily_enabled"] = 1 if data["daily_enabled"] else 0
    if "daily_hour" in data:
        h = int(data["daily_hour"])
        if not 0 <= h <= 23:
            raise PultError("Час сводки — от 0 до 23")
        vals["cfg_daily_hour"] = h
    if "alert_tension" in data:
        t = int(data["alert_tension"])
        if not 5 <= t <= 10:
            raise PultError("Порог срочного — от 5 до 10")
        vals["cfg_alert_tension"] = t
    if "channel_delay_min" in data:
        m = int(data["channel_delay_min"])
        if not 0 <= m <= 120:
            raise PultError("Задержка — от 0 до 120 минут")
        vals["cfg_channel_delay_min"] = m
    with closing(_conn()) as c:
        for k, v in vals.items():
            c.execute("INSERT INTO settings(key, value) VALUES(?, ?) "
                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, str(v)))
        c.commit()
    return pult_settings()


def _minsk_day_bounds():
    """(сегодня по Минску 'YYYY-MM-DD', начало этих суток в UTC 'YYYY-MM-DD HH:MM:SS')."""
    now = datetime.now(MINSK)
    start = datetime(now.year, now.month, now.day, tzinfo=MINSK).astimezone(timezone.utc)
    return now.date().isoformat(), start.strftime("%Y-%m-%d %H:%M:%S")


def pult_overview() -> dict:
    today, start_utc = _minsk_day_bounds()
    with closing(_conn()) as c:
        msgs_today = c.execute("SELECT COUNT(*) FROM raw_messages WHERE posted_at >= ?", (today,)).fetchone()[0]
        slices = [dict(r) for r in c.execute(
            "SELECT id, run_at, from_at, to_at, message_count, tension, tension_note, alert "
            "FROM slices WHERE from_at >= ? ORDER BY id DESC LIMIT 24", (today,))]
        if slices:
            ids = [s["id"] for s in slices]
            q = ",".join("?" * len(ids))
            items = {}
            for r in c.execute(f"SELECT slice_id, section, text FROM slice_items WHERE slice_id IN ({q}) "
                               "ORDER BY is_alert DESC, id", ids):
                items.setdefault(r["slice_id"], []).append(
                    {"section": SECTION_TITLES.get(r["section"], r["section"]), "text": r["text"]})
            for s in slices:
                s["items"] = items.get(s["id"], [])[:8]
        last = c.execute("SELECT tension, tension_note, to_at FROM slices ORDER BY id DESC LIMIT 1").fetchone()
        queue = [dict(r) for r in c.execute(
            "SELECT id, created_at, publish_at, text, status FROM channel_posts WHERE status='pending' "
            "ORDER BY publish_at")]
        done = [dict(r) for r in c.execute(
            "SELECT id, created_at, publish_at, text, status FROM channel_posts "
            "WHERE status IN ('published','cancelled') AND created_at >= ? ORDER BY id DESC", (start_utc,))]
        posts_today = sum(1 for d in done if d["status"] == "published")
        try:  # таблица появилась 2026-09-29 — на старой базе её может не быть
            audience = [dict(r) for r in c.execute("SELECT day, members FROM audience ORDER BY day")]
        except sqlite3.OperationalError:
            audience = []
    hb = {h["worker"]: h for h in list_heartbeats()}
    try:  # 27.10: линия «пользователи бота» на графике подписчиков; нет базы аренды — без неё
        from admin import arenda_db
        bot_users = arenda_db.users_cumulative([a["day"] for a in audience])
    except Exception:  # noqa: BLE001
        bot_users = []
    timer = {"active": None, "next": None}
    if sys.platform.startswith("linux"):
        from admin.pult_services import unit_status
        timer = unit_status("tg-central-taxidigest.timer")
    return {
        "audience": audience,
        "bot_users": bot_users,
        "settings": pult_settings(),
        "stats": {"messages_today": msgs_today, "slices_today": len(slices), "posts_today": posts_today,
                  "tension": last["tension"] if last else None,
                  "tension_note": last["tension_note"] if last else None,
                  "tension_at": last["to_at"] if last else None},
        "queue": queue, "done": done, "slices": slices, "channels": list_channels(), "targets": list_targets(),
        "heartbeat": hb.get("digest"),
        "timer": timer,
    }


def post_action(post_id: int, action: str) -> dict:
    """publish_now — секретарь Spihki опубликует на ближайшей проверке очереди (≤ 30 с);
    cancel — в канал не пойдёт (черновик у владельца останется, его кнопки ответят «уже обработано»)."""
    with closing(_conn()) as c:
        row = c.execute("SELECT status FROM channel_posts WHERE id=?", (post_id,)).fetchone()
        if not row:
            raise PultError("Пост не найден — обнови пульт")
        if row["status"] != "pending":
            raise PultError("Пост уже опубликован или отменён")
        if action == "publish_now":
            c.execute("UPDATE channel_posts SET publish_at=datetime('now') WHERE id=? AND status='pending'", (post_id,))
        elif action == "cancel":
            c.execute("UPDATE channel_posts SET status='cancelled' WHERE id=? AND status='pending'", (post_id,))
        else:
            raise PultError("Неизвестное действие")
        c.commit()
    return pult_overview()


def hub_summary():
    if not available():
        return None
    try:
        o = pult_overview()
    except sqlite3.Error:
        return None
    st = o["stats"]
    return {"messages_today": st["messages_today"], "posts_today": st["posts_today"],
            "tension": st["tension"], "pending": len(o["queue"]), "hourly_posts": o["settings"]["hourly_posts"]}
