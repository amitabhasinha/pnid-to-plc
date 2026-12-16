"""List disagreements between two independent answer keys of one sheet.

Usage: python compare_keys.py keys/T3.json keys_second/T3.json [--json out.json]
Prints agreement per list and every item found by only one reader (with its box), plus
attribute disagreements on items both found.
"""
import argparse
import json
import re


def norm(t):
    return re.sub(r"[^A-Z0-9]", "", str(t or "").upper())


def by_tag(items):
    out = {}
    for it in items:
        if it.get("tag"):
            out.setdefault(norm(it["tag"]), []).append(it)
    return out


def edge_set(items):
    return {tuple(sorted((norm(e.get("from")), norm(e.get("to"))))) for e in items if e.get("from") and e.get("to")}


def io_set(items):
    return {norm(i.get("tag")): i for i in items}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--json")
    x = ap.parse_args()
    A = json.load(open(x.a, encoding="utf-8"))
    B = json.load(open(x.b, encoding="utf-8"))
    report = {"sheet": A.get("sheet_id"), "lists": {}}
    for lst, attrs in (("equipment", ["kind"]), ("instruments", ["lane", "attached_to"]), ("valves", ["kind", "actuated"])):
        a, b = by_tag(A.get(lst, [])), by_tag(B.get(lst, []))
        only_a = [{"tag": v[0]["tag"], "bbox": v[0].get("bbox")} for k, v in a.items() if k not in b]
        only_b = [{"tag": v[0]["tag"], "bbox": v[0].get("bbox")} for k, v in b.items() if k not in a]
        diff = []
        for k in set(a) & set(b):
            for at in attrs:
                va, vb = a[k][0].get(at), b[k][0].get(at)
                if norm(va) != norm(vb):
                    diff.append({"tag": a[k][0]["tag"], "attr": at, "a": va, "b": vb, "bbox": a[k][0].get("bbox")})
            if len(a[k]) != len(b[k]):
                diff.append({"tag": a[k][0]["tag"], "attr": "count", "a": len(a[k]), "b": len(b[k]), "bbox": a[k][0].get("bbox")})
        both = len(set(a) & set(b))
        report["lists"][lst] = {"agree": both, "only_a": only_a, "only_b": only_b, "attr_diff": diff}
    for lst in ("flow_edges", "signal_edges"):
        a, b = edge_set(A.get(lst, [])), edge_set(B.get(lst, []))
        report["lists"][lst] = {"agree": len(a & b), "only_a": sorted(a - b), "only_b": sorted(b - a)}
    ta = {norm(o.get("text")) for o in A.get("offpage", [])}
    tb = {norm(o.get("text")) for o in B.get("offpage", [])}
    report["lists"]["offpage"] = {"agree": len(ta & tb), "only_a": sorted(ta - tb), "only_b": sorted(tb - ta)}
    ia, ib = io_set(A.get("io_points", [])), io_set(B.get("io_points", []))

    def names(r):
        return {norm(r.get("tag")), norm(r.get("field_tag")), norm(r.get("lane_tag"))} - {""}
    matched, used = [], set()
    for ka, ra in ia.items():
        hit = next((kb for kb, rb in ib.items() if kb not in used and names(ra) & names(rb)), None)
        if hit:
            used.add(hit)
            matched.append((ra, ib[hit]))
    io_only_a = [r.get("tag") for r in ia.values() if not any(r is m[0] for m in matched)]
    io_only_b = [r.get("tag") for k, r in ib.items() if k not in used]
    sig = [{"a": ra.get("tag"), "b": rb.get("tag"), "a_sig": ra.get("signal"), "b_sig": rb.get("signal")} for ra, rb in matched if ra.get("signal") != rb.get("signal")]
    report["lists"]["io_points"] = {"agree": len(matched), "only_a": io_only_a, "only_b": io_only_b, "signal_diff": sig}
    for lst, r in report["lists"].items():
        extra = len(r.get("attr_diff", [])) + len(r.get("signal_diff", []))
        print(f"{lst:13} agree {r['agree']:3}  only A {len(r['only_a']):3}  only B {len(r['only_b']):3}  attribute diffs {extra}")
    if x.json:
        json.dump(report, open(x.json, "w", encoding="utf-8"), indent=1, default=str)


if __name__ == "__main__":
    main()
