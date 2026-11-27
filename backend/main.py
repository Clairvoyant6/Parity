import logging
import re
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.staticfiles import StaticFiles

from app.api.routes import router
from app.core.config import settings
from app.core.database import initialize_database
from app.core.errors import AuditError
from app.services.dataset_catalog import ROOT, dataset_path
from app.services.jobs import Worker

logger = logging.getLogger(__name__)
LOCAL_ORIGIN = re.compile(r"^https?://(?:localhost|127\.0\.0\.1)(?::\d{1,5})?$")


@asynccontextmanager
async def lifespan(_app):
    initialize_database()
    worker = Worker()
    worker.start()
    try:
        yield
    finally:
        worker.stop()


class LocalRequestLimits:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        state = scope.setdefault("state", {})
        state["request_id"] = uuid4().hex
        request_id = state["request_id"]

        async def tagged(message):
            if message["type"] == "http.response.start":
                response_headers = MutableHeaders(scope=message)
                response_headers["X-Request-ID"] = request_id
                response_headers["X-Content-Type-Options"] = "nosniff"
                if scope["path"].startswith("/api/"):
                    response_headers["Cache-Control"] = "no-store"
            await send(message)

        origin = headers.get("origin")
        if scope["method"] not in ("GET", "HEAD", "OPTIONS") and origin and not LOCAL_ORIGIN.fullmatch(origin):
            response = JSONResponse({"detail": {"code": "local_origin", "message": "Use Parity from a local address.",
                                               "request_id": request_id}}, 403)
            return await response(scope, receive, tagged)

        maximum = settings.PARITY_MAX_UPLOAD_BYTES + 65_536
        content_length = headers.get("content-length", "")
        overflow = scope["path"].startswith("/api/") and content_length.isdecimal() and int(content_length) > maximum
        amount = 0

        async def counted():
            nonlocal amount, overflow
            message = await receive()
            amount += len(message.get("body", b""))
            if scope["path"].startswith("/api/") and amount > maximum:
                overflow = True
                raise HTTPException(413)
            return message

        started = False

        async def bounded(message):
            nonlocal started
            if overflow:
                if not started:
                    started = True
                    await too_large()
                return
            await tagged(message)

        async def too_large():
            response = JSONResponse({"detail": {"code": "upload_too_large", "message": "The request exceeds the upload limit.",
                                               "field": "file", "correction": "Choose a smaller CSV.",
                                               "request_id": request_id}}, 413)
            await response(scope, receive, tagged)

        if overflow:
            return await too_large()
        await self.app(scope, counted, bounded)


app = FastAPI(title="Parity API", version="2.0.0", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=4)
app.add_middleware(CORSMiddleware, allow_origin_regex=LOCAL_ORIGIN.pattern,
                   allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["*"], expose_headers=["X-Request-ID"])
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])
app.add_middleware(LocalRequestLimits)
app.include_router(router, prefix="/api")


@app.exception_handler(AuditError)
async def audit_error(request: Request, exc: AuditError):
    return JSONResponse({"detail": {**exc.detail(), "request_id": request.state.request_id}}, status_code=exc.status)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    fields = [{"field": ".".join(map(str, item["loc"])), "message": item["msg"]} for item in exc.errors()]
    return JSONResponse({"detail": {"code": "request_validation", "message": fields[0]["message"],
                                   "fields": fields, "request_id": request.state.request_id}}, 422)


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return JSONResponse({"detail": {"code": "http_" + str(exc.status_code), "message": str(exc.detail),
                                   "request_id": request.state.request_id}}, exc.status_code, headers=exc.headers)


@app.exception_handler(Exception)
async def server_error(request: Request, _exc: Exception):
    request_id = request.state.request_id
    logger.error("Unexpected Parity request failure (%s)", request_id)
    return JSONResponse({"detail": {"code": "server_error", "message": "Parity could not complete the request.",
                                   "request_id": request_id}}, 500, headers={"X-Request-ID": request_id})


@app.api_route("/datasets/{filename}", methods=["GET", "HEAD"], include_in_schema=False)
def demo(filename: str):
    path = dataset_path(filename)
    if path is None:
        raise HTTPException(404, "Dataset not found")
    return FileResponse(path, media_type="text/csv")


FRONTEND = ROOT / "dist"
NAVIGATION = re.compile(r"^/(?:app/(?:onboard|upload|history|analysis(?:/(?:details|whatif|report))?"
                        r"|analyses/[A-Za-z0-9_-]{1,64}(?:/(?:details|whatif|report))?))?/?$")
if (FRONTEND / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=FRONTEND / "assets"), name="assets")


@app.api_route("/{page:path}", methods=["GET", "HEAD"], include_in_schema=False)
def frontend(page: str):
    if not NAVIGATION.fullmatch("/" + page):
        raise HTTPException(404, "Not found")
    if (FRONTEND / "index.html").is_file():
        return FileResponse(FRONTEND / "index.html")
    if not page:
        return {"message": "Parity API is running."}
    raise HTTPException(404, "Build the frontend to serve this page.")
