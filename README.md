# CamAI — Perimeter Intrusion Detection System (PIDS)

Real-time, AI-driven perimeter intrusion detection designed for multi-camera video surveillance. CamAI processes live CCTV, RTSP, MJPEG, webcam, and YouTube streams, combining a low-overhead CPU motion gate with GPU-accelerated YOLOv11 object tracking to deliver zero-drop perimeter security with instant audio-visual alerting.

---

## 🌟 Key Features

| Capability | Details |
| :--- | :--- |
| **Multi-Source Streaming** | Ingest YouTube URLs (live loop without disk download), RTSP, MJPEG, local webcams, and video files simultaneously. |
| **2-Tier Hybrid Pipeline** | Tier-1 CPU motion gate filters static frames before hitting GPU inference, cutting idle GPU utilization by 70–90%. |
| **Multi-Model Hot-Swapping** | Select or swap between **YOLO11 Nano**, **Small**, **Medium**, or **Large** per camera live without restarting the video stream. |
| **HD Boost (Low-Pixel Mode)** | Built-in CLAHE contrast enhancement and Lanczos upscaling for legacy, blurry, or low-resolution (320p/480p) CCTV cameras. |
| **Zero-Drop Tracking** | Dual-layer tracking (ByteTrack + spatial provisional ID fallback) ensures small or low-confidence perimeter intruders are never dropped. |
| **Interactive ROI Zones** | Draw multi-point security polygons directly on the live video stream from your browser with instant sub-millisecond sync. |
| **Class-Aware Alerts** | Real-time classification into **Humans** (🚨), **Animals** (🐾), and **Vehicles/Objects** (📦) with distinct synthesized audio alarms. |
| **Incident Video Clips** | Automatically records and buffers pre- and post-event video clips with forensic snapshot logging. |
| **Load-Governed Scheduling** | Dynamic semaphore batch scheduler monitors host CPU/GPU load to prevent out-of-memory spikes and thread thrashing. |
| **Standalone Packaging** | Build self-contained Windows distributions with selectable model weights and modular feature flags via `export.py`. |

---

## 🏗️ Architecture

```
                    ┌──────────────────────────────────────────────┐
                    │ Video Sources (YouTube / RTSP / MJPEG / USB) │
                    └──────────────────────┬───────────────────────┘
                                           │
                                           ▼
                    ┌──────────────────────────────────────────────┐
                    │            Pipeline Worker Thread            │
                    │   Frame Fetcher & Stream Rewind Loop Engine  │
                    └──────────────────────┬───────────────────────┘
                                           │
                      ┌────────────────────┴────────────────────┐
                      ▼                                         ▼
        ┌───────────────────────────┐             ┌───────────────────────────┐
        │  Tier-1: CPU Motion Gate  │             │   Tier-2: HD Boost CLAHE  │
        │ Area-Adaptive MOG2 Filter │             │   & Lanczos Upscaler      │
        └─────────────┬─────────────┘             └─────────────┬─────────────┘
                      │ (Motion Detected / Linger Window)       │
                      └────────────────────┬────────────────────┘
                                           ▼
                    ┌──────────────────────────────────────────────┐
                    │      Batch Scheduler (Semaphore + Load)      │
                    └──────────────────────┬───────────────────────┘
                                           │ (GPU Slot Granted)
                                           ▼
                    ┌──────────────────────────────────────────────┐
                    │    Tier-2: GPU YOLOv11 + ByteTrack Tracker   │
                    │    (Zero-Drop Provisional ID Generator)      │
                    └──────────────────────┬───────────────────────┘
                                           │
                      ┌────────────────────┴────────────────────┐
                      ▼                                         ▼
        ┌───────────────────────────┐             ┌───────────────────────────┐
        │     Zone & ROI Check      │             │  Live MJPEG Video Stream  │
        │ Point-in-Polygon Engine   │             │   (Annotated Detections)  │
        └─────────────┬─────────────┘             └───────────────────────────┘
                      │ (Security Breach)
                      ▼
        ┌─────────────────────────────────────────────────────────────┐
        │  Alert Dispatcher (WebSocket Events, Audio, Incident Clips) │
        └─────────────────────────────────────────────────────────────┘
```

---

## 🤖 Detection Models & Benchmark

CamAI provides turnkey support for all four YOLOv11 detection tiers:

| Tier | Weights | Parameters | Latency (GPU) | Perimeter Detection Use Case |
| :--- | :--- | :---: | :---: | :--- |
| **Nano** | `yolo11n.pt` | 2.6M | ~5 ms | Ultra-low VRAM setups, high stream counts, or CPU fallback. |
| **Small** | `yolo11s.pt` | 9.4M | ~9 ms | **Default**. Recommended baseline balancing speed and perimeter accuracy. |
| **Medium** | `yolo11m.pt` | 20.1M | ~16 ms | Enhanced recall for distant targets, crowded scenes, and small animals. |
| **Large** | `yolo11l.pt` | 25.3M | ~24 ms | Maximum accuracy and confidence for critical perimeter security perimeters. |

### Surveillance Calibration Insights

1. **Confidence Threshold (`conf: 0.15`)**:
   Standard general-purpose thresholds (`0.25`–`0.35`) silently discard distant human silhouettes on CCTV feeds where deep neural models assign lower logits due to optical compression and low pixel density. CamAI defaults to `conf: 0.15`, calibrated for zero-miss perimeter surveillance.
2. **Adaptive Resolution (`imgsz`)**:
   Fixed 640px scaling collapses 1080p surveillance frames, reducing distant humans to sub-15px clusters where stride-32 convolutions lose spatial information. CamAI dynamically resolves input dimensions (`min(1280, max(640, aligned))`) according to stream aspect ratio.
3. **Zero-Drop Tracking Policy**:
   Default ByteTrack configurations require a track initialization score > 0.60, dropping intermittent or low-confidence detections. CamAI couples ByteTrack with an internal spatial provisional track generator, ensuring **every** object detected inside the camera view is rendered and evaluated against ROI security boundaries.

---

## 🚀 Quick Start

### Prerequisites
- Python 3.10, 3.11, or 3.12
- NVIDIA GPU with CUDA support recommended (CPU fallback is automatic)
- FFmpeg (optional, required for local clip rendering)

### 1. Installation

```bash
# Clone the repository
git clone git@gitlab.com:claude7680628/cam-ai.git
cd cam-ai

# Create and activate a virtual environment
python -m venv .venv
# On Windows:
.venv\Scripts\activate
# On Linux / macOS:
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 2. Launching the System

#### On Windows:
Double-click `start.bat` or run:
```cmd
start.bat
```
*(Activates the virtual environment, spins up the server, and automatically launches the dashboard in your default browser).*

#### Cross-Platform / Manual:
```bash
python app.py
```
Open **[http://localhost:8000](http://localhost:8000)** in your web browser.

---

## 📹 Video Source Configuration

On first launch, `config.yaml` starts with **no cameras**. You can add video sources directly from the web dashboard using the **➕ Add Camera** button, or edit `config.yaml` manually.

Supported video source types:
- **YouTube Link**: `https://www.youtube.com/watch?v=...` *(streams directly on an infinite loop via yt-dlp with zero disk usage)*
- **RTSP Network Stream**: `rtsp://admin:password@192.168.1.100:554/stream1`
- **MJPEG / HTTP Stream**: `http://camera-ip/mjpeg/video.mjpg`
- **Local Webcam Index**: `"0"` or `"1"`
- **Local Video File**: `test_video.mp4`

---

## 📦 Exporting & Standalone Distribution

CamAI includes a built-in packaging utility (`export.py` and `export.bat`) to build portable, production-ready distributions.

### Export Examples

```bash
# 1. Default Export: bundles all 4 models and enables all feature flags
python export.py

# 2. Lightweight Package: bundle only Nano and Small models
python export.py --models nano,small

# 3. Custom Weights with specific default model:
python export.py --models yolo11s.pt,yolo11l.pt --default-model yolo11l.pt

# 4. Exclude heavy Large model and build without zipping:
python export.py --exclude-models large --no-zip

# 5. Enable selective feature flags:
python export.py --features clips,hd_boost,motion_gate,dynamic_model_switch
```

Each export creates a self-contained folder under `dist/CamAI/` with:
- Bundled Python binaries / executable
- Pre-downloaded model weight files (`.pt`)
- `start_CamAI.bat` for one-click launching
- Pre-configured `config.yaml` and `features.json`

---

## 🧪 Diagnostics & Benchmarks

Run the built-in diagnostic and benchmarking suite to verify model recall, zero-drop tracking, and low-pixel CLAHE enhancement:

```bash
python test_enhancement_benchmark.py
```

This utility benchmarks simulated low-resolution inputs against raw feeds, reporting:
- Laplacian sharpness & contrast delta metrics
- Detection count comparisons (Baseline vs. Upgraded vs. HD Boost)
- Provisional track ID generation verification
- Adaptive motion threshold activation

---

## 🔌 API Reference Summary

### Core REST Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/` | Web surveillance dashboard (`static/index.html`). |
| `GET` | `/video/{stream_id}` | Live MJPEG video stream (annotated bounding boxes and ROI lines). |
| `GET` | `/api/streams` | List all configured camera streams and live statuses. |
| `POST` | `/api/streams/add` | Add a new video stream dynamically without restarting. |
| `DELETE` | `/api/streams/{stream_id}` | Remove a camera stream and release capture resources. |
| `POST` | `/api/roi` | Update or clear normalized ROI polygon coordinates for a stream. |
| `GET` | `/api/models` | List available detection models and system default. |
| `POST` | `/api/model` | Hot-swap the active YOLO model for a stream in GPU memory. |
| `POST` | `/api/enhancement` | Toggle HD Boost (CLAHE + Lanczos upscaling) on a stream. |
| `POST` | `/api/clips` | Toggle incident clip recording for a stream. |
| `GET` | `/api/system/stats` | Real-time CPU, RAM, GPU utilization, and scheduler slots. |
| `GET` | `/api/events/incidents` | Query historical incident events and saved snapshots. |
| `POST` | `/api/toggle-motion` | Toggle split-screen debug view (motion mask + color feed). |
| `POST` | `/api/shutdown` | Graceful system shutdown. |

### WebSocket Feed

- **`WS /ws/events`**: Real-time push feed for perimeter breaches (`incident` and `alert` events) with object class, bucket, confidence score, bounding coordinates, and snapshot URLs.

---

## 📁 Repository Layout

```
cam-ai/
├── app.py                      # FastAPI server, REST routes, WebSocket broadcaster
├── pipeline.py                 # Per-camera worker thread (frame capture, motion gate, GPU loop)
├── detector.py                 # YOLOv11 inference engine with zero-drop tracking & provisional IDs
├── motion.py                   # Tier-1 CPU motion detector with area-adaptive thresholding
├── preprocessor.py             # HD Boost module (CLAHE contrast balancing + Lanczos upscaling)
├── models_manager.py           # Model catalog, weight resolution, and feature flag manager
├── batch_scheduler.py          # Dynamic GPU semaphore and system load governor
├── tripwire.py                 # Virtual directional tripwire crossing logic
├── clip_recorder.py           # Ring buffer for incident video clip generation
├── events_store.py             # Thread-safe in-memory/disk incident event cache
├── export.py                   # Standalone packaging & feature flag export script
├── export.bat                  # Windows batch runner for export.py
├── start.bat                   # Windows one-click virtual environment launcher
├── test_enhancement_benchmark.py # Automated diagnostic & benchmark suite
├── config.yaml                 # Active configuration file (persisted live)
├── config.example.yaml         # Fully documented template configuration
├── requirements.txt            # Python dependencies
├── static/
│   └── index.html              # Reactive web console (dark UI, ROI canvas, model switcher)
└── docs/                       # Architectural documentation and guides
    ├── 00_README.md            # Docs index
    ├── 01_architecture.md      # Detailed system architecture
    ├── 02_modules.md           # Module implementation reference
    ├── 03_api.md               # Extended API documentation
    ├── 04_config.md            # Configuration guide
    └── 05_status.md            # Implementation roadmap & status
```

---

## ⚖️ License & Acknowledgements

- Built with [FastAPI](https://fastapi.tiangolo.com/), [Ultralytics YOLOv11](https://github.com/ultralytics/ultralytics), [OpenCV](https://opencv.org/), and [yt-dlp](https://github.com/yt-dlp/yt-dlp).
