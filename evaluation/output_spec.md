# Output specification (v1, frozen 2026-12-15)

What the skill writes for each drawing set, in `out/<set name>/`.

## 1. `plant.json`: the plant model

```json
{
  "sheets":  [{"id": "S1", "file": "x.pdf", "page": 16, "drawing": "P-207", "title": "PH ADJUSTMENT",
               "page_type": "vector_text | vector_outlined | scan", "units": "pt"}],
  "items":   [{"id": "I12", "kind": "equipment | instrument | valve | offpage | line | lane | junction",
               "tag": "LIT 162-01", "class": "transmitter", "letters": "LIT", "loop": "162-01",
               "label": "SODIUM HYDROXIDE", "lane": "field", "attached_to": "I3",
               "sheet": "S1", "bbox": [x0, y0, x1, y1],
               "read_by": "text | geometry | vision | ocr", "confidence": 0.0}],
  "links":   [{"id": "L7", "kind": "process | signal | measures | located_in",
               "from": "I3", "to": "I9", "direction": "known | inferred | unknown",
               "sheet": "S1", "path": [[x, y], [x, y]], "read_by": "geometry | vision"}],
  "loops":   [{"id": "C1", "measure": "I12", "logic": ["I14"], "final": "I9", "basis": "tag | signal_line"}],
  "issues":  [{"severity": "error | warning | note", "item": "I12", "message": "..."}]
}
```

Rules:
- Every item and link carries the sheet and its location, so any answer can be checked on the drawing.
- `read_by` says how it was found. Text layer and geometry are exact; vision and OCR carry a confidence.
- Unreadable text is stored as read, with `"confidence": 0` and an issue. Nothing is guessed.

## 2. `io_list.csv` and `io_list.xlsx`: the PLC starter kit

One row per signal entering a PLC or remote I/O panel.

| Column | Example |
|---|---|
| tag | LIT 162-01 |
| description | Sodium hydroxide tank level |
| signal | AI / AO / DI / DO / COMM |
| panel | MBR PLC |
| device | Level transmitter |
| equipment | TK-162-01 |
| range_or_states | (blank unless drawn) |
| basis | drawn / isa_rule |
| sheet | P-207 |
| check | confidence and any issue |

## 3. PLC tag imports

- `tia_portal_tags.xlsx`: a PLC tag table in the column layout TIA Portal imports (name, data type, address, comment). Addresses are left for the engineer to assign; names follow the tag with separators replaced.
- `studio5000_tags.csv`: controller tags in the CSV layout Studio 5000 Logix Designer imports.
- Data types: AI → Real, AO → Real, DI → Bool, DO → Bool.
Exact column headers are verified against each tool's import format during the build.

## 4. `control_description.md`: draft control description

Per process unit: what is measured, what is controlled and by what, alarms and interlocks visible on the drawing, open questions. Marked DRAFT: written from the drawing alone, to be completed by the engineer.

## 5. `review.html`: one-page review

Every item with a crop of where it was found, so an engineer can check the whole extraction in minutes. Low-confidence items first.

## 6. `summary.md`

Plant overview for an LLM or a person: units, equipment, instruments, loops, I/O counts per panel, open issues.
