# изменено 2026-09-28 01:20
"""
Пульт ДронНовостей в хабе Spihki — читает и правит dronenews.db напрямую (тот же принцип, что
admin/taxi_db.py: проекты изолированы, общий модуль не импортируем, свой маленький sqlite3-хелпер).
Схема и смысл статусов — ~/dronenews/db/schema.sql; менять согласованно.

Пульт только ставит флаги и двигает статусы — сам ничего не публикует и в Telegram не ходит:
публикует прогон ДронНовостей (launchd, каждые 5 минут), поэтому «опубликовать сейчас» и
«собрать сейчас» срабатывают в пределах 5 минут.

Путь к базе — DRONENEWS_DB_PATH, на iMac по умолчанию ~/dronenews/dronenews.db.
iMac-админка на Python 3.8 — только `from __future__ import annotations`-синтаксис.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, time, timedelta, timezone

DB_PATH = os.environ.get("DRONENEWS_DB_PATH", os.path.expanduser("~/dronenews/dronenews.db"))
MINSK = timezone(timedelta(hours=3))

# те же значения по умолчанию, что в ~/dronenews/db/db.py::DEFAULTS
DEFAULTS = {
    "active": "1",
    "publish_times": '["10:00", "14:00", "18:00"]',
    "collect_hour": "8",
    "filter": "ai",
    "reserve_days": "3",
    "hashtags": json.dumps([
        "#агродрон", "#грузовой_дрон", "#доставка", "#подводный_дрон", "#промышленный_дрон", "#спасательный_дрон",
        "#робот", "#беспилотный_транспорт", "#комплектующие", "#навигация", "#новинка",
    ], ensure_ascii=False),
}

TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
TAG_RE = re.compile(r"^#[0-9A-Za-zА-Яа-яЁё_]{2,40}$")


class PultError(ValueError):
    """Понятная владельцу ошибка действия пульта (→ HTTP 400 с этим текстом)."""


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def available() -> bool:
    return os.path.exists(DB_PATH)


def now_minsk() -> datetime:
    return datetime.now(MINSK)


# ── настройки ──

def settings() -> dict:
    with closing(_conn()) as c:
        rows = {r["key"]: r["value"] for r in c.execute("SELECT key, value FROM settings")}
    s = {**DEFAULTS, **{k: v for k, v in rows.items() if k in DEFAULTS}}
    return {
        "active": s["active"] == "1",
        "publish_times": json.loads(s["publish_times"]),
        "collect_hour": int(s["collect_hour"]),
        "filter": s["filter"],
        "reserve_days": int(s["reserve_days"]),
        "hashtags": json.loads(s["hashtags"]),
        "last_collect_date": rows.get("last_collect_date"),
        "collect_requested": rows.get("collect_request") == "1",
    }


def _set(c, key: str, value: str) -> None:
    c.execute("INSERT INTO settings(key, value) VALUES(?, ?) "
              "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def update_settings(data: dict) -> dict:
    """Проверяет и сохраняет только известные ключи; мусор → PultError с понятным текстом."""
    out = {}
    if "active" in data:
        out["active"] = "1" if data["active"] else "0"
    if "publish_times" in data:
        times = []
        for t in data["publish_times"] or []:
            m = TIME_RE.match(str(t).strip())
            if not m:
                raise PultError(f"Время «{t}» — нужно ЧЧ:ММ, напр. 10:00")
            times.append(f"{int(m.group(1)):02d}:{m.group(2)}")
        times = sorted(set(times))
        if len(times) > 12:
            raise PultError("Не больше 12 публикаций в день")
        out["publish_times"] = json.dumps(times)
    if "collect_hour" in data:
        h = int(data["collect_hour"])
        if not 0 <= h <= 23:
            raise PultError("Час сбора — от 0 до 23")
        out["collect_hour"] = str(h)
    if "filter" in data:
        if data["filter"] not in ("ai", "all"):
            raise PultError("Фильтр: ai или all")
        out["filter"] = data["filter"]
    if "reserve_days" in data:
        d = int(data["reserve_days"])
        if not 1 <= d <= 14:
            raise PultError("Резерв — от 1 до 14 дней")
        out["reserve_days"] = str(d)
    if "hashtags" in data:
        tags = []
        for t in data["hashtags"] or []:
            t = str(t).strip().replace(" ", "_")
            t = t if t.startswith("#") else "#" + t
            if not TAG_RE.match(t):
                raise PultError(f"Хэштег «{t}» — только буквы, цифры и _, без пробелов и дефисов")
            if t not in tags:
                tags.append(t)
        if not tags:
            raise PultError("Нужен хотя бы один хэштег")
        out["hashtags"] = json.dumps(tags, ensure_ascii=False)
    with closing(_conn()) as c, c:
        for k, v in out.items():
            _set(c, k, v)
    return settings()


def request_collect() -> None:
    with closing(_conn()) as c, c:
        _set(c, "collect_request", "1")


# ── очередь ──

def _row(r) -> dict:
    d = dict(r)
    for k in ("msg_ids", "media", "tags", "target_msg_ids"):
        try:
            d[k] = json.loads(d.get(k) or ("{}" if k == "media" else "[]"))
        except ValueError:
            d[k] = None
    return d


def _items(c, where: str, params=(), order: str = "COALESCE(publish_at, source_date)", limit: int = 100):
    rows = c.execute(f"SELECT * FROM items WHERE {where} ORDER BY {order} LIMIT {int(limit)}", params)
    return [_row(r) for r in rows]


def overview() -> dict:
    """Всё для экрана пульта одним запросом."""
    today = now_minsk().date().isoformat()
    with closing(_conn()) as c:
        queue = _items(c, "status='scheduled'", order="publish_at")
        reserve = _items(c, "status='candidate'", order="score DESC, source_date DESC")
        # архив — разовый прогон старой ленты: подходящие старые посты, добивают пустые слоты
        archive = _items(c, "status='archive'", order="score DESC, source_date DESC", limit=300)
        # российская техника — только с разрешения владельца (решение 2026-09-28)
        hold = _items(c, "status='hold'", order="score DESC, source_date DESC", limit=300)
        published = _items(c, "status IN ('published','failed')", order="published_at DESC, collected_at DESC",
                           limit=20)
        rejected = _items(c, "status IN ('rejected','removed','expired') AND collected_at > datetime('now','-3 days')",
                          order="collected_at DESC", limit=30)
        counts = {r["status"]: r["n"] for r in c.execute("SELECT status, COUNT(*) n FROM items GROUP BY status")}
        pub_today = c.execute("SELECT COUNT(*) FROM items WHERE status='published' "
                              "AND date(published_at, '+3 hours')=?", (today,)).fetchone()[0]
        pub_week = c.execute("SELECT COUNT(*) FROM items WHERE status='published' "
                             "AND published_at > datetime('now','-7 days')").fetchone()[0]
        hb = c.execute("SELECT beat_at, detail FROM heartbeats WHERE worker='dronenews'").fetchone()
        try:  # таблица появилась 2026-09-27 — на старой базе её может не быть
            audience = [dict(r) for r in c.execute("SELECT day, members FROM audience ORDER BY day")]
        except sqlite3.OperationalError:
            audience = []
    return {
        "settings": settings(),
        "queue": queue, "reserve": reserve, "archive": archive, "hold": hold, "published": published, "rejected": rejected,
        "stats": {"published_today": pub_today, "published_week": pub_week,
                  "in_queue": len(queue), "reserve": len(reserve), "archive": counts.get("archive", 0),
                  "hold": len(hold),
                  "counts": counts},
        "heartbeat": dict(hb) if hb else None,
        "audience": audience,
        "now": now_minsk().isoformat(),
    }


def _free_slot(c, now: datetime):
    """Ближайший свободный сегодняшний слот publish_times, или None."""
    times = json.loads((c.execute("SELECT value FROM settings WHERE key='publish_times'").fetchone()
                        or {"value": DEFAULTS["publish_times"]})["value"])
    taken = set()
    for (pa,) in c.execute("SELECT publish_at FROM items WHERE status='scheduled'"):
        try:
            taken.add(datetime.fromisoformat(pa).astimezone(MINSK).strftime("%Y-%m-%d %H:%M"))
        except (TypeError, ValueError):
            pass
    for t in sorted(times):
        h, m = map(int, t.split(":"))
        slot = datetime.combine(now.date(), time(h, m), tzinfo=MINSK)
        if slot > now and slot.strftime("%Y-%m-%d %H:%M") not in taken:
            return slot
    return None


def item_action(unit_key: str, action: str) -> dict:
    """remove — убрать из очереди/резерва (слот займёт следующий кандидат);
    restore — вернуть отсеянный/убранный пост в резерв;
    schedule — поставить в ближайший свободный слот сегодня;
    publish_now — опубликовать на ближайшем прогоне (≤ 5 минут);
    approve — разрешить российский пост (hold): свежий (моложе 7 дней) → резерв, старый → архив."""
    now = now_minsk()
    with closing(_conn()) as c, c:
        row = c.execute("SELECT status FROM items WHERE unit_key=?", (unit_key,)).fetchone()
        if not row:
            raise PultError("Пост не найден — обнови пульт")
        st = row["status"]
        if st == "published":
            raise PultError("Пост уже опубликован")
        if action == "remove":
            c.execute("UPDATE items SET status='removed', publish_at=NULL WHERE unit_key=?", (unit_key,))
        elif action == "restore":
            c.execute("UPDATE items SET status='candidate', publish_at=NULL, attempts=0, collected_at=datetime('now') "
                      "WHERE unit_key=?", (unit_key,))
        elif action == "schedule":
            slot = _free_slot(c, now)
            if not slot:
                raise PultError("Свободных слотов сегодня нет — убери пост из очереди или добавь время")
            c.execute("UPDATE items SET status='scheduled', publish_at=?, attempts=0 WHERE unit_key=?",
                      (slot.isoformat(), unit_key))
        elif action == "approve":
            if st != "hold":
                raise PultError("Этот пост не ждёт разрешения")
            c.execute("UPDATE items SET status=CASE WHEN source_date >= ? THEN 'candidate' ELSE 'archive' END, "
                      "collected_at=datetime('now') WHERE unit_key=?",
                      ((now - timedelta(days=7)).astimezone(timezone.utc).isoformat(), unit_key))
        elif action == "publish_now":
            c.execute("UPDATE items SET status='scheduled', publish_at=?, attempts=0 WHERE unit_key=?",
                      (now.replace(microsecond=0).isoformat(), unit_key))
        else:
            raise PultError("Неизвестное действие")
    return overview()


def hub_summary():
    """Строка для плитки в хабе: None, если базы нет на этой машине."""
    if not available():
        return None
    try:
        o = overview()
    except sqlite3.Error:
        return None
    st, s = o["stats"], o["settings"]
    return {"active": s["active"], "published_today": st["published_today"],
            "per_day": len(s["publish_times"]), "in_queue": st["in_queue"], "reserve": st["reserve"],
            "archive": st["archive"], "hold": st["hold"]}


def list_heartbeats() -> list:
    """Для health-виджета: beat_at — UTC (SQLite datetime('now')), age_seconds считаем здесь."""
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
