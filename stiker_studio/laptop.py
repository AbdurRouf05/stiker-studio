"""Universal Laptop Sticker Previewer:
1) Procedural Simulator for ANY laptop (editable W x D cm, color, finish, logo, presets)
2) Real Laptop Photo mode (upload any laptop photo, calibrate lid bounds + real cm width + exclusion zones)
3) Auto-Arrange ('rapi' non-overlapping & 'tumpuk' sticker-bomb) + High-Res Export
"""
from __future__ import annotations

import copy
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont
from scipy.signal import fftconvolve

PX_PER_CM = 45.0  # Canonical scale for simulated laptops (45 px = 1 cm)

LAPTOP_PRESETS: dict[str, dict] = {
    "hp14s": {
        "name": "HP 14s (Silver)",
        "width_cm": 32.4,
        "height_cm": 22.5,
        "color": "#c8ccd2",
        "finish": "brushed",
        "corner_cm": 0.95,
        "hinge_cm": 0.6,
        "logo_style": "circle",
        "logo_text": "hp",
        "logo_cm": 3.7,
        "logo_y": 0.52,
    },
    "macbook13": {
        "name": "MacBook Air 13\"",
        "width_cm": 30.4,
        "height_cm": 21.5,
        "color": "#a8acb4",
        "finish": "matte",
        "corner_cm": 1.1,
        "hinge_cm": 0.4,
        "logo_style": "circle",
        "logo_text": "",
        "logo_cm": 3.6,
        "logo_y": 0.50,
    },
    "macbook14": {
        "name": "MacBook Pro 14\" (Space Black)",
        "width_cm": 31.3,
        "height_cm": 22.1,
        "color": "#2b2d32",
        "finish": "matte",
        "corner_cm": 1.1,
        "hinge_cm": 0.4,
        "logo_style": "circle",
        "logo_text": "",
        "logo_cm": 3.8,
        "logo_y": 0.50,
    },
    "macbook16": {
        "name": "MacBook Pro 16\"",
        "width_cm": 35.6,
        "height_cm": 24.8,
        "color": "#8e939c",
        "finish": "matte",
        "corner_cm": 1.2,
        "hinge_cm": 0.4,
        "logo_style": "circle",
        "logo_text": "",
        "logo_cm": 4.2,
        "logo_y": 0.50,
    },
    "thinkpad14": {
        "name": "ThinkPad 14\" (Matte Black)",
        "width_cm": 32.8,
        "height_cm": 22.7,
        "color": "#1e1f22",
        "finish": "matte",
        "corner_cm": 0.5,
        "hinge_cm": 0.7,
        "logo_style": "corner",
        "logo_text": "ThinkPad",
        "logo_cm": 4.5,
        "logo_y": 0.14,
    },
    "zenbook14": {
        "name": "ASUS Zenbook 14\" (Clean)",
        "width_cm": 31.2,
        "height_cm": 22.0,
        "color": "#2f3848",
        "finish": "brushed",
        "corner_cm": 0.7,
        "hinge_cm": 0.5,
        "logo_style": "none",
        "logo_text": "",
        "logo_cm": 0,
        "logo_y": 0.5,
    },
    "gaming15": {
        "name": "Laptop Gaming 15.6\"",
        "width_cm": 36.0,
        "height_cm": 25.5,
        "color": "#22242a",
        "finish": "matte",
        "corner_cm": 0.6,
        "hinge_cm": 0.8,
        "logo_style": "none",
        "logo_text": "",
        "logo_cm": 0,
        "logo_y": 0.5,
    },
}


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        return (200, 204, 210)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _font(size: int, bold: bool = False):
    candidates = (
        ["seguisb.ttf", "segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"]
        if bold
        else ["segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"]
    )
    for name in candidates:
        for base in ("C:/Windows/Fonts", "/usr/share/fonts/truetype/dejavu", "/System/Library/Fonts"):
            p = Path(base) / name
            if p.is_file():
                try:
                    return ImageFont.truetype(str(p), size)
                except OSError:
                    pass
    return ImageFont.load_default()


def render_simulated_laptop(cfg: dict) -> tuple[Image.Image, dict]:
    """Generate a top-down realistic simulated laptop lid at true cm scale (45 px/cm).

    Returns (PIL RGB image, metadata dict with origin, px_per_cm, free_mask_info).
    """
    w_cm = float(cfg.get("width_cm", 32.4))
    h_cm = float(cfg.get("height_cm", 22.5))
    w_cm = max(18.0, min(50.0, w_cm))
    h_cm = max(12.0, min(38.0, h_cm))

    color_rgb = np.array(_hex_to_rgb(cfg.get("color", "#c8ccd2")), np.float32)
    finish = cfg.get("finish", "brushed")
    corner_cm = float(cfg.get("corner_cm", 0.9))
    hinge_cm = float(cfg.get("hinge_cm", 0.6))
    logo_style = cfg.get("logo_style", "circle")
    logo_text = str(cfg.get("logo_text", ""))
    logo_cm = float(cfg.get("logo_cm", 3.6))
    logo_y = float(cfg.get("logo_y", 0.5))
    label = str(cfg.get("name", f"Laptop {w_cm:.1f} x {h_cm:.1f} cm"))

    lw, lh = round(w_cm * PX_PER_CM), round(h_cm * PX_PER_CM)
    mx, top, bot = 70, 50, 110
    W, H = lw + 2 * mx, top + lh + bot
    x0, y0, x1, y1 = mx, top, mx + lw, top + lh

    rng = np.random.default_rng(14)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    vig = 1.0 - 0.10 * (((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2)
    desk = np.dstack([214 * vig, 210 * vig, 204 * vig]) + rng.normal(0, 1.5, (H, W, 1))

    # Supersampled rounded lid silhouette
    S = 4
    m = Image.new("L", (W * S, H * S), 0)
    g = ImageDraw.Draw(m)
    rad = int(max(0.2, corner_cm) * PX_PER_CM * S)
    g.rounded_rectangle((x0 * S, y0 * S, x1 * S - 1, y1 * S - 1), radius=rad, fill=255)
    lid = np.array(m.resize((W, H), Image.LANCZOS), np.float32) / 255.0

    # Soft drop shadow on desk
    sh = cv2.GaussianBlur(np.roll(np.roll(lid, 9, 0), 5, 1), (0, 0), 14) * 0.42
    sh += cv2.GaussianBlur(lid, (0, 0), 3) * 0.18
    desk = desk * (1.0 - np.clip(sh, 0, 1)[..., None])

    # Lid surface shading + texture
    u, v = (xx - x0) / max(1, lw), (yy - y0) / max(1, lh)
    sheen = 1.0 - 0.08 * v + 0.05 * np.exp(-((u * 0.8 + v * 0.6 - 0.45) / 0.28) ** 2)
    if finish == "brushed":
        tex = cv2.GaussianBlur(rng.normal(0, 1, (H, W)).astype(np.float32), (0, 0), sigmaX=55, sigmaY=0.6) * 14
    else:
        tex = rng.normal(0, 1.4, (H, W)).astype(np.float32)
    surface = color_rgb[None, None, :] * sheen[..., None] + tex[..., None]

    edge_in = lid - cv2.erode(lid, np.ones((5, 5), np.uint8))
    edge_out = cv2.dilate(lid, np.ones((3, 3), np.uint8)) - lid
    surface = surface + edge_in[..., None] * 18.0

    img = desk * (1.0 - lid[..., None]) + surface * lid[..., None]
    img = img * (1.0 - 0.45 * edge_out[..., None]) + 60.0 * 0.45 * edge_out[..., None]
    out = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(out)

    # Hinge strip at bottom
    hy0 = y1 - round(hinge_cm * PX_PER_CM)
    if hinge_cm > 0.15:
        hy1 = y1 - 5
        hx0, hx1 = x0 + round(1.5 * PX_PER_CM), x1 - round(1.5 * PX_PER_CM)
        d.line((x0 + 28, hy0 - 2, x1 - 28, hy0 - 2), fill=(120, 122, 128), width=1)
        d.rounded_rectangle((hx0, hy0 + 3, hx1, hy1), radius=7, fill=(65, 68, 74))

    exclusions: list[dict] = []
    # Optional logo
    if logo_style == "circle" and logo_cm > 0.3:
        lr = logo_cm * PX_PER_CM / 2.0
        lcx, lcy = (x0 + x1) / 2.0, y0 + logo_y * lh
        is_dark = float(color_rgb.mean()) < 110
        fill_col = (55, 58, 64, 255) if is_dark else (32, 34, 38, 255)
        ring_col = (95, 98, 105, 255) if is_dark else (155, 158, 164, 255)
        txt_col = (210, 212, 218, 255)

        sz = int(lr * 2 + 12) * S
        L = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
        gl = ImageDraw.Draw(L)
        c = sz / 2.0
        gl.ellipse((c - (lr + 1.5) * S, c - (lr + 1.5) * S, c + (lr + 1.5) * S, c + (lr + 1.5) * S), fill=ring_col)
        gl.ellipse((c - lr * S, c - lr * S, c + lr * S, c + lr * S), fill=fill_col)
        if logo_text:
            f = _font(int(lr * 0.95 * S), bold=True)
            bb = gl.textbbox((0, 0), logo_text, font=f)
            gl.text((c - (bb[0] + bb[2]) / 2, c - (bb[1] + bb[3]) / 2), logo_text, font=f, fill=txt_col)
        L = L.resize((sz // S, sz // S), Image.LANCZOS)
        out.paste(L, (int(round(lcx - L.width / 2)), int(round(lcy - L.height / 2))), L)
        exclusions.append({"type": "circle", "cx": lcx, "cy": lcy, "r": lr + 0.3 * PX_PER_CM})
    elif logo_style == "corner" and logo_text:
        f = _font(22, bold=True)
        tx, ty = x0 + round(1.8 * PX_PER_CM), y0 + round(1.4 * PX_PER_CM)
        is_dark = float(color_rgb.mean()) < 110
        d.text((tx, ty), logo_text, font=f, fill=(215, 218, 222) if is_dark else (40, 42, 46))
        exclusions.append({"type": "rect", "x0": tx - 10, "y0": ty - 8, "x1": tx + 130, "y1": ty + 34})

    # Centimeter ruler below laptop
    ry = y1 + 32
    d.line((x0, ry, x1, ry), fill=(90, 90, 92), width=1)
    fs = _font(13, bold=False)
    for i in range(int(w_cm) + 1):
        x = x0 + i * PX_PER_CM
        tick = 12 if i % 5 == 0 else 6
        d.line((x, ry, x, ry + tick), fill=(90, 90, 92), width=1)
        if i % 5 == 0:
            d.text((x, ry + 14), str(i), font=fs, fill=(80, 80, 82), anchor="mt")
    d.line((x1, ry - 4, x1, ry + 12), fill=(60, 60, 62), width=2)
    fl = _font(16, bold=True)
    d.text((x1, ry + 34), f"{label} · {w_cm:.1f} × {h_cm:.1f} cm · skala asli", font=fl, fill=(70, 70, 74), anchor="rt")
    d.text((x0, ry + 34), "cm", font=fs, fill=(80, 80, 82), anchor="lt")

    meta = {
        "W": W,
        "H": H,
        "px_per_cm": PX_PER_CM,
        "origin": [x0, y0],
        "lid_poly": [[x0 + 6, y0 + 6], [x1 - 6, y0 + 6], [x1 - 6, hy0 - 4], [x0 + 6, hy0 - 4]],
        "exclusions": exclusions,
        "corner": [x0 + 24, y0 + 24],
        "brightness": 0.96,
    }
    return out, meta


def build_masks_from_meta(meta: dict) -> tuple[np.ndarray, np.ndarray]:
    """Return (free_u8, outside_f32) masks from view metadata."""
    W, H = int(meta["W"]), int(meta["H"])
    lid = np.zeros((H, W), np.uint8)
    poly = np.array(meta["lid_poly"], np.int32)
    cv2.fillPoly(lid, [poly], 1)

    free = cv2.erode(lid, np.ones((7, 7), np.uint8))
    outside = (1 - lid).astype(np.float32)

    for ex in meta.get("exclusions", []):
        if ex.get("type") == "circle":
            cx, cy, r = int(round(ex["cx"])), int(round(ex["cy"])), int(round(ex["r"]))
            cv2.circle(free, (cx, cy), r, 0, -1)
            cv2.circle(outside, (cx, cy), max(1, r - 4), 1.0, -1)
        elif ex.get("type") == "rect":
            x0, y0 = int(round(min(ex["x0"], ex["x1"]))), int(round(min(ex["y0"], ex["y1"])))
            x1, y1 = int(round(max(ex["x0"], ex["x1"]))), int(round(max(ex["y0"], ex["y1"])))
            cv2.rectangle(free, (x0, y0), (x1, y1), 0, -1)
            cv2.rectangle(outside, (x0, y0), (x1, y1), 1.0, -1)
    return free, outside


def _stamp(occ: np.ndarray, a: np.ndarray, cx: float, cy: float) -> None:
    H, W = occ.shape
    h, w = a.shape
    x0, y0 = int(round(cx - w / 2)), int(round(cy - h / 2))
    xa, ya, xb, yb = max(x0, 0), max(y0, 0), min(x0 + w, W), min(y0 + h, H)
    if xb > xa and yb > ya:
        occ[ya:yb, xa:xb] += a[ya - y0:yb - y0, xa - x0:xb - x0]


def _load_sticker_for_view(path: Path, cm: float, px_per_cm: float, rot: float) -> Image.Image:
    im = Image.open(path).convert("RGBA")
    target = max(12, int(round(cm * px_per_cm)))
    w, h = im.size
    k = target / max(w, h)
    im = im.resize((max(1, round(w * k)), max(1, round(h * k))), Image.LANCZOS)
    return im.rotate(-rot, expand=True, resample=Image.BICUBIC)


def _mask_of(im: Image.Image, gap_px: int = 9) -> np.ndarray:
    m = (np.array(im.split()[3]) > 40).astype(np.uint8)
    if gap_px > 1:
        m = cv2.dilate(m, np.ones((gap_px, gap_px), np.uint8))
    return m.astype(np.float32)


def _place_rapi(meta: dict, items: list[dict], sticker_map: dict[str, Path], tight: bool) -> list[dict]:
    free, _ = build_masks_from_meta(meta)
    px_per_cm = float(meta["px_per_cm"])
    gap = max(3, int(round(0.2 * px_per_cm)))
    occ = (1 - free).astype(np.float32)

    for it in items:
        if it.get("fixed"):
            im = _load_sticker_for_view(sticker_map[it["id"]], float(it["cm"]), px_per_cm, float(it.get("rot", 0)))
            _stamp(occ, _mask_of(im, gap), float(it["cx"]), float(it["cy"]))

    todo = sorted([it for it in items if not it.get("fixed")], key=lambda it: -float(it["cm"]))
    for it in todo:
        it["fail"] = True
        rot0 = float(it.get("rot", 0))
        for r in ([rot0, rot0 + 90] if tight else [rot0]):
            im = _load_sticker_for_view(sticker_map[it["id"]], float(it["cm"]), px_per_cm, r)
            a = _mask_of(im, gap)
            h, w = a.shape
            if h >= occ.shape[0] or w >= occ.shape[1]:
                continue
            ok = fftconvolve(np.minimum(occ, 1.0), a[::-1, ::-1], mode="valid") < 0.5
            if not ok.any():
                continue
            room = cv2.distanceTransform((occ < 0.5).astype(np.uint8), cv2.DIST_L2, 5)
            rc = room[h // 2:h // 2 + ok.shape[0], w // 2:w // 2 + ok.shape[1]]
            sc = np.where(ok, -rc if tight else rc, -1e9)
            y, x = np.unravel_index(int(np.argmax(sc)), sc.shape)
            it.update(rot=r % 360, cx=float(x + w / 2), cy=float(y + h / 2), fail=False)
            _stamp(occ, a, it["cx"], it["cy"])
            break
    return items


def arrange_rapi(meta: dict, items: list[dict], sticker_map: dict[str, Path]) -> list[dict]:
    r = _place_rapi(meta, copy.deepcopy(items), sticker_map, tight=False)
    if any(i.get("fail") for i in r):
        r2 = _place_rapi(meta, copy.deepcopy(items), sticker_map, tight=True)
        if sum(bool(i.get("fail")) for i in r2) < sum(bool(i.get("fail")) for i in r):
            r = r2
    return r


def arrange_tumpuk(meta: dict, items: list[dict], sticker_map: dict[str, Path]) -> list[dict]:
    """Sticker-bomb arrangement starting from a corner with controlled slight overlap."""
    _, outside = build_masks_from_meta(meta)
    H, W = outside.shape
    px_per_cm = float(meta["px_per_cm"])
    corner = meta.get("corner", [W * 0.15, H * 0.15])
    wmap = np.zeros((H, W), np.float32)

    def put(a: np.ndarray, cx: float, cy: float):
        m = np.zeros((H, W), np.float32)
        _stamp(m, a, cx, cy)
        area = float(a.sum())
        if area > 0:
            wmap[m > 0] = 1.0 / area

    items = copy.deepcopy(items)
    for it in items:
        if it.get("fixed"):
            im = _load_sticker_for_view(sticker_map[it["id"]], float(it["cm"]), px_per_cm, float(it.get("rot", 0)))
            a = (np.array(im.split()[3]) > 40).astype(np.float32)
            put(a, float(it["cx"]), float(it["cy"]))

    for it in items:
        if it.get("fixed"):
            continue
        im = _load_sticker_for_view(sticker_map[it["id"]], float(it["cm"]), px_per_cm, float(it.get("rot", 0)))
        a = (np.array(im.split()[3]) > 40).astype(np.float32)
        h, w = a.shape
        area = float(a.sum())
        if area <= 0 or h >= H or w >= W:
            it["fail"] = True
            continue
        af = a[::-1, ::-1]
        out_ov = fftconvolve(outside, af, mode="valid")
        ov = fftconvolve((wmap > 0).astype(np.float32), af, mode="valid") / area
        cov = fftconvolve(wmap, af, mode="valid")
        ys, xs = np.mgrid[0:out_ov.shape[0], 0:out_ov.shape[1]]
        dist = np.hypot(xs + w / 2.0 - corner[0], ys + h / 2.0 - corner[1])
        inside = out_ov < 25

        best = None
        for lo, hi, ch in ((0.03, 0.16, 0.15), (0.0, 0.22, 0.20), (0.0, 0.32, 0.28)):
            ok = inside & (ov >= lo) & (ov <= hi) & (cov <= ch)
            if ok.any():
                best = ok
                break
        if best is None:
            it["fail"] = True
            continue
        y, x = np.unravel_index(int(np.argmax(np.where(best, -dist, -1e9))), best.shape)
        it.update(cx=float(x + w / 2), cy=float(y + h / 2), fail=False)
        put(a, it["cx"], it["cy"])
    return items


def render_laptop_preview(
    bg_path: Path,
    meta: dict,
    items: list[dict],
    sticker_map: dict[str, Path],
    out_path: Path,
) -> dict:
    """Composite stickers onto the laptop background with realistic lighting and drop shadows."""
    base = Image.open(bg_path).convert("RGB")
    img = base.convert("RGBA")
    px_per_cm = float(meta["px_per_cm"])
    bright = float(meta.get("brightness", 0.94))

    for it in items:
        if it["id"] not in sticker_map:
            continue
        s = _load_sticker_for_view(sticker_map[it["id"]], float(it["cm"]), px_per_cm, float(it.get("rot", 0)))
        x = int(round(float(it["cx"]) - s.width / 2))
        y = int(round(float(it["cy"]) - s.height / 2))
        s = ImageEnhance.Brightness(s).enhance(bright)
        sh = Image.new("RGBA", s.size, (0, 0, 0, 0))
        sh.putalpha(s.split()[3].point(lambda v: int(v * 0.34)))
        sh = sh.filter(ImageFilter.GaussianBlur(3))
        img.paste(sh, (x + 3, y + 4), sh)
        img.paste(s, (x, y), s)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(out_path, quality=93)
    return {"ok": True, "file": str(out_path)}
