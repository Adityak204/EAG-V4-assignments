"""Logging for CineAgent.

Three destinations:
  1. Console + logs/app.log (rotating)     — operational log, survives shutdown
  2. logs/agent_runs.jsonl                 — one JSON line per agent event,
                                             appended (and flushed) as it happens
  3. logs/transcripts/run_<id>.md          — human-readable full conversation
                                             per run, for the LMS submission

On app startup, reset_logs() wipes everything from the previous run
(app.log, agent_runs.jsonl, transcripts) so logs only ever cover the
current session. On app shutdown, finalize_session() writes
logs/transcripts/session_summary.md covering every run of that app
session and flushes all handlers.
"""

import json
import logging
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
LOG_DIR = BASE_DIR / "logs"
TRANSCRIPT_DIR = LOG_DIR / "transcripts"
EVENT_LOG = LOG_DIR / "agent_runs.jsonl"
SESSION_SUMMARY = TRANSCRIPT_DIR / "session_summary.md"

LOG_DIR.mkdir(exist_ok=True)
TRANSCRIPT_DIR.mkdir(exist_ok=True)

LOGGER_NAME = "cineagent"

_session_runs: list[dict] = []


def _setup_logging() -> logging.Logger:
    logger = logging.getLogger(LOGGER_NAME)
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(message)s", "%Y-%m-%d %H:%M:%S"
    )
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    logger.addHandler(console)
    file_handler = RotatingFileHandler(
        LOG_DIR / "app.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    logger.addHandler(file_handler)
    logger.propagate = False
    return logger


logger = _setup_logging()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def reset_logs() -> None:
    """Wipe all logs from previous runs — called on every app startup.

    Clears logs/app.log (and its rotated backups), logs/agent_runs.jsonl,
    and every markdown file under logs/transcripts/ (run transcripts and
    session summaries). Keeps the directory structure (.gitkeep) intact.
    """
    for path in (LOG_DIR / "app.log", EVENT_LOG):
        try:
            path.write_text("", encoding="utf-8")
        except OSError:
            pass
    for backup in LOG_DIR.glob("app.log.*"):
        try:
            backup.unlink()
        except OSError:
            pass
    for md in TRANSCRIPT_DIR.glob("*.md"):
        try:
            md.unlink()
        except OSError:
            pass
    _session_runs.clear()
    logger.info("Previous logs wiped; starting a fresh session.")


def log_event(run_id: str, session_id: str, event_type: str, payload: dict) -> None:
    """Append one agent event to logs/agent_runs.jsonl (written immediately)."""
    record = {
        "ts": _now(),
        "run_id": run_id,
        "session_id": session_id,
        "type": event_type,
        "payload": payload,
    }
    with open(EVENT_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
        f.flush()


class RunTranscript:
    """Collects one agent run as markdown, saved to logs/transcripts/."""

    def __init__(self, run_id: str, query: str):
        self.run_id = run_id
        self.query = query
        self.lines: list[str] = [
            f"# Agent run {run_id}",
            "",
            f"- **Started:** {_now()}",
            f"- **Query:** {query}",
            "",
        ]

    def add(self, label: str, content: str) -> None:
        self.lines += [f"## {label}", "", content.rstrip(), ""]

    def save(self) -> Path:
        path = TRANSCRIPT_DIR / f"run_{self.run_id}.md"
        path.write_text("\n".join(self.lines), encoding="utf-8")
        return path


def record_run(meta: dict) -> None:
    """Track a finished run for the session summary."""
    _session_runs.append(meta)


def finalize_session() -> None:
    """Called on app shutdown: write session summary, flush all handlers."""
    try:
        if _session_runs:
            lines = [
                "# CineAgent session summary",
                "",
                f"- **Generated:** {_now()}",
                f"- **Runs this session:** {len(_session_runs)}",
                "",
            ]
            for i, run in enumerate(_session_runs, 1):
                lines += [
                    f"## Run {i}: {run.get('run_id', '?')}",
                    "",
                    f"- **Time:** {run.get('ts', '?')}",
                    f"- **Query:** {run.get('query', '?')}",
                    f"- **Iterations:** {run.get('iterations', '?')}",
                    f"- **Answer:** {run.get('answer') or '(none)'}",
                    f"- **Transcript:** transcripts/run_{run.get('run_id', '?')}.md",
                    "",
                ]
            SESSION_SUMMARY.write_text("\n".join(lines), encoding="utf-8")
            logger.info("Session summary written to %s", SESSION_SUMMARY)
    except Exception as e:  # never block shutdown on logging
        logger.error("Failed to write session summary: %s", e)
    finally:
        for handler in logging.getLogger(LOGGER_NAME).handlers:
            try:
                handler.flush()
            except Exception:
                pass
        logger.info("All log handlers flushed; app closed.")
