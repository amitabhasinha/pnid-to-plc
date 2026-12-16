"""Score every run in results/ against the frozen keys and print the pooled table.

Pooling: per list, true positives, predictions and key items are summed over all runs of
all sheets whose key has items in that list (a list with an empty key on a sheet is not
scored there, the same rule as macro F1 in score.py). The range shows the same pooled F1
for run 1, run 2 and run 3 separately.

Usage: python evaluate.py            (from this folder)
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from score import LISTS, score  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SHEETS = ["R1", "R2", "R3", "R4"]
NAMES = {"equipment": "Equipment", "instruments": "Instrument tags", "valves": "Tagged valves",
         "offpage": "Off-page connectors", "flow_edges": "Pipe connections", "signal_edges": "Signal links",
         "loops": "Control loops", "io_points": "PLC I/O points"}


def f1(tp, pr, ky):
    p = tp / pr if pr else 0.0
    r = tp / ky if ky else 0.0
    return 2 * p * r / (p + r) if p + r else 0.0


res, meta = {}, {}
for s in SHEETS:
    key = json.load(open(os.path.join(HERE, "keys", f"{s}.json"), encoding="utf-8"))
    for k in (1, 2, 3):
        pred = json.load(open(os.path.join(HERE, "results", f"{s}_run{k}.json"), encoding="utf-8"))
        res[(s, k)] = score(key, pred)
        meta[(s, k)] = json.load(open(os.path.join(HERE, "results", f"{s}_run{k}_meta.json"), encoding="utf-8"))


def pooled(runs):
    out = {}
    for l in LISTS:
        tp = pr = ky = 0
        sheets = set()
        for s in SHEETS:
            for k in runs:
                r = res[(s, k)][l]
                if r["key"] == 0:
                    continue
                sheets.add(s)
                tp += r["tp"]; pr += r["pred"]; ky += r["key"]
        out[l] = None if ky == 0 else (f1(tp, pr, ky), tp / pr if pr else 0.0, tp / ky, sorted(sheets))
    return out


allr = pooled((1, 2, 3))
byrun = [pooled((k,)) for k in (1, 2, 3)]
print(f"{'':22}{'F1':>6}{'Precision':>11}{'Recall':>8}   {'Range by run':14}Sheets scored")
for l in LISTS:
    if allr[l] is None:
        print(f"{NAMES[l]:22}{'not on these sheets':>25}")
        continue
    f, p, r, sh = allr[l]
    rng = [b[l][0] for b in byrun]
    print(f"{NAMES[l]:22}{f:6.2f}{p:11.2f}{r:8.2f}   {min(rng):.2f}-{max(rng):.2f}     {', '.join(sh)}")
w = [m["wall_s"] for m in meta.values()]
c = [m.get("total_cost_usd") or 0 for m in meta.values()]
print(f"\nTime per sheet: mean {sum(w) / len(w) / 60:.1f} min (range {min(w) / 60:.1f}-{max(w) / 60:.1f})")
print(f"Cost per sheet: mean ${sum(c) / len(c):.2f} (total ${sum(c):.2f} for {len(c)} runs)")
