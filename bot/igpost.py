# изменено 2026-11-12 23:15
"""Кнопки «Опубликовать / Пропустить» под черновиком Instagram BY Taxi (12.11, владелец: «делай так»).

Черновик (фото + подпись, кнопки igp:<№>:1|0) присылает ~/arenda-bot/server/instagram.py.
Здесь только записываем решение в arenda.ig_posts (база Будни, BUDNI_DATABASE_URL); публикует сам instagram.py
при следующем заходе (раз в 5 минут) и пишет ссылку на пост.
"""
from __future__ import annotations

import os

import psycopg


def _db():
    return psycopg.connect(os.environ["BUDNI_DATABASE_URL"], autocommit=True)


def choose(no: int, arg: str) -> tuple[str, str | None]:
    """arg '1' — опубликовать, '0' — пропустить, '2' — другое фото на обложку. → (всплывашка, строка под черновиком или None)."""
    with _db() as c:
        r = c.execute("SELECT status FROM arenda.ig_posts WHERE no = %s", (no,)).fetchone()
        if not r:
            return "Черновика уже нет", None
        if r[0] != "proposed":
            return "Уже обработано", None
        if arg == "2":   # 12.11: «Другое фото на обложку» — следующее фото объявления, черновик пришлём заново
            c.execute("INSERT INTO arenda.ig_cover (no, idx) VALUES (%s, 1) ON CONFLICT (no) DO UPDATE SET idx = arenda.ig_cover.idx + 1", (no,))
            c.execute("UPDATE arenda.ig_posts SET status = 'recover' WHERE no = %s AND status = 'proposed'", (no,))
            return "Пришлю с другим фото", "🔄 Пришлю с другим фото на обложке"
        if arg == "1":
            c.execute("UPDATE arenda.ig_posts SET status = 'approved', decided_at = now() WHERE no = %s AND status = 'proposed'", (no,))
            return "Опубликую в течение 5 минут", "⏳ Публикую в Instagram"
        c.execute("UPDATE arenda.ig_posts SET status = 'skipped', decided_at = now() WHERE no = %s AND status = 'proposed'", (no,))
        return "Пропускаю", "⏭ Пропущено"
