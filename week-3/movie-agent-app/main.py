"""CineAgent — FastAPI backend.

  GET  /            two-box UI (static/index.html)
  GET  /api/health  quick status incl. whether the Gemini key is configured
  POST /api/query   runs the agent, streams each step as Server-Sent Events

The endpoint uses a SYNC generator on purpose: the agent loop calls blocking
APIs (google-genai, ddgs), and Starlette runs sync generators in a threadpool,
so the event loop never blocks.
"""

import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from agent import has_api_key, run_agent
from logger_config import finalize_session, logger, reset_logs

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    reset_logs()  # wipe logs/transcripts from previous runs — fresh session only
    logger.info("CineAgent starting up (Gemini key configured: %s)", has_api_key())
    yield
    # App is closing — flush logs and write the session summary.
    finalize_session()


app = FastAPI(title="CineAgent", lifespan=lifespan)


class QueryRequest(BaseModel):
    query: str
    session_id: str = ""


@app.get("/api/health")
def health():
    return {"status": "ok", "api_key_configured": has_api_key()}


@app.post("/api/query")
def query(req: QueryRequest):
    session_id = req.session_id or "default"

    def event_stream():
        if not has_api_key():
            yield _sse({
                "type": "error",
                "message": (
                    "GEMINI_API_KEY not configured. "
                    "Copy .env.example to .env and add your key, then restart the app."
                ),
            })
        else:
            try:
                for event in run_agent(req.query, session_id):
                    yield _sse(event)
            except Exception as e:  # unexpected failure — still close the stream cleanly
                logger.exception("Agent run failed")
                yield _sse({"type": "error", "message": f"Agent failed: {e}"})
        yield "event: done\ndata: {}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
