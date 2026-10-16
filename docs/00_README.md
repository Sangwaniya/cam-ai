# Camai — Perimeter Intrusion Detection System (PIDS) Documentation

## What Is This?

Camai is an AI-powered **Perimeter Intrusion Detection System** built for real-time security surveillance. It processes live camera feeds (YouTube links on loop, RTSP, MJPEG, local webcam, or video files), detects humans, animals, and objects using GPU-accelerated AI (YOLOv11), and raises instant audio+visual alerts when something enters a user-defined security zone.

## Key Capabilities

| Feature | Description |
|---------|-------------|
| **Multi-Camera Support** | Process multiple simultaneous video streams in real time |
| **YouTube Video Streaming** | Stream any YouTube URL directly on an infinite loop (zero disk download via yt-dlp) |
| **2-Tier Detection Pipeline** | CPU motion gate → GPU AI scanner (saves GPU cycles by up to 80%) |
| **Multi-Model Support** | Hot-swap between YOLO11 Nano, Small, Medium, or Large per camera feed live |
| **HD Boost (Low-Pixel Mode)** | Built-in CLAHE contrast balancing and Lanczos upscaling for grainy/older CCTV feeds |
| **Zero-Drop Tracking** | ByteTrack with spatial provisional ID fallback prevents dropping distant/untracked targets |
| **ROI Boundary Drawing** | Users draw custom security zones directly on the live dashboard |
| **Live ROI Enforcement** | ROI updates push to the backend instantly — no restart needed |
| **3-Class Detection** | Humans 🚨, Animals 🐾, Objects/Vehicles 📦 — each with distinct alarm sounds |
| **Incident Video Clips** | Automatically buffers and saves pre/post incident video clips |
| **Intrusion Logging** | Every breach is logged to `logs/intrusions.log` with full metadata and snapshots |
| **Split-Screen Debug View** | Left pane shows CPU motion mask, right pane shows AI detections |
| **Adaptive GPU Batching** | Concurrent GPU access is throttled to prevent memory exhaustion |
| **Standalone Distribution** | Built-in packaging tool (`export.py` / `export.bat`) with selectable model weights and feature flags |

## Quick Start

```bash
# 1. Create virtual environment
python -m venv .venv
# On Windows:
.venv\Scripts\activate
# On Linux / macOS:
source .venv/bin/activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run the server
python app.py
# Or on Windows, double-click start.bat

# 4. Open the dashboard
open http://localhost:8000
```

> **Note:** The default `config.yaml` ships with **no cameras configured**. On first launch the dashboard will prompt you to add a video source (YouTube link, RTSP, MJPEG/HTTP, local file, or webcam index). Cameras can be added/removed live via the **➕ Add Camera** button and are persisted to `config.yaml`. See `config.example.yaml` for the full configuration format.

## Tech Stack

- **Backend**: Python 3.10+, FastAPI, Uvicorn, OpenCV, Ultralytics YOLOv11, yt-dlp, NumPy
- **Frontend**: Vanilla HTML5/CSS/JS, Web Audio API, Canvas API, WebSocket
- **AI Models**: `yolo11n.pt`, `yolo11s.pt`, `yolo11m.pt`, `yolo11l.pt` with ByteTrack for zero-drop tracking
- **Streaming**: MJPEG over HTTP for video, WebSocket for real-time event push

## Project Structure

```
Camai/
├── app.py                      # FastAPI web server — routes, WebSocket, API endpoints
├── pipeline.py                 # Per-stream worker thread — orchestrates Tier-1 → Tier-2
├── motion.py                   # Tier-1 CPU motion detector (adaptive background subtraction + ROI masking)
├── detector.py                 # Tier-2 GPU object detector (YOLOv11 + ByteTrack + provisional IDs)
├── preprocessor.py             # Low-pixel HD Boost module (CLAHE + Lanczos upscaling)
├── models_manager.py           # Model catalog, weight locator, and feature flag manager
├── batch_scheduler.py          # Semaphore-based GPU access throttle & load governor
├── tripwire.py                 # Virtual tripwire line-crossing detector
├── clip_recorder.py            # Incident clip video recording buffer
├── events_store.py             # In-memory and persisted incident event store
├── export.py                   # Standalone packaging & feature flag export tool
├── export.bat                  # Windows batch launcher for export.py
├── start.bat                   # Windows one-click virtual environment launcher
├── test_enhancement_benchmark.py # Automated diagnostic & benchmark suite
├── config.yaml                 # All configuration — streams, classes, buckets, ROI
├── config.example.yaml         # Reference configuration with full documentation
├── requirements.txt            # Python dependencies
├── static/
│   └── index.html              # Full dashboard UI — drawing tool, toggles, event feed
├── logs/
│   └── intrusions.log          # Persistent intrusion event log
├── docs/                       # System documentation folder
│   ├── 00_README.md            # ← You are here
│   ├── 01_architecture.md      # System architecture and data flow
│   ├── 02_modules.md           # Detailed module-by-module reference
│   ├── 03_api.md               # API endpoint documentation
│   ├── 04_config.md            # Configuration reference
│   └── 05_status.md            # Current status and roadmap
```

## For AI Assistants

If you are an AI tool picking up this project, start with:
1. **[05_status.md](./05_status.md)** — What has been built, what works, what's next
2. **[01_architecture.md](./01_architecture.md)** — How the whole system fits together
3. **[02_modules.md](./02_modules.md)** — Every file, class, function, and line reference
4. **[03_api.md](./03_api.md)** — All HTTP/WebSocket endpoints
5. **[04_config.md](./04_config.md)** — How to configure streams, ROI, classes, and system tuning
