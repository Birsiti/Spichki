# изменено 2026-11-16 21:03
"""Пульт «SIM» (16.11, владелец): все номера Telegram, что каждый делает, жив ли, заблокирован ли,
дата подключения и пополнения. Без пополнения 6 месяцев оператор отключает — пополнять раз в 5 месяцев.

В Telegram не заходит. Статус — по тому, что уже видят программы номера:
- когда сессия последний раз работала (время изменения файла .session);
- новые строки в их логах с ошибками Telegram (бан, заморозка, выход из аккаунта, спам-ограничение).
  Логи читаются с места прошлого чтения, у каждой ошибки — время, когда пульт её увидел.
Даты (подключение, пополнение) владелец вводит в пульте, хранятся в spihki.db (settings sims_dates).
Напоминание о пополнении — в Спички за 7 дней до срока и в день срока (remind_tick из app.py).
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import date, datetime, timedelta, timezone

from db import db

H = os.path.expanduser("~")
MINSK = timezone(timedelta(hours=3))
TOPUP_MONTHS = 5          # пополнять раз в 5 месяцев (отключают через 6)
WARN_DAYS = 14            # жёлтый — за 2 недели до срока
REMIND_DAYS = 7           # напоминание в Спички — за неделю

# (что делает, сессия, лог этой задачи или None — общий лог нескольких номеров не разбираем, норма «не старше», ч)
SIMS = [
    {"key": "l1", "phone": os.getenv("SPIHKI_SIM_L1_PHONE", ""), "name": "Лайф 1", "tasks": [
        ("Будни: читает каналы вакансий", "budni/parser/budni_worker.session", "budni/parser/parser.log", 24),
        ("Канал такси: читает чаты каждый час", "taxichat-digest/parser/taxidigest_worker.session", None, 26),
        ("Приложение: собирает объявления ночью", "arenda-bot/arenda_reader.session", "arenda-bot/deploy/by.arenda.collect.log", 30),
        ("Приглашения владельцам машин", "arenda-bot/outreach_l1.session", "arenda-bot/deploy/by.arenda.outreach.l1.log", 26),
    ]},
    {"key": "atv", "phone": os.getenv("SPIHKI_SIM_ATV_PHONE", ""), "name": "ATV", "tasks": [
        ("Приглашения владельцам, ответы Крафтера", "arenda-bot/outreach.session", "arenda-bot/deploy/by.arenda.outreach.log", 26),
        ("Будни: второй сборщик вакансий", "budni/parser/budni_worker2.session", "budni/parser/parser2.log", 26),
    ]},
    {"key": "l2", "phone": os.getenv("SPIHKI_SIM_L2_PHONE", ""), "name": "Лайф 2", "tasks": [
        ("Прогрев и объявления в группы", "arenda-bot/warm.session", "arenda-bot/deploy/by.arenda.warm.log", 26),
        ("Будни: третий сборщик вакансий", "budni/parser/budni_worker3.session", "budni/parser/parser3.log", 26),
    ]},
    {"key": "tgs", "phone": os.getenv("SPIHKI_SIM_TGS_PHONE", ""), "name": "TG-Studio", "tasks": [
        ("Канал такси: чаты, закрытые для Лайф 1", os.getenv("SPIHKI_STUDIO_READER_SESSION", "taxichat-digest/parser/reader_studio.session"), None, 26),
    ]},
    {"key": "l3", "phone": os.getenv("SPIHKI_SIM_L3_PHONE", ""), "name": "Лайф 3", "tasks": []},   # 16.11, задач пока нет
    {"key": "l4", "phone": os.getenv("SPIHKI_SIM_L4_PHONE", ""), "name": "Лайф 4", "tasks": []},   # 16.11, задач пока нет
    {"key": "own", "phone": "", "name": "Личный номер", "tasks": [
        ("ДронНовости: читает каналы о дронах", "dronenews/parser/dronenews_worker.session", "dronenews/deploy/run.log", 30),
    ]},
]

# ошибки Telegram в логах → (вид, текст в пульте, сколько дней показывать)
PROBLEMS = [
    (re.compile(r"PhoneNumberBanned|UserDeactivated|frozen|Frozen", re.I), "ban", "заблокирован в Telegram", 30),
    (re.compile(r"AuthKeyUnregistered|SessionRevoked|AuthKeyDuplicated|не авторизована|SessionPasswordNeeded"),
     "logout", "вышел из аккаунта — нужен вход заново", 30),
    (re.compile(r"PeerFlood"), "flood", "ограничен: спам-фильтр Telegram", 3),
]
_ORDER = {"ban": 0, "logout": 1, "flood": 2}

# VPS cutover: only these session-based workloads are enabled. Missing
# credentials for intentionally stopped workers are not account failures.
VPS_ACTIVE = {
    'taxichat-digest/parser/taxidigest_worker.session',
    'arenda-bot/arenda_reader.session',
    'dronenews/parser/dronenews_worker.session',
    'budni/parser/budni_worker3.session',
}
VPS_MARKER = '.config/systemd/user/tg-central-arenda-collect.timer'


def _now() -> datetime:
    return datetime.now(MINSK)


def _load(key: str, default):
    try:
        return json.loads(db.get_setting(key) or "null") or default
    except Exception:  # noqa: BLE001
        return default


def _save(key: str, val) -> None:
    db.set_setting(key, json.dumps(val, ensure_ascii=False))


def add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    for day in (d.day, 30, 29, 28):
        try:
            return date(y, m, day)
        except ValueError:
            continue
    return date(y, m, 28)


def _pdate(s) -> date | None:
    try:
        return date.fromisoformat(str(s)[:10]) if s else None
    except ValueError:
        return None


# ──────────────── ошибки в логах: читаем только новое с прошлого раза ────────────────

def scan_logs() -> list:
    st = _load("sims_scan", {"off": {}, "events": []})
    off, events = st.get("off", {}), st.get("events", [])
    now = time.time()
    for s in SIMS:
        for task, _sess, log, _h in s["tasks"]:
            if not log:
                continue
            p = os.path.join(H, log)
            try:
                size = os.path.getsize(p)
            except OSError:
                continue
            start = off.get(log)
            if start is None or start > size:          # первый раз — старое не считаем; файл обрезан — читаем заново
                start = size if start is None else 0
            if size > start:
                with open(p, "rb") as f:
                    f.seek(max(start, size - 2_000_000))
                    chunk = f.read().decode("utf-8", "ignore")
                for line in chunk.splitlines():
                    for rx, kind, _txt, _d in PROBLEMS:
                        if rx.search(line):
                            events.append({"sim": s["key"], "task": task, "kind": kind, "at": now, "line": line.strip()[:200]})
                            break
            off[log] = size
    events = [e for e in events if now - e["at"] < 31 * 86400][-200:]
    _save("sims_scan", {"off": off, "events": events})
    return events


def _problem(key: str, events: list) -> dict | None:
    now = time.time()
    live = []
    for e in events:
        if e["sim"] != key:
            continue
        days = next(d for _rx, k, _t, d in PROBLEMS if k == e["kind"])
        if now - e["at"] < days * 86400:
            live.append(e)
    if not live:
        return None
    e = sorted(live, key=lambda x: (_ORDER[x["kind"]], -x["at"]))[0]
    txt = next(t for _rx, k, t, _d in PROBLEMS if k == e["kind"])
    return {"kind": e["kind"], "text": txt, "task": e["task"],
            "at": datetime.fromtimestamp(e["at"], MINSK).strftime("%d.%m %H:%M"), "line": e["line"]}


# ──────────────── сводка ────────────────

def _ago(sec: float) -> str:
    if sec < 3600:
        return f"{max(1, int(sec // 60))} мин назад"
    if sec < 48 * 3600:
        return f"{int(sec // 3600)} ч назад"
    return f"{int(sec // 86400)} дн назад"


def topup_due(d: dict) -> date | None:
    base = max([x for x in (_pdate(d.get("connected")), _pdate(d.get("topup"))) if x], default=None)
    return add_months(base, TOPUP_MONTHS) if base else None


def overview() -> list:
    events = scan_logs()
    dates = _load("sims_dates", {})
    today = _now().date()
    out = []
    on_vps = os.path.isfile(os.path.join(H, VPS_MARKER))
    for s in SIMS:
        now = time.time()
        tasks, last = [], 0.0
        active = []
        for task, sess, _log, hours in s["tasks"]:
            if on_vps and sess not in VPS_ACTIVE:
                tasks.append({"what": task, "last": "приостановлено", "late": False})
                continue
            try:
                mt = os.path.getmtime(os.path.join(H, sess))
            except OSError:
                mt = 0
            last = max(last, mt)
            late = (not mt) or now - mt > hours * 3600
            item = {"what": task, "last": _ago(now - mt) if mt else "нет сессии", "late": late}
            tasks.append(item)
            active.append(item)
        prob = _problem(s["key"], events)
        if prob:
            status, text = ("bad" if prob["kind"] != "flood" else "warn"), prob["text"]
        elif not s["tasks"]:
            status, text = "idle", "в запасе, задач нет"
        elif not active:
            status, text = "idle", "задачи приостановлены, Telegram не проверялся"
        elif on_vps and s['key'] == 'l2' and os.path.exists(os.path.join(H, 'budni/parser/.parser3-reader-rate-limited')):
            status, text = "warn", "чтение приостановлено из-за ограничения Telegram"
        elif not last or now - last > 72 * 3600:
            status, text = "bad", "не работает " + (_ago(now - last).replace(" назад", "") if last else "")
        elif any(t["late"] for t in active):
            status, text = "warn", "работает, но не все задачи"
        else:
            status, text = "ok", "работает"
        d = dates.get(s["key"], {})
        due = topup_due(d)
        left = (due - today).days if due else None
        out.append({
            "key": s["key"], "phone": s["phone"], "name": s["name"], "status": status, "status_text": text.strip(),
            "problem": prob, "last": _ago(now - last) if last else "никогда", "tasks": tasks,
            "connected": d.get("connected") or "", "topup": d.get("topup") or "", "phone_set": d.get("phone") or "",
            "due": due.isoformat() if due else "", "due_left": left,
            "due_state": "" if left is None else ("over" if left < 0 else "soon" if left <= WARN_DAYS else "ok"),
        })
    return out


def set_dates(key: str, connected=None, topup=None, topup_today: bool = False, phone=None) -> list:
    if key not in {s["key"] for s in SIMS}:
        raise ValueError("нет такой SIM")
    dates = _load("sims_dates", {})
    d = dates.setdefault(key, {})
    for name, val in (("connected", connected), ("topup", topup)):
        if val is None:
            continue
        if val == "":
            d.pop(name, None)
        elif _pdate(val) and _pdate(val) <= _now().date():
            d[name] = _pdate(val).isoformat()
        else:
            raise ValueError("дата не может быть позже сегодняшней")
    if topup_today:
        d["topup"] = _now().date().isoformat()
    if phone is not None and key == "own":
        d["phone"] = str(phone).strip()[:20]
    _save("sims_dates", dates)
    return overview()


def hub_summary() -> dict:
    try:
        items = overview()
    except Exception:  # noqa: BLE001 — плитка не должна ронять хаб
        return {"n": len(SIMS)}
    bad = [i["name"] for i in items if i["status"] == "bad"]
    warn = [i["name"] for i in items if i["status"] == "warn"]
    due = sorted([i for i in items if i["due_state"] in ("soon", "over")], key=lambda i: i["due_left"])
    return {"n": len(items), "bad": bad, "warn": warn,
            "due": [{"name": i["name"], "date": i["due"], "left": i["due_left"]} for i in due],
            "no_dates": sum(1 for i in items if not i["due"])}


def remind_tick(notify) -> None:
    """Раз в час из app.py: в 10–20 по Минску — напоминание о пополнении за 7 дней и в день срока."""
    now = _now()
    if not 10 <= now.hour < 20:
        return
    sent = _load("sims_remind", {})
    dates = _load("sims_dates", {})
    changed = False
    for s in SIMS:
        due = topup_due(dates.get(s["key"], {}))
        if not due:
            continue
        left = (due - now.date()).days
        stage = "due" if left <= 0 else "pre" if left <= REMIND_DAYS else None
        tag = f"{due.isoformat()}:{stage}"
        if not stage or sent.get(s["key"]) == tag:
            continue
        num = s["phone"] or dates.get(s["key"], {}).get("phone", "")
        when = due.strftime("%d.%m")
        txt = (f"📶 SIM {s['name']} {num}: пора пополнить — срок {when}. Без пополнения через месяц номер отключат."
               if stage == "due" else
               f"📶 SIM {s['name']} {num}: пополнить до {when}. После пополнения нажми «Пополнил сегодня» в пульте → SIM.")
        if notify(txt):
            sent[s["key"]] = tag
            changed = True
    if changed:
        _save("sims_remind", sent)
