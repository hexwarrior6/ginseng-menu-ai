# Scripts

Planned scripts for Member A:
- `train_yolo_seg.py`: Train / fine-tune YOLO11n-seg or YOLOv8n-seg on target canteen dishes.
- `export_model.py`: Export `.pt` -> `.onnx` (and `.rknn` conversion helper for RK3588S).
- `evaluate_calibration.py`: Fit surface density $\rho_i$ and compute MAE error table from `data/calibration_template.csv`.
- `evaluate_ablation.py`: Summarize Edge-Only vs Cloud-Only vs Hybrid latency, accuracy, and cloud savings from `data/ablation_log_template.csv`.
