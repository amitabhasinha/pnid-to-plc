"""Render any region of a prepared sheet at high zoom, for a second look.

Usage: python crop.py work/S1 --bbox x0,y0,x1,y1 [--zoom 4] [--out crop.png]
Coordinates are page points as in candidates.json.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pymupdf as fitz

import raster


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--bbox", required=True)
    ap.add_argument("--zoom", type=float, default=4.0)
    ap.add_argument("--out")
    a = ap.parse_args()
    cand = json.load(open(os.path.join(a.workdir, "candidates.json"), encoding="utf-8"))
    page = fitz.open(cand["file"])[cand["page"] - 1]
    rs = raster.load(page) if cand["page_type"] == "scan" else None
    bb = [float(v) for v in a.bbox.split(",")]
    im = raster.crop(page, bb, a.zoom, rs)
    out = a.out or os.path.join(a.workdir, "crop_{}_{}.png".format(int(bb[0]), int(bb[1])))
    im.save(out)
    print(out, im.size)


if __name__ == "__main__":
    main()
