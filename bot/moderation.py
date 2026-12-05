# изменено 2026-10-01 18:40
"""
Модерация комментариев канала «Такси РБ» (@BY_Taxi) — чистые функции без сети, чтобы
tests/run.py проверял их без Telegram/OpenAI. Сеть и действия — в secretary.py
(moderate_comment).

Что считаем спамом (2026-10-01, владелец: «чтобы помощник следил за комментариями»):
  - ссылки (http/www/t.me, в том числе спрятанные под текст), упоминания чужих @username,
    пересылки из других каналов/чатов — удаляем сразу, без модели;
  - остальное — короткая проверка моделью: реклама, «заработок», крипта, казино, 18+,
    наркотики, мошенничество, «пиши в лс».
Мат, споры и грубость между водителями — НЕ спам, не трогаем: это живое обсуждение.
Действие: удалить + сообщить владельцу с кнопкой «Забанить»; второй удалённый комментарий
того же человека — бан автоматически.
"""

from __future__ import annotations

import json
import re

STRIKES_TO_BAN = 2  # со скольки удалённых комментариев бан без спроса

_LINK_RE = re.compile(r"(https?://|www\.|\bt\.me/|\btelegram\.me/|\bwa\.me/)", re.I)
_MENTION_RE = re.compile(r"(?<![\w@])@([A-Za-z][A-Za-z0-9_]{3,31})")

SPAM_PROMPT = """Ты модератор комментариев в Telegram-канале новостей для таксистов Беларуси.
Определи, спам ли комментарий. СПАМ: реклама товаров/услуг/каналов, предложения заработка или
работы «пиши в лс», крипта, ставки и казино, 18+, наркотики, мошенничество, массовые рассылки.
НЕ СПАМ: обычное мнение, вопрос, спор, жалоба, мат и грубость, обсуждение агрегаторов, цен,
ГАИ, правил, даже если резко. Сомневаешься — не спам.
Верни ТОЛЬКО JSON: {"spam": true|false, "reason": "коротко по-русски, 2-5 слов"}"""


def message_text(msg: dict) -> str:
    return str(msg.get("text") or msg.get("caption") or "")


def should_skip(msg: dict, admin_id: str) -> bool:
    """Не модерируем: автопересылку постов канала в группу, сообщения от имени канала/группы
    (анонимный админ), сообщения владельца и служебные события (вступил/вышел)."""
    if msg.get("is_automatic_forward") or msg.get("sender_chat"):
        return True
    frm = msg.get("from") or {}
    if not frm or str(frm.get("id")) == str(admin_id):
        return True
    return not (message_text(msg) or msg.get("forward_origin") or msg.get("forward_from_chat"))


def hard_spam_reason(msg: dict) -> str | None:
    """Явный спам без модели — или None."""
    if msg.get("forward_origin") or msg.get("forward_from_chat") or msg.get("forward_from"):
        return "пересылка из другого чата"
    for e in (msg.get("entities") or []) + (msg.get("caption_entities") or []):
        if e.get("type") in ("url", "text_link"):
            return "ссылка"
    text = message_text(msg)
    if _LINK_RE.search(text):
        return "ссылка"
    if _MENTION_RE.search(text):
        return "упоминание чужого аккаунта"
    return None


def parse_spam_verdict(raw: str | None) -> tuple[bool, str]:
    """Ответ модели → (спам?, причина). Непонятный ответ — не спам: лучше пропустить, чем
    удалить нормальный комментарий."""
    try:
        d = json.loads(raw or "")
    except (TypeError, ValueError):
        return False, ""
    if not isinstance(d, dict) or d.get("spam") is not True:
        return False, ""
    return True, str(d.get("reason") or "спам").strip()[:60]


def who(frm: dict) -> str:
    name = " ".join(x for x in (frm.get("first_name"), frm.get("last_name")) if x) or "без имени"
    return f"{name} (@{frm['username']})" if frm.get("username") else name


def report_text(frm: dict, text: str, reason: str, banned: bool) -> str:
    quote = text.replace("\n", " ").strip()
    quote = quote if len(quote) <= 300 else quote[:300].rstrip() + "…"
    head = "🛡 Такси РБ — комментарии: " + ("удалил и забанил" if banned else "удалил комментарий")
    return f"{head}\nОт: {who(frm)}\nПричина: {reason}\n\n«{quote or '—'}»"
