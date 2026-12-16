"""Step 3: assemble the plant model from candidates (geometry) + readings (Claude).

Usage: python build.py work/S1 [work/S2 ...] --out out/plant
Reads each work dir's candidates.json and readings.json. Writes plant.json and issues.
"""
import argparse
import json
import math
import os
import re
import sys
from collections import defaultdict, deque

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pipetrace  # noqa: E402

IO_TYPES = {"AI", "AO", "DI", "DO", "HART", "COMM", "PI", "PO"}
PLC_WORDS = re.compile(r"PLC|RIO|REMOTE\s*I/?O|I/O|CONTROL PANEL|MCP|LCP|PCP", re.I)
HMI_WORDS = re.compile(r"SCADA|HMI|OIT|DCS", re.I)


def norm(t):
    return re.sub(r"[^A-Z0-9]", "", str(t or "").upper())


def isa_signal(letters):
    """ISA-5.1 rule of thumb for the I/O type of a function."""
    L = (letters or "").upper()
    if not L:
        return None
    first, rest = L[0], L[1:]
    if rest.endswith("T") or "IT" in rest or rest in ("E",):
        return "AI"
    if rest.startswith("S") or (len(rest) >= 2 and rest[-2] == "S") or rest.endswith(("SH", "SL", "SHH", "SLL")):
        return "DI"
    if first in "ZY" and rest.startswith(("S", "I", "A")) or L in ("YI", "YA", "XA", "XI", "UA", "ZSO", "ZSC"):
        return "DI"
    if L in ("HS", "YC", "XS", "XSC", "XSO", "HY", "XY") or rest.endswith("Y") and first in "HXY":
        return "DO"
    if first == "S" and rest in ("C", "IC", "Y") or rest.endswith("CV") or L in ("SC", "SIC", "FY", "LY", "PY", "TY"):
        return "AO"
    if rest.startswith("A"):
        return "DI"
    if rest in ("I", "IR", "QI", "R"):
        return "AI"
    return None


# ------------------------------------------------------------------ geometry helpers

def seg_endpoints(l):
    return (l["x0"], l["y0"]), (l["x1"], l["y1"])


def point_seg_dist(p, a, b):
    ax, ay = a
    bx, by = b
    px, py = p
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0 if L2 == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / L2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def touches_symbol(pt, inst, tol=3.0):
    if inst.get("box"):
        return any(point_seg_dist(pt, *seg_endpoints(e)) <= tol for e in inst["edges"])
    cx, cy = inst["center"]
    r = inst["d"] / 2
    x0, y0, x1, y1 = inst["bbox"]
    if inst.get("kind") == "text_pair":  # found by its text: the drawn symbol extends beyond the letters
        tol = max(tol, 0.7 * (y1 - y0))
    if x0 - tol <= pt[0] <= x1 + tol and y0 - tol <= pt[1] <= y1 + tol:
        return True
    return math.hypot(pt[0] - cx, pt[1] - cy) <= r + tol


def _enclosure_edges(dashed, tol=3.0):
    """Dashed lines whose two ends both meet a perpendicular dashed line: edges of a panel or package box."""
    out = set()
    ends = [seg_endpoints(l) for l in dashed]
    for i, l in enumerate(dashed):
        corners = 0
        for p in ends[i]:
            for j, m in enumerate(dashed):
                if j != i and m["orient"] != l["orient"] and any(math.hypot(p[0] - q[0], p[1] - q[1]) <= tol for q in ends[j]):
                    corners += 1
                    break
        if corners == 2:
            out.add(i)
    return out


def signal_graph(lines, insts, lanes, tol=2.5):
    """Instrument-to-instrument links along dashed signal lines, plus short solid stubs joining two symbols.

    Lane lines and box edges (panels, packages) are not wires.
    """
    lane_ys = [l["y"] for l in lanes]
    dashed = [l for l in lines if l["dashed"] and not (l["orient"] == "h" and any(abs(l["y0"] - y) < 1.5 for y in lane_ys)
                                                      and (l["x1"] - l["x0"]) > 300)]
    box = _enclosure_edges(dashed)
    edges_box = [dashed[i] for i in box]
    dashed = [l for i, l in enumerate(dashed) if i not in box]
    # boxes: box edges joined at shared corners (not by overlap, boxes can nest)
    from geom import UnionFind
    uf = UnionFind(len(edges_box))
    for i in range(len(edges_box)):
        for j in range(i + 1, len(edges_box)):
            if any(math.hypot(p[0] - q[0], p[1] - q[1]) <= 3.0 for p in seg_endpoints(edges_box[i]) for q in seg_endpoints(edges_box[j])):
                uf.union(i, j)
    groups = defaultdict(list)
    for i in range(len(edges_box)):
        groups[uf.find(i)].append(edges_box[i])
    rects = []
    for g in groups.values():
        xs = [v for l in g for v in (l["x0"], l["x1"])]
        ys = [v for l in g for v in (l["y0"], l["y1"])]
        rects.append({"bbox": [min(xs), min(ys), max(xs), max(ys)], "edges": g})
    n_sym = len(insts)
    insts = list(insts) + [{"center": [(r["bbox"][0] + r["bbox"][2]) / 2, (r["bbox"][1] + r["bbox"][3]) / 2], "d": 0,
                            "bbox": r["bbox"], "edges": r["edges"], "box": True} for r in rects]
    n = len(dashed)
    adj = defaultdict(set)
    for i in range(n):
        a0, a1 = seg_endpoints(dashed[i])
        for j in range(i + 1, n):
            b0, b1 = seg_endpoints(dashed[j])
            if min(point_seg_dist(a0, b0, b1), point_seg_dist(a1, b0, b1), point_seg_dist(b0, a0, a1), point_seg_dist(b1, a0, a1)) <= tol:
                adj[i].add(j)
                adj[j].add(i)
    on = defaultdict(set)
    for k, ins in enumerate(insts):
        for i, l in enumerate(dashed):
            a, b = seg_endpoints(l)
            if touches_symbol(a, ins) or touches_symbol(b, ins) or (not ins.get("box") and point_seg_dist(tuple(ins["center"]), a, b) <= ins["d"] / 2):
                on[i].add(k)
    edges = set()
    for i in range(n):
        for k in on[i]:
            seen, q = {i}, deque([i])
            while q:
                p = q.popleft()
                stop = False
                for k2 in on[p]:
                    la, lb = insts[k].get("lane"), insts[k2].get("lane")
                    if k2 != k and not (la and la == lb and la != "field"):  # buses fan out across one lane: not a link
                        edges.add(tuple(sorted((k, k2))))
                        stop = True
                if stop and p != i:
                    continue
                for nb in adj[p]:
                    if nb not in seen:
                        seen.add(nb)
                        q.append(nb)
    # short solid stubs: both ends on two different symbols (pieces split at lane crossings are rejoined)
    solid = sorted([dict(l) for l in lines if not l["dashed"]], key=lambda l: (l["orient"], round(l["x0"] if l["orient"] == "v" else l["y0"], 0), l["y0"] if l["orient"] == "v" else l["x0"]))
    chained = []
    for l in solid:
        p = chained[-1] if chained else None
        if p and p["orient"] == l["orient"]:
            if l["orient"] == "v" and abs(p["x0"] - l["x0"]) < 0.6 and 0 <= l["y0"] - p["y1"] <= 4.5:
                p["y1"] = max(p["y1"], l["y1"])
                continue
            if l["orient"] == "h" and abs(p["y0"] - l["y0"]) < 0.6 and 0 <= l["x0"] - p["x1"] <= 4.5:
                p["x1"] = max(p["x1"], l["x1"])
                continue
        chained.append(l)
    for l in chained:
        a, b = seg_endpoints(l)
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        ka = [k for k, ins in enumerate(insts) if touches_symbol(a, ins, 2.0)]
        kb = [k for k, ins in enumerate(insts) if touches_symbol(b, ins, 2.0)]
        for x in ka:
            for y in kb:
                if x != y and L < 3 * max(insts[x]["d"], insts[y]["d"]) and x < n_sym and y < n_sym:
                    edges.add(tuple(sorted((x, y))))
    return edges, insts[n_sym:]


def lane_of(ins, lanes, names):
    """Each lane line closes the band above it: band k = (line k-1, line k]. Below the last line = field."""
    cx, cy = ins["center"]
    tol = 0.15 * ins["d"]
    prev = -1e9
    for l in sorted(lanes, key=lambda l: l["y"]):
        if prev < cy <= l["y"] + tol and l["x0"] - 5 <= cx <= l["x1"] + 5:
            return names.get(l["id"]) or l.get("label_text") or l["id"]
        prev = l["y"] + tol
    return "field"


# ------------------------------------------------------------------ main assembly

def build_sheet(wd, sheet_id):
    cand = json.load(open(os.path.join(wd, "candidates.json"), encoding="utf-8"))
    rd = json.load(open(os.path.join(wd, "readings.json"), encoding="utf-8"))
    lanes = cand["lanes"]
    lane_names = {k: v for k, v in (rd.get("lanes") or {}).items() if v}
    issues = []
    insts = []
    io_markers = []
    for c in cand["instruments"]:
        r = (rd.get("instruments") or {}).get(c["id"])
        if r is None:
            issues.append({"severity": "warning", "item": c["id"], "message": "candidate not read"})
            continue
        letters, number = (r.get("letters") or "").strip().upper(), (r.get("number") or "").strip()
        if r.get("io_type") or letters in IO_TYPES and not number:
            io_markers.append({**c, "io_type": (r.get("io_type") or letters).upper()})
            continue
        if not r.get("is_instrument", True) or not letters:
            continue
        insts.append({**c, "letters": letters, "number": number, "tag": f"{letters} {number}".strip(),
                      "legible": r.get("legible", True), "attached_to": r.get("attached_to"), "read_by": "vision" if c["text_lines"][0] is None else "text"})
    for m in rd.get("missed_instruments") or []:
        bb = m.get("bbox") or [0, 0, 0, 0]
        insts.append({"id": f"M{len(insts)}", "kind": "missed", "shape": "unknown", "bbox": bb,
                      "center": [(bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2], "d": max(bb[2] - bb[0], bb[3] - bb[1], 1),
                      "letters": (m.get("letters") or "").upper(), "number": m.get("number") or "",
                      "tag": f"{(m.get('letters') or '').upper()} {m.get('number') or ''}".strip(),
                      "legible": m.get("legible", True), "attached_to": m.get("attached_to"), "read_by": "vision",
                      "lane": m.get("lane")})
    for ins in insts:
        if not ins.get("lane"):
            ins["lane"] = lane_of(ins, lanes, lane_names)

    # signal edges from geometry (vector pages); readings may add more for scans
    sym = insts + io_markers
    sig_idx, boxes = signal_graph(cand.get("lines") or [], sym, lanes) if cand.get("lines") else (set(), [])
    label_text_all = {t["id"]: ((rd.get("labels") or {}).get(t["id"]) or t.get("text")) for t in cand["labels"]}
    for bx in boxes:
        x0, y0, x1, y1 = bx["bbox"]
        inside = [t for t in cand["labels"] if x0 <= t["bbox"][0] and t["bbox"][2] <= x1 and y0 <= t["bbox"][1] and t["bbox"][3] <= y1
                  and re.search(r"[A-Z]{2,}-?\d", label_text_all.get(t["id"]) or "")]
        inner = [o for o in boxes if o is not bx and x0 <= o["bbox"][0] and o["bbox"][2] <= x1 and y0 <= o["bbox"][1] and o["bbox"][3] <= y1]
        inside = [t for t in inside if not any(o["bbox"][0] <= t["bbox"][0] and t["bbox"][2] <= o["bbox"][2] and o["bbox"][1] <= t["bbox"][1] and t["bbox"][3] <= o["bbox"][3] for o in inner)] or inside
        inside.sort(key=lambda t: (t["bbox"][1], t["bbox"][0]))
        corner = [t for t in inside if t["bbox"][0] - x0 < 80 and t["bbox"][1] - y0 < 40]
        bx["tag"] = label_text_all[corner[0]["id"]] if corner else None
    for bx in boxes:  # an untagged boundary around exactly one tagged box stands for that box
        if not bx["tag"]:
            x0, y0, x1, y1 = bx["bbox"]
            inner = [o for o in boxes if o is not bx and o["tag"] and x0 <= o["bbox"][0] and o["bbox"][2] <= x1 and y0 <= o["bbox"][1] and o["bbox"][3] <= y1]
            if len(inner) == 1:
                bx["tag"] = inner[0]["tag"]
    sym_all = sym + boxes
    signal_edges, marker_links = [], defaultdict(set)
    for a, b in sig_idx:
        A, B = sym_all[a], sym_all[b]
        if A.get("box") or B.get("box"):
            o, bx = (B, A) if A.get("box") else (A, B)
            if bx.get("tag") and not o.get("box") and "io_type" not in o:
                signal_edges.append({"from": o["tag"], "to": bx["tag"], "read_by": "geometry"})
            if bx.get("tag") and "io_type" in o:
                marker_links[o["id"]].add(bx["tag"])
            continue
        if "io_type" in A or "io_type" in B:
            m, o = (A, B) if "io_type" in A else (B, A)
            if "io_type" not in o:
                marker_links[m["id"]].add(o["tag"])
            continue
        signal_edges.append({"from": A["tag"], "to": B["tag"], "read_by": "geometry"})
    # an I/O marker sits on the wire between a field device and its HMI/PLC function: link through it.
    # Track symbols by identity: the same tag often appears in two lanes (SCADA and panel) and the
    # link between those two appearances is a real drawn link.
    marker_nb = defaultdict(dict)
    for a, b2 in sig_idx:
        A, B = sym_all[a], sym_all[b2]
        for m, o in ((A, B), (B, A)):
            if "io_type" in m and "io_type" not in o and o.get("tag"):
                marker_nb[m["id"]][id(o)] = o
    have_sig = {tuple(sorted((norm(e["from"]), norm(e["to"])))) for e in signal_edges}
    for mid, objs in marker_nb.items():
        objs = list(objs.values())
        for x in range(len(objs)):
            for y in range(x + 1, len(objs)):
                A, B = objs[x], objs[y]
                la, lb = A.get("lane"), B.get("lane")
                p = tuple(sorted((norm(A["tag"]), norm(B["tag"]))))
                if p not in have_sig and not (la and la == lb and la != "field"):
                    signal_edges.append({"from": A["tag"], "to": B["tag"], "read_by": "geometry"})
                    have_sig.add(p)
    for e in rd.get("signal_edges") or []:
        signal_edges.append({"from": e["from"], "to": e["to"], "read_by": "vision"})

    # I/O points: drawn markers first, then ISA rule for signals reaching a PLC lane
    io = []
    tag_by = {norm(i["tag"]): i for i in insts}
    for m in io_markers:
        linked = sorted(marker_links.get(m["id"], []), key=lambda t: (0 if HMI_WORDS.search(tag_by.get(norm(t), {}).get("lane", "")) else 1))
        panel = lane_of(m, lanes, lane_names)
        if linked:
            hmi = [t for t in linked if HMI_WORDS.search(tag_by.get(norm(t), {}).get("lane", ""))]
            fld = [t for t in linked if t not in hmi]
            io.append({"tag": (hmi or fld)[0], "field_tag": fld[0] if hmi and fld else None, "signal": m["io_type"],
                       "panel": panel, "basis": "drawn"})
        else:
            issues.append({"severity": "warning", "item": m["id"], "message": f"{m['io_type']} marker with no connected instrument"})
    for r in rd.get("io_points") or []:
        if (r.get("basis") or "drawn") != "drawn":
            issues.append({"severity": "note", "item": r.get("tag"), "message": f"I/O row not drawn on this sheet ({r.get('basis')}): left out"})
            continue
        io.append({**r, "basis": "drawn"})
    have = {norm(x["tag"]) for x in io} | {norm(x.get("field_tag")) for x in io}
    drawn_io = bool(io_markers) or any((r.get("basis") or "drawn") == "drawn" for r in (rd.get("io_points") or []))
    for ins in ([] if drawn_io else insts):  # drawn I/O types beat the ISA rule of thumb
        if norm(ins["tag"]) in have:
            continue
        if PLC_WORDS.search(ins.get("lane") or "") and not HMI_WORDS.search(ins.get("lane") or ""):
            sig = isa_signal(ins["letters"])
            if sig:
                io.append({"tag": ins["tag"], "field_tag": None, "signal": sig, "panel": ins["lane"], "basis": "isa_rule"})

    # loops: a final element reached from a measurement through controller logic
    loops = []
    for lp in rd.get("loops") or []:
        loops.append(lp)

    equipment = list(rd.get("equipment") or [])
    valves = list(rd.get("valves") or [])
    offpage = list(rd.get("offpage") or [])
    flow = list(rd.get("flow_edges") or [])
    # named marks (S = symbol, F = frame): the regions the pipe tracer connects
    marks = {m["id"]: m for m in cand.get("marks") or []}
    rmarks = rd.get("marks") or {}
    have_eq = {norm(e.get("tag")) for e in equipment}
    have_va = {norm(v.get("tag")) for v in valves if v.get("tag")}
    have_op = {norm(o.get("text")) for o in offpage}
    regions = []
    for mid, m in marks.items():
        r = rmarks.get(mid) or {}
        name = r.get("tag") or r.get("offpage")
        kind = (r.get("kind") or "").lower()
        regions.append({"id": mid, "name": name, "bbox": m["bbox"]})
        if r.get("offpage") and norm(r["offpage"]) not in have_op:
            offpage.append({"text": r["offpage"], "direction": r.get("direction", "unknown")})
            have_op.add(norm(r["offpage"]))
        elif r.get("tag") and ("valve" in kind or kind in ("control", "on_off", "check", "relief", "manual")):
            if norm(r["tag"]) not in have_va:
                valves.append({"tag": r["tag"], "kind": kind.replace("_valve", ""), "actuated": bool(r.get("actuated"))})
                have_va.add(norm(r["tag"]))
        elif r.get("tag") and kind not in ("instrument", "inline_instrument"):
            if norm(r["tag"]) not in have_eq:
                equipment.append({"tag": r["tag"], "kind": kind or "other", "label": r.get("label")})
                have_eq.add(norm(r["tag"]))
    for t in cand["labels"]:  # small symbols drawn like glyphs end up as labels: let pipes pass through them
        if t.get("source") != "lane_name":
            regions.append({"id": t["id"], "name": None, "bbox": t["bbox"]})
    for e in equipment:  # equipment given with a box instead of a mark
        if e.get("bbox") and not any(norm(x["name"]) == norm(e.get("tag")) for x in regions if x["name"]):
            regions.append({"id": "E:" + str(e.get("tag")), "name": e.get("tag"), "bbox": e["bbox"]})
    flow_checks = []
    if regions and cand["page_type"] != "scan":
        geo, paths = pipetrace.trace(cand.get("lines") or [], cand.get("other") or [], lanes, cand.get("title_block_x", 1e9), regions,
                                     inst_boxes=[c["bbox"] for c in cand["instruments"]], with_paths=True)
        kinds = {e.get("tag"): (e.get("kind") or "").lower() for e in equipment}
        geo = pipetrace.drop_parallel(geo, kinds)
        # geometry proposes, Claude checks: edges Claude did not read become candidates to confirm on a crop
        answers = rd.get("flow_checks") or {}
        read_pairs = {tuple(sorted((norm(e.get("from")), norm(e.get("to"))))) for e in flow}
        kept = list(flow)
        for k_, (a, b_) in enumerate(sorted(geo), 1):
            if tuple(sorted((norm(a), norm(b_)))) in read_pairs:
                continue
            cid = f"C{k_}"
            flow_checks.append({"id": cid, "from": a, "to": b_, "path": [list(map(list, p)) for p in paths.get((a, b_), [])]})
            if str(answers.get(cid, "")).lower() in ("yes", "true", "y", "1"):
                kept.append({"from": a, "to": b_, "direction": "unknown", "read_by": "geometry+check"})
        flow = kept
    labels = {t["id"]: t for t in cand["labels"]}
    label_text = {k: v for k, v in (rd.get("labels") or {}).items()}

    inst_text = {k: v.get("text") for k, v in (rd.get("instruments") or {}).items() if v.get("text")}

    def resolve(x):
        if isinstance(x, str) and x in labels:
            return label_text.get(x) or labels[x].get("text") or x
        if isinstance(x, str) and x in inst_text:
            return inst_text[x]
        return x
    for e in flow:
        e["from"], e["to"] = resolve(e["from"]), resolve(e["to"])
    for ins in insts:
        if ins.get("attached_to"):
            ins["attached_to"] = resolve(ins["attached_to"])
    for o in offpage:
        o["text"] = resolve(o.get("text"))
    for e in equipment:
        e["tag"] = resolve(e.get("tag"))
    return {"sheet": {"id": sheet_id, "file": cand["file"], "page": cand["page"], "page_type": cand["page_type"]},
            "instruments": insts, "io_markers": io_markers, "equipment": equipment, "valves": valves,
            "offpage": offpage, "flow_edges": flow, "signal_edges": signal_edges, "loops": loops,
            "io_points": io, "issues": issues, "flow_checks": flow_checks}


def to_key_format(sh):
    """Flatten one sheet into the benchmark's answer-key layout."""
    return {
        "equipment": [{"tag": e.get("tag"), "kind": e.get("kind"), "label": e.get("label")} for e in sh["equipment"]],
        "instruments": [{"tag": i["tag"], "letters": i["letters"], "loop": i["number"], "lane": i["lane"],
                         "attached_to": i.get("attached_to"), "legible": i.get("legible", True)} for i in sh["instruments"]],
        "valves": [{"tag": v.get("tag"), "kind": v.get("kind"), "actuated": v.get("actuated")} for v in sh["valves"]],
        "offpage": [{"text": o.get("text"), "direction": o.get("direction")} for o in sh["offpage"]],
        "flow_edges": [{"from": e["from"], "to": e["to"], "direction": e.get("direction", "unknown")} for e in sh["flow_edges"]],
        "signal_edges": [{"from": e["from"], "to": e["to"]} for e in sh["signal_edges"]],
        "loops": sh["loops"],
        "io_points": [{"tag": r["tag"], "field_tag": r.get("field_tag"), "signal": r["signal"], "panel": r.get("panel"), "basis": r.get("basis")} for r in sh["io_points"]],
    }


def render_checks(sh, prefix, per_sheet=6):
    """One crop per candidate pipe connection, traced path in red, numbered; grouped 6 per image."""
    import pymupdf as fitz
    from PIL import Image, ImageDraw
    import raster
    page = fitz.open(sh["sheet"]["file"])[sh["sheet"]["page"] - 1]
    font = raster._font(17)
    tiles = []
    for c in sh["flow_checks"]:
        pts = [p for seg in c["path"] for p in seg] or [[0, 0]]
        x0, y0 = min(p[0] for p in pts) - 40, min(p[1] for p in pts) - 40
        x1, y1 = max(p[0] for p in pts) + 40, max(p[1] for p in pts) + 40
        zoom = min(2.0, 700 / max(x1 - x0, y1 - y0, 1))
        im = raster.render(page, zoom, (x0, y0, x1, y1)).convert("RGB")
        dr = ImageDraw.Draw(im)
        for a_, b_ in c["path"]:
            dr.line([(a_[0] - x0) * zoom, (a_[1] - y0) * zoom, (b_[0] - x0) * zoom, (b_[1] - y0) * zoom], fill=(230, 0, 0), width=4)
        im.thumbnail((700, 640))
        canvas = Image.new("RGB", (720, im.height + 52), "white")
        canvas.paste(im, (10, 52))
        d2 = ImageDraw.Draw(canvas)
        d2.text((8, 4), f"#{c['id']}  {c['from']}", fill=(200, 0, 0), font=font)
        d2.text((8, 26), f"   <->  {c['to']}", fill=(200, 0, 0), font=font)
        tiles.append(canvas)
    files = []
    for s in range(0, len(tiles), per_sheet):
        chunk = tiles[s:s + per_sheet]
        W = 2 * 730
        rows = [chunk[r:r + 2] for r in range(0, len(chunk), 2)]
        H = sum(max(t.height for t in row) + 10 for row in rows)
        sheet = Image.new("RGB", (W, H), "white")
        y = 0
        for row in rows:
            for k, t in enumerate(row):
                sheet.paste(t, (k * 730, y))
            y += max(t.height for t in row) + 10
        fn = f"{prefix}_{s // per_sheet + 1}.png"
        sheet.save(fn)
        files.append(os.path.basename(fn))
    return files


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdirs", nargs="+")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    sheets = [build_sheet(wd, f"S{k}") for k, wd in enumerate(a.workdirs, 1)]
    for wd, sh in zip(a.workdirs, sheets):
        if sh.get("flow_checks"):
            files = render_checks(sh, os.path.join(a.out, f"checks_{sh['sheet']['id']}"))
            print(f"{sh['sheet']['id']}: {len(sh['flow_checks'])} pipe connections found by geometry but not read: "
                  f"confirm each in {', '.join(files)} and answer in readings.json \"flow_checks\"")
    json.dump({"sheets": sheets}, open(os.path.join(a.out, "plant.json"), "w", encoding="utf-8"), indent=1, default=float)
    for k, sh in enumerate(sheets, 1):
        json.dump(to_key_format(sh), open(os.path.join(a.out, f"sheet_S{k}_keyformat.json"), "w", encoding="utf-8"), indent=1, default=float)
    for sh in sheets:
        print(f"{sh['sheet']['id']}: {len(sh['instruments'])} instruments, {len(sh['equipment'])} equipment, "
              f"{len(sh['signal_edges'])} signal edges, {len(sh['io_points'])} I/O points, {len(sh['issues'])} issues")


if __name__ == "__main__":
    main()
