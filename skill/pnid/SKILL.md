---
name: pnid
description: Read P&ID drawings (PDF, digital or scanned) into a checked plant model and a PLC starter kit - I/O list, TIA Portal and Studio 5000 tag imports, and a draft control description. Use when the user gives P&ID or PFD drawings and wants instruments, equipment, connections, an I/O list, PLC tags or a control description.
---

# P&ID reader and PLC starter kit

You turn P&ID sheets into `plant.json` plus the documents an automation engineer builds first. The method: **geometry proposes, you read, geometry checks.** Scripts find every symbol, text line and signal line the PDF gives exactly and cut them into numbered crops. You read the crops and the marked tiles. Scripts then assemble, trace signal lines and check.

Scripts live in this skill's `scripts/` folder. Run them with the Python the user has (3.10+). Packages: `pymupdf pillow numpy opencv-python-headless openpyxl`. If one is missing, ask before installing.

Work in a folder `work/<set>/` next to the user's PDF; results go to `out/<set>/`.

## 1. Prepare each sheet

Find the P&ID pages (ask if unclear). For each page:

```
python <skill>/scripts/prepare.py drawing.pdf --page 16 --out work/<set>/S1
```

It prints the page type (`vector_text`, `vector_outlined`, `scan`) and writes in the work folder:
- `sheet_instruments_*.png`: numbered crops `#I1…` of every instrument symbol and stacked tag.
- `sheet_labels_*.png`: numbered crops `#T1…` of text the PDF does not carry as text, and `#N1…` lane names.
- `overview.png` and `tile_r*c*.png`: the drawing with instrument marks (red), label marks (blue), lanes (green), symbol marks `S…` (purple: valves, pumps, inline elements, connector shapes) and frame marks `F…` (orange: tanks, basins, large outlines).
- `candidates.json`: positions and any text already known exactly.

## 2. Read, then write `readings.json`

Open every `sheet_instruments_*.png`, every `sheet_labels_*.png`, then the overview and every tile. Read carefully: a wrong tag is worse than a missing one. Write `work/<set>/S1/readings.json`:

```json
{
  "instruments": {
    "I1": {"letters": "LSL", "number": "120102", "is_instrument": true, "legible": true, "attached_to": "TNK-120100"},
    "I9": {"letters": "DI", "number": "", "io_type": "DI"},
    "I12": {"is_instrument": false, "text": "PMP-120111"}
  },
  "missed_instruments": [{"letters": "FE", "number": "403", "bbox": [x0, y0, x1, y1], "lane": "field", "attached_to": "..."}],
  "labels": {"T7": "TNK-120100", "T23": "PNL-120100"},
  "marks": {
    "S6": {"tag": "PMP-120111", "kind": "pump"},
    "F3": {"tag": "TNK-120100", "kind": "tank", "label": "WW-01"},
    "S12": {"tag": "FCV-201", "kind": "control_valve", "actuated": true},
    "S20": {"tag": "FE 403", "kind": "inline_instrument"},
    "F1": {"offpage": "DRAIN FROM EQUIPMENT BLDG", "direction": "in"}
  },
  "lanes": {"L1": "SCADA HMI", "L2": "MBR PLC"},
  "equipment": [{"tag": "PMP-120111", "kind": "pump", "label": "", "bbox": [x0, y0, x1, y1]}],
  "valves": [{"tag": "FCV-201", "kind": "control", "actuated": true}],
  "offpage": [{"text": "EQUIP GALLERY PS TO AX-01 REF SHT P201", "direction": "out"}],
  "flow_edges": [{"from": "TNK-120100", "to": "PMP-120111", "direction": "known"}],
  "signal_edges": [],
  "io_points": [],
  "loops": [{"measure": "LIT 162-01", "logic": ["LIC 162-01"], "final": "PMP-162-01"}],
  "notes": ""
}
```

Rules:
- **Instruments:** for each `#I`, the ISA letters (top line) and loop number (bottom line) exactly as drawn. A diamond or box that only says `DI`, `DO`, `AI`, `AO` or `HART` is an I/O marker: give `io_type`, no number. Anything that is not an instrument: `"is_instrument": false`, plus its `text` if it is a tag or label (you may then refer to it by its `#I` id). Field instruments: `attached_to` = the equipment tag, valve tag or line number it measures or acts on (follow its line on the tiles).
- **Missed instruments:** any instrument you see on the tiles without a red mark. Give its box in page points: tile pixel coordinates / zoom 2.2 + the tile's `bbox` origin from `candidates.json`.
- **Labels and lanes:** the text in each `#T` / `#N` crop, joined into one line. Use `""` for crops that are not text. A green lane line `Lk` closes the band above it (from the previous lane line, or the top of the drawing, down to `Lk`): name `Lk` after that band, wherever its name is written (above the line at the left, or inside the band at the right edge). Everything below the last lane is field.
- **Marks (vector sheets):** name every `S`/`F` mark that is tagged process equipment (pump, tank, basin, blower, mixer, package), a tagged or actuated valve, an inline instrument (flow element, meter on the pipe), or an off-page connector (`offpage` text + `direction`). Leave fittings, untagged manual valves, arrows and text pieces unnamed: the pipe tracer passes through them. If equipment has no mark, list it under `equipment` with a `bbox` in page points. The scripts then trace every pipe between named marks from the drawing's own lines.
- **Equipment, valves, off-page connectors:** anything not covered by a mark. Equipment = tagged process equipment and packages. Control panels, MCCs, VFDs and starters are not equipment. Valves = tagged valves and every actuated valve. Off-page = connector text and whether flow goes in or out.
- **Flow edges (be methodical; this is where readers lose most points):** work tile by tile. In each tile, follow every process line (solid, and dashed where the drafter draws air or gas lines dashed) from one end to the other. Write down, per line, the tagged item or off-page connector at each end, passing through untagged fittings, reducers and manual valves, and through tees: a header feeding several units gives one connection per unit (header source to each unit), but units hanging off the same header are not connected to each other. Where a line leaves the tile, note where it exits and pick it up on the neighbouring tile. Keep this working list in `work/<set>/S1/flow_trace.md`, then put the joined connections in `flow_edges` (tags or `#T` ids). On vector sheets the scripts also trace the drawing's own lines and ask you to confirm anything you did not list (step 3).
- **Off-page connectors:** text = the connector id plus its destination, as drawn.
- **Signal edges:** on vector sheets the scripts trace dashed signal lines themselves; add only links they cannot see (solid short links, scans). On scans, list every signal line you can follow.
- **I/O points:** record only what is drawn. Never expand "TYPICAL OF 2" or similar notes into extra rows; mention them in `notes`. Where the I/O type is written next to a symbol (for example `AI` under a PLC-lane symbol) rather than inside its own marker, list each: `{"tag": "FI 1221", "field_tag": "FIT-1221", "signal": "AI", "panel": "LOCAL PLC CONTROL PANEL", "basis": "drawn"}`.
- **Loops:** measurement, logic and final element, only where the drawing shows the chain.
- Unreadable: record what you can read, set `"legible": false`. Never guess a tag.

## 3. Build and check

```
python <skill>/scripts/build.py work/<set>/S1 work/<set>/S2 --out out/<set>
```

It prints counts and writes `out/<set>/plant.json` with `issues`. On vector sheets it may also print pipe connections the drawing's lines show but you did not list, drawn in red in `out/<set>/checks_S1_*.png` (`#C1`, `#C2`…). Look at each and answer in `readings.json`: `"flow_checks": {"C1": "yes", "C2": "no"}` (yes only if the red path is a real process connection between the two named items, not a crossing, a signal line or a vessel wall). Rebuild. For each issue, look again: `python <skill>/scripts/crop.py work/<set>/S1 --bbox x0,y0,x1,y1 --zoom 4` renders any region. Fix `readings.json` and rebuild until the issues are explained.

## 4. Export the PLC starter kit

```
python <skill>/scripts/export.py out/<set>
```

Writes `io_list.csv`, `io_list.xlsx`, `tia_portal_tags.xlsx`, `studio5000_tags.csv`, `control_description.md`, `review.html`, `summary.md`.

## 5. Report

Tell the user: sheets read, counts (equipment, instruments, I/O points per panel and type), what could not be read, and where to check (`review.html`). The control description is a draft from the drawing alone; say so.
