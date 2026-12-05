# CanteenPulse Edge Vision Service (`src_orangepi_vision`)

Orange Pi 5 (RK3588S NPU) local vision service for **CanteenPulse** (NTU–Infineon Design Innovation Challenge 2026).

## Responsibilities
- Expose HTTP JSON contract on port `8000` for Raspberry Pi 4B (`GET /health`, `POST /api/vision/analyze`).
- Run local instance segmentation (`YOLO11n-seg` / `YOLOv8n-seg`) via pluggable backends (`mock`, `ultralytics`, `rknn`).
- Estimate pre-meal vs. post-meal leftover ratios ($\Delta A_i$), weights ($\hat{W}_i = \rho_i \Delta A_i$), and embodied energy ($E_{\text{waste}}$ in Wh/kWh).
- Route low-confidence or unknown-dish frames to cloud VLM (Gemini API / OpenAI API Structured Output).

## Directory Layout
```text
src_orangepi_vision/
├── app/
│   ├── schemas.py          # Shared API request/response contracts
│   ├── backends/           # mock / ultralytics (.pt/.onnx) / rknn backends
│   ├── cloud/              # Gemini / OpenAI Structured Output VLM fallback
│   └── calibration/        # Mask-to-weight and LCA embodied energy conversion
├── config/
│   ├── vision.yaml         # Service, routing threshold, and backend config
│   └── dishes_lca.yaml     # Target 8 canteen dishes, surface density & LCA factors
├── data/
│   ├── calibration_template.csv
│   └── ablation_log_template.csv
├── models/                 # Local .pt / .onnx / .rknn weights (gitignored)
├── scripts/                # Training, export (pt -> onnx -> rknn), evaluation scripts
└── tests/                  # Contract and unit tests
```
