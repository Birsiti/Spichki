# изменено 2026-12-02 12:49
"""
Аренда-бот (@BY_Taxi_Bot) на пульте такси: доступ к схеме arenda в Postgres budni_v2
(та же база, что у Будни — подключение BUDNI_DATABASE_URL, как в admin/budni_db.py).
Код аренды не импортируем — проекты изолированы; файлы аренды читаем только для «конвейера»
(лог ошибок с телефона, свободное место на диске, фото объявлений на проверке). Пишет только:
- arenda.sources — список каналов и групп, откуда ночной сбор (collector.py --all) берёт посты;
- arenda.user_posts + arenda.listings — проверка объявлений из «Разместить» (опубликовать / отклонить / снять).
- arenda.listings — перенос одной действующей карточки аренды в другой раздел.

Python 3.8 на iMac: аннотации только через from __future__ (FastAPI-сигнатуры — в app.py).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import plistlib
import re
import shutil
import subprocess
import sys
import urllib.request
from datetime import date, datetime, time, timedelta, timezone
from typing import Optional

DATABASE_URL = os.environ.get("BUDNI_DATABASE_URL", "")
ARENDA_DIR = os.path.expanduser(os.environ.get("ARENDA_DIR", "~/arenda-bot"))
API_HEALTH = os.environ.get("ARENDA_HEALTH_URL", "http://127.0.0.1:8091/health")
MINSK = timezone(timedelta(hours=3))
_log = logging.getLogger("uvicorn.error")
KINDS = ("car_rent", "driver_wanted", "driver_seeking")   # продажи в ленте нет с 08.10
_SQL = {
    "kinds": "SELECT CASE WHEN kind = 'car_rent' AND not_taxi THEN 'car_own' ELSE kind END AS kind, count(*) AS n FROM arenda.listings WHERE active GROUP BY 1",
    "buyout": "SELECT count(*) AS n FROM arenda.listings WHERE active AND kind = 'car_rent' AND NOT not_taxi AND buyout",   # часть аренды
    # «(+N)» в плитках (владелец, 09.10): попали в ленту сегодня по Минску. 19.11: по first_seen — только впервые появившиеся
    # (по structured_at шли и повторно поднятые старые машины: «+169 новых» при 12 настоящих)
    "today": """SELECT CASE WHEN kind = 'car_rent' AND not_taxi THEN 'car_own' ELSE kind END AS kind, count(*) AS n, count(*) FILTER (WHERE buyout) AS buyout FROM arenda.listings
      WHERE active AND first_seen >= date_trunc('day', now() AT TIME ZONE 'Europe/Minsk') AT TIME ZONE 'Europe/Minsk' GROUP BY 1""",
    "fresh": """SELECT
        count(*) FILTER (WHERE first_seen > now() - interval '24 hours') AS d1,
        count(*) FILTER (WHERE first_seen > now() - interval '7 days') AS d7
      FROM arenda.listings WHERE active""",
    # 19.11 (владелец): по posted_at повторно поднятые старые машины шли как новые (18.11: 163, из них новых 12).
    # Теперь — только впервые появившиеся (first_seen); ночной сбор 00:10–01:16 относим ко вчерашнему дню поста (−3 ч).
    "days": """SELECT ((first_seen AT TIME ZONE 'Europe/Minsk') - interval '3 hours')::date AS day,
        count(*) FILTER (WHERE kind = 'car_rent' AND NOT not_taxi) AS cars,
        count(*) FILTER (WHERE kind = 'driver_wanted') AS jobs,
        count(*) FILTER (WHERE kind = 'driver_seeking') AS drivers
      FROM arenda.listings
      WHERE active AND first_seen > (date_trunc('day', now() AT TIME ZONE 'Europe/Minsk') - interval '16 days') AT TIME ZONE 'Europe/Minsk'
      GROUP BY 1 ORDER BY 1""",
    "price_week": """SELECT count(*) AS n,
        percentile_cont(0.5) WITHIN GROUP (ORDER BY price_amount) AS med,
        percentile_cont(0.25) WITHIN GROUP (ORDER BY price_amount) AS p25,
        percentile_cont(0.75) WITHIN GROUP (ORDER BY price_amount) AS p75,
        count(*) FILTER (WHERE price_amount < 400) AS b1,
        count(*) FILTER (WHERE price_amount >= 400 AND price_amount < 500) AS b2,
        count(*) FILTER (WHERE price_amount >= 500 AND price_amount < 600) AS b3,
        count(*) FILTER (WHERE price_amount >= 600) AS b4
      FROM arenda.listings
      WHERE active AND kind = 'car_rent' AND NOT not_taxi AND price_period = 'week' AND price_amount BETWEEN 50 AND 3000""",
    "price_day": """SELECT count(*) AS n, percentile_cont(0.5) WITHIN GROUP (ORDER BY price_amount) AS med
      FROM arenda.listings WHERE active AND kind = 'car_rent' AND NOT not_taxi AND price_period = 'day' AND price_amount BETWEEN 10 AND 500""",
    # «VW Polo» и «Volkswagen Polo» — одна модель: склеиваем частые сокращения марок
    "models": """SELECT name, count(*) AS n,
        percentile_cont(0.5) WITHIN GROUP (ORDER BY price_amount) FILTER (WHERE price_period = 'week') AS med
      FROM (SELECT price_amount, price_period,
              regexp_replace(regexp_replace(trim(make_model), '^(VW|Фольксваген)\\s+', 'Volkswagen ', 'i'),
                             '^(Шкода)\\s+', 'Skoda ', 'i') AS name
            FROM arenda.listings WHERE active AND kind = 'car_rent' AND NOT not_taxi AND coalesce(make_model, '') <> '') m
      GROUP BY name ORDER BY n DESC, name LIMIT 6""",
    "park_counts": """SELECT count(*) AS total, count(nullif(trim(org_name), '')) AS named,
      count(DISTINCT nullif(trim(org_name), '')) AS orgs
      FROM arenda.listings WHERE active AND kind = 'driver_wanted'""",
    "parks": """SELECT trim(org_name) AS name, count(*) AS n FROM arenda.listings
      WHERE active AND kind = 'driver_wanted' AND coalesce(trim(org_name), '') <> ''
      GROUP BY trim(org_name) ORDER BY n DESC, name LIMIT 5""",
    # 14.11: считаем все виды заявок + анкеты на счёт БелВЭБ (arenda.bank_leads)
    "leads_n": """SELECT
        (SELECT count(*) FROM arenda.leads WHERE created_at > now() - interval '7 days')
          + (SELECT count(*) FROM arenda.bank_leads WHERE created_at > now() - interval '7 days') AS n7,
        (SELECT count(*) FROM arenda.leads) + (SELECT count(*) FROM arenda.bank_leads) AS total""",
    "leads": """SELECT * FROM (
        SELECT d.id, d.created_at, d.kind, d.name, d.phone, d.message, d.want, d.tg_username, l.title
          FROM arenda.leads d LEFT JOIN arenda.listings l ON l.source = d.source AND l.post_msg_id = d.post_msg_id
        UNION ALL
        SELECT b.id, b.created_at, 'bank', b.name, b.phone,
               concat_ws(' · ', nullif(b.city, ''), CASE WHEN coalesce(b.unp, '') <> '' THEN 'УНП ' || b.unp ELSE 'без ИП' END),
               NULL, b.tg_username, NULL
          FROM arenda.bank_leads b) x
      ORDER BY created_at DESC LIMIT 8""",
    "swipes": """SELECT count(*) FILTER (WHERE decision = 'like') AS likes,
        count(*) FILTER (WHERE decision = 'skip') AS skips,
        count(DISTINCT tg_id) AS users, max(at) AS last_at
      FROM arenda.swipes""",
    "posts": """SELECT count(*) AS n, max(collected_at) AS last_collect,
        (SELECT max(structured_at) FROM arenda.listings) AS last_structure,
        (SELECT count(*) FROM arenda.posts p WHERE length(p.text) > 0 AND NOT EXISTS (SELECT 1 FROM arenda.listings l
           WHERE l.source = p.source AND l.post_msg_id = p.msg_id)) AS pending
      FROM arenda.posts""",
    # источники сбора и что каждый дал
    "sources": """SELECT s.username, s.title, s.active, s.added_at, s.last_run_at, s.last_ok, s.last_new, s.last_error,
        (SELECT count(*) FROM arenda.posts p WHERE p.source = s.username) AS posts,
        (SELECT count(*) FROM arenda.listings l WHERE l.source = s.username AND l.active) AS live,
        (SELECT max(posted_at) FROM arenda.posts p WHERE p.source = s.username) AS last_post,
        (SELECT count(*) FROM arenda.posts p WHERE p.source = s.username AND p.posted_at > now() - interval '24 hours') AS day
      FROM arenda.sources s ORDER BY s.active DESC, s.added_at""",
    # объявления из «Разместить»: все на проверке + решения за 3 дня (чтобы можно было передумать)
    "moderation": """SELECT id, created_at, kind, status, title, make_model, car_year, price_amount, price_period, org_name, city,
        summary, name, phone, tg_username, cardinality(photos) AS nphotos, reviewed_at,
        category, address, hours, discount, features, buyout, buyout_months, down_payment, services, park_fee, driver_share, tariffs
      FROM arenda.user_posts
      WHERE status = 'pending' OR reviewed_at > now() - interval '3 days'
      ORDER BY (status = 'pending') DESC, coalesce(reviewed_at, created_at) DESC LIMIT 30""",
    # посещаемость: arenda.visits (день × человек) и arenda.users (первый/последний заход, подписка на канал)
    "att": """SELECT
        count(DISTINCT tg_id) FILTER (WHERE day = (now() AT TIME ZONE 'Europe/Minsk')::date) AS d1,
        count(DISTINCT tg_id) FILTER (WHERE day > (now() AT TIME ZONE 'Europe/Minsk')::date - 7) AS d7,
        count(DISTINCT tg_id) FILTER (WHERE day > (now() AT TIME ZONE 'Europe/Minsk')::date - 30) AS d30,
        coalesce(sum(opens) FILTER (WHERE day = (now() AT TIME ZONE 'Europe/Minsk')::date), 0) AS opens1,
        coalesce(sum(swipes) FILTER (WHERE day = (now() AT TIME ZONE 'Europe/Minsk')::date), 0) AS swipes1
      FROM arenda.visits""",
    "att_users": """SELECT count(*) AS total,
        count(*) FILTER (WHERE first_seen > now() - interval '7 days') AS new7,
        count(*) FILTER (WHERE subscribed) AS subs, count(*) FILTER (WHERE subscribed IS NOT NULL) AS checked
      FROM arenda.users""",
    "att_days": """SELECT v.day, count(*) AS users,
        count(*) FILTER (WHERE (u.first_seen AT TIME ZONE 'Europe/Minsk')::date = v.day) AS new, sum(v.swipes) AS swipes
      FROM arenda.visits v JOIN arenda.users u ON u.tg_id = v.tg_id
      WHERE v.day > (now() AT TIME ZONE 'Europe/Minsk')::date - 14 GROUP BY v.day ORDER BY v.day""",
    "att_people": """SELECT u.tg_id, u.username, u.first_name, u.first_seen, u.last_seen, u.subscribed,
        coalesce((SELECT sum(swipes) FROM arenda.visits v WHERE v.tg_id = u.tg_id), 0) AS swipes,
        (SELECT count(*) FROM arenda.visits v WHERE v.tg_id = u.tg_id) AS days
      FROM arenda.users u ORDER BY u.last_seen DESC LIMIT 10""",
    # заявки владельцев до открытия (arenda-bot server/prelaunch.py): человек ввёл номер на экране с таймером, владелец решает
    "invites": """SELECT c.id, c.phone, c.tg_id, c.tg_name, c.status, c.created_at, c.decided_at, c.code, u.username,
        (SELECT count(*) FROM arenda.listings l WHERE l.active AND c.phone = ANY(l.phones)) AS n,
        (SELECT string_agg(t, ' · ') FROM (SELECT l.title AS t FROM arenda.listings l WHERE l.active AND c.phone = ANY(l.phones)
           ORDER BY l.posted_at DESC LIMIT 3) x) AS sample
      FROM arenda.phone_claims c LEFT JOIN arenda.users u ON u.tg_id = c.tg_id
      WHERE c.kind = 'invite' ORDER BY (c.status = 'pending') DESC, c.created_at DESC LIMIT 100""",
    "remind_n": "SELECT count(*) AS n FROM arenda.launch_remind WHERE notified_at IS NULL",
    # жалобы на объявления (arenda-bot server/reports.py): две от разных людей скрывают карточку до решения владельца
    "reports": """SELECT l.source, l.post_msg_id, l.no, l.title, l.phones, l.held, l.active, count(*) AS n,
        max(r.created_at) AS last_at, array_agg(DISTINCT r.reason) AS reasons
      FROM arenda.reports r JOIN arenda.listings l ON l.source = r.source AND l.post_msg_id = r.post_msg_id
      WHERE r.cleared_at IS NULL GROUP BY l.source, l.post_msg_id, l.no, l.title, l.phones, l.held, l.active
      ORDER BY l.held DESC, max(r.created_at) DESC LIMIT 50""",
    # владельцы номеров (arenda-bot server/owners.py): звонки с кодом ждут решения владельца, у кого какие номера
    "own_claims": """SELECT c.id, c.phone, c.tg_id, c.tg_name, c.code, c.created_at,
        (SELECT count(*) FROM arenda.listings l WHERE l.active AND c.phone = ANY(l.phones)) AS n
      FROM arenda.phone_claims c WHERE c.kind = 'call' AND c.status = 'pending' ORDER BY c.id""",
    "own_access": """SELECT a.phone, a.tg_id, a.via, a.created_at, u.username, u.first_name,
        (SELECT count(*) FROM arenda.listings l WHERE l.active AND a.phone = ANY(l.phones)) AS n
      FROM arenda.phone_access a LEFT JOIN arenda.users u ON u.tg_id = a.tg_id
      WHERE a.revoked_at IS NULL ORDER BY a.phone, (a.via = 'helper'), a.created_at LIMIT 200""",
    "own_stats": """SELECT count(*) FILTER (WHERE asked_tg IS NOT NULL) AS asked,
        count(*) FILTER (WHERE asked_tg IS NOT NULL AND decision <> 'asked') AS answered,
        count(*) FILTER (WHERE decision = 'hide' AND coalesce(decided_by, -1) <> 0) AS hidden,   -- 17.11: 0 = скрыли мы (server/hide.py)
        (SELECT count(*) FROM arenda.users WHERE strict) AS strict,
        (SELECT count(*) FROM arenda.chats) AS chats,
        (SELECT count(*) FROM arenda.chats WHERE created_at > now() - interval '7 days') AS chats7,
        (SELECT coalesce(sum(msgs), 0) FROM arenda.chats) AS msgs
      FROM arenda.owner_items""",
}


class SourceError(Exception):
    pass


_TME = re.compile(r"^(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me)/(?:s/)?", re.I)
_USERNAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{3,31}$")


def normalize_source(raw: str) -> str:
    """'@arendaAvtoBy', 't.me/arendaAvtoBy', 'https://t.me/s/arendaAvtoBy/123' → 'arendaAvtoBy'."""
    s = (raw or "").strip()
    if re.search(r"t\.me/(\+|joinchat/)", s, re.I) or s.startswith("+"):
        raise SourceError("Приватную ссылку-приглашение пока добавить нельзя — нужен публичный @username канала или группы")
    s = _TME.sub("", s).lstrip("@").split("?")[0].split("/")[0].strip()
    if not _USERNAME.match(s):
        raise SourceError("Не похоже на канал: впиши @username или ссылку t.me/…")
    return s


def _db():
    import psycopg
    return psycopg.connect(DATABASE_URL, connect_timeout=5, autocommit=True)


def add_source(raw: str) -> str:
    """'added' | 'reactivated'; повтор → SourceError. Регистр не важен: @ArendaAvtoBy = arendaAvtoBy."""
    name = normalize_source(raw)
    with _db() as conn:
        row = conn.execute("SELECT username, active FROM arenda.sources WHERE lower(username) = lower(%s)", (name,)).fetchone()
        if row and row[1]:
            raise SourceError("@" + row[0] + " уже в списке")
        if row:
            conn.execute("UPDATE arenda.sources SET active = true WHERE username = %s", (row[0],))
            return "reactivated"
        conn.execute("INSERT INTO arenda.sources (username) VALUES (%s)", (name,))
        return "added"


def set_source_active(username: str, active: bool) -> None:
    with _db() as conn:
        if not conn.execute("UPDATE arenda.sources SET active = %s WHERE username = %s RETURNING 1", (active, username)).fetchone():
            raise SourceError("Такого источника нет")


class ModerationError(Exception):
    pass


USER_SOURCE = "bytaxi"          # так объявления из «Разместить» лежат в arenda.listings (post_msg_id = id)


def moderate(post_id: int, action: str, reason: str = "") -> str:
    """publish — в ленту бота (posted_at = сейчас, наверх); reject — отклонить; unpublish — снять из ленты (= отклонено).
    Автору сообщает бот (bot.py) — ему сбрасываем notified. reason — причина отказа, бот пишет её автору (02.11)."""
    if action not in ("publish", "reject", "unpublish"):
        raise ModerationError("Неизвестное действие")
    with _db() as conn:
        row = conn.execute("SELECT status FROM arenda.user_posts WHERE id = %s", (post_id,)).fetchone()
        if not row:
            raise ModerationError("Объявление не найдено")
        if action == "publish":
            conn.execute(
                "INSERT INTO arenda.listings (source, post_msg_id, kind, title, make_model, car_year, price_amount, price_period, "
                "summary, phones, org_name, city, photos, posted_at, category, address, map_url, hours, discount, features, "
                "buyout, buyout_months, down_payment, services, park_fee, driver_share, tariffs, not_taxi) "
                "SELECT %s, id, kind, title, make_model, car_year, price_amount, price_period, summary, ARRAY[phone] || coalesce(phones_extra, '{}'), org_name, "
                "city, photos, now(), category, address, map_url, hours, discount, features, buyout, buyout_months, down_payment, services, "
                "park_fee, driver_share, tariffs, not_taxi "
                "FROM arenda.user_posts WHERE id = %s "
                "ON CONFLICT (source, post_msg_id) DO UPDATE SET active = true, posted_at = now()", (USER_SOURCE, post_id))
            status = "published"
        else:
            conn.execute("UPDATE arenda.listings SET active = false WHERE source = %s AND post_msg_id = %s", (USER_SOURCE, post_id))
            status = "rejected"
        if row[0] != status:
            conn.execute("UPDATE arenda.user_posts SET status = %s, reviewed_at = now(), notified = false, reject_reason = %s WHERE id = %s",
                         (status, (reason or "").strip()[:300] or None if status == "rejected" else None, post_id))
        return status


def claim_decide(claim_id: int, action: str) -> str:
    """Звонок с кодом: approve — номер закрепит и человеку напишет бот (owners.tell_calls), reject — сообщит об отказе."""
    if action not in ("approve", "reject"):
        raise ModerationError("Неизвестное действие")
    status = "approved" if action == "approve" else "rejected"
    with _db() as conn:
        n = conn.execute("UPDATE arenda.phone_claims SET status = %s, decided_at = now() WHERE id = %s AND kind = 'call' "
                         "AND status = 'pending'", (status, claim_id)).rowcount
    if not n:
        raise ModerationError("Заявка уже решена или не найдена")
    return status


def invite_decide(claim_id: int, action: str) -> str:
    """Заявка владельца до открытия: approve — бот закрепит номер за человеком и напишет ему, reject — сообщит об отказе."""
    if action not in ("approve", "reject"):
        raise ModerationError("Неизвестное действие")
    status = "approved" if action == "approve" else "rejected"
    with _db() as conn:
        n = conn.execute("UPDATE arenda.phone_claims SET status = %s, decided_at = now() WHERE id = %s AND kind = 'invite' "
                         "AND status = 'pending'", (status, claim_id)).rowcount
    if not n:
        raise ModerationError("Заявка уже решена или не найдена")
    return status


def report_decide(no: int, action: str) -> str:
    """Жалобы на карточку №no: restore — оставить/вернуть в ленту, remove — убрать из ленты. Жалобы по ней закрываются."""
    if action not in ("restore", "remove"):
        raise ModerationError("Неизвестное действие")
    with _db() as conn:
        row = conn.execute("SELECT source, post_msg_id FROM arenda.listings WHERE no = %s", (no,)).fetchone()
        if not row:
            raise ModerationError("Объявление не найдено")
        conn.execute("UPDATE arenda.listings SET active = %s, held = false, price_guard_override = CASE WHEN %s AND price_guard_state IS NOT NULL THEN true ELSE price_guard_override END WHERE source = %s AND post_msg_id = %s",
                     (action == "restore", action == "restore", row[0], row[1]))
        conn.execute("UPDATE arenda.reports SET cleared_at = now() WHERE source = %s AND post_msg_id = %s AND cleared_at IS NULL", (row[0], row[1]))
    return action


def listing_section(kind: str, not_taxi: bool) -> str:
    return "car_own" if kind == "car_rent" and not_taxi else kind


def move_rental(no: int, section: str) -> str:
    """Перенести одну карточку и закрепить её раздел при переразборе."""
    if section not in ("car_rent", "car_own"):
        raise ModerationError("Неизвестный раздел аренды")
    with _db() as conn, conn.transaction():
        row = conn.execute(
            "SELECT kind, not_taxi, active AND NOT coalesce(preview, false), held, merged_into_no, hand_fixed "
            "FROM arenda.listings WHERE no = %s FOR UPDATE", (no,),
        ).fetchone()
        if not row:
            raise ModerationError("Объявление не найдено")
        kind, not_taxi, active, held, merged_into, fixed = row
        if kind != "car_rent" or not active or held or merged_into is not None:
            raise ModerationError("Перенос доступен для действующих карточек аренды")
        previous = listing_section(kind, not_taxi)
        if previous == section and "kind" in (fixed or []):
            return section
        conn.execute(
            "UPDATE arenda.listings SET not_taxi = %s, "
            "hand_fixed = CASE WHEN 'kind' = ANY(COALESCE(hand_fixed, ARRAY[]::text[])) "
            "THEN hand_fixed ELSE array_append(COALESCE(hand_fixed, ARRAY[]::text[]), 'kind') END "
            "WHERE no = %s", (section == "car_own", no),
        )
    _log.info("BY Taxi: раздел объявления №%s: %s → %s", no, previous, section)
    return section


_MANAGE_VISIBLE = "active AND NOT coalesce(held, false) AND NOT coalesce(preview, false) AND merged_into_no IS NULL"
_MANAGE_FILTERS = {
    "car_rent": "(" + _MANAGE_VISIBLE + ") AND kind = 'car_rent' AND NOT not_taxi",
    "car_own": "(" + _MANAGE_VISIBLE + ") AND kind = 'car_rent' AND not_taxi",
    "driver_wanted": "(" + _MANAGE_VISIBLE + ") AND kind = 'driver_wanted'",
    "ads": "boost_until IS NOT NULL",
}
_AD_ENDING = _MANAGE_VISIBLE + " AND boost_until > now() AND boost_until <= now() + interval '48 hours'"
_AD_KINDS = ("car_rent", "driver_wanted", "driver_seeking")


def _ad_status(until: Optional[datetime], visible: bool) -> dict:
    if until is None:
        return {"ad_until": None, "ad_live": False}
    return {"ad_until": until.astimezone(MINSK).isoformat(),
            "ad_live": visible and until > datetime.now(MINSK)}


def manage_list(section: str, query: str = "", before: Optional[int] = None) -> dict:
    condition = _MANAGE_FILTERS.get(section)
    if section == "ending_ads":
        condition = _AD_ENDING
    elif section == "live_ads":
        condition = _MANAGE_VISIBLE + " AND boost_until > now()"
    elif section == "all" and query:
        condition = " OR ".join("(" + _MANAGE_FILTERS[k] + ")" for k in ("car_rent", "car_own", "driver_wanted"))
        condition = "(" + condition + ")"
    if condition is None:
        raise ModerationError("Неизвестный раздел")
    if section in ("ads", "live_ads", "ending_ads") and not query:
        condition = "(" + condition + ") AND NOT EXISTS (SELECT 1 FROM arenda.ad_campaigns c WHERE arenda.listings.no=ANY(c.listing_nos))"
    limit = 20
    with _db() as conn:
        totals = conn.execute(
            "SELECT " + ", ".join("count(*) FILTER (WHERE " + _MANAGE_FILTERS[k] + ")" for k in _MANAGE_FILTERS)
            + " FROM arenda.listings"
        ).fetchone()
        rows = conn.execute(
            "SELECT no, title, kind, not_taxi, price_amount, price_period, boost_until, "
            "(" + _MANAGE_VISIBLE + "), photos FROM arenda.listings WHERE " + condition +
            " AND (%s::bigint IS NULL OR no < %s) "
            "AND (%s = '' OR strpos(lower(coalesce(title,'')),lower(%s)) > 0 OR no::text = %s) "
            "ORDER BY no DESC LIMIT %s",
            (before, before, query, query, query.lstrip("№").strip(), limit + 1),
        ).fetchall()
    items = [{"no": r[0], "title": r[1], "section": listing_section(r[2], r[3]),
              "price": _num(r[4]), "period": r[5], "active": bool(r[7]), "photo": bool(r[8]), "photo_revision": _photo_revision(r[8]),
              **_ad_status(r[6], bool(r[7]))} for r in rows[:limit]]
    return {"items": items, "counts": dict(zip(_MANAGE_FILTERS, totals)),
            "next": items[-1]["no"] if len(rows) > limit else None}


def ad_deadline(last_day: date) -> datetime:
    today = datetime.now(MINSK).date()
    if not today <= last_day <= today + timedelta(days=89):
        raise ModerationError("Выберите последний день показа в пределах 90 дней")
    return datetime.combine(last_day + timedelta(days=1), time.min, MINSK)


def set_listing_ad(no: int, last_day: Optional[date]) -> None:
    """Обновить только срок существующего механизма «Партнёр сервиса»."""
    until = ad_deadline(last_day) if last_day is not None else None
    with _db() as conn:
        row = conn.execute(
            "UPDATE arenda.listings SET boost_until = %s WHERE no = %s AND "
            "(%s::timestamptz IS NULL OR ((" + _MANAGE_VISIBLE + ") AND kind = ANY(%s))) RETURNING no",
            (until, no, until, list(_AD_KINDS)),
        ).fetchone()
    if not row:
        raise ModerationError("Для рекламы нужна действующая карточка в ленте")
    _log.info("BY Taxi: реклама объявления №%s, срок %s", no, until)


def _photo_revision(photos) -> str:
    return hashlib.sha256(json.dumps(list(photos or [])).encode()).hexdigest()


def edit_listing_photo(no: int, revision: str, index: int, action: str) -> None:
    if action not in ("remove", "first"):
        raise ModerationError("Неизвестное действие с фото")
    with _db() as conn, conn.transaction():
        row = conn.execute(
            "SELECT photos, kind, (" + _MANAGE_VISIBLE + ") FROM arenda.listings WHERE no=%s FOR UPDATE", (no,)
        ).fetchone()
        if not row or row[1] != "car_rent" or not row[2]:
            raise ModerationError("Фото можно исправить у действующей карточки аренды")
        photos = list(row[0] or [])
        if _photo_revision(photos) != revision or not 0 <= index < len(photos):
            raise ModerationError("Фото уже изменились. Откройте карточку заново")
        previous = photos[:]
        target = photos.pop(index)
        if action == "first":
            photos.insert(0, target)
        conn.execute(
            "UPDATE arenda.listings SET photos=%s, hand_fixed=CASE "
            "WHEN 'photos'=ANY(coalesce(hand_fixed,ARRAY[]::text[])) THEN hand_fixed "
            "ELSE array_append(coalesce(hand_fixed,ARRAY[]::text[]),'photos') END WHERE no=%s",
            (photos, no),
        )
    _log.info("BY Taxi: фото №%s, %s: %s → %s", no, action, previous, photos)


def listing_card(no: int) -> dict:
    """Карточка объявления по номеру для пульта («Найти по номеру»): что это, в ленте ли, жалобы."""
    with _db() as conn:
        r = conn.execute(
            "SELECT l.no, l.title, l.price_amount, l.price_period, l.phones, l.active, l.held, l.source, l.post_msg_id, l.merged_into_no, "
            "(SELECT count(*) FROM arenda.reports x WHERE x.source = l.source AND x.post_msg_id = l.post_msg_id AND x.cleared_at IS NULL), "
            "l.kind, l.not_taxi, l.boost_until, l.preview, l.photos FROM arenda.listings l WHERE l.no = %s", (no,)).fetchone()
    if not r:
        raise ModerationError("Объявление не найдено")
    return {"no": r[0], "title": r[1], "price": _num(r[2]), "period": r[3], "phone": (r[4] or [""])[0], "active": r[5], "held": r[6],
            "where": "из бота" if r[7] == "bytaxi" else "t.me/%s/%s" % (r[7], r[8]), "merged_into": r[9], "reports": r[10],
            "section": listing_section(r[11], r[12]), "preview": bool(r[14]),
            "photo_count": len(r[15] or []), "photo_revision": _photo_revision(r[15]),
            "ad_allowed": bool(r[5] and not r[6] and r[9] is None and not r[14] and r[11] in _AD_KINDS),
            **_ad_status(r[13], bool(r[5] and not r[6] and r[9] is None and not r[14]))}


CONTACT_STATUSES = ("called", "talked", "deal", "no")      # звонил / ответил / договорились / не надо
_CONTACTS_SQL = r"""
WITH c AS (
  SELECT l.kind, l.source, l.title, l.posted_at,
         arenda.nick_of(l.contact_tg) AS nick,                 -- та же формула, что у бота (владельцы по нику)
         p AS phone
  FROM arenda.listings l
  LEFT JOIN LATERAL unnest(CASE WHEN cardinality(l.phones) = 0 THEN ARRAY[NULL::text] ELSE l.phones END) p ON true
  WHERE l.active AND l.source <> 'bytaxi')
SELECT coalesce(c.phone, c.nick) AS key, c.phone, max(c.nick) AS nick, count(*) AS cards,
       array_agg(DISTINCT c.kind) AS kinds, array_agg(DISTINCT c.source) AS sources, max(c.posted_at) AS last_at,
       (array_agg(c.title ORDER BY c.posted_at DESC))[1] AS sample, n.status, n.note, t.in_tg, t.username AS tg_user
FROM c LEFT JOIN arenda.contact_notes n ON n.key = coalesce(c.phone, c.nick)
       LEFT JOIN arenda.phone_tg t ON t.phone = c.phone
WHERE coalesce(c.phone, c.nick) IS NOT NULL
  AND (c.phone IS NOT NULL OR c.nick NOT IN (SELECT nick FROM c WHERE phone IS NOT NULL AND nick IS NOT NULL))
GROUP BY coalesce(c.phone, c.nick), c.phone, n.status, n.note, t.in_tg, t.username
ORDER BY count(*) DESC, max(c.posted_at) DESC LIMIT 600"""


def _contact_table(conn) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS arenda.contact_notes (key text PRIMARY KEY, status text, note text NOT NULL DEFAULT '', "
                 "updated_at timestamptz NOT NULL DEFAULT now())")
    conn.execute("CREATE TABLE IF NOT EXISTS arenda.phone_tg (phone text PRIMARY KEY, in_tg boolean NOT NULL, tg_id bigint, username text, "
                 "checked_at timestamptz NOT NULL DEFAULT now())")      # кого из телефонов узнал Telegram (arenda-bot/tg_check.py)


def contacts() -> list:
    """Все, до кого можно дозвониться или написать (телефон или @username из живых объявлений), с пометкой обзвона."""
    with _db() as conn:
        _contact_table(conn)
        rows = conn.execute(_CONTACTS_SQL).fetchall()
        inv = _invites_by_phone(conn)
    return [{"inv": inv.get(r[1]) if r[1] else inv.get("@" + (r[2] or "")), "key": r[0], "phone": r[1], "nick": r[2], "cards": r[3], "kinds": r[4], "sources": r[5], "last_at": _iso(r[6]),
             "sample": r[7], "status": r[8] or "", "note": r[9] or "", "tg": bool(r[10]), "tg_user": r[11]} for r in rows]


def _invites_by_phone(conn) -> dict:
    """Приглашения номера такси (arenda-bot/outreach.py) по телефону — для статуса в «Контактах»."""
    try:
        rows = conn.execute("SELECT phone, status, seg, sent_at, replied_at, confirmed_at FROM arenda.outreach").fetchall()
    except Exception:  # noqa: BLE001 — таблицы ещё нет (рассылку не настраивали)
        return {}
    return {r[0]: {"status": r[1], "seg": r[2], "sent_at": _iso(r[3]), "replied": bool(r[4]), "confirmed_at": _iso(r[5])} for r in rows}


def outreach_overview() -> dict | None:
    """Рассылка приглашений: настройки, очередь, итоги, последние ответы владельцев. None — рассылку ещё не настраивали."""
    with _db() as conn:
        try:
            cf = conn.execute("SELECT paused, per_day, segs, schedule, limited_at, limited_why FROM arenda.outreach_cfg WHERE id = 1").fetchone()
        except Exception:  # noqa: BLE001
            return None
        if not cf:
            return None
        st = dict(conn.execute("SELECT status, count(*) FROM arenda.outreach GROUP BY 1").fetchall())
        queued = dict(conn.execute("SELECT seg, count(*) FROM arenda.outreach WHERE status = 'queued' GROUP BY 1").fetchall())
        today = conn.execute("SELECT count(*) FROM arenda.outreach WHERE (sent_at AT TIME ZONE 'Europe/Minsk')::date = "
                             "(now() AT TIME ZONE 'Europe/Minsk')::date").fetchone()[0]
        replied = conn.execute("SELECT count(*) FROM arenda.outreach WHERE replied_at IS NOT NULL").fetchone()[0]
        recent = conn.execute("SELECT m.phone, m.text, m.at FROM arenda.outreach_msgs m WHERE m.dir = 'in' ORDER BY m.at DESC LIMIT 5").fetchall()
    return {"paused": cf[0], "per_day": cf[1], "segs": list(cf[2] or []), "schedule": cf[3] or {}, "limited_at": _iso(cf[4]), "limited_why": cf[5],
            "today": today, "queued": {"park": queued.get("park", 0), "private": queued.get("private", 0), "budni": queued.get("budni", 0)},
            "sent": st.get("sent", 0), "confirmed": st.get("confirmed", 0), "declined": st.get("declined", 0), "failed": st.get("failed", 0),
            "replied": replied, "recent": [{"phone": r[0], "text": r[1][:200], "at": _iso(r[2])} for r in recent]}


def outreach_set(body: dict) -> None:
    """Управление рассылкой из пульта: пауза/запуск, сколько в день, кому, расписание по дням, образец на номер."""
    import json
    a = body.get("action")
    with _db() as conn:
        if a in ("pause", "resume"):
            conn.execute("UPDATE arenda.outreach_cfg SET paused = %s, updated_at = now()" + ("" if a == "pause" else ", limited_at = NULL"),
                         (a == "pause",))
        elif a == "per_day":
            n = int(body.get("value", 0))
            if not 1 <= n <= 60:
                raise ModerationError("В день можно от 1 до 60")
            conn.execute("UPDATE arenda.outreach_cfg SET per_day = %s, updated_at = now()", (n,))
        elif a == "segs":
            segs = [x for x in body.get("value", []) if x in ("park", "private", "budni")]   # budni — парки из Будни (13.10)
            if not segs:
                raise ModerationError("Выбери хотя бы одну группу")
            conn.execute("UPDATE arenda.outreach_cfg SET segs = %s, updated_at = now()", (segs,))
        elif a == "day":
            d = int(body.get("day", -1))
            if not 0 <= d <= 6:
                raise ModerationError("Нет такого дня")
            w = None
            if not body.get("off"):
                h0, h1 = int(body.get("from", 0)), int(body.get("to", 0))
                if not (0 <= h0 < h1 <= 24):
                    raise ModerationError("Конец окна должен быть позже начала")
                w = [h0, h1]
            conn.execute("UPDATE arenda.outreach_cfg SET schedule = coalesce(schedule, '{}'::jsonb) || %s::jsonb, updated_at = now()",
                         (json.dumps({str(d): w}),))
        elif a == "test":
            ph = re.sub(r"\D", "", str(body.get("phone", "")))
            if not re.fullmatch(r"375\d{9}", ph):
                raise ModerationError("Введите код страны 375 и девять цифр номера")
            conn.execute("UPDATE arenda.outreach_cfg SET test_phone = %s, updated_at = now()", ("+" + ph,))
        else:
            raise ModerationError("Неизвестное действие")


def contact_set(key: str, status: str) -> None:
    """Пометка обзвона. Пустой статус — снять."""
    if status and status not in CONTACT_STATUSES:
        raise ModerationError("Неизвестный статус")
    if not key or len(key) > 80:
        raise ModerationError("Нет контакта")
    with _db() as conn:
        _contact_table(conn)
        if status:
            conn.execute("INSERT INTO arenda.contact_notes (key, status) VALUES (%s, %s) ON CONFLICT (key) DO UPDATE "
                         "SET status = EXCLUDED.status, updated_at = now()", (key, status))
        else:
            conn.execute("DELETE FROM arenda.contact_notes WHERE key = %s", (key,))


def access_revoke(phone: str, tg_id: int) -> None:
    """Убрать у человека доступ к номеру (решение владельца)."""
    with _db() as conn:
        n = conn.execute("UPDATE arenda.phone_access SET revoked_at = now(), revoked_why = 'admin' WHERE phone = %s "
                         "AND tg_id = %s AND revoked_at IS NULL", (phone, tg_id)).rowcount
    if not n:
        raise ModerationError("Доступ уже убран")


def _owners(res) -> dict:
    phones = {}
    for r in res["own_access"]:
        p = phones.setdefault(r["phone"], {"phone": r["phone"], "n": r["n"], "people": []})
        p["people"].append({"tg_id": r["tg_id"], "via": r["via"], "at": _iso(r["created_at"]),
                            "name": r["first_name"] or "", "username": r["username"] or ""})
    st = res["own_stats"][0]
    return {
        "claims": [{"id": r["id"], "phone": r["phone"], "tg_id": r["tg_id"], "who": r["tg_name"] or "", "code": r["code"],
                    "at": _iso(r["created_at"]), "n": r["n"]} for r in res["own_claims"]],
        "phones": list(phones.values()),
        "stats": {k: int(st[k] or 0) for k in ("asked", "answered", "hidden", "strict", "chats", "chats7", "msgs")},
    }


def new_listings(day: str = "today", limit: int = 30) -> list:
    """19.11 (владелец): список под плиткой «новых сегодня» — впервые появившиеся за сегодня/вчера по Минску, свежие сверху."""
    shift = {"today": 0, "yesterday": 1}.get(day, 0)
    with _db() as conn:
        rows = conn.execute(
            "SELECT no, kind, title, make_model, car_year, price_amount, price_period, source, first_seen, cardinality(photos) > 0 "
            "FROM arenda.listings WHERE active AND merged_into_no IS NULL AND NOT coalesce(held, false) AND kind = ANY(%s) "
            "AND first_seen >= (date_trunc('day', now() AT TIME ZONE 'Europe/Minsk') - make_interval(days => %s)) AT TIME ZONE 'Europe/Minsk' "
            "AND first_seen < (date_trunc('day', now() AT TIME ZONE 'Europe/Minsk') - make_interval(days => %s - 1)) AT TIME ZONE 'Europe/Minsk' "
            "ORDER BY first_seen DESC, no DESC LIMIT %s", (list(KINDS), shift, shift, limit)).fetchall()
    return [{"no": r[0], "kind": r[1], "title": r[2] or " ".join(x for x in (r[3], str(r[4]) if r[4] else "") if x) or "без названия",
             "price": _num(r[5]), "period": r[6], "source": "из приложения" if r[7] == "bytaxi" else r[7],
             "at": r[8].astimezone(MINSK).strftime("%H:%M"), "photo": bool(r[9])} for r in rows]


def listing_photo_path(no: int, index: int = 0, revision: Optional[str] = None):
    """Первое фото для списков или фото указанной позиции для редактора."""
    with _db() as conn:
        r = conn.execute("SELECT photos FROM arenda.listings WHERE no = %s", (int(no),)).fetchone()
    photos = (r[0] or []) if r else []
    if not 0 <= index < len(photos) or not photos[index]:
        return None
    if revision is not None and _photo_revision(photos) != revision:
        return None
    base = os.path.realpath(os.path.join(ARENDA_DIR, "photos"))
    path = os.path.realpath(os.path.join(base, photos[index]))
    return path if path.startswith(base + os.sep) and os.path.isfile(path) else None


def post_photo_path(post_id: int, n: int):
    """Файл фото объявления на проверке (photos/user/<id>/<n>.jpg) или None."""
    path = os.path.join(ARENDA_DIR, "photos", "user", str(int(post_id)), "%d.jpg" % int(n))
    return path if os.path.isfile(path) else None


def users_cumulative(days: list) -> list:
    """27.10 (владелец: график подписчиков канала + линия бота): сколько людей запустили @BY_Taxi_Bot к концу каждого дня.
    days — 'ГГГГ-ММ-ДД' (Минск), как в таблице audience. Не открылась база — пустой список (линию просто не рисуем)."""
    if not DATABASE_URL or not days:
        return []
    try:
        with _db() as conn:
            rows = conn.execute("SELECT (first_seen AT TIME ZONE 'Europe/Minsk')::date FROM arenda.users").fetchall()
    except Exception:  # noqa: BLE001
        return []
    firsts = sorted(r[0].isoformat() for r in rows if r[0])
    out, i = [], 0
    for d in days:
        while i < len(firsts) and firsts[i] <= d:
            i += 1
        out.append(i)
    return out


def available() -> bool:
    return bool(DATABASE_URL)


def _num(x):
    return None if x is None else round(float(x))


def _iso(x):
    return x.isoformat() if x else None


def _schedule(label, now):
    if sys.platform.startswith("linux"):
        from admin.pult_services import unit_status
        return unit_status({"by.arenda.collect": "tg-central-arenda-collect.timer",
                            "by.arenda.structure": "tg-central-arenda-structure.timer"}[label])
    return {"active": None, "next": _next_at(label, now)}

def _next_at(label, now):
    if sys.platform.startswith("linux"):
        return _schedule(label, now)["next"]
    path = os.path.expanduser("~/Library/LaunchAgents/" + label + ".plist")
    try:
        with open(path, "rb") as f:
            entries = plistlib.load(f)["StartCalendarInterval"]
        if isinstance(entries, dict):
            entries = [entries]
        # Оба задания ежедневные. Другой тип расписания требует отдельного расчёта.
        if not all(isinstance(e, dict) and set(e) == {"Hour", "Minute"} for e in entries):
            return None
        slots = sorted((e["Hour"], e["Minute"]) for e in entries)
        if not all(type(h) is int and 0 <= h < 24 and type(m) is int and 0 <= m < 60 for h, m in slots):
            return None
    except (OSError, ValueError, KeyError, TypeError, plistlib.InvalidFileException):
        return None
    for add in range(0, 2):
        day = (now + timedelta(days=add)).date()
        for h, m in slots:
            t = datetime(day.year, day.month, day.day, h, m, tzinfo=MINSK)
            if t > now:
                return t.isoformat()
    return None


def _api_ok() -> bool:
    try:
        with urllib.request.urlopen(API_HEALTH, timeout=2) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001 — недоступен = сбой, а не падение пульта
        return False


def _bot_ok():
    """launchctl list by.arenda.bot: есть PID — живой. None — не смогли узнать."""
    if sys.platform.startswith("linux"):
        from admin.pult_services import unit_status
        return unit_status("tg-central-arenda@bot.service")["active"]
    try:
        out = subprocess.run(["launchctl", "list", "by.arenda.bot"], capture_output=True, text=True, timeout=3).stdout
    except Exception:  # noqa: BLE001
        return None
    return '"PID"' in out


def _client_errors_today(now) -> int:
    path = os.path.join(ARENDA_DIR, "client_errors.log")
    if not os.path.exists(path):
        return 0
    day = now.strftime("%Y-%m-%d")
    try:
        with open(path, encoding="utf8", errors="replace") as f:
            # 09.11: «Script error. @ :0» — чужой скрипт (Telegram/браузер телефона), подробностей нет и не наше — не считаем
            return sum(1 for line in f if line.startswith(day) and "Script error." not in line)
    except OSError:
        return 0


def _promo(cur):
    """Реклама в ленте (29.10): показы, нажатия и сколько разных людей — по двум местам, за сегодня / 7 дней / всё время."""
    cur.execute("SELECT to_regclass('arenda.promo_events') AS t")
    if not cur.fetchone()["t"]:
        return None
    now = datetime.now(MINSK)
    since = {"today": now.replace(hour=0, minute=0, second=0, microsecond=0), "week": now - timedelta(days=7), "all": datetime(2000, 1, 1, tzinfo=MINSK)}
    out = {}
    for period, t0 in since.items():
        out[period] = {p: {"views": 0, "clicks": 0, "more": 0, "vu": 0, "cu": 0} for p in ("vozhd", "slot", "popup", "bankpop", "fhint", "owner")}
        cur.execute("SELECT promo, count(*) FILTER (WHERE ev = 'view') AS views, count(*) FILTER (WHERE ev = 'click') AS clicks, count(*) FILTER (WHERE ev = 'more') AS more, "
                    "count(DISTINCT tg_id) FILTER (WHERE ev = 'view') AS vu, count(DISTINCT tg_id) FILTER (WHERE ev = 'click') AS cu "
                    "FROM arenda.promo_events WHERE at >= %s GROUP BY promo", (t0,))
        for r in cur.fetchall():
            if r["promo"] in out[period]:
                out[period][r["promo"]] = {"views": r["views"], "clicks": r["clicks"], "more": r["more"], "vu": r["vu"], "cu": r["cu"]}
        # 16.11 (владелец): страница банка — сколько человек открыли, нажали «Оставить заявку», сколько анкет
        cur.execute("SELECT to_regclass('arenda.bank_events') AS t")
        if cur.fetchone()["t"]:
            cur.execute("SELECT count(*) FILTER (WHERE act = 'open') AS opens, count(DISTINCT tg_id) FILTER (WHERE act = 'open') AS ou, "
                        "count(DISTINCT tg_id) FILTER (WHERE act = 'form') AS fu FROM arenda.bank_events WHERE at >= %s AND tg_id <> 0", (t0,))
            r = cur.fetchone()
            cur.execute("SELECT count(*) AS n FROM arenda.bank_leads WHERE created_at >= %s", (t0,))
            out[period]["bank"] = {"opens": r["opens"], "ou": r["ou"], "fu": r["fu"], "leads": cur.fetchone()["n"]}
        # «Партнёр сервиса» (05.11, владелец: «не вижу в пульте про ребус»): события boost:<№>, по каждой карточке
        cur.execute("SELECT substr(e.promo, 7)::int AS no, l.title, count(*) FILTER (WHERE e.ev = 'view') AS views, "
                    "count(*) FILTER (WHERE e.ev = 'click') AS clicks, count(DISTINCT e.tg_id) FILTER (WHERE e.ev = 'view') AS vu, "
                    "count(DISTINCT e.tg_id) FILTER (WHERE e.ev = 'click') AS cu, max(l.boost_until) AS until "
                    "FROM arenda.promo_events e LEFT JOIN arenda.listings l ON l.no = substr(e.promo, 7)::int "
                    "WHERE e.promo LIKE 'boost:%%' AND e.at >= %s GROUP BY 1, 2 ORDER BY 1", (t0,))
        out[period]["boost"] = [{"no": r["no"], "title": r["title"] or "", "views": r["views"], "clicks": r["clicks"],
                                 "vu": r["vu"], "cu": r["cu"], "until": (r["until"] - timedelta(seconds=1)).astimezone(MINSK).strftime("%d.%m") if r["until"] else ""} for r in cur.fetchall()]
    return out


def _fav_top(cur) -> dict:
    """«Топ избранного» (13.10, владелец): что люди чаще всего добавляют в избранное (swipes.decision = 'like'), отдельно машины и вакансии парков,
    за сегодня (по Минску), за 7 дней и за всё время. По 5 строк: № объявления, название, цена, сколько человек."""
    now = datetime.now(MINSK)
    since = {"today": now.replace(hour=0, minute=0, second=0, microsecond=0), "week": now - timedelta(days=7), "all": datetime(2000, 1, 1, tzinfo=MINSK)}
    groups = {"cars": ("car_rent", "car_sale"), "jobs": ("driver_wanted",)}
    out = {}
    for period, t0 in since.items():
        out[period] = {}
        for g, kinds in groups.items():
            cur.execute("SELECT l.no, l.title, l.price_amount, l.price_period, count(DISTINCT s.tg_id) AS n, max(s.at) AS last "
                        "FROM arenda.swipes s JOIN arenda.listings l ON l.source = s.source AND l.post_msg_id = s.post_msg_id "
                        "WHERE s.decision = 'like' AND s.at >= %s AND l.kind = ANY(%s) AND l.no IS NOT NULL "
                        "GROUP BY l.no, l.title, l.price_amount, l.price_period ORDER BY n DESC, last DESC LIMIT 5", (t0, list(kinds)))
            out[period][g] = [{"no": r["no"], "name": r["title"], "n": r["n"], "price": _num(r["price_amount"]), "period": r["price_period"]}
                              for r in cur.fetchall()]
    return out


_SUB_KIND = {"car_rent": "Машины", "car_own": "Машины для доставки", "driver_wanted": "Вакансии парков"}
_SUB_FUEL = {"gas": "газ", "petrol": "бензин/дизель", "electro": "электро"}
_SUB_MODE = {"own": "своя машина", "park": "машина парка"}


def _sub_words(q: dict) -> str:
    """Фильтр подписки (ключи как у /api/feed) — словами для пульта."""
    w = []
    if q.get("q"): w.append("«%s»" % q["q"])
    if q.get("city"): w.append(str(q["city"]))
    if q.get("fuel"): w.append(_SUB_FUEL.get(q["fuel"], str(q["fuel"])))
    if q.get("service"): w.append(str(q["service"]))
    if q.get("tariff"): w.append("тариф " + str(q["tariff"]))
    if q.get("mode"): w.append(_SUB_MODE.get(q["mode"], str(q["mode"])))
    lo, hi = _num(q.get("price_min")), _num(q.get("price_max"))
    if lo is not None or hi is not None:
        w.append("цена" + (" от %g" % lo if lo is not None else "") + (" до %g" % hi if hi is not None else "") + " BYN")
    if q.get("fee_max") is not None: w.append("парк берёт до %g%%" % _num(q["fee_max"]))
    if q.get("share_min") is not None: w.append("водителю от %g%%" % _num(q["share_min"]))
    if q.get("buyout"): w.append("выкуп")
    if q.get("photo"): w.append("с фото")
    return ", ".join(w) or "всё подряд, без фильтра"


def _subs(cur) -> dict:
    """«Подписки на новые» (17.10, владелец: «видеть, на что люди подписываются», вместо строки в Спичках): кто, раздел, фильтр словами,
    когда подписался, сколько сообщений ушло сегодня и всего. Только чтение."""
    cur.execute("SELECT to_regclass('arenda.alerts') IS NOT NULL AS ok")
    if not cur.fetchone()["ok"]:
        return {"n": 0, "people": 0, "today": 0, "items": []}
    cur.execute("SELECT a.tg_id, a.kind, a.query, a.label, a.active, a.off_why, a.created_at, u.first_name, u.username, "
                "(SELECT count(*) FROM arenda.alert_sends s WHERE s.tg_id = a.tg_id AND s.kind = a.kind) AS sent, "
                "(SELECT count(*) FROM arenda.alert_sends s WHERE s.tg_id = a.tg_id AND s.kind = a.kind "
                " AND s.at >= date_trunc('day', now() AT TIME ZONE 'Europe/Minsk') AT TIME ZONE 'Europe/Minsk') AS today "
                "FROM arenda.alerts a LEFT JOIN arenda.users u ON u.tg_id = a.tg_id ORDER BY a.active DESC, a.created_at DESC")
    items = [{"who": r["first_name"] or "", "username": r["username"] or "", "tg_id": r["tg_id"], "kind": _SUB_KIND.get(r["kind"], r["kind"]),
              "what": _sub_words(r["query"] or {}), "active": r["active"], "off_why": r["off_why"] or "",
              "at": _iso(r["created_at"]), "sent": r["sent"], "today": r["today"]} for r in cur.fetchall()]
    on = [x for x in items if x["active"]]
    return {"n": len(on), "people": len({x["tg_id"] for x in on}), "today": sum(x["today"] for x in items), "items": items}


# «Почему?» после 👍/👎 (25.10) — ключи как в arenda-bot server/reactions.py REASONS
_RX_WHY = {"u_terms": "условия как в объявлении", "u_car": "машина в порядке", "u_fast": "быстро ответили",
           "d_scam": "обман / развод", "d_terms": "условия другие", "d_silent": "не отвечают"}


def _reactions(cur) -> dict:
    """«Реакции на объявления» (24.10, владелец: «таблица по лайкам»): 👍/👎 владельцам и паркам из arenda.reactions (пишет arenda-bot,
    server/reactions.py). Голос идёт владельцу — первый ключ arenda.okeys (номер или @ник), поэтому строка — владелец, а не карточка.
    Сначала те, у кого больше 👎. Кто голосовал — по каждому владельцу. Только чтение."""
    cur.execute("SELECT to_regclass('arenda.reactions') IS NOT NULL AS ok")
    if not cur.fetchone()["ok"]:
        return {"owners": [], "up": 0, "down": 0, "people": 0}
    cur.execute("SELECT r.owner, count(*) FILTER (WHERE r.vote = 1) AS up, count(*) FILTER (WHERE r.vote = -1) AS down, max(r.at) AS last, "
                "json_agg(json_build_object('who', coalesce(u.first_name, ''), 'un', coalesce(u.username, ''), 'id', r.tg_id, "
                " 'v', r.vote, 'at', r.at, 'no', l.no, 'why', r.reason) ORDER BY r.at DESC) AS votes, "
                "(array_agg(l.no ORDER BY r.at DESC))[1] AS no, "
                "coalesce((SELECT nullif(x.org_name, '') FROM arenda.listings x WHERE nullif(x.org_name, '') IS NOT NULL "
                " AND coalesce((arenda.okeys(x.phones, x.contact_tg))[1], x.source || ':' || x.post_msg_id) = r.owner "
                " ORDER BY x.active DESC, x.no DESC LIMIT 1), "   # 05.11: у парка — название парка, а не машины, за которую голосовали
                " (array_agg(coalesce(nullif(l.org_name, ''), l.title) ORDER BY r.at DESC))[1]) AS name, "
                "(SELECT count(*) FROM arenda.listings x WHERE x.active AND x.no IS NOT NULL AND x.merged_into_no IS NULL "
                " AND coalesce((arenda.okeys(x.phones, x.contact_tg))[1], x.source || ':' || x.post_msg_id) = r.owner) AS live "
                "FROM arenda.reactions r LEFT JOIN arenda.users u ON u.tg_id = r.tg_id "
                "LEFT JOIN arenda.listings l ON l.source = r.source AND l.post_msg_id = r.post_msg_id "
                "GROUP BY r.owner ORDER BY count(*) FILTER (WHERE r.vote = -1) DESC, count(*) FILTER (WHERE r.vote = 1) DESC, max(r.at) DESC")
    owners = [{"owner": r["owner"], "name": r["name"] or "", "no": r["no"], "up": r["up"], "down": r["down"], "live": r["live"],
               "at": _iso(r["last"]), "votes": [dict(v, why=_RX_WHY.get(v.get("why") or "", "")) for v in r["votes"] or []]}
              for r in cur.fetchall()]
    people = {v["id"] for o in owners for v in o["votes"]}
    return {"owners": owners, "up": sum(o["up"] for o in owners), "down": sum(o["down"] for o in owners), "people": len(people)}


def _verified_groups(records, profiles):
    """Group by linked, confirmed identities, never by display name."""
    parent = {}
    def root(i):
        parent.setdefault(i, i)
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for item, ids, org in records:
        ids = sorted(set(i for i in ids if i and i > 0))
        for i in ids[1:]:
            a, b = root(ids[0]), root(i)
            parent[max(a, b)] = min(a, b)
    groups = {}
    for item, ids, org in records:
        ids = sorted(set(i for i in ids if i and i > 0))
        key = str(root(ids[0])) if ids else 'listing-' + str(item['no'])
        g = groups.setdefault(key, {'id': key, 'items': [], 'names': [], 'ids': set()})
        g['items'].append(item)
        g['ids'].update(ids)
        if org or item['kind'] == 'driver_wanted':
            g['names'].append((0 if item['kind'] == 'driver_wanted' else 1, org or item['title']))
    for g in groups.values():
        names = sorted(g.pop('names'), key=lambda x: x[0])
        ids = sorted(g.pop('ids'))
        profile_names = [p.get('first_name') or ('@' + p['username'] if p.get('username') else '') for i in ids if (p := profiles.get(i))]
        g['name'] = next((name for _, name in names if name), None) or next((n for n in profile_names if n), 'Владелец ' + g['id'])
        g['cars'] = sum(x['kind'] == 'car_rent' for x in g['items'])
        g['parks'] = len(g['items']) - g['cars']
        g['confirmed'] = any(x.get('confirmed', False) for x in g['items'])
    return sorted(groups.values(), key=lambda g: (g['name'].casefold(), g['id']))


def _owner_rating_groups(records, profiles):
    """Connected contact identities; never merge by owner name or car model."""
    parent = {}
    def root(k):
        parent.setdefault(k, k)
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k
    prepared = []
    for item, ids, org, contacts in records:
        keys = sorted(set(['tg:' + str(i) for i in ids if i and i > 0] + ['contact:' + c for c in contacts if c]))
        keys = keys or ['listing:' + str(item['no'])]
        for key in keys[1:]:
            a, b = root(keys[0]), root(key)
            parent[max(a, b)] = min(a, b)
        prepared.append((item, ids, org, contacts, keys[0]))
    groups = {}
    for item, ids, org, contacts, key in prepared:
        key = root(key)
        g = groups.setdefault(key, {'id': key, 'items': [], 'names': [], 'contacts': set(), 'ids': set()})
        g['items'].append(item)
        g['ids'].update(i for i in ids if i and i > 0)
        g['contacts'].update(c for c in contacts if c)
        if org or item['kind'] == 'driver_wanted':
            g['names'].append(org or item['title'])
    for g in groups.values():
        names = g.pop('names')
        contacts = sorted(g.pop('contacts'))
        ids = sorted(g.pop('ids'))
        profile_names = [p.get('first_name') or ('@' + p['username'] if p.get('username') else '') for i in ids if (p := profiles.get(i))]
        g['name'] = next((n for n in names + profile_names + contacts if n), 'Контакт не указан · №' + str(g['items'][0]['no']))
        g['cars'] = sum(x['kind'] == 'car_rent' for x in g['items'])
        g['parks'] = len(g['items']) - g['cars']
        g['confirmed'] = any(x['confirmed'] for x in g['items'])
    return sorted(groups.values(), key=lambda g: (-len(g['items']), g['name'].casefold(), g['id']))


def _verified(cur, all_owners=False) -> dict:
    """Активные карточки с зелёной отметкой BY Taxi; правила server/listings.py.
    Парк сворачиваем по тому же ключу и приоритету, что в приложении.
    Владельцы — уникальные Telegram-аккаунты авторов и подтверждённых контактов.
    """
    keys = ("(arenda.okeys(l.phones, l.contact_tg) || ARRAY(SELECT a.phone FROM arenda.user_posts p "
            "JOIN arenda.phone_access a ON a.tg_id = p.tg_id AND a.revoked_at IS NULL "
            "AND a.phone = '@' || arenda.nick_of(p.tg_username) "
            "WHERE l.source = 'bytaxi' AND p.id = l.post_msg_id))")
    self_post = "(l.source = 'bytaxi' AND p.status = 'published' AND p.tg_id > 0)"
    verified = f"EXISTS (SELECT 1 FROM arenda.phone_access a WHERE a.revoked_at IS NULL AND a.phone = ANY({keys}))"
    hidden = ("EXISTS (SELECT 1 FROM arenda.owner_items o WHERE o.decision = 'hide' "
              "AND o.phone = ANY(arenda.okeys(l.phones, l.contact_tg)) AND o.car_key = "
              "arenda.car_key(l.kind, l.make_model, l.org_name, l.title, l.car_year))")
    cur.execute(f"""WITH visible AS (
      SELECT l.*, coalesce({self_post}, false) AS self_post, {verified} AS verified, {keys} AS contact_keys,
        (CASE WHEN {self_post} THEN ARRAY[p.tg_id]::bigint[] ELSE ARRAY[]::bigint[] END || ARRAY(
          SELECT DISTINCT a.tg_id FROM arenda.phone_access a WHERE a.revoked_at IS NULL AND a.tg_id > 0 AND a.phone = ANY({keys})
        )::bigint[]) AS owners,
        coalesce(l.phones[1], l.contact_tg, l.source || ':' || l.post_msg_id) AS park_key,
        greatest(l.posted_at, coalesce(l.renewed_at, l.posted_at)) AS fresh,
        (SELECT o.price FROM arenda.owner_items o WHERE o.price IS NOT NULL AND o.phone = ANY(arenda.okeys(l.phones,l.contact_tg))
          AND o.car_key = arenda.car_key(l.kind,l.make_model,l.org_name,l.title,l.car_year) ORDER BY o.decided_at DESC NULLS LAST LIMIT 1) AS own_price,
        (SELECT o.period FROM arenda.owner_items o WHERE o.price IS NOT NULL AND o.phone = ANY(arenda.okeys(l.phones,l.contact_tg))
          AND o.car_key = arenda.car_key(l.kind,l.make_model,l.org_name,l.title,l.car_year) ORDER BY o.decided_at DESC NULLS LAST LIMIT 1) AS own_period
      FROM arenda.listings l LEFT JOIN arenda.user_posts p ON l.source='bytaxi' AND p.id=l.post_msg_id
      WHERE l.active AND l.merged_into_no IS NULL AND NOT coalesce(l.held,false) AND NOT coalesce(l.preview,false)
        AND l.no IS NOT NULL AND l.kind IN ('car_rent','driver_wanted') AND NOT {hidden}
        AND (l.source='seed' OR l.boost_until > now() OR greatest(l.posted_at, coalesce(l.renewed_at,l.posted_at)) > now() - interval '30 days')
    ), parks AS (
      SELECT DISTINCT ON (park_key) * FROM visible WHERE kind='driver_wanted'
      ORDER BY park_key, self_post DESC, verified DESC, fresh DESC, source DESC, post_msg_id DESC
    ), cards AS (
      SELECT * FROM visible WHERE kind='car_rent' UNION ALL SELECT * FROM parks
    ) SELECT no, kind, title, org_name, not_taxi, city, CASE WHEN price_guard_state='ask' THEN NULL ELSE coalesce(own_price,price_amount) END AS price,
      price_guard_state, coalesce(own_period,price_period) AS period, park_fee, driver_share, share_plus, photos, owners, fresh, verified, contact_keys
      FROM cards WHERE {'TRUE' if all_owners else 'self_post OR verified'} ORDER BY fresh DESC, no DESC""")
    items, records, owners = [], [], set()
    base = os.path.realpath(os.path.join(ARENDA_DIR, 'photos'))
    for r in cur.fetchall():
        owners.update(x for x in r['owners'] if x and x > 0)
        first = (r['photos'] or [None])[0]
        path = os.path.realpath(os.path.join(base, first)) if first else ''
        items.append({'no': r['no'], 'kind': r['kind'], 'title': r['title'] or r['org_name'] or 'Без названия',
                      'city': r['city'], 'personal': bool(r['not_taxi']), 'price': _num(r['price']),
                      'period': r['period'], 'fee': _num(r['park_fee']), 'share': _num(r['driver_share']),
                      'share_plus': bool(r['share_plus']), 'confirmed': bool(r['verified']), 'ask': r['price_guard_state'] == 'ask',
                      'photo': bool(path.startswith(base + os.sep) and os.path.isfile(path))})
        records.append((items[-1], r['owners'], r['org_name'], r['contact_keys'] or []) if all_owners else (items[-1], r['owners'], r['org_name']))
    cur.execute('SELECT tg_id, first_name, username FROM arenda.users WHERE tg_id = ANY(%s)', (list(owners),))
    profiles = {r['tg_id']: r for r in cur.fetchall()}
    groups = _owner_rating_groups(records, profiles) if all_owners else _verified_groups(records, profiles)
    cars = sum(x['kind'] == 'car_rent' for x in items)
    return {'items': items, 'groups': groups, 'cars': cars, 'parks': len(items)-cars, 'owners': len(groups),
            'with_photo': sum(x['photo'] for x in items)}


def overview() -> dict:
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(DATABASE_URL, connect_timeout=5, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            res = {}
            for key, sql in _SQL.items():
                cur.execute(sql)
                res[key] = cur.fetchall()
            cur.execute("SELECT count(*) AS n FROM arenda.listings WHERE " + _AD_ENDING)
            ads_ending = cur.fetchone()["n"]
            res["fav_top"] = _fav_top(cur)
            res["promo"] = _promo(cur)
            res["subs"] = _subs(cur)
            res["reactions"] = _reactions(cur)
            res["verified"] = _verified(cur)
            res["owner_rating"] = _verified(cur, all_owners=True)
            res["owner_rating"].pop("items")  # карточки уже находятся внутри групп

    now = datetime.now(MINSK)
    kinds = {k: 0 for k in KINDS}
    for r in res["kinds"]:
        if r["kind"] in kinds:
            kinds[r["kind"]] = r["n"]

    # 14 дней подряд, пустые дни — нулями (иначе столбики «съезжают»). 19.11: до вчера — сегодняшние придут ночным сбором
    by_day = {r["day"]: r for r in res["days"]}
    days = []
    for i in range(14, 0, -1):
        d = (now - timedelta(days=i)).date()
        r = by_day.get(d) or {}
        days.append({"day": d.isoformat(), "cars": r.get("cars", 0), "jobs": r.get("jobs", 0), "drivers": r.get("drivers", 0)})

    pw, pd = res["price_week"][0], res["price_day"][0]
    sw, posts, ln = res["swipes"][0], res["posts"][0], res["leads_n"][0]
    try:
        disk_gb = round(shutil.disk_usage(ARENDA_DIR).free / 1e9, 1)
    except OSError:
        disk_gb = None
    collect = _schedule("by.arenda.collect", now)
    structure = _schedule("by.arenda.structure", now)

    return {
        "active": sum(kinds.values()),
        "kinds": dict(kinds, buyout=res["buyout"][0]["n"]),   # buyout — внутри car_rent, в active не складываем
        "today": dict({k: 0 for k in KINDS}, **{r["kind"]: r["n"] for r in res["today"] if r["kind"] in KINDS},
                      buyout=sum(r["buyout"] for r in res["today"] if r["kind"] == "car_rent")),
        "fresh": {"d1": res["fresh"][0]["d1"], "d7": sum(x["cars"] + x["jobs"] + x["drivers"] for x in days[-7:]),   # = 7 столбиков
                  "today": sum(r["n"] for r in res["today"] if r["kind"] in KINDS)},   # = сумма «(+N)» в плитках (выкуп внутри аренды)
        "days": days,
        "price": {
            "week": {"n": pw["n"], "med": _num(pw["med"]), "p25": _num(pw["p25"]), "p75": _num(pw["p75"]),
                     "bands": [pw["b1"], pw["b2"], pw["b3"], pw["b4"]]},
            "day": {"n": pd["n"], "med": _num(pd["med"])},
        },
        "models": [{"name": r["name"], "n": r["n"], "med": _num(r["med"])} for r in res["models"]],
        "park_counts": res["park_counts"][0],
        "parks": [{"name": r["name"], "n": r["n"]} for r in res["parks"]],
        "leads": {
            "n7": ln["n7"], "total": ln["total"],
            "items": [{"id": r["id"], "at": _iso(r["created_at"]), "kind": r["kind"], "name": r["name"],
                       "phone": r["phone"], "message": r["message"], "want": r["want"],
                       "username": r["tg_username"], "title": r["title"]} for r in res["leads"]],
        },
        "swipes": {"likes": sw["likes"], "skips": sw["skips"], "users": sw["users"], "last_at": _iso(sw["last_at"])},
        "fav_top": res["fav_top"],
        "promo": res["promo"],
        "subs": res["subs"],
        "reactions": res["reactions"],
        "verified": res["verified"],
        "owner_rating": res["owner_rating"],
        "pipeline": {
            "posts": posts["n"], "pending": posts["pending"],
            "last_collect": _iso(posts["last_collect"]), "next_collect": collect["next"], "collect_timer_active": collect["active"],
            "last_structure": _iso(posts["last_structure"]), "next_structure": structure["next"], "structure_timer_active": structure["active"],
            "api_ok": _api_ok(), "bot_ok": _bot_ok(), "disk_gb": disk_gb,
            "client_errors_today": _client_errors_today(now),
        },
        "sources": [{"username": r["username"], "title": r["title"], "active": r["active"], "added_at": _iso(r["added_at"]),
                     "last_run_at": _iso(r["last_run_at"]), "last_ok": r["last_ok"], "last_new": r["last_new"],
                     "last_error": r["last_error"], "posts": r["posts"], "live": r["live"], "last_post": _iso(r["last_post"]), "day": r["day"]}
                    for r in res["sources"]],
        "moderation": [{"id": r["id"], "at": _iso(r["created_at"]), "kind": r["kind"], "status": r["status"], "title": r["title"],
                        "year": r["car_year"], "price": _num(r["price_amount"]), "period": r["price_period"], "org": r["org_name"],
                        "city": r["city"], "summary": r["summary"], "name": r["name"], "phone": r["phone"],
                        "username": r["tg_username"], "photos": r["nphotos"], "reviewed_at": _iso(r["reviewed_at"]),
                        "category": r["category"], "address": r["address"], "hours": r["hours"], "discount": r["discount"],
                        "features": r["features"] or [], "services": r["services"] or [], "tariffs": r["tariffs"] or [], "buyout": r["buyout"],
                        "buyout_months": r["buyout_months"], "down": _num(r["down_payment"]),
                        "fee": _num(r["park_fee"]), "share": _num(r["driver_share"])}
                       for r in res["moderation"]],
        "ads_ending": ads_ending,
        "attendance": _attendance(res, now),
        "owners": _owners(res),
        "invites": [{"id": r["id"], "phone": r["phone"], "tg_id": r["tg_id"], "who": r["tg_name"] or "", "username": r["username"] or "",
                     "status": r["status"], "at": _iso(r["created_at"]), "n": r["n"], "sample": r["sample"] or "",
                     "how": r["code"] or ""} for r in res["invites"]],
        "remind_n": res["remind_n"][0]["n"],
        "reports": [{"no": r["no"], "title": r["title"], "phone": (r["phones"] or [""])[0], "held": r["held"], "n": r["n"],
                     "reasons": r["reasons"], "at": _iso(r["last_at"]), "where": ("из бота" if r["source"] == "bytaxi" else "t.me/%s/%s" % (r["source"], r["post_msg_id"]))}
                    for r in res["reports"]],
        "bot_link": "https://t.me/BY_Taxi_Bot",
        "helper": helper_overview(),
        "contact_ev": contact_stats(),
    }


_HELPER_SQL = """CREATE TABLE IF NOT EXISTS arenda.helper_rules (
    id serial PRIMARY KEY, text text NOT NULL, active boolean NOT NULL DEFAULT true, created_at timestamptz NOT NULL DEFAULT now())"""


def _contact_owner_groups(rows):
    parents = {}
    def root(k):
        parents.setdefault(k, k)
        while parents[k] != k:
            parents[k] = parents[parents[k]]
            k = parents[k]
        return k
    prepared = []
    for no, kind, title, org, city, photos, keys, owners, profile, people, call, tg, copy, chat, confirmed_keys in rows:
        ids = sorted(set('contact:' + k for k in (keys or []) if k) | set('account:' + str(i) for i in (owners or []) if i))
        ids = ids or ['listing:' + str(no)]
        for k in ids[1:]:
            a, b = root(ids[0]), root(k)
            parents[max(a, b)] = min(a, b)
        counts = dict(call=call, tg=tg, copy=copy, chat=chat)
        confirmed = bool(confirmed_keys)
        name = org or (title if kind == 'driver_wanted' else '') or profile or next(iter(confirmed_keys or keys or []), '') or 'Объявление №' + str(no)
        priority = 0 if org else 1 if kind == 'driver_wanted' else 2 if profile else 3
        item = dict(no=no, kind=kind, title=title or org or 'Без названия', city=city, photo=bool(photos), people=len(people or []), presses=sum(counts.values()), methods=counts, confirmed=bool(confirmed))
        prepared.append((ids[0], priority, name, item, people or []))
    groups = {}
    for key, priority, name, item, people in prepared:
        key = root(key)
        g = groups.setdefault(key, dict(id=key, names=[], items=[], people=set(), methods=dict(call=0,tg=0,copy=0,chat=0), by_kind={}))
        g['names'].append((priority, not item['confirmed'], name))
        g['items'].append(item)
        g['people'].update(people)
        part = g['by_kind'].setdefault(item['kind'], dict(people=set(), presses=0, methods=dict(call=0,tg=0,copy=0,chat=0), confirmed=False))
        part['people'].update(people)
        part['presses'] += item['presses']
        part['confirmed'] = part['confirmed'] or item['confirmed']
        for method, count in item['methods'].items():
            g['methods'][method] += count
            part['methods'][method] += count
    for g in groups.values():
        g['name'] = min(g.pop('names'))[2]
        g['people'] = len(g['people'])
        for part in g['by_kind'].values():
            part['people'] = len(part['people'])
        g['confirmed'] = any(x['confirmed'] for x in g['items'])
        g['presses'] = sum(g['methods'].values())
        g['cars'] = sum(x['kind'] == 'car_rent' for x in g['items'])
        g['parks'] = sum(x['kind'] == 'driver_wanted' for x in g['items'])
        g['items'].sort(key=lambda x: (-x['people'], -x['presses'], x['no']))
    return sorted(groups.values(), key=lambda g: (-g['people'], -g['presses'], g['name'].casefold()))


def _contact_groups_period(conn, start, end):
    rows = conn.execute("""WITH activity AS (
                SELECT source, post_msg_id, array_agg(DISTINCT tg_id) FILTER (WHERE tg_id IS NOT NULL) AS people,
                    count(*) FILTER (WHERE ev='call') AS calls, count(*) FILTER (WHERE ev='tg') AS tgs,
                    count(*) FILTER (WHERE ev='copy') AS copies, count(*) FILTER (WHERE ev='chat') AS chats
                FROM arenda.contact_events WHERE ev IN ('call','tg','copy','chat') AND at >= %s AND at < %s
                GROUP BY 1,2
            ) SELECT l.no,l.kind,l.title,l.org_name,l.city,l.photos,k.keys,o.ids,
              (SELECT coalesce(nullif(u.first_name,''),'@'||nullif(u.username,'')) FROM arenda.users u WHERE u.tg_id=ANY(o.ids) ORDER BY u.tg_id LIMIT 1),
              e.people,e.calls,e.tgs,e.copies,e.chats,
              ARRAY(SELECT DISTINCT a.phone FROM arenda.phone_access a WHERE a.revoked_at IS NULL AND
                (a.phone=ANY(k.keys) OR (p.tg_id=a.tg_id AND a.phone='@'||arenda.nick_of(p.tg_username))) ORDER BY a.phone)
            FROM activity e JOIN arenda.listings l USING(source,post_msg_id)
            LEFT JOIN arenda.user_posts p ON l.source='bytaxi' AND p.id=l.post_msg_id
            CROSS JOIN LATERAL (SELECT arenda.okeys(l.phones,l.contact_tg) AS keys) k
            CROSS JOIN LATERAL (SELECT ARRAY(SELECT DISTINCT a.tg_id FROM arenda.phone_access a WHERE a.revoked_at IS NULL AND a.tg_id>0 AND a.phone=ANY(k.keys))::bigint[] ||
              CASE WHEN p.tg_id>0 AND p.status='published' THEN ARRAY[p.tg_id]::bigint[] ELSE ARRAY[]::bigint[] END AS ids) o
            WHERE l.active AND l.no IS NOT NULL AND l.merged_into_no IS NULL AND NOT coalesce(l.held,false) AND NOT coalesce(l.preview,false)
            AND NOT EXISTS (SELECT 1 FROM arenda.owner_items oi WHERE oi.decision='hide' AND oi.phone=ANY(k.keys)
                AND oi.car_key=arenda.car_key(l.kind,l.make_model,l.org_name,l.title,l.car_year))""", (start,end)).fetchall()
    return _contact_owner_groups(rows)


def _contact_period_summary(conn, start, end):
    rows = conn.execute("""SELECT ev,count(*) FROM arenda.contact_events WHERE at >= %s AND at < %s GROUP BY ev""", (start,end)).fetchall()
    counts = dict(rows)
    people, opened, converted = conn.execute("""WITH per_listing AS (
        SELECT tg_id, min(at) FILTER (WHERE ev='open') AS opened, max(at) FILTER (WHERE ev IN ('call','tg','copy','chat')) AS acted
        FROM arenda.contact_events WHERE at >= %s AND at < %s AND tg_id IS NOT NULL GROUP BY tg_id,source,post_msg_id
    ) SELECT count(DISTINCT tg_id) FILTER (WHERE acted IS NOT NULL), count(DISTINCT tg_id) FILTER (WHERE opened IS NOT NULL),
        count(DISTINCT tg_id) FILTER (WHERE acted >= opened) FROM per_listing""", (start,end)).fetchone()
    return dict(counts=counts, people=people, opened=opened, converted=converted, presses=sum(counts.get(k,0) for k in ('call','tg','copy','chat')))


def _contact_analytics(conn):
    now, first, first_identified = conn.execute("SELECT now(), min(at), min(at) FILTER (WHERE tg_id IS NOT NULL) FROM arenda.contact_events").fetchone()
    now = now.astimezone(MINSK)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    result = {}
    for label, start, prev_start, prev_end in (
        ('today',midnight,midnight-timedelta(days=1),now-timedelta(days=1)),
        ('7',now-timedelta(days=7),now-timedelta(days=14),now-timedelta(days=7)),
        ('30',now-timedelta(days=30),now-timedelta(days=60),now-timedelta(days=30)),
    ):
        current = _contact_period_summary(conn,start,now)
        previous = _contact_period_summary(conn,prev_start,prev_end) if first and first <= prev_start else None
        if previous is not None and (not first_identified or first_identified > prev_start):
            previous['people'] = None
        groups = _contact_groups_period(conn,start,now)
        step = timedelta(hours=3) if label=='today' else timedelta(days=1)
        cursor = midnight if label=='today' else start.replace(hour=0,minute=0,second=0,microsecond=0)
        rows = conn.execute("""SELECT b.bucket,count(DISTINCT e.tg_id),count(e.ev)
            FROM generate_series(%s::timestamptz,%s::timestamptz,%s::interval) AS b(bucket)
            LEFT JOIN arenda.contact_events e ON e.at >= greatest(b.bucket,%s) AND e.at < least(b.bucket+%s::interval,%s)
            AND e.ev IN ('call','tg','copy','chat') WHERE b.bucket < %s GROUP BY b.bucket ORDER BY b.bucket""",
            (cursor,now,step,start,step,now,now)).fetchall()
        bins = [dict(day=b.astimezone(MINSK).date().isoformat(), label=b.astimezone(MINSK).strftime('%H:%M' if label=='today' else '%d.%m'),people=p,presses=n) for b,p,n in rows]
        result[label] = dict(current, previous=previous, owner_groups=groups, days=bins,
            complete=bool(first and first <= start), people_complete=bool(first_identified and first_identified <= start),
            first_identified=first_identified.astimezone(MINSK).date().isoformat() if first_identified else None)
    return result


def contact_stats() -> dict:
    """01.11: «Связались с владельцами» — нажатия в шторке контакта (arenda-bot server/contact_ev.py), за 7 дней и сегодня."""
    with _db() as conn:
        try:
            ev = conn.execute("SELECT ev, count(*) FILTER (WHERE at > now() - interval '7 days'), "
                              "count(*) FILTER (WHERE at >= date_trunc('day', now() AT TIME ZONE 'Europe/Minsk') AT TIME ZONE 'Europe/Minsk') "
                              "FROM arenda.contact_events GROUP BY 1").fetchall()
            people = conn.execute("SELECT count(DISTINCT tg_id) FROM arenda.contact_events "
                                  "WHERE ev IN ('call','tg','copy','chat') AND at > now() - interval '7 days'").fetchone()[0]
            # 06.11: люди, а не нажатия, и только живые объявления. Записи до 06.11 без tg_id — каждая за одного.
            top = conn.execute("SELECT l.no, l.title, count(DISTINCT e.tg_id) + count(*) FILTER (WHERE e.tg_id IS NULL) "
                               "FROM arenda.contact_events e JOIN arenda.listings l "
                               "ON l.source = e.source AND l.post_msg_id = e.post_msg_id WHERE e.ev <> 'open' AND l.active AND e.at > now() - interval '7 days' "
                               "GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 5").fetchall()
        except Exception:  # noqa: BLE001 — таблицы ещё нет (API не перезапускали)
            return {"available": False}
        try:
            rows = conn.execute("""WITH activity AS (
                SELECT source, post_msg_id, array_agg(DISTINCT tg_id) FILTER (WHERE tg_id IS NOT NULL) AS people,
                    count(*) FILTER (WHERE ev='call') AS calls, count(*) FILTER (WHERE ev='tg') AS tgs,
                    count(*) FILTER (WHERE ev='copy') AS copies, count(*) FILTER (WHERE ev='chat') AS chats
                FROM arenda.contact_events WHERE ev IN ('call','tg','copy','chat') AND at > now() - interval '7 days'
                GROUP BY 1,2
            ) SELECT l.no,l.kind,l.title,l.org_name,l.city,l.photos,k.keys,o.ids,
              (SELECT coalesce(nullif(u.first_name,''),'@'||nullif(u.username,'')) FROM arenda.users u WHERE u.tg_id=ANY(o.ids) ORDER BY u.tg_id LIMIT 1),
              e.people,e.calls,e.tgs,e.copies,e.chats,
              ARRAY(SELECT DISTINCT a.phone FROM arenda.phone_access a WHERE a.revoked_at IS NULL AND
                (a.phone=ANY(k.keys) OR (p.tg_id=a.tg_id AND a.phone='@'||arenda.nick_of(p.tg_username))) ORDER BY a.phone)
            FROM activity e JOIN arenda.listings l USING(source,post_msg_id)
            LEFT JOIN arenda.user_posts p ON l.source='bytaxi' AND p.id=l.post_msg_id
            CROSS JOIN LATERAL (SELECT arenda.okeys(l.phones,l.contact_tg) AS keys) k
            CROSS JOIN LATERAL (SELECT ARRAY(SELECT DISTINCT a.tg_id FROM arenda.phone_access a WHERE a.revoked_at IS NULL AND a.tg_id>0 AND a.phone=ANY(k.keys))::bigint[] ||
              CASE WHEN p.tg_id>0 AND p.status='published' THEN ARRAY[p.tg_id]::bigint[] ELSE ARRAY[]::bigint[] END AS ids) o
            WHERE l.active AND l.no IS NOT NULL AND l.merged_into_no IS NULL AND NOT coalesce(l.held,false) AND NOT coalesce(l.preview,false)
            AND NOT EXISTS (SELECT 1 FROM arenda.owner_items oi WHERE oi.decision='hide' AND oi.phone=ANY(k.keys)
                AND oi.car_key=arenda.car_key(l.kind,l.make_model,l.org_name,l.title,l.car_year))""").fetchall()
            groups = _contact_owner_groups(rows)
        except Exception:
            groups = None
        try:
            days = _contact_days(conn)
        except Exception:
            days = None
        try:
            periods = _contact_analytics(conn)
        except Exception:
            _log.exception('contact analytics unavailable')
            periods = None
    return {"available": True, "people": people, "d7": {r[0]: r[1] for r in ev}, "today": {r[0]: r[2] for r in ev},
            "top": [{"no": r[0], "title": r[1], "n": r[2]} for r in top], "owner_groups": groups, "days": days, "periods": periods}


def _contact_days(conn):
    # Same rolling seven days as the counters; split at Minsk midnight, including empty days.
    rows = conn.execute("""WITH bounds AS (
        SELECT now() AS finish, now()-interval '7 days' AS start
    ), dates AS (
        SELECT generate_series((start AT TIME ZONE 'Europe/Minsk')::date,
          (finish AT TIME ZONE 'Europe/Minsk')::date, interval '1 day')::date AS day FROM bounds
    ), activity AS (
        SELECT (e.at AT TIME ZONE 'Europe/Minsk')::date AS day,
          count(DISTINCT e.tg_id) AS people, count(*) AS presses
        FROM arenda.contact_events e CROSS JOIN bounds b
        WHERE e.ev IN ('call','tg','copy','chat') AND e.at > b.start AND e.at <= b.finish GROUP BY 1
    ) SELECT dates.day, coalesce(activity.people,0), coalesce(activity.presses,0)
      FROM dates LEFT JOIN activity USING(day) ORDER BY dates.day""").fetchall()
    return [dict(day=day.isoformat(), people=people, presses=presses) for day, people, presses in rows]


def helper_overview(days: int = 90, people: int = 100) -> dict:
    """01.11: «Помощник» — диалоги GPT-помощника в чате с ботом (arenda.helper_msgs) по людям + поправки (helper_rules)."""
    with _db() as conn:
        conn.execute(_HELPER_SQL)
        who = conn.execute("SELECT tg_id FROM arenda.helper_msgs WHERE created_at > now() - make_interval(days => %s) "
                           "GROUP BY tg_id ORDER BY max(created_at) DESC LIMIT %s", (days, people)).fetchall()
        ids = [r[0] for r in who]
        names = {r[0]: r[1:] for r in conn.execute("""SELECT i.uid, coalesce(nullif(p.name,''),nullif(u.first_name,''),l.name,''),
          coalesce(nullif(p.tg_username,''),nullif(u.username,''),l.tg_username,''),
          EXISTS(SELECT 1 FROM arenda.phone_access a WHERE a.tg_id=i.uid AND a.revoked_at IS NULL),coalesce(rr.last_read_id,0)
          FROM unnest(%s::bigint[]) i(uid) LEFT JOIN arenda.users u ON u.tg_id=i.uid
          LEFT JOIN LATERAL (SELECT name,tg_username FROM arenda.user_posts WHERE tg_id=i.uid ORDER BY id DESC LIMIT 1) p ON true
          LEFT JOIN LATERAL (SELECT name,tg_username FROM arenda.leads WHERE tg_id=i.uid ORDER BY id DESC LIMIT 1) l ON true
          LEFT JOIN arenda.helper_reads rr ON rr.tg_id=i.uid""", (ids,)).fetchall()}
        msgs = conn.execute("SELECT id,tg_id,role,text,to_admin,created_at,delivery,purpose,sent_at,origin FROM arenda.helper_msgs WHERE tg_id = ANY(%s) "
                            "AND created_at > now() - make_interval(days => %s) ORDER BY id", (ids, days)).fetchall()
        rules = conn.execute("SELECT id, text, created_at FROM arenda.helper_rules WHERE active ORDER BY id").fetchall()
    by = {i: [] for i in ids}
    for m in msgs:
        by[m[1]].append({"id": m[0], "role": m[2], "text": m[3], "to_admin": m[4], "at": _iso(m[5]), "delivery":m[6],"purpose":m[7], "sent_at":_iso(m[8]), "origin":m[9]})
    return {"dialogs": [{"tg_id": i, "name": names[i][0], "username": names[i][1], "verified":names[i][2],
                         "unread":sum(m['role']=='user' and m['id']>names[i][3] for m in by[i]),"msgs": by[i]} for i in ids],
            "rules": [{"id": r[0], "text": r[1], "at": _iso(r[2])} for r in rules]}


def helper_send(uid, text, request_id):
    with _db() as conn:
        if not conn.execute("SELECT 1 FROM arenda.helper_msgs WHERE tg_id=%s LIMIT 1", (uid,)).fetchone():
            raise ValueError('Диалог не найден')
        conn.execute("INSERT INTO arenda.helper_msgs(tg_id,role,text,delivery,purpose,event_key,origin) VALUES(%s,'admin',%s,'queued','manual',%s,'pult') ON CONFLICT(event_key) DO NOTHING", (uid,text,'manual:'+request_id))


def helper_read(uid, mid):
    with _db() as conn:
        conn.execute("INSERT INTO arenda.helper_reads(tg_id,last_read_id) SELECT tg_id,id FROM arenda.helper_msgs WHERE tg_id=%s AND id=%s AND role='user' ON CONFLICT(tg_id) DO UPDATE SET last_read_id=greatest(arenda.helper_reads.last_read_id,excluded.last_read_id)", (uid,mid))


def helper_rule(text: str = "", rule_id: int = 0) -> None:
    """Добавить поправку (text) или снять (rule_id)."""
    with _db() as conn:
        conn.execute(_HELPER_SQL)
        if rule_id:
            conn.execute("UPDATE arenda.helper_rules SET active = false WHERE id = %s", (rule_id,))
        elif text.strip():
            conn.execute("INSERT INTO arenda.helper_rules (text) VALUES (%s)", (text.strip()[:600],))


def _attendance(res, now) -> dict:
    a, u = res["att"][0], res["att_users"][0]
    by_day = {r["day"]: r for r in res["att_days"]}
    days = []
    for i in range(13, -1, -1):
        d = (now - timedelta(days=i)).date()
        r = by_day.get(d) or {}
        days.append({"day": d.isoformat(), "users": r.get("users", 0), "new": r.get("new", 0), "swipes": int(r.get("swipes") or 0)})
    return {
        "d1": a["d1"], "d7": a["d7"], "d30": a["d30"], "opens1": int(a["opens1"]), "swipes1": int(a["swipes1"]),
        "total": u["total"], "new7": u["new7"], "subs": u["subs"], "checked": u["checked"], "days": days,
        "people": [{"name": r["first_name"] or "", "username": r["username"] or "", "first_seen": _iso(r["first_seen"]),
                    "last_seen": _iso(r["last_seen"]), "subscribed": r["subscribed"], "swipes": int(r["swipes"]), "days": r["days"]}
                   for r in res["att_people"]],
    }


def hub_summary():
    """Плитка хаба (страница публичная — только числа): сколько в ленте, новых за сутки, заявок за 7 дней."""
    if not DATABASE_URL:
        return None
    try:
        import psycopg
        with psycopg.connect(DATABASE_URL, connect_timeout=5) as conn:
            active, d1 = conn.execute(
                "SELECT count(*), count(*) FILTER (WHERE first_seen > now() - interval '24 hours') "
                "FROM arenda.listings WHERE active").fetchone()
            leads7 = conn.execute("SELECT (SELECT count(*) FROM arenda.leads WHERE created_at > now() - interval '7 days') "
                                  "+ (SELECT count(*) FROM arenda.bank_leads WHERE created_at > now() - interval '7 days')").fetchone()[0]
    except Exception:  # noqa: BLE001 — плитка не должна ронять хаб
        return None
    return {"active": active, "new_24h": d1, "leads_7d": leads7}
