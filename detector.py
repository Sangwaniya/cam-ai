import os
import yaml
import numpy as np
import torch
from ultralytics import YOLO
from models_manager import resolve_model_path

TRACKER_FILE = os.path.join("runtime", "surveillance_tracker.yaml")


def ensure_tracker_config():
    """Ensure a surveillance-optimized ByteTrack configuration file exists."""
    os.makedirs(os.path.dirname(TRACKER_FILE), exist_ok=True)
    if not os.path.exists(TRACKER_FILE):
        config = {
            "tracker_type": "bytetrack",
            "track_high_thresh": 0.15,   # Low threshold allows surveillance objects to match
            "track_low_thresh": 0.05,    # Secondary association threshold for occluded/distant objects
            "new_track_thresh": 0.15,    # Critical: allow lower-confidence persons/cars to start tracks
            "track_buffer": 30,          # Remember lost tracks for 30 frames
            "match_thresh": 0.8,
            "fuse_score": True,
        }
        with open(TRACKER_FILE, "w", encoding="utf-8") as f:
            yaml.dump(config, f, default_flow_style=False)
    return TRACKER_FILE


class Detector:
    """
    Tier 2 GPU-bound object detector and tracker using YOLOv11 and ByteTrack.
    Optimized for high accuracy on low-pixel & HD streams with zero-drop tracking.
    Supports YOLO11 Nano, Small, Medium, Large, and custom weights.
    """
    def __init__(self, stream_id, model_path="yolo11s.pt", classes_of_interest=None, buckets=None, conf=0.15, imgsz="auto"):
        self.stream_id = stream_id
        self.model_path = model_path
        self.conf = conf
        self.imgsz = imgsz
        self.classes_of_interest = classes_of_interest or []
        self.buckets = buckets or {}

        resolved_path = resolve_model_path(model_path)
        self.model = YOLO(resolved_path)

        self.device = 'cuda' if torch.cuda.is_available() else 'cpu'
        if self.device == 'cuda':
            try:
                self.model.to('cuda')
            except Exception:
                pass

        # Map classes of interest to exact integer IDs in this model's vocabulary
        # Passing classes directly to YOLO focuses NMS strictly on targets and eliminates
        # background false-class competition (e.g. TV, appliances on CCTV monitors)
        self.class_indices = [
            idx for idx, name in self.model.names.items()
            if name in self.classes_of_interest
        ] if self.classes_of_interest else None

        self.tracker_config = ensure_tracker_config()

        # Provisional tracking state for zero-drop policy when ByteTrack does not assign IDs
        self._next_prov_id = 10000
        self._prev_prov_boxes = []  # list of (track_id, [x1, y1, x2, y2])

    def get_bucket(self, class_name):
        """Map fine YOLO classes (e.g. 'person') to buckets (e.g. 'human')"""
        for bucket, classes in self.buckets.items():
            if class_name in classes:
                return bucket
        return "object"

    def _assign_provisional_ids(self, boxes):
        """
        Assigns stable provisional track IDs when ByteTrack does not supply an ID.
        Uses spatial proximity (IoU / Euclidean distance) to match against recent provisional tracks.
        """
        assigned_ids = []
        new_prov_boxes = []

        for box in boxes:
            bx_center = ((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)
            best_id = None
            min_dist = float('inf')

            for prev_id, prev_box in self._prev_prov_boxes:
                prev_center = ((prev_box[0] + prev_box[2]) / 2.0, (prev_box[1] + prev_box[3]) / 2.0)
                dist = ((bx_center[0] - prev_center[0]) ** 2 + (bx_center[1] - prev_center[1]) ** 2) ** 0.5
                if dist < 60 and dist < min_dist:
                    min_dist = dist
                    best_id = prev_id

            if best_id is None:
                best_id = self._next_prov_id
                self._next_prov_id += 1
                if self._next_prov_id > 90000:
                    self._next_prov_id = 10000

            assigned_ids.append(best_id)
            new_prov_boxes.append((best_id, box))

        self._prev_prov_boxes = new_prov_boxes
        return assigned_ids

    def _compute_imgsz(self, frame):
        """
        Compute optimal input resolution for YOLO:
        - If imgsz is a specific integer (e.g. 640, 1280), use it.
        - If 'auto', scale to frame's maximum dimension aligned to 32, clamped between 640 and 1280.
        This preserves small-object details for Large/Medium models on HD streams.
        """
        if isinstance(self.imgsz, int) and self.imgsz > 0:
            return self.imgsz
        h, w = frame.shape[:2]
        max_dim = max(h, w)
        aligned = int(np.ceil(max_dim / 32.0) * 32)
        return min(1280, max(640, aligned))

    def detect_and_track(self, frame, scale=1.0):
        """
        Runs inference and tracking on a single frame.
        If scale > 1.0 (frame was upscaled for low-pixel enhancement),
        bounding boxes and points are rescaled back to the original frame coordinate space.
        Returns a list of tracking dictionaries with zero dropped detections.
        """
        if frame is None or frame.size == 0:
            return []

        target_imgsz = self._compute_imgsz(frame)

        try:
            results = self.model.track(
                frame,
                persist=True,
                tracker=self.tracker_config,
                classes=self.class_indices,
                conf=self.conf,
                device=self.device,
                imgsz=target_imgsz,
                verbose=False
            )
        except Exception as e:
            # Fallback gracefully if GPU memory spike occurs
            if self.device == 'cuda' and ('CUDA out of memory' in str(e) or 'OutOfMemoryError' in str(e)):
                try:
                    torch.cuda.empty_cache()
                    results = self.model.track(
                        frame,
                        persist=True,
                        tracker=self.tracker_config,
                        classes=self.class_indices,
                        conf=self.conf,
                        device='cpu',
                        imgsz=640,
                        verbose=False
                    )
                except Exception:
                    return []
            else:
                return []

        detections = []

        if len(results) > 0 and results[0].boxes is not None and len(results[0].boxes) > 0:
            result = results[0]
            boxes = result.boxes.xyxy.cpu().numpy()
            confs = result.boxes.conf.cpu().numpy()
            cls_ids = result.boxes.cls.int().cpu().numpy()

            # Zero-drop policy: if ByteTrack assigned IDs use them; otherwise assign provisional IDs
            if result.boxes.id is not None:
                track_ids = result.boxes.id.int().cpu().numpy()
            else:
                track_ids = self._assign_provisional_ids(boxes)

            for box, track_id, conf, cls_id in zip(boxes, track_ids, confs, cls_ids):
                class_name = self.model.names[cls_id]

                if not self.classes_of_interest or class_name in self.classes_of_interest:
                    bucket = self.get_bucket(class_name)

                    # Rescale coordinates back to original frame space if upscaled
                    if scale != 1.0 and scale > 0:
                        rescaled_box = [
                            float(box[0] / scale),
                            float(box[1] / scale),
                            float(box[2] / scale),
                            float(box[3] / scale)
                        ]
                    else:
                        rescaled_box = [float(b) for b in box]

                    # Bottom-center (feet of person/animal)
                    bottom_center = (
                        int(rescaled_box[0] + (rescaled_box[2] - rescaled_box[0]) / 2),
                        int(rescaled_box[3])
                    )
                    # Center point (centroid for vehicles and objects)
                    center_point = (
                        int((rescaled_box[0] + rescaled_box[2]) / 2),
                        int((rescaled_box[1] + rescaled_box[3]) / 2)
                    )

                    detections.append({
                        "track_id": int(track_id),
                        "class_name": class_name,
                        "bucket": bucket,
                        "conf": float(conf),
                        "bbox": rescaled_box,
                        "point": bottom_center,
                        "center": center_point
                    })
        return detections
