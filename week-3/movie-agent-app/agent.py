"""The agentic loop for CineAgent.

Pattern learned from class-code/s3_code/10_full_agent.py:
  User query -> LLM -> [tool call -> tool result -> LLM]* -> final answer

Every LLM call rebuilds the prompt from the FULL message history, so each
call carries all past interaction (Query 1, LLM response, tool call, tool
result, Query 2, ...). Session history is kept per session_id so follow-up
queries in the browser also carry earlier turns.

Instead of printing, the loop yields event dicts that main.py streams to the
browser as Server-Sent Events:

  start | llm_call | tool_call | tool_result | answer | error | parse_retry
"""

import json
import os
import re
import time
import uuid
from datetime import datetime
from typing import Iterator

from dotenv import load_dotenv
from google import genai

from logger_config import RunTranscript, log_event, logger, record_run
from tools import TOOL_SCHEMAS, tools

load_dotenv()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
THROTTLE_SECONDS = float(os.getenv("THROTTLE_SECONDS", "0"))
MAX_ITERATIONS = 6

# session_id -> message history (persisted in memory for the app's lifetime)
SESSIONS: dict[str, list[dict]] = {}

_client: genai.Client | None = None


def has_api_key() -> bool:
    return bool(GEMINI_API_KEY) and not GEMINI_API_KEY.startswith("your-")


def _get_client() -> genai.Client:
    global _client
    if not has_api_key():
        raise RuntimeError(
            "GEMINI_API_KEY not set. Copy .env.example to .env and add your key."
        )
    if _client is None:
        _client = genai.Client(api_key=GEMINI_API_KEY)
    return _client


def call_llm(prompt: str) -> str:
    """Send a prompt to Gemini and return the raw text response."""
    if THROTTLE_SECONDS > 0:
        time.sleep(THROTTLE_SECONDS)
    response = _get_client().models.generate_content(
        model=GEMINI_MODEL, contents=prompt
    )
    return response.text or ""


# ============================================================
# System prompt — tool schemas + the JSON contract
# ============================================================

def _format_tool_schemas() -> str:
    blocks = []
    for i, (name, schema) in enumerate(TOOL_SCHEMAS.items(), 1):
        props = schema["parameters"]["properties"]
        params = ", ".join(
            f"{p}: {meta['type']}" + (" (optional)" if p not in schema["parameters"]["required"] else "")
            for p, meta in props.items()
        )
        blocks.append(
            f"{i}. {name}({params}) -> str\n"
            f"   Description: {schema['description']}\n"
            f"   Example call: {schema['example']}"
        )
    return "\n\n".join(blocks)


SYSTEM_PROMPT = f"""You are CineAgent, a helpful agent that answers questions about upcoming movies using tools that search the live web.

You have access to these tools:

{_format_tool_schemas()}

You must respond in ONE of these two JSON formats:

If you need to use a tool:
{{"tool_name": "<name>", "tool_arguments": {{"<arg_name>": "<value>"}}}}

If you have the final answer:
{{"answer": "<your final answer>"}}

CONCRETE EXAMPLES (follow this format EXACTLY):

User: When is Avengers: Doomsday releasing?
Response: {{"tool_name": "get_release_date", "tool_arguments": {{"movie_title": "Avengers: Doomsday"}}}}

Tool Result: {{"movie": "Avengers: Doomsday", "date_candidates": ["December 18, 2026"], "results": [...]}}

Response: {{"answer": "Avengers: Doomsday is releasing on December 18, 2026."}}

User: What is the capital of France?
Response: {{"answer": "The capital of France is Paris."}}

IMPORTANT RULES:
- Respond with ONLY the JSON. No other text. No markdown code fences.
- The arguments key is EXACTLY "tool_arguments", and it is an OBJECT like {{"city": "Mumbai"}}, never a raw string.
- Use tools when you need real data — release dates, availability and prices change, so do NOT guess from memory.
- After receiving a tool result, either call another tool or provide your final answer.
- For "closest to today" questions, use find_upcoming_movies, compare the dates in the results against today's date, then answer.
- For availability/budget questions, call the matching tool and base your answer on the returned snippets.
- In the final answer, be concise and mention the key facts (dates, platforms, prices) with their source snippets in mind.
"""


# ============================================================
# Response parsing (learned from 10_full_agent.py / 12_full_agent_ollama.py)
# ============================================================

def parse_llm_response(text: str) -> dict:
    """Parse the LLM's response, handling markdown fences and stray text."""
    text = text.strip()
    if text.startswith("```"):
        lines = text.split("\n")[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
        if text.startswith("json"):
            text = text[4:].strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            pass
    raise ValueError(f"Could not parse LLM response: {text[:200]}")


def extract_tool_args(parsed: dict, tool_name: str) -> dict:
    """Forgiving extraction of tool arguments from messy LLM output."""
    candidate_keys = (
        "tool_arguments", "tool_args", "arguments", "args",
        "parameters", "params", "input", "inputs",
    )
    raw = None
    for key in candidate_keys:
        if key in parsed:
            raw = parsed[key]
            break
    if raw is None:
        extras = {
            k: v for k, v in parsed.items()
            if k not in ("tool_name", "answer", "name")
        }
        if extras:
            raw = extras
    if isinstance(raw, dict):
        return raw
    if raw is not None and tool_name in tools:
        import inspect
        params = [
            p for p in inspect.signature(tools[tool_name]).parameters
            if p != "self"
        ]
        if len(params) == 1:
            return {params[0]: raw}
    return {}


def build_prompt(messages: list[dict]) -> str:
    """Rebuild the full prompt from system + complete history."""
    parts = [SYSTEM_PROMPT + "\n\n"]
    for msg in messages:
        role = msg["role"]
        if role == "user":
            parts.append(f"User: {msg['content']}\n\n")
        elif role == "assistant":
            parts.append(f"Assistant: {msg['content']}\n\n")
        elif role == "tool":
            parts.append(f"Tool Result: {msg['content']}\n\n")
    return "".join(parts)


# ============================================================
# The agent loop
# ============================================================

def run_agent(user_query: str, session_id: str) -> Iterator[dict]:
    """Run the agentic loop, yielding events for the UI stream."""
    user_query = (user_query or "").strip()
    if not user_query:
        yield {"type": "error", "message": "Empty query. Ask me something about a movie."}
        return

    session_id = session_id or "default"
    run_id = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    logger.info("Run %s | session=%s | query=%r", run_id, session_id, user_query)

    transcript = RunTranscript(run_id, user_query)
    transcript.add("User query", user_query)
    log_event(run_id, session_id, "query", {"query": user_query})

    messages = SESSIONS.setdefault(session_id, [])
    messages.append({"role": "user", "content": user_query})

    yield {"type": "start", "run_id": run_id}

    answer: str | None = None
    iterations_used = 0
    try:
        for iteration in range(1, MAX_ITERATIONS + 1):
            iterations_used = iteration
            prompt = build_prompt(messages)
            logger.info("[%s] LLM call #%d (prompt: %d chars)", run_id, iteration, len(prompt))

            try:
                response_text = call_llm(prompt)
            except Exception as e:
                message = f"LLM call failed: {e}"
                logger.error("[%s] %s", run_id, message)
                log_event(run_id, session_id, "error", {"message": message})
                transcript.add("Error", message)
                yield {"type": "error", "message": message}
                break

            raw = response_text.strip()
            logger.info("[%s] LLM response #%d: %.300s", run_id, iteration, raw)
            transcript.add(f"LLM response #{iteration}", f"```\n{raw}\n```")
            log_event(run_id, session_id, "llm_call",
                     {"iteration": iteration, "response": raw})
            yield {"type": "llm_call", "iteration": iteration, "response": raw}

            try:
                parsed = parse_llm_response(raw)
            except (ValueError, json.JSONDecodeError):
                message = "LLM returned invalid JSON — asking it to retry."
                logger.warning("[%s] %s", run_id, message)
                log_event(run_id, session_id, "parse_error",
                          {"iteration": iteration, "raw": raw[:500]})
                transcript.add(f"Parse retry #{iteration}", message)
                yield {"type": "parse_retry", "iteration": iteration, "message": message}
                messages.append({"role": "assistant", "content": raw})
                messages.append({
                    "role": "user",
                    "content": "Please respond with valid JSON only. No markdown, no extra text.",
                })
                continue

            if "answer" in parsed:
                answer = str(parsed["answer"])
                logger.info("[%s] Final answer: %s", run_id, answer)
                log_event(run_id, session_id, "answer",
                          {"iteration": iteration, "answer": answer})
                transcript.add(f"Final answer (iteration {iteration})", answer)
                yield {"type": "answer", "iteration": iteration, "text": answer}
                break

            if "tool_name" in parsed:
                tool_name = parsed["tool_name"]
                tool_args = extract_tool_args(parsed, tool_name)
                logger.info("[%s] Tool call: %s(%s)", run_id, tool_name, tool_args)
                log_event(run_id, session_id, "tool_call",
                          {"iteration": iteration, "tool": tool_name,
                           "arguments": tool_args})
                transcript.add(
                    f"Tool call #{iteration} — {tool_name}",
                    f"Arguments:\n```json\n{json.dumps(tool_args, indent=2, ensure_ascii=False)}\n```",
                )
                yield {"type": "tool_call", "iteration": iteration,
                       "tool": tool_name, "arguments": tool_args}

                if tool_name not in tools:
                    result = json.dumps({
                        "error": (
                            f"Unknown tool '{tool_name}'. "
                            f"Available tools: {', '.join(tools)}."
                        )
                    })
                else:
                    try:
                        result = tools[tool_name](**tool_args)
                    except TypeError as e:
                        result = json.dumps({
                            "error": (
                                f"Bad arguments for {tool_name}: {e}. "
                                f"Expected schema: "
                                f"{json.dumps(TOOL_SCHEMAS[tool_name]['parameters'])}"
                            )
                        })

                logger.info("[%s] Tool result: %.300s", run_id, result)
                log_event(run_id, session_id, "tool_result",
                          {"iteration": iteration, "tool": tool_name,
                           "result": result})
                transcript.add(
                    f"Tool result #{iteration} — {tool_name}",
                    f"```json\n{result}\n```",
                )
                yield {"type": "tool_result", "iteration": iteration,
                       "tool": tool_name, "result": result}

                messages.append({"role": "assistant", "content": raw})
                messages.append({"role": "tool", "content": result})
                continue

            # Neither tool nor answer — nudge the model.
            message = "LLM response had neither 'tool_name' nor 'answer' — asking it to retry."
            logger.warning("[%s] %s", run_id, message)
            yield {"type": "parse_retry", "iteration": iteration, "message": message}
            messages.append({"role": "assistant", "content": raw})
            messages.append({
                "role": "user",
                "content": "Respond with valid JSON only: "
                           '{"tool_name": ..., "tool_arguments": {...}} '
                           'or {"answer": ...}.',
            })
        else:
            message = (
                f"Reached the maximum of {MAX_ITERATIONS} iterations "
                "without a final answer."
            )
            logger.warning("[%s] %s", run_id, message)
            log_event(run_id, session_id, "error", {"message": message})
            transcript.add("Error", message)
            yield {"type": "error", "message": message}
    finally:
        transcript_path = transcript.save()
        record_run({
            "run_id": run_id,
            "session_id": session_id,
            "ts": datetime.now().isoformat(timespec="seconds"),
            "query": user_query,
            "iterations": iterations_used,
            "answer": answer,
        })
        logger.info("[%s] Transcript saved to %s", run_id, transcript_path)
