# Is the UI in sync with the ground-model workflow?

Checked: the Cut & Fill UI's inputs and its `buildPayload()` output against the
DTM / 3D ground model workflow, and against what this engine needs to compute
quantities. Verdict: **the excavation half is in sync; the ground-model half is
under-collected.** Nothing in the UI contradicts the workflow — it stops short of it.

## 1. Already in sync

| Workflow step | UI | Engine |
|---|---|---|
| Borehole locations — X, Y, ground RL | extracted from the drawing, shown in the bore table | `borePoints[].x/.y/.groundRL` |
| Ground RL at each bore from contours | interpolated between the two nearest contours | same rule in `io/dxf.py` |
| Depth → absolute RL conversion | bore depth = ground RL − end RL | `models.BorePoint.depth`, `strata.build_columns` |
| Borehole logs as depth ranges | From / To / soil type per layer, per bore | `SoilLayer`, one row per layer — the same shape as the Excel template in the workflow |
| Project → bore → layer hierarchy | the soil-profile tree | `SiteModel → BorePoint → SoilLayer` |
| Formation / platform levels | basements as depth or target RL against a site datum | `BasementLevel.formation_rl` |
| Excavation extent | directional N/S/E/W setback offset | `geometry.offset_polygon`, byte-for-byte the same algorithm |
| Consistency of the logs | overlap/gap validation before Process | `validation.validate_site` mirrors every rule |

Two checks confirm the ends agree rather than merely look similar:

* the engine recomputes the excavation boundary from the payload's setbacks and
  lands within 0.5 m² of the area the UI reported (64,617.7 m² on SITE-A — the
  residual is the payload rounding coordinates to 3 dp);
* the example payload passes the engine's validation with zero blockers, using
  rules transcribed from the browser's checklist.

## 2. Gaps — collected by the workflow, missing in the UI

Ordered by how much they change the answer.

1. **Contour geometry never leaves the browser.** The UI reads contour polylines
   to derive a ground RL at each bore, then drops them: `buildPayload()` emits
   `boundary`, `excavationBoundary` and an elevation *range*. The engine is then
   left interpolating terrain from 15 bore ground levels — the exact substitution
   the workflow warns against. **Fix:** add `survey.contours` (and
   `survey.surveyPoints` for a point cloud) to the payload; the engine already
   reads both, and the example payload shows the shape.
   *Measured on SITE-A:* contour-derived terrain gives 647,282 m³ against
   644,616 m³ from bore levels alone — 0.4% on this smooth synthetic surface, but
   the gap is unbounded on real ground with local features, and only the contour
   surface is auditable against the survey.
2. **No groundwater level.** Nothing in the UI records a standing water level, so
   dewatering volume and the water-table surface cannot be built from the payload.
   The engine computes both when the borehole workbook supplies `GWL`
   (264,849 m³ of the SITE-A cut sits below the water table — not a detail).
3. **No rockhead.** Rock is inferred from the soil type alone; refusal level and
   RQD are not captured. Rock excavation is a different rate and a different
   method, so this belongs in the input, not in an inference.
4. **No SPT, USCS or log description.** The UI carries a single placeholder code
   per layer. The workflow's §7–§8 (N-value model, engineering parameters) has
   nothing to stand on. The engine accepts `Description`, `USCS` and `SPT`
   columns from the borehole workbook and classifies from them.
5. **Soil classification — now a fixed list, still a shallow one.** *(closed in the
   current build)* The UI's A–D placeholders were replaced by **Soil · Soft rock ·
   Hard rock**, and a project with no investigation is calculated as a single
   **Earthwork** material. The engine maps that enum directly and keeps the legacy
   A–D and USCS/description rules for older payloads. What the workflow still asks
   for beyond this is the Level 2/3 detail (clay vs silt vs sand, density state) —
   worth revisiting once the classification list is agreed with the geotechnical
   consultant.
6. **The top 0.5 m is unlogged.** The From dropdown starts at 0.5 m, so no layer
   can begin at ground level. The engine reports the resulting sliver as
   "below/outside logged depth" rather than assuming a material. Adding `0.0`
   closes it.
7. **No road / entry level, and no per-level reference.** Basement depths are
   measured from the site datum only. On a site where the road runs above the
   plot, B1 is often at or above existing ground — a platform, not an excavation
   — and quoting it as excavation overstates the cut. The engine takes a road RL
   and a per-level reference (`datum` / `road` / `absolute`), and reports each
   level's character against the real ground. **Fix:** a road level field and a
   reference selector beside the basement inputs.
8. **The site datum is the mean of the bore ground levels.** It drifts whenever a
   bore is added or edited. With a survey DTM in hand, the datum should be a
   stated project RL — the UI already lets it be typed, so this is a default to
   change, not a feature to build.
9. **One footprint for every basement.** Both ends assume all levels share the
   excavation polygon. Stepped or podium/core footprints need a polygon per level.
10. **Vertical faces.** Neither end models batters, benches or shoring; the setback
   strip stands in for working space. Volumes are therefore prismatic at the
   boundary.
11. **No confidence reporting.** The workflow's §12 asks where the model is
    evidence and where it is extrapolation. The engine computes this (banded on
    distance to the nearest bore, scaled by mean bore spacing — 85/13/1% high /
    medium / low on SITE-A) and it would sit naturally beside the UI's checklist.
12. **CPT and trial pits** are in the workflow's data table and in neither end.

## 3. One number to correct in the UI

The Process panel reports a "gross prism volume" of footprint × deepest level —
620,330 m³ on SITE-A. Integrated against the terrain the same excavation is
647,282 m³, **4.3% higher**. The prism is labelled a sanity figure in the UI, which
is right; the point is that the engine's number is the one to quote, and the UI
should show it once the engine returns.

## 4. What this means for the build

* The UI's data model does not need restructuring. Every gap above is an
  additional field or an additional array on an existing structure.
* Priority order if the UI is to be extended: contours in the payload → groundwater
  → rockhead → road level and per-level reference → real soil codes → SPT/parameters.
* Until those land, the engine runs on the borehole workbook (`--boreholes`) for
  everything the payload lacks, which is why that path exists.
