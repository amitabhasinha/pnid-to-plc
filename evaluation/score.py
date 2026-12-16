"""Score a P&ID reader's output against an answer key (see answer_key_spec.md).

Both files use the answer-key layout. Readers with their own output format are first
converted by an adapter (benchmark/adapters/), which must not use the key.

Usage: python score.py keys/T1.json predictions/T1.json [--json out.json]
"""
import argparse
import json
import re

LISTS = ["equipment", "instruments", "valves", "offpage", "flow_edges", "signal_edges", "loops", "io_points"]


def norm(tag):
    return re.sub(r"[^A-Z0-9]", "", str(tag or "").upper())


def prf(tp, n_pred, n_key):
    """Precision, recall and their harmonic mean for one list."""
    precision = (tp / n_pred) if n_pred else float(n_key == 0)
    recall = (tp / n_key) if n_key else 1.0
    hmean = 0.0 if precision + recall == 0 else 2 / (1 / precision + 1 / recall) if precision and recall else 0.0
    return dict(precision=round(precision, 3), recall=round(recall, 3), f1=round(hmean, 3), tp=tp, pred=n_pred, key=n_key)


def tag_set(items, legible_only=False):
    out = {}
    for it in items:
        if it.get("tag") is None:
            continue
        if legible_only and it.get("legible") is False:
            continue
        out[norm(it["tag"])] = it
    return out


def _near(a, b):
    """True when two tags differ by at most one inserted, deleted or changed character."""
    if abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    return a[i + 1:] == b[i + 1:] or a[i:] == b[i + 1:] or a[i + 1:] == b[i:]


def score_tags(key_items, pred_items):
    key = tag_set(key_items, legible_only=True)
    illegible = set(tag_set([k for k in key_items if k.get("legible") is False]))
    pred = {t: v for t, v in tag_set(pred_items).items() if not any(t == u or _near(t, u) for u in illegible)}
    tp = len(set(key) & set(pred))
    return prf(tp, len(pred), len(key)), key, pred


def pair(a, b):
    return tuple(sorted((norm(a), norm(b))))


def score_edges(key_edges, pred_edges):
    """Optional key edges (judgement calls) earn credit when found and cost nothing when missed."""
    k = {pair(e["from"], e["to"]) for e in key_edges if e.get("from") and e.get("to") and not e.get("optional")}
    opt = {pair(e["from"], e["to"]) for e in key_edges if e.get("from") and e.get("to") and e.get("optional")}
    p = {pair(e["from"], e["to"]) for e in pred_edges if e.get("from") and e.get("to")} - opt
    res = prf(len(k & p), len(p), len(k))
    known = {(norm(e["from"]), norm(e["to"])) for e in key_edges if e.get("direction") == "known" and not e.get("optional")}
    if known:
        pd = {(norm(e["from"]), norm(e["to"])) for e in pred_edges}
        matched = [d for d in known if pair(*d) in p]
        res["direction_accuracy"] = round(sum(1 for d in matched if d in pd) / len(matched), 3) if matched else None
    return res


def score_offpage(key_items, pred_items):
    k_text = [norm(i.get("text")) for i in key_items if i.get("text")]
    p_text = [norm(i.get("text")) for i in pred_items if i.get("text")]
    if k_text:
        tp = sum(1 for t in set(k_text) if t in set(p_text))
        return prf(tp, len(set(p_text)), len(set(k_text)))
    # key has no text: match by direction counts
    tp = 0
    for d in ("in", "out"):
        tp += min(sum(1 for i in key_items if i.get("direction") == d), sum(1 for i in pred_items if i.get("direction") == d))
    return prf(tp, len(pred_items), len(key_items))


def score_loops(key_loops, pred_loops):
    def members(l):
        return {norm(l.get("measure"))} | {norm(x) for x in (l.get("logic") or [])}
    used, tp = set(), 0
    for kl in key_loops:
        for i, pl in enumerate(pred_loops):
            if i in used:
                continue
            finals = {norm(kl.get("final"))} | {norm(f) for f in kl.get("final_alt") or []}
            if norm(pl.get("final")) in finals and members(kl) & members(pl):
                used.add(i)
                tp += 1
                break
    return prf(tp, len(pred_loops), len(key_loops))


def apply_aliases(key, pred):
    """Equipment drawn with two tags (alt_tags in the key): map any alias in the prediction to the key's tag."""
    alias = {}
    for e in key.get("equipment", []):
        for a in e.get("alt_tags") or []:
            alias[norm(a)] = e["tag"]
    # off-page connectors: the same connector is written in different words and orders
    # ("AAS1 D-013" / "AAS1 D-013 FROM BLOWER ROOM" / "FROM BLOWER ROOM D-013"). Match one to one by
    # containment first, then by shared words (at least half of the shorter text's words).
    def words(t):
        return set(re.findall(r"[A-Z0-9]+", str(t or "").upper()))
    # A key text drawn on N connectors (e.g. two "TREATED WATER" arrows on different lines) can absorb
    # up to N predicted texts, so a reader that tells the two apart by line number is not penalised (v2, 2026-12-16).
    ktexts = [o["text"] for o in key.get("offpage", []) if o.get("text")]
    cap = {}
    for x in ktexts:
        cap[norm(x)] = cap.get(norm(x), 0) + 1
    used_cap = {}

    def full(n):
        return used_cap.get(n, 0) >= cap.get(n, 0)

    class _Taken:
        def __contains__(self, n):
            return full(n)

        def add(self, n):
            used_cap[n] = used_cap.get(n, 0) + 1
    taken = _Taken()
    for o in pred.get("offpage", []):
        t = norm(o.get("text"))
        if not t or t in cap:
            taken.add(t)
            continue
        best, score_ = None, 0.0
        for x in ktexts:
            if norm(x) in taken:
                continue
            if len(t) >= 3 and len(norm(x)) >= 3 and (norm(x) in t or t in norm(x)):
                best, score_ = x, 2.0
                break
            wa, wb = words(o.get("text")), words(x)
            if wa and wb:
                j = len(wa & wb) / min(len(wa), len(wb))
                if j > score_:
                    best, score_ = x, j
        if best is not None and score_ >= 0.5:
            alias[t] = best
            taken.add(norm(best))
    if not alias:
        return pred
    def fix(v):
        return alias.get(norm(v), v) if isinstance(v, str) else v
    pred = json.loads(json.dumps(pred))
    for e in pred.get("equipment", []):
        e["tag"] = fix(e.get("tag"))
    for o in pred.get("offpage", []):
        o["text"] = fix(o.get("text"))
    for i in pred.get("instruments", []):
        i["attached_to"] = fix(i.get("attached_to"))
    for lst in ("flow_edges", "signal_edges"):
        for e in pred.get(lst, []):
            e["from"], e["to"] = fix(e.get("from")), fix(e.get("to"))
    for l in pred.get("loops", []):
        l["final"] = fix(l.get("final"))
    return pred


def score(key, pred):
    pred = apply_aliases(key, pred)
    out = {}
    out["equipment"], _, _ = score_tags(key["equipment"], pred.get("equipment", []))
    res, k_ins, p_ins = score_tags(key["instruments"], pred.get("instruments", []))
    matched = set(k_ins) & set(p_ins)
    att = [t for t in matched if k_ins[t].get("attached_to")]
    if att:
        res["attached_to_accuracy"] = round(sum(1 for t in att if norm(p_ins[t].get("attached_to")) in
                                                {norm(k_ins[t]["attached_to"])} | {norm(x) for x in k_ins[t].get("attached_alt") or []}) / len(att), 3)
    if matched:
        def is_field(x):
            return norm(x) == "FIELD"
        res["lane_field_accuracy"] = round(sum(1 for t in matched if is_field(k_ins[t].get("lane")) == is_field(p_ins[t].get("lane"))) / len(matched), 3)
        named = [t for t in matched if not is_field(k_ins[t].get("lane")) and norm(k_ins[t].get("lane")) not in ("", "UNKNOWN")]
        if named:
            res["lane_name_accuracy"] = round(sum(1 for t in named if norm(k_ins[t]["lane"]) == norm(p_ins[t].get("lane"))) / len(named), 3)
    out["instruments"] = res
    out["valves"], _, _ = score_tags([v for v in key["valves"] if v.get("tag")], [v for v in pred.get("valves", []) if v.get("tag")])
    out["offpage"] = score_offpage(key["offpage"], pred.get("offpage", []))
    out["flow_edges"] = score_edges(key["flow_edges"], pred.get("flow_edges", []))
    out["signal_edges"] = score_edges(key["signal_edges"], pred.get("signal_edges", []))
    out["loops"] = score_loops(key["loops"], pred.get("loops", []))
    # an I/O row may be named by its HMI/SCADA tag, the wired field device (field_tag) or its lane symbol (lane_tag).
    # Drawings reuse tags (e.g. "typical of 2"), so rows are matched as a list: tag + signal first, then tag only.
    def names(r):
        return {norm(r.get("tag")), norm(r.get("field_tag")), norm(r.get("lane_tag"))} - {""}
    k_rows = key.get("io_points", [])
    p_list = list(pred.get("io_points", []))
    p_rows = p_list
    pairs, used, done = [], set(), set()
    def panels(r):
        return {norm(r.get("panel"))} | {norm(x) for x in r.get("panel_alt") or []}
    for same_signal, same_panel in ((True, True), (True, False), (False, False)):
        for ki, kr in enumerate(k_rows):
            if ki in done:
                continue
            for pi, pr in enumerate(p_list):
                if pi in used or not (names(kr) & names(pr)):
                    continue
                if same_signal and kr.get("signal") != pr.get("signal"):
                    continue
                if same_panel and norm(pr.get("panel")) not in panels(kr):
                    continue
                used.add(pi)
                done.add(ki)
                pairs.append((kr, pr))
                break
    res = prf(len(pairs), len(p_rows), len(k_rows))
    if pairs:
        res["signal_type_accuracy"] = round(sum(1 for k, p in pairs if k.get("signal") == p.get("signal")) / len(pairs), 3)
        res["panel_accuracy"] = round(sum(1 for k, p in pairs if norm(p.get("panel")) in {norm(k.get("panel"))} | {norm(x) for x in k.get("panel_alt") or []}) / len(pairs), 3)
    out["io_points"] = res
    scored = [l for l in LISTS if out[l]["key"] > 0]
    out["macro_f1"] = round(sum(out[l]["f1"] for l in scored) / len(scored), 3) if scored else None
    out["scored_lists"] = scored
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("key")
    ap.add_argument("pred")
    ap.add_argument("--json")
    a = ap.parse_args()
    key = json.load(open(a.key, encoding="utf-8"))
    pred = json.load(open(a.pred, encoding="utf-8"))
    res = score(key, pred)
    for l in LISTS:
        r = res[l]
        extra = {k: v for k, v in r.items() if k not in ("precision", "recall", "f1", "tp", "pred", "key")}
        print(f"{l:13} P {r['precision']:.2f}  R {r['recall']:.2f}  F1 {r['f1']:.2f}  ({r['tp']}/{r['pred']} pred, {r['key']} key) {extra if extra else ''}")
    print("macro F1", res["macro_f1"], "over", res["scored_lists"])
    if a.json:
        json.dump(res, open(a.json, "w"), indent=1)


if __name__ == "__main__":
    main()
