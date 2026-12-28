# Step 5: the agent loop from Session 3, now with MCP tools.
# The loop is the same. Four things are new:
#   1. The tool list comes from the server. No tool is written in this file.
#   2. The LLM gets this list in its own tool format. We do not type it into the prompt.
#   3. A tool call goes to the server through client.call_tool().
#   4. Before a tool that changes data runs, a person approves it.
# Needs a .env file in this folder:  GEMINI_API_KEY=your-key-here
import asyncio
import json
import re
import sys
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types
from mcp import Client, StdioServerParameters

load_dotenv()
MODEL = "gemini-3.5-flash-lite"
SYSTEM = (
    "You are a customer operations assistant. Use the tools to get facts. Never invent a ticket. "
    "If a tool returns an error, read it and follow its advice. If the user declines an action, stop and say so."
)
HERE = Path(__file__).parent
SERVER = StdioServerParameters(command=sys.executable, args=[str(HERE / "code4_ticket_server.py")])


def to_gemini(tool) -> types.FunctionDeclaration:
    """MCP tool -> Gemini function declaration. Both use JSON Schema, so this is a copy."""
    return types.FunctionDeclaration(name=tool.name, description=tool.description, parameters_json_schema=tool.input_schema)


async def ask_llm(llm, contents, config):
    """One LLM call. On a rate limit (429) or a busy server (503), wait and try again."""
    for attempt in range(5):
        try:
            return await llm.aio.models.generate_content(model=MODEL, contents=contents, config=config)
        except errors.APIError as e:
            if e.code not in (429, 503) or attempt == 4:
                raise
            match = re.search(r"retry in ([\d.]+)s", str(e))
            wait = float(match.group(1)) + 1 if match else 5 * (attempt + 1)
            print(f"  (LLM busy, waiting {wait:.0f} seconds)")
            await asyncio.sleep(wait)


def ask_person(name: str, args: dict) -> bool:
    return input(f"  APPROVE {name}({json.dumps(args, ensure_ascii=False)})? [y/N] ").strip().lower() == "y"


async def run_agent(client: Client, question: str, approve=ask_person, max_steps: int = 8) -> str:
    print(f"\nUser: {question}")
    llm = genai.Client()
    tools = {t.name: t for t in (await client.list_tools()).tools}  # 1. discovery
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM,
        temperature=0,
        tools=[types.Tool(function_declarations=[to_gemini(t) for t in tools.values()])],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),  # we run the loop
    )
    contents = [types.Content(role="user", parts=[types.Part(text=question)])]

    for _ in range(max_steps):
        response = await ask_llm(llm, contents, config)
        calls = response.function_calls or []
        if not calls:
            print(f"Agent: {response.text}")
            return response.text

        contents.append(response.candidates[0].content)
        replies = []
        for call in calls:
            args = dict(call.args or {})
            hints = tools[call.name].annotations if call.name in tools else None
            if hints and hints.read_only_hint:
                allowed = True
            else:
                allowed = approve(call.name, args)  # 3. approval
            if allowed:
                result = await client.call_tool(call.name, args)  # 2. the call goes to the server
                text = "\n".join(block.text for block in result.content if block.type == "text")
                output = {"error" if result.is_error else "result": text}
            else:
                output = {"error": "The user declined this action."}
            print(f"  {call.name}({json.dumps(args, ensure_ascii=False)}) -> {str(output)[:160]}")
            part = types.Part.from_function_response(name=call.name, response=output)
            part.function_response.id = call.id  # say which call this answers
            replies.append(part)
        contents.append(types.Content(role="user", parts=replies))

    return "Stopped: too many steps."


async def main():
    async with Client(SERVER) as client:
        await run_agent(client, "Which open tickets are high priority, and what is the total amount in them?")
        await run_agent(client, "What is happening with ticket T-999?")
        await run_agent(client, "The bank confirmed the refund on T-104. Mark it resolved and note the reason.")


if __name__ == "__main__":
    asyncio.run(main())
