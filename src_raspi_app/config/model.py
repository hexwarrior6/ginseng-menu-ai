"""
Model configuration loader for CanteenPulse (Raspberry Pi tier).
"""

import os
from pathlib import Path
import yaml

CONFIG_PATH = Path(__file__).parent / "model.yaml"

with open(CONFIG_PATH, "r", encoding="utf-8") as file:
    config = yaml.safe_load(file) or {}

local_model = config.get("local_model", {})
edge_vision = config.get("edge_vision", {})
vision_model = config.get("vision_model", {})
text_model = config.get("text_model", {})
preference_system = config.get("preference_system", {})

# Allow environment variable overrides for rapid switching between Gemini / OpenAI
if os.getenv("CLOUD_AI_PROVIDER"):
    provider_override = os.getenv("CLOUD_AI_PROVIDER").strip().lower()
    vision_model["provider"] = provider_override
    text_model["provider"] = provider_override

if os.getenv("GEMINI_VISION_MODEL") and vision_model.get("provider") == "gemini":
    vision_model["model_name"] = os.getenv("GEMINI_VISION_MODEL").strip()

if os.getenv("GEMINI_TEXT_MODEL") and text_model.get("provider") == "gemini":
    text_model["model_name"] = os.getenv("GEMINI_TEXT_MODEL").strip()

if os.getenv("OPENAI_VISION_MODEL"):
    vision_model["openai_model_name"] = os.getenv("OPENAI_VISION_MODEL").strip()

if os.getenv("OPENAI_TEXT_MODEL"):
    text_model["openai_model_name"] = os.getenv("OPENAI_TEXT_MODEL").strip()

if os.getenv("ORANGEPI_VISION_URL"):
    edge_vision["base_url"] = os.getenv("ORANGEPI_VISION_URL").strip()
