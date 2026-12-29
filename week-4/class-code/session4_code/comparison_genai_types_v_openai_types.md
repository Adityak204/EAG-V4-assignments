## GenAI SDK vs OpenAI SDK: Types
The key architectural difference between the two SDKs is that google-genai groups settings into nested configuration objects (like GenerateContentConfig), whereas the openai SDK passes most settings as top-level arguments and relies heavily on TypedDict dictionaries (openai.types.chat) rather than instantiated classes.

### Side-by-Side Code Comparison

**Google Gen AI SDK (`google.genai.types`)**
```python
from google import genai
from google.genai import types
from pydantic import BaseModel

class WeatherReport(BaseModel):
    city: str
    temp_c: float

client = genai.Client()

# Everything is bundled into types.GenerateContentConfig
config = types.GenerateContentConfig(
    system_instruction="You are a concise weather assistant.",
    temperature=0.2,
    max_output_tokens=300,
    response_mime_type="application/json",
    response_schema=WeatherReport,
)

# Messages use types.Content and types.Part
contents = [
    types.Content(
        role="user",
        parts=[types.Part.from_text(text="Give me a sample report for Tokyo.")]
    )
]

response = client.models.generate_content(
    model="gemini-2.5-flash",
    contents=contents,
    config=config,
)

report: WeatherReport = response.parsed

```

**OpenAI Python SDK (`openai.types.chat`)**

```python
from openai import OpenAI
from openai.types.chat import ChatCompletionSystemMessageParam, ChatCompletionUserMessageParam
from pydantic import BaseModel

class WeatherReport(BaseModel):
    city: str
    temp_c: float

client = OpenAI()

# Messages are TypedDicts (usually passed as plain dicts)
messages = [
    ChatCompletionSystemMessageParam(
        role="system", 
        content="You are a concise weather assistant."
    ),
    ChatCompletionUserMessageParam(
        role="user", 
        content=[{"type": "text", "text": "Give me a sample report for Tokyo."}]
    ),
]

# Config parameters are passed directly as kwargs to the method
response = client.beta.chat.completions.parse(
    model="gpt-4o",
    messages=messages,
    temperature=0.2,
    max_completion_tokens=300,
    response_format=WeatherReport,
)

report: WeatherReport = response.choices[0].message.parsed

```

### Key Takeaways When Translating Between Them
- Instantiation vs. Dictionaries: In `google-genai`, you frequently instantiate classes (`types.Content`, `types.Part`, `types.Schema`). In openai, importing types like `ChatCompletionUserMessageParam` is mostly done for IDE static type-checking (mypy/pyright)—at runtime, they are just standard Python dict objects.
- Parameter Schemas: Google uses its own `types.Schema` (an OpenAPI 3.0 subset) unless you pass a Pydantic model. OpenAI expects standard JSON Schema dictionaries `({"type": "object", "properties": {...}})` or a Pydantic BaseModel via openai.pydantic_function_tool(MyModel).
- Tool Execution Loop: In google-genai, you send tool results back using `types.Part.from_function_response(name=..., response=...)` inside a "user" Content block. In OpenAI, you append a separate message with role="tool" and a matching tool_call_id.
