# изменено 2026-10-20 03:50
"""Ответ на приглашение BY Taxi из Спичек (20.10, владелец: «2 варианта ответа и кнопка отправить»).

Карточку «💬 Ответ на приглашение … #r<id>» с кнопками orp:<id>:<1|2|0> присылает ~/arenda-bot/outreach.py.
Здесь только записываем выбор в arenda.outreach_replies (база Будни, BUDNI_DATABASE_URL): status approved + chosen.
Отправляет сам номер (outreach.py, заход в течение минуты), потом 30 минут проверяет ответ каждые 3–5 минут.
"""
from __future__ import annotations

import os
import re

import psycopg

TAG = re.compile(r"#r(\d+)\b")


def _db():
    return psycopg.connect(os.environ["BUDNI_DATABASE_URL"], autocommit=True)


def choose(rid: int, n: int) -> tuple[str, str | None]:
    """Кнопка: n=1|2 — вариант, 0 — не отвечать. → (всплывашка, строка-итог под карточкой или None)."""
    with _db() as c:
        r = c.execute("SELECT status, v1, v2 FROM arenda.outreach_replies WHERE id = %s", (rid,)).fetchone()
        if not r:
            return "Этого ответа уже нет", None
        if r[0] != "proposed":
            return "Уже обработано", None
        if n == 0:
            c.execute("UPDATE arenda.outreach_replies SET status = 'skipped', approved_at = now() WHERE id = %s AND status = 'proposed'", (rid,))
            return "Не отвечаю", "🙊 Без ответа"
        text = r[n] if n in (1, 2) else None
        if not text:
            return "Нет такого варианта", None
        c.execute("UPDATE arenda.outreach_replies SET status = 'approved', chosen = %s, approved_at = now() WHERE id = %s AND status = 'proposed'",
                  (text, rid))
    return "Отправлю за минуту-две", f"⏳ Отправляю: «{text}»"


def custom(replied_text: str, text: str) -> str | None:
    """владелец ответил своим текстом на карточку (в ней #r<id>). None — это не карточка ответа, пусть разбирает секретарь."""
    m = TAG.search(replied_text or "")
    if not m or not (text or "").strip():
        return None
    rid = int(m.group(1))
    with _db() as c:
        r = c.execute("SELECT status FROM arenda.outreach_replies WHERE id = %s", (rid,)).fetchone()
        if not r:
            return "Этого ответа уже нет."
        if r[0] != "proposed":
            return "На это сообщение уже ответили (или выбрал «Не отвечать»)."
        c.execute("UPDATE arenda.outreach_replies SET status = 'approved', chosen = %s, approved_at = now() WHERE id = %s AND status = 'proposed'",
                  (text.strip()[:1000], rid))
    return f"⏳ Отправлю твой текст за минуту-две: «{text.strip()[:200]}»"


def kraft_choose(mid: int, n: int) -> tuple[str, str | None]:
    """Кнопки krd:<id>:1|0 под ответом Диспетчера Крафтеру (20.10): 1 — отправить черновик (state approved, дальше уходит сам), 0 — отменить."""
    with _db() as c:
        r = c.execute("SELECT state, text FROM arenda.kraft_msgs WHERE id = %s AND dir = 'out'", (mid,)).fetchone()
        if not r:
            return "Этого ответа уже нет", None
        if r[0] != "draft":
            return "Уже обработано", None
        if n == 1:
            c.execute("UPDATE arenda.kraft_msgs SET state = 'approved' WHERE id = %s AND state = 'draft'", (mid,))
            return "Отправлю за минуту-две", f"⏳ Отправляю: «{r[1]}»"
        c.execute("UPDATE arenda.kraft_msgs SET state = 'cancelled' WHERE id = %s AND state = 'draft'", (mid,))
        return "Не отвечаю", "🙊 Без ответа"
