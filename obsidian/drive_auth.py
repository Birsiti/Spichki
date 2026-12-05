# изменено 2026-09-30 20:20
"""
Разовая авторизация Google Drive API (OAuth, Desktop app) — получает
refresh_token, который дальше используется секретарём без повторного входа.

Нужны GOOGLE_CLIENT_ID/GOOGLE_CLIENT_SECRET (Google Cloud Console → APIs &
Services → Credentials → OAuth client ID → Desktop app — см. docs/SETUP.md).

Запускать НА ТОЙ ЖЕ МАШИНЕ, где будет открываться браузер для подтверждения
(проще всего — на рабочем Маке, не на iMac по ssh): скрипт поднимает локальный
сервер на 127.0.0.1 и ждёт редирект от Google.

Запуск:
    cd ~/Desktop/spihki
    export GOOGLE_CLIENT_ID="..." GOOGLE_CLIENT_SECRET="..."
    .venv/bin/python3 obsidian/drive_auth.py

В конце напечатает строку — её нужно вписать в secrets.sh (локально или на
iMac, куда секретарь реально ходит за токеном).

Два режима для случая «токен умер» (Google: invalid_grant, обычно раз в 7 дней, пока
приложение в Google Cloud в режиме Testing — см. docs/SETUP.md):

    --check                      проверить, жив ли текущий GOOGLE_REFRESH_TOKEN (ничего не меняет)
    --write-secrets bot/secrets.sh   после входа САМ заменить строку GOOGLE_REFRESH_TOKEN в
                                     secrets.sh (копия рядом: secrets.sh.bak-ГГГГММДД) — токен
                                     не печатается и не проходит через чат

Запуск прямо на iMac (браузер на MacBook): в другом окне `ssh -L 8765:127.0.0.1:8765 imac`,
на iMac — `cd ~/spihki && . bot/secrets.sh && .venv/bin/python3 obsidian/drive_auth.py
--write-secrets bot/secrets.sh`, ссылку из вывода открыть на MacBook.
"""

from __future__ import annotations

import http.server
import os
import re
import shutil
import sys
import time
import urllib.parse
import webbrowser

import httpx

CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")
PORT = int(os.environ.get("GOOGLE_OAUTH_PORT", "8765"))
REDIRECT_URI = f"http://127.0.0.1:{PORT}"
SCOPE = "https://www.googleapis.com/auth/drive"

_code: dict[str, str] = {}


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 — имя метода задаёт http.server
        params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        if "code" in params:
            _code["value"] = params["code"][0]
            self.wfile.write("<h1>Готово, можно закрыть вкладку.</h1>".encode("utf-8"))
        else:
            self.wfile.write("<h1>Не получил code — что-то пошло не так.</h1>".encode("utf-8"))

    def log_message(self, *args):  # не засорять stdout служебными логами http.server
        pass


def check_current_token() -> None:
    """--check: жив ли GOOGLE_REFRESH_TOKEN из окружения. Код выхода 0 — жив, 1 — мёртв."""
    refresh = os.environ.get("GOOGLE_REFRESH_TOKEN", "")
    if not (CLIENT_ID and CLIENT_SECRET and refresh):
        sys.exit("Не заданы GOOGLE_CLIENT_ID/GOOGLE_CLIENT_SECRET/GOOGLE_REFRESH_TOKEN (source bot/secrets.sh)")
    data = httpx.post("https://oauth2.googleapis.com/token", data={
        "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
        "refresh_token": refresh, "grant_type": "refresh_token"}).json()
    if "access_token" in data:
        print("Токен жив.")
        return
    print(f"Токен не работает: {data.get('error')} — {data.get('error_description', '')}")
    sys.exit(1)


def write_token_to_secrets(path: str, refresh_token: str) -> None:
    """Заменяет (или добавляет) строку export GOOGLE_REFRESH_TOKEN=... в secrets.sh, копию кладёт рядом."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    shutil.copy2(path, f"{path}.bak-{time.strftime('%Y%m%d')}")
    line = f'export GOOGLE_REFRESH_TOKEN="{refresh_token}"'
    pattern = re.compile(r"^\s*export\s+GOOGLE_REFRESH_TOKEN=.*$", re.MULTILINE)
    if pattern.search(text):
        text = pattern.sub(lambda m: line, text, count=1)
    else:
        text = text.rstrip("\n") + "\n" + line + "\n"
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def main() -> None:
    if "--check" in sys.argv:
        return check_current_token()
    secrets_path = None
    if "--write-secrets" in sys.argv:
        i = sys.argv.index("--write-secrets")
        secrets_path = sys.argv[i + 1] if i + 1 < len(sys.argv) else "bot/secrets.sh"
        if not os.path.isfile(secrets_path):
            sys.exit(f"Не нашёл {secrets_path}")
    if not CLIENT_ID or not CLIENT_SECRET:
        sys.exit("Не заданы GOOGLE_CLIENT_ID/GOOGLE_CLIENT_SECRET (см. docstring)")

    params = {
        "client_id": CLIENT_ID, "redirect_uri": REDIRECT_URI, "response_type": "code",
        "scope": SCOPE, "access_type": "offline", "prompt": "consent",
    }
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(params)
    print(f"\nОткрой в браузере (на этой же машине) и подтверди доступ:\n{url}\n")
    try:
        webbrowser.open(url)
    except Exception:  # noqa: BLE001 — не критично, ссылка напечатана выше
        pass

    server = http.server.HTTPServer(("127.0.0.1", PORT), _Handler)
    print("Жду подтверждения в браузере…")
    server.handle_request()  # блокирует до одного запроса — редиректа от Google с ?code=
    server.server_close()

    if "value" not in _code:
        sys.exit("Не получил code от Google — попробуй ещё раз.")

    resp = httpx.post("https://oauth2.googleapis.com/token", data={
        "code": _code["value"], "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
        "redirect_uri": REDIRECT_URI, "grant_type": "authorization_code",
    })
    data = resp.json()
    if "refresh_token" not in data:
        sys.exit(f"Не получил refresh_token: {data}")

    if secrets_path:
        write_token_to_secrets(secrets_path, data["refresh_token"])
        print(f"\nГотово: новый GOOGLE_REFRESH_TOKEN записан в {secrets_path} "
              f"(копия — {secrets_path}.bak-{time.strftime('%Y%m%d')}). Осталось перезапустить сервисы.")
        return
    print("\nГотово. Впиши в bot/secrets.sh (на iMac, где реально работает секретарь):")
    print(f'export GOOGLE_CLIENT_ID="{CLIENT_ID}"')
    print(f'export GOOGLE_CLIENT_SECRET="{CLIENT_SECRET}"')
    print(f'export GOOGLE_REFRESH_TOKEN="{data["refresh_token"]}"')


if __name__ == "__main__":
    main()
