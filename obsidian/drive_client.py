# изменено 2026-09-30 21:30
"""
Spihki — тонкий клиент Google Drive API v3 (REST напрямую через httpx, без
google-api-python-client — меньше зависимостей, тот же принцип, что и у
остального проекта). Только то, что нужно для записи ежедневного итога в
Obsidian Vault: найти папку по цепочке имён, найти/создать/обновить файл в ней.

Нужен этот путь, а не официальный клиент Google Drive for Desktop — на iMac
macOS Catalina 10.15, актуальный клиент требует macOS 13+ (см. docs/STATUS.md).
"""

from __future__ import annotations

import hashlib
import json
import time

import httpx

_TOKEN_URL = "https://oauth2.googleapis.com/token"
_API = "https://www.googleapis.com/drive/v3"
_UPLOAD_API = "https://www.googleapis.com/upload/drive/v3"


class GoogleAuthError(RuntimeError):
    """Google отозвал/просрочил refresh-токен (invalid_grant) или отклонил клиента. Это не
    сбой сети: повторять бесполезно, нужен новый токен (obsidian/drive_auth.py). Отдельный
    класс — чтобы секретарь один раз сказал об этом владельцу, а не долбил Google каждую минуту."""


# Ответы token-endpoint, после которых повтор бессмыслен (токен мёртв, а не «попробуй позже»).
_DEAD_TOKEN_ERRORS = {"invalid_grant", "invalid_client", "unauthorized_client"}


def token_fingerprint(token: str) -> str:
    """Короткий отпечаток токена — чтобы помнить «этот токен мёртв» и не хранить сам токен."""
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()[:12]


def _escape(name: str) -> str:
    return name.replace("'", "\\'")


class DriveClient:
    def __init__(self, client_id: str, client_secret: str, refresh_token: str):
        self._client_id = client_id
        self._client_secret = client_secret
        self._refresh_token = refresh_token
        self._access_token: str | None = None
        self._expires_at = 0.0

    async def _ensure_token(self, http: httpx.AsyncClient) -> str:
        # access-токен Google живёт ~1 час. Раньше кэшировался навсегда: DriveClient в
        # obsidian_sync_loop создаётся один раз на процесс, и со второго дня работы без
        # рестарта каждый запрос падал бы с 401. Обновляем заранее, за минуту до истечения.
        if self._access_token and time.monotonic() < self._expires_at:
            return self._access_token
        r = await http.post(_TOKEN_URL, data={
            "client_id": self._client_id, "client_secret": self._client_secret,
            "refresh_token": self._refresh_token, "grant_type": "refresh_token",
        })
        data = r.json()
        if "access_token" not in data:
            if data.get("error") in _DEAD_TOKEN_ERRORS:
                raise GoogleAuthError(f"токен Google недействителен: {data}")
            raise RuntimeError(f"не смог обновить токен Google: {data}")
        self._access_token = data["access_token"]
        self._expires_at = time.monotonic() + int(data.get("expires_in", 3600)) - 60
        return self._access_token

    async def _headers(self, http: httpx.AsyncClient) -> dict:
        return {"Authorization": f"Bearer {await self._ensure_token(http)}"}

    async def find_child(self, http: httpx.AsyncClient, parent_id: str, name: str,
                          folder: bool = False) -> str | None:
        """ID первого файла/папки с именем `name` внутри `parent_id`, или None."""
        mime = " and mimeType='application/vnd.google-apps.folder'" if folder else ""
        q = f"'{parent_id}' in parents and name='{_escape(name)}' and trashed=false{mime}"
        r = await http.get(f"{_API}/files", params={"q": q, "fields": "files(id,name)"},
                            headers=await self._headers(http))
        r.raise_for_status()
        files = r.json().get("files", [])
        return files[0]["id"] if files else None

    async def download_text(self, http: httpx.AsyncClient, file_id: str) -> str:
        """Содержимое текстового файла (например .md) как строку."""
        r = await http.get(f"{_API}/files/{file_id}", params={"alt": "media"},
                            headers=await self._headers(http))
        r.raise_for_status()
        return r.text

    async def resolve_path(self, http: httpx.AsyncClient, root_id: str, names: list[str]) -> str | None:
        """root_id → пройти по цепочке имён папок → id последней. None, если путь не найден.
        root_id можно передать строку "root" — спецалиас Drive API для "Мой диск"."""
        current = root_id
        for name in names:
            nxt = await self.find_child(http, current, name, folder=True)
            if not nxt:
                return None
            current = nxt
        return current

    async def list_tree(self, http: httpx.AsyncClient, folder_id: str, max_depth: int = 3) -> list[dict]:
        """Все .md внутри папки (с подпапками до max_depth): [{id, name, modifiedTime, path}].
        Для блока «Сейчас»: какие заметки проекта свежие. Drive не умеет «рекурсивно» одним
        запросом — обходим папки по очереди (у проекта их единицы)."""
        out, queue = [], [(folder_id, "", 0)]
        while queue:
            fid, prefix, depth = queue.pop(0)
            token = None
            while True:
                params = {"q": f"'{fid}' in parents and trashed=false", "pageSize": 200,
                          "fields": "nextPageToken, files(id,name,mimeType,modifiedTime)"}
                if token:
                    params["pageToken"] = token
                r = await http.get(f"{_API}/files", params=params, headers=await self._headers(http))
                r.raise_for_status()
                data = r.json()
                for f in data.get("files", []):
                    if f["mimeType"] == "application/vnd.google-apps.folder":
                        if depth + 1 < max_depth:
                            queue.append((f["id"], prefix + f["name"] + "/", depth + 1))
                    elif f["name"].endswith(".md"):
                        out.append({"id": f["id"], "name": f["name"], "modifiedTime": f.get("modifiedTime", ""),
                                    "path": prefix + f["name"]})
                token = data.get("nextPageToken")
                if not token:
                    break
        return out

    async def modified_time(self, http: httpx.AsyncClient, file_id: str) -> str:
        r = await http.get(f"{_API}/files/{file_id}", params={"fields": "modifiedTime"},
                            headers=await self._headers(http))
        r.raise_for_status()
        return r.json().get("modifiedTime", "")

    async def update_file(self, http: httpx.AsyncClient, file_id: str, content: str) -> None:
        """Перезаписать содержимое существующего .md (тип не меняется, остаётся text/markdown)."""
        r = await http.patch(
            f"{_UPLOAD_API}/files/{file_id}", params={"uploadType": "media"},
            content=content.encode("utf-8"),
            headers={**await self._headers(http), "Content-Type": "text/markdown; charset=utf-8"},
        )
        r.raise_for_status()

    async def upsert_file(self, http: httpx.AsyncClient, parent_id: str, name: str, content: str) -> str:
        """Создаёт файл `name` в `parent_id`, или обновляет содержимое, если уже есть.
        mimeType='text/markdown' явно — чтобы Drive не молча конвертировал в Google Docs."""
        existing = await self.find_child(http, parent_id, name)
        headers = await self._headers(http)
        if existing:
            r = await http.patch(
                f"{_UPLOAD_API}/files/{existing}", params={"uploadType": "media"},
                content=content.encode("utf-8"),
                headers={**headers, "Content-Type": "text/markdown; charset=utf-8"},
            )
            r.raise_for_status()
            return existing
        metadata = {"name": name, "parents": [parent_id], "mimeType": "text/markdown"}
        files = {
            "metadata": (None, json.dumps(metadata), "application/json; charset=UTF-8"),
            "file": (name, content.encode("utf-8"), "text/markdown"),
        }
        r = await http.post(f"{_UPLOAD_API}/files", params={"uploadType": "multipart"},
                             files=files, headers=headers)
        r.raise_for_status()
        return r.json()["id"]
