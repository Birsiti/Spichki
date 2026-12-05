# Spichki

Личный помощник в Telegram и веб-пульт для задач, напоминаний и проектных
сводок. Бот запускается из `bot/secretary.py`, веб-пульт — через
Uvicorn с `admin.app:app`. Клиентские страницы находятся в `admin/static/`.
Бот и пульт разделяют локальную SQLite со схемой из `db/schema.sql`.

## Среда

Рабочая версия Python — 3.12. Зависимости описаны в `requirements.txt`.
Параметры интеграций задаются в окружении. Для существующего формата
конфигурации есть шаблон `bot/secrets.sh.example`. SQLite, рабочие
конфигурации, логи и данные пользователей хранятся вне Git.

Telegram, OpenAI, Google Drive, соседние SQLite, PostgreSQL и сервисы
TG-Central подключаются отдельно. Веб-страница `/central` использует
адаптер Matches. Диалог Codex в боте использует диспетчер TG-Central.
Реестр SIM принимает номера из переменных `SPIHKI_SIM_*_PHONE`.
Путь к сессии TG-Studio можно задать через `SPIHKI_STUDIO_READER_SESSION`
относительно домашнего каталога.

## Локальная проверка

```sh
sh deploy/check-linux.sh
node tests/test_taxi_dashboard.js
```

Smoke-тест использует временный HOME и SQLite, проверяет доступность
веб-страниц и отказ в доступе к защищённым API без авторизации.
`tests/test_arenda_verified_parity.py` — отдельная интеграционная проверка
с внешним проектом и PostgreSQL. Выполнять её только с тестовой БД.
