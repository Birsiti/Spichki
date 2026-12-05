# изменено 2026-11-20 23:21
"""
Spihki (@Spihki_bot) — личный секретарь + ежедневник владельца.

Живой процесс (не разовый прогон, в отличие от TaxiChat_BY): launchd держит его
постоянно запущенным (KeepAlive), внутри — восемь параллельных asyncio-задач
(восьмая, evening_check_loop, — вечерний вопрос «что закрыто, что висит», после SECRETARY_EVENING_HOUR):
  1. poll_loop — long-polling Telegram (getUpdates), разбор команд через OpenAI,
     ответ в чат. Понимает и голосовые сообщения (Telegram voice → OpenAI
     transcriptions, TRANSCRIBE_MODEL). Отвечает ТОЛЬКО ADMIN_CHAT_ID — личный
     секретарь, не публичный бот. Исключение — группа комментариев канала такси: там бот
     только молча убирает спам (bot/moderation.py), отчёт — владельцу.
  2. reminder_loop — раз в REMINDER_CHECK_SECONDS проверяет напоминания в SQLite,
     шлёт наступившие.
  3. morning_brief_loop — раз в SCHEDULER_TICK_SECONDS проверяет, не пора ли
     утренний план (после SECRETARY_DAILY_HOUR, ещё не слали сегодня).
  4. obsidian_sync_loop — раз в сутки (после SECRETARY_OBSIDIAN_HOUR) пишет итог
     дня в Vault/Мета/Секретарь через Google Drive API; без GOOGLE_* секретов
     просто молчит.
  5. project_status_sync_loop — раз в час смотрит папки проектов в Vault; где появились новые
     заметки/записи журнала — пересобирает блок «Сейчас» (Статус/Дальше/Ждём/Готово) и кладёт
     его в хаб (project_status) и обратно в опорную заметку проекта. Раз в сутки — всем.
  6. channel_posts_loop — раз в CHANNEL_POSTS_CHECK_SECONDS публикует в TAXI_CHANNEL
     подошедшие по времени черновики TaxiChat_BY (см. admin/taxi_db.py: channel_posts),
     если владелец их не отменил кнопкой/не поправил реплаем. Второй этап часовых постов
     TaxiChat_BY (2026-09-23) — публикует секретарь, не сам TaxiChat_BY (разовый прогон).
  7. watchdog_loop — раз в 5 минут сверяет heartbeat'ы такси/дронов/обс-синхронизации и пишет
     владельцу, если что-то замолчало (и «снова на связи»). За самим ботом следит админка.

Запуск:
    cd ~/Desktop/spihki
    source bot/secrets.sh
    .venv/bin/python3 bot/secretary.py
"""

from __future__ import annotations

import asyncio
import functools
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db import db  # noqa: E402
from bot import intents  # noqa: E402
from bot import taskops  # noqa: E402  — готово/перенос/повтор: одна логика с ежедневником в Mini App
from bot import moderation  # noqa: E402  — антиспам в комментариях канала такси
from bot import igpost  # noqa: E402  — кнопки Instagram (12.11)
from bot import outreach_talk  # noqa: E402  — кнопки ответа на приглашение BY Taxi (20.10)
from bot import codex_chat  # noqa: E402  — ограниченный серверный Codex для обычных ответов
from bot import media_tools  # noqa: E402  — аудиофайлы и картинки в личном чате
from admin import taxi_db  # noqa: E402  — чат-фолбэк для управления каналами TaxiChat_BY
from admin import health  # noqa: E402  — сторож и «пульс» проектов
from obsidian.drive_client import GoogleAuthError, token_fingerprint  # noqa: E402
from obsidian import project_brief  # noqa: E402  — блок «Сейчас» по проекту

import httpx  # noqa: E402
from openai import OpenAI  # noqa: E402

MINSK_TZ = timezone(timedelta(hours=3))

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
ADMIN_CHAT_ID = os.environ.get("ADMIN_CHAT_ID", "")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
OPENAI_MODEL = os.environ.get("SECRETARY_MODEL", "gpt-6-luna")  # с 2026-09-27 (владелец), было gpt-5-mini в secrets.sh
TRANSCRIBE_MODEL = os.environ.get("SECRETARY_TRANSCRIBE_MODEL", "gpt-4o-mini-transcribe")

GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")
GOOGLE_REFRESH_TOKEN = os.environ.get("GOOGLE_REFRESH_TOKEN", "")
VAULT_PATH = ["Vault", "Мета", "Секретарь"]  # см. obsidian/drive_client.py; claude.md — конвенция подпапок

DAILY_HOUR = int(os.environ.get("SECRETARY_DAILY_HOUR", "7"))
OBSIDIAN_HOUR = int(os.environ.get("SECRETARY_OBSIDIAN_HOUR", "22"))  # когда писать итог дня в Vault
EVENING_HOUR = int(os.environ.get("SECRETARY_EVENING_HOUR", "20"))  # вечерний вопрос «что закрыто, что висит»
PROJECT_STATUS_HOUR = int(os.environ.get("SECRETARY_PROJECT_STATUS_HOUR", "6"))  # обс → SQL, до утреннего плана
POLL_TIMEOUT = 25             # long-polling таймаут на стороне Telegram, секунд
REMINDER_CHECK_SECONDS = 30
SCHEDULER_TICK_SECONDS = 60
CHANNEL_POSTS_CHECK_SECONDS = 30  # как часто проверять очередь публикации TaxiChat_BY

# Публичный канал TaxiChat_BY (2026-09-23, второй этап часовых постов) — тот же @Spihki_bot,
# но публикует уже секретарь (живой процесс), не сам TaxiChat_BY (разовый прогон, не умеет
# ждать 15 минут). Пусто — очередь выключена, посты копятся в channel_posts, но не публикуются
# (тот же выключатель по умолчанию, что и в TaxiChat_BY — TAXI_CHANNEL там должен совпадать).
TAXI_CHANNEL = os.environ.get("TAXI_CHANNEL", "")
CHANNEL_PUBLISH_DELAY_MIN = int(os.environ.get("TAXI_CHANNEL_DELAY_MIN", "10"))  # было 15 (владелец, 2026-09-26)
CHANNEL_PUBLISH_GIVEUP_MIN = 30  # сколько минут повторять неудачную публикацию, прежде чем отменить

# Группа комментариев канала (2026-10-01): id берём у Telegram при старте (linked_chat_id канала),
# TAXI_DISCUSSION_CHAT — ручная подмена. Пусто — модерация выключена.
DISCUSSION_CHAT_ID = os.environ.get("TAXI_DISCUSSION_CHAT", "")

_API = f"https://api.telegram.org/bot{BOT_TOKEN}"

# Публичный адрес админки-хаба (Mini App): кнопка «Открыть ежедневник» под планом дня и списками.
WEBAPP_URL = os.environ.get("SPIHKI_WEBAPP_URL", "https://spihki.tg-studio.xyz").rstrip("/")

# Короткие подсказки модели, что относится к какому направлению (VAULT_DIRECTIONS в
# intents.py — источник истины для самого списка, тут только описания для разбора команд).
_DIRECTION_HINTS = {
    "АТК": "дроны, агродроны, AgroDrone.BY, испытания БЛА",
    "Хозяйство-Любань": "хозяйство, ягоды, звероферма, олени, сено, база отдыха",
    "EFT": "импорт дронов из Китая, растаможка, поставщики",
    "TG-Studio": "студия ботов, клиентские Telegram-боты, LEADTEX",
    "Будни_BY": "вакансии, подработки, канал Будни",
}
_DIRECTIONS_LIST = "|".join(intents.VAULT_DIRECTIONS)
_DIRECTION_HINTS_TEXT = "\n".join(f"- {k}: {v}" for k, v in _DIRECTION_HINTS.items())

# {today} подставляется отдельно в _ask_intent_sync (конкатенацией, не .format) — не
# усложняем экранирование фигурных скобок JSON-примера в f-строке дважды.
INTENT_PROMPT_HEAD = f"""Ты — парсер команд личного секретаря. Собеседник — владелец, единственный
пользователь, обращается обычным текстом. Верни ТОЛЬКО JSON:
{{"action": "add_task|list_tasks|complete_task|reschedule_task|cancel_task|set_reminder|direction_log|direction_status|taxi_channel_add|taxi_channel_list|status_report|chat|help",
 "text": "...", "date": "today|tomorrow|YYYY-MM-DD|null", "time": "HH:MM|null",
 "minutes_from_now": число|null, "direction": "{_DIRECTIONS_LIST}|null",
 "repeat": "daily|weekdays|weekly|monthly|null"}}

Направления (если сообщение про одно из них — подставь "direction", иначе null):
{_DIRECTION_HINTS_TEXT}

Правила по action:
- add_task: "text" — сама задача без даты/времени внутри (они отдельными полями), date/time —
  если сказаны, иначе null. "direction" — если задача явно про одно из направлений, иначе null.
  Повтор: «каждый день» → repeat=daily, «по будням/в будни» → weekdays, «каждую неделю/раз в неделю/
  каждый понедельник» → weekly, «каждый месяц/раз в месяц/каждого 5-го» → monthly; иначе null.
  При повторе "date" — ближайшая подходящая дата (для «каждый понедельник» — ближайший понедельник,
  для «каждого 5-го» — ближайшее 5-е), а слова про повтор в "text" не включай.
- list_tasks: "date" — "today"/"tomorrow"/конкретная дата/null (null = все открытые задачи).
- complete_task / cancel_task / reschedule_task: "text" — как можно точнее исходная
  формулировка задачи, чтобы найти её подстрокой среди уже существующих. Если владелец назвал
  задачу НОМЕРОМ («готово 3», «отмени #5», «перенеси 2 на пятницу») — "text" = только число,
  например "3". Короткое «готово»/«сделал»/«выполнено» + текст или номер — это complete_task.
  У reschedule_task дополнительно новые date/time.
- set_reminder: "text" — что напомнить; date/time — когда, либо "minutes_from_now" для
  «через N минут» (используй только одно — или date/time, или minutes_from_now). Применяй и
  когда просят напомнить про направление — это обычное напоминание, отдельного action нет.
- direction_log: "direction" — обязательно одно из направлений выше; "text" — что произошло/
  что сказали (переписка, факт, событие) — записать в журнал направления, одной фразой по сути.
- direction_status: любой вопрос про направление — статус, что осталось сделать, сроки и т.п.
  "direction" — обязательно; "text" — вопрос владельца как есть, дословно (пригодится для ответа).
  «Напомни, что у нас по X» / «что там по X» БЕЗ времени — это тоже direction_status (владелец
  просит освежить в памяти), а не set_reminder: напоминание — только когда названо время/срок.
- taxi_channel_add: просьба подключить/добавить канал или чат в TaxiChat_BY (мониторинг такси-
  чатов, не путать с направлениями выше). "text" — identifier канала как есть (username без @
  либо то, что сказал владелец), одно слово/ссылка, без лишнего текста вокруг.
- taxi_channel_list: вопрос, какие каналы такси подключены/что мониторится.
- status_report: «как дела», «всё ли работает», «что по проектам/сервисам», «сводка», «что нового».
- help — только если владелец прямо спрашивает, что ты умеешь / просит справку.
- chat — всё остальное, что не команда выше: вопрос, просьба посоветовать или написать текст,
  реплика, благодарность, «ок». Не выдумывай команду там, где владелец просто разговаривает.

Сегодня: """

DIRECTION_QA_PROMPT_TMPL = """Ты помогаешь владельцу по направлению {direction}.
Ниже — справочная заметка из его базы знаний (Obsidian) и/или недавние записи оперативного
журнала. Ответь на его вопрос кратко и по существу, только на основе этих данных, ничего не
выдумывай. Если ответа в данных нет — так и скажи, не сочиняй.

{context}"""

def now_minsk() -> datetime:
    return datetime.now(MINSK_TZ)


async def run_sync(fn, *args):
    """Блокирующий вызов (OpenAI) в пуле потоков, чтобы не стопорить остальные циклы.
    НЕ asyncio.to_thread — его нет в Python 3.8 (iMac, Catalina): на проде каждый
    вызов падал с AttributeError (поймано 2026-09-23 — бот отвечал «что-то пошло не так»,
    статус проектов не обновлялся)."""
    return await asyncio.get_running_loop().run_in_executor(None, functools.partial(fn, *args))


def _openai() -> OpenAI:
    return OpenAI(api_key=OPENAI_API_KEY, base_url=os.environ.get("OPENAI_BASE_URL") or None)


def _completion_kwargs(max_tokens_normal: int, max_tokens_reasoning: int, json_mode: bool) -> dict:
    """gpt-5*/o1/o3/o4* — другой API (max_completion_tokens, temperature фиксирован,
    reasoning_effort='minimal' — иначе сотни токенов на скрытые рассуждения без пользы для
    этих задач). Остальные модели — обычный max_tokens/temperature=0."""
    kwargs = {"model": OPENAI_MODEL}
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    if intents.is_reasoning_model(OPENAI_MODEL):
        kwargs["max_completion_tokens"] = max_tokens_reasoning
        kwargs["reasoning_effort"] = intents.reasoning_effort_for(OPENAI_MODEL)
    else:
        kwargs["temperature"] = 0
        kwargs["max_tokens"] = max_tokens_normal
    return kwargs


def _ask_intent_sync(client: OpenAI, message: str, today) -> dict:
    """Блокирующий вызов OpenAI — в асинхронный код вызывается через run_sync,
    чтобы не стопорить reminder_loop/morning_brief_loop на время запроса."""
    prompt = INTENT_PROMPT_HEAD + f"{today.isoformat()}, {intents.weekday_name(today)} (минская дата)."
    kwargs = _completion_kwargs(300, 500, json_mode=True)
    kwargs["messages"] = [{"role": "system", "content": prompt}, {"role": "user", "content": message}]
    resp = client.chat.completions.create(**kwargs)
    return intents.parse_intent(resp.choices[0].message.content, today)


def _answer_direction_question_sync(client: OpenAI, direction: str, question: str, context: str) -> str:
    """Свободный ответ на вопрос по направлению на основе заметки Vault + журнала — не JSON."""
    try:
        return codex_chat.answer(question, [], f"Направление: {direction}\n{context}")
    except codex_chat.CodexUnavailable:
        return codex_chat.UNAVAILABLE


def _summarize_project_sync(client: OpenAI, context: str) -> str | None:
    """Блок «Сейчас» (Статус/Дальше/Ждём/Готово) по свежим заметкам проекта — см.
    obsidian/project_brief.py. None — ответ не по формату (тогда остаётся прежний блок)."""
    kwargs = _completion_kwargs(700, 1400, json_mode=False)
    kwargs["messages"] = [
        {"role": "system", "content": project_brief.BRIEF_PROMPT},
        {"role": "user", "content": context},
    ]
    resp = client.chat.completions.create(**kwargs)
    return project_brief.normalize_block(resp.choices[0].message.content)


CHAT_PROMPT = """Ты — Spihki, личный секретарь и помощник владельца (Беларусь). Он ведёт несколько проектов:
Будни_BY (вакансии: канал, группа, мини-апп), такси-дайджест и канал «Такси РБ», ДронНовости и
AgroDrone.BY, EFT (импорт дронов из Китая), TG-Studio (боты для клиентов), хозяйство в Любани.

Ответь на сообщение владельца кратко и по делу: обычно 2–6 строк, без вступлений и лишней вежливости.
Если просит написать текст (пост, ответ, сообщение) — дай готовый вариант, а не советы. По-русски.
Важно: сейчас ты только отвечаешь текстом и НИЧЕГО не выполняешь. Не говори, что записал, напомнил
или отправил. Если нужна задача или напоминание — предложи команду («добавь задачу …», «напомни …»).
Не выдумывай факты и цифры о проектах: нет данных — так и скажи (актуальная сводка — команда /status).

{context}"""


def _chat_context(now: datetime) -> str:
    tasks = db.open_tasks()[:10]
    lines = [f"Сейчас: {now:%d.%m.%Y}, {intents.weekday_name(now.date())}, {now:%H:%M} (Минск)."]
    if tasks:
        lines.append("Открытые задачи владельца:\n" + "\n".join(intents.format_task_line(t) for t in tasks))
    return "\n".join(lines)


def _chat_sync(client: OpenAI, message: str, history: list[dict], now: datetime) -> str:
    """Обычный ответ на не-команду. history — недавняя переписка (старые первыми, без текущего
    сообщения); справка бота из неё выкинута — это шум, а не разговор."""
    try:
        return codex_chat.answer(message, history, _chat_context(now))
    except codex_chat.CodexUnavailable:
        return codex_chat.UNAVAILABLE


def _schedule_task_reminder(task_id: int, text: str, due_date: str | None, due_time: str | None,
                            now: datetime) -> str | None:
    return taskops.schedule_reminder(task_id, text, due_date, due_time, now)


def webapp_keyboard(extra_rows: list | None = None) -> dict | None:
    """Кнопка «Открыть ежедневник» — Mini App /tasks (вход по подписи Telegram, код не нужен).
    Без WEBAPP_URL — без кнопки. web_app-кнопки работают только в личном чате — у нас он и есть."""
    rows = list(extra_rows or [])
    if WEBAPP_URL:
        rows.append([{"text": "📋 Открыть ежедневник", "web_app": {"url": WEBAPP_URL + "/tasks"}}])
    return {"inline_keyboard": rows} if rows else None


def _find_task(ref_text: str) -> tuple[dict | None, str | None]:
    """(задача, None) или (None, ответ-пояснение). «3»/«#3» — по номеру, иначе по тексту."""
    num = intents.parse_task_ref(ref_text)
    if num is not None:
        task = db.get_task(num)
        if not task or task["status"] != "open":
            return None, f"Открытой задачи #{num} нет.\n\n" + intents.format_task_list(
                db.open_tasks(), "Открытые задачи")
        return task, None
    candidates = db.find_open_tasks_like(ref_text)
    task, ambiguous = intents.match_single(candidates)
    if ambiguous:
        return None, intents.format_ambiguous(candidates)
    if not task:
        return None, "Не нашёл такую задачу среди открытых.\n\n" + intents.format_task_list(
            db.open_tasks(), "Открытые задачи")
    return task, None


def _finish_task(task: dict, now: datetime) -> str:
    """Закрыть задачу как выполненную. Повторяющаяся сразу порождает следующую (со своим
    напоминанием, если у неё есть время) — единая точка для текстовой команды и кнопки «Готово»."""
    return taskops.finish(task, now)[0]


def act_on_intent(intent: dict, now: datetime) -> tuple[str, dict | None]:
    """(текст ответа, inline-клавиатура или None)."""
    action = intent["action"]

    if action == "add_task":
        if not intent["text"]:
            return "Не понял, что за задача — сформулируй текстом.", None
        repeat = intent.get("repeat")
        tid, due_date, fire_at = taskops.add(intent["text"], intent["date"], intent["time"], repeat,
                                             intent["direction"], now)
        return (intents.format_added(tid, intent["text"], due_date, intent["time"], fire_at, repeat),
                intents.task_keyboard(tid))

    if action == "list_tasks":
        tasks = db.open_tasks(intent["date"])
        return intents.format_task_list(tasks, intents.list_title(intent["date"], now.date())), webapp_keyboard()

    if action in ("complete_task", "cancel_task", "reschedule_task"):
        if not intent["text"]:
            return "Уточни, какую задачу — текстом или номером («готово 3»).", None
        task, problem = _find_task(intent["text"])
        if problem:
            return problem, None
        if action == "complete_task":
            return _finish_task(task, now), None
        if action == "cancel_task":
            taskops.cancel(task)
            return intents.format_cancelled(task), None
        fire_at = taskops.reschedule(task, intent["date"], intent["time"], now)
        out = intents.format_rescheduled(task, intent["date"], intent["time"])
        if fire_at:
            out += f"\n⏰ Напомню {fire_at[5:16].replace('T', ' в ')}"
        return out, intents.task_keyboard(task["id"])

    if action == "set_reminder":
        if not intent["text"]:
            return "Уточни, о чём напомнить.", None
        fire_at = intents.reminder_fire_at(intent["date"], intent["time"], intent["minutes_from_now"], now)
        db.add_reminder(intent["text"], fire_at)
        return intents.format_reminder_set(intent["text"], fire_at), None

    if action == "direction_log":
        if not intent["direction"]:
            return "По какому направлению? Не распознал (" + ", ".join(intents.VAULT_DIRECTIONS) + ").", None
        if not intent["text"]:
            return f"Что записать по {intent['direction']}? Не понял текст.", None
        db.add_direction_entry(intent["direction"], intent["text"], now.isoformat(timespec="seconds"))
        return intents.format_direction_logged(intent["direction"], intent["text"]), None

    if action == "taxi_channel_add":
        identifier = taxi_db.normalize_identifier(intent["text"])
        if not identifier:
            return "Какой канал добавить? Не понял identifier.", None
        if not taxi_db.available():
            return "Не вижу taxidigest.db на этой машине — добавление каналов работает только на iMac.", None
        if taxi_db.add_channel(identifier, None) == "exists":
            return f"🚕 @{identifier} уже подключён — повторно не добавляю.", None
        return intents.format_taxi_channel_added(identifier), None

    if action == "taxi_channel_list":
        if not taxi_db.available():
            return "Не вижу taxidigest.db на этой машине — список каналов доступен только на iMac.", None
        return intents.format_taxi_channels_list(taxi_db.list_channels()), None

    # direction_status обрабатывается отдельно, асинхронно (handle_direction_status) — читает Vault

    return (intents.HELP_TEXT if intent.get("text") == "full" else intents.SHORT_HELP), None


# Направление (шире, чем intents.VAULT_DIRECTIONS — те 5 только для EFT-style Q&A/журнала) →
# (путь к папке от корня Vault, имя опорной/index-заметки). Пустой список папок = заметка лежит
# прямо в корне Vault. Будни_BY — расхождение с описанием в claude.md ("индекс в корне Vault"):
# по факту index лежит внутри своей папки, `Будни_BY/Будни_BY.md`, не в корне — берём как есть,
# не чинили (не наша заметка, не наше дело её переносить без спроса).
PROJECT_NOTES: dict[str, tuple[list[str], str]] = {
    "АТК": ([], "АТК.md"),
    "Хозяйство-Любань": ([], "Хозяйство-Любань.md"),
    "EFT": ([], "EFT.md"),
    "TG-Studio": ([], "TG-Studio.md"),
    "Будни_BY": (["Будни_BY"], "Будни_BY.md"),
    "Такси": ([], "Такси.md"),   # с 2026-10-08 проект BY-TAXI.BY: канал + бот + сайт (раньше — только дайджест)
    "Секретарь": (["Мета"], "Секретарь.md"),
}

# Карточки хаба (блок «Сейчас»): проект → папка, где лежат его заметки (от корня Vault) и что
# исключить. АТК закрыт (владелец, 2026-09-30) — карточки нет, его заметку бот не трогает; вопросы
# «что по АТК» по-прежнему читают заметку через PROJECT_NOTES.
BRIEF_PROJECTS: dict[str, tuple[list[str], tuple]] = {
    "Такси": (["Такси"], ()),   # первым в хабе (HUB_FIRST в db.py)
    "EFT": (["EFT"], ()),
    "Будни_BY": (["Будни_BY"], ()),
    "TG-Studio": (["TG-Studio"], ()),
    "Хозяйство-Любань": (["Хозяйство-Любань"], ()),
    "Секретарь": (["Мета", "Секретарь"], ("итог-дня",)),  # ежедневные итоги самого бота — шум
}
BRIEF_LIVE = {"Будни_BY", "Такси"}          # им в контекст — живые счётчики из пульса
BRIEF_CHECK_EVERY = timedelta(hours=1)     # как часто смотреть, не появились ли новые заметки


# Токен Google умирает (invalid_grant) — чаще всего раз в 7 дней, пока OAuth-приложение в
# Google Cloud в режиме «Testing» (случилось 2026-09-29, через неделю после настройки). Повторять
# бесполезно, а тихо лить ошибки в лог каждую минуту — хуже: владелец не узнаёт. Поэтому: один раз
# пишем ему с инструкцией, помечаем токен мёртвым (по отпечатку) и больше Google не трогаем, пока
# в secrets.sh не появится другой токен — отпечаток сменится, и работа возобновится сама.
GOOGLE_ALERT_TEXT = (
    "🔑 Google закрыл Spihki доступ к Obsidian (Drive): токен недействителен. Обычно так бывает "
    "раз в 7 дней, пока приложение в Google Cloud в режиме «Testing».\n\n"
    "Пока не починено: карточки проектов в хабе не обновляются, итог дня в Vault не пишется, "
    "«что по EFT» отвечает без заметки. Остальное работает.\n\n"
    "Починить, чтобы больше не повторялось (5 минут):\n"
    "1) console.cloud.google.com → APIs & Services → OAuth consent screen → «Publish app» "
    "(статус In production);\n"
    "2) на MacBook в отдельном окне: ssh -L 8765:127.0.0.1:8765 imac — окно не закрывать;\n"
    "3) на iMac: cd ~/spihki && . bot/secrets.sh && .venv/bin/python3 obsidian/drive_auth.py "
    "--write-secrets bot/secrets.sh — ссылку из вывода открыть в браузере на MacBook;\n"
    "4) launchctl kickstart -k gui/$(id -u)/by.spihki.run — и я сам напишу, что доступ вернулся.\n\n"
    "Подробнее — docs/SETUP.md, «Google-токен умер»."
)


def google_blocked() -> bool:
    """True, если текущий токен уже признан мёртвым (новый токен → другой отпечаток → False)."""
    return bool(GOOGLE_REFRESH_TOKEN) and db.get_setting("google_bad_token") == token_fingerprint(GOOGLE_REFRESH_TOKEN)


async def _google_failed(http: httpx.AsyncClient, err: Exception) -> None:
    """Токен мёртв: помечаем и говорим владельцу ОДИН раз (повторно — только после смены токена)."""
    if google_blocked():
        return
    print(f"[!] Google: {err}")
    db.set_setting("google_bad_token", token_fingerprint(GOOGLE_REFRESH_TOKEN))
    await send_message(http, GOOGLE_ALERT_TEXT)


async def _google_recovered(http: httpx.AsyncClient) -> None:
    """Первый удачный обмен после того, как токен был мёртв (его заменили) — сообщаем и снимаем флаг."""
    if db.get_setting("google_bad_token"):
        db.delete_setting("google_bad_token")
        await send_message(http, "✅ Доступ к Google Drive восстановлен — карточки проектов и итог дня "
                                 "в Obsidian снова обновляются.")


_drive_client = None


def _drive():
    """Один DriveClient на процесс — access-токен переиспользуется (сам обновляется по
    истечении, см. DriveClient._ensure_token), а не запрашивается заново на каждую заметку."""
    global _drive_client
    if _drive_client is None:
        from obsidian.drive_client import DriveClient
        _drive_client = DriveClient(GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REFRESH_TOKEN)
    return _drive_client


async def _read_project_note(http: httpx.AsyncClient, direction: str) -> str | None:
    """Опорная/index-заметка проекта (PROJECT_NOTES[direction]) из Vault — best-effort,
    None при любой проблеме (нет доступа, файла нет, GOOGLE_* не настроены, direction не в списке)."""
    if not (GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET and GOOGLE_REFRESH_TOKEN) or google_blocked():
        return None
    entry = PROJECT_NOTES.get(direction)
    if not entry:
        return None
    folder_path, note_name = entry
    try:
        client = _drive()
        folder_id = await client.resolve_path(http, "root", ["Vault"] + folder_path)
        if not folder_id:
            return None
        file_id = await client.find_child(http, folder_id, note_name)
        if not file_id:
            return None
        return await client.download_text(http, file_id)
    except GoogleAuthError as e:
        await _google_failed(http, e)
        return None
    except Exception as e:  # noqa: BLE001
        print(f"[!] чтение {note_name} из Vault: {e}")
        return None


async def handle_direction_status(http: httpx.AsyncClient, oai: OpenAI, direction: str | None,
                                   question: str) -> str:
    """«что по EFT» / любой вопрос по направлению — читает его заметку из Vault + журнал,
    отвечает по существу. Без направления/доступа к Vault/вопроса — просто показывает журнал."""
    if not direction:
        return "По какому направлению? Не распознал (" + ", ".join(intents.VAULT_DIRECTIONS) + ")."
    entries = db.recent_direction_entries(direction)
    vault_text = await _read_project_note(http, direction)
    context = intents.build_direction_context(direction, vault_text, entries)
    if not question:
        out = intents.format_direction_status(direction, entries)
        if google_blocked():  # иначе «ничего не записано» выглядит как «ничего нет», а не «заметку не прочитать»
            out += "\n\n(Заметку из Obsidian сейчас прочитать не могу — токен Google отозван, подробности я уже присылал.)"
        return out
    try:
        return await run_sync(_answer_direction_question_sync, oai, direction, question,
                              context or "В журнале и заметке направления данных нет.")
    except Exception as e:  # noqa: BLE001
        print(f"[!] direction synthesis: {e}")
        return intents.format_direction_status(direction, entries)


async def tg(http: httpx.AsyncClient, method: str, payload: dict) -> dict | None:
    """Вызов Bot API; ответ Telegram или None при сетевой ошибке (в лог)."""
    try:
        r = await http.post(f"{_API}/{method}", json=payload, timeout=20)
        resp = r.json()
        if not resp.get("ok"):
            print(f"[!] {method}: {resp}")
        return resp
    except Exception as e:  # noqa: BLE001
        print(f"[!] {method}: {e}")
        return None


async def send_message(http: httpx.AsyncClient, text: str, markup: dict | None = None) -> bool:
    """True, если все куски дошли. Длинный текст (ответ по направлению, большой список
    задач) режется под лимит Telegram 4096 — иначе sendMessage молча отвечал ошибкой."""
    if not BOT_TOKEN or not ADMIN_CHAT_ID:
        print("[!] BOT_TOKEN/ADMIN_CHAT_ID не заданы — только в лог:\n" + text)
        return False
    ok_all = True
    chunks = intents.chunk_text(text)
    for i, chunk in enumerate(chunks):
        payload = {"chat_id": ADMIN_CHAT_ID, "text": chunk}
        if markup and i == len(chunks) - 1:  # кнопки — под последним куском
            payload["reply_markup"] = markup
        resp = await tg(http, "sendMessage", payload)
        ok_all = ok_all and bool(resp and resp.get("ok"))
    return ok_all


async def send_generated_image(http: httpx.AsyncClient, data: bytes, quality: str) -> bool:
    try:
        response = await http.post(f"{_API}/sendPhoto", data={"chat_id":ADMIN_CHAT_ID,"caption":f"Качество: {quality.upper()}"},
                                   files={"photo":("image.png",data,"image/png")}, timeout=60)
        return bool(response.json().get("ok"))
    except Exception:
        return False


APP_BUTTON_URL = os.environ.get("BYTAXI_APP_URL", "https://t.me/BY_Taxi_Bot?startapp")
DAILY_APP_BUTTON_URL = os.environ.get("BYTAXI_DAILY_APP_URL", APP_BUTTON_URL)
INSTAGRAM_URL = "https://www.instagram.com/by_taxi_by/"


def digest_markup(head: str) -> dict:
    """Кнопки под итогом дня: одна под другой (владелец 17.11)."""
    # 20.11 владелец: «Открыть приложение» — на главную, а не на «Чаты» этого дня (hours_url больше не зовём)
    return {"inline_keyboard": [[{"text": "📱 Открыть приложение", "url": DAILY_APP_BUTTON_URL}],
                                [{"text": "📸 Instagram", "url": INSTAGRAM_URL}]]}


def hours_url(head: str, today=None) -> str:
    """«🚕 Такси РБ · итог дня, 15.10» → ссылка в приложение на «Чаты» этого дня. Даты нет — на сегодня."""
    import re as _re
    from datetime import date as _date
    today = today or _date.today()
    m = _re.search(r"(\d\d)\.(\d\d)(?:\.(\d{4}))?", head or "")
    day = f"{m.group(3) or today.year}-{m.group(2)}-{m.group(1)}" if m else ""
    return APP_BUTTON_URL + "=h" + day


async def publish_channel_post(http: httpx.AsyncClient, row: dict) -> bool | None:
    """row — строка channel_posts (pending). Публикует row['text'] в TAXI_CHANNEL и,
    при успехе, помечает пост опубликованным. Общая точка для кнопки «сейчас» и таймера
    (channel_posts_loop) — публикация нигде больше не дублируется.
    19.11: True — вышел, False — Telegram ответил ошибкой (можно повторить), None — ответа нет
    (сеть): пост мог уйти, повторять нельзя — 19.11 так вышло 9 копий поста про ДТП."""
    if not TAXI_CHANNEL:
        print("[!] TAXI_CHANNEL не задан — публикация в канал невозможна")
        return False
    # без превью: в итоге дня строка «Подписаться: t.me/…» — иначе под постом карточка самого канала
    payload = {"chat_id": TAXI_CHANNEL, "text": row["text"], "link_preview_options": {"is_disabled": True}}
    head = (row["text"] or "").split("\n", 1)[0]
    if "итог дня" in head:   # 14.10 владелец: под итогом дня — кнопка в приложение (при пересылке в чат остаётся)
        # 15.10 владелец: сверху «Смотреть по часам» — «Чаты» в приложении сразу на этот день (startapp=hГГГГ-ММ-ДД, main.js)
        # 31.10 владелец: вместо «Смотреть по часам» — «Открыть приложение» (ссылка та же: Чаты на этот день)
        # 17.11 владелец: рядом кнопка на наш Instagram
        payload["reply_markup"] = digest_markup(head)
    resp = await tg(http, "sendMessage", dict(payload, entities=taxi_db.bold_entities(row["text"])))
    if resp is None:
        return None
    if not resp.get("ok") and "entit" in str((resp or {}).get("description", "")).lower():
        resp = await tg(http, "sendMessage", payload)  # разметку не приняли — лучше без жирного, чем никак
    if resp is None:
        return None
    if resp.get("ok"):
        taxi_db.mark_channel_post_published(row["id"], resp["result"]["message_id"])
        return True
    return False


def publish_next_step(res: bool | None, overdue: bool) -> str:
    """19.11: что делать после попытки публикации. done — вышел; unknown — Telegram не ответил, не повторять,
    отменить и сказать владельцу «проверь канал»; retry — ошибка Telegram, повторить на следующем тике; giveup — срок вышел."""
    if res:
        return "done"
    if res is None:
        return "unknown"
    return "giveup" if overdue else "retry"


async def handle_post_callback(http: httpx.AsyncClient, cq: dict, action: str, post_id: int) -> None:
    """Кнопки «Опубликовать сейчас»/«Отменить» под черновиком TaxiChat_BY. Тот же паттерн
    ответа, что у handle_callback: toast + правка исходного сообщения, без нового в чат."""
    msg = cq.get("message") or {}
    row = taxi_db.get_channel_post(post_id)
    toast, new_text = "Не понял кнопку", None
    if not row:
        toast = "Черновика уже нет"
    elif row["status"] != "pending":
        toast = "Уже обработано"
    elif action == "postdrop":
        taxi_db.cancel_channel_post(post_id)
        toast = "Отменил, в канал не пойдёт"
        new_text = taxi_db.draft_without_timer(row.get("draft_text") or msg.get("text") or "") + "\n\n🗑 Отменено"
    elif action == "postpub":
        ok = await publish_channel_post(http, row)
        if ok is None:   # 19.11: ответа нет — пост мог выйти; второе нажатие дало бы копию
            taxi_db.cancel_channel_post(post_id)
        toast = ("Опубликовано ✅" if ok else
                 "Telegram не ответил — проверь канал, пост мог выйти" if ok is None else "Не получилось — гляну руками")
        if ok is None:
            new_text = taxi_db.draft_without_timer(row.get("draft_text") or msg.get("text") or "") + \
                "\n\n⚠️ Telegram не ответил — проверь канал: пост мог выйти. Повторно не отправляю"
        if ok:
            new_text = taxi_db.draft_without_timer(row.get("draft_text") or msg.get("text") or "") + \
                "\n\n✅ Опубликовано в канал"
        else:  # кнопки оставляем (без reply_markup они бы пропали) — можно нажать ещё раз
            new_text = None
    await tg(http, "answerCallbackQuery", {"callback_query_id": cq["id"], "text": toast})
    if new_text and msg.get("message_id"):
        await tg(http, "editMessageText", {"chat_id": msg["chat"]["id"], "message_id": msg["message_id"],
                                           "text": new_text, "entities": taxi_db.bold_entities(new_text)})


def _spam_check_sync(client: OpenAI, text: str) -> tuple[bool, str]:
    kwargs = _completion_kwargs(60, 300, json_mode=True)
    kwargs["messages"] = [{"role": "system", "content": moderation.SPAM_PROMPT},
                          {"role": "user", "content": text[:2000]}]
    resp = client.chat.completions.create(**kwargs)
    return moderation.parse_spam_verdict(resp.choices[0].message.content)


async def ban_commenter(http: httpx.AsyncClient, user_id: int) -> bool:
    resp = await tg(http, "banChatMember", {"chat_id": DISCUSSION_CHAT_ID, "user_id": user_id,
                                            "revoke_messages": True})
    return bool(resp and resp.get("ok"))


async def moderate_comment(http: httpx.AsyncClient, oai: OpenAI, msg: dict) -> None:
    """Комментарий в группе обсуждения канала: явный спам — сразу, остальное — моделью.
    Удалили — отчёт владельцу с кнопкой «Забанить»; повторно — бан сам. Ошибка модели —
    комментарий остаётся (лучше пропустить спам, чем удалить живого водителя)."""
    if moderation.should_skip(msg, ADMIN_CHAT_ID):
        return
    reason = moderation.hard_spam_reason(msg)
    if not reason:
        text = moderation.message_text(msg)
        if not text.strip():
            return
        try:
            spam, reason = await run_sync(_spam_check_sync, oai, text)
        except Exception as e:  # noqa: BLE001
            print(f"[!] проверка комментария: {e}")
            return
        if not spam:
            return
    frm = msg["from"]
    resp = await tg(http, "deleteMessage", {"chat_id": DISCUSSION_CHAT_ID, "message_id": msg["message_id"]})
    if not (resp and resp.get("ok")):
        return
    key = f"mod_strikes:{frm['id']}"
    strikes = int(db.get_setting(key) or 0) + 1
    db.set_setting(key, str(strikes))
    banned = strikes >= moderation.STRIKES_TO_BAN and await ban_commenter(http, frm["id"])
    markup = None if banned else {"inline_keyboard": [[{"text": "🚫 Забанить", "callback_data": f"modban:{frm['id']}"}]]}
    await send_message(http, moderation.report_text(frm, moderation.message_text(msg), reason, banned), markup)


async def _moderate_safe(http: httpx.AsyncClient, oai: OpenAI, msg: dict) -> None:
    try:
        await moderate_comment(http, oai, msg)
    except Exception as e:  # noqa: BLE001
        print(f"[!] модерация: {e}")


async def resolve_discussion_chat(http: httpx.AsyncClient) -> None:
    """Группа комментариев = linked_chat_id канала такси. Спрашиваем при старте, чтобы не
    держать id в secrets.sh: сменит владелец группу — подхватится после перезапуска."""
    global DISCUSSION_CHAT_ID
    if DISCUSSION_CHAT_ID or not TAXI_CHANNEL:
        return
    resp = await tg(http, "getChat", {"chat_id": TAXI_CHANNEL})
    linked = ((resp or {}).get("result") or {}).get("linked_chat_id")
    if linked:
        DISCUSSION_CHAT_ID = str(linked)
        print(f"Модерация комментариев: группа {DISCUSSION_CHAT_ID}")


async def handle_callback(http: httpx.AsyncClient, cq: dict) -> None:
    """Нажатие inline-кнопки: готово/отменить задачу, отложить/закрыть напоминание.
    Ответ — всплывашкой (answerCallbackQuery) + правкой исходного сообщения, без нового
    сообщения в чат: кнопки не плодят переписку."""
    msg = cq.get("message") or {}
    parsed = intents.parse_callback(cq.get("data"))
    toast, new_text = "Не понял кнопку", None
    now = now_minsk()
    if parsed:
        action, obj_id, arg = parsed
        if action in ("postpub", "postdrop"):
            await handle_post_callback(http, cq, action, obj_id)
            return
        if action == "igp":      # 12.11: Instagram — сообщение с фото, правим подпись, а не текст
            toast, done = igpost.choose(obj_id, arg)
            await tg(http, "answerCallbackQuery", {"callback_query_id": cq["id"], "text": toast})
            if done and msg.get("message_id"):
                await tg(http, "editMessageCaption", {"chat_id": msg["chat"]["id"], "message_id": msg["message_id"],
                                                      "caption": ((msg.get("caption") or "") + "\n\n" + done)[-1024:]})
            return
        if action == "modban":
            ok = await ban_commenter(http, obj_id)
            toast = "Забанен 🚫" if ok else "Не получилось забанить"
            if ok:
                new_text = (msg.get("text") or "") + "\n\n🚫 Забанен"
        elif action in ("done", "cancel"):
            task = db.get_task(obj_id)
            if not task:
                toast = "Задачи уже нет"
            elif task["status"] != "open":
                toast = "Уже закрыта"
            elif action == "done":
                toast, new_text = "Готово ✅", _finish_task(task, now)
            else:
                taskops.cancel(task)
                toast, new_text = "Отменил", intents.format_cancelled(task)
        elif action == "snooze":
            rem = db.get_reminder(obj_id)
            fire_at = intents.snooze_fire_at(arg, now)
            if rem and fire_at:
                db.add_reminder(rem["text"], fire_at, rem.get("task_id"))
                when = fire_at[5:16].replace("T", " в ")
                toast = f"Напомню {when}"
                new_text = f"⏰ {rem['text']}\n\n↪️ Отложил до {when}"
        elif action == "ok":
            toast = "👌"
            new_text = (msg.get("text") or "") + "\n\n👌"
        elif action == "krd":
            toast, done = outreach_talk.kraft_choose(obj_id, int(arg) if arg.isdigit() else -1)
            if done:
                new_text = (msg.get("text") or "") + "\n\n" + done
        elif action == "orp":
            toast, done = outreach_talk.choose(obj_id, int(arg) if arg.isdigit() else -1)
            if done:
                new_text = (msg.get("text") or "") + "\n\n" + done
    await tg(http, "answerCallbackQuery", {"callback_query_id": cq["id"], "text": toast})
    if new_text and msg.get("message_id"):
        # без reply_markup — кнопки убираются, повторно нажать уже нечего
        await tg(http, "editMessageText", {"chat_id": msg["chat"]["id"], "message_id": msg["message_id"],
                                           "text": new_text})


async def download_telegram_file(http: httpx.AsyncClient, file_id: str) -> bytes:
    r = await http.get(f"{_API}/getFile", params={"file_id": file_id}, timeout=20)
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"getFile: {data}")
    file_path = data["result"]["file_path"]
    content = bytearray()
    async with http.stream("GET",f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file_path}",timeout=60) as r2:
        r2.raise_for_status()
        async for part in r2.aiter_bytes():
            content.extend(part)
            if len(content)>media_tools.MAX_AUDIO:
                raise ValueError("audio too large")
    return bytes(content)


def _transcribe_sync(client: OpenAI, audio_bytes: bytes, name: str = "voice.ogg", mime: str = "audio/ogg") -> str:
    """Блокирующий вызов OpenAI — вызывается через run_sync, как и _ask_intent_sync."""
    resp = client.audio.transcriptions.create(
        model=TRANSCRIBE_MODEL, file=(name, audio_bytes, mime),
    )
    return resp.text.strip()


async def get_updates(http: httpx.AsyncClient, offset: int | None) -> list[dict]:
    params = {"timeout": POLL_TIMEOUT}
    if offset is not None:
        params["offset"] = offset
    try:
        r = await http.get(f"{_API}/getUpdates", params=params, timeout=POLL_TIMEOUT + 10)
        resp = r.json()
        if not resp.get("ok"):
            print(f"[!] getUpdates: {resp}")
            return []
        return resp.get("result", [])
    except httpx.TimeoutException:
        return []
    except Exception as e:  # noqa: BLE001
        print(f"[!] getUpdates: {e}")
        return []


async def poll_loop(http: httpx.AsyncClient, oai: OpenAI) -> None:
    saved = db.get_setting("last_update_id")
    offset = int(saved) + 1 if saved else None
    while True:
        updates = await get_updates(http, offset)
        for upd in updates:
            offset = upd["update_id"] + 1
            db.set_setting("last_update_id", str(upd["update_id"]))  # сразу — иначе битое сообщение зациклит всех

            # edited_message намеренно не обрабатываем: правка опечатки в «добавь задачу …»
            # выполняла команду второй раз (дубль задачи/напоминания).
            cq = upd.get("callback_query")
            if cq:
                if str((cq.get("from") or {}).get("id")) == str(ADMIN_CHAT_ID):
                    try:
                        await handle_callback(http, cq)
                    except Exception as e:  # noqa: BLE001
                        print(f"[!] кнопка: {e}")
                continue

            # комментарии канала такси: и новые, и правленые (спамер может дописать ссылку потом);
            # отдельной задачей — проверка моделью не должна задерживать ответы владельцу
            cm = upd.get("message") or upd.get("edited_message")
            if cm and DISCUSSION_CHAT_ID and str(cm["chat"]["id"]) == str(DISCUSSION_CHAT_ID):
                asyncio.ensure_future(_moderate_safe(http, oai, cm))
                continue

            msg = upd.get("message")
            if not msg:
                continue
            chat_id = str(msg["chat"]["id"])
            if (chat_id != str(ADMIN_CHAT_ID) or msg["chat"].get("type") != "private"
                    or str((msg.get("from") or {}).get("id")) != str(ADMIN_CHAT_ID)):
                print(f"[!] сообщение не от ADMIN_CHAT_ID (chat_id={chat_id}) — игнорирую")
                continue

            attachment = media_tools.audio_file(msg)
            if attachment:
                item, filename, mime = attachment
                if (item.get("file_size") or 0)>media_tools.MAX_AUDIO:
                    await send_message(http,"Аудиофайл больше 20 МБ. Раздели его на части до 20 МБ.")
                    continue
                await send_message(http,"🎧 Расшифровываю аудиофайл…")
                try:
                    audio = await download_telegram_file(http,item["file_id"])
                    transcript = await run_sync(_transcribe_sync,oai,audio,filename,mime)
                    if not transcript:
                        await send_message(http,"Не удалось разобрать речь в аудиофайле.")
                        continue
                    try:
                        cleaned = await run_sync(media_tools.clean_transcript,oai,OPENAI_MODEL,transcript)
                    except Exception:
                        cleaned = "Не удалось очистить текст; исходная расшифровка:\n\n"+transcript
                    await send_message(http,cleaned)
                except Exception as e:
                    print(f"[!] аудиофайл: {type(e).__name__}")
                    await send_message(http,"Не получилось распознать аудиофайл. Попробуй MP3, M4A, WAV или OGG.")
                continue

            rt = (msg.get("reply_to_message") or {}).get("text") or ""
            if "#r" in rt and msg.get("text"):     # 20.10: свой ответ на приглашение BY Taxi — ответом на карточку
                try:
                    ans = outreach_talk.custom(rt, msg["text"])
                except Exception as e:  # noqa: BLE001
                    ans = f"Не получилось записать ответ: {type(e).__name__}"
                if ans:
                    await send_message(http, ans)
                    continue

            if "voice" in msg:
                try:
                    audio = await download_telegram_file(http, msg["voice"]["file_id"])
                    text = await run_sync(_transcribe_sync, oai, audio)
                except Exception as e:  # noqa: BLE001
                    print(f"[!] транскрибация голосового: {e}")
                    await send_message(http, "Не смог распознать голосовое — попробуй текстом.")
                    continue
                if not text:
                    await send_message(http, "Не расслышал — попробуй ещё раз или текстом.")
                    continue
            elif "text" in msg:
                text = msg["text"]
            elif msg.get("caption"):
                text = msg["caption"]  # фото/файл с подписью: подпись — это и есть сообщение
            elif any(k in msg for k in ("photo", "document", "video", "video_note", "audio", "sticker", "animation")):
                # раньше молча игнорировалось — выглядело как «бот завис»; вложения пока не разбираем
                await send_message(http, "Вложения (фото, файлы, стикеры) пока не разбираю — напиши словами "
                                         "или голосовым, что с этим сделать.")
                continue
            else:
                continue  # служебные события чата и т.п.

            # Реплай на черновик TaxiChat_BY = правка текста перед публикацией — перехватываем
            # ДО разбора команд (иначе реплай уйдёт в OpenAI как обычное сообщение/задача).
            reply_to = msg.get("reply_to_message") or {}
            pending = None
            if reply_to.get("message_id") and taxi_db.available():
                try:
                    # чужая база (прогон TaxiChat_BY может держать её занятой) — сбой здесь не
                    # должен ронять poll_loop: он вне общего try, а gather завершил бы весь процесс
                    pending = taxi_db.find_pending_post_by_draft_message(reply_to["message_id"])
                except Exception as e:  # noqa: BLE001
                    print(f"[!] поиск черновика по реплаю: {e}")
            if pending:
                try:
                    delay = taxi_db.channel_delay_min(CHANNEL_PUBLISH_DELAY_MIN)  # как в пульте такси
                    updated = taxi_db.update_channel_post_text(pending["id"], text, delay)
                except Exception as e:  # noqa: BLE001
                    print(f"[!] правка черновика: {e}")
                    updated, delay = False, CHANNEL_PUBLISH_DELAY_MIN
                reply = (f"✏️ Текст обновлён, уйдёт в канал через {delay} мин, если не отменишь."
                         if updated else "Не успел: черновик уже опубликован или отменён.")
                db.log_message("in", text)
                db.log_message("out", reply)
                await send_message(http, reply)
                continue

            image = media_tools.image_request(text)
            if image is not None:
                prompt, quality = image
                if not prompt:
                    await send_message(http,"Что нарисовать? Напиши /image и описание картинки.")
                    continue
                if len(prompt)>4000:
                    await send_message(http,"Описание слишком длинное (максимум 4000 символов).")
                    continue
                await send_message(http,f"🎨 Создаю изображение, качество {quality.upper()}…")
                try:
                    data = await run_sync(media_tools.generate_image,prompt,quality)
                    if not await send_generated_image(http,data,quality):
                        await send_message(http,"Картинка создана, но Telegram не принял её. Попробуй ещё раз.")
                except Exception as e:
                    print(f"[!] генерация изображения: {type(e).__name__}")
                    await send_message(http,"Не получилось создать картинку. Попробуй позже.")
                continue

            db.log_message("in", text)
            try:
                today = now_minsk().date()
                markup = None
                intent = intents.parse_slash_command(text, today)  # /today и т.п. — без OpenAI
                if intent is None:
                    await tg(http, "sendChatAction", {"chat_id": ADMIN_CHAT_ID, "action": "typing"})
                    intent = await run_sync(_ask_intent_sync, oai, text, today)
                if intent["action"] == "direction_status":
                    reply = await handle_direction_status(http, oai, intent["direction"], intent["text"] or text)
                elif intent["action"] == "status_report":
                    reply = await run_sync(health.build_pulse_text)
                elif intent["action"] == "chat":
                    await tg(http, "sendChatAction", {"chat_id": ADMIN_CHAT_ID, "action": "typing"})
                    # текущее «in» уже в журнале — из контекста его убираем (оно идёт отдельным сообщением)
                    reply = await run_sync(_chat_sync, oai, text, db.recent_messages(21)[:-1], now_minsk())
                else:
                    reply, markup = act_on_intent(intent, now_minsk())
            except Exception as e:  # noqa: BLE001 — один сбой не должен уронить живой процесс
                print(f"[!] обработка сообщения: {e}")
                reply, markup = "Что-то пошло не так при обработке — попробуй ещё раз или переформулируй.", None
            db.log_message("out", reply)
            await send_message(http, reply, markup)

        # Безусловно, не только "if updates" — иначе в тишине (владелец не пишет часами) heartbeat
        # не двигается и процесс выглядит мёртвым для health-виджета админки, хотя жив (просто
        # long-polling вернул пустой ответ по таймауту). Пишем каждый цикл (~POLL_TIMEOUT).
        db.heartbeat("secretary_poll", json.dumps({"last_update_id": offset}, ensure_ascii=False))


async def reminder_loop(http: httpx.AsyncClient) -> None:
    while True:
        await asyncio.sleep(REMINDER_CHECK_SECONDS)
        try:
            now_iso = now_minsk().isoformat(timespec="seconds")
            for r in db.due_reminders(now_iso):
                # помечаем только если реально дошло — иначе при сбое сети напоминание терялось
                if await send_message(http, f"⏰ {r['text']}",
                                      intents.reminder_keyboard(r["id"], r.get("task_id"))):
                    db.mark_reminder_sent(r["id"])
        except Exception as e:  # noqa: BLE001
            print(f"[!] reminder_loop: {e}")


async def morning_brief_loop(http: httpx.AsyncClient) -> None:
    while True:
        await asyncio.sleep(SCHEDULER_TICK_SECONDS)
        try:
            now = now_minsk()
            if not intents.daily_due(now, db.get_setting("last_brief_date"), DAILY_HOUR):
                continue
            if db.get_setting("brief_off") == "1":  # 18.10 владелец: «убери пока план» — день отмечаем, не шлём
                db.set_setting("last_brief_date", now.date().isoformat())
                continue
            today_str = now.date().isoformat()
            today_tasks = db.open_tasks(today_str)
            overdue = [t for t in db.open_tasks() if t.get("due_date") and t["due_date"] < today_str]
            try:  # сводка по проектам — приложение к плану; без неё (сбой источника) план всё равно уходит
                pulse = await asyncio.wait_for(run_sync(health.build_pulse_text, "📊 Проекты и сервисы"), 40)
            except Exception as e:  # noqa: BLE001
                print(f"[!] пульс для утреннего плана: {e}")
                pulse = None
            brief = intents.format_morning_brief(today_tasks, overdue, now.strftime("%d.%m.%Y"),
                                                 db.pending_reminders_on(today_str), pulse,
                                                 goal=current_goal_line(now), today=now.date())
            if not await send_message(http, brief, webapp_keyboard()):
                await asyncio.sleep(600)  # не дошло — повтор через 10 мин (обрыв ответа ≠ не дошло: не слать каждую минуту)
                continue
            db.set_setting("last_brief_date", today_str)
            db.heartbeat("secretary_brief", json.dumps({"date": today_str}, ensure_ascii=False))
        except Exception as e:  # noqa: BLE001
            print(f"[!] morning_brief_loop: {e}")


def current_goal_line(now: datetime) -> str | None:
    """Цель владельца — из settings: goal_text, goal_end (ГГГГ-ММ-ДД).
    Меняется записью в settings, не кодом; нет ключей — строки в плане нет."""
    return intents.goal_line({"text": db.get_setting("goal_text"), "end": db.get_setting("goal_end")}, now.date())


async def evening_check_loop(http: httpx.AsyncClient) -> None:
    """Вечером (после EVENING_HOUR, раз в сутки) — «что закрыто, что висит». Это «спрашивать за
    задачи»: Claude Code между сессиями сам написать не может, поэтому вопрос задаёт бот. Пока в
    ежедневнике нет ни открытых, ни закрытых за сегодня задач — молчит (день отмечаем, чтобы не
    пытаться каждую минуту)."""
    while True:
        await asyncio.sleep(SCHEDULER_TICK_SECONDS)
        try:
            now = now_minsk()
            if not intents.daily_due(now, db.get_setting("last_evening_date"), EVENING_HOUR):
                continue
            if db.get_setting("evening_off") == "1":  # 18.10 владелец: «убери пока план» — день отмечаем, не шлём
                db.set_setting("last_evening_date", now.date().isoformat())
                continue
            today = now.date()
            today_str = today.isoformat()
            open_now = [t for t in db.open_tasks() if t.get("due_date") and t["due_date"] <= today_str]
            done_today = db.tasks_completed_on(today_str)
            if open_now or done_today:
                week_done = sum(len(db.tasks_completed_on((today - timedelta(days=i)).isoformat())) for i in range(7))
                text = intents.format_evening_check(open_now, done_today, today, current_goal_line(now), week_done)
                if not await send_message(http, text, webapp_keyboard()):
                    await asyncio.sleep(600)  # не дошло — повтор через 10 мин, а не каждую минуту (18.10: пришло трижды)
                    continue
            db.set_setting("last_evening_date", today_str)
            db.heartbeat("secretary_evening", json.dumps({"date": today_str, "open": len(open_now)}, ensure_ascii=False))
        except Exception as e:  # noqa: BLE001
            print(f"[!] evening_check_loop: {e}")


async def obsidian_sync_loop(http: httpx.AsyncClient) -> None:
    """Раз в сутки (после OBSIDIAN_HOUR) — итог дня в Vault/Мета. Необязательная фича:
    без GOOGLE_* секретов просто молчит, остальному боту не мешает (см. docs/STATUS.md —
    на iMac Catalina, официальный клиент Google Drive не встаёт, поэтому свой REST-клиент)."""
    if not (GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET and GOOGLE_REFRESH_TOKEN):
        print("[i] GOOGLE_* не заданы — зеркало в Obsidian выключено (obsidian/drive_auth.py для настройки)")
        return

    from obsidian.daily_note import build_daily_note

    client = _drive()
    while True:
        await asyncio.sleep(SCHEDULER_TICK_SECONDS)
        try:
            now = now_minsk()
            if google_blocked() or not intents.daily_due(now, db.get_setting("last_obsidian_sync_date"), OBSIDIAN_HOUR):
                continue
            today_str = now.date().isoformat()
            filename, content = build_daily_note(
                today_str, db.tasks_completed_on(today_str), db.tasks_created_on(today_str),
                db.open_tasks(today_str),
            )
            folder_id = await client.resolve_path(http, "root", VAULT_PATH)
            if not folder_id:
                print(f"[!] не нашёл папку в Google Drive: {'/'.join(VAULT_PATH)}")
                continue
            await client.upsert_file(http, folder_id, filename, content)
            db.set_setting("last_obsidian_sync_date", today_str)
            print(f"[i] обс: записал {filename}")
            await _google_recovered(http)
        except GoogleAuthError as e:
            await _google_failed(http, e)
        except Exception as e:  # noqa: BLE001
            print(f"[!] obsidian_sync_loop: {e}")


async def _brief_one(http: httpx.AsyncClient, oai: OpenAI, direction: str, force: bool, now: datetime,
                     live: str | None) -> str:
    """Блок «Сейчас» одного проекта: 'updated' | 'same' (источники не менялись) | 'bad' (ответ
    модели не по формату — остаётся прежний) | 'missing' (нет папки/заметки в Vault)."""
    client = _drive()
    idx_folder, idx_name = PROJECT_NOTES[direction]
    src_path, exclude = BRIEF_PROJECTS[direction]
    idx_folder_id = await client.resolve_path(http, "root", ["Vault"] + idx_folder)
    idx_id = await client.find_child(http, idx_folder_id, idx_name) if idx_folder_id else None
    src_id = await client.resolve_path(http, "root", ["Vault"] + src_path)
    if not idx_id and not src_id:
        return "missing"
    index_text = await client.download_text(http, idx_id) if idx_id else ""
    files = [f for f in (await client.list_tree(http, src_id) if src_id else []) if f["name"] != idx_name]
    recent = project_brief.pick_recent(files, now.date(), exclude)
    journal = db.recent_direction_entries(direction) if direction in intents.VAULT_DIRECTIONS else []
    # опорная — по СОДЕРЖИМОМУ без нашего блока, а не по дате изменения: иначе своя же запись
    # блока в заметку меняла бы отпечаток, и модель звалась бы каждый час впустую
    idx_hash = project_brief.content_hash(index_text)
    fp = project_brief.fingerprint(idx_hash, recent, journal[0]["id"] if journal else None)
    if not force and fp == db.get_setting("brief_fp:" + direction) and db.get_project_status(direction):
        return "same"
    notes = [(f, await client.download_text(http, f["id"])) for f in recent]
    context = project_brief.build_context(direction, index_text, notes, journal[::-1],
                                          live if direction in BRIEF_LIVE else None, now.date())
    block = await run_sync(_summarize_project_sync, oai, context)
    if not block:
        print(f"[!] блок «Сейчас» {direction}: ответ модели не по формату — оставляю прежний")
        return "bad"
    db.set_project_status(direction, block, now.isoformat(timespec="seconds"))
    if idx_id:
        fresh = await client.download_text(http, idx_id)  # перечитать прямо перед записью: вдруг правили
        if project_brief.block_of(fresh) != block:
            await client.update_file(http, idx_id, project_brief.replace_now_block(fresh, block, now.date()))
    db.set_setting("brief_fp:" + direction, fp)
    return "updated"


def brief_daily_done(results: dict) -> bool:
    """19.11: суточная пересборка считается сделанной, если прочитан хоть один проект. Раньше требовали «без
    ошибок» — заметка EFT отдавала 403, и все проекты пересобирались моделью КАЖДУЮ минуту (~2400 вызовов GPT
    в день с 19.10). Проект с ошибкой не сохраняет отпечаток и сам повторяется на часовой проверке."""
    return any(r in ("updated", "same") for r in results.values())


async def project_status_sync_loop(http: httpx.AsyncClient, oai: OpenAI) -> None:
    """Обс → блок «Сейчас» → хаб и обратно в опорную заметку. Раз в час: у каких проектов появились
    или изменились заметки/записи журнала — тем пересобираем блок (модель зовётся только тогда).
    Раз в сутки (после PROJECT_STATUS_HOUR) и по кнопке «Обновить сейчас» — всем. Без GOOGLE_* молчит."""
    if not (GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET and GOOGLE_REFRESH_TOKEN):
        print("[i] GOOGLE_* не заданы — синхронизация статуса проектов выключена")
        return

    next_check = None
    while True:
        await asyncio.sleep(SCHEDULER_TICK_SECONDS)
        try:
            now = now_minsk()
            forced = db.get_setting("project_status_force") == "1"  # кнопка «Обновить сейчас» в админке
            daily = intents.daily_due(now, db.get_setting("last_project_status_date"), PROJECT_STATUS_HOUR)
            if forced:
                db.delete_setting("project_status_force")
            elif google_blocked():
                continue  # токен мёртв — владельцу уже написали; ждём смены токена, Google не долбим
            elif not daily and next_check and now < next_check:
                continue
            next_check = now + BRIEF_CHECK_EVERY
            force = forced or daily
            try:
                live = await asyncio.wait_for(run_sync(health.build_pulse_text, "Счётчики"), 40)
            except Exception:  # noqa: BLE001 — без счётчиков блоки всё равно собираются
                live = None
            results = {}
            for direction in BRIEF_PROJECTS:
                try:
                    results[direction] = await _brief_one(http, oai, direction, force, now, live)
                except GoogleAuthError:
                    raise
                except Exception as e:  # noqa: BLE001 — один проект не валит остальные
                    results[direction] = "error"
                    print(f"[!] блок «Сейчас» {direction}: {e}")
            db.delete_project_status_except(list(BRIEF_PROJECTS))  # закрытые (АТК) убираем из хаба
            ok = [d for d, r in results.items() if r in ("updated", "same")]
            if not ok:
                print(f"[!] блоки «Сейчас»: ни один проект не прочитан — {results}")
                continue
            if daily and brief_daily_done(results):
                db.set_setting("last_project_status_date", now.strftime("%Y-%m-%d"))
            db.heartbeat("secretary_project_status", json.dumps(results, ensure_ascii=False))
            changed = [d for d, r in results.items() if r == "updated"]
            if changed:
                print(f"[i] блок «Сейчас» обновлён: {', '.join(changed)}")
            await _google_recovered(http)
        except GoogleAuthError as e:
            await _google_failed(http, e)
        except Exception as e:  # noqa: BLE001
            print(f"[!] project_status_sync_loop: {e}")


async def channel_posts_loop(http: httpx.AsyncClient) -> None:
    """Публикует в TAXI_CHANNEL посты TaxiChat_BY, чьи 15 минут истекли и которые владелец не
    отменил кнопкой/не поправил реплаем. Молчит, если TAXI_CHANNEL не задан или база
    taxidigest.db недоступна (др. машина разработки) — тот же паттерн, что admin/taxi_db уже
    использует для health-виджета."""
    while True:
        await asyncio.sleep(CHANNEL_POSTS_CHECK_SECONDS)
        if not TAXI_CHANNEL or not taxi_db.available():
            continue
        try:
            due = taxi_db.due_channel_posts()
            for row in due:
                ok = await publish_channel_post(http, row)
                # ошибка Telegram — повторяем на следующем тике до CHANNEL_PUBLISH_GIVEUP_MIN минут после срока;
                # 19.11: ответа нет вовсе — не повторяем (пост мог выйти), отменяем и говорим владельцу проверить канал
                step = publish_next_step(ok, intents.publish_overdue(row["publish_at"], datetime.now(timezone.utc),
                                                                     CHANNEL_PUBLISH_GIVEUP_MIN))
                if step == "retry":
                    continue
                if step in ("giveup", "unknown"):
                    taxi_db.cancel_channel_post(row["id"])
                if step == "unknown" and not row.get("draft_message_id"):
                    await send_message(http, "⚠️ Пост в канал: Telegram не ответил — проверь канал, пост мог выйти. "
                                             "Повторно не отправляю.\n\n" + (row["text"] or "")[:300])
                if row.get("draft_message_id"):
                    note = ("\n\n✅ Опубликовано в канал автоматически" if ok else
                            "\n\n⚠️ Telegram не ответил — проверь канал: пост мог выйти. Повторно не отправляю" if ok is None else
                            f"\n\n⚠️ Не смог опубликовать за {CHANNEL_PUBLISH_GIVEUP_MIN} мин — отменил, гляну руками")
                    final = taxi_db.draft_without_timer(row.get("draft_text") or row["text"]) + note
                    await tg(http, "editMessageText", {"chat_id": ADMIN_CHAT_ID,
                                                        "message_id": row["draft_message_id"],
                                                        "text": final, "entities": taxi_db.bold_entities(final)})
            if due:
                db.heartbeat("channel_posts", json.dumps({"published": sum(1 for r in due)}, ensure_ascii=False))
        except Exception as e:  # noqa: BLE001 — один сбойный тик не должен уронить живой процесс
            print(f"[!] channel_posts_loop: {e}")


# За чем следит бот (админка следит за самим ботом). Будни_BY — у них свой watchdog в API.
WATCHDOG_EVERY_SECONDS = 300
WATCHED = {("Такси", "digest"), ("Дроны", "dronenews"), ("Секретарь", "secretary_project_status")}


async def watchdog_loop(http: httpx.AsyncClient) -> None:
    """Раз в 5 минут — health.evaluate по heartbeat'ам; тревога/«снова на связи» уходят владельцу.
    Состояние (сколько замеров подряд плохо, когда писали) живёт в settings — рестарт бота
    (деплой) не приводит к повторной тревоге про давно известную проблему."""
    import copy
    await asyncio.sleep(180)  # дать всем воркерам отметиться после общего рестарта
    while True:
        try:
            items = await run_sync(health.collect)
            watched = set(WATCHED)
            if google_blocked():  # про это уже пришло отдельное сообщение с инструкцией — не дублируем
                watched.discard(("Секретарь", "secretary_project_status"))
            state = json.loads(db.get_setting("watchdog_bot") or "{}")
            work = copy.deepcopy(state)
            msgs = health.evaluate(items, watched, work, time.time())
            sent = [await send_message(http, m) for m in msgs]
            if all(sent):  # не доставили — состояние не двигаем, повторим на следующем круге
                db.set_setting("watchdog_bot", json.dumps(work))
            db.heartbeat("secretary_watchdog", json.dumps({"alerts": len(msgs)}, ensure_ascii=False))
        except Exception as e:  # noqa: BLE001 — сторож не должен падать
            print(f"[!] watchdog_loop: {e}")
        await asyncio.sleep(WATCHDOG_EVERY_SECONDS)


async def main() -> None:
    db.ensure_schema()
    if not BOT_TOKEN or not ADMIN_CHAT_ID:
        sys.exit("Не заданы BOT_TOKEN/ADMIN_CHAT_ID — сделай `source secrets.sh`")
    if not OPENAI_API_KEY:
        sys.exit("Не задан OPENAI_API_KEY — сделай `source secrets.sh`")

    oai = _openai()
    async with httpx.AsyncClient() as http:
        print("Секретарь запущен.")
        # меню команд в Telegram (кнопка «/» у поля ввода) — best-effort
        await tg(http, "setMyCommands", {"commands": [
            {"command": c, "description": d} for c, d in intents.BOT_COMMANDS]})
        await resolve_discussion_chat(http)
        await asyncio.gather(
            poll_loop(http, oai),
            reminder_loop(http),
            morning_brief_loop(http),
            evening_check_loop(http),
            obsidian_sync_loop(http),
            project_status_sync_loop(http, oai),
            channel_posts_loop(http),
            watchdog_loop(http),
        )


if __name__ == "__main__":
    asyncio.run(main())
