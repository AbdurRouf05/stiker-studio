"""300 DPI sticker print sheet builder with FFT bin-packing, CutContour PDF, and SVG cut lines."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw
from scipy.signal import fftconvolve

from .enhance import add_diecut_outline

SHEET_PRESETS_MM: dict[str, tuple[int, int]] = {
    "A3+": (329, 483),
    "A3": (297, 420),
    "A4": (210, 297),
}


def pack_masks(
    items: list[tuple[int, np.ndarray]],
    sheet_px: tuple[int, int],
    margin_px: float,
    gap_px: float,
    scale: float = 0.12,
    rot_penalty_mm: float = 25.0,
    dpi: int = 300,
) -> tuple[list[tuple[int, int, int, int]], list[int]]:
    """Pack binary sticker masks tightly into a sheet using FFT convolution."""
    px_per_mm = dpi / 25.4
    H, W = int(sheet_px[1] * scale), int(sheet_px[0] * scale)
    occ = np.ones((H, W), np.float32)
    m = int(margin_px * scale)
    occ[m:H - m, m:W - m] = 0
    g = max(1, int(gap_px * scale))

    placed: list[tuple[int, int, int, int]] = []
    failed: list[int] = []

    for idx, mask in items:
        best = None
        for rot in (0, 1):
            mk = np.rot90(mask, rot) if rot else mask
            sw_s = max(1, int(mk.shape[1] * scale))
            sh_s = max(1, int(mk.shape[0] * scale))
            small = cv2.resize(mk, (sw_s, sh_s), interpolation=cv2.INTER_AREA)
            small = np.pad((small > 0).astype(np.uint8), g)
            small = cv2.dilate(small, np.ones((2 * g + 1, 2 * g + 1), np.uint8)).astype(np.float32)
            sh, sw = small.shape
            if sh > H or sw > W:
                continue
            ov = fftconvolve(occ, small[::-1, ::-1], mode="valid")
            ys, xs = np.where(ov < 0.5)
            if len(ys) == 0:
                continue
            i = int(np.argmin(ys * W + xs))
            pen = int(rot_penalty_mm * px_per_mm * scale) if rot else 0
            cand = (int(ys[i]) + pen, int(xs[i]), rot, small, int(ys[i]))
            if best is None or cand[0] * W + cand[1] < best[0] * W + best[1]:
                best = cand
        if best is None:
            failed.append(idx)
            continue
        _, x, rot, small, y = best
        occ[y:y + small.shape[0], x:x + small.shape[1]] += small
        px = int(round(x / scale)) - int(g / scale)
        py = int(round(y / scale)) - int(g / scale)
        placed.append((idx, px, py, rot))

    return placed, failed


def build_sheet(
    sticker_items: list[dict],
    out_dir: Path,
    sheet_mm: tuple[float, float] = (329, 483),
    margin_mm: float = 15.0,
    gap_mm: float = 3.0,
    outline_mm: float = 2.2,
    dpi: int = 300,
) -> dict:
    """Build print-ready sticker sheet.

    sticker_items: [{"id", "label", "path", "cm", "qty"}]
    Exports:
      - stiker_sheet_300dpi.png
      - stiker_sheet_300dpi.jpg
      - stiker_sheet_cutcontour.pdf (with spot color 'CutContour' for print shops)
      - garis_potong.svg
      - preview_lembar.jpg
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    px_per_mm = dpi / 25.4
    sheet_px = (int(round(sheet_mm[0] * px_per_mm)), int(round(sheet_mm[1] * px_per_mm)))

    expanded: list[dict] = []
    for item in sticker_items:
        qty = max(1, int(item.get("qty", 1)))
        cm = float(item.get("cm", 6.0))
        rgba = np.array(Image.open(item["path"]).convert("RGBA"))
        st_img, st_mask, src_dpi = add_diecut_outline(rgba, cm, dpi=dpi, outline_mm=outline_mm)
        for q in range(qty):
            expanded.append({
                "id": item["id"],
                "label": item["label"],
                "cm": cm,
                "img": st_img,
                "mask": st_mask,
                "dpi": int(round(src_dpi)),
                "area": float((st_mask > 0).sum()),
            })

    if not expanded:
        raise ValueError("Pilih minimal 1 stiker untuk membuat lembar cetak.")

    # Sort largest first for optimal bin-packing
    order = sorted(range(len(expanded)), key=lambda i: (-expanded[i]["cm"], -expanded[i]["area"]))
    placed, failed = pack_masks(
        [(i, expanded[i]["mask"]) for i in order],
        sheet_px,
        margin_mm * px_per_mm,
        gap_mm * px_per_mm,
        scale=0.12,
        dpi=dpi,
    )

    sheet = Image.new("RGB", sheet_px, "white")
    cut_paths: list[np.ndarray] = []

    for i, x, y, rot in placed:
        st = expanded[i]
        im = Image.fromarray(np.rot90(st["img"], rot).copy(), "RGBA")
        mk = np.ascontiguousarray(np.rot90(st["mask"], rot))
        sheet.paste(im, (x, y), im)
        cs, _ = cv2.findContours(mk, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        for c in cs:
            approx = cv2.approxPolyDP(c, 1.0, True)[:, 0, :] + [x, y]
            if len(approx) >= 3:
                cut_paths.append(approx)

    png_path = out_dir / "stiker_sheet_300dpi.png"
    jpg_path = out_dir / "stiker_sheet_300dpi.jpg"
    pdf_path = out_dir / "stiker_sheet_cutcontour.pdf"
    svg_path = out_dir / "garis_potong.svg"
    pv_path = out_dir / "preview_lembar.jpg"

    sheet.save(png_path, dpi=(dpi, dpi))
    sheet.save(jpg_path, quality=95, dpi=(dpi, dpi))

    # CutContour PDF (ReportLab)
    from reportlab.lib.colors import CMYKColorSep
    from reportlab.lib.units import mm as rl_mm
    from reportlab.pdfgen import canvas as rl_canvas

    W_pt, H_pt = sheet_mm[0] * rl_mm, sheet_mm[1] * rl_mm
    c = rl_canvas.Canvas(str(pdf_path), pagesize=(W_pt, H_pt))
    c.drawImage(str(png_path), 0, 0, W_pt, H_pt)
    c.setStrokeColor(CMYKColorSep(0, 1, 0, 0, spotName="CutContour", density=1))
    c.setLineWidth(0.25)
    k = 72.0 / dpi
    for pth in cut_paths:
        p = c.beginPath()
        p.moveTo(float(pth[0][0]) * k, H_pt - float(pth[0][1]) * k)
        for px, py in pth[1:]:
            p.lineTo(float(px) * k, H_pt - float(py) * k)
        p.close()
        c.drawPath(p, stroke=1, fill=0)
    c.showPage()
    c.save()

    # SVG cut lines
    with open(svg_path, "w", encoding="utf-8") as f:
        f.write(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{sheet_mm[0]}mm" '
            f'height="{sheet_mm[1]}mm" viewBox="0 0 {sheet_px[0]} {sheet_px[1]}">\n'
        )
        for pth in cut_paths:
            pts = " L".join(f"{int(a)},{int(b)}" for a, b in pth)
            f.write(f'<path d="M{pts} Z" fill="none" stroke="#ff00ff" stroke-width="3"/>\n')
        f.write("</svg>\n")

    # Visual preview with magenta cut lines
    pv = sheet.copy()
    draw = ImageDraw.Draw(pv)
    for pth in cut_paths:
        pts = [(int(p[0]), int(p[1])) for p in pth]
        draw.line(pts + [pts[0]], fill=(255, 0, 255), width=4)
    bg = Image.new("RGB", (pv.width + 160, pv.height + 160), (50, 52, 58))
    bg.paste(pv, (80, 80))
    bg.thumbnail((1400, 2000), Image.LANCZOS)
    bg.save(pv_path, quality=90)

    lowres_seen = {}
    for s in expanded:
        if s["dpi"] < 240 and s["label"] not in lowres_seen:
            lowres_seen[s["label"]] = s["dpi"]

    return {
        "placed": len(placed),
        "total": len(expanded),
        "failed": [expanded[i]["label"] for i in failed],
        "lowres": [[k, v] for k, v in lowres_seen.items()],
        "files": {
            "preview": pv_path.name,
            "png": png_path.name,
            "jpg": jpg_path.name,
            "pdf": pdf_path.name,
            "svg": svg_path.name,
        },
    }
