import asyncio
import os
import sys
import json
import signal
import queue
import time
import logging
import yaml
from fastapi import FastAPI, WebSocket
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from typing import List, Optional
import uvicorn
from contextlib import asynccontextmanager

# Set working directory to executable directory for PyInstaller
if getattr(sys, 'frozen', False):
    os.chdir(os.path.dirname(sys.executable))
else:
    os.chdir(os.path.dirname(os.path.abspath(__file__)))


from batch_scheduler import BatchScheduler
from pipeline import Pipeline
from events_store import EventStore
from models_manager import get_available_models, resolve_model_path, load_feature_flags

# Load configuration
with open("config.yaml", "r") as f:
    config = yaml.safe_load(f) or {}

# Streams may be empty on a fresh setup - sources are added from the dashboard UI
if not config.get('streams'):
    config['streams'] = {}

sys_cfg = config.get('system', {})


def save_config():
    """Persist the in-memory config back to config.yaml"""
    with open('config.yaml', 'w') as f:
        yaml.dump(config, f, default_flow_style=False)


# Global State
event_queue = queue.Queue()
pipelines = {}
event_store = EventStore(path="logs/events.jsonl")
scheduler = BatchScheduler(
    max_slots=sys_cfg.get('max_batch_size', 4),
    min_slots=sys_cfg.get('min_slots', 1),
    gpu_high=sys_cfg.get('gpu_high', 90),
    gpu_low=sys_cfg.get('gpu_low', 60),
    cpu_high=sys_cfg.get('cpu_high', 90),
    cpu_low=sys_cfg.get('cpu_low', 70),
)
connected_websockets = set()
broadcast_task = None

# Runtime ROI overrides live here (so config.yaml is never rewritten/clobbered)
ROI_FILE = "runtime/roi_overrides.json"


def apply_roi_overrides():
    """Load saved ROI overrides and merge them onto the in-memory config at startup."""
    try:
        if os.path.exists(ROI_FILE):
            with open(ROI_FILE) as f:
                overrides = json.load(f)
            for sid, roi in overrides.items():
                if sid in config.get('streams', {}):
                    config['streams'][sid]['roi'] = roi
            print(f"[roi] applied {len(overrides)} saved override(s)")
    except Exception as e:
        print(f"[roi] failed to load overrides: {e}")


def save_roi_override(stream_id, roi):
    os.makedirs(os.path.dirname(ROI_FILE), exist_ok=True)
    data = {}
    if os.path.exists(ROI_FILE):
        try:
            with open(ROI_FILE) as f:
                data = json.load(f)
        except Exception:
            data = {}
    if roi is None:
        data.pop(stream_id, None)
    else:
        data[stream_id] = roi
    with open(ROI_FILE, "w") as f:
        json.dump(data, f, indent=2)


def start_pipelines():
    """Starts a worker thread for each configured stream"""
    for stream_id in config['streams']:
        p = Pipeline(stream_id, config, scheduler, event_queue)
        p.start()
        pipelines[stream_id] = p
    scheduler.set_camera_count(len(pipelines))


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    apply_roi_overrides()
    start_pipelines()
    global broadcast_task
    broadcast_task = asyncio.create_task(broadcast_events())
    yield
    # Shutdown
    for p in pipelines.values():
        p.stop()
    for p in pipelines.values():
        p.join(timeout=3)
    if broadcast_task:
        broadcast_task.cancel()
    scheduler.shutdown()


app = FastAPI(lifespan=lifespan)

# Mount static files
if getattr(sys, 'frozen', False):
    static_dir = os.path.join(sys._MEIPASS, 'static')
else:
    static_dir = "static"
app.mount("/static", StaticFiles(directory=static_dir), name="static")

# Serve saved intrusion snapshots (evidence)
os.makedirs("snapshots", exist_ok=True)
app.mount("/snapshots", StaticFiles(directory="snapshots"), name="snapshots")

# Serve recorded incident clips (footage)
os.makedirs("clips", exist_ok=True)
app.mount("/clips", StaticFiles(directory="clips"), name="clips")


async def broadcast_events():
    """Push queue events to WebSocket clients; persist completed incidents."""
    while True:
        sent_any = False
        try:
            while True:
                event = event_queue.get_nowait()
                if event.get("type") in ("incident", "alert"):
                    event_store.add(event)
                disconnected = set()
                for ws in connected_websockets:
                    try:
                        await ws.send_json(event)
                    except Exception:
                        disconnected.add(ws)
                for ws in disconnected:
                    connected_websockets.discard(ws)
                sent_any = True
        except queue.Empty:
            pass
        await asyncio.sleep(0.02 if sent_any else 0.05)


@app.get("/")
def read_root():
    index_path = os.path.join(static_dir, "index.html")
    with open(index_path, "r", encoding="utf-8") as f:
        return HTMLResponse(f.read())


def generate_mjpeg(stream_id):
    pipeline = pipelines.get(stream_id)
    try:
        while pipeline and pipeline.running:
            frame = pipeline.latest_frame
            if frame:
                yield (b'--frame\r\n'
                       b'Content-Type: image/jpeg\r\n\r\n' + frame + b'\r\n')
            else:
                time.sleep(0.1)
            time.sleep(0.03)
    except GeneratorExit:
        pass


@app.get("/video/{stream_id}")
def video_feed(stream_id: str):
    return StreamingResponse(generate_mjpeg(stream_id),
                             media_type="multipart/x-mixed-replace; boundary=frame")


@app.get("/api/events")
def api_events(limit: int = 100):
    """Completed incident history (newest first)."""
    return JSONResponse(event_store.list(limit))


@app.get("/api/stats")
def api_stats():
    """Live system load + per-camera health for the dashboard."""
    now = time.time()
    return JSONResponse({
        "load": scheduler.stats(now),
        "streams": {sid: p.health(now) for sid, p in pipelines.items()},
    })


@app.get("/api/config")
def api_config():
    """Return the current running configuration (read-only view)."""
    return JSONResponse(config)


@app.websocket("/ws/events")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    connected_websockets.add(websocket)
    try:
        while True:
            await websocket.receive_text()
    except Exception:
        connected_websockets.discard(websocket)


class ROIUpdate(BaseModel):
    stream_id: str
    roi: Optional[List[List[float]]] = None


@app.post("/api/roi")
async def update_roi(data: ROIUpdate):
    """Live-update ROI for a running stream; persist to the runtime override file."""
    pipeline = pipelines.get(data.stream_id)
    if not pipeline:
        return {"error": f"Stream {data.stream_id} not found"}
    pipeline.update_roi(data.roi)
    save_roi_override(data.stream_id, data.roi)
    return {"status": "ok", "stream_id": data.stream_id}


class ClipUpdate(BaseModel):
    stream_id: str
    enabled: bool

@app.post("/api/clips")
async def update_clips(data: ClipUpdate):
    """Live-update clip recording for a running stream; persist to config.yaml."""
    pipeline = pipelines.get(data.stream_id)
    if not pipeline:
        return {"error": f"Stream {data.stream_id} not found"}
    
    # Update pipeline live
    pipeline.set_clips_enabled(data.enabled)
    
    # Persist to config
    config['streams'][data.stream_id]['record_clips'] = data.enabled
    save_config()
    
    return {"status": "ok", "stream_id": data.stream_id, "enabled": data.enabled}


class EnhancementUpdate(BaseModel):
    stream_id: str
    enabled: bool


@app.post("/api/enhancement")
async def update_enhancement(data: EnhancementUpdate):
    """Live-update low-pixel quality enhancement (CLAHE + Upscaling) for a stream; persist to config.yaml."""
    pipeline = pipelines.get(data.stream_id)
    if not pipeline:
        return {"error": f"Stream {data.stream_id} not found"}
    pipeline.set_low_pixel_mode(data.enabled)
    if data.stream_id in config.get('streams', {}):
        config['streams'][data.stream_id]['low_pixel_mode'] = data.enabled
        save_config()
    return {"status": "ok", "stream_id": data.stream_id, "low_pixel_mode": data.enabled}


class ModelUpdate(BaseModel):
    stream_id: str
    model: str


@app.get("/api/models")
def api_models():
    """Return catalog of available detection models (YOLO11n/s/m/l) and current default."""
    default_model = sys_cfg.get('model', 'yolo11s.pt')
    return {
        "default": default_model,
        "models": get_available_models(default_model=default_model)
    }


@app.post("/api/model")
async def update_model(data: ModelUpdate):
    """Live-update detection model for a camera stream; persist to config.yaml."""
    pipeline = pipelines.get(data.stream_id)
    if not pipeline:
        return {"error": f"Stream {data.stream_id} not found"}
    try:
        pipeline.set_model(data.model)
        if data.stream_id in config.get('streams', {}):
            config['streams'][data.stream_id]['model'] = data.model
            save_config()
        return {"status": "ok", "stream_id": data.stream_id, "model": data.model}
    except Exception as e:
        return {"error": str(e)}


class StreamCreate(BaseModel):
    stream_id: Optional[str] = None
    name: Optional[str] = None
    source: str
    priority: int = 5
    low_pixel_mode: bool = False
    model: Optional[str] = None


@app.get("/api/streams")
async def list_streams():
    """List all configured streams and their runtime status"""
    return {
        sid: {
            "name": s.get("name", sid),
            "source": str(s.get("source", "")),
            "priority": s.get("priority", 5),
            "model": s.get("model", sys_cfg.get("model", "yolo11s.pt")),
            "roi": s.get("roi"),
            "record_clips": s.get("record_clips", True),
            "low_pixel_mode": s.get("low_pixel_mode", False),
            "running": sid in pipelines and pipelines[sid].running,
        }
        for sid, s in config['streams'].items()
    }


@app.post("/api/streams")
async def add_stream(data: StreamCreate):
    """Add a new camera source at runtime and persist it to config.yaml"""
    stream_id = data.stream_id
    if not stream_id:
        i = 1
        while f"cam{i}" in config['streams']:
            i += 1
        stream_id = f"cam{i}"
    if stream_id in config['streams']:
        return {"error": f"Stream {stream_id} already exists"}
    if not data.source or not data.source.strip():
        return {"error": "Video source is required"}

    chosen_model = data.model.strip() if data.model and data.model.strip() else sys_cfg.get('model', 'yolo11s.pt')

    config['streams'][stream_id] = {
        "name": data.name or stream_id,
        "source": data.source.strip(),
        "priority": data.priority,
        "low_pixel_mode": data.low_pixel_mode,
        "model": chosen_model,
        "roi": None,
        "tripwire": None,
        "record_clips": True,
    }
    save_config()

    p = Pipeline(stream_id, config, scheduler, event_queue)
    p.start()
    pipelines[stream_id] = p
    scheduler.set_camera_count(len(pipelines))
    return {"status": "ok", "stream_id": stream_id}


@app.delete("/api/streams/{stream_id}")
async def delete_stream(stream_id: str):
    """Stop and remove a camera source, persisting the change to config.yaml"""
    if stream_id not in config['streams']:
        return {"error": f"Stream {stream_id} not found"}
    p = pipelines.pop(stream_id, None)
    if p:
        p.stop()
    del config['streams'][stream_id]
    save_config()
    save_roi_override(stream_id, None)
    scheduler.set_camera_count(len(pipelines))
    return {"status": "ok", "stream_id": stream_id}


@app.post("/api/toggle-motion")
async def toggle_motion(show: bool = True):
    for p in pipelines.values():
        p.set_show_motion(show)
    return {"status": "ok", "show_motion": show}


@app.post("/api/shutdown")
async def shutdown_system():
    async def _delayed_kill():
        await asyncio.sleep(0.5)
        os.kill(os.getpid(), signal.SIGINT)
    asyncio.create_task(_delayed_kill())
    return {"status": "shutting down"}


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    print("\n" + "="*50)
    print("🚀 Cam AI Server is starting...")
    print("🌐 Open your browser to: http://localhost:8000")
    print("="*50 + "\n")
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="info")
