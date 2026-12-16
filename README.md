# Can Claude read a P&ID?

A Claude Code skill that turns P&ID drawings (PDF, digital or scanned) into a knowledge graph of the plant, then drafts the first documents an automation engineer builds: a PLC I/O list, tag import files for Siemens TIA Portal and Rockwell Studio 5000, and a draft control description.

It was tested on four drawings it had never seen, from a mine water treatment plant. It read every instrument tag. It found only one signal link in six.

## Result

Four P&ID sheets, three runs each (12 runs), scored against answer sheets that were frozen before the first run.

| What it reads | F1 | Precision | Recall | Range over the 3 runs | Sheets |
|---|---|---|---|---|---|
| Instrument tags | **1.00** | 1.00 | 1.00 | 1.00 | R1-R4 |
| Off-page connectors | **0.95** | 0.90 | 1.00 | 0.92-1.00 | R1-R4 |
| Equipment | **0.91** | 0.84 | 0.99 | 0.90-0.93 | R1-R4 |
| Pipe connections | 0.67 | 0.62 | 0.72 | 0.65-0.71 | R1-R4 |
| Signal links | 0.25 | 0.48 | 0.17 | 0.13-0.41 | R1-R4 |
| Control loops | 0.71 | 0.75 | 0.67 | 0.00-1.00 | R3 (6 loops) |
| PLC I/O points | 0.37 | 0.45 | 0.32 | 0.00-0.52 | R2, R4 (control panels drawn) |

Time per sheet: 5.8 minutes on average (3.0 to 9.4). Cost per sheet: $1.42 on average. Model: Claude Opus 5.5 (`claude-opus-5-5`) through Claude Code.

In plain words:
- **The text is solved.** Every instrument tag, almost every off-page connector and every piece of equipment was found. Equipment precision is lower because it also lists lakes, ponds and the open pit as equipment.
- **Pipes are mostly right.** It found 72% of the pipe connections; 38% of the ones it reported were wrong.
- **Signal links are where it breaks.** These drawings tie a hand switch to its motor with a short plain line, and route signals through small untagged "interconnect" diamonds. The skill follows dashed signal lines; it reads neither of those well. On sheet R3 it linked a row of four mixer start buttons to each other and found 0 of 41 signal links.
- **The I/O list follows the signal links.** On the two sheets that draw control panels, 2 of 6 runs produced no I/O rows at all; the other 4 scored 0.49 to 0.52. On development drawings that mark each I/O point with a DI/DO/AI/AO symbol the list came out nearly complete, but those drawings were seen during development, so they are not counted here.
- **Loops:** one sheet, six loops, and the score swings from 0 to 1 between runs. Too few to claim anything.

Run `python evaluate.py` in `evaluation/` to reproduce the table from the files in this repo.

## The test sheets

All four P&ID pages of the Ruttan Mine Site Remediation water treatment plant drawings, filed with the Manitoba environmental registry (file 294.30): [20250618_letter.pdf](https://gov.mb.ca/sd/eal/registries/294.30/20250618_letter.pdf), sha256 `fd2aa661cccfb92a05a82232f773f8d92be033e83e47e5bb6da14fa73a7a183c`. The drawings belong to their authors and are not included here; download them from the registry.

| Sheet | PDF page | Drawing | Format |
|---|---|---|---|
| R1 | 50 | M701 water treatment plant, as-built 2023 | Vector, text layer, 24x36 |
| R2 | 51 | M702 pumping stations, as-built 2023 | Vector, text layer, 24x36, control panels |
| R3 | 62 | M772 water treatment plant, 2014 tender (an earlier, different design) | Vector, no text layer, letter size, tiny lettering |
| R4 | 63 | M773 pumping stations, 2014 tender | Vector, no text layer, letter size, control panels |

## What it makes

For each set of sheets, in `out/<set>/`:
- `plant.json`: the knowledge graph. Nodes: equipment, instruments, valves, off-page connectors. Links: pipe and signal connections, plus loops. Every node keeps its place on the sheet.
- `io_list.csv` and `io_list.xlsx`: one row per I/O point, with signal type and panel.
- `tia_portal_tags.xlsx` and `studio5000_tags.csv`: tag tables ready to import (addresses are placeholders to assign).
- `control_description.md`: a draft, marked as a draft.
- `review.html`: every reading next to its crop of the drawing, for a human check.

An example set from one run is in [examples/R2_run3](examples/R2_run3) (text files only; the review page holds drawing crops and is left out).

## How it works

Geometry proposes, Claude reads, geometry checks.

1. A script reads the PDF's vector geometry (or the scan's pixels): instrument bubbles, text lines, symbol outlines, dashed signal lines and the lanes of the drawing. It cuts them into numbered crops and marked tiles.
2. Claude reads the crops and tiles and writes down every tag, symbol and connector, and traces the pipes tile by tile.
3. Scripts assemble the knowledge graph, trace signal lines through the geometry, propose pipe connections Claude did not list (Claude confirms or rejects each one on a crop), and write the exports.

Scripts are in [skill/pnid/scripts](skill/pnid/scripts); the instructions Claude follows are in [skill/pnid/SKILL.md](skill/pnid/SKILL.md).

## How it was tested

1. **Unseen sheets.** The skill was frozen (`skill/MANIFEST.sha256`) before the test file was downloaded. All four P&ID pages in the file were used, so there was no choice of sheets.
2. **Answer sheets first.** Two separate Claude sessions keyed each sheet blind, following [answer_key_spec.md](evaluation/answer_key_spec.md). Their keys are in `evaluation/keys/blind_readers/`, their differences in `.../diff/`. Before adjudication they agreed on every scored item on R2, on everything but 4 pipe links on R4, and on every item on R1 and R3, differing only in how a few spec rules applied. The adjudicated keys record each decision in their `adjudication` field ([tools/adjudicate_heldout.py](evaluation/tools/adjudicate_heldout.py)) and were frozen by hash ([FROZEN_keys_R1-R4.sha256](evaluation/keys/FROZEN_keys_R1-R4.sha256)) before any run output was opened.
3. **Isolated runs.** Each run was a fresh headless Claude Code session in an empty project with only this skill installed, no other skills, no MCP servers, no web, no package installs, and the prompt `Read the P&ID in R<n>.pdf (page 1) and produce the I/O list and PLC starter kit.` Three runs per sheet; every run is scored, none dropped. One run was interrupted by a restart of the host app and rerun from scratch.
4. **Scoring.** [score.py](evaluation/score.py): precision, recall and F1 per list on normalised tags; edges matched as unordered pairs; edges the two readers disagreed on are optional (no credit lost if missed, none gained if found). One scorer fix was made during the test: when a sheet has two connectors with the same label (two "TREATED WATER" arrows), each predicted connector can now match one of them; before, only the first could. With the old rule, pipe connections score 0.53 and off-page connectors 0.77; nothing else changes.

## Limits

1. Signal links, as above: plain association lines and interconnect diamonds are missed.
2. The I/O list depends on those links. Treat it as a draft to check, never as the wired truth.
3. Four sheets from one plant, drawn by one consultant. Other drafting styles will score differently.
4. The answer sheets were made by Claude, the same model family the skill runs on. Two blind readers reduce shared blind spots; they do not remove them. Corrections to the keys are welcome as issues.
5. The test sheets are clean CAD files. Many plants still run on scanned, red-lined as-builts; the skill reads scans, but they are not part of this score.
6. The answer key rule maps hand switches (HS) to DO; both readers noted that a hand switch wired into a panel is physically an input.

## Use it

Copy `skill/pnid` into `.claude/skills/` in your project (or `~/.claude/skills/`), install `pymupdf pillow numpy opencv-python-headless openpyxl` for Python 3.10+, and ask Claude Code:

```
Read the P&ID in drawing.pdf (page 1) and produce the I/O list and PLC starter kit.
```

## What is in the repo

| Path | What |
|---|---|
| `skill/pnid/` | The skill, exactly as tested (hashes in `skill/MANIFEST.sha256`; check with `cd skill && sha256sum -c MANIFEST.sha256`) |
| `evaluation/answer_key_spec.md` | What a key records and how it is scored |
| `evaluation/keys/` | Frozen keys R1-R4, the two blind readers' keys and their differences |
| `evaluation/results/` | All 12 runs: output, score and run metadata (time, cost, tokens) |
| `evaluation/score.py`, `evaluate.py` | Scorer and the pooled table |
| `examples/R2_run3/` | One run's I/O list, tag imports and control description |

## Credits and disclosure

Built with Claude Code. Uses [PyMuPDF](https://github.com/pymupdf/PyMuPDF) (AGPL-3.0 or commercial licence, installed by you, not bundled), [OpenCV](https://opencv.org/), [NumPy](https://numpy.org/), [Pillow](https://python-pillow.org/) and [openpyxl](https://openpyxl.readthedocs.io/). Developed on other public P&IDs (US EPA Pahala WWTP design/build drawings, Town of Virden WWTF P&I drawings, the DEXPI 2.0.1 reference P&ID), none of which is part of the score.

MIT licence (see [LICENSE](LICENSE)) for the code and the answer keys in this repo.
