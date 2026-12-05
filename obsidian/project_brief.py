# изменено 2026-09-30 22:30
"""
Spihki — блок «Сейчас» по проекту: собирается САМ, без участия человека (владелец, 2026-09-30:
«надо, чтобы автоматом обновлялось, а не через тебя»).

Раз в час бот смотрит папку проекта в Vault; если появились/изменились заметки или записи
журнала — модель пересобирает короткий блок (Статус / Дальше / Ждём / Готово) по свежим
заметкам, он показывается в хабе и записывается в опорную заметку проекта между метками
NOW_START…NOW_END (остальной текст заметки не трогается). Раз в сутки — пересборка всех.

Здесь только чистая логика (без сети): выбор свежих заметок, отпечаток источников, промпт,
проверка ответа модели, вставка блока в заметку. Тестируется в tests/run.py.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date, timedelta

NOW_START = "<!-- spihki:сейчас — блок обновляет бот сам, правки вручную перезапишутся -->"
NOW_END = "<!-- /spihki:сейчас -->"
_NOW_RE = re.compile(r"<!-- spihki:сейчас.*?-->.*?<!-- /spihki:сейчас -->\n?", re.S)
_DATE_PREFIX = re.compile(r"^(\d{4}-\d{2}-\d{2})_")

RECENT_DAYS = 30      # «свежие» заметки — за последний месяц
MIN_NOTES = 3         # даже если месяц тихий — дать модели хотя бы последние N
MAX_NOTES = 8
NOTE_CHARS = 3500     # на одну свежую заметку
INDEX_CHARS = 6000

BRIEF_PROMPT = """Ты ведёшь блок «Сейчас» в карточке проекта в личном хабе владельца. Он должен за
5 секунд понять: в каком состоянии проект, что делать дальше, чего ждём. Источники ниже:
опорная заметка, свежие заметки (новые сверху, с датами), журнал, живые счётчики.

Ответь строго в этом формате — markdown, ничего до и после:
**Статус:** <до 12 слов: состояние проекта прямо сейчас>

**Дальше:**
- <конкретное действие, начинается с глагола, до 14 слов>

**Ждём:**
- <чего/от кого, с датой или контактом, если есть>

**Готово:**
- <результат с цифрой или датой, до 14 слов>

Количество: «Дальше» 1–4 пункта (важное и срочное первым), «Ждём» 0–3, «Готово» 0–3.

Правила:
- Читает сам владелец: «Дальше» — его задачи («позвонить…», «решить…»), не «запросить у владельца».
- Только факты из источников. Не выдумывай ни шагов, ни цифр.
- Нет свежих заметок — главный источник «Дальше» это «Открытые вопросы» опорной заметки.
- Свежие заметки важнее старых; если свежая заметка закрыла вопрос — его нет в «Дальше».
- Срок с конкретной датой из «Открытых вопросов» опорной заметки (продлить до 31.12, подать до …)
  обязательно попадает в «Дальше» с этой датой, ближайший срок — первым.
- «Ждём» — только ответ или событие от конкретного человека/организации, которое уже запрошено.
  Условия и требования («нужен ИП») — не «Ждём». Нечего ждать — раздела нет.
- «Готово» — только результаты за последние 30 дней. Старше — не пиши раздел вообще.
- Запрещено: описывать структуру заметок/папок/правил («разложено по направлениям», «собраны
  заметки», «установлено правило»); оценки и эмоции («понравилось», «удобно»); общие слова
  («продолжать развивать», «следить», «понаблюдать», «оценить», «при необходимости», «рассмотреть
  возможность», «удобно ли»); технические детали разработки (число тестов, имена файлов, «проверено
  в обеих темах»); пункты-заглушки («нет данных», «не указано») — просто не пиши раздел;
  повторять одно и то же в разных разделах.
- Суммы, даты, имена, контакты — сохраняй.
- Если за последние 30 дней нет ни одной датированной заметки — «Статус: без движения с <дата самой
  свежей датированной заметки>» (дата из заголовка «Заметка ГГГГ-ММ-ДД», не из «изменена»), а в
  «Дальше» — открытые хвосты со сроками."""


def is_dated(name: str) -> bool:
    return bool(_DATE_PREFIX.match(name or ""))


def note_day(name: str, modified: str | None) -> str:
    """Дата заметки: из имени (YYYY-MM-DD_…), иначе дата изменения файла. Имя надёжнее:
    массовое переименование/пересохранение меняет modifiedTime у старых заметок."""
    m = _DATE_PREFIX.match(name or "")
    return m.group(1) if m else (modified or "")[:10]


def pick_recent(files: list[dict], today: date, exclude: tuple = ()) -> list[dict]:
    """files — [{name, modifiedTime, path?, id?}] (.md из папки проекта, без опорной). Свежие
    за RECENT_DAYS, новые первыми; тихий месяц — всё равно MIN_NOTES последних; не больше MAX_NOTES."""
    items = [dict(f, day=note_day(f["name"], f.get("modifiedTime"))) for f in files
             if f["name"].endswith(".md") and not any(x in f["name"] for x in exclude)]
    items.sort(key=lambda f: (f["day"], f["name"]), reverse=True)
    since = (today - timedelta(days=RECENT_DAYS)).isoformat()
    recent = [f for f in items if f["day"] >= since]
    if len(recent) < MIN_NOTES:
        recent = items[:MIN_NOTES]
    return recent[:MAX_NOTES]


def fingerprint(index_modified: str | None, recent: list[dict], journal_last_id: int | None) -> str:
    """Изменилось ли хоть что-то в источниках с прошлой сборки — тогда и только тогда зовём модель."""
    raw = "|".join([index_modified or ""] + [f"{f['name']}@{f.get('modifiedTime', '')}" for f in recent]
                   + [str(journal_last_id or 0)])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def strip_now_block(text: str) -> str:
    """Опорная заметка без нашего же прошлого блока — иначе модель пересказывает сама себя
    и устаревшие пункты живут вечно."""
    return _NOW_RE.sub("", text or "")


def content_hash(note: str) -> str:
    """Отпечаток опорной заметки БЕЗ нашего блока и без разницы в пробелах/пустых строках —
    своя же вставка блока не должна считаться «заметка изменилась»."""
    body = re.sub(r"\s+", " ", strip_now_block(note or "")).strip()
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def build_context(direction: str, index_text: str | None, notes: list[tuple[dict, str]],
                  journal: list[dict], live: str | None, today: date) -> str:
    parts = [f"Проект: {direction}. Сегодня: {today.isoformat()}."]
    if index_text:
        parts.append("=== Опорная заметка ===\n" + strip_now_block(index_text).strip()[:INDEX_CHARS])
    for meta, body in notes:
        head = (f"Заметка {meta['day']}" if is_dated(meta["name"])
                else f"Опорная карточка без даты (файл изменён {meta['day']})")
        parts.append(f"=== {head} · {meta['name']} ===\n" + (body or "").strip()[:NOTE_CHARS])
    if journal:
        parts.append("=== Журнал (владелец диктовал боту) ===\n" +
                     "\n".join(f"{e['created_at'][:10]} — {e['text']}" for e in journal))
    if live:
        parts.append("=== Живые счётчики (сейчас) ===\n" + live)
    return "\n\n".join(parts)


_FILLER_RE = re.compile(r"^(нет\b|данные не|не указан|не выявлен|отсутству|пока нет|—|-)", re.I)
_SECTION_RE = re.compile(r"^\*\*(Статус|Дальше|Ждём|Готово):\*\*\s*(.*)$")


def normalize_block(raw: str | None) -> str | None:
    """Ответ модели → чистый блок или None (не похоже на формат — лучше оставить старый блок,
    чем показать мусор). Убирает ```-обёртки, лишние пустые строки, пункты сверх лимитов."""
    if not raw:
        return None
    text = raw.strip()
    text = re.sub(r"^```\w*\n|\n```$", "", text).strip()
    limits = {"Дальше": 4, "Ждём": 3, "Готово": 3}
    out, section, counts, status = [], None, {}, None
    for line in text.splitlines():
        line = line.rstrip()
        m = _SECTION_RE.match(line.strip())
        if m:
            section = m.group(1)
            if section == "Статус":
                status = m.group(2).strip()
                if status:
                    out.append(f"**Статус:** {status}")
            else:
                if out:
                    out.append("")
                out.append(f"**{section}:**")
            continue
        s = line.strip()
        if s.startswith(("- ", "• ", "* ")) and section in limits:
            if _FILLER_RE.match(s[2:].strip()):
                continue
            counts[section] = counts.get(section, 0) + 1
            if counts[section] <= limits[section]:
                out.append("- " + s[2:].strip())
    if not status or not counts.get("Дальше"):
        return None
    # раздел без пунктов (модель написала «Ждём:» и ничего) — убрать заголовок
    cleaned, i = [], 0
    while i < len(out):
        if out[i].startswith("**") and out[i].endswith(":**") and (i + 1 >= len(out) or not out[i + 1].startswith("- ")):
            i += 1
            continue
        cleaned.append(out[i])
        i += 1
    return "\n".join(cleaned).replace("\n\n\n", "\n\n").strip()


def replace_now_block(note: str, block: str, day: date) -> str:
    """Вставить/заменить блок в опорной заметке. Есть метки — меняем только между ними; нет —
    ставим сразу после первого заголовка «# …» (или в начало после frontmatter)."""
    section = f"{NOW_START}\n## Сейчас (на {day:%d.%m.%Y})\n\n{block.strip()}\n{NOW_END}\n"
    if _NOW_RE.search(note):
        return _NOW_RE.sub(lambda _m: section, note, count=1)
    lines = note.split("\n")
    at = None
    for i, line in enumerate(lines):
        if line.startswith("# "):
            at = i + 1
            break
    if at is None:  # без заголовка — после frontmatter
        at = 0
        if lines and lines[0].strip() == "---":
            for i in range(1, len(lines)):
                if lines[i].strip() == "---":
                    at = i + 1
                    break
    return "\n".join(lines[:at] + ["", section.rstrip("\n"), ""] + lines[at:]).replace("\n\n\n\n", "\n\n")


def block_of(note: str) -> str | None:
    """Текущий блок из заметки (без меток и заголовка) — чтобы не перезаписывать файл без изменений."""
    m = _NOW_RE.search(note or "")
    if not m:
        return None
    body = m.group(0).split("\n")
    return "\n".join(l for l in body[1:] if not l.startswith(("<!--", "## Сейчас"))).strip()
