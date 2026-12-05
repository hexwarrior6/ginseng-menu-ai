"""HTTP JSON contract schemas for Raspberry Pi <-> Orange Pi 5 communication."""

from typing import List, Literal, Optional
from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"] = "ok"
    npu_ready: bool = False
    mode: Literal["standby", "active"] = "standby"
    backend: str = "mock"


class AnalyzeRequest(BaseModel):
    tray_id: str = Field(..., min_length=1, description="Unique tray session ID")
    mode: Literal["before", "after"] = Field(..., description="Pre-meal or post-meal capture")
    user_id: str = Field(default="guest", description="User or RFID card identifier")
    image_base64: Optional[str] = Field(
        default=None,
        description="Optional base64-encoded image for offline/mock testing when camera is absent",
    )


class DishResult(BaseModel):
    name: str
    confidence: float = Field(..., ge=0.0, le=1.0)
    area_ratio: float = Field(..., ge=0.0, le=1.0)
    area_cm2: Optional[float] = Field(default=None, ge=0.0, description="Physical area in cm^2 when ArUco homography is active")
    leftover_ratio: float = Field(..., ge=0.0, le=1.0)
    est_weight_g: float = Field(..., ge=0.0)
    est_energy_wh: float = Field(..., ge=0.0)


class AnalyzeResponse(BaseModel):
    tray_id: str
    mode: Literal["before", "after"]
    source: Literal["edge_npu", "cloud_vlm"]
    inference_ms: int = Field(..., ge=0)
    homography_calibrated: bool = Field(default=False, description="True when 4-corner ArUco perspective rectification succeeded")
    dishes: List[DishResult] = Field(default_factory=list)
    overall_leftover_ratio: float = Field(..., ge=0.0, le=1.0)
    total_leftover_g: float = Field(..., ge=0.0)
    total_wasted_energy_wh: float = Field(..., ge=0.0)
    annotated_image_base64: str = ""
