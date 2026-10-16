# API Reference

All HTTP and WebSocket endpoints exposed by the FastAPI server (`app.py`).

Base URL: `http://localhost:8000`

---

## Pages

### `GET /`
Serves the dashboard HTML from `static/index.html`.

### `GET /video/{stream_id}`
Returns an MJPEG video stream for the specified camera.

**Parameters**: `stream_id` — camera identifier (e.g., `cam1`, `cam2`)

**Response**: `multipart/x-mixed-replace; boundary=frame` — continuous JPEG frames

**Notes**: The stream is either a split-screen (motion mask + color) or color-only, depending on the motion view toggle state.

---

## WebSocket

### `WS /ws/events`
Real-time intrusion event stream. The server pushes JSON events to all connected clients.

**Event Schema**:
```json
{
    "stream_id": "cam1",
    "stream_name": "Intersection Crossing",
    "class": "person",
    "bucket": "human",
    "direction": "roi_breach",
    "conf": 0.892,
    "ts": 1719234567.89
}
```

**Fields**:
| Field | Type | Description |
|-------|------|-------------|
| `stream_id` | string | Camera identifier from config |
| `stream_name` | string | Human-readable camera name |
| `class` | string | YOLO class name (e.g., `person`, `dog`, `car`) |
| `bucket` | string | Category: `human`, `animal`, or `object` |
| `direction` | string | `roi_breach` (ROI mode) or `left_to_right`/`right_to_left` (tripwire mode) |
| `conf` | float | Detection confidence (0.0–1.0) |
| `ts` | float | Unix timestamp of the event |

---

## REST APIs

### `POST /api/roi`
Live-update the ROI (Region of Interest) polygon for a running camera stream. Takes effect immediately on the next frame — no restart needed. Also persists the change to `config.yaml`.

**Request Body** (JSON):
```json
{
    "stream_id": "cam1",
    "roi": [[0.2, 0.1], [0.8, 0.1], [0.8, 0.9], [0.2, 0.9]]
}
```

**Fields**:
| Field | Type | Description |
|-------|------|-------------|
| `stream_id` | string | Camera identifier |
| `roi` | `list[list[float]]` or `null` | Polygon vertices as [x%, y%] pairs (0.0–1.0). Pass `null` to clear the ROI. |

**Response**: `{"status": "ok", "stream_id": "cam1"}`

---

### `GET /api/streams`
List all configured camera streams, active models, resolution modes, and running statuses.

**Response**:
```json
[
  {
    "id": "cam1",
    "name": "Front Gate",
    "source": "https://www.youtube.com/watch?v=...",
    "priority": 5,
    "model": "yolo11s.pt",
    "roi": null,
    "record_clips": true,
    "low_pixel_mode": false,
    "running": true
  }
]
```

---

### `POST /api/streams/add`
Dynamically register and spin up a new video stream without server restart. Persists to `config.yaml`.

**Request Body** (JSON):
```json
{
  "stream_id": "cam_backyard",
  "name": "Backyard Perimeter",
  "source": "rtsp://192.168.1.120:554/live",
  "priority": 5,
  "model": "yolo11m.pt",
  "low_pixel_mode": true
}
```

---

### `DELETE /api/streams/{stream_id}`
Gracefully stops the worker pipeline thread, releases video capture, removes from `config.yaml`.

---

### `GET /api/models`
Catalog of available YOLOv11 models, their specs, and current default.

**Response**:
```json
{
  "default": "yolo11s.pt",
  "models": [
    {
      "id": "yolo11n.pt",
      "name": "YOLO11 Nano",
      "tier": "Ultra Fast (Lowest VRAM)",
      "speed": "Fastest (~5ms)",
      "accuracy": "Good (39.5 mAP)",
      "is_active": true
    },
    ...
  ]
}
```

---

### `POST /api/model`
Hot-swap detection weights on a running camera stream in GPU memory without stream restart.

**Request Body**:
```json
{
  "stream_id": "cam1",
  "model": "yolo11l.pt"
}
```

---

### `POST /api/enhancement`
Toggle HD Boost (CLAHE contrast boost and Lanczos upscaling) on a stream.

**Request Body**:
```json
{
  "stream_id": "cam1",
  "enabled": true
}
```

---

### `POST /api/clips`
Toggle incident clip recording on a stream.

**Request Body**:
```json
{
  "stream_id": "cam1",
  "enabled": true
}
```

---

### `GET /api/system/stats`
Real-time system load metrics (CPU %, RAM %, GPU utilization, active scheduler slots).

---

### `GET /api/events/incidents`
Retrieve historical recorded incident events and forensic snapshot paths.

---

### `POST /api/toggle-motion`
Toggle the split-screen motion view on or off for all cameras.

**Query Parameter**: `show` — `true` (split-screen) or `false` (color-only)

**Example**: `POST /api/toggle-motion?show=false`

**Response**: `{"status": "ok", "show_motion": false}`

---

### `POST /api/shutdown`
Cleanly shut down the entire system. Stops all pipeline threads, closes video captures, and kills the server process.

**Request Body**: None

**Response**: `{"status": "shutting down"}`

---

## Static Files

### `GET /static/{path}`
Serves files from the `static/` directory (dashboard UI, snapshots, recorded incident clips).

