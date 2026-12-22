
import json
import os
import re
import time
from typing import Optional, Type, TypeVar

from dotenv import load_dotenv
from google import genai
from google.genai import types, errors
from pydantic import BaseModel, ValidationError

load_dotenv()

T = TypeVar("T", bound=BaseModel)

# Prefer env override; fall back through Gemini flash tiers.
# Latest supported free-tier and high-throughput Gemini models.
DEFAULT_MODELS = [
    m.strip()
    for m in os.getenv(
        "GEMINI_MODEL",
        "gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.8-flash,gemini-3.5-flash",
    ).split(",")
    if m.strip()
]

_api_key = os.getenv("GEMINI_API_KEY")
client = genai.Client(api_key=_api_key) if _api_key else None
MODEL = DEFAULT_MODELS[0]


class LLMError(RuntimeError):
    """Raised when all providers/models fail."""


def _ensure_client() -> genai.Client:
    if client is None:
        raise LLMError(
            "GEMINI_API_KEY is not set. Copy .env.example to .env and add your key."
        )
    return client


def ask_llm(prompt: str, retries: int = 3, models: Optional[list[str]] = None) -> str:
    """Plain-text LLM call with retries and model fallbacks."""
    active_client = _ensure_client()
    model_list = models or DEFAULT_MODELS
    last_error: Exception | None = None

    for model in model_list:
        for attempt in range(retries):
            try:
                response = active_client.models.generate_content(
                    model=model,
                    contents=prompt,
                    config=types.GenerateContentConfig(temperature=0),
                )
                text = (response.text or "").strip()
                if not text:
                    raise LLMError(f"Empty response from model {model}")
                return text
            except errors.ServerError as exc:
                last_error = exc
                msg = str(exc).lower()
                if "503" in msg or "unavailable" in msg or "high demand" in msg:
                    print(f"Model {model} high demand ({exc}), trying next fallback...")
                    break
                wait = 2 ** attempt
                print(f"Model {model} busy ({exc}), retrying in {wait}s...")
                time.sleep(wait)
            except Exception as exc:  # noqa: BLE001 - surface provider errors cleanly
                last_error = exc
                # Invalid / unavailable model: try next candidate immediately.
                msg = str(exc).lower()
                if "not found" in msg or "not available" in msg or "404" in msg or "no longer available" in msg:
                    print(f"Model {model} unavailable, trying next fallback...")
                    break
                if attempt == retries - 1:
                    break
                wait = 2 ** attempt
                print(f"LLM error on {model}: {exc}; retrying in {wait}s...")
                time.sleep(wait)

    raise LLMError(f"All LLM attempts failed. Last error: {last_error}")


def _extract_json_object(text: str) -> str:
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fenced:
        return fenced.group(1)
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        return text[start : end + 1]
    return text


def ask_llm_json(
    prompt: str,
    schema: Type[T],
    retries: int = 3,
    models: Optional[list[str]] = None,
) -> T:
    """Ask the LLM for JSON and validate it into a Pydantic model."""
    json_prompt = (
        prompt
        + "\n\nReturn ONLY valid JSON matching this schema fields: "
        + json.dumps(schema.model_json_schema(), indent=2)
        + "\nNo markdown, no commentary."
    )
    last_error: Exception | None = None
    for _ in range(2):
        raw = ask_llm(json_prompt, retries=retries, models=models)
        try:
            payload = json.loads(_extract_json_object(raw))
            return schema.model_validate(payload)
        except (json.JSONDecodeError, ValidationError) as exc:
            last_error = exc
            json_prompt = (
                prompt
                + "\n\nYour previous answer was invalid JSON for the required schema. "
                + f"Validation error: {exc}\n"
                + "Return ONLY corrected valid JSON."
            )
    raise LLMError(f"Failed to parse structured LLM output: {last_error}")
