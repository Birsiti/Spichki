# изменено 2026-09-30 21:40
"""
Здоровье сервисов и «пульс» проектов — общий модуль для админки (GET /api/health) и бота
(сторож, утренний план, «как дела»). Без FastAPI/Telegram: тестируется в tests/run.py.

Что здесь:
  • HEALTH_CHECKS + collect() — свежесть heartbeat'ов всех систем (раньше жило в admin/app.py);
  • evaluate() — чистая логика сторожа: когда слать «замолчало», когда «снова на связи»
    (два подряд плохих замера, повтор не чаще раза в 12 ч, без алерта на «нет данных»);
  • format_pulse() — короткая сводка «как дела» по проектам одним сообщением;
  • notify_sync() — отправка в Telegram из процесса админки (у неё нет asyncio-бота).

Будни_BY в сторожа Spihki НЕ входят — у него свой watchdog в API (api/main.py, алерты тому же
владельцу); здесь Будни только показываются (плашки, пульс), чтобы не слать два письма про одно.
"""

from __future__ import annotations

import os
import time
from typing import Dict, List, Optional, Set, Tuple

from db import db
from admin import budni_db, drones_db, taxi_db

# Ожидаемый максимальный разрыв между heartbeat'ами — свой на каждого воркера,
# у них очень разная природа (постоянный процесс vs раз в сутки). Если реальный
# возраст больше — статус "stale", даже если worker в принципе жив, просто
# сигнал не пришёл вовремя.
HEALTH_CHECKS = [
    # (project, worker, label, max_age_seconds, source, short)
    ("Секретарь", "secretary_poll", "Бот Spihki (long-polling)", 3 * 60, "spihki", "бот"),
    # блоки «Сейчас» из обс: проверка раз в час (heartbeat каждый удачный проход), всем — раз в сутки
    ("Секретарь", "secretary_project_status", "Блоки проектов из Obsidian (проверка раз в час)", 6 * 3600, "spihki", "обс"),
    # такси — каждый час 07–23, ночной перерыв 8 ч; 9 ч — чтобы утром не краснело зря
    ("Такси", "digest", "Прогон дайджеста (каждый час 07–23)", 9 * 3600, "taxi", "дайджест"),
    ("Дроны", "dronenews", "Прогон ДронНовостей (каждые 5 мин)", 20 * 60, "drones", "дроны"),
    ("Будни_BY", "parser", "Парсер каналов", 5 * 60, "budni", "парсер"),
    ("Будни_BY", "publisher", "Публикатор вакансий", 20 * 60, "budni", "публикатор"),
    ("Будни_BY", "backup", "Бэкап базы (раз в сутки)", 30 * 3600, "budni", "бэкап"),
]
# последнее поле — короткое имя для плашки: у Будни три воркера, без него плашки неотличимы

# Что делать, если воркер замолчал — короткая подсказка в тексте алерта.
_HINTS = {
    ("Такси", "digest"): "Проверь by.taxidigest.run и лог ~/taxichat-digest.",
    ("Дроны", "dronenews"): "Проверь запуск ДронНовостей (launchd) и его лог.",
    ("Секретарь", "secretary_poll"): "Бот не отвечает: launchctl kickstart -k gui/$(id -u)/by.spihki.run, "
                                     "лог ~/spihki/deploy/spihki.log.",
    ("Секретарь", "secretary_project_status"): "Карточки хаба устарели: смотри лог бота "
                                               "(deploy/spihki.log), вероятно Google/OpenAI.",
}


def collect() -> List[dict]:
    """Состояние всех проверок: ok / stale / unknown (нет строки heartbeat'а — данных нет,
    это НЕ ok и не тревога: воркер мог ещё ни разу не отчитаться, или база недоступна)."""
    by_source: Dict[str, dict] = {"spihki": {}, "taxi": {}, "budni": {}, "drones": {}}

    def load(source: str, available, reader) -> None:
        # Чужая база может быть занята/без таблицы — тогда «нет данных» по ней, а не 500 на весь /api/health
        # (и не молчаливый сторож: он получит unknown и промолчит, а не упадёт).
        try:
            if available():
                for row in reader():
                    by_source[source][row["worker"]] = row
        except Exception as e:  # noqa: BLE001
            print(f"[!] health: источник {source}: {e}")

    load("spihki", lambda: True, db.all_heartbeats)
    load("taxi", taxi_db.available, taxi_db.list_heartbeats)
    load("budni", budni_db.available, budni_db.list_heartbeats)
    load("drones", drones_db.available, drones_db.list_heartbeats)

    out = []
    for project, worker, label, max_age, source, short in HEALTH_CHECKS:
        row = by_source[source].get(worker)
        if row is None:
            status, age_seconds, beat_at = "unknown", None, None
        else:
            age_seconds, beat_at = row["age_seconds"], row["beat_at"]
            status = "ok" if age_seconds <= max_age else "stale"
        out.append({
            "project": project, "worker": worker, "label": label, "short": short, "status": status,
            "age_seconds": age_seconds, "beat_at": beat_at, "max_age_seconds": max_age,
        })
    if os.environ.get("GOOGLE_REFRESH_TOKEN"):
        # не heartbeat, а состояние доступа к Obsidian: токен Google умер (см. bot/secretary.py) или жив
        broken = google_broken()
        out.append({
            "project": "Секретарь", "worker": "google", "label": "Доступ к Google Drive (Obsidian)",
            "short": "Google", "status": "stale" if broken else "ok", "age_seconds": None, "beat_at": None,
            "max_age_seconds": None, "note": "токен отозван — нужен новый" if broken else "доступ есть",
        })
    return out


# ──────────────────────────  сторож  ──────────────────────────

def fmt_age(seconds: Optional[int]) -> str:
    """«7 мин» / «5 ч» / «2 дн» — для текстов алертов."""
    if seconds is None:
        return "нет данных"
    if seconds < 3600:
        return f"{max(1, seconds // 60)} мин"
    if seconds < 86400:
        return f"{seconds // 3600} ч"
    return f"{seconds // 86400} дн"


def _name(item: dict) -> str:
    return f"{item['project']} · {item['short']}"


def alert_text(item: dict, repeat: bool = False) -> str:
    hint = _HINTS.get((item["project"], item["worker"]), "")
    head = "⚠️ Всё ещё: " if repeat else "⚠️ "
    return f"{head}{_name(item)} — нет сигнала {fmt_age(item['age_seconds'])}. {hint}".strip()


def recovered_text(item: dict) -> str:
    return f"✅ {_name(item)} — снова на связи."


def evaluate(items: List[dict], watched: Set[Tuple[str, str]], state: dict, now_ts: float,
             confirm: int = 2, realert_sec: int = 12 * 3600) -> List[str]:
    """Чистая логика сторожа. items — collect(); watched — {(project, worker)}, за которыми
    следим; state — словарь «ключ → {bad, alerted}», МУТИРУЕТСЯ (вызывающий хранит его между
    вызовами). Возвращает тексты, которые надо отправить.

    Правила: тревога — только после `confirm` плохих замеров подряд (один запоздавший
    heartbeat не повод будить); повтор — не чаще раза в `realert_sec`; «снова на связи» —
    один раз, если про сбой уже писали; «нет данных» состояние не трогает (не ok и не сбой)."""
    msgs: List[str] = []
    for it in items:
        if (it["project"], it["worker"]) not in watched:
            continue
        key = f"{it['project']}/{it['worker']}"
        st = state.setdefault(key, {"bad": 0, "alerted": 0})
        if it["status"] == "stale":
            st["bad"] += 1
            if st["bad"] >= confirm and (not st["alerted"] or now_ts - st["alerted"] >= realert_sec):
                msgs.append(alert_text(it, repeat=bool(st["alerted"])))
                st["alerted"] = now_ts
        elif it["status"] == "ok":
            if st["alerted"]:
                msgs.append(recovered_text(it))
            st["bad"], st["alerted"] = 0, 0
    return msgs


def notify_sync(text: str) -> bool:
    """Сообщение владельцу из процесса админки (обычный синхронный HTTP). True — доставлено."""
    token, chat = os.environ.get("BOT_TOKEN", ""), os.environ.get("ADMIN_CHAT_ID", "")
    if not (token and chat):
        return False
    try:
        import httpx
        r = httpx.post(f"https://api.telegram.org/bot{token}/sendMessage",
                       json={"chat_id": chat, "text": text}, timeout=20)
        return bool(r.json().get("ok"))
    except Exception:
        return False


# ──────────────────────────  пульс проектов  ──────────────────────────

def _signed(n: Optional[int]) -> str:
    if n is None:
        return ""
    return f"+{n}" if n > 0 else (f"−{abs(n)}" if n < 0 else "±0")


def _budni_line(b: dict) -> str:
    parts = [f"{b['new_24h']} новых вакансий за сутки, в канал ушло {b['published_24h']}"]
    if b.get("queue"):
        parts[0] += f" (в очереди {b['queue']})"
    parts.append(f"мини-апп: {b['active_users_24h']} активных"
                 + (f", {b['new_users_24h']} новых" if b.get("new_users_24h") else "")
                 + f", всего {b['users_total']}")
    if b.get("channel_members") is not None:
        d = _signed(b.get("channel_delta"))
        parts.append(f"канал {b['channel_members']}" + (f" ({d})" if d else ""))
    return "💼 Будни: " + " · ".join(parts)


def format_pulse(items: List[dict], budni: Optional[dict], taxi: Optional[dict],
                 drones: Optional[dict], google_broken: bool = False, title: str = "📊 Как дела") -> str:
    """Короткая сводка одним сообщением. Любой из источников может быть None (нет доступа) —
    строка просто пропускается, сводка не падает. «Нет данных» в проблемы не попадает."""
    lines = [title]
    bad = [f"{_name(i)} ({fmt_age(i['age_seconds'])})" for i in items
           if i["status"] == "stale" and i["worker"] != "google"]  # Google — ниже, по своему флагу
    if google_broken:
        bad.append("Google/Obsidian (токен отозван)")
    lines.append("⚠️ Не работает: " + ", ".join(bad) if bad else "✅ Все сервисы на связи")
    if budni:
        lines.append(_budni_line(budni))
    if taxi:
        lines.append(f"🚕 Такси: сегодня {taxi['messages_today']} сообщений, {taxi['posts_today']} в канале"
                     + (f", в очереди {taxi['pending']}" if taxi.get("pending") else "")
                     + (f", напряжённость {taxi['tension']}/10" if taxi.get("tension") is not None else "")
                     + ("" if taxi.get("hourly_posts", True) else " · посты выключены"))
    if drones:
        lines.append(f"🚁 Дроны: сегодня {drones['published_today']} из {drones['per_day']}, "
                     f"в очереди {drones['in_queue']}" + ("" if drones.get("active", True) else " · на паузе"))
    return "\n".join(lines)


def google_broken() -> bool:
    """Помнит ли Spihki, что текущий GOOGLE_REFRESH_TOKEN мёртв (настройка google_bad_token —
    отпечаток токена; новый токен даёт другой отпечаток, и флаг гаснет сам)."""
    from obsidian.drive_client import token_fingerprint
    token = os.environ.get("GOOGLE_REFRESH_TOKEN", "")
    return bool(token) and db.get_setting("google_bad_token") == token_fingerprint(token)


def build_pulse_text(title: str = "📊 Как дела") -> str:
    """Собирает сводку из живых источников (блокирующие чтения sqlite/Postgres — из бота
    вызывать через run_sync)."""
    def safe(fn):
        try:
            return fn()
        except Exception:
            return None
    return format_pulse(
        collect(), safe(budni_db.pulse) if budni_db.available() else None,
        safe(taxi_db.hub_summary), safe(drones_db.hub_summary), google_broken(), title)
