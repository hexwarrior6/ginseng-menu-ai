"""Quick smoke test for unified Gemini/OpenAI LLM service."""

import os
from llm_service import ask_llm, ask_llm_json


if __name__ == "__main__":
    provider = os.getenv("CLOUD_AI_PROVIDER", "gemini")
    print(f"Testing CanteenPulse LLM service (provider={provider})...\n")

    reply = ask_llm("用一句话给出食堂减少食物浪费的份量建议。")
    print("Text reply:\n", reply, "\n")

    schema = {
        "type": "object",
        "properties": {
            "recommended_portion": {"type": "string", "enum": ["small", "regular", "large"]},
            "reason": {"type": "string"},
        },
        "required": ["recommended_portion", "reason"],
    }
    structured = ask_llm_json(
        "该用户过去 5 顿米饭平均剩菜率为 38%，请给出今天米饭的推荐份量与简短理由。",
        json_schema=schema,
    )
    print("Structured JSON reply:\n", structured)
