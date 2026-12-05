# изменено 2026-09-27 18:10
"""
Доступ к админке-хабу. Отдельный модуль без FastAPI — чтобы tests/run.py проверял его
системным python3 на iMac.

Два способа, любой из них достаточен:
  1. Mini App (кнопка меню @Spihki_bot) — подпись Telegram initData, проверенная BOT_TOKEN, и
     user.id == ADMIN_CHAT_ID. Ничего вводить не нужно. Порт verify_init_data из Будни
     (api/auth.py, там же пойман баг 2026-09-05 — не упрощать).
  2. Браузер — X-Admin-Token = SPIHKI_ADMIN_TOKEN из bot/secrets.sh (не в git).
Не задан токен/бот → соответствующий способ закрыт (fail-closed): публичный URL не должен
открыться из-за забытой переменной.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import urllib.parse

MAX_AUTH_AGE = 24 * 3600


def expected_token() -> str:
    return os.environ.get("SPIHKI_ADMIN_TOKEN", "").strip()


def token_ok(given: str | None, expected: str | None = None) -> bool:
    exp = expected_token() if expected is None else expected
    if not exp or not given:
        return False
    return hmac.compare_digest(given.strip().encode("utf-8", "ignore"), exp.encode())


def verify_init_data(init_data: str | None, bot_token: str | None = None, now: float | None = None):
    """tg.initData → dict user ({id, username, ...}) или None, если подпись/срок не сходятся."""
    bot_token = os.environ.get("BOT_TOKEN", "") if bot_token is None else bot_token
    if not init_data or not bot_token:
        return None
    try:
        pairs, received_hash = [], None
        for part in init_data.split("&"):
            if "=" not in part:
                continue
            key, value = part.split("=", 1)
            key, value = urllib.parse.unquote(key), urllib.parse.unquote(value)
            if key == "hash":
                received_hash = value
            else:
                pairs.append(f"{key}={value}")
        if not received_hash:
            return None
        pairs.sort()
        secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
        computed = hmac.new(secret, "\n".join(pairs).encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(computed, received_hash):
            return None
        data = dict(p.split("=", 1) for p in pairs)
        auth_date = int(data.get("auth_date", "0") or "0")
        if not auth_date or ((now or time.time()) - auth_date) > MAX_AUTH_AGE:
            return None
        return json.loads(data["user"]) if data.get("user") else None
    except Exception:
        return None


def is_admin(token: str | None = None, init_data: str | None = None,
             admin_id: str | None = None, bot_token: str | None = None) -> bool:
    """Токен из браузера ИЛИ подписанный Telegram'ом вход владельца из Mini App."""
    if token_ok(token):
        return True
    admin_id = os.environ.get("ADMIN_CHAT_ID", "") if admin_id is None else admin_id
    user = verify_init_data(init_data, bot_token)
    return bool(user and admin_id and str(user.get("id")) == str(admin_id).strip())
