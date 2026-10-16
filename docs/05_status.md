# Project Status — Implementation Matrix

Last updated: October 2026

---

## ✅ Implemented Features

### Core Detection Pipeline
- [x] **2-Tier CPU→GPU architecture** — CPU motion gate prevents unnecessary GPU usage when scenes are static
- [x] **Multi-Model Support** — Supports YOLO11 Nano, Small, Medium, and Large (`yolo11n.pt`, `yolo11s.pt`, `yolo11m.pt`, `yolo11l.pt`)
- [x] **Zero-Drop Tracking Policy** — ByteTrack paired with internal spatial provisional track ID generator guarantees detections are never dropped
- [x] **Calibrated Perimeter Confidence (`conf: 0.15`)** — Tuned for distant CCTV human detection where deep networks assign lower logits
- [x] **Adaptive Surveillance Resolution (`imgsz`)** — Auto-resolves frame aspect ratio up to 1280px to avoid downscaling distant humans into sub-15px blobs
- [x] **HD Boost / Low-Pixel Quality Enhancement** — CLAHE contrast balancing and Lanczos upscaling for grainy or older CCTV cameras
- [x] **Adaptive Tier-1 CPU Motion Gate** — Dynamic area-scaled thresholding (`motion_threshold: auto`) and motion linger window (`motion_linger: 2.0s`)
- [x] **Direct YouTube Stream & Loop** — Real-time infinite looping of YouTube URLs via `yt-dlp` without downloading to disk
- [x] **3-Class Detection Buckets** — Human (person), Animal (9 species), Object/Vehicle (8 types)
- [x] **Interactive ROI Polygon Masking** — Dual-mode spatial triggers (feet for humans/animals, centroid for vehicles)
- [x] **Tripwire Fallback Mode** — Directional virtual line-crossing when no ROI polygon is set
- [x] **Adaptive GPU Batching** — Semaphore limits concurrent GPU access and throttles under system CPU/GPU load

### Web Dashboard & Management
- [x] **Dynamic Stream Grid** — Streams render dynamically via `/api/streams`; add/remove cameras live without restarts
- [x] **In-Stream Model Hot-Swapping** — Live dropdown selector to switch YOLO11n/s/m/l directly on each camera card
- [x] **Interactive ROI Drawing Tool** — Click-to-draw polygon canvas on live video, double-click to close, instant backend sync
- [x] **Per-Camera Toggles** — Sound mute/unmute, Split-screen motion mask view, HD Boost toggle, Incident Clips toggle
- [x] **Synthesized Web Audio Alarms** — Distinct alarm frequencies for humans (siren), animals (chirp), and objects (pulse)
- [x] **Live WebSocket Event Feed** — Real-time alerts with confidence scores, class icons, and snapshot previews
- [x] **System Resource Telemetry** — Live CPU %, RAM %, and GPU status indicators
- [x] **Power Off / Shutdown Button** — Graceful server shutdown from browser

### Storage & Standalone Packaging
- [x] **Forensic Intrusion Logging** — Persistent logging to `logs/intrusions.log` and disk snapshots in `snapshots/`
- [x] **Incident Video Clip Recording** — Pre- and post-roll video buffering via `clip_recorder.py`
- [x] **Standalone Packaging Utility (`export.py` / `export.bat`)** — Build portable distributions with selectable models and feature flags
- [x] **Windows Quick Launcher (`start.bat`)** — One-click venv activation, server start, and browser launch
- [x] **Diagnostic & Benchmark Suite (`test_enhancement_benchmark.py`)** — Automated evaluation of HD Boost and zero-drop tracking

---

## 🔮 Future Roadmap / Enhancements

- [ ] Multi-node distributed worker cluster for 100+ camera enterprise deployments
- [ ] RTSP re-streaming server for VMS/NVR downstream integration
- [ ] Custom fine-tuned weights for specific nighttime thermal camera feeds
