# изменено 2026-11-25 21:52
"""
Spihki — веб-админка статуса проектов (Фаза 4 плана обс→SQL→HTML) + управление
каналами TaxiChat_BY (Фаза 6: GET/POST/DELETE /api/taxi/channels — читает и
пишет taxidigest.db напрямую через admin/taxi_db.py, проекты изолированы) +
health-виджет (GET /api/health — heartbeats трёх проектов в одном месте) + хаб пультов
(2026-09-27): плитки Будни / Такси / Дроны (GET /api/hub), пульт ДронНовостей (/drones,
/api/drones/* — ~/dronenews/dronenews.db через admin/drones_db.py) и пульт такси (/taxi,
/api/taxi — очередь в канал, срезы дня, каналы, настройки; taxidigest.db через admin/taxi_db.py).

Доступ: открывается как Mini App из @Spihki_bot (подпись initData + id владельца, ничего вводить не
надо) или в браузере с X-Admin-Token — см. admin/auth.py. Пульты, карточки проектов (/api/status —
там условия сделок и зарплаты из Obsidian) и список каналов такси требуют доступа и на чтение;
без него открыты только счётчики: плитки хаба (/api/hub) и здоровье сервисов (/api/health).
(До 2026-09-30 /api/status и GET /api/taxi/channels читались всеми — закрыто.)

GET / отдаёт статичную страницу, GET /api/status — снимок project_status.
Запись (SQL→обс) для карточек проектов сюда не добавлена и не нужна: это
read-only зеркало того, что владелец правит прямо в Obsidian (см. память
secretary_project). Write-back есть только для каналов такси — они как раз
управляются отсюда, не через обс.

Тот же venv/зависимости, что у bot/secretary.py (requirements.txt).
Порт по умолчанию 8081 — НЕ пересекается с будни (8080).

Запуск:
    uvicorn admin.app:app --host 0.0.0.0 --port 8081
"""

from __future__ import annotations

import os
import sys
from datetime import date
from decimal import Decimal
from uuid import UUID
from typing import List, Literal, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db import db  # noqa: E402
from admin import taxi_db  # noqa: E402
from admin import arenda_campaigns, arenda_db, arenda_marketing  # noqa: E402  — аренда-бот на пульте такси
from admin import auth  # noqa: E402
from admin import drones_db  # noqa: E402
from admin import futuris_db  # noqa: E402  — пульт Футуриса, только чтение
from admin import health  # noqa: E402
from admin import headquarters  # noqa: E402
from admin.matches_proxy import router as matches_router  # noqa: E402
from admin import sims_db  # noqa: E402  — пульт «SIM» (16.11)
from bot import intents, taskops  # noqa: E402  — ежедневник: та же логика задач, что у бота

from fastapi import FastAPI, Header, HTTPException, Query  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

# iMac (деплой) — Catalina, Python 3.8: `list[dict]`/`str | None` в аннотациях
# FastAPI/pydantic пытаются вычислить как generic/PEP604-union на этой версии и
# падают ("'type' object is not subscriptable" / TypeError на `|`). Используем
# typing.List/Optional везде в FastAPI-сигнатурах (обычный код проекта на
# 3.9+ синтаксисе так не страдает — только эти границы).

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

app = FastAPI(title="Spihki Admin")
app.include_router(matches_router)

# Сторож за ботом. Бот следит за такси/дронами/обс, а сам себя проверить не может: если он
# завис или упал, молчат и его алерты. Админка — отдельный процесс (свой launchd), поэтому она
# раз в две минуты смотрит на heartbeat бота и пишет владельцу напрямую через Bot API.
_WATCH_BOT = {("Секретарь", "secretary_poll")}
_WATCH_EVERY_SECONDS = 120


def _watch_bot_loop() -> None:
    import copy
    import json
    import time
    time.sleep(90)  # дать боту отметиться после общего рестарта
    while True:
        try:
            state = json.loads(db.get_setting("watchdog_admin") or "{}")
            work = copy.deepcopy(state)
            msgs = health.evaluate(health.collect(), _WATCH_BOT, work, time.time())
            # состояние сохраняем, только если сообщения реально ушли — иначе повтор на следующем круге
            if all(health.notify_sync(m) for m in msgs):
                db.set_setting("watchdog_admin", json.dumps(work))
        except Exception as e:  # noqa: BLE001 — сторож не должен падать
            print(f"[!] сторож бота: {e}")
        time.sleep(_WATCH_EVERY_SECONDS)


def _sims_loop() -> None:
    """16.11: напоминание о пополнении SIM в Спички (за 7 дней и в день срока) + чтение новых ошибок в логах номеров."""
    import time
    time.sleep(120)
    while True:
        try:
            sims_db.scan_logs()
            sims_db.remind_tick(health.notify_sync)
        except Exception as e:  # noqa: BLE001
            print(f"[!] SIM: {e}")
        time.sleep(3600)


@app.on_event("startup")
def _start_watchdog() -> None:
    import threading
    if os.environ.get("SPIHKI_NO_WATCHDOG"):
        return
    threading.Thread(target=_watch_bot_loop, name="watch-bot", daemon=True).start()
    threading.Thread(target=_sims_loop, name="sims", daemon=True).start()


@app.get("/api/status")
def api_status(x_admin_token: Optional[str] = Header(None),
               x_tg_init_data: Optional[str] = Header(None)) -> List[dict]:
    _require_token(x_admin_token, x_tg_init_data)
    return db.all_project_status()


@app.get("/api/health")
def api_health() -> List[dict]:
    return health.collect()


@app.get("/api/headquarters")
def api_headquarters(x_admin_token: Optional[str] = Header(None),
                     x_tg_init_data: Optional[str] = Header(None)) -> JSONResponse:
    _require_token(x_admin_token, x_tg_init_data)
    return JSONResponse(headquarters.overview(), headers={"Cache-Control": "no-store, private", "Vary": "X-Admin-Token, X-Tg-Init-Data"})


def _require_token(token: Optional[str], init_data: Optional[str] = None) -> None:
    """Доступ: X-Admin-Token из браузера или X-Tg-Init-Data из Mini App @Spihki_bot (см. auth.py)."""
    if not auth.is_admin(token, init_data):
        raise HTTPException(403, "нужен код доступа")


@app.post("/api/status/refresh")
def api_status_refresh(x_admin_token: Optional[str] = Header(None),
                       x_tg_init_data: Optional[str] = Header(None)) -> dict:
    """«Обновить сейчас»: ставит флаг — бот (project_status_sync_loop) подхватит на ближайшем
    тике (~1 мин) и пересоберёт карточки из Obsidian в любое время суток, не дожидаясь 06:00.
    Бот и админка делят spihki.db."""
    _require_token(x_admin_token, x_tg_init_data)
    db.set_setting("project_status_force", "1")
    return {"ok": True}


class ChannelIn(BaseModel):
    identifier: str
    title: Optional[str] = None


@app.get("/api/taxi/channels")
def api_taxi_channels_list(x_admin_token: Optional[str] = Header(None),
                           x_tg_init_data: Optional[str] = Header(None)) -> List[dict]:
    _require_token(x_admin_token, x_tg_init_data)
    if not taxi_db.available():
        raise HTTPException(503, "taxidigest.db не найдена на этой машине")
    return taxi_db.list_channels()


@app.post("/api/taxi/channels")
def api_taxi_channels_add(body: ChannelIn, x_admin_token: Optional[str] = Header(None),
                          x_tg_init_data: Optional[str] = Header(None)) -> dict:
    _require_token(x_admin_token, x_tg_init_data)
    if not taxi_db.available():
        raise HTTPException(503, "taxidigest.db не найдена на этой машине")
    identifier = taxi_db.normalize_identifier(body.identifier)
    if not identifier:
        raise HTTPException(422, "пустой identifier")
    status = taxi_db.add_channel(identifier, body.title.strip() if body.title else None)
    if status == "exists":
        raise HTTPException(409, f"@{identifier} уже подключён")
    return {"ok": True, "status": status}


@app.delete("/api/taxi/channels/{identifier}")
def api_taxi_channels_remove(identifier: str, x_admin_token: Optional[str] = Header(None),
                             x_tg_init_data: Optional[str] = Header(None)) -> dict:
    _require_token(x_admin_token, x_tg_init_data)
    if not taxi_db.available():
        raise HTTPException(503, "taxidigest.db не найдена на этой машине")
    found = taxi_db.deactivate_channel(identifier)
    if not found:
        raise HTTPException(404, "канал не найден")
    return {"ok": True}


@app.get("/api/taxi/targets")
def api_taxi_targets_list(x_admin_token: Optional[str] = Header(None),
                          x_tg_init_data: Optional[str] = Header(None)) -> List[dict]:
    _require_token(x_admin_token, x_tg_init_data)
    _taxi_ready()
    return taxi_db.list_targets()


@app.post("/api/taxi/targets")
def api_taxi_targets_add(body: ChannelIn, x_admin_token: Optional[str] = Header(None),
                         x_tg_init_data: Optional[str] = Header(None)) -> dict:
    """Куда отправлять вечерний итог дня (чат, куда пишет Telethon-аккаунт владельца)."""
    _require_token(x_admin_token, x_tg_init_data)
    _taxi_ready()
    identifier = taxi_db.normalize_identifier(body.identifier)
    if not identifier:
        raise HTTPException(422, "пустой identifier")
    status = taxi_db.add_target(identifier, body.title.strip() if body.title else None)
    if status == "exists":
        raise HTTPException(409, f"{identifier} уже в списке")
    return {"ok": True, "status": status}


@app.delete("/api/taxi/targets/{identifier}")
def api_taxi_targets_remove(identifier: str, x_admin_token: Optional[str] = Header(None),
                            x_tg_init_data: Optional[str] = Header(None)) -> dict:
    _require_token(x_admin_token, x_tg_init_data)
    _taxi_ready()
    if not taxi_db.deactivate_target(identifier):
        raise HTTPException(404, "не найдено")
    return {"ok": True}


# ──────────────────────────  хаб и пульт ДронНовостей  ──────────────────────────

@app.get("/api/hub")
def api_hub() -> dict:
    """Счётчики для плиток хаба. Без доступа — только числа, никакого содержимого."""
    try:
        tasks = taskops.counts(_now_minsk())
    except Exception:  # noqa: BLE001 — плитка задач не должна ронять остальные счётчики
        tasks = None
    return {"drones": drones_db.hub_summary(), "taxi": taxi_db.hub_summary(), "arenda": arenda_db.hub_summary(), "tasks": tasks, "futuris": futuris_db.hub_summary(), "sims": sims_db.hub_summary()}


@app.get("/api/auth")
def api_auth(x_admin_token: Optional[str] = Header(None), x_tg_init_data: Optional[str] = Header(None)) -> dict:
    """Фронт спрашивает, пускают ли его, — чтобы решить, показывать ли ввод токена."""
    return {"ok": auth.is_admin(x_admin_token, x_tg_init_data)}


def _drones_ready() -> None:
    if not drones_db.available():
        raise HTTPException(503, "dronenews.db не найдена — ДронНовости ещё не развёрнуты на этой машине")


@app.get("/api/drones")
def api_drones(x_admin_token: Optional[str] = Header(None), x_tg_init_data: Optional[str] = Header(None)) -> dict:
    _require_token(x_admin_token, x_tg_init_data)
    _drones_ready()
    return drones_db.overview()


class DroneSettingsIn(BaseModel):
    active: Optional[bool] = None
    publish_times: Optional[List[str]] = None
    collect_hour: Optional[int] = None
    filter: Optional[str] = None
    reserve_days: Optional[int] = None
    hashtags: Optional[List[str]] = None


@app.post("/api/drones/settings")
def api_drones_settings(body: DroneSettingsIn, x_admin_token: Optional[str] = Header(None),
                        x_tg_init_data: Optional[str] = Header(None)) -> dict:
    _require_token(x_admin_token, x_tg_init_data)
    _drones_ready()
    data = {k: v for k, v in body.dict().items() if v is not None}
    try:
        drones_db.update_settings(data)
    except (drones_db.PultError, ValueError) as e:
        raise HTTPException(400, str(e))
    return drones_db.overview()


class DroneItemIn(BaseModel):
    unit_key: str
    action: str


@app.post("/api/drones/item")
def api_drones_item(body: DroneItemIn, x_admin_token: Optional[str] = Header(None),
                    x_tg_init_data: Optional[str] = Header(None)) -> dict:
    _require_token(x_admin_token, x_tg_init_data)
    _drones_ready()
    try:
        return drones_db.item_action(body.unit_key, body.action)
    except drones_db.PultError as e:
        raise HTTPException(400, str(e))


@app.post("/api/drones/collect")
def api_drones_collect(x_admin_token: Optional[str] = Header(None),
                       x_tg_init_data: Optional[str] = Header(None)) -> dict:
    _require_token(x_admin_token, x_tg_init_data)
    _drones_ready()
    drones_db.request_collect()
    return drones_db.overview()


def _taxi_ready() -> None:
    if not taxi_db.available():
        raise HTTPException(503, "taxidigest.db не найдена на этой машине")


@app.get("/api/taxi")
def api_taxi(x_admin_token: Optional[str] = Header(None), x_tg_init_data: Optional[str] = Header(None)) -> dict:
    _require_token(x_admin_token, x_tg_init_data)
    _taxi_ready()
    return taxi_db.pult_overview()


class TaxiSettingsIn(BaseModel):
    hourly_posts: Optional[bool] = None
    daily_enabled: Optional[bool] = None
    daily_hour: Optional[int] = None
    alert_tension: Optional[int] = None
    channel_delay_min: Optional[int] = None


@app.post("/api/taxi/settings")
def api_taxi_settings(body: TaxiSettingsIn, x_admin_token: Optional[str] = Header(None),
                      x_tg_init_data: Optional[str] = Header(None)) -> dict:
    _require_token(x_admin_token, x_tg_init_data)
    _taxi_ready()
    try:
        taxi_db.update_pult_settings({k: v for k, v in body.dict().items() if v is not None})
    except (taxi_db.PultError, ValueError) as e:
        raise HTTPException(400, str(e))
    return taxi_db.pult_overview()


class TaxiPostIn(BaseModel):
    id: int
    action: str


class MarketingBudgetIn(BaseModel):
    budget: Decimal = Field(..., ge=0, max_digits=12, decimal_places=2)


class MarketingCampaignIn(MarketingBudgetIn):
    title: str = Field(..., min_length=1, max_length=100)
    source: str = Field(..., min_length=1, max_length=60)
    request_id: UUID


@app.get("/api/taxi/marketing")
def api_taxi_marketing(period: Literal["day", "week", "month", "all"] = "day",
                       x_admin_token: Optional[str] = Header(None),
                       x_tg_init_data: Optional[str] = Header(None)) -> dict:
    _require_token(x_admin_token, x_tg_init_data)
    if not arenda_db.available():
        raise HTTPException(503, "База BY Taxi недоступна")
    return arenda_marketing.dashboard(period)


@app.post("/api/taxi/marketing")
def api_taxi_marketing_create(body: MarketingCampaignIn,
                              x_admin_token: Optional[str] = Header(None),
                              x_tg_init_data: Optional[str] = Header(None)) -> dict:
    _require_token(x_admin_token, x_tg_init_data)
    if not arenda_db.available():
        raise HTTPException(503, "База BY Taxi недоступна")
    title, source = body.title.strip(), body.source.strip()
    if not title or not source:
        raise HTTPException(422, "Укажите название и источник")
    return arenda_marketing.create_campaign(title, source, body.budget, body.request_id)


@app.put("/api/taxi/marketing/{campaign_id}/budget")
def api_taxi_marketing_budget(campaign_id: int, body: MarketingBudgetIn,
                              x_admin_token: Optional[str] = Header(None),
                              x_tg_init_data: Optional[str] = Header(None)) -> dict:
    _require_token(x_admin_token, x_tg_init_data)
    if not arenda_db.available():
        raise HTTPException(503, "База BY Taxi недоступна")
    if not arenda_marketing.update_budget(campaign_id, body.budget):
        raise HTTPException(404, "Кампания не найдена")
    return {"ok": True}


@app.get("/api/taxi/arenda")
def api_taxi_arenda(x_admin_token: Optional[str] = Header(None), x_tg_init_data: Optional[str] = Header(None)) -> dict:
    """Вкладка «Аренда» пульта такси: лента @BY_Taxi_Bot, цены, заявки, конвейер (admin/arenda_db.py)."""
    _require_token(x_admin_token, x_tg_init_data)
    if not arenda_db.available():
        raise HTTPException(503, "нет BUDNI_DATABASE_URL — база аренды недоступна")
    try:
        return arenda_db.overview()
    except Exception as e:  # noqa: BLE001 — понятная ошибка на пульте вместо 500
        raise HTTPException(503, "база аренды не ответила: " + str(e)[:120])


@app.get("/api/taxi/arenda/contacts")
def api_taxi_arenda_contacts(x_admin_token: Optional[str] = Header(None), x_tg_init_data: Optional[str] = Header(None)) -> dict:
    """«Контакты»: телефоны и @username из живых объявлений + пометки обзвона."""
    _require_token(x_admin_token, x_tg_init_data)
    try:
        return {"contacts": arenda_db.contacts(), "outreach": arenda_db.outreach_overview()}
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, "база аренды не ответила: " + str(e)[:120])


class ArendaContactIn(BaseModel):
    key: str
    status: str = ""


@app.post("/api/taxi/arenda/contact")
def api_taxi_arenda_contact(body: ArendaContactIn, x_admin_token: Optional[str] = Header(None),
                            x_tg_init_data: Optional[str] = Header(None)) -> dict:
    """Пометка обзвона: звонил / ответил / договорились / не надо."""
    _require_token(x_admin_token, x_tg_init_data)
    try:
        arenda_db.contact_set(body.key.strip(), body.status.strip())
        return {"ok": True}
    except arenda_db.ModerationError as e:
        raise HTTPException(status_code=409, detail=str(e))


class ArendaOutreachIn(BaseModel):
    action: str
    value: Optional[object] = None
    day: Optional[int] = None
    off: Optional[bool] = None
    to: Optional[int] = None
    phone: Optional[str] = None
    # поле «from» — служебное слово Python, принимаем как from_
    from_: Optional[int] = Field(None, alias="from")


@app.post("/api/taxi/arenda/outreach")
def api_taxi_arenda_outreach(body: ArendaOutreachIn, x_admin_token: Optional[str] = Header(None),
                             x_tg_init_data: Optional[str] = Header(None)) -> dict:
    """Рассылка приглашений владельцам (номер такси): пауза/запуск, лимит в день, группы, расписание, образец."""
    _require_token(x_admin_token, x_tg_init_data)
    try:
        d = body.model_dump(by_alias=True)
        arenda_db.outreach_set({k: v for k, v in d.items() if v is not None})
        return {"ok": True, "outreach": arenda_db.outreach_overview()}
    except arenda_db.ModerationError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except (ValueError, TypeError):
        raise HTTPException(status_code=422, detail="Неверное значение")


class ArendaSourceIn(BaseModel):
    identifier: str
    active: Optional[bool] = None


@app.post("/api/taxi/arenda/sources")
def api_taxi_arenda_source(body: ArendaSourceIn, x_admin_token: Optional[str] = Header(None),
                           x_tg_init_data: Optional[str] = Header(None)) -> dict:
    """Источники сбора аренды: active=None — добавить (@username или t.me/…), true/false — включить/выключить."""
    _require_token(x_admin_token, x_tg_init_data)
    if not arenda_db.available():
        raise HTTPException(503, "нет BUDNI_DATABASE_URL — база аренды недоступна")
    try:
        if body.active is None:
            status = arenda_db.add_source(body.identifier)
        else:
            arenda_db.set_source_active(body.identifier, body.active)
            status = "on" if body.active else "off"
    except arenda_db.SourceError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "status": status}


class ArendaModerateIn(BaseModel):
    id: int
    action: str
    reason: str = ""


@app.post("/api/taxi/arenda/moderate")
def api_taxi_arenda_moderate(body: ArendaModerateIn, x_admin_token: Optional[str] = Header(None),
                             x_tg_init_data: Optional[str] = Header(None)) -> dict:
    """Объявление из «Разместить»: publish — в ленту бота, reject / unpublish — не показывать. Автору напишет бот."""
    _require_token(x_admin_token, x_tg_init_data)
    if not arenda_db.available():
        raise HTTPException(503, "нет BUDNI_DATABASE_URL — база аренды недоступна")
    try:
        return {"ok": True, "status": arenda_db.moderate(body.id, body.action, body.reason)}
    except arenda_db.ModerationError as e:
        raise HTTPException(400, str(e))


class ArendaClaimIn(BaseModel):
    id: int
    action: str


@app.post("/api/taxi/arenda/claim")
def api_taxi_arenda_claim(body: ArendaClaimIn, x_admin_token: Optional[str] = Header(None),
                          x_tg_init_data: Optional[str] = Header(None)) -> dict:
    """«Номера»: владельцу позвонили с кодом — разрешить или отказать (номер закрепит бот аренды)."""
    _require_token(x_admin_token, x_tg_init_data)
    try:
        return {"ok": True, "status": arenda_db.claim_decide(body.id, body.action)}
    except arenda_db.ModerationError as e:
        raise HTTPException(status_code=409, detail=str(e))


class ArendaInviteIn(BaseModel):
    id: int
    action: str


@app.post("/api/taxi/arenda/invite")
def api_taxi_arenda_invite(body: ArendaInviteIn, x_admin_token: Optional[str] = Header(None),
                           x_tg_init_data: Optional[str] = Header(None)) -> dict:
    """«Приглашённые владельцы»: подтвердить или отклонить номер, который человек ввёл до открытия."""
    _require_token(x_admin_token, x_tg_init_data)
    try:
        return {"ok": True, "status": arenda_db.invite_decide(body.id, body.action)}
    except arenda_db.ModerationError as e:
        raise HTTPException(status_code=409, detail=str(e))


class ArendaReportIn(BaseModel):
    no: int
    action: str


class ArendaHelperRuleIn(BaseModel):
    text: str = ""
    id: int = 0


@app.post("/api/taxi/arenda/report")
def api_taxi_arenda_report(body: ArendaReportIn, x_admin_token: Optional[str] = Header(None),
                           x_tg_init_data: Optional[str] = Header(None)) -> dict:
    """«Жалобы»: оставить или убрать карточку, на которую пожаловались."""
    _require_token(x_admin_token, x_tg_init_data)
    try:
        return {"ok": True, "status": arenda_db.report_decide(body.no, body.action)}
    except arenda_db.ModerationError as e:
        raise HTTPException(status_code=409, detail=str(e))


@app.post("/api/taxi/arenda/helper-rule")
def api_taxi_arenda_helper_rule(body: ArendaHelperRuleIn, x_admin_token: Optional[str] = Header(None),
                                x_tg_init_data: Optional[str] = Header(None)) -> dict:
    """«Помощник» → «Поправить»: добавить поправку для GPT-помощника (text) или снять (id)."""
    _require_token(x_admin_token, x_tg_init_data)
    if not body.id and not body.text.strip():
        raise HTTPException(status_code=422, detail="Напишите, как надо отвечать")
    arenda_db.helper_rule(body.text, body.id)
    return {"ok": True}


class ArendaMessageIn(BaseModel):
    tg_id: int = Field(gt=0)
    text: str = Field(min_length=1,max_length=2000)
    request_id: str = Field(min_length=8,max_length=100)


class ArendaReadIn(BaseModel):
    tg_id: int = Field(gt=0)
    id: int = Field(gt=0)


@app.post('/api/taxi/arenda/helper-send')
def api_helper_send(body: ArendaMessageIn, x_admin_token: Optional[str] = Header(None), x_tg_init_data: Optional[str] = Header(None)):
    _require_token(x_admin_token,x_tg_init_data)
    if not body.text.strip():
        raise HTTPException(422,'Напишите сообщение')
    try:
        arenda_db.helper_send(body.tg_id,body.text.strip(),body.request_id)
    except ValueError as exc:
        raise HTTPException(404,str(exc))
    return {'ok':True,'status':'queued'}


@app.post('/api/taxi/arenda/helper-read')
def api_helper_read(body: ArendaReadIn, x_admin_token: Optional[str] = Header(None), x_tg_init_data: Optional[str] = Header(None)):
    _require_token(x_admin_token,x_tg_init_data)
    arenda_db.helper_read(body.tg_id,body.id)
    return {'ok':True}


@app.get("/api/taxi/arenda/listing")
def api_taxi_arenda_listing(no: int, x_admin_token: Optional[str] = Header(None),
                            x_tg_init_data: Optional[str] = Header(None)) -> dict:
    """«Найти по номеру»: карточка объявления для решения «оставить / снять»."""
    _require_token(x_admin_token, x_tg_init_data)
    try:
        return arenda_db.listing_card(no)
    except arenda_db.ModerationError as e:
        raise HTTPException(status_code=404, detail=str(e))


class ArendaMoveIn(BaseModel):
    no: int = Field(..., gt=0)
    section: Literal["car_rent", "car_own"]


@app.post("/api/taxi/arenda/listing/move")
def api_taxi_arenda_move(body: ArendaMoveIn, x_admin_token: Optional[str] = Header(None),
                         x_tg_init_data: Optional[str] = Header(None)) -> dict:
    _require_token(x_admin_token, x_tg_init_data)
    if not arenda_db.available():
        raise HTTPException(status_code=503, detail="База объявлений недоступна")
    try:
        return {"ok": True, "section": arenda_db.move_rental(body.no, body.section)}
    except arenda_db.ModerationError as e:
        raise HTTPException(status_code=409, detail=str(e))


@app.get("/api/taxi/arenda/manage")
def api_taxi_arenda_manage(section: Literal["car_rent", "car_own", "driver_wanted", "ads", "live_ads", "ending_ads", "all"] = "live_ads",
                           q: str = Query("", max_length=80), before: Optional[int] = Query(None, gt=0),
                           x_admin_token: Optional[str] = Header(None),
                           x_tg_init_data: Optional[str] = Header(None)) -> dict:
    _require_token(x_admin_token, x_tg_init_data)
    if not arenda_db.available():
        raise HTTPException(status_code=503, detail="База объявлений недоступна")
    q = q.strip()
    if section == "all" and not q:
        raise HTTPException(status_code=422, detail="Введите название или номер объявления")
    data = arenda_db.manage_list(section, q, before)
    if section in ("ads", "live_ads", "ending_ads") and not q and before is None:
        data["campaigns"] = arenda_campaigns.dashboard(section)
    return data


class ArendaPhotoEditIn(BaseModel):
    no: int = Field(..., gt=0)
    index: int = Field(..., ge=0)
    revision: str = Field(..., min_length=64, max_length=64)
    action: Literal["first", "remove"]


@app.post("/api/taxi/arenda/listing/photo")
def api_taxi_arenda_photo_edit(body: ArendaPhotoEditIn, x_admin_token: Optional[str] = Header(None),
                              x_tg_init_data: Optional[str] = Header(None)) -> dict:
    _require_token(x_admin_token, x_tg_init_data)
    if not arenda_db.available():
        raise HTTPException(status_code=503, detail="База объявлений недоступна")
    try:
        arenda_db.edit_listing_photo(body.no, body.revision, body.index, body.action)
    except arenda_db.ModerationError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return {"ok": True}


class ArendaCampaignIn(BaseModel):
    id: Optional[int] = Field(None, gt=0)
    title: str = Field(..., min_length=1, max_length=80)
    numbers: List[int] = Field(..., min_items=1, max_items=50)


class ArendaCampaignExtendIn(BaseModel):
    id: int = Field(..., gt=0)
    last_day: date
    numbers: List[int] = Field(..., min_items=1, max_items=50)


@app.post("/api/taxi/arenda/campaigns")
def api_taxi_arenda_campaign(body: ArendaCampaignIn, x_admin_token: Optional[str] = Header(None),
                             x_tg_init_data: Optional[str] = Header(None)) -> dict:
    _require_token(x_admin_token, x_tg_init_data)
    if not arenda_db.available():
        raise HTTPException(status_code=503, detail="База объявлений недоступна")
    try:
        return {"id": arenda_campaigns.save(body.title, body.numbers, body.id)}
    except arenda_db.ModerationError as e:
        raise HTTPException(status_code=409, detail=str(e))


@app.post("/api/taxi/arenda/campaigns/extend")
def api_taxi_arenda_campaign_extend(body: ArendaCampaignExtendIn, x_admin_token: Optional[str] = Header(None),
                                    x_tg_init_data: Optional[str] = Header(None)) -> dict:
    _require_token(x_admin_token, x_tg_init_data)
    if not arenda_db.available():
        raise HTTPException(status_code=503, detail="База объявлений недоступна")
    try:
        return {"count": arenda_campaigns.extend(body.id, body.last_day, body.numbers)}
    except arenda_db.ModerationError as e:
        raise HTTPException(status_code=409, detail=str(e))


class ArendaAdIn(BaseModel):
    no: int = Field(..., gt=0)
    last_day: Optional[date] = Field(...)


@app.post("/api/taxi/arenda/listing/ad")
def api_taxi_arenda_ad(body: ArendaAdIn, x_admin_token: Optional[str] = Header(None),
                       x_tg_init_data: Optional[str] = Header(None)) -> dict:
    _require_token(x_admin_token, x_tg_init_data)
    if not arenda_db.available():
        raise HTTPException(status_code=503, detail="База объявлений недоступна")
    try:
        arenda_db.set_listing_ad(body.no, body.last_day)
    except arenda_db.ModerationError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return {"ok": True}


class ArendaRevokeIn(BaseModel):
    phone: str
    tg_id: int


@app.post("/api/taxi/arenda/access/revoke")
def api_taxi_arenda_revoke(body: ArendaRevokeIn, x_admin_token: Optional[str] = Header(None),
                           x_tg_init_data: Optional[str] = Header(None)) -> dict:
    """«Номера»: убрать у человека доступ к объявлениям номера."""
    _require_token(x_admin_token, x_tg_init_data)
    try:
        arenda_db.access_revoke(body.phone, body.tg_id)
    except arenda_db.ModerationError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return {"ok": True}


@app.get("/api/taxi/arenda/new")
def api_taxi_arenda_new(day: str = "today", x_admin_token: Optional[str] = Header(None),
                        x_tg_init_data: Optional[str] = Header(None)) -> dict:
    """19.11: список новых объявлений под плиткой «новых сегодня» (day=today|yesterday)."""
    _require_token(x_admin_token, x_tg_init_data)
    if not arenda_db.available():
        raise HTTPException(503, "база аренды недоступна")
    return {"day": day, "items": arenda_db.new_listings(day)}


@app.get("/api/taxi/arenda/lphoto/{no}")
def api_taxi_arenda_lphoto(no: int, index: int = Query(0, ge=0),
                           revision: Optional[str] = Query(None, min_length=64, max_length=64),
                           x_admin_token: Optional[str] = Header(None),
                           x_tg_init_data: Optional[str] = Header(None)) -> FileResponse:
    """19.11: первое фото объявления из ленты для списка новых (blob через fetch, как фото заявок)."""
    _require_token(x_admin_token, x_tg_init_data)
    path = arenda_db.listing_photo_path(no, index, revision)
    if not path:
        raise HTTPException(404, "нет фото")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


@app.get("/api/taxi/arenda/photo/{post_id}/{n}")
def api_taxi_arenda_photo(post_id: int, n: int, x_admin_token: Optional[str] = Header(None),
                          x_tg_init_data: Optional[str] = Header(None)) -> FileResponse:
    """Фото объявления на проверке — только с доступом пульта (страница берёт его fetch-ем и показывает как blob)."""
    _require_token(x_admin_token, x_tg_init_data)
    path = arenda_db.post_photo_path(post_id, n)
    if not path:
        raise HTTPException(404, "нет фото")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


@app.post("/api/taxi/post")
def api_taxi_post(body: TaxiPostIn, x_admin_token: Optional[str] = Header(None),
                  x_tg_init_data: Optional[str] = Header(None)) -> dict:
    _require_token(x_admin_token, x_tg_init_data)
    _taxi_ready()
    try:
        return taxi_db.post_action(body.id, body.action)
    except taxi_db.PultError as e:
        raise HTTPException(400, str(e))


# ──────────────────────────  ежедневник (Mini App /tasks)  ──────────────────────────
# Те же задачи, что в чате с ботом (общая spihki.db), и та же логика: taskops — повтор порождает
# следующую, время задачи ставит напоминание (его шлёт бот, reminder_loop читает ту же таблицу).

def _now_minsk():
    from datetime import datetime, timedelta, timezone
    return datetime.now(timezone(timedelta(hours=3)))


class TaskIn(BaseModel):
    text: str
    date: Optional[str] = None      # today | tomorrow | YYYY-MM-DD | None
    time: Optional[str] = None      # HH:MM | None
    repeat: Optional[str] = None    # daily | weekdays | weekly | monthly | None


class TaskActionIn(BaseModel):
    action: str                     # done | cancel | reopen | move | edit
    date: Optional[str] = None
    time: Optional[str] = None
    text: Optional[str] = None
    spawned_id: Optional[int] = None  # reopen: следующая повторяющаяся, которую породила галочка


@app.get("/api/tasks")
def api_tasks(x_admin_token: Optional[str] = Header(None), x_tg_init_data: Optional[str] = Header(None)) -> dict:
    _require_token(x_admin_token, x_tg_init_data)
    return taskops.board(_now_minsk())


@app.post("/api/tasks")
def api_tasks_add(body: TaskIn, x_admin_token: Optional[str] = Header(None),
                  x_tg_init_data: Optional[str] = Header(None)) -> dict:
    _require_token(x_admin_token, x_tg_init_data)
    now = _now_minsk()
    text = " ".join((body.text or "").split())[:500]
    if not text:
        raise HTTPException(422, "пустая задача")
    raw_date = (body.date or "").strip()
    due_date = intents.resolve_date(raw_date, now.date()) if raw_date else None
    if raw_date and not due_date:
        raise HTTPException(422, "непонятная дата")
    due_time = intents.normalize_time(body.time) if body.time else None
    if body.time and not due_time:
        raise HTTPException(422, "время — в виде ЧЧ:ММ")
    if due_time and not due_date and not body.repeat:
        due_date = now.date().isoformat()   # «в 15:00» без дня — значит сегодня
    tid, _, fire_at = taskops.add(text, due_date, due_time, intents.normalize_repeat(body.repeat), None, now)
    out = taskops.board(now)
    out.update(added_id=tid, reminder_at=fire_at)
    return out


@app.post("/api/tasks/{task_id}")
def api_tasks_action(task_id: int, body: TaskActionIn, x_admin_token: Optional[str] = Header(None),
                     x_tg_init_data: Optional[str] = Header(None)) -> dict:
    _require_token(x_admin_token, x_tg_init_data)
    now = _now_minsk()
    task = db.get_task(task_id)
    if not task:
        raise HTTPException(404, "задачи нет")
    extra = {}
    if body.action == "reopen":
        if task["status"] != "open":
            taskops.reopen(task, body.spawned_id, now)
    elif task["status"] != "open":
        raise HTTPException(409, "задача уже закрыта — обнови список")
    elif body.action == "done":
        _, extra["next_id"] = taskops.finish(task, now)
    elif body.action == "cancel":
        taskops.cancel(task)
    elif body.action == "move":
        raw_date = (body.date or "").strip()
        due_date = intents.resolve_date(raw_date, now.date()) if raw_date else None
        if raw_date and not due_date:
            raise HTTPException(422, "непонятная дата")
        # время: не прислали — оставляем прежнее; прислали пустую строку — убираем
        due_time = task.get("due_time") if body.time is None else (intents.normalize_time(body.time) or None)
        if body.time and not due_time:
            raise HTTPException(422, "время — в виде ЧЧ:ММ")
        extra["reminder_at"] = taskops.reschedule(task, due_date, due_time, now)
    elif body.action == "edit":
        text = " ".join((body.text or "").split())[:500]
        if not text:
            raise HTTPException(422, "пустая задача")
        db.update_task_text(task_id, text)
    else:
        raise HTTPException(400, "неизвестное действие")
    out = taskops.board(now)
    out.update(extra)
    return out


def _page(name: str) -> FileResponse:
    """HTML пультов без кэша: Telegram на iPhone держал старую taxi.html (без вкладки «Аренда») — правки не доходили.
    JS/CSS кэшируются как раньше: у них ?v= в ссылках."""
    return FileResponse(os.path.join(STATIC_DIR, name), headers={"Cache-Control": "no-cache, must-revalidate"})


@app.get("/tasks")
def tasks_page() -> FileResponse:
    return _page("tasks.html")


@app.get("/central")
def central_page() -> FileResponse:
    return FileResponse(os.path.join(STATIC_DIR, "central.html"), headers={"Cache-Control": "no-store"})


@app.get("/taxi")
def taxi_page() -> FileResponse:
    return _page("taxi.html")


@app.get("/arenda")
def arenda_page() -> FileResponse:
    """Та же страница пульта такси, сразу на вкладке «Аренда» (плитка хаба ведёт сюда)."""
    return _page("taxi.html")


@app.get("/drones")
def drones_page() -> FileResponse:
    return _page("drones.html")


@app.get("/sims")
def sims_page() -> FileResponse:
    return _page("sims.html")


class SimIn(BaseModel):
    connected: Optional[str] = None
    topup: Optional[str] = None
    topup_today: bool = False
    phone: Optional[str] = None


@app.get("/api/sims")
def api_sims(x_admin_token: Optional[str] = Header(None), x_tg_init_data: Optional[str] = Header(None)) -> List[dict]:
    _require_token(x_admin_token, x_tg_init_data)
    return sims_db.overview()


@app.post("/api/sims/{key}")
def api_sims_set(key: str, body: SimIn, x_admin_token: Optional[str] = Header(None),
                 x_tg_init_data: Optional[str] = Header(None)) -> List[dict]:
    _require_token(x_admin_token, x_tg_init_data)
    try:
        return sims_db.set_dates(key, body.connected, body.topup, body.topup_today, body.phone)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/demo")
def demo_page() -> FileResponse:
    """Папка «Демо» в хабе: Футурис, Тортики, Бланк, Алло."""
    return _page("demo.html")


@app.get("/futuris")
def futuris_page() -> FileResponse:
    return _page("futuris.html")


@app.get("/api/futuris")
def api_futuris(x_admin_token: Optional[str] = Header(None), x_tg_init_data: Optional[str] = Header(None)) -> dict:
    """Пульт Футуриса: люди, заявки, события — только чтение futuris.db."""
    _require_token(x_admin_token, x_tg_init_data)
    if not futuris_db.available():
        raise HTTPException(503, "futuris.db не найдена — Футурис не развёрнут на этой машине")
    return futuris_db.overview()


# HEAD — для UptimeRobot (free-тариф проверяет HEAD; на голый @app.get был 405 = «Down»)
@app.api_route("/", methods=["GET", "HEAD"])
def index() -> FileResponse:
    return _page("headquarters.html")


@app.get("/overview")
def legacy_overview() -> FileResponse:
    return _page("index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
