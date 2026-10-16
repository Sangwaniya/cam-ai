"""
Model catalog, path resolution, and feature flag management for CamAI.
Supports YOLO11 Nano, Small, Medium, Large, and custom weights.
"""
import os
import sys
import json
import glob

KNOWN_MODELS = {
    "yolo11n.pt": {
        "id": "yolo11n.pt",
        "name": "YOLO11 Nano",
        "alias": ["nano", "n", "yolo11n"],
        "tier": "Ultra Fast (Lowest VRAM)",
        "params": "2.6M",
        "speed": "Fastest (~5ms)",
        "accuracy": "Good (39.5 mAP)",
        "description": "Ultra-lightweight. Lowest CPU/GPU consumption; great for multiple streams or low-end hardware.",
    },
    "yolo11s.pt": {
        "id": "yolo11s.pt",
        "name": "YOLO11 Small",
        "alias": ["small", "s", "yolo11s"],
        "tier": "Balanced (Default)",
        "params": "9.4M",
        "speed": "Fast (~9ms)",
        "accuracy": "High (47.0 mAP)",
        "description": "Recommended default. Excellent balance of real-time speed and perimeter detection accuracy.",
    },
    "yolo11m.pt": {
        "id": "yolo11m.pt",
        "name": "YOLO11 Medium",
        "alias": ["medium", "m", "yolo11m"],
        "tier": "High Accuracy",
        "params": "20.1M",
        "speed": "Moderate (~16ms)",
        "accuracy": "Very High (51.5 mAP)",
        "description": "Higher precision for distant persons, smaller animals, and crowded scenes.",
    },
    "yolo11l.pt": {
        "id": "yolo11l.pt",
        "name": "YOLO11 Large",
        "alias": ["large", "l", "yolo11l"],
        "tier": "Maximum Accuracy",
        "params": "25.3M",
        "speed": "Heavier (~24ms)",
        "accuracy": "Maximum (53.4 mAP)",
        "description": "Maximum detection accuracy and confidence for critical perimeter security.",
    },
}

FEATURES_FILE = "features.json"


def get_base_dir():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def load_feature_flags():
    """Load baked features.json if present in base_dir or root."""
    base = get_base_dir()
    path = os.path.join(base, FEATURES_FILE)
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return None


def resolve_model_path(model_path):
    """
    Find model file in current directory, base directory, or PyInstaller bundle _MEIPASS.
    """
    if not model_path:
        model_path = "yolo11s.pt"
    if os.path.isabs(model_path) and os.path.exists(model_path):
        return model_path

    # 1. Check current working directory
    if os.path.exists(model_path):
        return os.path.abspath(model_path)

    # 2. Check base_dir
    base = get_base_dir()
    cand = os.path.join(base, model_path)
    if os.path.exists(cand):
        return os.path.abspath(cand)

    # 3. Check PyInstaller _MEIPASS if packaged
    if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
        bundle_cand = os.path.join(sys._MEIPASS, model_path)
        if os.path.exists(bundle_cand):
            return bundle_cand
        bundle_internal = os.path.join(sys._MEIPASS, '..', model_path)
        if os.path.exists(bundle_internal):
            return os.path.abspath(bundle_internal)

    return model_path


def get_available_models(default_model="yolo11s.pt"):
    """
    Returns list of all available models on disk or restricted by feature flags.
    """
    base = get_base_dir()
    flags = load_feature_flags()
    allowed_models = None
    if flags and "bundled_models" in flags:
        allowed_models = set(flags["bundled_models"])

    # Find all .pt files in base_dir and cwd
    found_files = {}
    for d in [base, os.getcwd()]:
        for p in glob.glob(os.path.join(d, "*.pt")):
            name = os.path.basename(p)
            if name not in found_files:
                found_files[name] = p

    result = []
    # Add known models first in order (nano, small, medium, large)
    for model_id, meta in KNOWN_MODELS.items():
        if allowed_models is not None and model_id not in allowed_models:
            continue
        exists = model_id in found_files or os.path.exists(resolve_model_path(model_id))
        size_mb = 0.0
        if exists:
            file_p = found_files.get(model_id) or resolve_model_path(model_id)
            if os.path.exists(file_p):
                size_mb = round(os.path.getsize(file_p) / (1024 * 1024), 1)
        item = {
            "id": model_id,
            "name": meta["name"],
            "tier": meta["tier"],
            "params": meta["params"],
            "speed": meta["speed"],
            "accuracy": meta["accuracy"],
            "description": meta["description"],
            "size_mb": size_mb,
            "available": exists,
            "is_default": (model_id == default_model),
        }
        result.append(item)

    # Also add any custom .pt files found that are not in KNOWN_MODELS
    for name, p in found_files.items():
        if name not in KNOWN_MODELS:
            if allowed_models is not None and name not in allowed_models:
                continue
            size_mb = round(os.path.getsize(p) / (1024 * 1024), 1)
            result.append({
                "id": name,
                "name": f"Custom ({name})",
                "tier": "Custom Weights",
                "params": "Unknown",
                "speed": "Custom",
                "accuracy": "Custom",
                "description": f"Custom fine-tuned weights file ({name}).",
                "size_mb": size_mb,
                "available": True,
                "is_default": (name == default_model),
            })

    return result


def parse_model_selection(selection_str, available_models=None, exclude_str=None):
    """
    Parse a comma-separated model selection string (e.g. 'all', 'nano,small', 'yolo11m.pt')
    and optional exclusions, returning a set of normalized model filenames.
    """
    if available_models is None:
        available_models = [m["id"] for m in get_available_models()]

    alias_map = {}
    for mid, meta in KNOWN_MODELS.items():
        alias_map[mid.lower()] = mid
        for a in meta.get("alias", []):
            alias_map[a.lower()] = mid

    if not selection_str or selection_str.strip().lower() in ("all", "*"):
        selected = set(available_models)
    else:
        selected = set()
        for token in selection_str.split(","):
            token = token.strip().lower()
            if not token:
                continue
            if token in alias_map:
                selected.add(alias_map[token])
            elif token in [m.lower() for m in available_models]:
                for m in available_models:
                    if m.lower() == token:
                        selected.add(m)
            elif token + ".pt" in alias_map:
                selected.add(alias_map[token + ".pt"])

    if exclude_str:
        for token in exclude_str.split(","):
            token = token.strip().lower()
            if not token:
                continue
            if token in alias_map and alias_map[token] in selected:
                selected.remove(alias_map[token])
            elif token + ".pt" in alias_map and alias_map[token + ".pt"] in selected:
                selected.remove(alias_map[token + ".pt"])
            else:
                for m in list(selected):
                    if m.lower() == token:
                        selected.remove(m)

    return sorted(list(selected))
