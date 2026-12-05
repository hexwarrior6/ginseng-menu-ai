"""Cloud VLM fallback adapter (Gemini API primary, OpenAI API secondary)."""

from __future__ import annotations

import base64
import json
import os
from typing import Any, Dict, List, Optional

from ..backends.base import RawDetection


_VLM_RESPONSE_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "dishes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Snake_case dish identifier (use known dish names when matching).",
                    },
                    "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                    "area_ratio": {
                        "type": "number",
                        "minimum": 0.0,
                        "maximum": 1.0,
                        "description": "Estimated fraction of total tray area occupied by this dish.",
                    },
                },
                "required": ["name", "confidence", "area_ratio"],
            },
        }
    },
    "required": ["dishes"],
}


class CloudVLMFallback:
    """Routes low-confidence or unknown-dish tray frames to Gemini / OpenAI Structured Output."""

    def __init__(
        self,
        provider: str = "gemini",
        gemini_model: str = "gemini-4-hydrogen",
        openai_model: str = "gpt-4o-mini",
        known_dishes: Optional[List[str]] = None,
    ):
        self.provider = (os.getenv("CLOUD_AI_PROVIDER") or provider).strip().lower()
        self.gemini_model = os.getenv("GEMINI_VISION_MODEL") or gemini_model
        self.openai_model = os.getenv("OPENAI_VISION_MODEL") or openai_model
        self.known_dishes = known_dishes or []

    def _build_prompt(self, mode: str) -> str:
        known_str = ", ".join(self.known_dishes) if self.known_dishes else "steamed_rice, braised_pork"
        return (
            f"You are CanteenPulse's cloud vision fallback analyzing a top-down canteen tray photo "
            f"(capture mode: '{mode}'). Identify all visible food items on the tray and estimate "
            f"each dish's occupied fraction of the usable tray area (area_ratio in [0, 1]). "
            f"Prefer these canonical snake_case dish names when applicable: [{known_str}]. "
            f"If a new dish is present, assign a concise snake_case name. Return strictly valid JSON."
        )

    @staticmethod
    def _parse_detections(raw_json_text: str) -> List[RawDetection]:
        text = (raw_json_text or "").strip()
        if text.startswith("```"):
            lines = text.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            text = "\n".join(lines).strip()

        payload = json.loads(text)
        out: List[RawDetection] = []
        for item in payload.get("dishes", []):
            out.append(
                RawDetection(
                    name=str(item["name"]).strip().lower().replace(" ", "_"),
                    confidence=round(min(max(float(item["confidence"]), 0.0), 1.0), 4),
                    area_ratio=round(min(max(float(item["area_ratio"]), 0.0), 1.0), 4),
                )
            )
        return out

    def analyze(
        self,
        image_bytes: Optional[bytes],
        *,
        mode: str,
        mime_type: str = "image/jpeg",
    ) -> List[RawDetection]:
        """
        Call Gemini (default) or OpenAI VLM with Structured Output JSON.
        If no API key or image is present in offline mock mode, raises RuntimeError so caller can handle gracefully.
        """
        if not image_bytes:
            raise RuntimeError("No image bytes provided for cloud VLM fallback.")

        image_b64 = base64.b64encode(image_bytes).decode("utf-8")
        prompt = self._build_prompt(mode)

        if self.provider == "gemini":
            from google import genai

            use_vertex = os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "false").strip().lower() in ("1", "true", "yes")
            api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
            project = (os.getenv("GOOGLE_CLOUD_PROJECT") or "").strip()
            location = (os.getenv("GOOGLE_CLOUD_LOCATION") or "global").strip()

            if use_vertex:
                if project:
                    client_kwargs: Dict[str, Any] = {
                        "vertexai": True,
                        "project": project,
                        "location": location,
                    }
                    if api_key:
                        client_kwargs["api_key"] = api_key
                    client = genai.Client(**client_kwargs)
                elif api_key:
                    client = genai.Client(vertexai=True, api_key=api_key)
                else:
                    raise RuntimeError("GOOGLE_GENAI_USE_VERTEXAI=true requires GEMINI_API_KEY or GOOGLE_CLOUD_PROJECT.")
            else:
                if not api_key:
                    raise RuntimeError("GEMINI_API_KEY is not configured.")
                client = genai.Client(api_key=api_key)

            interaction = client.interactions.create(
                model=self.gemini_model,
                input=[
                    {"type": "text", "text": prompt},
                    {"type": "image", "data": image_b64, "mime_type": mime_type},
                ],
                response_format={
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": _VLM_RESPONSE_SCHEMA,
                },
            )
            return self._parse_detections(interaction.output_text or "{}")

        if self.provider == "openai":
            api_key = os.getenv("OPENAI_API_KEY")
            if not api_key:
                raise RuntimeError("OPENAI_API_KEY is not configured.")
            from openai import OpenAI

            client = OpenAI(api_key=api_key)
            resp = client.chat.completions.create(
                model=self.openai_model,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:{mime_type};base64,{image_b64}"},
                            },
                        ],
                    }
                ],
                temperature=0.2,
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": "canteen_tray_dishes",
                        "schema": _VLM_RESPONSE_SCHEMA,
                        "strict": False,
                    },
                },
            )
            return self._parse_detections(resp.choices[0].message.content or "{}")

        raise ValueError(f"Unsupported cloud VLM provider: {self.provider}")
