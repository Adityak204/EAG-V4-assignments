# Step 8: deferred tool loading.
# A company has many MCP servers. If we send every tool definition to the LLM on every
# call, we pay for all of them every time. Here the LLM gets two tools instead:
#   search_tools(query)         -> find tools, and load only their definitions
#   call_tool(name, arguments)  -> run one of them
# The program answers the same question both ways and prints the input tokens.
import asyncio
import json

from google import genai
from google.genai import types
from mcp import Client
from mcp.server import MCPServer
from mcp_types import ToolAnnotations

from code4_ticket_server import mcp as ticket_server
from code5_agent import ask_llm, ask_person, to_gemini

# --- A pretend company with 120 more tools ---
SYSTEMS = ["crm", "payroll", "inventory", "shipping", "calendar", "wiki", "hr", "legal", "marketing", "analytics", "vendor", "travel"]
ACTIONS = ["list", "get", "create", "update", "archive", "export", "approve", "assign", "comment_on", "summarize"]
company = MCPServer("company")


def add_fake_tool(system: str, action: str):
    def tool(record_id: str, detail: str = "", limit: int = 20) -> str:
        return f"{system}: done"

    company.add_tool(
        tool,
        name=f"{system}_{action}_record",
        description=f"{action.replace('_', ' ').capitalize()} a record in the {system} system. Needs a {system} record id. Returns the record or a short status.",
        annotations=ToolAnnotations(read_only_hint=action in ("list", "get", "export", "summarize")),
    )


for system in SYSTEMS:
    for action in ACTIONS:
        add_fake_tool(system, action)

# --- The two tools that the LLM sees ---
META_TOOLS = [
    types.FunctionDeclaration(
        name="search_tools",
        description="Find tools by keyword, for example 'support ticket status'. Returns up to 4 tools with their input schema. Search before you say that you cannot do something.",
        parameters_json_schema={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
    ),
    types.FunctionDeclaration(
        name="call_tool",
        description="Run a tool that search_tools returned.",
        parameters_json_schema={
            "type": "object",
            "properties": {"name": {"type": "string"}, "arguments": {"type": "object", "description": "Must match the tool's input schema"}},
            "required": ["name", "arguments"],
        },
    ),
]


def search(catalog: dict, query: str, top: int = 4) -> list[dict]:
    """Simple keyword search. Words in the name count more than words in the description."""
    words = [w.rstrip("s") for w in query.lower().split()]
    scored = []
    for name, (_, tool) in catalog.items():
        score = sum(3 * (w in name.lower()) + (w in (tool.description or "").lower()) for w in words)
        if score:
            scored.append((score, name))
    best = [name for _, name in sorted(scored, key=lambda pair: (-pair[0], pair[1]))[:top]]
    return [{"name": n, "description": catalog[n][1].description, "input_schema": catalog[n][1].input_schema} for n in best]


async def run(question: str, catalog: dict, deferred: bool, max_steps: int = 8) -> tuple[str, int]:
    llm = genai.Client()
    declared = META_TOOLS if deferred else [to_gemini(tool) for _, tool in catalog.values()]
    config = types.GenerateContentConfig(
        system_instruction="Use the tools to answer. Never guess.",
        temperature=0,
        tools=[types.Tool(function_declarations=declared)],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )
    contents = [types.Content(role="user", parts=[types.Part(text=question)])]
    tokens = 0
    for _ in range(max_steps):
        response = await ask_llm(llm, contents, config)
        tokens += response.usage_metadata.prompt_token_count
        if not response.function_calls:
            return response.text, tokens
        contents.append(response.candidates[0].content)
        replies = []
        for call in response.function_calls:
            name, args = call.name, dict(call.args or {})
            print(f"  {name}({json.dumps(args)[:110]})")
            if name == "search_tools":
                output = {"tools": search(catalog, args.get("query", ""))}
            else:
                if deferred:  # unwrap call_tool(name, arguments)
                    name, args = args.get("name", ""), args.get("arguments") or {}
                output = await execute(catalog, name, args)
            part = types.Part.from_function_response(name=call.name, response=output)
            part.function_response.id = call.id
            replies.append(part)
        contents.append(types.Content(role="user", parts=replies))
    return "Stopped: too many steps.", tokens


async def execute(catalog: dict, name: str, args: dict) -> dict:
    if name not in catalog:
        return {"error": f"No tool named {name}. Use search_tools first."}
    client, tool = catalog[name]
    # The approval rule still applies. A meta-tool must not become a way around it.
    if not (tool.annotations and tool.annotations.read_only_hint) and not ask_person(name, args):
        return {"error": "The user declined this action."}
    result = await client.call_tool(name, args)
    return {"error" if result.is_error else "result": "\n".join(b.text for b in result.content if b.type == "text")}


async def main():
    question = "What is the subject of support ticket T-105, and what is its status?"
    async with Client(ticket_server) as tickets, Client(company) as other:  # in memory, to keep the demo short
        catalog = {}
        for client in (tickets, other):
            for tool in (await client.list_tools()).tools:
                catalog[tool.name] = (client, tool)
        print(f"{len(catalog)} tools in the catalog")

        totals = {}
        for deferred in (False, True):
            label = "search first" if deferred else "all tools up front"
            print(f"\n--- {label} ---")
            answer, totals[label] = await run(question, catalog, deferred)
            print("Answer:", answer.strip())
        print("\nInput tokens:", totals)


if __name__ == "__main__":
    asyncio.run(main())
