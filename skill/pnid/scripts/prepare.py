"""Step 1: prepare a P&ID page for reading.

Finds every candidate the drawing's geometry can give exactly, then writes numbered
crop sheets so Claude reads small, marked crops instead of scanning the whole page.

Usage: python prepare.py drawing.pdf --page 16 --out work/S1
Writes: work/S1/candidates.json, overview.png, sheet_instruments_*.png, sheet_labels_*.png
"""
import argparse
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pymupdf as fitz
from PIL import Image, ImageDraw, ImageFont

import geom
import raster

TAG_LETTERS = re.compile(r"^[A-Z]{1,6}$")
TAG_NUMBER = re.compile(r"^[0-9][0-9A-Z.\-/]{0,12}$")


def page_type(g, page):
    words_area = len(g["words"])
    if not g["segs"] and not g["glyphs"] and page.get_images():
        return "scan"
    if len(g["glyphs"]) > 2 * max(words_area, 1) and len(g["glyphs"]) > 50:
        return "vector_outlined"
    return "vector_text"


def title_block_x(lines, W, H):
    xs = [l["x0"] for l in lines if l["orient"] == "v" and (l["y1"] - l["y0"]) > 0.6 * H and l["x0"] > 0.72 * W]
    return min(xs) if xs else W


def inside(b, bub, k=0.5):
    x0, y0, x1, y1 = b["bbox"]
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return abs(cx - bub["cx"]) <= k * bub["d"] and abs(cy - bub["cy"]) <= k * bub["d"]


def instrument_candidates(bubbles, blobs, title_x):
    cands = []
    used = set()
    ds = sorted(b["d"] for b in bubbles)
    dref = ds[len(ds) // 2] if ds else 0
    for b in bubbles:
        if b["cx"] > title_x:
            continue
        mine = [i for i, t in enumerate(blobs) if inside(t, b)]
        if not mine and abs(b["d"] - dref) > 0.2 * dref:
            continue  # small or odd circle with no text: a roller, a pump casing, not an instrument
        used.update(mine)
        mine.sort(key=lambda i: blobs[i]["bbox"][1])
        r = b["d"] / 2
        cands.append({"kind": "symbol", "shape": b["shape"], "bbox": [b["cx"] - r, b["cy"] - r, b["cx"] + r, b["cy"] + r],
                      "center": [b["cx"], b["cy"]], "d": b["d"],
                      "text_lines": [blobs[i]["text"] for i in mine], "blob_ids": mine})
    # stacked text pairs outside symbols: letters above a loop number
    free = [i for i, t in enumerate(blobs) if i not in used and t["bbox"][0] < title_x]
    for i in free:
        a = blobs[i]["bbox"]
        ha, wa = a[3] - a[1], a[2] - a[0]
        if wa > 8 * ha:
            continue
        for j in free:
            if j == i or j in used or i in used:
                continue
            c = blobs[j]["bbox"]
            hc, wc = c[3] - c[1], c[2] - c[0]
            gap = c[1] - a[3]
            if 0 <= gap < 0.9 * ha and abs((a[0] + a[2]) / 2 - (c[0] + c[2]) / 2) < 0.35 * max(wa, wc) + 1 and abs(ha - hc) < 0.35 * ha and wc < 8 * hc:
                ta, tc = blobs[i]["text"], blobs[j]["text"]
                if ta is not None and not (TAG_LETTERS.match(ta) and TAG_NUMBER.match(tc or "")):
                    continue
                if ta is None and not (blobs[i]["n_glyphs"] <= 5 and blobs[j]["n_glyphs"] <= 10):
                    continue
                x0, y0, x1, y1 = min(a[0], c[0]), a[1], max(a[2], c[2]), c[3]
                cands.append({"kind": "text_pair", "shape": "unknown", "bbox": [x0, y0, x1, y1],
                              "center": [(x0 + x1) / 2, (y0 + y1) / 2], "d": max(x1 - x0, y1 - y0),
                              "text_lines": [ta, tc], "blob_ids": [i, j]})
                used.update((i, j))
                break
    return cands, used


def contact_sheet(page, items, out_prefix, zoom=3.5, cols=6, cell=230, pad_frac=0.35, per_sheet=36, raster_src=None):
    """Grid of numbered crops. items: list of (id, bbox). Returns list of file names."""
    files = []
    try:
        font = ImageFont.truetype("arial.ttf", 20)
    except OSError:
        font = ImageFont.load_default()
    for s in range(0, len(items), per_sheet):
        chunk = items[s:s + per_sheet]
        rows = math.ceil(len(chunk) / cols)
        sheet = Image.new("RGB", (cols * cell, rows * (cell + 26)), "white")
        dr = ImageDraw.Draw(sheet)
        for k, (iid, bb) in enumerate(chunk):
            x0, y0, x1, y1 = bb
            w, h = x1 - x0, y1 - y0
            pad = max(w, h) * pad_frac + 3
            clip = (x0 - pad, y0 - pad, x1 + pad, y1 + pad)
            im = raster.crop(page, clip, zoom, raster_src)
            im.thumbnail((cell - 8, cell - 8))
            cx, cy = (k % cols) * cell, (k // cols) * (cell + 26)
            sheet.paste(im, (cx + 4, cy + 26))
            dr.rectangle([cx + 1, cy + 1, cx + cell - 2, cy + cell + 24], outline=(200, 200, 200))
            dr.text((cx + 6, cy + 2), f"#{iid}", fill=(200, 0, 0), font=font)
        fn = f"{out_prefix}_{s // per_sheet + 1}.png"
        sheet.save(fn)
        files.append(os.path.basename(fn))
    return files


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--page", type=int, default=1, help="1-based page number")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    doc = fitz.open(a.pdf)
    page = doc[a.page - 1]
    g = geom.extract(page)
    ptype = page_type(g, page)
    W, H = g["size"]
    result = {"file": os.path.abspath(a.pdf), "page": a.page, "page_type": ptype, "size": [W, H]}

    syms, frs = [], []
    if ptype == "scan":
        rs = raster.load(page)
        cands, blobs, lanes_, lines = raster.candidates(rs)
        title_x = rs["title_x"]
        raster_src = rs
    else:
        raster_src = None
        lines, other = geom.merge_lines(g["segs"])
        blobs = geom.text_blobs(g["glyphs"], g["words"], g.get("hyphens", ()))
        bubs = geom.bubbles(g["circles"], lines, other)
        title_x = title_block_x(lines, W, H)
        lanes_ = geom.lanes(lines, blobs, W)
        cands, used = instrument_candidates(bubs, blobs, title_x)
        bub_centers = [(b["cx"], b["cy"]) for b in bubs]
        syms = geom.symbol_regions(g["segs"], lines, g["circles"], bub_centers, title_x, curves=g.get("curves", ()))
        frs = geom.frames(lines, W, title_x)

    # instruments: numbered I1..In
    for k, c in enumerate(cands, 1):
        c["id"] = f"I{k}"
    # symbol and frame marks (S, F): regions the pipe tracer connects; skip symbols that are instrument candidates
    def _in_any(bb, boxes, pad=2):
        cx, cy = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
        return any(b[0] - pad <= cx <= b[2] + pad and b[1] - pad <= cy <= b[3] + pad for b in boxes)
    cand_boxes = [c["bbox"] for c in cands]
    marks = []
    for s in syms:
        if not _in_any(s["bbox"], cand_boxes):
            marks.append({"id": f"S{len([m for m in marks if m['kind'] == 'symbol']) + 1}", "kind": "symbol", "bbox": s["bbox"]})
    for k, f in enumerate(frs, 1):
        marks.append({"id": f"F{k}", "kind": "frame", "bbox": f["bbox"]})
    # labels to read: every remaining text line in the drawing area
    used_blobs = {i for c in cands for i in c.get("blob_ids", [])}
    labels = []
    for i, b in enumerate(blobs):
        if i in used_blobs or b["bbox"][0] >= title_x or b["n_glyphs"] < 2:
            continue
        labels.append({"id": f"T{len(labels) + 1}", "bbox": list(b["bbox"]), "text": b["text"], "source": b["source"]})
    # lanes
    lane_out = []
    for k, l in enumerate(lanes_, 1):
        lb = l["label_blob"]
        lane_out.append({"id": f"L{k}", "y": l["y"], "x0": l["x0"], "x1": l["x1"],
                         "label_bbox": list(lb["bbox"]) if lb else None, "label_text": lb["text"] if lb else None})

    # lane names: one crop at the left end of each lane (read as label N<k>)
    for l in lane_out:
        if not l["label_text"]:
            labels.append({"id": "N" + l["id"][1:], "bbox": [l["x0"], l["y"] - 22, l["x0"] + 150, l["y"] + 2],
                           "text": None, "source": "lane_name", "lane": l["id"]})

    files = {}
    files["instruments"] = contact_sheet(page, [(c["id"], c["bbox"]) for c in cands], os.path.join(a.out, "sheet_instruments"), raster_src=raster_src)
    unread = [(t["id"], t["bbox"]) for t in labels if t["text"] is None]
    files["labels"] = contact_sheet(page, unread, os.path.join(a.out, "sheet_labels"), cols=5, cell=300, pad_frac=0.15, per_sheet=40, raster_src=raster_src) if unread else []
    # overview with instrument and label marks (set-of-marks)
    ov = raster.overview(page, cands, labels, lane_out, title_x, raster_src, marks=marks)
    ov.save(os.path.join(a.out, "overview.png"))
    files["overview"] = "overview.png"
    files["tiles"] = raster.tiles(page, cands, labels, lane_out, title_x, os.path.join(a.out, "tile"), raster_src, marks=marks)

    result.update({"title_block_x": title_x, "instruments": cands, "labels": labels, "lanes": lane_out, "marks": marks,
                   "lines": lines if ptype != "scan" else lines, "other": [list(s[:4]) for s in other] if ptype != "scan" else [], "files": files})
    json.dump(result, open(os.path.join(a.out, "candidates.json"), "w", encoding="utf-8"), indent=0, default=float)
    print(json.dumps({"page_type": ptype, "instrument_candidates": len(cands), "labels": len(labels), "symbol_marks": len([m for m in marks if m["kind"] == "symbol"]), "frame_marks": len([m for m in marks if m["kind"] == "frame"]),
                      "labels_to_read": len(unread), "lanes": len(lane_out), "files": files}))


if __name__ == "__main__":
    main()
