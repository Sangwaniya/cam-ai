"""
CamAI Export & Packaging Tool
Enables exporting the software with customizable model bundles and feature flags.

Usage:
  python export.py                           # Default: include ALL models (yolo11n, yolo11s, yolo11m, yolo11l)
  python export.py --models nano,small       # Export lightweight package with only Nano & Small
  python export.py --models yolo11m.pt       # Export only Medium
  python export.py --exclude-models large    # Include all except Large
  python export.py --features hd_boost,clips # Enable specific feature flags
  python export.py --no-zip                  # Skip creating zip archive
  python export.py --skip-build              # Package existing binaries without re-running PyInstaller
"""

import os
import sys
import glob
import shutil
import zipfile
import argparse
import subprocess
from datetime import datetime

# Configure Windows console encoding safely
if hasattr(sys.stdout, 'reconfigure'):
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

import yaml
from models_manager import (
    KNOWN_MODELS,
    get_available_models,
    parse_model_selection,
    resolve_model_path,
)

DEFAULT_FEATURES = {
    "clips": True,
    "hd_boost": True,
    "motion_gate": True,
    "dynamic_model_switch": True,
}


def parse_arguments():
    parser = argparse.ArgumentParser(
        description="Export and package CamAI with selectable models and feature flags.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python export.py
  python export.py --models all
  python export.py --models nano,small
  python export.py --models yolo11n.pt,yolo11m.pt --default-model yolo11m.pt
  python export.py --exclude-models large --no-zip
        """,
    )
    parser.add_argument(
        "--models", "-m",
        type=str,
        default="all",
        help="Comma-separated list of models to bundle (e.g. 'all', 'nano,small', 'yolo11m.pt'). "
             "Default: 'all' (bundles all available YOLO11 models).",
    )
    parser.add_argument(
        "--exclude-models", "-x",
        type=str,
        default=None,
        help="Comma-separated list of models to exclude from the export.",
    )
    parser.add_argument(
        "--features", "-f",
        type=str,
        default=None,
        help="Comma-separated list of feature flags to enable (e.g. 'clips,hd_boost,motion_gate'). "
             "Default: all features enabled.",
    )
    parser.add_argument(
        "--default-model", "-d",
        type=str,
        default=None,
        help="Default model to configure in exported config.yaml (default: yolo11s.pt or first bundled model).",
    )
    parser.add_argument(
        "--output-dir", "-o",
        type=str,
        default=os.path.join("dist", "CamAI"),
        help="Target export directory (default: dist/CamAI).",
    )
    parser.add_argument(
        "--zip",
        dest="create_zip",
        action="store_true",
        default=True,
        help="Create a distributable .zip archive in dist/ (default: True).",
    )
    parser.add_argument(
        "--no-zip",
        dest="create_zip",
        action="store_false",
        help="Do not create a .zip archive.",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Clean dist and build directories before packaging.",
    )
    parser.add_argument(
        "--skip-build",
        action="store_true",
        help="Skip PyInstaller build and package existing binaries.",
    )
    return parser.parse_args()


def parse_features(features_arg):
    features = dict(DEFAULT_FEATURES)
    if not features_arg:
        return features

    # If user provided a specific list, enable only those listed
    requested = [f.strip().lower() for f in features_arg.split(",") if f.strip()]
    for k in features:
        features[k] = (k in requested)
        if f"no_{k}" in requested or f"no-{k}" in requested:
            features[k] = False
    return features


def ensure_models_downloaded(selected_models):
    """Ensure all selected models exist locally; download if needed."""
    from ultralytics import YOLO
    for model_name in selected_models:
        path = resolve_model_path(model_name)
        if not os.path.exists(path):
            print(f"[DOWNLOAD] Model '{model_name}' not found locally. Downloading from Ultralytics...")
            try:
                YOLO(model_name)
                print(f"[OK] Downloaded '{model_name}'.")
            except Exception as e:
                print(f"[ERROR] Failed to download '{model_name}': {e}")
                sys.exit(1)


def run_pyinstaller(selected_models, clean=False):
    """Run PyInstaller using CamAI.spec and CAMAI_MODELS env var."""
    models_env_val = ",".join(selected_models)
    env = os.environ.copy()
    env["CAMAI_MODELS"] = models_env_val

    cmd = [sys.executable, "-m", "PyInstaller", "CamAI.spec"]
    if clean:
        cmd.append("--clean")

    print(f"\n[BUILD] Running PyInstaller with CAMAI_MODELS='{models_env_val}'...")
    ret = subprocess.run(cmd, env=env)
    if ret.returncode != 0:
        print(f"\n[ERROR] PyInstaller build failed with exit code {ret.returncode}.")
        sys.exit(ret.returncode)
    print("[OK] PyInstaller build completed successfully.")


def package_distribution(dist_dir, selected_models, default_model, features):
    """Assemble final distribution directory with models, config, and feature flags."""
    os.makedirs(dist_dir, exist_ok=True)

    # 1. Copy selected models into dist_dir root
    print("\n[MODELS] Bundling selected models:")
    for model_name in selected_models:
        src = resolve_model_path(model_name)
        dst = os.path.join(dist_dir, model_name)
        if os.path.exists(src):
            shutil.copy2(src, dst)
            size_mb = os.path.getsize(dst) / (1024 * 1024)
            print(f"   + {model_name:<14} ({size_mb:5.1f} MB)")
        else:
            print(f"   ! Warning: Source model {src} not found!")

    # 2. Clean up any unselected .pt files from dist_dir
    for existing_pt in glob.glob(os.path.join(dist_dir, "*.pt")):
        fname = os.path.basename(existing_pt)
        if fname not in selected_models:
            print(f"   - Removing unselected model from dist: {fname}")
            os.remove(existing_pt)

    # 3. Create/update config.yaml in dist_dir
    config_path = os.path.join(dist_dir, "config.yaml")
    cfg = {}
    if os.path.exists("config.yaml"):
        with open("config.yaml", "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}

    cfg.setdefault("system", {})
    cfg["system"]["model"] = default_model
    cfg["system"]["motion_gate"] = features.get("motion_gate", True)
    cfg.setdefault("clips", {})
    cfg["clips"]["enabled"] = features.get("clips", True)
    cfg["streams"] = {}  # Clean streams on exported release

    with open(config_path, "w", encoding="utf-8") as f:
        yaml.dump(cfg, f, default_flow_style=False)
    print(f"   [CONFIG] config.yaml configured (default model: {default_model})")

    # 4. Copy config.example.yaml if exists
    if os.path.exists("config.example.yaml"):
        shutil.copy2("config.example.yaml", os.path.join(dist_dir, "config.example.yaml"))

    # 5. Write features.json
    features_info = {
        "bundled_models": selected_models,
        "default_model": default_model,
        "features": features,
        "exported_at": datetime.now().isoformat(),
        "camai_version": "2.0.0",
    }
    features_path = os.path.join(dist_dir, "features.json")
    import json
    with open(features_path, "w", encoding="utf-8") as f:
        json.dump(features_info, f, indent=2)
    print("   [FLAGS] Generated features.json")

    # 6. Create required empty runtime folders
    for folder in ["clips", "logs", "snapshots", "runtime"]:
        os.makedirs(os.path.join(dist_dir, folder), exist_ok=True)

    # 7. Create launcher batch script in dist
    launcher_path = os.path.join(dist_dir, "start_CamAI.bat")
    with open(launcher_path, "w", encoding="utf-8") as f:
        f.write("@echo off\n")
        f.write("cd /d \"%~dp0\"\n")
        f.write("start \"\" powershell -WindowStyle Hidden -NoProfile -Command \"Start-Sleep -Seconds 3; Start-Process 'http://localhost:8000'\"\n")
        f.write("CamAI.exe\n")
        f.write("pause\n")
    print("   [LAUNCHER] Created start_CamAI.bat launcher")


def create_zip_archive(dist_dir, selected_models):
    """Create a compressed .zip archive of dist_dir in dist/."""
    tag = "_".join([m.replace(".pt", "").replace("yolo11", "") for m in selected_models])
    if len(selected_models) == 4 and all(f"yolo11{k}.pt" in selected_models for k in ["n", "s", "m", "l"]):
        tag = "all_models"

    zip_filename = os.path.join("dist", f"CamAI_{tag}.zip" if tag != "all_models" else "CamAI.zip")
    print(f"\n[ZIP] Creating archive: {zip_filename}...")

    with zipfile.ZipFile(zip_filename, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, files in os.walk(dist_dir):
            for file in files:
                full_path = os.path.join(root, file)
                rel_path = os.path.relpath(full_path, os.path.dirname(dist_dir))
                zf.write(full_path, rel_path)

    zip_size_mb = os.path.getsize(zip_filename) / (1024 * 1024)
    print(f"[OK] Zip archive created: {zip_filename} ({zip_size_mb:.1f} MB)")
    return zip_filename


def main():
    args = parse_arguments()

    print("=" * 60)
    print("       CamAI Software Export & Packaging System")
    print("=" * 60)

    # Parse and resolve models to bundle
    all_known_or_available = [m["id"] for m in get_available_models()]
    selected_models = parse_model_selection(
        args.models,
        available_models=all_known_or_available,
        exclude_str=args.exclude_models,
    )

    if not selected_models:
        print("[ERROR] No models selected for bundling! Check --models / --exclude-models flags.")
        sys.exit(1)

    # Validate default model
    default_model = args.default_model
    if not default_model:
        default_model = "yolo11s.pt" if "yolo11s.pt" in selected_models else selected_models[0]
    elif default_model not in selected_models:
        print(f"[WARNING] Specified default model '{default_model}' is not in bundled models {selected_models}!")
        print(f"   Adjusting default model to '{selected_models[0]}'.")
        default_model = selected_models[0]

    # Parse feature flags
    features = parse_features(args.features)

    print(f"Selected Models : {', '.join(selected_models)}")
    print(f"Default Model   : {default_model}")
    print(f"Feature Flags   : {features}")
    print(f"Destination Dir : {args.output_dir}")

    # Ensure models are downloaded
    ensure_models_downloaded(selected_models)

    # PyInstaller build step
    exe_path = os.path.join(args.output_dir, "CamAI.exe")
    should_build = not args.skip_build or not os.path.exists(exe_path)

    if should_build:
        run_pyinstaller(selected_models, clean=args.clean)
    else:
        print(f"\n[SKIP] Skipping PyInstaller build (using existing {exe_path}).")

    # Assemble distribution files & feature flags
    package_distribution(args.output_dir, selected_models, default_model, features)

    # Create zip archive if requested
    zip_path = None
    if args.create_zip:
        zip_path = create_zip_archive(args.output_dir, selected_models)

    print("\n" + "=" * 60)
    print("EXPORT COMPLETED SUCCESSFULLY!")
    print(f"Output folder  : {os.path.abspath(args.output_dir)}")
    if zip_path:
        print(f"Dist package   : {os.path.abspath(zip_path)}")
    print(f"Models included: {', '.join(selected_models)}")
    print("=" * 60 + "\n")


if __name__ == "__main__":
    main()
