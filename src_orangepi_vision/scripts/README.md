# Scripts

Member A tooling scripts:
- `train_yolo_seg.py`: Train / fine-tune YOLO11n-seg or YOLOv8n-seg on target canteen dishes.
- `export_model.py`: Export `.pt` -> `.onnx` (and `.rknn` conversion helper for RK3588S).
- `evaluate_calibration.py`: Fit surface density $\rho_i$ and compute MAE error table from `data/calibration_template.csv`.
- `evaluate_ablation.py`: Summarize Edge-Only vs Cloud-Only vs Hybrid latency, accuracy, and cloud savings from `data/ablation_log_template.csv`.
- `generate_aruco_mat.py`: Generate printable A4 landscape ArUco (`DICT_4X4_50`) tray calibration mat (PNG + optional PDF) for metric homography and physical area ($\text{cm}^2$) estimation.
- `export_hard_samples.py`: Summarize active-learning hard samples captured from cloud VLM fallbacks (`data/hard_samples/`) and export fine-tuning manifests (JSON/CSV/Markdown).
