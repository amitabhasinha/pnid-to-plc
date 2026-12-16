"""Exact geometry from vector P&ID pages.

Everything is returned in displayed page coordinates (points, after page rotation,
origin top-left), so it lines up with any render of the page.
"""
import math
from collections import defaultdict

import pymupdf as fitz


def _pt(p, m):
    q = fitz.Point(p) * m
    return (q.x, q.y)


def _rect(r, m):
    r = fitz.Rect(r) * m
    return (min(r.x0, r.x1), min(r.y0, r.y1), max(r.x0, r.x1), max(r.y0, r.y1))


class UnionFind:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, a):
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.p[b] = a


def grid_pairs(boxes, pad):
    """Candidate pairs of boxes that may touch after padding (spatial hash)."""
    cell = max(pad * 4, 20.0)
    grid = defaultdict(list)
    for i, (x0, y0, x1, y1) in enumerate(boxes):
        for gx in range(int((x0 - pad) // cell), int((x1 + pad) // cell) + 1):
            for gy in range(int((y0 - pad) // cell), int((y1 + pad) // cell) + 1):
                grid[(gx, gy)].append(i)
    seen = set()
    for idx in grid.values():
        for a in range(len(idx)):
            for b in range(a + 1, len(idx)):
                i, j = idx[a], idx[b]
                if (i, j) not in seen:
                    seen.add((i, j))
                    yield i, j


def boxes_close(a, b, padx, pady):
    return not (a[2] + padx < b[0] or b[2] + padx < a[0] or a[3] + pady < b[1] or b[3] + pady < a[1])


def _is_glyph(r, items, stroke_w, filled):
    w, h = r[2] - r[0], r[3] - r[1]
    if not (2.0 <= h <= 20.0 and w <= 1.05 * h + 0.5):
        return False
    if any(it[0] not in ("l", "c") for it in items):
        return False
    if filled:
        return len(items) >= 4 and w >= 0.8
    if stroke_w > 1.0:
        return False
    if len(items) == 1:
        a, b = items[0][1], items[0][-1]
        return abs(a.x - b.x) > 0.4 and abs(a.y - b.y) > 0.4  # single diagonal stroke (e.g. "/")
    return True


def extract(page):
    """Return a dict of primitives for one page."""
    m = page.rotation_matrix
    W, H = page.rect.width, page.rect.height
    segs, glyphs, circles, rects, hyphens, curves = [], [], [], [], [], []
    for d in page.get_drawings():
        r = _rect(d["rect"], m)
        w, h = r[2] - r[0], r[3] - r[1]
        filled = d.get("fill") is not None
        stroke_w = d.get("width") or 0.0
        items = d["items"]
        ncurve = sum(1 for it in items if it[0] == "c")
        if ncurve >= 4 and abs(w - h) < 0.12 * max(w, h, 1e-6) and w > 4:
            circles.append({"cx": (r[0] + r[2]) / 2, "cy": (r[1] + r[3]) / 2, "d": (w + h) / 2,
                            "width": stroke_w, "filled": filled})
            continue
        if _is_glyph(r, items, stroke_w, filled):
            glyphs.append(r)
            continue
        if not filled and len(items) == 1 and items[0][0] == "l" and stroke_w <= 1.0 and 1.2 <= w <= 7.0 and h < 0.4:
            hyphens.append(r)
        if filled and stroke_w == 0 and max(w, h) < 1.0:
            continue  # sliver polygons (heavy lines drawn as fills)
        for it in items:
            if it[0] == "l":
                a, b = _pt(it[1], m), _pt(it[2], m)
                segs.append((a[0], a[1], b[0], b[1], stroke_w))
            elif it[0] == "re":
                x0, y0, x1, y1 = _rect(it[1], m)
                rects.append((x0, y0, x1, y1, stroke_w))
                for s in ((x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0)):
                    segs.append((*s, stroke_w))
            elif it[0] == "qu":
                q = it[1]
                pts = [_pt(q.ul, m), _pt(q.ur, m), _pt(q.lr, m), _pt(q.ll, m)]
                for k in range(4):
                    segs.append((*pts[k], *pts[(k + 1) % 4], stroke_w))
            elif it[0] == "c":
                a, b = _pt(it[1], m), _pt(it[4], m)
                segs.append((a[0], a[1], b[0], b[1], stroke_w))
                pts = [_pt(it[k], m) for k in range(1, 5)]
                curves.append((min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)))
    words = []
    for x0, y0, x1, y1, t, *_ in page.get_text("words"):
        words.append({"bbox": _rect((x0, y0, x1, y1), m), "text": t})
    return {"size": (W, H), "segs": segs, "glyphs": glyphs, "circles": circles, "rects": rects, "words": words, "hyphens": hyphens, "curves": curves}


def text_blobs(glyphs, words, hyphens=()):
    """Group glyphs into single text lines. Text-layer words are grouped the same way."""
    blobs = []
    if glyphs:
        hs = sorted(g[3] - g[1] for g in glyphs)
        gh = hs[len(hs) // 2] or 6.0
        uf = UnionFind(len(glyphs))
        for i, j in grid_pairs(glyphs, gh):
            a, b = glyphs[i], glyphs[j]
            ov = min(a[3], b[3]) - max(a[1], b[1])
            if ov > 0.5 * min(a[3] - a[1], b[3] - b[1]) and boxes_close(a, b, 1.25 * max(a[3] - a[1], b[3] - b[1], 0.6 * gh), 0):
                uf.union(i, j)
        groups = defaultdict(list)
        for i in range(len(glyphs)):
            groups[uf.find(i)].append(glyphs[i])
        gb = [(min(b[0] for b in g), min(b[1] for b in g), max(b[2] for b in g), max(b[3] for b in g), len(g)) for g in groups.values()]
        # join two pieces of one tag across a hyphen stroke drawn between them
        uf2 = UnionFind(len(gb))
        for hx0, hy0, hx1, hy1 in hyphens:
            hy = (hy0 + hy1) / 2
            left = [k for k, b in enumerate(gb) if b[1] < hy < b[3] and 0 <= hx0 - b[2] < 4]
            right = [k for k, b in enumerate(gb) if b[1] < hy < b[3] and 0 <= b[0] - hx1 < 4]
            for k1 in left:
                for k2 in right:
                    uf2.union(k1, k2)
        joined = defaultdict(list)
        for k in range(len(gb)):
            joined[uf2.find(k)].append(gb[k])
        for g in joined.values():
            blobs.append({"bbox": (min(b[0] for b in g), min(b[1] for b in g), max(b[2] for b in g), max(b[3] for b in g)),
                          "n_glyphs": sum(b[4] for b in g) + len(g) - 1, "text": None, "source": "outline"})
    if words:
        wb = [w["bbox"] for w in words]
        hs = sorted(b[3] - b[1] for b in wb)
        wh = hs[len(hs) // 2] or 6.0
        uf = UnionFind(len(words))
        for i, j in grid_pairs(wb, wh):
            a, b = wb[i], wb[j]
            ov = min(a[3], b[3]) - max(a[1], b[1])
            if ov > 0.5 * min(a[3] - a[1], b[3] - b[1]) and boxes_close(a, b, 0.6 * wh, 0):
                uf.union(i, j)
        groups = defaultdict(list)
        for i in range(len(words)):
            groups[uf.find(i)].append(words[i])
        for g in groups.values():
            g.sort(key=lambda w: w["bbox"][0])
            bb = [w["bbox"] for w in g]
            blobs.append({"bbox": (min(b[0] for b in bb), min(b[1] for b in bb), max(b[2] for b in bb), max(b[3] for b in bb)),
                          "n_glyphs": sum(len(w["text"]) for w in g), "text": " ".join(w["text"] for w in g), "source": "text"})
    return blobs


def merge_lines(segs, tol=0.8, max_gap=20.0):
    """Merge collinear horizontal and vertical pieces into runs.

    Returns (lines, other). Each line: dict(x0,y0,x1,y1, orient 'h'|'v', dashed, pieces, width).
    A run is dashed when it has at least two real gaps. Non-axis segments go to `other`.
    """
    hb, vb, other = defaultdict(list), defaultdict(list), []
    for x0, y0, x1, y1, w in segs:
        if math.hypot(x1 - x0, y1 - y0) < 0.3:
            continue
        if abs(y1 - y0) < tol:
            hb[round((y0 + y1) / 2 / tol)].append((min(x0, x1), max(x0, x1), (y0 + y1) / 2, w))
        elif abs(x1 - x0) < tol:
            vb[round((x0 + x1) / 2 / tol)].append((min(y0, y1), max(y0, y1), (x0 + x1) / 2, w))
        else:
            other.append((x0, y0, x1, y1, w))
    lines = []
    for orient, bucket in (("h", hb), ("v", vb)):
        # merge neighbouring buckets (values straddling a bucket edge)
        keys = sorted(bucket)
        merged = []
        for k in keys:
            if merged and k - merged[-1][0] <= 1:
                merged[-1][1].extend(bucket[k])
                merged[-1][0] = k
            else:
                merged.append([k, list(bucket[k])])
        def emit(pieces, dashed):
            c = sum(r[2] for r in pieces) / len(pieces)
            a, b = pieces[0][0], max(r[1] for r in pieces)
            w = max(r[3] for r in pieces)
            if orient == "h":
                lines.append({"x0": a, "y0": c, "x1": b, "y1": c, "orient": "h", "dashed": dashed, "pieces": len(pieces), "width": w})
            else:
                lines.append({"x0": c, "y0": a, "x1": c, "y1": b, "orient": "v", "dashed": dashed, "pieces": len(pieces), "width": w})

        def flush(run):
            # split into contiguous blocks, then decide if the blocks form a regular dash pattern
            blocks, cur, end = [], [run[0]], run[0][1]
            for it in run[1:]:
                if it[0] <= end + 0.5:
                    cur.append(it)
                    end = max(end, it[1])
                else:
                    blocks.append((cur, end))
                    cur, end = [it], it[1]
            blocks.append((cur, end))
            gaps = [blocks[i + 1][0][0][0] - blocks[i][1] for i in range(len(blocks) - 1)]
            span = max(r[1] for r in run) - run[0][0]
            regular = len(gaps) >= 3 and (max(gaps) - min(gaps)) <= 0.6 * (sum(gaps) / len(gaps)) + 1.0
            if regular and sum(gaps) >= 0.06 * span:
                emit(run, True)
            else:
                for blk, _ in blocks:
                    emit(blk, False)

        for _, items in merged:
            items.sort()
            run, ends = [items[0]], items[0][1]
            for it in items[1:]:
                if it[0] - ends <= max_gap:
                    run.append(it)
                    ends = max(ends, it[1])
                else:
                    flush(run)
                    run, ends = [it], it[1]
            flush(run)
    return lines, other


def diamonds(other, dmin=8.0, dmax=30.0):
    """PLC/logic diamonds: four 45-degree segments closing a rhombus."""
    diag = [s for s in other if abs(abs(s[2] - s[0]) - abs(s[3] - s[1])) < 0.6 and dmin <= abs(s[2] - s[0]) <= dmax]
    boxes = [(min(s[0], s[2]), min(s[1], s[3]), max(s[0], s[2]), max(s[1], s[3])) for s in diag]
    uf = UnionFind(len(diag))
    for i, j in grid_pairs(boxes, 1.0):
        if boxes_close(boxes[i], boxes[j], 1.0, 1.0):
            uf.union(i, j)
    groups = defaultdict(list)
    for i in range(len(diag)):
        groups[uf.find(i)].append(boxes[i])
    out = []
    for g in groups.values():
        if len(g) >= 4:
            x0, y0 = min(b[0] for b in g), min(b[1] for b in g)
            x1, y1 = max(b[2] for b in g), max(b[3] for b in g)
            if abs((x1 - x0) - (y1 - y0)) < 2:
                out.append({"cx": (x0 + x1) / 2, "cy": (y0 + y1) / 2, "d": x1 - x0})
    return out


def _has_square(cx, cy, s, lines, tol=2.0):
    """True if horizontal lines at cy +- s/2 and vertical lines at cx +- s/2 frame the point."""
    need = 0
    for ln in lines:
        if ln["orient"] == "h" and min(abs(ln["y0"] - (cy - s / 2)), abs(ln["y0"] - (cy + s / 2))) < tol \
                and ln["x0"] <= cx - s / 2 + tol and ln["x1"] >= cx + s / 2 - tol:
            need += 1
        if ln["orient"] == "v" and min(abs(ln["x0"] - (cx - s / 2)), abs(ln["x0"] - (cx + s / 2))) < tol \
                and ln["y0"] <= cy - s / 2 + tol and ln["y1"] >= cy + s / 2 - tol:
            need += 1
    return need >= 3


def bubbles(circles, lines, other, dmin=16.0, dmax=60.0):
    """Instrument symbols. shape: circle, circle_in_square (shared display / HMI),
    diamond_in_square (PLC or logic function), diamond."""
    out = []
    for c in circles:
        if dmin <= c["d"] <= dmax:
            shape = "circle_in_square" if _has_square(c["cx"], c["cy"], c["d"], lines) else "circle"
            out.append({"cx": c["cx"], "cy": c["cy"], "d": c["d"], "shape": shape})
    for dm in diamonds(other):
        if any(abs(dm["cx"] - b["cx"]) < 3 and abs(dm["cy"] - b["cy"]) < 3 for b in out):
            continue
        shape = "diamond_in_square" if _has_square(dm["cx"], dm["cy"], dm["d"], lines) else "diamond"
        out.append({"cx": dm["cx"], "cy": dm["cy"], "d": dm["d"], "shape": shape})
    return out


def lanes(lines, blobs, width, min_frac=0.55):
    """Long horizontal dashed lines across the drawing, with the nearest label above an end."""
    out = []
    for ln in lines:
        if ln["orient"] == "h" and ln["dashed"] and (ln["x1"] - ln["x0"]) > min_frac * width:
            best, label = None, None
            for b in blobs:
                bx0, by0, bx1, by1 = b["bbox"]
                gap = ln["y0"] - by1
                inside = bx0 >= ln["x0"] - 5 and bx1 <= ln["x1"] + 5
                if inside and -1 <= gap < 22 and (abs(bx0 - ln["x0"]) < 0.08 * width or abs(bx1 - ln["x1"]) < 0.08 * width):
                    dist = gap + 0.1 * min(abs(bx0 - ln["x0"]), abs(bx1 - ln["x1"]))
                    if best is None or dist < best:
                        best, label = dist, b
            out.append({"y": ln["y0"], "x0": ln["x0"], "x1": ln["x1"], "label_blob": label})
    out.sort(key=lambda l: l["y"])
    return out


def _seg_len(s):
    return math.hypot(s[2] - s[0], s[3] - s[1])


def _on_dashed(s, dashed, tol=0.9):
    """True when a short stroke is one dash of a dashed line."""
    x0, y0, x1, y1 = s[:4]
    for d in dashed:
        if d["orient"] == "h" and abs(y0 - d["y0"]) < tol and abs(y1 - d["y0"]) < tol and d["x0"] - 1 <= min(x0, x1) and max(x0, x1) <= d["x1"] + 1:
            return True
        if d["orient"] == "v" and abs(x0 - d["x0"]) < tol and abs(x1 - d["x0"]) < tol and d["y0"] - 1 <= min(y0, y1) and max(y0, y1) <= d["y1"] + 1:
            return True
    return False


def symbol_regions(segs, lines, circles, bubble_centers, title_x, max_stroke=22.0, pad=1.6, curves=()):
    """Regions of drawn symbols: clusters of short strokes (valves, pumps, inline elements, arrows).

    Text is already excluded (glyphs never become segments); dashes of dashed lines and
    instrument bubbles are excluded here. Returns [{"bbox", "n"}].
    """
    dashed = [l for l in lines if l["dashed"]]
    strokes = []
    for s in segs:
        if _seg_len(s) > max_stroke or min(s[0], s[2]) > title_x:
            continue
        if _on_dashed(s, dashed):
            continue
        strokes.append((min(s[0], s[2]), min(s[1], s[3]), max(s[0], s[2]), max(s[1], s[3])))
    for c in circles:
        if any(abs(c["cx"] - bx) < 2 and abs(c["cy"] - by) < 2 for bx, by in bubble_centers):
            continue
        r = c["d"] / 2
        if c["d"] < 60 and c["cx"] < title_x:
            strokes.append((c["cx"] - r, c["cy"] - r, c["cx"] + r, c["cy"] + r))
    for c in curves:  # pump casings, domes, motors: curved strokes of any moderate size
        if max(c[2] - c[0], c[3] - c[1]) <= 60 and c[0] < title_x and \
                not any(abs((c[0] + c[2]) / 2 - bx) < 18 and abs((c[1] + c[3]) / 2 - by) < 18 for bx, by in bubble_centers):
            strokes.append(c)
    uf = UnionFind(len(strokes))
    for i, j in grid_pairs(strokes, pad):
        if boxes_close(strokes[i], strokes[j], pad, pad):
            uf.union(i, j)
    groups = defaultdict(list)
    for i in range(len(strokes)):
        groups[uf.find(i)].append(strokes[i])
    out = []
    for g in groups.values():
        x0, y0 = min(b[0] for b in g), min(b[1] for b in g)
        x1, y1 = max(b[2] for b in g), max(b[3] for b in g)
        if len(g) >= 3 and 5 <= max(x1 - x0, y1 - y0) <= 90:
            out.append({"bbox": [x0, y0, x1, y1], "n": len(g)})
    return out


def frames(lines, W, title_x, min_size=45.0, min_len=25.0, tol=2.5):
    """Large equipment outlines (tanks, basins, boxes): long solid lines joined at their ends,
    with at least three sides. Returns [{"bbox", "sides"}]."""
    ls = [l for l in lines if not l["dashed"] and math.hypot(l["x1"] - l["x0"], l["y1"] - l["y0"]) >= min_len and l["x0"] < title_x]
    ends = [((l["x0"], l["y0"]), (l["x1"], l["y1"])) for l in ls]
    uf = UnionFind(len(ls))
    boxes = [(min(l["x0"], l["x1"]), min(l["y0"], l["y1"]), max(l["x0"], l["x1"]), max(l["y0"], l["y1"])) for l in ls]
    for i, j in grid_pairs(boxes, tol):
        if any(math.hypot(p[0] - q[0], p[1] - q[1]) <= tol for p in ends[i] for q in ends[j]):
            uf.union(i, j)
    groups = defaultdict(list)
    for i in range(len(ls)):
        groups[uf.find(i)].append(ls[i])
    out = []
    for g in groups.values():
        hs = [l for l in g if l["orient"] == "h"]
        vs = [l for l in g if l["orient"] == "v"]
        if len(g) < 3 or not hs or not vs:
            continue
        x0 = min(min(l["x0"], l["x1"]) for l in g)
        x1 = max(max(l["x0"], l["x1"]) for l in g)
        y0 = min(min(l["y0"], l["y1"]) for l in g)
        y1 = max(max(l["y0"], l["y1"]) for l in g)
        if (x1 - x0) >= min_size and (y1 - y0) >= min_size * 0.6 and (x1 - x0) < 0.8 * W:
            out.append({"bbox": [x0, y0, x1, y1], "sides": len(g)})
    return out
