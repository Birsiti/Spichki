# изменено 2026-09-30 20:30
"""
Лёгкий read-only доступ к Postgres Будни_BY из Spihki: таблица heartbeats (health-виджет)
и несколько агрегатов для «пульса» в утреннем плане (pulse()). Ничего не пишет, только
счётчики — проекты изолированы (тот же принцип, что admin/taxi_db.py).

Путь к базе — BUDNI_DATABASE_URL (свой отдельный секрет в bot/secrets.sh,
НЕ переиспользует секреты самого Будни файлом — просто то же значение
скопировано, чтобы утечка/ошибка в одном проекте не задевала другой).
Без него health-виджет просто не показывает строки Будни (available()=False),
не падает.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone

DATABASE_URL = os.environ.get("BUDNI_DATABASE_URL", "")


def available() -> bool:
    return bool(DATABASE_URL)


def list_heartbeats() -> list[dict]:
    """[] если недоступно или подключение не удалось — health-виджет должен
    показать «нет данных» по Будни, а не уронить всю страницу статуса."""
    if not DATABASE_URL:
        return []
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError:
        return []
    try:
        with psycopg.connect(DATABASE_URL, connect_timeout=5, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT worker, beat_at, detail FROM heartbeats ORDER BY worker"
                )
                rows = cur.fetchall()
    except Exception:
        return []
    now = datetime.now(timezone.utc)
    for r in rows:
        r["age_seconds"] = int((now - r["beat_at"]).total_seconds())
        r["beat_at"] = r["beat_at"].isoformat()
    return rows


# Агрегаты за сутки для утреннего плана / «как дела». Один запрос на одном соединении;
# схема — db/schema.sql Будни (vacancies, published_log, contacts, audience_snapshots).
_PULSE_SQL = """
SELECT
  (SELECT count(*) FROM vacancies WHERE is_vacancy AND first_seen_at > now() - interval '24 hours') AS new_24h,
  (SELECT count(*) FROM published_log WHERE published_at > now() - interval '24 hours') AS published_24h,
  (SELECT count(*) FROM publish_queue) AS queue,
  (SELECT count(*) FROM contacts WHERE first_visit > now() - interval '24 hours') AS new_users_24h,
  (SELECT count(*) FROM contacts WHERE last_visit > now() - interval '24 hours') AS active_users_24h,
  (SELECT count(*) FROM contacts) AS users_total
"""


def pulse() -> dict | None:
    """Сводка Будни за сутки или None (нет доступа / ошибка) — вызывающий просто пропустит строку.
    channel_members — последний дневной снимок и его разница с предыдущим (подписчики канала)."""
    if not DATABASE_URL:
        return None
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError:
        return None
    try:
        with psycopg.connect(DATABASE_URL, connect_timeout=5, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(_PULSE_SQL)
                out = dict(cur.fetchone())
                cur.execute("SELECT snap_date, channel_members FROM audience_snapshots "
                            "ORDER BY snap_date DESC LIMIT 2")
                snaps = cur.fetchall()
    except Exception:
        return None
    out["channel_members"] = snaps[0]["channel_members"] if snaps else None
    out["channel_delta"] = (snaps[0]["channel_members"] - snaps[1]["channel_members"]
                            if len(snaps) == 2 and None not in (snaps[0]["channel_members"],
                                                                snaps[1]["channel_members"]) else None)
    return out
