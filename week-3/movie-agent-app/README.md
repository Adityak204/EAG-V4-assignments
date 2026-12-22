# CineAgent — Movie Q&A Agent Web App

A simple agentic web app that answers questions about upcoming movies.
You type a question in the top box; the agent's full reasoning chain (every
LLM call, tool call and tool result) streams live into the big box below.

Built for the EAG-V4 assignment: a FastAPI backend wrapping an agentic loop
over Gemini + live web search.

## Setup

Requires [uv](https://docs.astral.sh/uv/) and a Gemini API key.

```bash
cd movie-agent-app
cp .env.example .env      # then paste your GEMINI_API_KEY into .env
uv sync                   # creates .venv + uv.lock
uv run uvicorn main:app --port 8000
```

Open http://localhost:8000

## How it works

```
Browser (query box)
   │  POST /api/query  {query, session_id}
   ▼
agent.run_agent()  —  the loop:
   1. rebuild prompt from FULL history (system + all past turns)
   2. call Gemini
   3. parse JSON → {"tool_name", ...} or {"answer"}
   4. tool call → DuckDuckGo search → result appended to history
   5. repeat until final answer (max 6 iterations)
   │
   ▼  each step yielded as an SSE event
Browser (steps box) — live cards + logs/
```

Every LLM call carries all past interaction, and session history persists
across queries in the same conversation, so follow-up questions see earlier
turns too.

## Tools (custom, search-backed)

| Tool | Purpose |
|---|---|
| `get_release_date(movie_title)` | Release date of a movie (searches the web, extracts date candidates) |
| `find_upcoming_movies(genre, as_of_date="")` | Upcoming movies of a genre around a date (defaults to today) |
| `check_availability(movie_title, location)` | Where a movie is watchable (OTT / cinemas) in a location |
| `check_availability_within_budget(movie_title, location, budget)` | Availability + local ticket/subscription prices vs. the budget |

Each tool has a JSON schema injected into the system prompt, and returns
either `{"results": ...}` or a helpful `{"error": ...}` the LLM can react to.

Shared helper: `web_search()` wraps the `ddgs` metasearch library
(DuckDuckGo/Brave/Bing…), with caching and friendly rate-limit errors.

## Example queries

- `When is "Avengers: Doomsday" releasing?` → `get_release_date`
- `Which upcoming sci-fi movie is releasing closest to today?` → `find_upcoming_movies`
- `Is "The Odyssey" available to watch in India?` → `check_availability`
- `Can I watch "Avatar: Fire and Ash" in India within a budget of 500 INR?` → `check_availability_within_budget`

## Logs (fresh every startup)

| File | Contents |
|---|---|
| `logs/app.log` | Operational log (rotating, timestamps, levels) |
| `logs/agent_runs.jsonl` | One JSON line per agent event, appended live |
| `logs/transcripts/run_<id>.md` | Full conversation per run: query → LLM responses → tool calls → results → answer |
| `logs/transcripts/session_summary.md` | Written on shutdown: every run of that app session |

On every startup the app wipes all previous logs, transcripts and the old
session summary (`reset_logs()` in `logger_config.py`), so the `logs/`
directory only ever contains the current session. Within a session, files
are written incrementally, so nothing is lost if the app is closed or
crashes. On graceful shutdown the session summary is written and all
handlers are flushed — it will be wiped again on the next startup.

## Project layout

```
movie-agent-app/
├── main.py             # FastAPI: SSE endpoint + static file serving
├── agent.py            # agentic loop (LLM calls, history, parsing, events)
├── tools.py            # 4 custom tools + schemas + web_search helper
├── logger_config.py    # logging + JSONL events + transcripts + startup wipe
├── static/             # index.html, style.css, app.js (two-box UI)
├── logs/               # current-session logs only (wiped at startup)
├── pyproject.toml      # uv-managed dependencies
└── .env.example        # GEMINI_API_KEY, GEMINI_MODEL, THROTTLE_SECONDS
```

## Configuration (.env)

| Var | Default | Notes |
|---|---|---|
| `GEMINI_API_KEY` | — | required |
| `GEMINI_MODEL` | `gemini-2.5-flash` | any Gemini model id |
| `THROTTLE_SECONDS` | `0` | raise to `6–10` if you hit free-tier RPM limits |
