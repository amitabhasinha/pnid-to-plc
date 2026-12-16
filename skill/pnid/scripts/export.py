"""Step 4: the PLC starter kit from plant.json.

Usage: python export.py out/<set>
Writes io_list.csv/.xlsx, tia_portal_tags.xlsx, studio5000_tags.csv,
control_description.md, review.html, summary.md.
"""
import base64
import csv
import io as _io
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pymupdf as fitz
from openpyxl import Workbook

import raster

FIRST = {"A": "Analysis", "B": "Burner", "C": "Conductivity", "D": "Density", "E": "Voltage", "F": "Flow",
         "H": "Hand", "I": "Current", "J": "Power", "K": "Time", "L": "Level", "M": "Moisture", "P": "Pressure",
         "Q": "Quantity", "R": "Radiation", "S": "Speed", "T": "Temperature", "U": "Multivariable",
         "V": "Vibration", "W": "Weight", "X": "Unclassified", "Y": "Event / state", "Z": "Position"}
READOUT = {"T": "transmitter", "IT": "transmitter", "E": "element", "I": "indicator", "IC": "indicating controller",
           "C": "controller", "SH": "switch high", "SL": "switch low", "SHH": "switch high-high", "SLL": "switch low-low",
           "AH": "alarm high", "AL": "alarm low", "AHH": "alarm high-high", "ALL": "alarm low-low", "A": "alarm",
           "S": "switch", "CV": "control valve", "V": "valve", "Y": "relay / converter", "QI": "totaliser",
           "IR": "indicating recorder", "R": "recorder", "CH": "control high", "CL": "control low"}


def describe(letters):
    L = (letters or "").upper()
    if not L:
        return ""
    return f"{FIRST.get(L[0], L[0])} {READOUT.get(L[1:], L[1:].lower())}".strip()


_used_names = {}


def plc_name(tag, signal=""):
    """PLC-safe, unique tag name. Drawings sometimes reuse a tag: add the signal type, then a counter."""
    n = re.sub(r"[^A-Za-z0-9]+", "_", tag or "").strip("_") or "TAG"
    n = ("T_" + n) if n[:1].isdigit() else n
    if n in _used_names and signal:
        n = f"{n}_{signal}"
    base, k = n, 2
    while n in _used_names:
        n = f"{base}_{k}"
        k += 1
    _used_names[n] = tag
    return n


def main():
    out = sys.argv[1]
    plant = json.load(open(os.path.join(out, "plant.json"), encoding="utf-8"))
    rows = []
    for sh in plant["sheets"]:
        ins_by = {re.sub(r"[^A-Z0-9]", "", i["tag"].upper()): i for i in sh["instruments"]}
        for r in sh["io_points"]:
            key = re.sub(r"[^A-Z0-9]", "", (r.get("field_tag") or r["tag"]).upper())
            ins = ins_by.get(key) or ins_by.get(re.sub(r"[^A-Z0-9]", "", r["tag"].upper())) or {}
            rows.append({"tag": r["tag"], "field_tag": r.get("field_tag") or "", "description": describe(ins.get("letters") or r["tag"].split()[0]),
                         "signal": r["signal"], "panel": r.get("panel") or "", "equipment": ins.get("attached_to") or "",
                         "basis": r.get("basis", ""), "sheet": os.path.basename(sh["sheet"]["file"]) + f" p{sh['sheet']['page']}",
                         "check": "" if ins.get("legible", True) else "tag partly illegible"})
    cols = ["tag", "field_tag", "description", "signal", "panel", "equipment", "basis", "sheet", "check"]
    csv_path = os.path.join(out, "io_list.csv")
    with open(csv_path, "w", encoding="utf-8", newline="") as fh:
        table = csv.writer(fh)
        table.writerow(cols)
        table.writerows([[r[c] for c in cols] for r in rows])
    wb = Workbook()
    ws = wb.active
    ws.title = "IO list"
    ws.append(cols)
    for r in rows:
        ws.append([r[c] for c in cols])
    wb.save(os.path.join(out, "io_list.xlsx"))

    # TIA Portal PLC tag table (import layout). Addresses are placeholders by type.
    wb = Workbook()
    ws = wb.active
    ws.title = "PLC Tags"
    ws.append(["Name", "Path", "Data Type", "Logical Address", "Comment", "Hmi Visible", "Hmi Accessible", "Hmi Writeable", "Typeobject ID", "Version ID"])
    nxt = {"DI": [0, 0], "DO": [0, 0], "AI": 64, "AO": 64}
    for r in rows:
        s = r["signal"]
        if s in ("DI", "DO"):
            byte, bit = nxt[s]
            addr = f"%{'I' if s == 'DI' else 'Q'}{byte}.{bit}"
            bit += 1
            if bit == 8:
                byte, bit = byte + 1, 0
            nxt[s] = [byte, bit]
            dtype = "Bool"
        elif s in ("AI", "AO"):
            addr = f"%{'IW' if s == 'AI' else 'QW'}{nxt[s]}"
            nxt[s] += 2
            dtype = "Int"
        else:
            continue
        ws.append([plc_name(r["field_tag"] or r["tag"], s), "P&ID import", dtype, addr,
                   f"{r['description']} ({r['tag']}) - placeholder address, assign per hardware config", "True", "True", "True", "", ""])
    wb.save(os.path.join(out, "tia_portal_tags.xlsx"))

    # Studio 5000 controller tags (CSV import layout)
    _used_names.clear()
    with open(os.path.join(out, "studio5000_tags.csv"), "w", newline="", encoding="utf-8") as f:
        f.write('remark,"CSV-Import-Export"\n')
        f.write(f'remark,"Date = {date.today().isoformat()}"\n')
        f.write('remark,"Generated from P&ID drawings - review before import"\n')
        f.write("0.3\n")
        w = csv.writer(f)
        w.writerow(["TYPE", "SCOPE", "NAME", "DESCRIPTION", "DATATYPE", "SPECIFIER", "ATTRIBUTES"])
        for r in rows:
            s = r["signal"]
            if s not in ("DI", "DO", "AI", "AO"):
                continue
            dt, attr = ("BOOL", "(RADIX := Decimal, Constant := false, ExternalAccess := Read/Write)") if s in ("DI", "DO") \
                else ("REAL", "(RADIX := Float, Constant := false, ExternalAccess := Read/Write)")
            w.writerow(["TAG", "", plc_name(r["field_tag"] or r["tag"], s), f"{r['description']} ({r['tag']}, {s})", dt, "", attr])

    # control description (draft)
    md = ["# Control description (DRAFT)", "",
          "Written from the P&ID drawings alone. Setpoints, sequences, interlock logic and alarm limits are not on a P&ID: complete them with the process engineer.", ""]
    for sh in plant["sheets"]:
        md.append(f"## {os.path.basename(sh['sheet']['file'])}, page {sh['sheet']['page']}")
        by_eq = defaultdict(list)
        for i in sh["instruments"]:
            by_eq[i.get("attached_to") or "(not attached)"].append(i)
        for e in sh["equipment"]:
            md.append(f"\n### {e.get('tag')} ({e.get('kind', '')}) {e.get('label') or ''}".rstrip())
            for i in by_eq.pop(e.get("tag"), []):
                md.append(f"- {i['tag']}: {describe(i['letters'])}")
        for eq, lst in by_eq.items():
            md.append(f"\n### Instruments on {eq}")
            for i in lst:
                md.append(f"- {i['tag']}: {describe(i['letters'])} ({i['lane']})")
        if sh["loops"]:
            md.append("\n### Control loops")
            for l in sh["loops"]:
                md.append(f"- {l.get('measure')} -> {', '.join(l.get('logic') or [])} -> {l.get('final')}")
        alarms = [i for i in sh["instruments"] if re.search(r"A(H|L|HH|LL)?$", i["letters"] or "") and len(i["letters"]) > 1]
        if alarms:
            md.append("\n### Alarms shown")
            for i in alarms:
                md.append(f"- {i['tag']}: {describe(i['letters'])}")
        md.append("\n### Open questions")
        md.append("- Setpoints, ranges and alarm limits for every analog signal.")
        md.append("- Start/stop and duty/standby sequences for motors.")
        md.append("")
    open(os.path.join(out, "control_description.md"), "w", encoding="utf-8").write("\n".join(md))

    # review page: every instrument with its crop
    html = ["<html><head><meta charset='utf-8'><title>P&ID review</title><style>body{font-family:Arial;margin:20px}"
            "td{border-bottom:1px solid #ddd;padding:4px;vertical-align:middle}img{max-height:90px}</style></head><body>",
            "<h1>Review: every item next to where it was found</h1>"]
    for sh in plant["sheets"]:
        page = fitz.open(sh["sheet"]["file"])[sh["sheet"]["page"] - 1]
        rs = raster.load(page) if sh["sheet"]["page_type"] == "scan" else None
        html.append(f"<h2>{os.path.basename(sh['sheet']['file'])} p{sh['sheet']['page']}</h2><table>")
        html.append("<tr><th>Tag</th><th>Lane</th><th>Attached to</th><th>Read by</th><th>Drawing</th></tr>")
        items = sorted(sh["instruments"], key=lambda i: (i.get("legible", True), i["tag"]))
        for i in items:
            x0, y0, x1, y1 = i["bbox"]
            pad = 0.3 * max(x1 - x0, y1 - y0) + 4
            buf = _io.BytesIO()
            raster.crop(page, [x0 - pad, y0 - pad, x1 + pad, y1 + pad], 3, rs).save(buf, "PNG")
            b64 = base64.b64encode(buf.getvalue()).decode()
            flag = "" if i.get("legible", True) else " &#9888;"
            html.append(f"<tr><td>{i['tag']}{flag}</td><td>{i['lane']}</td><td>{i.get('attached_to') or ''}</td><td>{i['read_by']}</td>"
                        f"<td><img src='data:image/png;base64,{b64}'></td></tr>")
        html.append("</table>")
    html.append("</body></html>")
    open(os.path.join(out, "review.html"), "w", encoding="utf-8").write("\n".join(html))

    # summary
    s = ["# Summary", ""]
    for sh in plant["sheets"]:
        c = Counter(r["signal"] for r in sh["io_points"])
        s.append(f"- {os.path.basename(sh['sheet']['file'])} p{sh['sheet']['page']} ({sh['sheet']['page_type']}): "
                 f"{len(sh['equipment'])} equipment, {len(sh['instruments'])} instruments, {len(sh['signal_edges'])} signal links, "
                 f"I/O {dict(c)}, {len(sh['issues'])} open issues")
    open(os.path.join(out, "summary.md"), "w", encoding="utf-8").write("\n".join(s) + "\n")
    print(f"{len(rows)} I/O rows; wrote io_list, tia_portal_tags.xlsx, studio5000_tags.csv, control_description.md, review.html, summary.md")


if __name__ == "__main__":
    main()
