"""ONNX AI model registry, auto-downloader, and session cache.

Models are downloaded on-demand into `data/models/` (no PyTorch required — only `onnxruntime`).
If `STIKER_MODEL_DIRS` is set (semicolon/colon-separated paths), existing ONNX files there are reused
without re-downloading.
"""
from __future__ import annotations

import os
import threading
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

try:
    import onnxruntime as ort
except ImportError:
    ort = None


@dataclass(frozen=True)
class ModelSpec:
    id: str
    task: str          # "background" | "upscale"
    name: str
    description: str
    filename: str
    url: str
    size_mb: float
    scale: int = 1
    license: str = ""


MODELS: dict[str, ModelSpec] = {
    # --- Background Removal ---
    "bg-birefnet-lite": ModelSpec(
        id="bg-birefnet-lite",
        task="background",
        name="BiRefNet Lite (AI)",
        description="Hapus background akurat & tepi rapi (rekomendasi, ~214 MB).",
        filename="BiRefNet-general-bb_swin_v1_tiny-epoch_232.onnx",
        url="https://github.com/danielgatis/rembg/releases/download/v0.0.0/BiRefNet-general-bb_swin_v1_tiny-epoch_232.onnx",
        size_mb=213.6,
        license="MIT",
    ),
    "bg-isnet": ModelSpec(
        id="bg-isnet",
        task="background",
        name="ISNet General (AI)",
        description="Hapus background cepat untuk objek & ilustrasi (~170 MB).",
        filename="isnet-general-use.onnx",
        url="https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx",
        size_mb=170.0,
        license="Apache-2.0",
    ),
    # --- Upscaling ---
    "up-clear-reality-x4": ModelSpec(
        id="up-clear-reality-x4",
        task="upscale",
        name="ClearReality 4x (AI Cepat)",
        description="Super ringan (1.7 MB) & cepat, hasil natural untuk foto/stiker.",
        filename="clear_reality_x4.onnx",
        url="https://github.com/facefusion/facefusion-assets/releases/download/models-3.0.0/clear_reality_x4.onnx",
        size_mb=1.7,
        scale=4,
        license="CC BY-NC-SA 4.0",
    ),
    "up-ultrasharp-x4": ModelSpec(
        id="up-ultrasharp-x4",
        task="upscale",
        name="UltraSharp 4x (AI Ilustrasi/Anime)",
        description="Sangat tajam untuk ilustrasi, anime, logo, dan teks (~64 MB).",
        filename="ultra_sharp_x4.onnx",
        url="https://github.com/facefusion/facefusion-assets/releases/download/models-3.0.0/ultra_sharp_x4.onnx",
        size_mb=63.9,
        scale=4,
        license="CC BY-NC-SA 4.0",
    ),
    "up-real-esrgan-x4": ModelSpec(
        id="up-real-esrgan-x4",
        task="upscale",
        name="Real-ESRGAN 4x (AI Serbaguna)",
        description="Hapus noise & artefak JPEG, perbesar 4x (~66 MB).",
        filename="real_esrgan_x4.onnx",
        url="https://github.com/facefusion/facefusion-assets/releases/download/models-3.0.0/real_esrgan_x4.onnx",
        size_mb=66.3,
        scale=4,
        license="BSD-3-Clause",
    ),
    "up-real-esrgan-x2": ModelSpec(
        id="up-real-esrgan-x2",
        task="upscale",
        name="Real-ESRGAN 2x (AI Ringan)",
        description="Pembesaran 2x lebih ringan (~66 MB).",
        filename="real_esrgan_x2.onnx",
        url="https://github.com/facefusion/facefusion-assets/releases/download/models-3.0.0/real_esrgan_x2.onnx",
        size_mb=66.3,
        scale=2,
        license="BSD-3-Clause",
    ),
}

_SESSIONS: dict[str, object] = {}
_LOCK = threading.Lock()
_DOWNLOAD_STATE: dict[str, dict] = {}


def ai_available() -> bool:
    return ort is not None


def _extra_dirs() -> list[Path]:
    raw = os.environ.get("STIKER_MODEL_DIRS", "")
    dirs = [Path(p.strip()) for p in raw.split(os.pathsep) if p.strip()]
    return [d for d in dirs if d.is_dir()]


def find_model_path(model_id: str, models_dir: Path) -> Path | None:
    spec = MODELS[model_id]
    local = models_dir / spec.filename
    if local.is_file() and local.stat().st_size > 100_000:
        return local
    # Also check alternate alias for ISNet (e.g. isnet.onnx)
    aliases = [spec.filename]
    if model_id == "bg-isnet":
        aliases.append("isnet.onnx")
    for d in _extra_dirs():
        for name in aliases:
            cand = d / name
            if cand.is_file() and cand.stat().st_size > 100_000:
                return cand
    return None


def list_models_status(models_dir: Path) -> list[dict]:
    out = []
    for m in MODELS.values():
        p = find_model_path(m.id, models_dir)
        dl = _DOWNLOAD_STATE.get(m.id)
        out.append({
            "id": m.id,
            "task": m.task,
            "name": m.name,
            "description": m.description,
            "size_mb": m.size_mb,
            "scale": m.scale,
            "license": m.license,
            "installed": p is not None,
            "downloading": bool(dl and dl.get("active")),
            "progress": dl.get("progress", 0) if dl else (100 if p else 0),
        })
    return out


def ensure_model(
    model_id: str,
    models_dir: Path,
    progress_cb: Callable[[float], None] | None = None,
) -> Path:
    if model_id not in MODELS:
        raise ValueError(f"Model tidak dikenal: {model_id}")
    existing = find_model_path(model_id, models_dir)
    if existing is not None:
        return existing

    spec = MODELS[model_id]
    models_dir.mkdir(parents=True, exist_ok=True)
    target = models_dir / spec.filename
    tmp = models_dir / (spec.filename + ".part")

    _DOWNLOAD_STATE[model_id] = {"active": True, "progress": 0}
    try:
        req = urllib.request.Request(spec.url, headers={"User-Agent": "StikerStudio/1.0"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            with open(tmp, "wb") as f:
                while True:
                    chunk = resp.read(1024 * 256)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    if total > 0:
                        pct = min(99.0, done * 100.0 / total)
                        _DOWNLOAD_STATE[model_id]["progress"] = round(pct, 1)
                        if progress_cb:
                            progress_cb(pct)
        tmp.replace(target)
        _DOWNLOAD_STATE[model_id] = {"active": False, "progress": 100}
        return target
    except Exception:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        _DOWNLOAD_STATE[model_id] = {"active": False, "progress": 0}
        raise


def get_session(model_id: str, models_dir: Path):
    if ort is None:
        raise RuntimeError(
            "onnxruntime belum terpasang. Install dengan: pip install onnxruntime "
            "(atau pip install onnxruntime-directml untuk GPU Windows)."
        )
    with _LOCK:
        if model_id in _SESSIONS:
            return _SESSIONS[model_id]
        path = ensure_model(model_id, models_dir)
        opts = ort.SessionOptions()
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        avail = ort.get_available_providers()
        # BiRefNet/ISNet are most stable on CPU; upscalers can use DirectML/CUDA if available
        spec = MODELS[model_id]
        if spec.task == "upscale":
            providers = [p for p in ("CUDAExecutionProvider", "DmlExecutionProvider", "CPUExecutionProvider") if p in avail]
        else:
            providers = ["CPUExecutionProvider"]
        sess = ort.InferenceSession(str(path), sess_options=opts, providers=providers)
        _SESSIONS[model_id] = sess
        return sess
