from __future__ import annotations

import asyncio
import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from telegram import Update

from .bot import build_bot
from .config import get_settings
from .downloader import download_to_file, is_allowed_media_url, safe_name, temp_path
from .errors import ResolverError
from .http import close_client
from .rate_limit import allow
from .resolvers import resolve_media

logging.basicConfig(
    level=get_settings().log_level,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    bot = None
    polling_task: asyncio.Task | None = None

    if settings.bot_token:
        bot = build_bot()
        await bot.initialize()
        await bot.start()
        if settings.telegram_mode == "webhook":
            await bot.bot.set_webhook(
                url=settings.webhook_url,
                secret_token=settings.webhook_secret or None,
            )
        else:
            polling_task = asyncio.create_task(bot.updater.start_polling())
        app.state.bot = bot
        log.info("Telegram bot started in %s mode", settings.telegram_mode)

    try:
        yield
    finally:
        if bot is not None:
            if polling_task is not None:
                await bot.updater.stop()
                try:
                    await polling_task
                except asyncio.CancelledError:
                    pass
            else:
                await bot.bot.delete_webhook()
            await bot.stop()
            await bot.shutdown()
        await close_client()


app = FastAPI(title="ClipMule", version="0.1.0", lifespan=lifespan)


class ResolveIn(BaseModel):
    url: str


ERROR_STATUS = {
    "invalid_url": 422,
    "not_supported": 422,
    "not_found": 404,
    "private": 404,
    "no_media": 404,
    "rate_limited": 429,
    "too_large": 413,
    "live": 422,
    "upstream_error": 502,
}


@app.get("/")
async def index():
    return {
        "name": "ClipMule",
        "endpoints": ["/api/health", "/api/resolve", "/api/proxy"],
        "note": "Primary interface is the Telegram bot.",
    }


@app.get("/api/health")
async def health():
    settings = get_settings()
    return {"ok": True, "bot_configured": bool(settings.bot_token), "mode": settings.telegram_mode}


@app.post("/api/resolve")
async def api_resolve(payload: ResolveIn, request: Request):
    client_ip = request.client.host if request.client else "unknown"
    if not allow(abs(hash(client_ip))):
        return JSONResponse(
            {"error": "rate_limited", "message": "Too many requests. Wait a minute."},
            status_code=429,
        )
    try:
        return await resolve_media(payload.url)
    except ResolverError as exc:
        return JSONResponse(
            {"error": exc.code, "message": exc.message},
            status_code=ERROR_STATUS.get(exc.code, 502),
        )
    except Exception:
        log.exception("Resolve failed")
        return JSONResponse(
            {"error": "upstream_error", "message": "Unexpected resolver error."},
            status_code=502,
        )


def _unlink(path) -> None:
    path.unlink(missing_ok=True)


@app.get("/api/proxy")
async def api_proxy(url: str, filename: str = "video.mp4", background_tasks: BackgroundTasks = None):
    """Optional media proxy with a strict host allowlist (for a future Mini App)."""
    if not is_allowed_media_url(url):
        return JSONResponse(
            {"error": "forbidden_url", "message": "This URL host is not allowed."},
            status_code=403,
        )
    path = temp_path(f"{uuid.uuid4().hex}_{safe_name(filename)}")
    try:
        await download_to_file(url, path)
    except ResolverError as exc:
        path.unlink(missing_ok=True)
        return JSONResponse(
            {"error": exc.code, "message": exc.message},
            status_code=ERROR_STATUS.get(exc.code, 502),
        )
    if background_tasks:
        background_tasks.add_task(_unlink, path)
    return FileResponse(path, filename=filename, media_type="video/mp4")


@app.post("/telegram/webhook")
async def telegram_webhook(request: Request):
    bot = request.app.state.bot
    if bot is None:
        return JSONResponse({"error": "bot_not_configured"}, status_code=404)
    secret = get_settings().webhook_secret
    if secret and request.headers.get("X-Telegram-Bot-Api-Secret-Token") != secret:
        return JSONResponse({"error": "unauthorized"}, status_code=403)
    update = Update.de_json(await request.json(), bot.bot)
    await bot.update_queue.put(update)
    return {"ok": True}
