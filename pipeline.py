import cv2
import time
import logging
import os
import threading
import numpy as np
from datetime import datetime
from detector import Detector
from tripwire import Tripwire
from motion import MotionDetector
from clip_recorder import ClipRecorder
from preprocessor import ImageEnhancer

# Setup intrusion logger
os.makedirs('logs', exist_ok=True)
intrusion_logger = logging.getLogger('intrusions')
intrusion_logger.setLevel(logging.INFO)
if not intrusion_logger.handlers:
    _fh = logging.FileHandler('logs/intrusions.log')
    _fh.setFormatter(logging.Formatter('%(message)s'))
    intrusion_logger.addHandler(_fh)

SNAPSHOT_DIR = 'snapshots'
os.makedirs(SNAPSHOT_DIR, exist_ok=True)

BUCKET_COLORS = {"human": (0, 0, 255), "animal": (0, 165, 255), "object": (255, 100, 0)}


def is_youtube_source(source) -> bool:
    """Return True if source is a YouTube URL."""
    if not isinstance(source, str):
        return False
    s = source.strip().lower()
    return "youtube.com/" in s or "youtu.be/" in s


def resolve_youtube_stream_url(youtube_url: str) -> str:
    """Extract direct video stream URL using yt-dlp without downloading anything to disk."""
    try:
        import yt_dlp
        ydl_opts = {
            'format': 'bestvideo[height<=720][ext=mp4]/best[height<=720]/bestvideo[height<=1080][ext=mp4]/best',
            'quiet': True,
            'no_warnings': True,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(youtube_url, download=False)
            return info.get('url') or youtube_url
    except Exception as e:
        print(f"⚠️ [youtube] Failed to resolve YouTube URL via yt-dlp: {e}")
        return youtube_url


class Pipeline(threading.Thread):
    """
    Per-stream worker thread: Tier-1 motion gate -> Tier-2 GPU scan ->
    tripwire/ROI events -> live alerts + recorded incident clips.
    Supports low-pixel image quality enhancement and zero-drop object detection.
    """
    def __init__(self, stream_id, config, scheduler, event_queue):
        super().__init__()
        self.stream_id = stream_id
        self.config = config
        self.scheduler = scheduler
        self.event_queue = event_queue

        self.stream_config = config['streams'][stream_id]
        self.source = self.stream_config['source']
        if str(self.source).isdigit():
            self.source = int(self.source)
        self.is_youtube = is_youtube_source(self.source)

        self.tripwire_coords = self.stream_config.get('tripwire')
        self.priority = self.stream_config.get('priority', 0)

        sys_cfg = config.get('system', {})
        self.alert_cooldown = sys_cfg.get('alert_cooldown', 3.0)
        # Tripwire is optional: UI-added cameras work without one (ROI mode or none)
        if self.tripwire_coords:
            self.tripwire = Tripwire(tuple(self.tripwire_coords[0]), tuple(self.tripwire_coords[1]),
                                     cooldown=self.alert_cooldown)
        else:
            self.tripwire = None
        self.roi_percents = self.stream_config.get('roi', None)

        # Quality enhancement and low-pixel mode
        self.low_pixel_mode = bool(self.stream_config.get('low_pixel_mode', False))
        self.enhancer = ImageEnhancer(target_width=640)
        self.motion_linger = float(sys_cfg.get('motion_linger', 2.0))
        self.motion_gate_enabled = bool(self.stream_config.get('motion_gate', sys_cfg.get('motion_gate', True)))
        self.last_motion_ts = 0.0

        self.detector_lock = threading.Lock()
        self.model_path = self.stream_config.get('model', sys_cfg.get('model', 'yolo11s.pt'))
        conf = float(self.stream_config.get('conf', sys_cfg.get('conf', 0.15)))
        imgsz = self.stream_config.get('imgsz', sys_cfg.get('imgsz', 'auto'))
        self.detector = Detector(
            stream_id,
            model_path=self.model_path,
            classes_of_interest=config.get('classes_of_interest', []),
            buckets=config.get('buckets', {}),
            conf=conf,
            imgsz=imgsz,
        )
        motion_thresh = self.stream_config.get('motion_threshold', sys_cfg.get('motion_threshold', 'auto'))
        self.motion = MotionDetector(threshold=motion_thresh)

        clip_cfg = config.get('clips', {})
        self.global_clips_enabled = clip_cfg.get('enabled', True)
        self.clips_enabled = self.global_clips_enabled and self.stream_config.get('record_clips', True)
        self.recorder = ClipRecorder(
            stream_id, out_dir='clips',
            max_width=clip_cfg.get('max_width', 640),
            prebuffer_secs=clip_cfg.get('prebuffer_secs', 3),
            max_secs=clip_cfg.get('max_secs', 20),
            linger_secs=clip_cfg.get('linger_secs', 2),
            fps=clip_cfg.get('fps', 15),
        )

        self.running = True
        self.latest_frame = None
        self.track_history = {}
        self.first_seen = {}     # track_id -> first time seen
        self.last_seen = {}      # track_id -> last time seen
        self.roi_last_fire = {}
        self.show_motion = True

        # Active incident being recorded
        self.incident = None
        self.incident_tids = set()

        # Health / metrics
        self.opened = False
        self.last_frame_ts = 0.0
        self.fps_ema = 0.0
        self.current_motion = False
        self.current_scanning = False
        self.current_objects = 0

    # ---------- snapshots / events ----------
    def _save_snapshot(self, frame, d, ts):
        img = frame.copy()
        box = d['bbox']
        color = BUCKET_COLORS.get(d['bucket'], (255, 255, 255))
        cv2.rectangle(img, (int(box[0]), int(box[1])), (int(box[2]), int(box[3])), color, 3)
        cv2.putText(img, f"{d['bucket']}:{d['class_name']} {d['conf'] * 100:.0f}%",
                    (int(box[0]), max(20, int(box[1]) - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)
        fname = f"{self.stream_id}_{int(ts * 1000)}.jpg"
        cv2.imwrite(os.path.join(SNAPSHOT_DIR, fname), img)
        return f"/snapshots/{fname}"

    def _emit_alert(self, d, direction, snapshot_url, ts, ts_start):
        event = {
            "type": "alert",
            "stream_id": self.stream_id,
            "stream_name": self.stream_config.get('name', self.stream_id),
            "class": d['class_name'], "bucket": d['bucket'], "direction": direction,
            "conf": d['conf'], "ts": ts, "ts_start": ts_start, "snapshot": snapshot_url,
        }
        ts_str = datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M:%S')
        intrusion_logger.info(
            f"[{ts_str}] INTRUSION | stream={self.stream_id} | "
            f"name={self.stream_config.get('name', self.stream_id)} | "
            f"bucket={d['bucket']} | class={d['class_name']} | "
            f"direction={direction} | confidence={d['conf']:.3f} | track_id={d['track_id']}"
        )
        self.event_queue.put(event)

    def _trigger(self, d, direction, frame, now):
        tid = d['track_id']
        ts_start = self.first_seen.get(tid, now)
        snapshot_url = self._save_snapshot(frame, d, now)
        self._emit_alert(d, direction, snapshot_url, now, ts_start)

        if not self.clips_enabled:
            return
        if self.incident is None:
            clip_id = f"{self.stream_id}_{int(now * 1000)}"
            self.recorder.start(now, clip_id, frame)
            self.incident = {
                "id": clip_id, "stream_id": self.stream_id,
                "stream_name": self.stream_config.get('name', self.stream_id),
                "snapshot": snapshot_url, "objects": [],
            }
            self.incident_tids = set()
        self.incident["objects"].append({
            "bucket": d['bucket'], "class": d['class_name'], "direction": direction,
            "conf": round(d['conf'], 3), "ts": now, "track_id": tid,
        })
        self.incident_tids.add(tid)

    def _finalize_incident(self, now):
        clip_url, started, ended = self.recorder.finalize(now)
        inc = self.incident
        starts = [self.first_seen.get(t) for t in self.incident_tids if self.first_seen.get(t)]
        ends = [self.last_seen.get(t) for t in self.incident_tids if self.last_seen.get(t)]
        inc["ts_start"] = min(starts) if starts else (started or now)
        inc["ts_end"] = max(ends) if ends else ended
        inc["duration"] = round(max(0.0, inc["ts_end"] - inc["ts_start"]), 1)
        inc["clip"] = clip_url
        inc["type"] = "incident"
        self.event_queue.put(inc)
        self.incident = None
        self.incident_tids = set()

    def _cleanup_tracks(self, now):
        stale = [tid for tid, t in self.last_seen.items() if now - t > 30]
        for tid in stale:
            self.last_seen.pop(tid, None)
            self.first_seen.pop(tid, None)
            self.track_history.pop(tid, None)
            self.roi_last_fire.pop(tid, None)
        if self.tripwire is not None:
            self.tripwire.cleanup(set(self.last_seen.keys()), now)

    def health(self, now=None):
        now = time.time() if now is None else now
        return {
            "online": self.opened and (now - self.last_frame_ts) < 5.0,
            "fps": round(self.fps_ema, 1),
            "motion": self.current_motion,
            "scanning": self.current_scanning,
            "objects": self.current_objects,
            "priority": self.priority,
            "recording": self.recorder.is_recording(),
            "low_pixel_mode": self.low_pixel_mode,
            "model": os.path.basename(self.model_path),
        }

    def set_low_pixel_mode(self, enabled: bool):
        self.low_pixel_mode = enabled

    def set_model(self, model_path: str):
        """Thread-safely switch the YOLO model on this live camera."""
        sys_cfg = self.config.get('system', {})
        conf = float(self.stream_config.get('conf', sys_cfg.get('conf', 0.15)))
        imgsz = self.stream_config.get('imgsz', sys_cfg.get('imgsz', 'auto'))
        new_detector = Detector(
            self.stream_id,
            model_path=model_path,
            classes_of_interest=self.config.get('classes_of_interest', []),
            buckets=self.config.get('buckets', {}),
            conf=conf,
            imgsz=imgsz,
        )
        with self.detector_lock:
            old_detector = self.detector
            self.detector = new_detector
            self.model_path = model_path
            self.stream_config['model'] = model_path
        del old_detector
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass
        return True

    def _open_capture(self):
        target = self.source
        if self.is_youtube:
            target = resolve_youtube_stream_url(self.source)
        return cv2.VideoCapture(target)

    # ---------- main loop ----------
    def run(self):
        cap = self._open_capture()
        if not cap.isOpened():
            print(f"❌ ERROR: Failed to open video source '{self.source}' for stream '{self.stream_id}'")
            self.running = False
            return
        self.opened = True

        frame_count = 0
        sys_cfg = self.config.get('system', {})
        motion_fps = sys_cfg.get('motion_fps', 5)
        src_fps = cap.get(cv2.CAP_PROP_FPS) or 30
        if src_fps <= 0 or np.isnan(src_fps):
            src_fps = 30
        motion_skip = max(1, int(round(src_fps / motion_fps)))
        has_motion, motion_mask, motion_boxes = False, None, []

        # Pace playback for local files or pre-recorded YouTube streams so they play at native speed
        is_file_or_youtube = self.is_youtube or (isinstance(self.source, str) and not str(self.source).startswith(("rtsp://", "http://", "https://")))
        frame_interval = 1.0 / src_fps if is_file_or_youtube and src_fps > 0 else 0.0

        while self.running:
            iter_start = time.time()
            ret, frame = cap.read()
            if not ret:
                # Video ended: try rewinding to loop
                rewound = cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                if rewound:
                    ret, frame = cap.read()
                # If rewind failed (e.g. stream token expired or disconnected), refresh capture
                if not ret:
                    cap.release()
                    time.sleep(0.5)
                    cap = self._open_capture()
                    if not cap.isOpened():
                        time.sleep(1.0)
                    continue

            frame_count += 1
            now = time.time()
            if self.last_frame_ts:
                dt = now - self.last_frame_ts
                if dt > 0:
                    inst = 1.0 / dt
                    self.fps_ema = inst if self.fps_ema == 0 else (0.9 * self.fps_ema + 0.1 * inst)
            self.last_frame_ts = now

            if self.clips_enabled:
                self.recorder.buffer_frame(now, frame)

            roi_pixels = None
            if self.roi_percents:
                oh, ow = frame.shape[:2]
                roi_pixels = [[int(x * ow), int(y * oh)] for x, y in self.roi_percents]

            if frame_count % motion_skip == 0:
                has_motion, motion_mask, motion_boxes = self.motion.check_motion(frame, roi_pixels)
            self.current_motion = has_motion
            if has_motion:
                self.last_motion_ts = now

            # Motion linger window prevents intermittent drops and feeds consecutive frames to ByteTrack
            should_scan = has_motion or (now - self.last_motion_ts < self.motion_linger) or (not self.motion_gate_enabled)

            # ----- left pane (motion) -----
            if motion_mask is None:
                motion_mask = np.zeros(frame.shape[:2], dtype=np.uint8)
            left_pane = cv2.cvtColor(motion_mask, cv2.COLOR_GRAY2BGR)
            for (x, y, w, h) in motion_boxes:
                cv2.rectangle(left_pane, (x, y), (x + w, y + h), (255, 0, 0), 2)
                cv2.putText(left_pane, "Motion Blob", (x, y - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 0), 1)
            sc = (0, 0, 255) if has_motion else (0, 255, 0)
            cv2.putText(left_pane, "Tier-1 Motion: ACTIVE" if has_motion else "Tier-1 Motion: IDLE",
                        (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, sc, 2)

            # ----- right pane (AI) -----
            right_pane = frame.copy()
            if roi_pixels:
                pts = np.array(roi_pixels, np.int32).reshape((-1, 1, 2))
                cv2.polylines(left_pane, [pts], True, (0, 255, 255), 2)
                cv2.polylines(right_pane, [pts], True, (0, 255, 255), 2)
                cv2.putText(right_pane, "ROI Boundary", (pts[0][0][0], pts[0][0][1] - 10),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 2)
            elif self.tripwire_coords:
                cv2.line(right_pane, tuple(self.tripwire_coords[0]), tuple(self.tripwire_coords[1]),
                         (0, 255, 255), 2)

            # If low-pixel mode is enabled, enhance frame contrast and upscale for YOLO
            scale_factor = 1.0
            frame_to_detect = frame
            if self.low_pixel_mode:
                frame_to_detect, scale_factor = self.enhancer.enhance(frame, upscale=True)
                cv2.putText(right_pane, "HD BOOST: ON", (right_pane.shape[1] - 140, right_pane.shape[0] - 15),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)

            scanning, detections = False, []
            model_tag = os.path.basename(self.model_path)
            if should_scan:
                if self.scheduler.request(self.stream_id, self.priority):
                    scanning = True
                    scan_label = f"Tier-2 GPU: SCANNING [{model_tag}]"
                    if self.low_pixel_mode:
                        scan_label += " [HD-BOOST]"
                    cv2.putText(right_pane, scan_label, (10, 30),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 255, 255), 2)
                    with self.detector_lock:
                        active_detector = self.detector
                    try:
                        detections = active_detector.detect_and_track(frame_to_detect, scale=scale_factor)
                    except Exception as e:
                        detections = []

                    for d in detections:
                        tid, point = d['track_id'], d['point']
                        center = d.get('center', point)
                        self.first_seen.setdefault(tid, now)
                        self.last_seen[tid] = now

                        # Spatial trigger: feet for human/animal, centroid for vehicles/objects
                        if roi_pixels is not None and len(roi_pixels) > 2:
                            rc = np.array(roi_pixels, dtype=np.int32)
                            check_pt = point if d['bucket'] in ('human', 'animal') else center
                            if cv2.pointPolygonTest(rc, tuple(check_pt), False) >= 0:
                                if now - self.roi_last_fire.get(tid, 0.0) >= self.alert_cooldown:
                                    self.roi_last_fire[tid] = now
                                    self._trigger(d, "roi_breach", frame, now)
                        elif self.tripwire is not None:
                            if self.track_history.get(tid):
                                direction = self.tripwire.update(tid, self.track_history[tid][-1], point, now)
                                if direction:
                                    self._trigger(d, direction, frame, now)
                        else:
                            # Full-frame fallback: if neither custom ROI polygon nor tripwire is set, monitor entire frame
                            if now - self.roi_last_fire.get(tid, 0.0) >= self.alert_cooldown:
                                self.roi_last_fire[tid] = now
                                self._trigger(d, "zone_detected", frame, now)

                        self.track_history.setdefault(tid, []).append(point)
                        if len(self.track_history[tid]) > 30:
                            self.track_history[tid].pop(0)

                    # Zero-drop policy: draw and show ALL detected objects on right pane
                    for d in detections:
                        box = d['bbox']
                        color = BUCKET_COLORS.get(d['bucket'], (0, 255, 0))
                        cv2.rectangle(right_pane, (int(box[0]), int(box[1])), (int(box[2]), int(box[3])), color, 2)
                        cv2.putText(right_pane, f"{d['bucket']}:{d['class_name']} {d['conf'] * 100:.0f}%",
                                    (int(box[0]), max(20, int(box[1]) - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 2)
                else:
                    cv2.putText(right_pane, f"Tier-2 GPU: WAITING [{model_tag}]", (10, 30),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 200, 255), 2)
            else:
                cv2.putText(right_pane, f"Tier-2 GPU: IDLE [{model_tag}]", (10, 30),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.65, (100, 100, 100), 2)
            self.current_scanning = scanning
            self.current_objects = len(detections)

            # ----- incident clip lifecycle -----
            if self.clips_enabled and self.recorder.is_recording():
                seen_now = {d['track_id'] for d in detections}
                self.recorder.write(now, frame, active=bool(self.incident_tids & seen_now))
                if self.recorder.should_stop(now):
                    self._finalize_incident(now)
                else:
                    cv2.circle(right_pane, (right_pane.shape[1] - 28, 28), 8, (0, 0, 255), -1)
                    cv2.putText(right_pane, "REC", (right_pane.shape[1] - 72, 34),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)

            if frame_count % 300 == 0:
                self._cleanup_tracks(now)

            combined = np.hstack((left_pane, right_pane)) if self.show_motion else right_pane
            _, buf = cv2.imencode('.jpg', combined)
            self.latest_frame = buf.tobytes()

            if frame_interval > 0:
                elapsed = time.time() - iter_start
                if elapsed < frame_interval:
                    time.sleep(frame_interval - elapsed)
                else:
                    time.sleep(0.001)
            else:
                time.sleep(0.01)

        if self.clips_enabled and self.recorder.is_recording():
            self._finalize_incident(time.time())
        cap.release()

    def update_roi(self, roi_percents):
        self.roi_percents = roi_percents

    def set_show_motion(self, show):
        self.show_motion = show

    def set_clips_enabled(self, enabled):
        self.clips_enabled = self.global_clips_enabled and enabled
        # If toggled off while recording, finalize the current incident immediately
        if not self.clips_enabled and self.incident is not None:
            self._finalize_incident(time.time())

    def stop(self):
        self.running = False
