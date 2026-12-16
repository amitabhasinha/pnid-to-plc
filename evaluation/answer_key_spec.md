# Answer key specification (v1, frozen 2026-12-15)

One JSON file per test sheet: `keys/<sheet_id>.json`. The key records what a careful engineer reads on the drawing. It is tool-agnostic: any P&ID reader is scored by mapping its output to these lists.

## Scope rules

- Record only what is drawn on this sheet. Do not infer equipment from other sheets.
- Ignore the title block, revision block, notes, legends and the border grid.
- Untagged items (most manual valves, fittings, reducers) are not keyed, except where a rule below says so.
- When text is unreadable, record what is readable and set `"legible": false`. Never guess.

## Tag normalisation (used by the scorer, not by the key writer)

Upper case, remove spaces, hyphens, dots, slashes and line breaks. `LIT 402-001` → `LIT402001`. The key writer records the tag exactly as drawn, with a single space where the drawing has a line break inside a bubble.

## Lists

### `equipment`
Every tagged piece of process equipment or package drawn on the sheet: tanks, basins, pumps, blowers, mixers, screens, filters, compressors, heat exchangers, generators, vendor packages.

```json
{"tag": "TK-162-01", "kind": "tank", "label": "SODIUM HYDROXIDE", "legible": true}
```
`kind` ∈ tank, basin, pump, blower, mixer, screen, filter, compressor, heat_exchanger, generator, package, membrane, other.

### `instruments`
Every instrument bubble (circle, circle in a square, diamond in a square, hexagon) and every inline instrument with a tag, including software functions shown in a SCADA/HMI or PLC lane.

```json
{"tag": "LIT 162-01", "letters": "LIT", "loop": "162-01",
 "lane": "field", "attached_to": "TK-162-01", "legible": true}
```
- `letters`: the ISA-5.1 function letters as drawn (first line of the bubble).
- `loop`: the loop number as drawn (second line).
- `lane`: where the bubble sits. `field` for bubbles on the process; otherwise the name of the horizontal lane or panel it sits in, copied as drawn (e.g. `SCADA HMI`, `MBR PLC`, `MCC`, `REMOTE I/O CABINET 2`, `PANEL 2A`, `LOCAL PANEL`). Use `unknown` if not determinable.
- `attached_to`: for field instruments only, the tag of the equipment, valve or line the instrument measures or acts on. Use a line number if the instrument sits on a pipe with a visible line number, `null` if none can be determined. For lane bubbles use `null`.

### `valves`
Only tagged valves and every actuated valve (control valve, motor-operated, solenoid), tagged or not. Untagged actuated valves get the tag `null` and a `near` field with the tag of the closest equipment.

```json
{"tag": "FCV-201-01", "kind": "control", "actuated": true, "near": null}
```
`kind` ∈ control, on_off, manual, check, relief, pressure_regulating, other.

### `offpage`
Every off-page or off-sheet connector: the text inside and the destination as drawn.

```json
{"text": "FROM P-206", "direction": "in"}
```

### `flow_edges`
Directed process connections between keyed items (equipment, keyed valves, inline instruments, off-page connectors), following the solid process lines and skipping untagged fittings and manual valves. One edge per pair, direction of flow where drawn (arrow or obvious equipment logic), else `"direction": "unknown"`.

```json
{"from": "TK-162-01", "to": "PMP-162-01", "direction": "known"}
```
Off-page connectors are referenced by their text (`"FROM P-206"`).

### `signal_edges`
Every drawn signal line (dashed, dash-dot, or line with slashes) between two keyed items: instrument to instrument, instrument to valve or equipment, instrument to lane bubble.

```json
{"from": "LIT 162-01", "to": "LI 162-01"}
```

### `loops`
Control loops that can be traced on the sheet: a measurement, the function that acts on it, and the final element (valve, pump, VFD).

```json
{"measure": "LIT 162-01", "logic": ["LIC 162-01"], "final": "PMP-162-01"}
```

### `io_points` (for the PLC starter-kit layer)
One row per signal that crosses into a PLC or remote I/O lane. Signal type follows ISA function letters and what is drawn:
- transmitters (`*T`, `*IT`) → `AI`
- switches (`*S*`, `*SH`, `*SL`), run/fault/position status (`YI`, `ZS*`, `*A` from a field device) → `DI`
- commands (start/stop, open/close, `HS`, `YC`, solenoids) → `DO`
- speed or position setpoints to a drive or valve (`SC`, `*Y` to an analog final element) → `AO`
- networked signals (drawn as a comm/data link) → `COMM`

```json
{"tag": "LIT 162-01", "signal": "AI", "panel": "MBR PLC", "basis": "drawn"}
```
`basis` = `drawn` if the signal type is written on the drawing, `isa_rule` if derived from the rules above.

## Locations (for the second reader, not scored)

Every item in `equipment`, `instruments`, `valves` and `offpage` carries `"bbox": [x0, y0, x1, y1]`: its box in points on the page as displayed (after rotation), origin top-left, i.e. pixel coordinates of a render at zoom 1. The review packet for the human checker is cut from these boxes.

## File layout

```json
{
  "sheet_id": "T1",
  "drawing": "P-207",
  "keyed_by": "...",
  "checked_by": null,
  "equipment": [], "instruments": [], "valves": [], "offpage": [],
  "flow_edges": [], "signal_edges": [], "loops": [], "io_points": [],
  "notes": "free text: anything ambiguous and how it was decided"
}
```

## Scoring (for reference)

Per list: precision, recall, F1 on normalised tags (edges: on normalised endpoint pairs, direction counted only where the key says `known`). Instruments also score `attached_to` and `lane` accuracy on matched items. I/O points score tag + signal type.
