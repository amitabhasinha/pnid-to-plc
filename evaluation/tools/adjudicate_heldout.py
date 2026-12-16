"""Build the adjudicated keys (keys/R*.json) from two blind readers (keys/blind_readers/A, /B).

Each decision is recorded in the key's notes. Rule used throughout: when the two readers
read the drawing the same way but apply the spec differently, the spec-literal reading is
the key and the other reading is accepted as optional (edges only; the scorer neither
rewards nor penalises optional edges).

Usage: python adjudicate_heldout.py <evaluation_dir> R1 R2 R3 R4 (refuses to overwrite existing keys)
"""
import json
import os
import sys

BASE = sys.argv[1]
STAMP = "adjudicated by the orchestrating agent (Claude) against the drawing, 2026-12-16; readers A and B keyed blind"


def load(r, s):
    return json.load(open(os.path.join(BASE, "keys", "blind_readers", r, f"{s}.json"), encoding="utf-8"))


def pair(e):
    return tuple(sorted((e["from"], e["to"])))


def R1():
    a, b = load("A", "R1"), load("B", "R1")
    k = dict(a)
    for e in k["signal_edges"]:
        if {e["from"], e["to"]} in ({"LT 1", "STORAGE 1"}, {"LT 2", "STORAGE 2"}):
            e["optional"] = True
    have = {pair(e) for e in k["flow_edges"]}
    for e in b["flow_edges"]:
        if pair(e) not in have:
            k["flow_edges"].append(dict(e, optional=True))
    k["adjudication"] = (
        "Agreement: equipment 24/24, instruments 28/28 (27 unique tags; HS S2 drawn twice), off-page 5/5, io empty in both. "
        "Flow: spec lists inline instruments as flow nodes, so CONTAMINATED WATER -> FE 1/FE 2 -> REACTOR 1/2 (reader A) is the key; "
        "reader B's direct CONTAMINATED WATER -> REACTOR 1/2 is optional. SILO -> VIBRATORY BIN DISCHARGER -> S-1 (A, both keyed items on the path) "
        "is the key; SILO -> S-1 (B) is optional. Signals: LT 1/LT 2 -> STORAGE 1/2 are guided-wave radar probe lines, not dashed signal lines; "
        "kept as optional (same treatment as element-transmitter links on T4).")
    return k


def R2():
    a, b = load("A", "R2"), load("B", "R2")
    k = dict(a)
    k["adjudication"] = (
        "Readers agree on every scored item: equipment 7, instruments 42, off-page 5 (3 distinct texts), flow 8, signal 26, io 20. "
        "Valves differ only among untagged items (A 6, B 3), which the scorer does not count. Key = reader A.")
    return k


def R4():
    a, b = load("A", "R4"), load("B", "R4")
    k = dict(b)
    k["adjudication"] = (
        "Readers agree on equipment 6, instruments 54, off-page 5, signal 40, io 32. Reader A added 4 flow edges ending at the untagged "
        "surge anticipating relief valves; untagged valves have no tag, so they cannot be edge endpoints under the spec. Key = reader B (6 flow edges).")
    return k


def R3():
    a, b = load("A", "R3"), load("B", "R3")
    k = dict(b)
    have = {pair(e) for e in k["flow_edges"]}
    for e in a["flow_edges"]:
        if pair(e) not in have:
            k["flow_edges"].append(dict(e, optional=True))
    have = {pair(e) for e in k["signal_edges"]}
    for e in a["signal_edges"]:
        if pair(e) not in have:
            k["signal_edges"].append(dict(e, optional=True))
    k["adjudication"] = (
        "Agreement: equipment 25/25, instruments 46/46, off-page 5/5, loops 6/6 identical, io empty in both. "
        "Flow: AE-11/AE-21 (pH probe) and FE 1/FE 2 (mag meter) are drawn as inline bodies in 10\"-CTW-003/-004 (checked on a zoom-7 crop), "
        "so CONTAMINATED WATER -> FE -> AE -> TK-3/TK-4 (reader B) is the key; reader A's direct CONTAMINATED WATER -> TK-3/TK-4 is optional. "
        "Signals: LT 1/LT 2 -> TK-1/TK-2 radar probe lines (reader A only) optional, as on R1. Equipment kind of S-1/S-2 differs (other vs package), not scored.")
    return k


for s in sys.argv[2:]:
    k = {"R1": R1, "R2": R2, "R3": R3, "R4": R4}[s]()
    k["keyed_by"] = "readers A and B (blind agents, Claude), 2026-12-16"
    k["checked_by"] = STAMP
    out = os.path.join(BASE, "keys", f"{s}.json")
    if os.path.exists(out):
        raise SystemExit(f"{out} exists; refusing to overwrite")
    json.dump(k, open(out, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print(s, {l: len(k.get(l, [])) for l in ("equipment", "instruments", "valves", "offpage", "flow_edges", "signal_edges", "loops", "io_points")})
