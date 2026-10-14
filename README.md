# groundmodel

Ground model and cut & fill engine behind the excavation module. It takes the
JSON payload the Cut & Fill UI produces — optionally with a borehole workbook —
extrapolates the subsurface across the whole parcel from the borehole logs, and
returns the **soil-wise volume of excavation**: block by block on a 1 m grid, and
level by level for the basements defined, with the model exported for Revit.

```
payload.json  ─┐                        ┌─► volumes: per 1 m block, per level, per soil type
               ├─► validate ─► DTM ─────┤
boreholes.xlsx ┘        strata surfaces  ├─► report pack: xlsx · csv · json · png
                        rockhead, water  └─► Revit pack: IFC · points files · LandXML · pyRevit
```

Levels can be measured from the site datum or from the finished road level. Where
a level lands at or above existing ground — B1 on a site with a high road — it is
reported as a platform and contributes no bulk excavation.

## Install

```bash
pip install -e .          # or: pip install numpy scipy pandas matplotlib openpyxl
```

## Quick start

```bash
# write the SITE-A example (same synthetic survey the UI ships as its sample)
python -m groundmodel example --out examples

# full run
python -m groundmodel run examples/site_a_payload.json \
    --boreholes examples/site_a_boreholes.xlsx \
    --out results --cell 1.0
```

```
SITE-A — 3 basement level(s)
  excavation area       62,528.9 m²
  total cut            627,218.7 m³ (in situ)
  bulked for haul      826,080.9 m³
  below water table    256,882.7 m³

  levels against existing ground:
    B1   RL   577.37  mostly excavation (84% of the footprint in cut)
    B2   RL   574.17  full excavation
    B3   RL   570.97  full excavation

  by material:
    Soil                      326,640.5 m³
    Soft rock                 246,664.0 m³
    Hard rock                  16,859.8 m³
    below logged depth         37,054.4 m³

  confidence: high 85% · medium 13% · low 1% of the excavation area
```

### Soil-wise volume, level by level

Two tabs in the workbook carry this, with the same columns: **Volume by level and
soil** is the site roll-up below, and **Volume by block and soil** is every 1 m
block on its own row (193,848 rows on SITE-A: 64,618 blocks × 3 levels), with the
block's coordinates, ground RL, formation RL and dug depth in front of the soil
columns. `--no-block-sheet` leaves the second tab out; `--block-sheet-max-rows`
caps it.

`results/grid/volumes_by_level_and_soil.csv`, summed from the 1 m blocks:

| Level | Formation RL | Soil | Soft rock | Hard rock | Below logged depth | Lift total |
|-------|-------------:|-----:|----------:|----------:|-------------------:|-----------:|
| B1 | 577.37 | 182,436 | 16,820 | 0 | 34,611 | 233,867 |
| B2 | 574.17 | 106,330 | 85,096 | 10 | 1,835 | 193,271 |
| B3 | 570.97 | 37,874 | 144,748 | 16,850 | 608 | 200,080 |
| **TOTAL** | | **326,641** | **246,664** | **16,860** | **37,054** | **627,219** |

Soil types are a fixed list — **Soil · Soft rock · Hard rock** — and a project with no
soil investigation (`soilInvestigation.available: false` in the payload) is calculated
as a single **Earthwork** material over the whole plot, deep enough to cover the
excavation, so nothing lands in "below logged depth".

### When the road level puts B1 at grade

```bash
python -m groundmodel run examples/site_a_payload.json \
    --boreholes examples/site_a_boreholes.xlsx \
    --road-rl 586.0 --level-reference road --out results-road
```

```
  levels against existing ground:
    B1   RL   582.80  mostly at or above ground (62% of the footprint in fill)
    B2   RL   579.60  mostly excavation (61% of the footprint in cut)
    B3   RL   576.40  mostly excavation (95% of the footprint in cut)

  total cut            297,363.9 m³      total fill        1,012.2 m³
```

### Volume by method — what the UI's Process step calls

The Cut & Fill UI keeps the drawing, validation and payload in the browser and
sends only the JSON payload here, so the algorithms never reach the client.

```bash
python -m groundmodel serve --port 8765          # POST /calculate · GET /health · GET /methods
python -m groundmodel calc payload.json --methods average,simpson,surface --spacing 5
```

Three methods, all working from the contours in the payload (no bore data is
needed for any of them — the bore logs only add the split by material):

| method    | what it does |
|-----------|--------------|
| `average` | exact footprint area × mean of the spot depths on a 1 m lattice |
| `simpson` | cut areas on parallel sections at equal spacing, Simpson's rule (1, 4, 2 … 4, 1); the spacing is trimmed so an even number of intervals spans the footprint exactly |
| `surface` | a TIN of the existing ground from the contour vertices against the FRL plane, exact prism volumes, boundary prisms refined to 0.25 m² before clipping |

Each method runs over the excavation boundary (the footprint) and again over the
working area — the excavation boundary pushed **outward** by the working-area setback,
which must stay inside the plot — so the working strip between them (working area −
excavation) is reported on its own. `totalCutM3` is the whole dig, i.e. the working area.

The payload's `project.levelReference` ("road" | "podium") says which entered level the
depths were measured from; `project.datumRL` is that level, `roadRL` / `podiumRL` both
travel through and are echoed in the result (`referenceLevel`, `referenceRL`) and the PDF.

Bore points without a log are ignored with a warning; the strata model is built from the
logged ones. Strata contacts are interpolated as depths below ground and hung from the
DTM, and a class absent in a bore is pinched out to zero thickness there.

Material classes (`config.MATERIAL_CODES`, top-down stack order): `FILL`, `EARTHWORK`,
`SOIL`, `MD_GSS` (Medium dense gravelly sand with silt), `D_GSS` (Dense gravelly sand with
silt), `CWR`, `SOFT_ROCK`, `SDR`, `MWR`, `HARD_ROCK`, `SWR`. `EARTHWORK` is also what the whole
plot is taken as when no soil investigation is used. The full wordings, the short codes, the
A–D placeholders and the usual geotechnical codes all map onto them through `DEFAULT_TYPE_MAP`.

Request body: `{"payload": <UI payload>, "methods": ["average", ...],
"options": {"sectionSpacingM": 5, "sectionAxis": "x"}}`. Responses carry per
method `totalCutM3`, `excavation` / `workingArea` / `workingStrip` blocks each
with `byMaterialM3`, plus `detail` (lattice, stations, triangles) and `notes`.
A 422 returns the validation `blockers`. The stdlib server needs nothing
installed; `pip install groundmodel[api]` adds a FastAPI app
(`uvicorn groundmodel.api:app`) with the same routes. The server allows any
origin, so put it behind your own gateway in production.

### PDF report per method

```bash
python -m groundmodel report payload.json --method simpson        # → <project>_simpson_<stamp>.pdf
```

`POST /report` with `{"payload": …, "method": "average"|"simpson"|"surface", "methods": […]}`
returns the same PDF (matplotlib only, no extra dependency). Title = project · site — method —
date-time stamp. Pages: result + material data, cut-depth plan, method figure, and an appendix
with every input and the whole calculation (lattice statistics, Simpson station table with
weights, TIN prism tallies) for the excavation boundary, the working area and the strip.

### Excavation Volume Report

`POST /report` with `{"payload": …, "method": "simpson", "methods": [...]}` returns the report
for one method. `"format"` chooses the document:

| format | returns | for |
|---|---|---|
| `html` *(default)* | a self-contained HTML document | the styled Excavation Volume Report — open it and print to PDF |
| `pdf` | a plain matplotlib PDF | scripted/batch use where no browser is available |

The HTML report carries its own CSS (nothing is fetched from the network), is laid out for A4 and
raises the print dialog when it opens, so "Save as PDF" writes the file. Its sections are the
hero panel with the headline volume, the meta grid, **01 Result** (six result cards, the material
split, notes and the other methods run on the same input), **A Inputs — calculation values used**
(every value the run consumed, the basement formation levels and the model notes), **B Method**
(the volume formula, the rule in prose, then per footprint the arithmetic box and the detail
table — the full station table with Simpson weights, the mean-thickness table for the average
method or the prism split for the 3D method) and **C Engine settings**. Add `#noprint` to the URL
to open it without the print dialog.

`project.logoSvg` in the payload, when present, replaces the mark in the hero panel.

### Bore-log template

`POST /template/borelogs` with `{"bores": ["BH1", …], "project": "EW-01"}` returns an .xlsx
with the columns `borepointno | from (m) | to (m) | Soil Type`, the drawing's bore numbers
pre-filled, and dropdowns that suggest values (from 0–49.5 m and to 0.5–50 m in 0.5 m steps;
the classes above). The validations use Excel's *warning* style, so a
user-defined depth or soil wording is accepted after a prompt. The UI reads the filled
workbook (or a CSV) in the browser; nothing is uploaded or stored. A layer's user wording
arrives in the payload as `soilProfile[].description`; `strata.normalise_code` uses it when
`soilType` is empty (USCS and description rules, mapped through `type_map` onto the
class stack).

### Other commands

```bash
python -m groundmodel validate payload.json                 # the UI's checks, server-side
python -m groundmodel section  payload.json \
        --line 782300,1431500 782600,1431700 --out section.png
```

Useful flags: `--cell` grid size · `--interpolation idw|linear|nearest` ·
`--ground-source auto|survey|boreholes` · `--water-rl` assumed water table ·
`--over-excavation` allowance below formation · `--road-rl` and
`--level-reference datum|road|absolute` · `--revit-cell` Revit mesh spacing ·
`--grid-csv-gzip`, `--no-grid-csv`, `--no-revit`, `--no-block-sheet` ·
`--force` run despite blockers.

## As a library

```python
from groundmodel.config import EngineConfig
from groundmodel.io.payload import load_payload
from groundmodel.io.boreholes import merge_boreholes, read_boreholes
from groundmodel.pipeline import run, write_outputs

site = load_payload("payload.json")
merge_boreholes(site, read_boreholes("boreholes.xlsx"))

result = run(site, EngineConfig(cell_size=0.5, over_excavation_m=0.15))
write_outputs(result, "results/")

print(result.cutfill.total_cut_m3, result.cutfill.materials_m3)
print(result.summary())                      # the JSON the UI can render
```

`run()` raises on a payload that fails validation, so the browser's Process gate
and the engine agree on what "ready" means. Pass `strict=False` to compute anyway.

## Inputs

**Payload** — exactly what the UI's `buildPayload()` emits. `setbacksM` is `null` when
the drawing carried its own excavation line (`survey.excavationSource: "drawing"`), in
which case the boundary is used as drawn and no offset is applied. Two optional
extensions the engine reads and the UI should learn to send: `survey.contours`
(`[{elev, points:[[x,y],…]}]`) and `survey.surveyPoints` (`[[x,y,z],…]`). Without
them the terrain is interpolated from bore ground levels — see
[docs/ui-alignment.md](docs/ui-alignment.md).

**Borehole workbook** — one row per logged layer, column names case-insensitive:

| BH | X | Y | GL | From | To | Soil | Description | USCS | SPT | GWL | Rockhead | End |
|----|---|---|----|------|----|------|-------------|------|-----|-----|----------|-----|
| BH1 | 782299.0 | 1431528.0 | 575.50 | 0.5 | 1.5 | A | Loose brown sandy FILL | SM | 6 | 570.5 | 563.5 | 563.50 |

`Soil` accepts the UI's placeholder codes, real material codes, or nothing at all
when `Description`/`USCS` are present.

**DXF** — `io/dxf.py` reads an ASCII DXF directly (boundary, contours, bore
markers) with the same layer conventions as the browser. DWG must be converted first.

## Outputs

```
results/
├─ results.json              # areas, volumes, levels vs ground, grid roll-up, confidence, validation
├─ cutfill_report.xlsx       # Summary · Levels vs ground
│                            # Volume by level and soil   ← site totals
│                            # Volume by block and soil   ← same columns, one row per 1 m block per level
│                            # Volumes by level · by material · Bore points · Soil log
│                            # Surfaces · Confidence · Validation
├─ grid/
│  ├─ grid_soil_profile.csv       # every 1 m block on the plot: soil volumes to the model base
│  ├─ grid_volumes_B1.csv …       # every block in the footprint: cut depth + soil volumes per level
│  └─ volumes_by_level_and_soil.csv
├─ revit/
│  ├─ ground_model.ifc            # IFC2X3 — surfaces shaded, one solid per basement level
│  ├─ *_points.csv                # Revit "Create from Import ▸ Specify Points File"
│  ├─ ground_model.xml            # LandXML TIN surfaces (Civil 3D route)
│  ├─ create_toposolids.py        # pyRevit / RevitPythonShell — builds every surface in one go
│  └─ README_revit.md             # the three routes, and the coordinate offset
├─ figures/
│  ├─ cut_depth_plan.png     volume_by_level.png     confidence_map.png
│  └─ section_AA.png         section_BB.png
└─ surfaces/
   ├─ existing_ground.csv    (XYZ, imports as a Civil 3D surface)
   ├─ existing_ground.asc    (ESRI ASCII grid, for QGIS/ArcGIS)
   ├─ top_of_*.csv  rockhead.csv  groundwater.csv
   └─ boundaries.dxf         (plot + excavation outlines)
```

### Revit

`.rvt` is a closed format — only Revit can author one — so the pack gives the three
routes that work: link `ground_model.ifc`, import the points files (by hand or with
`create_toposolids.py` in pyRevit), or take `ground_model.xml` through Civil 3D.
Geometry is written local to a stated origin, since survey coordinates sit far
outside the range Revit tolerates; the origin is in `results.json` and in
`revit/README_revit.md`.

## Layout

```
src/groundmodel/
├─ models.py          dataclasses shared by every stage
├─ config.py          EngineConfig — grid, interpolation, material and bulking assumptions
├─ validation.py      the UI's pre-processing checks, server-side
├─ pipeline.py        run() and write_outputs()
├─ examples.py        the SITE-A example generator
├─ cli.py             run · calc · serve · validate · section · example
├─ api.py             HTTP service for the UI (stdlib server, optional FastAPI app): /calculate, /report
├─ core/
│  ├─ geometry.py     areas, point-in-polygon, directional setback offset, calculation grid
│  ├─ interpolation.py IDW / TIN / nearest, with hull fallback
│  ├─ surfaces.py     Surface grids, contour sampling, existing ground
│  ├─ strata.py       log → material codes → stratum surfaces, rockhead, groundwater
│  ├─ levels.py       datum / road / absolute levels, and what each level is against the ground
│  ├─ cutfill.py      volumes by level and material, water, rock, bulking
│  ├─ methods.py      average · Simpson's · 3D surface-to-surface, with material and working-strip split
│  ├─ gridvolumes.py  per-block soil volumes: whole plot, and per level
│  ├─ sections.py     section extraction along any polyline
│  └─ confidence.py   distance-to-borehole banding
├─ io/               payload · boreholes · dxf · revit · writers
└─ report/           excel · plots · palette · methodpdf (per-method PDF report)
```

## Tests

```bash
python -m pytest            # or: PYTHONPATH=src:tests python -m unittest discover -s tests
```

72 tests. The volume tests run a flat 100 × 100 m site with uniform logs, where
every answer is a closed form: total cut equals area × depth, lifts sum to the
total, the material split matches the logged thicknesses, and the setback offset
reproduces (100−w−e) × (100−n−s). The grid tests assert that the block-by-block
volumes sum back to the site totals; the level tests assert that a formation
above existing ground contributes fill and no cut; the Revit tests parse the IFC
back and check every entity reference resolves; the block-table tests assert the
per-block rows sum to the site roll-up column for column; and a flat-site run with the
soil investigation switched off must return every cubic metre as Earthwork.

## Reading order

* [docs/ui-alignment.md](docs/ui-alignment.md) — what the UI already supplies, what it doesn't, and what to add.
* [docs/methodology.md](docs/methodology.md) — the calculation, and its stated limits.
