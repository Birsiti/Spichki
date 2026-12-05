# изменено 2026-11-25 21:52
"""Группы партнёрских карточек в пульте BY Taxi."""
from __future__ import annotations

from . import arenda_db as listings

_SCHEMA = """
CREATE TABLE IF NOT EXISTS arenda.ad_campaigns (
    id bigserial PRIMARY KEY,
    title text NOT NULL,
    listing_nos bigint[] NOT NULL CHECK (cardinality(listing_nos) BETWEEN 1 AND 50)
)
"""


def ensure_schema(seed_rebus=False) -> None:
    with listings._db() as conn, conn.transaction():
        conn.execute(_SCHEMA)
        if seed_rebus:
            title, nos = "РебусГруппАвто", [18456, 18463, 18464, 18465, 18466]
            conn.execute("LOCK TABLE arenda.ad_campaigns IN SHARE ROW EXCLUSIVE MODE")
            if conn.execute("SELECT 1 FROM arenda.ad_campaigns WHERE listing_nos && %s::bigint[]", (nos,)).fetchone():
                return
            if conn.execute("SELECT count(*) FROM arenda.listings WHERE no=ANY(%s)", (nos,)).fetchone()[0] == len(nos):
                conn.execute("INSERT INTO arenda.ad_campaigns (title, listing_nos) VALUES (%s,%s)", (title, nos))


def save(title, numbers, campaign_id=None) -> int:
    title = title.strip()
    nos = sorted(set(numbers))
    if not title or not 1 <= len(nos) <= 50:
        raise listings.ModerationError("Укажите название и от 1 до 50 номеров")
    with listings._db() as conn, conn.transaction():
        conn.execute("LOCK TABLE arenda.ad_campaigns IN SHARE ROW EXCLUSIVE MODE")
        if conn.execute(
            "SELECT title FROM arenda.ad_campaigns WHERE id<>%s AND listing_nos && %s::bigint[]",
            (campaign_id or 0, nos),
        ).fetchone():
            raise listings.ModerationError("Одна из карточек уже входит в другую кампанию")
        found = conn.execute("SELECT count(*) FROM arenda.listings WHERE no=ANY(%s) AND kind=ANY(%s)",
                             (nos, list(listings._AD_KINDS))).fetchone()[0]
        if found != len(nos):
            raise listings.ModerationError("Проверьте номера: не все карточки существуют или подходят для рекламы")
        if campaign_id is None:
            row = conn.execute("INSERT INTO arenda.ad_campaigns (title,listing_nos) VALUES (%s,%s) RETURNING id",
                               (title, nos)).fetchone()
        else:
            row = conn.execute("UPDATE arenda.ad_campaigns SET title=%s,listing_nos=%s WHERE id=%s RETURNING id",
                               (title, nos, campaign_id)).fetchone()
        if not row:
            raise listings.ModerationError("Кампания не найдена")
    return row[0]


def dashboard(section: str) -> list:
    with listings._db() as conn:
        rows = conn.execute(
            "SELECT c.id, c.title, n.no, l.title, l.boost_until, (" + listings._MANAGE_VISIBLE + "), "
            "(" + listings._AD_ENDING + "), coalesce(e.views,0), coalesce(e.clicks,0) "
            "FROM arenda.ad_campaigns c CROSS JOIN LATERAL unnest(c.listing_nos) AS n(no) "
            "LEFT JOIN arenda.listings l ON l.no=n.no LEFT JOIN LATERAL "
            "(SELECT count(*) FILTER (WHERE ev='view') AS views, count(*) FILTER (WHERE ev='click') AS clicks "
            "FROM arenda.promo_events WHERE promo=('boost:' || n.no::text) AND at>=now()-interval '7 days') e ON true "
            "ORDER BY c.id DESC,n.no"
        ).fetchall()
    groups = {}
    for cid, title, no, card_title, until, visible, ending, views, clicks in rows:
        group = groups.setdefault(cid, {"id": cid, "title": title, "cards": [], "views": 0, "clicks": 0})
        group["cards"].append({"no":no,"title":card_title,"available":bool(visible),
                               "ending":bool(ending),**listings._ad_status(until, bool(visible))})
        group["views"] += views
        group["clicks"] += clicks
    return [g for g in groups.values() if section == "ads" or any(
        card["ending" if section == "ending_ads" else "ad_live"] for card in g["cards"]
    )]


def extend(campaign_id, last_day, expected_numbers) -> int:
    until = listings.ad_deadline(last_day)
    with listings._db() as conn, conn.transaction():
        campaign = conn.execute("SELECT listing_nos FROM arenda.ad_campaigns WHERE id=%s FOR UPDATE",
                                (campaign_id,)).fetchone()
        if not campaign:
            raise listings.ModerationError("Кампания не найдена")
        if campaign[0] != sorted(expected_numbers):
            raise listings.ModerationError("Состав кампании изменился. Откройте кампанию заново")
        rows = conn.execute(
            "SELECT no, boost_until, (" + listings._MANAGE_VISIBLE + ") AND kind=ANY(%s) "
            "FROM arenda.listings WHERE no=ANY(%s) ORDER BY no FOR UPDATE",
            (list(listings._AD_KINDS), campaign[0]),
        ).fetchall()
        if len(rows) != len(campaign[0]) or any(not row[2] for row in rows):
            raise listings.ModerationError("Часть карточек недоступна. Проверьте состав кампании")
        if any(row[1] is not None and row[1] > until for row in rows):
            raise listings.ModerationError("Новый срок короче действующего срока одной из карточек")
        conn.execute("UPDATE arenda.listings SET boost_until=%s WHERE no=ANY(%s)", (until, campaign[0]))
    listings._log.info("BY Taxi: кампания %s, прежние сроки %s, новый срок %s", campaign_id,
                       [(row[0], row[1]) for row in rows], until)
    return len(rows)
