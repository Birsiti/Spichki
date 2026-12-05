"""Narrow HTTPS bridge to the owner-only loopback TG-Central gateway."""
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request as UpstreamRequest, build_opener

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

router = APIRouter()
BASE = "http://127.0.0.1:8766/matches/v1/"
PROJECT = r"(?:by-taxi|budni|zveroferma|tg-studio|tg-assistant|tg-central)"
ID = r"[0-9a-f]{32}"
READ = re.compile(r"(?:projects|projects/" + PROJECT + r"/(?:search|dialogs|tasks|dialogs/" + ID + r"/messages|tasks/" + ID + r"))\Z")
WRITE = re.compile(r"(?:session|projects/" + PROJECT + r"/dialogs(?:/" + ID + r"/messages)?)\Z")
AUTH = re.compile(r"Bearer [A-Za-z0-9_-]{43}\Z")
KEY = re.compile(r"[A-Za-z0-9_-]{16,80}\Z")
MAX_BODY = 128 * 1024
MAX_RESPONSE = 4 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fail(status, code):
    return JSONResponse({"error": code}, status_code=status, headers={"Cache-Control": "no-store"})


def forward(url, method, headers, body):
    opener = build_opener(ProxyHandler({}), NoRedirect())
    req = UpstreamRequest(url, method=method, headers=headers, data=body)
    try:
        upstream = opener.open(req, timeout=7)
    except HTTPError as exc:
        upstream = exc
    except (OSError, URLError):
        return fail(503, "gateway_unavailable")
    with upstream:
        if upstream.status not in (200, 201, 202, 400, 401, 404, 408, 409, 413, 415, 429, 500, 503):
            return fail(502, "gateway_unavailable")
        content = upstream.read(MAX_RESPONSE + 1)
        if len(content) > MAX_RESPONSE or upstream.headers.get_content_type() != "application/json":
            return fail(502, "gateway_unavailable")
        response_headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
        if upstream.status == 429:
            response_headers["Retry-After"] = "60"
        return Response(content, status_code=upstream.status, media_type="application/json", headers=response_headers)


@router.api_route("/matches/v1/{path:path}", methods=["GET", "POST"], include_in_schema=False)
async def proxy(path: str, request: Request):
    method = request.method
    if not (READ if method == "GET" else WRITE).fullmatch(path):
        return fail(404, "not_found")
    headers = {"Accept": "application/json"}
    if path != "session":
        credential = request.headers.get("authorization", "")
        if not AUTH.fullmatch(credential):
            return fail(401, "unauthorized")
        headers["Authorization"] = credential
    query = request.query_params.multi_items()
    allowed = {"q", "limit"} if path.endswith("/search") else {"limit", "offset"}
    if method == "POST" and query or any(k not in allowed or len(v) > 400 for k, v in query) or len({k for k, v in query}) != len(query):
        return fail(400, "invalid_query")
    body = None
    if method == "POST":
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            return fail(415, "unsupported_media_type")
        if path.endswith("/messages"):
            key = request.headers.get("idempotency-key", "")
            if not KEY.fullmatch(key):
                return fail(400, "invalid_input")
            headers["Idempotency-Key"] = key
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > MAX_BODY:
                return fail(413, "body_size")
            data.extend(chunk)
        body = bytes(data)
        headers["Content-Type"] = "application/json"
    return await run_in_threadpool(forward, BASE + path + ("?" + urlencode(query) if query else ""), method, headers, body)
