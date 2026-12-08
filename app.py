"""Stiker Studio — Web App Server (http://localhost:8780).

Usage:
    python app.py [--port 8780] [--host 127.0.0.1] [--open]
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import mimetypes
import os
import re
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np
from PIL import Image

from stiker_studio import enhance, laptop, models, sheet

ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
DATA_DIR = ROOT / "data"
MODELS_DIR = DATA_DIR / "models"
ORIGINALS_DIR = DATA_DIR / "originals"
CUTOUTS_DIR = DATA_DIR / "cutouts"
STICKERS_DIR = DATA_DIR / "stickers"
OUT_DIR = DATA_DIR / "output"
LAPTOP_DIR = DATA_DIR / "laptop"
DB_FILE = DATA_DIR / "stickers.json"

for _d in (MODELS_DIR, ORIGINALS_DIR, CUTOUTS_DIR, STICKERS_DIR, OUT_DIR, LAPTOP_DIR):
    _d.mkdir(parents=True, exist_ok=True)

LOCK = threading.Lock()


def _load_db() -> dict:
    if DB_FILE.is_file():
        try:
            return json.loads(DB_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    return {
        "stickers": [],
        "sim_config": dict(laptop.LAPTOP_PRESETS["hp14s"], preset="hp14s"),
        "sim_meta": None,
        "photo_meta": None,
        "layouts": {"sim": [], "photo": []},
    }


def _save_db(db: dict) -> None:
    DB_FILE.write_text(json.dumps(db, indent=2, ensure_ascii=False), encoding="utf-8")


def _ensure_sim_bg(db: dict) -> dict:
    bg_path = LAPTOP_DIR / "bg_sim.jpg"
    if not bg_path.is_file() or not db.get("sim_meta"):
        img, meta = laptop.render_simulated_laptop(db["sim_config"])
        img.save(bg_path, quality=94)
        db["sim_meta"] = meta
        _save_db(db)
    return db["sim_meta"]


def _decode_data_url(data_url: str) -> bytes:
    if "," in data_url and data_url.startswith("data:"):
        data_url = data_url.split(",", 1)[1]
    return base64.b64decode(data_url)


def _slug(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "_", Path(name).stem).strip("_")
    return (s or "stiker")[:40]


def _render_sticker_preview_png(cutout_path: Path, out_path: Path, outline_mm: float, cm: float) -> tuple[int, int]:
    rgba = np.array(Image.open(cutout_path).convert("RGBA"))
    st_rgba, _, _ = enhance.add_diecut_outline(rgba, target_cm=cm, dpi=150, outline_mm=outline_mm)
    im = Image.fromarray(st_rgba, "RGBA")
    im.save(out_path)
    return im.size


def _sticker_map(db: dict) -> dict[str, Path]:
    out = {}
    for s in db["stickers"]:
        p = STICKERS_DIR / f"{s['id']}.png"
        if p.is_file():
            out[s["id"]] = p
    return out


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj: dict | list, code: int = 200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8"))

    def do_GET(self):
        u = urlparse(self.path)
        p = u.path

        if p == "/":
            return self._send(200, (STATIC_DIR / "index.html").read_bytes(), "text/html; charset=utf-8")

        if p.startswith("/static/"):
            target = (STATIC_DIR / Path(p[len("/static/"):]).name)
            if target.is_file():
                ct = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
                return self._send(200, target.read_bytes(), ct)
            return self._send(404, b"not found", "text/plain")

        if p == "/api/state":
            with LOCK:
                db = _load_db()
                sim_meta = _ensure_sim_bg(db)
            return self._json({
                "ai_available": models.ai_available(),
                "models": models.list_models_status(MODELS_DIR),
                "stickers": db["stickers"],
                "sheet_presets": sheet.SHEET_PRESETS_MM,
                "laptop_presets": laptop.LAPTOP_PRESETS,
                "sim_config": db["sim_config"],
                "sim_meta": sim_meta,
                "photo_meta": db.get("photo_meta"),
                "has_photo": (LAPTOP_DIR / "bg_photo.jpg").is_file() and bool(db.get("photo_meta")),
                "layouts": db.get("layouts", {"sim": [], "photo": []}),
            })

        # Media routes
        media_roots = [
            ("/media/original/", ORIGINALS_DIR),
            ("/media/cutout/", CUTOUTS_DIR),
            ("/media/sticker/", STICKERS_DIR),
            ("/media/output/", OUT_DIR),
            ("/media/laptop/", LAPTOP_DIR),
        ]
        for prefix, folder in media_roots:
            if p.startswith(prefix):
                fname = Path(p[len(prefix):]).name
                target = folder / fname
                if target.is_file():
                    ct = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
                    return self._send(200, target.read_bytes(), ct)
                return self._send(404, b"not found", "text/plain")

        self._send(404, b"not found", "text/plain")

    def do_DELETE(self):
        u = urlparse(self.path)
        p = u.path
        if p.startswith("/api/stickers/"):
            sid = p[len("/api/stickers/"):]
            with LOCK:
                db = _load_db()
                db["stickers"] = [s for s in db["stickers"] if s["id"] != sid]
                for v in ("sim", "photo"):
                    db["layouts"][v] = [it for it in db["layouts"].get(v, []) if it.get("id") != sid]
                _save_db(db)
            for folder in (ORIGINALS_DIR, CUTOUTS_DIR, STICKERS_DIR):
                f = folder / f"{sid}.png"
                if f.is_file():
                    try:
                        f.unlink()
                    except OSError:
                        pass
            return self._json({"ok": True})
        self._send(404, b"not found", "text/plain")

    def do_POST(self):
        u = urlparse(self.path)
        p = u.path
        try:
            body = self._read_json()
        except Exception as e:
            return self._json({"error": f"JSON tidak valid: {e}"}, 400)

        try:
            if p == "/api/models/download":
                mid = body.get("model_id", "")
                models.ensure_model(mid, MODELS_DIR)
                return self._json({"ok": True, "models": models.list_models_status(MODELS_DIR)})

            if p == "/api/stickers/upload":
                return self._handle_upload(body)

            if p.startswith("/api/stickers/") and p.endswith("/reprocess"):
                sid = p[len("/api/stickers/"):-len("/reprocess")]
                return self._handle_reprocess(sid, body)

            if p == "/api/sheet/build":
                return self._handle_sheet_build(body)

            if p == "/api/laptop/sim":
                return self._handle_laptop_sim(body)

            if p == "/api/laptop/photo":
                return self._handle_laptop_photo(body)

            if p == "/api/laptop/photo/calibrate":
                return self._handle_laptop_calibrate(body)

            if p == "/api/laptop/arrange":
                return self._handle_laptop_arrange(body)

            if p == "/api/laptop/layout":
                return self._handle_laptop_layout(body)

            if p == "/api/laptop/save":
                return self._handle_laptop_save(body)

            return self._send(404, b"not found", "text/plain")
        except Exception as e:
            return self._json({"error": str(e)}, 500)

    def _handle_upload(self, body: dict):
        data_url = body.get("image", "")
        if not data_url:
            return self._json({"error": "Gambar kosong."}, 400)
        raw = _decode_data_url(data_url)
        orig_im = Image.open(io.BytesIO(raw)).convert("RGBA")

        sid = f"{_slug(body.get('filename', 'stiker'))}_{uuid.uuid4().hex[:6]}"
        label = (body.get("label") or Path(body.get("filename", "Stiker")).stem)[:48]
        bg_mode = body.get("bg_mode", "auto")
        upscale_mode = body.get("upscale_mode", "none")
        bg_tolerance = int(body.get("bg_tolerance", 35))
        outline_mm = float(body.get("outline_mm", 2.2))
        default_cm = float(body.get("cm", 6.0))

        orig_path = ORIGINALS_DIR / f"{sid}.png"
        orig_im.save(orig_path)

        cutout_im = enhance.prepare_sticker(orig_im, bg_mode, upscale_mode, MODELS_DIR, bg_tolerance)
        cutout_path = CUTOUTS_DIR / f"{sid}.png"
        cutout_im.save(cutout_path)

        sticker_path = STICKERS_DIR / f"{sid}.png"
        _render_sticker_preview_png(cutout_path, sticker_path, outline_mm, default_cm)

        rec = {
            "id": sid,
            "label": label,
            "orig_w": orig_im.width,
            "orig_h": orig_im.height,
            "w": cutout_im.width,
            "h": cutout_im.height,
            "bg_mode": bg_mode,
            "upscale_mode": upscale_mode,
            "bg_tolerance": bg_tolerance,
            "outline_mm": outline_mm,
            "cm": default_cm,
            "qty": 1,
            "updated": int(time.time()),
        }
        with LOCK:
            db = _load_db()
            db["stickers"].append(rec)
            _save_db(db)
        return self._json({"ok": True, "sticker": rec, "models": models.list_models_status(MODELS_DIR)})

    def _handle_reprocess(self, sid: str, body: dict):
        orig_path = ORIGINALS_DIR / f"{sid}.png"
        if not orig_path.is_file():
            return self._json({"error": "Stiker tidak ditemukan."}, 404)

        orig_im = Image.open(orig_path).convert("RGBA")
        bg_mode = body.get("bg_mode", "auto")
        upscale_mode = body.get("upscale_mode", "none")
        bg_tolerance = int(body.get("bg_tolerance", 35))
        outline_mm = float(body.get("outline_mm", 2.2))
        cm = float(body.get("cm", 6.0))
        label = body.get("label")

        cutout_im = enhance.prepare_sticker(orig_im, bg_mode, upscale_mode, MODELS_DIR, bg_tolerance)
        cutout_path = CUTOUTS_DIR / f"{sid}.png"
        cutout_im.save(cutout_path)

        sticker_path = STICKERS_DIR / f"{sid}.png"
        _render_sticker_preview_png(cutout_path, sticker_path, outline_mm, cm)

        with LOCK:
            db = _load_db()
            target = None
            for s in db["stickers"]:
                if s["id"] == sid:
                    s.update({
                        "w": cutout_im.width,
                        "h": cutout_im.height,
                        "bg_mode": bg_mode,
                        "upscale_mode": upscale_mode,
                        "bg_tolerance": bg_tolerance,
                        "outline_mm": outline_mm,
                        "cm": cm,
                        "updated": int(time.time()),
                    })
                    if label:
                        s["label"] = str(label)[:48]
                    target = s
                    break
            _save_db(db)
        return self._json({"ok": True, "sticker": target, "models": models.list_models_status(MODELS_DIR)})

    def _handle_sheet_build(self, body: dict):
        items_req = body.get("items", [])
        sheet_mm = (float(body.get("sheet_w_mm", 329)), float(body.get("sheet_h_mm", 483)))
        margin_mm = float(body.get("margin_mm", 15.0))
        gap_mm = float(body.get("gap_mm", 3.0))
        outline_mm = float(body.get("outline_mm", 2.2))

        with LOCK:
            db = _load_db()
            by_id = {s["id"]: s for s in db["stickers"]}

        payload = []
        for it in items_req:
            sid = it.get("id")
            if sid in by_id:
                cpath = CUTOUTS_DIR / f"{sid}.png"
                if cpath.is_file():
                    payload.append({
                        "id": sid,
                        "label": by_id[sid]["label"],
                        "path": cpath,
                        "cm": float(it.get("cm", by_id[sid]["cm"])),
                        "qty": int(it.get("qty", 1)),
                    })

        res = sheet.build_sheet(
            payload,
            OUT_DIR,
            sheet_mm=sheet_mm,
            margin_mm=margin_mm,
            gap_mm=gap_mm,
            outline_mm=outline_mm,
        )
        return self._json(res)

    def _handle_laptop_sim(self, body: dict):
        with LOCK:
            db = _load_db()
            cfg = dict(db["sim_config"])
            preset = body.get("preset")
            if preset and preset in laptop.LAPTOP_PRESETS and body.get("apply_preset"):
                cfg = dict(laptop.LAPTOP_PRESETS[preset], preset=preset)
            else:
                for k in ("preset", "name", "width_cm", "height_cm", "color", "finish",
                          "corner_cm", "hinge_cm", "logo_style", "logo_text", "logo_cm", "logo_y"):
                    if k in body:
                        cfg[k] = body[k]
            img, meta = laptop.render_simulated_laptop(cfg)
            img.save(LAPTOP_DIR / "bg_sim.jpg", quality=94)
            db["sim_config"] = cfg
            db["sim_meta"] = meta
            _save_db(db)
        return self._json({"ok": True, "sim_config": cfg, "sim_meta": meta})

    def _handle_laptop_photo(self, body: dict):
        data_url = body.get("image", "")
        rotate = int(body.get("rotate", 0)) % 360
        lid_width_cm = float(body.get("lid_width_cm", 32.4))

        if data_url:
            raw = _decode_data_url(data_url)
            im = Image.open(io.BytesIO(raw)).convert("RGB")
            im.save(LAPTOP_DIR / "bg_photo_raw.jpg", quality=95)
        else:
            raw_path = LAPTOP_DIR / "bg_photo_raw.jpg"
            if not raw_path.is_file():
                return self._json({"error": "Belum ada foto laptop."}, 400)
            im = Image.open(raw_path).convert("RGB")

        if rotate == 90:
            im = im.transpose(Image.ROTATE_270)
        elif rotate == 180:
            im = im.transpose(Image.ROTATE_180)
        elif rotate == 270:
            im = im.transpose(Image.ROTATE_90)

        # Cap max dimension to 1800px so UI and FFT stay snappy
        if max(im.size) > 1800:
            im.thumbnail((1800, 1800), Image.LANCZOS)

        im.save(LAPTOP_DIR / "bg_photo.jpg", quality=94)
        W, H = im.size
        # Default lid rectangle: 84% centered
        x0, y0, x1, y1 = round(W * 0.08), round(H * 0.08), round(W * 0.92), round(H * 0.92)
        px_per_cm = max(5.0, (x1 - x0) / max(10.0, lid_width_cm))
        meta = {
            "W": W,
            "H": H,
            "rotate": rotate,
            "lid_width_cm": lid_width_cm,
            "px_per_cm": px_per_cm,
            "origin": [x0, y0],
            "lid_poly": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]],
            "exclusions": [],
            "corner": [x0 + 24, y0 + 24],
            "brightness": 0.88,
        }
        with LOCK:
            db = _load_db()
            db["photo_meta"] = meta
            _save_db(db)
        return self._json({"ok": True, "photo_meta": meta})

    def _handle_laptop_calibrate(self, body: dict):
        with LOCK:
            db = _load_db()
            meta = db.get("photo_meta")
            if not meta:
                return self._json({"error": "Upload foto laptop dulu."}, 400)
            lid_poly = body.get("lid_poly", meta["lid_poly"])
            lid_width_cm = float(body.get("lid_width_cm", meta.get("lid_width_cm", 32.4)))
            xs = [p[0] for p in lid_poly]
            ys = [p[1] for p in lid_poly]
            lid_w_px = max(40.0, max(xs) - min(xs))
            px_per_cm = lid_w_px / max(10.0, lid_width_cm)
            meta.update({
                "lid_poly": lid_poly,
                "lid_width_cm": lid_width_cm,
                "px_per_cm": px_per_cm,
                "origin": [min(xs), min(ys)],
                "corner": [min(xs) + 24, min(ys) + 24],
                "exclusions": body.get("exclusions", meta.get("exclusions", [])),
                "brightness": float(body.get("brightness", meta.get("brightness", 0.88))),
            })
            db["photo_meta"] = meta
            _save_db(db)
        return self._json({"ok": True, "photo_meta": meta})

    def _handle_laptop_arrange(self, body: dict):
        view = body.get("view", "sim")
        mode = body.get("mode", "rapi")
        items = body.get("items", [])
        with LOCK:
            db = _load_db()
            meta = db["sim_meta"] if view == "sim" else db.get("photo_meta")
            smap = _sticker_map(db)
        if not meta:
            return self._json({"error": "Tampilan laptop belum siap."}, 400)
        valid = [it for it in items if it.get("id") in smap]
        if mode == "tumpuk":
            res = laptop.arrange_tumpuk(meta, valid, smap)
        else:
            res = laptop.arrange_rapi(meta, valid, smap)
        return self._json({"items": res})

    def _handle_laptop_layout(self, body: dict):
        view = body.get("view", "sim")
        items = body.get("items", [])
        with LOCK:
            db = _load_db()
            db.setdefault("layouts", {"sim": [], "photo": []})[view] = items
            _save_db(db)
        return self._json({"ok": True})

    def _handle_laptop_save(self, body: dict):
        view = body.get("view", "sim")
        items = body.get("items", [])
        with LOCK:
            db = _load_db()
            meta = db["sim_meta"] if view == "sim" else db.get("photo_meta")
            smap = _sticker_map(db)
            db.setdefault("layouts", {"sim": [], "photo": []})[view] = items
            _save_db(db)
        if not meta:
            return self._json({"error": "Tampilan laptop belum siap."}, 400)
        bg_path = LAPTOP_DIR / ("bg_sim.jpg" if view == "sim" else "bg_photo.jpg")
        out_name = f"preview_laptop_{view}.jpg"
        out_path = OUT_DIR / out_name
        laptop.render_laptop_preview(bg_path, meta, items, smap, out_path)
        return self._json({"ok": True, "url": f"/media/output/{out_name}?t={int(time.time())}", "file": out_name})


def main():
    ap = argparse.ArgumentParser(description="Stiker Studio Web Server")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8780)
    ap.add_argument("--open", action="store_true", help="Buka browser otomatis")
    args = ap.parse_args()

    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    url = f"http://{args.host}:{args.port}"
    print(f"Stiker Studio aktif di {url}", flush=True)
    if args.open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nServer dihentikan.")


if __name__ == "__main__":
    main()
