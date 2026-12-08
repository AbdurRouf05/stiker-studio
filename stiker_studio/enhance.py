"""Sticker image preparation & enhancement pipeline.

Supports:
- Ready-made transparent PNGs (skip AI)
- Fast OpenCV background removal (solid bg / ink illustration) — zero AI needed
- AI background removal (BiRefNet Lite / ISNet via ONNX Runtime)
- AI Upscaling (ClearReality 4x, UltraSharp 4x, Real-ESRGAN 4x/2x via tiled ONNX Runtime)
- Fast classical sharpen + 2x upscale (Lanczos + Unsharp Mask)
- Crisp Flat-Logo cleanup (removes compression artifacts & sharpens flat vector-like logos)
- Die-cut white sticker outline generation
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Callable

import cv2
import numpy as np
from PIL import Image

from . import models


def fill_holes(mask_u8: np.ndarray) -> np.ndarray:
    h, w = mask_u8.shape
    padded = np.pad(mask_u8, 1, mode="constant", constant_values=0)
    ff = padded.copy()
    cv2.floodFill(ff, np.zeros((h + 4, w + 4), np.uint8), (0, 0), 255)
    filled = padded | cv2.bitwise_not(ff)
    return filled[1:-1, 1:-1]


def trim_rgba(rgba: np.ndarray, alpha_thresh: int = 10, pad: int = 2) -> np.ndarray:
    ys, xs = np.where(rgba[..., 3] > alpha_thresh)
    if len(ys) == 0:
        return rgba
    y0, y1 = max(0, int(ys.min()) - pad), min(rgba.shape[0], int(ys.max()) + 1 + pad)
    x0, x1 = max(0, int(xs.min()) - pad), min(rgba.shape[1], int(xs.max()) + 1 + pad)
    return rgba[y0:y1, x0:x1].copy()


def has_meaningful_alpha(rgba: np.ndarray) -> bool:
    al = rgba[..., 3]
    transparent_ratio = float((al < 240).mean())
    opaque_ratio = float((al > 20).mean())
    return transparent_ratio > 0.03 and opaque_ratio > 0.03


# ---------------- Background Removal ----------------

def remove_bg_color(rgb: np.ndarray, tolerance: int = 35) -> np.ndarray:
    """Fast background removal for solid/uniform background images (no AI needed)."""
    h, w = rgb.shape[:2]
    border = np.concatenate([
        rgb[:4].reshape(-1, 3),
        rgb[-4:].reshape(-1, 3),
        rgb[:, :4].reshape(-1, 3),
        rgb[:, -4:].reshape(-1, 3),
    ], axis=0)
    bg = np.median(border, axis=0)
    dist = np.abs(rgb.astype(np.int16) - bg.astype(np.int16)).sum(axis=2)
    fg = (dist > tolerance).astype(np.uint8) * 255

    # Remove tiny noise specks & fill interior holes
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, k)
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(fg)
    if n > 1:
        max_area = st[1:, 4].max()
        keep = np.zeros_like(fg)
        for i in range(1, n):
            if st[i, 4] >= max_area * 0.015:
                keep[lab == i] = 255
        fg = keep
    fg = fill_holes(fg)
    fg = cv2.GaussianBlur(fg, (0, 0), 0.8)
    return np.dstack([rgb, fg])


def remove_bg_ink(rgb: np.ndarray) -> np.ndarray:
    """Fast extraction for dark/colorful artwork on light/white background (no AI needed)."""
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    fg = (((gray < 210) | ((hsv[..., 1] > 45) & (hsv[..., 2] > 50))) * 255).astype(np.uint8)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, k)
    n, lab, st, _ = cv2.connectedComponentsWithStats(fg)
    if n > 1:
        max_area = st[1:, 4].max()
        keep = np.zeros_like(fg)
        for i in range(1, n):
            if st[i, 4] >= max_area * 0.01:
                keep[lab == i] = 255
        fg = keep
    fg = fill_holes(fg)
    fg = cv2.GaussianBlur(fg, (0, 0), 0.8)
    return np.dstack([rgb, fg])


def remove_bg_ai(rgb: np.ndarray, model_id: str, models_dir: Path) -> np.ndarray:
    """AI background removal using BiRefNet Lite or ISNet ONNX."""
    sess = models.get_session(model_id, models_dir)
    inp = sess.get_inputs()[0]
    ih = inp.shape[2] if isinstance(inp.shape[2], int) else 1024
    iw = inp.shape[3] if isinstance(inp.shape[3], int) else 1024

    shrink = rgb.shape[0] * rgb.shape[1] > ih * iw
    x = cv2.resize(rgb, (iw, ih), interpolation=cv2.INTER_AREA if shrink else cv2.INTER_CUBIC)
    x = x.astype(np.float32) / 255.0

    if model_id == "bg-birefnet-lite":
        mean = np.array([0.485, 0.456, 0.406], np.float32)
        std = np.array([0.229, 0.224, 0.225], np.float32)
        x = (x - mean) / std
    else:  # ISNet
        x = x - 0.5

    out = sess.run(None, {inp.name: np.ascontiguousarray(x.transpose(2, 0, 1)[None])})[0]
    mask = out.reshape(out.shape[-2:]).astype(np.float32)
    if model_id == "bg-birefnet-lite":
        mask = 1.0 / (1.0 + np.exp(-np.clip(mask, -30, 30)))
    else:
        lo, hi = float(mask.min()), float(mask.max())
        mask = (mask - lo) / (hi - lo + 1e-6)

    mask = np.clip(mask, 0.0, 1.0)
    mask_u8 = cv2.resize((mask * 255).round().astype(np.uint8), (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_LINEAR)
    # Clean faint halo
    mask_u8[mask_u8 < 18] = 0
    return np.dstack([rgb, mask_u8])


# ---------------- Tiled ONNX Super-Resolution ----------------

def _ceil16(n: int) -> int:
    return -(-n // 16) * 16


def _fit_tile(length: int, tile: int, overlap: int) -> int:
    if length <= tile:
        return _ceil16(length)
    n = math.ceil((length - overlap) / (tile - overlap))
    return min(tile, _ceil16(math.ceil((length - overlap) / n) + overlap))


def _starts(length: int, tile: int, overlap: int) -> list[int]:
    if length <= tile:
        return [0]
    n = math.ceil((length - overlap) / (tile - overlap))
    return [round(i * (length - tile) / (n - 1)) for i in range(n)]


def _ramp(n: int, ramp: int) -> np.ndarray:
    t = (np.arange(min(ramp, n), dtype=np.float32) + 0.5) / ramp
    edge = t * t * (3 - 2 * t)
    w = np.ones(n, np.float32)
    w[:len(edge)] = edge
    w[n - len(edge):] = np.minimum(w[n - len(edge):], edge[::-1])
    return np.maximum(w, 1e-4)


def upscale_rgb_onnx(
    rgb: np.ndarray,
    model_id: str,
    models_dir: Path,
    tile: int = 256,
    overlap: int = 16,
    progress_cb: Callable[[float], None] | None = None,
) -> np.ndarray:
    sess = models.get_session(model_id, models_dir)
    inp_name = sess.get_inputs()[0].name
    scale = models.MODELS[model_id].scale

    h, w = rgb.shape[:2]
    pad = overlap
    th = _fit_tile(h + 2 * pad, tile, overlap)
    tw = _fit_tile(w + 2 * pad, tile, overlap)
    ph, pw = max(h + 2 * pad, th), max(w + 2 * pad, tw)

    src = np.pad(rgb, ((pad, ph - h - pad), (pad, pw - w - pad), (0, 0)), mode="reflect")
    src = src.transpose(2, 0, 1).astype(np.float32) / 255.0

    ys, xs = _starts(ph, th, overlap), _starts(pw, tw, overlap)
    ry, rx = _ramp(th * scale, overlap * scale), _ramp(tw * scale, overlap * scale)
    weight = ry[:, None] * rx[None, :]

    acc = np.zeros((3, ph * scale, pw * scale), np.float32)
    wsum = np.zeros((ph * scale, pw * scale), np.float32)

    total, done = len(ys) * len(xs), 0
    for y in ys:
        for x in xs:
            patch = np.ascontiguousarray(src[None, :, y:y + th, x:x + tw])
            res = sess.run(None, {inp_name: patch})[0][0]
            np.clip(res, 0.0, 1.0, out=res)
            acc[:, y * scale:(y + th) * scale, x * scale:(x + tw) * scale] += res * weight
            wsum[y * scale:(y + th) * scale, x * scale:(x + tw) * scale] += weight
            done += 1
            if progress_cb:
                progress_cb(done / total)

    acc /= np.maximum(wsum[None], 1e-6)
    crop = acc[:, pad * scale:(pad + h) * scale, pad * scale:(pad + w) * scale]
    return np.clip(crop.transpose(1, 2, 0) * 255.0 + 0.5, 0, 255).astype(np.uint8)


def upscale_rgba(
    rgba: np.ndarray,
    mode: str,
    models_dir: Path,
    max_input_dim: int = 1200,
) -> np.ndarray:
    """Enhance / upscale an RGBA sticker cutout."""
    if mode == "none":
        return rgba

    h, w = rgba.shape[:2]
    rgb = rgba[..., :3]
    alpha = rgba[..., 3]

    # Composite onto white/neutral before upscaling so transparent edges don't bleed black
    aa = alpha.astype(np.float32)[..., None] / 255.0
    rgb_clean = np.clip(rgb.astype(np.float32) * aa + 255.0 * (1.0 - aa), 0, 255).astype(np.uint8)

    if mode == "sharpen":
        scale = 2 if max(h, w) < 1200 else 1
        if scale > 1:
            up_rgb = cv2.resize(rgb_clean, (w * scale, h * scale), interpolation=cv2.INTER_LANCZOS4)
            up_al = cv2.resize(alpha, (w * scale, h * scale), interpolation=cv2.INTER_CUBIC)
        else:
            up_rgb, up_al = rgb_clean.copy(), alpha.copy()
        blur = cv2.GaussianBlur(up_rgb, (0, 0), 1.4)
        up_rgb = cv2.addWeighted(up_rgb, 1.45, blur, -0.45, 0)
        up_al = cv2.GaussianBlur(up_al, (0, 0), 0.7)
        return np.dstack([up_rgb, up_al])

    if mode == "flat_logo":
        # Crisp edge-preserving denoise + 2x upscale + unsharp for vector-like logos
        scale = 2 if max(h, w) < 1200 else 1
        up_rgb = cv2.resize(rgb_clean, (w * scale, h * scale), interpolation=cv2.INTER_CUBIC)
        up_al = cv2.resize(alpha, (w * scale, h * scale), interpolation=cv2.INTER_CUBIC)
        up_rgb = cv2.bilateralFilter(up_rgb, d=7, sigmaColor=45, sigmaSpace=45)
        blur = cv2.GaussianBlur(up_rgb, (0, 0), 1.2)
        up_rgb = cv2.addWeighted(up_rgb, 1.5, blur, -0.5, 0)
        up_al = cv2.GaussianBlur(up_al, (0, 0), 1.0)
        up_al = ((up_al > 127) * 255).astype(np.uint8)
        return np.dstack([up_rgb, up_al])

    # AI ONNX upscale modes
    if mode in models.MODELS:
        # Cap huge inputs so CPU/GPU doesn't OOM
        if max(h, w) > max_input_dim:
            k = max_input_dim / max(h, w)
            rgb_clean = cv2.resize(rgb_clean, (round(w * k), round(h * k)), interpolation=cv2.INTER_AREA)
            alpha = cv2.resize(alpha, (round(w * k), round(h * k)), interpolation=cv2.INTER_AREA)
        up_rgb = upscale_rgb_onnx(rgb_clean, mode, models_dir)
        up_al = cv2.resize(alpha, (up_rgb.shape[1], up_rgb.shape[0]), interpolation=cv2.INTER_CUBIC)
        up_al = cv2.GaussianBlur(up_al, (0, 0), 1.2)
        up_al = np.where(up_al > 20, up_al, 0).astype(np.uint8)
        return np.dstack([up_rgb, up_al])

    raise ValueError(f"Mode upscale tidak dikenal: {mode}")


# ---------------- Full Sticker Preparation ----------------

def prepare_sticker(
    image: Image.Image,
    bg_mode: str,
    upscale_mode: str,
    models_dir: Path,
    bg_tolerance: int = 35,
) -> Image.Image:
    """Process an uploaded image into a clean RGBA sticker cutout."""
    rgba = np.array(image.convert("RGBA"))

    if bg_mode == "ready":
        pass
    elif bg_mode == "auto":
        if not has_meaningful_alpha(rgba):
            if models.ai_available():
                rgba = remove_bg_ai(rgba[..., :3], "bg-birefnet-lite", models_dir)
            else:
                rgba = remove_bg_color(rgba[..., :3], bg_tolerance)
    elif bg_mode == "color":
        rgba = remove_bg_color(rgba[..., :3], bg_tolerance)
    elif bg_mode == "ink":
        rgba = remove_bg_ink(rgba[..., :3])
    elif bg_mode in ("bg-birefnet-lite", "bg-isnet"):
        rgba = remove_bg_ai(rgba[..., :3], bg_mode, models_dir)
    else:
        raise ValueError(f"Mode background tidak dikenal: {bg_mode}")

    rgba = trim_rgba(rgba)
    if upscale_mode and upscale_mode != "none":
        rgba = upscale_rgba(rgba, upscale_mode, models_dir)
        rgba = trim_rgba(rgba)

    return Image.fromarray(rgba, "RGBA")


def add_diecut_outline(
    rgba: np.ndarray,
    target_cm: float,
    dpi: int = 300,
    outline_mm: float = 2.2,
) -> tuple[np.ndarray, np.ndarray, float]:
    """Scale cutout to `target_cm` (longest side including outline) and add white die-cut border.

    Returns (sticker_rgba, cut_mask_u8, source_dpi).
    """
    px_per_mm = dpi / 25.4
    ol = max(0, int(round(outline_mm * px_per_mm)))
    target_px = max(20, int(round(target_cm * 10.0 * px_per_mm)) - 2 * ol)
    h, w = rgba.shape[:2]
    k = target_px / max(h, w)
    src_dpi = max(h, w) / (target_cm / 2.54)

    resized = np.array(
        Image.fromarray(rgba, "RGBA").resize(
            (max(1, round(w * k)), max(1, round(h * k))),
            Image.LANCZOS,
        )
    )

    pad = ol + 8
    padded = np.pad(resized, ((pad, pad), (pad, pad), (0, 0)))
    al = fill_holes((padded[..., 3] > 127).astype(np.uint8) * 255)

    if ol > 0:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * ol + 1, 2 * ol + 1))
        outline = cv2.dilate(al, kernel)
        outline = cv2.GaussianBlur(outline, (0, 0), max(0.8, ol * 0.45))
        outline = fill_holes(((outline > 127) * 255).astype(np.uint8))
    else:
        outline = al

    art = padded[..., :3].astype(np.float32)
    aa = padded[..., 3:4].astype(np.float32) / 255.0
    rgb = np.clip(art * aa + 255.0 * (1.0 - aa), 0, 255).astype(np.uint8)

    sticker = np.dstack([rgb, outline])
    # Trim extra padding tightly around outline
    ys, xs = np.where(outline > 0)
    if len(ys) > 0:
        y0, y1 = max(0, int(ys.min()) - 2), min(outline.shape[0], int(ys.max()) + 3)
        x0, x1 = max(0, int(xs.min()) - 2), min(outline.shape[1], int(xs.max()) + 3)
        sticker = sticker[y0:y1, x0:x1].copy()
        outline = outline[y0:y1, x0:x1].copy()
    return sticker, outline, src_dpi
