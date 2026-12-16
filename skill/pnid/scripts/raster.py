"""Rendering, crops and marked views, plus candidate finding on scanned pages.

All coordinates are displayed page points (after rotation), as in geom.py.
"""
import math
from collections import defaultdict

import cv2
import pymupdf as fitz
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

import geom


def _font(size):
    try:
        return ImageFont.truetype("arial.ttf", size)
    except OSError:
        return ImageFont.load_default()


# ---------------------------------------------------------------- rendering

def render(page, zoom, clip=None):
    """Render displayed-coordinate clip of a page at zoom (pixels per point)."""
    if clip is not None:
        r = fitz.Rect(clip) & page.rect  # get_pixmap clips in displayed coordinates
        if r.is_empty:
            r = fitz.Rect(0, 0, 2, 2)
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=r)
    else:
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def crop(page, clip, zoom, raster_src=None):
    if raster_src is None:
        return render(page, zoom, clip)
    arr, z = raster_src["img"], raster_src["z"]
    x0, y0, x1, y1 = [max(0, int(round(v * z))) for v in clip]
    sub = arr[y0:min(y1, arr.shape[0]), x0:min(x1, arr.shape[1])]
    im = Image.fromarray(sub).convert("L")
    im = ImageOps.autocontrast(im, cutoff=1)
    f = zoom / z
    if f > 1:
        im = im.resize((max(1, int(im.width * f)), max(1, int(im.height * f))), Image.LANCZOS)
    return im.convert("RGB")


def base_image(page, zoom, raster_src=None):
    if raster_src is None:
        return render(page, zoom)
    arr, z = raster_src["img"], raster_src["z"]
    im = Image.fromarray(arr).convert("RGB")
    return im.resize((int(im.width * zoom / z), int(im.height * zoom / z)), Image.LANCZOS)


def _marks(dr, cands, labels, lanes, zoom, fsize, marks=()):
    f = _font(fsize)
    fl = _font(max(10, int(fsize * 0.8)))
    for l in lanes:
        dr.line([l["x0"] * zoom, l["y"] * zoom, l["x1"] * zoom, l["y"] * zoom], fill=(0, 170, 0), width=2)
        dr.text((l["x0"] * zoom + 4, l["y"] * zoom + 2), l["id"], fill=(0, 140, 0), font=fl)
    for t in labels:
        x0, y0, x1, y1 = [v * zoom for v in t["bbox"]]
        dr.rectangle([x0 - 1, y0 - 1, x1 + 1, y1 + 1], outline=(0, 90, 255), width=1)
        dr.text((x0, y1 + 1), t["id"], fill=(0, 70, 220), font=fl)
    for m in marks:
        x0, y0, x1, y1 = [v * zoom for v in m["bbox"]]
        col = (150, 0, 200) if m["kind"] == "symbol" else (230, 120, 0)
        dr.rectangle([x0 - 1, y0 - 1, x1 + 1, y1 + 1], outline=col, width=1)
        dr.text((x0, y0 - fsize - 1), m["id"], fill=col, font=fl)
    for c in cands:
        x0, y0, x1, y1 = [v * zoom for v in c["bbox"]]
        dr.rectangle([x0 - 2, y0 - 2, x1 + 2, y1 + 2], outline=(220, 0, 0), width=2)
        dr.text((x1 + 3, y0 - 2), c["id"], fill=(220, 0, 0), font=f)


def overview(page, cands, labels, lanes, title_x, raster_src=None, width_px=2400, marks=()):
    W = page.rect.width
    zoom = width_px / W
    im = base_image(page, zoom, raster_src)
    dr = ImageDraw.Draw(im)
    _marks(dr, cands, [], lanes, zoom, 16, [m for m in marks if m['kind'] == 'frame'])
    if title_x < W:
        dr.line([title_x * zoom, 0, title_x * zoom, im.height], fill=(150, 150, 150), width=1)
    return im


def tiles(page, cands, labels, lanes, title_x, out_prefix, raster_src=None, zoom=2.2, nx=3, ny=2, overlap=0.08, marks=()):
    """Marked tiles of the drawing area, so the reader can follow lines and name items by mark."""
    W, H = page.rect.width, page.rect.height
    x_end = min(title_x, W)
    files = []
    tw, th = x_end / nx, H / ny
    base = base_image(page, zoom, raster_src)
    dr = ImageDraw.Draw(base)
    _marks(dr, cands, labels, lanes, zoom, 18, marks)
    for j in range(ny):
        for i in range(nx):
            x0 = max(0, (i - overlap) * tw)
            y0 = max(0, (j - overlap) * th)
            x1 = min(x_end, (i + 1 + overlap) * tw)
            y1 = min(H, (j + 1 + overlap) * th)
            fn = f"{out_prefix}_r{j + 1}c{i + 1}.png"
            base.crop([int(x0 * zoom), int(y0 * zoom), int(x1 * zoom), int(y1 * zoom)]).save(fn)
            files.append({"file": fn.replace("\\", "/").split("/")[-1], "bbox": [x0, y0, x1, y1]})
    return files


# ---------------------------------------------------------------- scans

def load(page):
    """Scanned page as a grey numpy array at the image's native resolution, displayed orientation."""
    imgs = page.get_images(full=True)
    pix = fitz.Pixmap(page.parent, imgs[0][0])
    W, H = page.rect.width, page.rect.height
    z = max(max(pix.width, pix.height) / max(W, H), 1.0)
    pm = page.get_pixmap(matrix=fitz.Matrix(z, z), colorspace=fitz.csGRAY)
    arr = np.frombuffer(pm.samples, dtype=np.uint8).reshape(pm.height, pm.width).copy()
    return {"img": arr, "z": z, "size": (W, H)}


def candidates(rs):
    """Bubbles, text lines and lanes found on a scan. Returns (cands, blobs, lanes, lines)."""
    arr, z = rs["img"], rs["z"]
    W, H = rs["size"]
    ink = (arr < 150).astype(np.uint8)
    h, w = ink.shape
    # long straight lines
    hk = cv2.getStructuringElement(cv2.MORPH_RECT, (max(15, int(25 * z)), 1))
    vk = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(15, int(25 * z))))
    hl = cv2.morphologyEx(ink, cv2.MORPH_OPEN, hk)
    vl = cv2.morphologyEx(ink, cv2.MORPH_OPEN, vk)
    # title block: right-most long vertical line
    cols = vl.sum(axis=0)
    xs = [x for x in range(int(0.72 * w), w) if cols[x] > 0.55 * h]
    title_x = (min(xs) / z) if xs else W
    # lanes: long, nearly horizontal dashed lines (skew tolerant)
    bridged = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (int(10 * z), 1)))
    segs_ = cv2.HoughLinesP(bridged * 255, 1, np.pi / 720, threshold=int(0.3 * title_x * z),
                            minLineLength=int(0.45 * title_x * z), maxLineGap=int(12 * z))
    found = []
    if segs_ is not None:
        for x0, y0, x1, y1 in segs_[:, 0]:
            if abs(y1 - y0) <= 0.01 * abs(x1 - x0):
                found.append(((y0 + y1) / 2 / z, min(x0, x1) / z, max(x0, x1) / z))
    found.sort()
    lanes = []
    for y_, a_, b_ in found:
        if lanes and abs(lanes[-1]["y"] - y_) < 4:
            lanes[-1]["x0"] = min(lanes[-1]["x0"], a_)
            lanes[-1]["x1"] = max(lanes[-1]["x1"], b_)
        else:
            lanes.append({"y": y_, "x0": a_, "x1": b_, "label_blob": None})
    # keep dashed ones only: a solid border line has (almost) no gaps along its length
    keep = []
    for l in lanes:
        yy = int(round(l["y"] * z))
        band = ink[max(0, yy - 2):yy + 3, int(l["x0"] * z):int(l["x1"] * z)].max(axis=0)
        if 0.05 < 1 - band.mean() < 0.6:
            keep.append(l)
    lanes = keep
    # text: connected components with line pixels removed
    txt = ink & ~(hl | vl)
    n, lab, stats, cent = cv2.connectedComponentsWithStats(txt, 8)
    boxes = []
    for k in range(1, n):
        x, y_, bw, bh, area = stats[k]
        if 3 * z <= bh <= 14 * z and bw <= 14 * z and area >= 4:
            boxes.append((x / z, y_ / z, (x + bw) / z, (y_ + bh) / z))
    blobs = geom.text_blobs(boxes, [])
    # circles
    ink_d = cv2.dilate(ink, np.ones((3, 3), np.uint8))
    blur = cv2.GaussianBlur(arr, (3, 3), 0)
    circ = cv2.HoughCircles(blur, cv2.HOUGH_GRADIENT, dp=1, minDist=int(8 * z), param1=100, param2=14,
                            minRadius=int(4 * z), maxRadius=int(14 * z))
    bubbles = []
    if circ is not None:
        for cx, cy, r in circ[0]:
            # keep circles whose rim is mostly ink
            ang = np.linspace(0, 2 * math.pi, 48, endpoint=False)
            px = np.clip((cx + r * np.cos(ang)).astype(int), 0, w - 1)
            py = np.clip((cy + r * np.sin(ang)).astype(int), 0, h - 1)
            rim = ink_d[py, px]
            inner = ink[np.clip((cy + 0.45 * r * np.sin(ang)).astype(int), 0, h - 1), np.clip((cx + 0.45 * r * np.cos(ang)).astype(int), 0, w - 1)]
            if rim.mean() > 0.75 and inner.mean() < 0.5 and cx / z < title_x:
                bubbles.append({"cx": cx / z, "cy": cy / z, "d": 2 * r / z, "shape": "circle"})
    cands = []
    used = set()
    for b in bubbles:
        mine = [i for i, t in enumerate(blobs) if abs((t["bbox"][0] + t["bbox"][2]) / 2 - b["cx"]) < 0.45 * b["d"]
                and abs((t["bbox"][1] + t["bbox"][3]) / 2 - b["cy"]) < 0.45 * b["d"]]
        used.update(mine)
        r = b["d"] / 2
        cands.append({"kind": "symbol", "shape": "circle", "bbox": [b["cx"] - r, b["cy"] - r, b["cx"] + r, b["cy"] + r],
                      "center": [b["cx"], b["cy"]], "d": b["d"], "text_lines": [None] * len(mine), "blob_ids": mine})
    rs["title_x"] = title_x
    return cands, blobs, lanes, []
