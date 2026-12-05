-- изменено 2026-09-30 21:40
-- ============================================================
-- Secretary (@Spihki_bot) — личный секретарь + ежедневник владельца.
-- SQLite, тот же стиль, что у TaxiChat_BY (settings/heartbeats, идемпотентные
-- upsert'ы) — один пользователь, не веб-сервис, база создаётся сама при
-- первом запуске: db.ensure_schema().
-- ============================================================

-- задачи ежедневника
CREATE TABLE IF NOT EXISTS tasks (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    text         TEXT NOT NULL,
    due_date     TEXT,                        -- YYYY-MM-DD, минская дата; NULL = без даты
    due_time     TEXT,                         -- HH:MM, минское время; NULL = без времени
    status       TEXT NOT NULL DEFAULT 'open', -- open | done | cancelled
    direction    TEXT,                         -- будни / дроны / eft / хозяйство / studio / NULL = общее
    created_at   TEXT NOT NULL DEFAULT (datetime('now')),
    completed_at TEXT,
    repeat       TEXT                          -- NULL | daily | weekdays | weekly | monthly (db.ensure_schema догоняет старые базы)
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks (status);
CREATE INDEX IF NOT EXISTS idx_tasks_due_date ON tasks (due_date);

-- разовые напоминания — не обязательно привязаны к задаче
CREATE TABLE IF NOT EXISTS reminders (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id  INTEGER REFERENCES tasks(id) ON DELETE CASCADE,
    text     TEXT NOT NULL,
    fire_at  TEXT NOT NULL,   -- ISO 8601, минское время с offset (+03)
    sent     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_reminders_pending ON reminders (sent, fire_at);

-- журнал входящих сообщений от владельца — на случай отладки промпта (по
-- аналогии с raw_messages у TaxiChat), плюс что бот на это ответил
CREATE TABLE IF NOT EXISTS messages_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    direction   TEXT NOT NULL,  -- in | out
    text        TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ручной журнал по направлениям (bot/intents.py VAULT_DIRECTIONS — АТК, Хозяйство-Любань,
-- EFT, TG-Studio, Будни_BY) — не мониторинг, владелец сам диктует записи боту
-- ("запиши по EFT: ..."), напоминания идут через обычные reminders (set_reminder),
-- отдельной логики для них не нужно
CREATE TABLE IF NOT EXISTS direction_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    direction  TEXT NOT NULL,  -- ключ из VAULT_DIRECTIONS, напр. "EFT"
    text       TEXT NOT NULL,
    created_at TEXT NOT NULL   -- ISO 8601, минское время — передаётся явно, не datetime('now')
);
CREATE INDEX IF NOT EXISTS idx_direction_log_direction ON direction_log (direction);

-- сводка статуса проектов для будущей HTML-админки. Обс → SQL: раз в сутки Spihki сам читает
-- опорные заметки проектов (bot/secretary.py PROJECT_NOTES) и резюмирует "сделано"/"надо" —
-- одним снимком, без истории правок (не интересует построчный дифф). SQL → обс идёт в обратную
-- сторону НЕ перезаписью этой таблицы, а новой заметкой в Vault (direction_log уже это умеет) —
-- когда что-то меняют через будущую HTML-админку.
CREATE TABLE IF NOT EXISTS project_status (
    direction   TEXT PRIMARY KEY,  -- ключ из PROJECT_NOTES
    summary     TEXT NOT NULL,     -- короткое "Сделано: ... / Надо: ..." от OpenAI
    updated_at  TEXT NOT NULL      -- ISO 8601, минское время — когда обновлено
);

-- last_update_id (Telegram getUpdates offset), дата последнего утреннего плана и т.п.
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS heartbeats (
    worker  TEXT PRIMARY KEY,
    beat_at TEXT NOT NULL,
    detail  TEXT
);
