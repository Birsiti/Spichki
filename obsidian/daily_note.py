# изменено 2026-09-22 21:00
"""
Spihki — заметка-итог дня для Obsidian Vault. Чистая логика (без сети) —
собирает markdown по конвенциям Vault (frontmatter, wikilinks), тестируется
в tests/run.py. Соответствует формату dated-заметок скилла obsidian-vault-handoff
(project: Мета/Секретарь, тэги в одну строку, без тега handoff).
"""

from __future__ import annotations


def _line(t: dict) -> str:
    suffix = f" (на {t['due_date']})" if t.get("due_date") else ""
    return f"- {t['text']}{suffix}"


def build_daily_note(date_str: str, done: list[dict], added: list[dict], open_tasks: list[dict]) -> tuple[str, str]:
    """(имя файла, содержимое .md). date_str — YYYY-MM-DD."""
    filename = f"{date_str}_Секретарь-итог-дня.md"
    lines = [
        "---",
        f"date: {date_str}",
        "project: Мета/Секретарь",
        "tags: [секретарь, ежедневник, итог-дня]",
        "---",
        "",
        f"# Секретарь — итог дня {date_str}",
        "",
    ]
    if done:
        lines.append("## Сделано")
        lines += [_line(t) for t in done]
        lines.append("")
    if added:
        lines.append("## Добавлено")
        lines += [_line(t) for t in added]
        lines.append("")
    if open_tasks:
        lines.append("## Осталось открытым")
        lines += [_line(t) for t in open_tasks]
        lines.append("")
    if not (done or added or open_tasks):
        lines.append("Без изменений — задач не было.")
        lines.append("")
    lines.append("[[Spihki_bot]]")
    content = "\n".join(lines).rstrip("\n") + "\n"
    return filename, content
