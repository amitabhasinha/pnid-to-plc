"""Pipe tracing from vector geometry.

Process lines are solid line pieces. Two pieces join only where an end of one touches the other
(corners, T-junctions, continuations); plain crossings never join, as on any P&ID. Each piece end
is attributed to the smallest marked region around it. From every named region the tracer walks
the line graph to the next named region, passing through unnamed regions (fittings, manual valves).
"""
import math
from collections import defaultdict, deque


def _pd(p, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def _near_box(p, b, tol):
    return b[0] - tol <= p[0] <= b[2] + tol and b[1] - tol <= p[1] <= b[3] + tol


def _box_edges(dashed, tol=3.0):
    """Dashed lines whose two ends meet perpendicular dashed lines: sides of panel/package boxes."""
    out = set()
    for i, l in enumerate(dashed):
        corners = 0
        for p in ((l["x0"], l["y0"]), (l["x1"], l["y1"])):
            for j, m in enumerate(dashed):
                if j != i and m["orient"] != l["orient"] and any(math.hypot(p[0] - q[0], p[1] - q[1]) <= tol
                                                                    for q in ((m["x0"], m["y0"]), (m["x1"], m["y1"]))):
                    corners += 1
                    break
        if corners == 2:
            out.add(i)
    return out


def _pieces(lines, other, lanes, title_x, inst_boxes=()):
    """Process line pieces. Solid lines always; dashed lines too (some drafters draw air or gas lines
    dashed) unless they are lane lines, box sides, or end on an instrument (then they are signals)."""
    lane_ys = [l["y"] for l in lanes]
    dashed = [l for l in lines if l["dashed"]]
    boxes = {id(dashed[i]) for i in _box_edges(dashed)}
    out = []
    for l in lines:
        if l["orient"] == "h" and any(abs(l["y0"] - y) < 1.5 for y in lane_ys) and (l["x1"] - l["x0"]) > 300:
            continue
        if min(l["x0"], l["x1"]) > title_x:
            continue
        a, b = (l["x0"], l["y0"]), (l["x1"], l["y1"])
        if l["dashed"]:
            if id(l) in boxes or any(_near_box(a, ib, 3.0) or _near_box(b, ib, 3.0) for ib in inst_boxes):
                continue
        out.append((a, b))
    for s in other:
        if min(s[0], s[2]) <= title_x and math.hypot(s[2] - s[0], s[3] - s[1]) >= 1.0:
            out.append(((s[0], s[1]), (s[2], s[3])))
    return out


def _runs(segs, named_boxes, max_gap=14.0, tol=0.8):
    """Merge collinear axis pieces separated by short gaps into one run: dashes, and pipes cut by an
    inline symbol. Only a run's real ends can then form a junction, so a dashed line that crosses a
    header stays a crossing. Never merge across a named symbol: it must stay a node."""
    out, buckets = [], defaultdict(list)
    for a, b in segs:
        if abs(a[0] - b[0]) < tol:
            lo, hi = sorted((a[1], b[1]))
            buckets[("v", round((a[0] + b[0]) / 2))].append([lo, hi, (a[0] + b[0]) / 2])
        elif abs(a[1] - b[1]) < tol:
            lo, hi = sorted((a[0], b[0]))
            buckets[("h", round((a[1] + b[1]) / 2))].append([lo, hi, (a[1] + b[1]) / 2])
        else:
            out.append((a, b))
    for (o, _), items in buckets.items():
        items.sort()
        cur = items[0][:]
        for it in items[1:]:
            gap = it[0] - cur[1]
            mid = (cur[1] + it[0]) / 2
            pt = (cur[2], mid) if o == "v" else (mid, cur[2])
            if gap <= max_gap and not (gap > 1.0 and any(_near_box(pt, nb, 1.0) for nb in named_boxes)):
                cur[1] = max(cur[1], it[1])
            else:
                out.append(((cur[2], cur[0]), (cur[2], cur[1])) if o == "v" else ((cur[0], cur[2]), (cur[1], cur[2])))
                cur = it[:]
        out.append(((cur[2], cur[0]), (cur[2], cur[1])) if o == "v" else ((cur[0], cur[2]), (cur[1], cur[2])))
    return out


def _region_of(p, regions, tol):
    best, area = None, None
    for k, r in enumerate(regions):
        x0, y0, x1, y1 = r["bbox"]
        if x0 - tol <= p[0] <= x1 + tol and y0 - tol <= p[1] <= y1 + tol:
            a = (x1 - x0) * (y1 - y0)
            if area is None or a < area:
                best, area = k, a
    return best


def _merge_unnamed(regions, pad=2.5, max_size=80.0):
    """Unnamed regions that overlap or touch are one symbol (e.g. a valve split between a stroke
    cluster and a glyph-like label): merge them so a pipe can pass straight through."""
    named = [r for r in regions if r.get("name")]
    # only small symbols pass flow through; unnamed frames (outlines, boxes) are not regions at all
    un = [list(r["bbox"]) for r in regions if not r.get("name") and not str(r.get("id", "")).startswith("F")
          and max(r["bbox"][2] - r["bbox"][0], r["bbox"][3] - r["bbox"][1]) <= max_size]
    changed = True
    while changed:
        changed = False
        out = []
        for b in un:
            for o in out:
                if b[0] <= o[2] + pad and o[0] <= b[2] + pad and b[1] <= o[3] + pad and o[1] <= b[3] + pad:
                    m = [min(o[0], b[0]), min(o[1], b[1]), max(o[2], b[2]), max(o[3], b[3])]
                    if max(m[2] - m[0], m[3] - m[1]) > max_size:
                        continue  # never grow a pass-through region to vessel size
                    o[0], o[1], o[2], o[3] = m
                    changed = True
                    break
            else:
                out.append(b)
        un = out
    return named + [{"id": f"U{k}", "name": None, "bbox": b} for k, b in enumerate(un)]


def trace(lines, other, lanes, title_x, regions, tol=3.0, join=1.2, cell=24.0, inst_boxes=(), with_paths=False):
    """regions: [{"id", "name" (tag or None), "bbox"}]. Returns {(name_a, name_b)} undirected, a < b."""
    regions = _merge_unnamed(regions)
    named_boxes = [r["bbox"] for r in regions if r.get("name")]
    segs = _runs(_pieces(lines, other, lanes, title_x, inst_boxes), named_boxes)
    n = len(segs)
    grid = defaultdict(list)
    for i, (a, b) in enumerate(segs):
        for gx in range(int((min(a[0], b[0]) - join) // cell), int((max(a[0], b[0]) + join) // cell) + 1):
            for gy in range(int((min(a[1], b[1]) - join) // cell), int((max(a[1], b[1]) + join) // cell) + 1):
                grid[(gx, gy)].append(i)
    # joins: "end" = corner or continuation (end meets end); "b2r" = this piece is a branch ending on the
    # run of the other (a T); "r2b" = the reverse step, from a run out into a branch.
    adj = defaultdict(dict)
    for i, (a, b) in enumerate(segs):
        for p in (a, b):
            for j in grid[(int(p[0] // cell), int(p[1] // cell))]:
                if j == i or _pd(p, *segs[j]) > join:
                    continue
                at_end = min(math.hypot(p[0] - q[0], p[1] - q[1]) for q in segs[j]) <= join * 2
                if at_end:
                    adj[i][j] = "end"
                    adj[j][i] = "end"
                else:
                    adj[i][j] = "b2r"
                    if adj[j].get(i) != "end":
                        adj[j][i] = "r2b"
    end_reg = [(_region_of(a, regions, tol), _region_of(b, regions, tol)) for a, b in segs]
    touching = defaultdict(set)  # region -> pieces with an end in it (not internal)
    for i, (ra, rb) in enumerate(end_reg):
        if ra is not None and ra == rb:
            continue  # stroke inside one symbol
        for r in (ra, rb):
            if r is not None:
                touching[r].add(i)
    named = {k for k, r in enumerate(regions) if r.get("name")}
    edges = set()
    paths = {}
    for r in named:
        # state: (piece, on_header). Entering a run from a branch puts us on a header; from there we may
        # follow the header but not leave down another branch (parallel feeds are not connected).
        start = [(i, False) for i in touching[r]]
        parent = {st: None for st in start}
        seen = set(start)
        seen_reg = {r}
        q = deque(start)
        while q:
            i, hdr = q.popleft()
            stop = False
            for r2 in end_reg[i]:
                if r2 is None or r2 in seen_reg:
                    continue
                if r2 in named:
                    a, b = regions[r]["name"], regions[r2]["name"]
                    if a != b:
                        key = tuple(sorted((a, b)))
                        if key not in edges:
                            node, path = (i, hdr), []
                            while node is not None:
                                path.append(segs[node[0]])
                                node = parent.get(node)
                            paths[key] = path
                        edges.add(key)
                    stop = True
                else:
                    seen_reg.add(r2)  # unnamed symbol: pass through
                    for j in touching[r2]:
                        if (j, hdr) not in seen:
                            seen.add((j, hdr))
                            parent[(j, hdr)] = (i, hdr)
                            q.append((j, hdr))
            if stop:
                continue
            for j, kind in adj[i].items():
                nh = False  # header state disabled: parallel branches are handled by drop_parallel
                if (j, nh) in seen:
                    continue
                if r in end_reg[j] and j not in touching[r]:
                    continue
                seen.add((j, nh))
                parent[(j, nh)] = (i, hdr)
                q.append((j, nh))
    return (edges, paths) if with_paths else edges


def drop_parallel(edges, kinds=None):
    """Parallel branches are not connected to each other: drop A-B when A and B are equipment of the
    same kind (duty/standby pumps, twin membrane units, twin tanks) that share a neighbour on both
    sides, or rotating equipment of the same kind sharing any neighbour."""
    kinds = kinds or {}
    nb = defaultdict(set)
    for a, b in edges:
        nb[a].add(b)
        nb[b].add(a)
    out = set()
    for a, b in edges:
        common = (nb[a] & nb[b]) - {a, b}
        ka, kb = kinds.get(a), kinds.get(b)
        same = bool(ka) and ka == kb
        rot = same and ka in ("pump", "blower", "compressor", "fan")
        if (rot and common) or (same and len(common) >= 2):
            continue
        out.add((a, b))
    return out
