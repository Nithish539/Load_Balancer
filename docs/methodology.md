# What the engine computes

## Surfaces

1. **Existing ground.** Built from survey points or contour strings when the
   payload carries them (triangulated — TIN — because IDW over contour strings
   terraces the surface), otherwise interpolated from borehole ground levels and
   flagged as approximate in the run's assumptions.
2. **Stratum contacts.** Each borehole log becomes a column of `(code, top RL,
   base RL)`. For every material code present, the top and base RLs are
   interpolated across the site (IDW by default — it degrades gracefully with the
   handful of points an investigation provides). The stack is then made
   consistent top-down: no contact is allowed above the surface beneath it.
   Where a stratum is missing from a bore, the contact is interpolated across it
   and the run says so rather than inventing a pinch-out.
3. **Rockhead.** The highest rock contact per bore (or an explicit rockhead RL),
   interpolated. Extrapolation beyond the proved bores is reported.
4. **No investigation at all.** When the payload says the soil investigation is not
   available, the strata step is skipped: the whole plot is taken as a single
   **Earthwork** material from existing ground down past the deepest formation, and
   every volume, report and figure is stated against that one material. The
   assumption is written into the run notes rather than hidden.
5. **Groundwater.** Interpolated from logged standing water levels, or a stated
   assumed level, or omitted — never guessed silently.

## The excavation boundary

If the drawing carries its own excavation line — a closed polyline on a layer matching
`EXCAV | EXC- | DIG | BASEMENT | SHORING` — that line *is* the boundary and no setback is
applied. Otherwise the plot boundary is offset inward by the N/S/E/W working-area
setbacks (3 m by default). The area between the plot boundary and the excavation
boundary is simply **not excavated** — it is not a working strip, which starts at the
excavation face and runs outward.

## Levels, and what a level really is

Levels arrive as a depth below something — the site datum, or the finished road
level. Which one matters: a basement entered 3.2 m below a road that runs 3 m
above the plot is not an excavation, it is a platform. Every level is therefore
resolved to an absolute RL (`core/levels.py`) and then measured against the real
ground across its footprint:

* **full excavation** — the whole footprint is below existing ground;
* **mostly excavation / mostly at or above ground** — with the share of the
  footprint in cut stated;
* **platform, not excavation** — at or above ground everywhere, reported as fill
  with no bulk excavation counted.

Cut is always `max(ground − formation, 0)` cell by cell, so a level that sits
above ground contributes nothing to the cut regardless of how it was entered.
Pass `--road-rl` and `--level-reference road` to recompute the levels from a road
level without touching the payload.

## Quantities

The calculation grid covers the **whole plot**, so the extrapolated ground model
exists across the parcel; the excavation footprint is a mask on that grid. Cells
are square (1 m by default). For each basement level, working top-down:

```
slab top    = min(previous level, existing ground)
slab bottom = min(this formation,  existing ground)
lift volume = Σ (slab top − slab bottom) × cell area
```

so lifts always sum to the total cut, and ground that already sits below a
formation contributes nothing. Cumulative cut and fill for each level are
measured against existing ground:

```
cut  = Σ max(ground − formation, 0) × cell area
fill = Σ max(formation − ground, 0) × cell area
```

**Material split.** Within each lift, the thickness of every material is the
overlap between its stratum slab and the lift slab, cell by cell. Whatever the
strata model cannot account for — below the logged depth of the boreholes — is
reported as *unclassified* instead of being spread across the known materials.

**Below the water table.** The part of each lift beneath the groundwater surface,
for dewatering and for muck-away classification.

**Bulked volume.** In-situ volume × a per-material swell factor, for haulage.

## Block-by-block volumes

Two tables come out of the same grid (`core/gridvolumes.py`):

* **`grid_soil_profile.csv`** — one row per block over the whole plot: ground RL,
  base of the modelled strata, and the volume of each soil type between them.
  This is the extrapolated ground model as numbers rather than surfaces.
* **`grid_volumes_<level>.csv`** — one row per block inside the excavation
  footprint: cut depth, fill depth, lift thickness and the volume of each soil
  type in that lift.

With a 1 m grid each row reads directly as cubic metres per block. Summing them
by level and soil type gives `volumes_by_level_and_soil.csv` — the soil-wise
excavation quantity — and that sum is asserted against the site totals in the
tests.

The workbook carries both scales as adjacent tabs, sharing one set of columns:
**Volume by level and soil** (site totals per level, plus a TOTAL row) and
**Volume by block and soil** (one row per block per level, with the block's
coordinates, ground RL, formation RL, cut depth and lift thickness ahead of the
soil columns). Filtering the second tab by level, or by a soil column, gives the
same numbers the first tab totals.

## Getting it into Revit

`.rvt` cannot be written outside Revit, so the pack (`io/revit.py`) carries the
three routes that do work: **IFC2X3** with every stratum surface as a shaded mesh
and one solid per basement level; **points files** for Revit's own
*Create from Import ▸ Specify Points File*, with a **pyRevit script** that builds
all the toposolids in one transaction; and **LandXML** TIN surfaces for the
Civil 3D route. Geometry is written local to a stated origin because survey
coordinates sit far outside Revit's comfortable range.

## Confidence

Distance from each cell to the nearest borehole, banded at 0.75× and 1.5× the
mean nearest-neighbour bore spacing. Reported as area and as cut volume per band,
so "how much of this quantity rests on extrapolation" has an answer.

## Sections

Any polyline is sampled against every surface: ground, each stratum's top and
base, groundwater and the formation levels, with the boreholes within a window of
the line marked on the drawing.

## Limits, stated plainly

* Vertical excavation faces — batters, benches and shoring are not modelled.
* One footprint for all levels; stepped footprints need a polygon per level.
* Interpolation is mathematics, not geology: contacts are carried between bores
  without regard for depositional history. Where the logs disagree in kind
  (clay in one bore, sand in the next), read the confidence map and the notes
  before trusting the surface.
* Volumes are in-situ unless labelled bulked; no compaction factor is applied to
  fill.
