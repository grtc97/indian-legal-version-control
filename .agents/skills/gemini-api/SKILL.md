---
name: gemini-api
description: Official Google skill for developing applications with the Gemini API and Vertex AI using the google-genai SDK. Covers multimodal document ingestion (native PDF), strict structured output (response_schema), function calling, tool use, model routing, and fallback chains.
---

# Google Gemini API & SDK (Official Agent Skill)

**Official Source:** `https://github.com/google/skills/tree/main/skills/ai/gemini-api` (Google LLC)  
**Antigravity Official Plugin:** `antigravity-plugins-official/plugin/gemini-api`  
**Documentation:** [Google GenAI SDK](https://github.com/googleapis/python-genai)

Use this skill when integrating the `google-genai` Python SDK, designing structured output schemas, declaring function calling tools, managing multimodal inputs, or configuring resilient model fallback chains.

---

## 1. Core Principles

- **Use the Official SDK:** Rely exclusively on `google-genai` (`from google import genai`), not legacy `google.generativeai`.
- **Zero-Temperature Structured Output:** For deterministic fact extraction and compliance parsing, use `types.GenerateContentConfig(response_mime_type="application/json", response_schema=YourModel, temperature=0.0)`.
- **Grounded Function Calling:** Enforce tool calls (e.g. `lookup_section`) to ground drafted text in authoritative external datasets rather than relying on parametric LLM memory.
- **Model Routing & Fallback Chains:** Implement resilient multi-tier fallback chains with per-call time budgets so overloaded models (503) or rate limits (429) do not hang the application.

---

## 2. Client Initialization & Configuration

Support both Google AI Studio (API key) and Google Cloud Vertex AI:

```python
from google import genai
from google.genai import types

http_options = types.HttpOptions(
    timeout=40_000,  # 40 seconds in ms
    retry_options=types.HttpRetryOptions(attempts=2, initial_delay=1.0, max_delay=4.0),
)

# Option A: Gemini API Key
client = genai.Client(api_key=api_key, http_options=http_options)

# Option B: Vertex AI (IAM / ADC authentication)
client = genai.Client(vertexai=True, project=project_id, location=location, http_options=http_options)
```

---

## 3. Multimodal Document Understanding (PDFs)

Gemini natively parses PDFs without requiring external OCR or document conversion:

```python
from google.genai import types

pdf_bytes = open("case.pdf", "rb").read()
pdf_part = types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf")

response = client.models.generate_content(
    model="gemini-3.8-flash",
    contents=[pdf_part, "Extract all statutory citations and dates."],
    config=types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=ExtractedCase,
        temperature=0.0,
    ),
)
```

*(Note: For `.docx` or non-standard formats, convert to text with python-docx before sending).*

---

## 4. Grounded Function Calling & Tool Declaration

Ground drafting on real database records using function calling:

```python
def lookup_section(act: str, section: str) -> dict:
    """Tool function available to Gemini."""
    ...

config = types.GenerateContentConfig(
    tools=[lookup_section],
    temperature=0.2,
)

response = client.models.generate_content(
    model="gemini-3.8-flash",
    contents="Draft redlines for the given case.",
    config=config,
)

# Inspect function calls from SDK history
for candidate in response.candidates:
    for part in candidate.content.parts:
        if part.function_call:
            print("Tool call:", part.function_call.name, part.function_call.args)
```

---

## 5. Token Accounting & Traceability

Extract usage metadata for observability and audit pipelines:
```python
meta = getattr(response, "usage_metadata", None)
if meta:
    prompt_tokens = meta.prompt_token_count
    output_tokens = meta.candidates_token_count
```
