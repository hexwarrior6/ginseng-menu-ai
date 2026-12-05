"""Unit tests verifying dish_enter uses unified ask_vlm_json (Gemini/OpenAI) with no legacy zhipuai."""

from __future__ import annotations

import importlib
import sys
import types
from pathlib import Path
from typing import Any, Dict


def _load_dish_enter_with_stubs(monkeypatch):
    """Import pipeline.dish_enter with lightweight stubs for RasPi hardware and MongoDB."""
    # Stub pytz / bson / hardware / database / utils / telemetry when absent in test env
    fake_pytz = types.ModuleType("pytz")
    fake_pytz.UTC = object()
    fake_pytz.timezone = lambda _name: types.SimpleNamespace(localize=lambda dt: dt)

    fake_bson = types.ModuleType("bson")
    fake_bson.ObjectId = lambda x: x

    fake_hw = types.ModuleType("hardware")
    fake_hw_cam = types.ModuleType("hardware.camera")
    fake_raspi_cam = types.ModuleType("hardware.camera.raspberry_camera")
    fake_raspi_cam.capture_image = lambda: None

    fake_db = types.ModuleType("database")
    fake_db.insert_data = lambda *_a, **_kw: "id_1"
    fake_db.get_db_connection = lambda: {}
    fake_db_conn = types.ModuleType("database.db_connection")
    fake_db_conn.insert_data = lambda *_a, **_kw: "id_1"

    class _NoopLogger:
        def log_user_action(self, *args, **kwargs):
            pass

        def log_pipeline_operation(self, *args, **kwargs):
            pass

    fake_utils = types.ModuleType("utils")
    fake_uil = types.ModuleType("utils.user_interaction_logger")
    fake_uil.interaction_logger = _NoopLogger()

    fake_telemetry = types.ModuleType("services.telemetry")
    fake_telemetry.send_telemetry = lambda *_a, **_kw: None

    for name, mod in {
        "pytz": fake_pytz,
        "bson": fake_bson,
        "hardware": fake_hw,
        "hardware.camera": fake_hw_cam,
        "hardware.camera.raspberry_camera": fake_raspi_cam,
        "database": fake_db,
        "database.db_connection": fake_db_conn,
        "utils": fake_utils,
        "utils.user_interaction_logger": fake_uil,
        "services.telemetry": fake_telemetry,
    }.items():
        monkeypatch.setitem(sys.modules, name, mod)

    monkeypatch.delitem(sys.modules, "pipeline.dish_enter", raising=False)
    return importlib.import_module("pipeline.dish_enter")


def test_no_legacy_zhipuai_or_deepseek_references():
    repo_root = Path(__file__).resolve().parents[2]
    dish_enter_src = (repo_root / "src_raspi_app" / "pipeline" / "dish_enter.py").read_text(encoding="utf-8")
    req_txt = (repo_root / "src_raspi_app" / "requirements.txt").read_text(encoding="utf-8")
    root_req_txt = (repo_root / "requirements.txt").read_text(encoding="utf-8")
    env_example = (repo_root / "src_raspi_app" / ".env.example").read_text(encoding="utf-8")

    assert "zhipuai" not in dish_enter_src.lower()
    assert "glm-4.5v" not in dish_enter_src.lower()
    assert "ask_vlm_json" in dish_enter_src

    assert "zhipuai" not in req_txt.lower()
    assert "zhipuai" not in root_req_txt.lower()
    assert "google-genai" in req_txt
    assert "openai" in req_txt

    assert "DEEPSEEK_API_KEY" not in env_example
    assert "ZHIPUAI_API_KEY" not in env_example
    assert "GEMINI_API_KEY" in env_example


def test_capture_and_analyze_dishes_calls_ask_vlm_json(tmp_path: Path, monkeypatch):
    dish_enter = _load_dish_enter_with_stubs(monkeypatch)

    fake_img = tmp_path / "tray.jpg"
    fake_img.write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")

    captured_kwargs: Dict[str, Any] = {}
    saved_payloads = []
    telemetry_events = []

    def _fake_ask_vlm_json(**kwargs):
        captured_kwargs.update(kwargs)
        return {
            "dishes": [
                {
                    "name": "Braised Pork Chop",
                    "category": "Main Dish",
                    "calories": 420.6,
                    "nutrition": {
                        "protein_g": 24.34,
                        "carbs_g": 18.76,
                        "fat_g": 26.12,
                        "fiber_g": 1.24,
                    },
                    "ingredients": ["pork", "soy sauce"],
                    "confidence": 0.93,
                },
                {"invalid": "no-name"},
            ]
        }

    monkeypatch.setattr(dish_enter, "capture_image", lambda: str(fake_img))
    monkeypatch.setattr(dish_enter, "ask_vlm_json", _fake_ask_vlm_json)
    monkeypatch.setattr(dish_enter, "save_dishes_to_database", lambda data: saved_payloads.append(data) or ["obj_1"])
    monkeypatch.setattr(dish_enter, "send_telemetry", lambda token, payload: telemetry_events.append((token, payload)))

    res = dish_enter.capture_and_analyze_dishes()
    assert res is not None
    assert len(res["dishes"]) == 1
    dish = res["dishes"][0]
    assert dish["name"] == "Braised Pork Chop"
    assert dish["calories"] == 420
    assert dish["nutrition"] == {"protein_g": 24.3, "carbs_g": 18.8, "fat_g": 26.1, "fiber_g": 1.2}
    assert captured_kwargs["mime_type"] == "image/jpeg"
    assert captured_kwargs["json_schema"] == dish_enter._DISH_ENTER_VLM_SCHEMA
    assert len(saved_payloads) == 1
    assert len(telemetry_events) == 1
