# изменено 2026-11-26 19:32
"""Кампании привлечения из общего PostgreSQL BY Taxi."""
from decimal import Decimal, ROUND_HALF_UP
from secrets import token_hex

from .arenda_db import _db

PERIODS = {"day": 1, "week": 7, "month": 30, "all": None}
BOT_LINK = "https://t.me/BY_Taxi_Bot"

_PERIOD = """
WITH today AS (SELECT (now() AT TIME ZONE 'Europe/Minsk')::date AS day),
bounds AS (
    SELECT coalesce(day - (%s::int - 1), '-infinity'::date) AS first_day, day+1 AS end_day FROM today
),
period AS (
    SELECT first_day, end_day, first_day::timestamp AT TIME ZONE 'Europe/Minsk' AS first_at,
           end_day::timestamp AT TIME ZONE 'Europe/Minsk' AS end_at FROM bounds
)
"""

_STATS = _PERIOD + """,
cohort AS (
    SELECT u.tg_id, u.first_campaign_id AS id, u.first_seen,
           (u.first_seen AT TIME ZONE 'Europe/Minsk')::date AS first_day
    FROM arenda.users u WHERE u.first_campaign_id IS NOT NULL
),
acquired AS (
    SELECT id, count(*) AS total_new,
           count(*) FILTER (WHERE first_seen>=p.first_at AND first_seen<p.end_at) AS new_users
    FROM cohort CROSS JOIN period p GROUP BY id
),
traffic AS (
    SELECT e.campaign_id AS id, count(*) AS tagged_visits,
           count(DISTINCT e.tg_id) FILTER (WHERE NOT coalesce(
               c.id=e.campaign_id AND c.first_seen>=p.first_at AND c.first_seen<p.end_at, false
           )) AS existing_users
    FROM arenda.acquisition_entries e
    CROSS JOIN period p
    LEFT JOIN cohort c ON c.tg_id=e.tg_id
    WHERE e.campaign_id IS NOT NULL AND e.at>=p.first_at AND e.at<p.end_at
    GROUP BY e.campaign_id
),
activity AS (
    SELECT c.id, count(DISTINCT c.tg_id) AS active_users,
           count(DISTINCT c.tg_id) FILTER (WHERE v.day>c.first_day) AS returned_users,
           sum(v.opens) AS app_opens, sum(v.swipes) AS swipes
    FROM cohort c JOIN arenda.visits v ON v.tg_id=c.tg_id
    CROSS JOIN period p WHERE v.day>=p.first_day AND v.day<p.end_day AND (v.opens>0 OR v.swipes>0)
    GROUP BY c.id
),
campaign_stats AS (
SELECT c.id, c.code, c.title, c.source, c.budget, c.created_at,
       coalesce(a.new_users,0) AS new_users, coalesce(a.total_new,0) AS total_new,
       coalesce(t.existing_users,0) AS existing_users, coalesce(t.tagged_visits,0) AS tagged_visits,
       coalesce(v.active_users,0) AS active_users, coalesce(v.returned_users,0) AS returned_users,
       coalesce(v.app_opens,0) AS app_opens, coalesce(v.swipes,0) AS swipes,
       c.channel_invite IS NOT NULL AS channel_ready,
       (SELECT count(*) FROM arenda.channel_events e CROSS JOIN period p WHERE e.campaign_id=c.id
        AND e.kind='click' AND e.at>=p.first_at AND e.at<p.end_at) AS channel_clicks,
       (SELECT count(*) FROM arenda.channel_events e CROSS JOIN period p WHERE e.campaign_id=c.id
        AND e.kind='join' AND e.at>=p.first_at AND e.at<p.end_at) AS channel_joins,
       round(c.budget/nullif(a.total_new,0),2) AS cpa
FROM arenda.acquisition_campaigns c LEFT JOIN acquired a USING(id)
LEFT JOIN traffic t USING(id) LEFT JOIN activity v USING(id)
), sources AS (
    SELECT lower(coalesce(u.first_source,'legacy')) AS key,
           min(coalesce(u.first_source,'legacy')) AS title,
           count(*) AS users, count(*) FILTER (WHERE c.budget>0) AS paid_users
    FROM arenda.users u CROSS JOIN period p
    LEFT JOIN arenda.acquisition_campaigns c ON c.id=u.first_campaign_id
    WHERE u.first_seen>=p.first_at AND u.first_seen<p.end_at
    GROUP BY 1
)
SELECT (SELECT coalesce(jsonb_agg(c ORDER BY c.id DESC), '[]') FROM campaign_stats c) AS campaigns,
       (SELECT coalesce(jsonb_agg(s ORDER BY s.users DESC, s.key), '[]') FROM sources s) AS sources
"""

_SOURCE_NAMES = {
    "legacy": "Неизвестный источник",
    "direct": "Прямые заходы",
    "website": "Сайт BY Taxi",
    "referral": "Рекомендации",
    "owner_invite": "Приглашения владельцам",
}

def create_campaign(title, source, budget, request_id):
    with _db() as conn:
        # Повтор формы после сетевого сбоя возвращает созданную ранее ссылку.
        row = conn.execute(
            "INSERT INTO arenda.acquisition_campaigns AS c (code,title,source,budget,request_id) "
            "VALUES (%s,%s,%s,%s,%s) ON CONFLICT(request_id) DO UPDATE SET request_id=c.request_id "
            "RETURNING id,code",
            ("m_" + token_hex(10), title, source, budget, request_id),
        ).fetchone()
    return {"id": row[0], **links(row[1])}


def update_budget(campaign_id, budget):
    with _db() as conn:
        return conn.execute(
            "UPDATE arenda.acquisition_campaigns SET budget=%s WHERE id=%s RETURNING id",
            (budget, campaign_id),
        ).fetchone() is not None


def links(code):
    return {"channel_link": f"https://by-taxi.by/go/channel/{code}", "bot_link": f"{BOT_LINK}?start={code}", "app_link": f"{BOT_LINK}?startapp={code}"}


def dashboard(period):
    from psycopg.rows import dict_row

    params = (PERIODS[period],)
    with _db() as conn, conn.cursor(row_factory=dict_row) as cursor:
        result = cursor.execute(_STATS, params).fetchone()
    rows, sources = result["campaigns"], result["sources"]
    paid_campaigns = [row for row in rows if row["budget"] > 0]
    budget = sum((Decimal(str(row["budget"])) for row in paid_campaigns), Decimal(0))
    paid_total = sum(row["total_new"] for row in paid_campaigns)
    summary = {
        "new_users": sum(row["users"] for row in sources),
        "paid_users": sum(row["paid_users"] for row in sources),
        "budget": budget,
        "cpa": (budget / paid_total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if paid_total else None,
        "sources": [{"key": row["key"], "title": _SOURCE_NAMES.get(row["key"], row["title"]), "users": row["users"]}
                    for row in sources],
    }
    for row in rows:
        row.update(links(row.pop("code")))
    return {"period": period, "summary": summary, "campaigns": rows}
