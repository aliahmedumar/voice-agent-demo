"""Web server: the demo page, the call socket and a health check."""

from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from fastapi import FastAPI, Request, WebSocket
from fastapi.staticfiles import StaticFiles
from loguru import logger

from agent.bot import run_call
from agent.config import Config
from agent.limits import CallLimiter

load_dotenv()
config = Config.from_env()
limiter = CallLimiter(
    concurrent=config.max_concurrent_calls,
    per_visitor_per_hour=config.max_calls_per_visitor_per_hour,
    per_day=config.max_calls_per_day,
)
app = FastAPI(title="Voice assistant", docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.middleware("http")
async def revalidate_assets(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-cache"
    return response


@app.websocket("/ws")
async def call(websocket: WebSocket):
    await websocket.accept()
    origin = (websocket.headers.get("origin") or "").rstrip("/")
    if config.allowed_origins and origin not in config.allowed_origins:
        await _refuse(websocket, "This page is not allowed to start calls.")
        return
    visitor = _visitor(websocket)
    if refusal := limiter.acquire(visitor):
        await _refuse(websocket, refusal)
        return
    try:
        await run_call(websocket, config, _timezone(websocket), visitor)
    except Exception:
        logger.exception("Call failed")
    finally:
        limiter.release()


async def _refuse(websocket: WebSocket, reason: str) -> None:
    await websocket.send_json({"type": "refused", "message": reason})
    await websocket.close()


def _timezone(websocket: WebSocket) -> ZoneInfo:
    """The time zone the browser reports, so times are spoken in the visitor's own."""
    try:
        return ZoneInfo(websocket.query_params.get("tz", ""))
    except (KeyError, ValueError, OSError):
        return ZoneInfo("UTC")


def _visitor(websocket: WebSocket) -> str:
    """The caller's address. The last X-Forwarded-For entry is the one our proxy added."""
    if config.trust_proxy:
        forwarded = websocket.headers.get("x-forwarded-for", "")
        if last := forwarded.split(",")[-1].strip():
            return last
    return websocket.client.host if websocket.client else "unknown"


app.mount("/", StaticFiles(directory=Path(__file__).parent / "web", html=True))
