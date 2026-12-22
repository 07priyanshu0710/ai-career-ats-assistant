import asyncio
import copy
import json
import re
from typing import Any, Dict

_CONCURRENCY_GATES: Dict[str, tuple[asyncio.Semaphore, asyncio.AbstractEventLoop, int]] = {}


def get_concurrency_gate(name: str, limit: int) -> asyncio.Semaphore:
    """Return a process-wide semaphore per provider safe across event-loop lifecycles."""
    loop = asyncio.get_running_loop()
    entry = _CONCURRENCY_GATES.get(name)
    if entry is None or entry[1] is not loop or entry[2] != limit:
        sem = asyncio.Semaphore(max(1, limit))
        _CONCURRENCY_GATES[name] = (sem, loop, limit)
        return sem
    return entry[0]

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.S | re.IGNORECASE)
_FENCED_BLOCK_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)


def validate_response_schema(response_schema: Any) -> None:
    """Validate that response_schema is a plain OpenAPI-subset dict."""
    if not isinstance(response_schema, dict):
        raise ValueError(
            "response_schema must be a plain dict matching the OpenAPI "
            "subset accepted by Gemini's responseSchema (no Pydantic "
            "classes, $defs, anyOf, or type arrays). See app/core/ai/prompts.py."
        )


def supports_strict_schema(schema: Dict[str, Any]) -> bool:
    """Whether every object property in the schema is marked required."""
    schema_type = schema.get("type")
    if schema_type == "object":
        properties = schema.get("properties", {})
        if set(schema.get("required", [])) != set(properties):
            return False
        return all(
            isinstance(value, dict) and supports_strict_schema(value)
            for value in properties.values()
        )
    if schema_type == "array":
        items = schema.get("items", {})
        return isinstance(items, dict) and supports_strict_schema(items)
    return True


def close_schema_objects(schema: Dict[str, Any]) -> Dict[str, Any]:
    """Copy a schema and set additionalProperties=False on all object nodes."""
    closed = copy.deepcopy(schema)

    def _walk(node: Dict[str, Any]) -> None:
        if node.get("type") == "object":
            node["additionalProperties"] = False
            for value in node.get("properties", {}).values():
                if isinstance(value, dict):
                    _walk(value)
        elif node.get("type") == "array" and isinstance(node.get("items"), dict):
            _walk(node["items"])

    _walk(closed)
    return closed


def clean_json_response(text: str) -> str:
    """
    Strips markdown code block formatting (e.g., ```json ... ```)
    from the returned LLM string if present.
    """
    text = text.strip()
    if text.startswith("```json"):
        text = text[7:]
    elif text.startswith("```"):
        text = text[3:]
    if text.endswith("```"):
        text = text[:-3]
    return text.strip()


def extract_json(text: str) -> Any:
    """
    Parses an LLM JSON response into a Python object, tolerating <think> tags,
    fenced code blocks, and prose wrappers. Raises ValueError if no valid JSON
    can be extracted.
    """
    if not isinstance(text, str) or not text.strip():
        raise ValueError("LLM response did not contain valid JSON")

    stripped = _THINK_BLOCK_RE.sub("", text).strip()
    cleaned = clean_json_response(stripped)
    try:
        return json.loads(cleaned)
    except (json.JSONDecodeError, TypeError):
        pass

    for match in _FENCED_BLOCK_RE.finditer(stripped):
        candidate = match.group(1).strip()
        if candidate:
            try:
                return json.loads(candidate)
            except json.JSONDecodeError:
                pass

    obj_pos = cleaned.find("{")
    arr_pos = cleaned.find("[")
    delimiters = (
        (("[", "]"), ("{", "}"))
        if arr_pos != -1 and (obj_pos == -1 or arr_pos < obj_pos)
        else (("{", "}"), ("[", "]"))
    )
    for open_ch, close_ch in delimiters:
        start = cleaned.find(open_ch)
        end = cleaned.rfind(close_ch)
        if start != -1 and end > start:
            try:
                return json.loads(cleaned[start:end + 1])
            except json.JSONDecodeError:
                pass
    raise ValueError("LLM response did not contain valid JSON")
