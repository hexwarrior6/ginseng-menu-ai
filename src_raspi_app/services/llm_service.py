"""
Unified Cloud LLM / VLM Service for CanteenPulse.

Replaces legacy DeepSeek-V3.2 and GLM-4.5V with:
- Primary: Google Gemini API (`google-genai` Interactions API, default `gemini-4-hydrogen`)
- Secondary / Switchable: OpenAI API (Structured Output JSON, default `gpt-4o-mini`)
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

from dotenv import load_dotenv

load_dotenv()

try:
    from config.model import text_model as _TEXT_CFG
    from config.model import vision_model as _VISION_CFG
except Exception:
    _TEXT_CFG = {}
    _VISION_CFG = {}


def _resolve_provider(provider: Optional[str], cfg: Dict[str, Any]) -> str:
    chosen = (
        provider
        or os.getenv("CLOUD_AI_PROVIDER")
        or cfg.get("provider")
        or "gemini"
    )
    return str(chosen).strip().lower()


def _resolve_model(provider: str, model: Optional[str], cfg: Dict[str, Any], is_vision: bool) -> str:
    if model:
        return model
    if provider == "gemini":
        env_key = "GEMINI_VISION_MODEL" if is_vision else "GEMINI_TEXT_MODEL"
        return os.getenv(env_key) or cfg.get("model_name") or "gemini-4-hydrogen"
    if provider == "openai":
        env_key = "OPENAI_VISION_MODEL" if is_vision else "OPENAI_TEXT_MODEL"
        return os.getenv(env_key) or cfg.get("openai_model_name") or "gpt-4o-mini"
    raise ValueError(f"Unsupported cloud AI provider: {provider}")


def _extract_json_dict(raw_text: str) -> Dict[str, Any]:
    text = (raw_text or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return json.loads(text)


def _build_gemini_client():
    """
    Create google-genai Client supporting both:
    1) Gemini Developer API (AI Studio / GCP-billed project API key)
    2) Enterprise Vertex AI (`GOOGLE_GENAI_USE_VERTEXAI=true` with API key or GCP project/location)
    """
    from google import genai

    use_vertex = os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "false").strip().lower() in ("1", "true", "yes")
    api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    project = (os.getenv("GOOGLE_CLOUD_PROJECT") or "").strip()
    location = (os.getenv("GOOGLE_CLOUD_LOCATION") or "global").strip()

    if use_vertex:
        if api_key and not project:
            return genai.Client(vertexai=True, api_key=api_key)
        if project:
            kwargs: Dict[str, Any] = {"vertexai": True, "project": project, "location": location}
            if api_key:
                kwargs["api_key"] = api_key
            return genai.Client(**kwargs)
        raise RuntimeError(
            "GOOGLE_GENAI_USE_VERTEXAI=true requires GEMINI_API_KEY and/or GOOGLE_CLOUD_PROJECT."
        )

    if not api_key:
        raise RuntimeError("Missing GEMINI_API_KEY (or GOOGLE_API_KEY) environment variable.")
    return genai.Client(api_key=api_key)


def _call_gemini(
    prompt: str,
    model_name: str,
    *,
    system_instruction: Optional[str] = None,
    image_base64: Optional[str] = None,
    mime_type: str = "image/jpeg",
    json_schema: Optional[Dict[str, Any]] = None,
) -> str:
    client = _build_gemini_client()

    if image_base64:
        content_input: Any = [
            {"type": "text", "text": prompt},
            {
                "type": "image",
                "data": image_base64,
                "mime_type": mime_type,
            },
        ]
    else:
        content_input = prompt

    kwargs: Dict[str, Any] = {
        "model": model_name,
        "input": content_input,
    }
    if system_instruction:
        kwargs["system_instruction"] = system_instruction
    if json_schema:
        kwargs["response_format"] = {
            "type": "text",
            "mime_type": "application/json",
            "schema": json_schema,
        }

    interaction = client.interactions.create(**kwargs)
    return (interaction.output_text or "").strip()


def _call_openai(
    prompt: str,
    model_name: str,
    *,
    system_instruction: Optional[str] = None,
    image_base64: Optional[str] = None,
    mime_type: str = "image/jpeg",
    json_schema: Optional[Dict[str, Any]] = None,
    temperature: float = 0.3,
) -> str:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("Missing OPENAI_API_KEY environment variable.")

    from openai import OpenAI

    client = OpenAI(api_key=api_key)
    messages = []
    if system_instruction:
        messages.append({"role": "system", "content": system_instruction})

    if image_base64:
        user_content: Any = [
            {"type": "text", "text": prompt},
            {
                "type": "image_url",
                "image_url": {"url": f"data:{mime_type};base64,{image_base64}"},
            },
        ]
    else:
        user_content = prompt

    messages.append({"role": "user", "content": user_content})

    kwargs: Dict[str, Any] = {
        "model": model_name,
        "messages": messages,
        "temperature": temperature,
    }
    if json_schema:
        kwargs["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": "structured_output",
                "schema": json_schema,
                "strict": False,
            },
        }

    resp = client.chat.completions.create(**kwargs)
    return (resp.choices[0].message.content or "").strip()


def ask_llm(
    prompt: str,
    *,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    system_instruction: Optional[str] = None,
) -> str:
    """
    Backward-compatible text generation entrypoint (replaces DeepSeek `ask_llm`).
    """
    chosen_provider = _resolve_provider(provider, _TEXT_CFG)
    model_name = _resolve_model(chosen_provider, model, _TEXT_CFG, is_vision=False)

    if chosen_provider == "gemini":
        return _call_gemini(
            prompt,
            model_name,
            system_instruction=system_instruction,
        )
    if chosen_provider == "openai":
        return _call_openai(
            prompt,
            model_name,
            system_instruction=system_instruction,
            temperature=float(_TEXT_CFG.get("temperature", 0.5)),
        )
    raise ValueError(f"Unsupported provider: {chosen_provider}")


def ask_llm_json(
    prompt: str,
    json_schema: Dict[str, Any],
    *,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    system_instruction: Optional[str] = None,
) -> Dict[str, Any]:
    """Text generation with Structured Output JSON."""
    chosen_provider = _resolve_provider(provider, _TEXT_CFG)
    model_name = _resolve_model(chosen_provider, model, _TEXT_CFG, is_vision=False)

    if chosen_provider == "gemini":
        raw = _call_gemini(
            prompt,
            model_name,
            system_instruction=system_instruction,
            json_schema=json_schema,
        )
    elif chosen_provider == "openai":
        raw = _call_openai(
            prompt,
            model_name,
            system_instruction=system_instruction,
            json_schema=json_schema,
            temperature=float(_TEXT_CFG.get("temperature", 0.3)),
        )
    else:
        raise ValueError(f"Unsupported provider: {chosen_provider}")

    return _extract_json_dict(raw)


def ask_vlm_json(
    prompt: str,
    image_base64: str,
    json_schema: Dict[str, Any],
    *,
    mime_type: str = "image/jpeg",
    provider: Optional[str] = None,
    model: Optional[str] = None,
    system_instruction: Optional[str] = None,
) -> Dict[str, Any]:
    """Multimodal vision analysis returning Structured Output JSON (replaces GLM-4.5V)."""
    chosen_provider = _resolve_provider(provider, _VISION_CFG)
    model_name = _resolve_model(chosen_provider, model, _VISION_CFG, is_vision=True)

    if chosen_provider == "gemini":
        raw = _call_gemini(
            prompt,
            model_name,
            system_instruction=system_instruction,
            image_base64=image_base64,
            mime_type=mime_type,
            json_schema=json_schema,
        )
    elif chosen_provider == "openai":
        raw = _call_openai(
            prompt,
            model_name,
            system_instruction=system_instruction,
            image_base64=image_base64,
            mime_type=mime_type,
            json_schema=json_schema,
            temperature=float(_VISION_CFG.get("temperature", 0.2)),
        )
    else:
        raise ValueError(f"Unsupported provider: {chosen_provider}")

    return _extract_json_dict(raw)


def encode_image_file_base64(image_path: str | Path) -> str:
    """Helper to encode a local image file to base64 string."""
    with open(image_path, "rb") as f:
        return base64.b64encode(f.read()).decode("utf-8")
