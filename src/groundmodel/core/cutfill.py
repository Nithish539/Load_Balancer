"""Excavation quantities, level by level and material by material.

The site is discretised into square cells over the excavation boundary. For each
basement level the engine takes the slab between the level above (or existing
ground) and this level's formation, and integrates its thickness — in total, per
material from the strata model, and below the water table.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .geometry import Grid, polygon_area
from .levels import LevelGround, level_ground_relationship
from .strata import GroundModel
from .surfaces import Surface


@dataclass
class LevelResult:
    level: int
    formation_rl: float
    depth_m: float
    area_m2: float
    cut_volume_m3: float             # cumulative, ground down to this level
    fill_volume_m3: float            # cumulative, where ground sits below this level
    lift_volume_m3: float            # this level only (from the level above)
    materials_m3: dict[str, float] = field(default_factory=dict)
    unclassified_m3: float = 0.0     # slab outside the logged depth of the bores
    below_water_m3: float = 0.0
    rock_m3: float = 0.0
    bulked_m3: float = 0.0
    max_cut_depth_m: float = 0.0
    label: str = ""
    reference: str = "datum"
    character: str = ""              # excavation, platform, or a mix — see core.levels
    area_in_cut_m2: float = 0.0
    area_at_or_above_ground_m2: float = 0.0

    def as_row(self, names: dict[str, str] | None = None) -> dict:
        row = {
            "Level": self.label or f"B{self.level}",
            "Formation RL (m)": round(self.formation_rl, 3),
            f"Depth below {self.reference} (m)": round(self.depth_m, 3),
            "Character": self.character,
            "Area in cut (m²)": round(self.area_in_cut_m2, 1),
            "Area at/above ground (m²)": round(self.area_at_or_above_ground_m2, 1),
            "Cut to this level (m³)": round(self.cut_volume_m3, 1),
            "This lift (m³)": round(self.lift_volume_m3, 1),
            "Fill to this level (m³)": round(self.fill_volume_m3, 1),
            "Rock in lift (m³)": round(self.rock_m3, 1),
            "Below water in lift (m³)": round(self.below_water_m3, 1),
            "Unclassified in lift (m³)": round(self.unclassified_m3, 1),
            "Bulked lift (m³)": round(self.bulked_m3, 1),
            "Max cut depth (m)": round(self.max_cut_depth_m, 2),
        }
        for code, vol in sorted(self.materials_m3.items()):
            label = names.get(code, code) if names else code
            row[f"{label} (m³)"] = round(vol, 1)
        return row


@dataclass
class CutFillResult:
    grid: Grid
    ground: Surface
    levels: list[LevelResult]
    level_ground: list[LevelGround]
    mask: np.ndarray                   # the excavation footprint on the grid
    excavation_area_m2: float          # exact polygon area
    grid_area_m2: float                # area actually integrated over
    plot_area_m2: float
    total_cut_m3: float
    total_fill_m3: float
    net_m3: float
    total_bulked_m3: float
    materials_m3: dict[str, float]
    unclassified_m3: float
    below_water_m3: float
    over_excavation_m3: float
    cut_depth_grid: np.ndarray
    fill_depth_grid: np.ndarray
    assumptions: list[str] = field(default_factory=list)

    @property
    def balance(self) -> str:
        return "cut surplus" if self.net_m3 > 0 else "fill required"


def compute_cut_fill(site, grid: Grid, model: GroundModel, config,
                     mask: np.ndarray | None = None,
                     excavation_polygon=None) -> CutFillResult:
    mask = grid.mask if mask is None else (mask & grid.mask)
    cell_area = grid.cell_area
    ground_z = model.ground.z

    levels_sorted = sorted(site.basements, key=lambda b: b.formation_rl, reverse=True)
    ground_relation = {lg.level: lg for lg in
                       level_ground_relationship(levels_sorted, ground_z, mask, cell_area)}
    results: list[LevelResult] = []
    materials_total: dict[str, float] = {}
    unclassified_total = 0.0
    water_total = 0.0

    previous_top = ground_z.copy()

    for b in levels_sorted:
        formation = np.full_like(ground_z, float(b.formation_rl))

        slab_top = np.minimum(previous_top, ground_z)
        slab_bottom = np.minimum(formation, ground_z)
        lift_t = np.clip(slab_top - slab_bottom, 0.0, None)
        lift_volume = float(np.sum(lift_t[mask]) * cell_area)

        cut_t = np.clip(ground_z - formation, 0.0, None)
        fill_t = np.clip(formation - ground_z, 0.0, None)

        # material split of this lift
        materials: dict[str, float] = {}
        classified = np.zeros_like(lift_t)
        for code in model.codes():
            t = model.thickness_between(code, slab_top, slab_bottom)
            vol = float(np.sum(t[mask]) * cell_area)
            if vol > 0.0:
                materials[code] = vol
                materials_total[code] = materials_total.get(code, 0.0) + vol
            classified += t
        unclassified = float(np.sum(np.clip(lift_t - classified, 0.0, None)[mask]) * cell_area)
        unclassified_total += unclassified

        below_water = 0.0
        if model.groundwater is not None:
            wt = np.clip(np.minimum(slab_top, model.groundwater.z) - slab_bottom, 0.0, None)
            below_water = float(np.sum(wt[mask]) * cell_area)
            water_total += below_water

        rock = sum(v for c, v in materials.items() if c in config.rock_codes)
        bulked = sum(v * config.bulking_factor(c) for c, v in materials.items())
        bulked += unclassified * config.bulking_factor("FILL")

        lg = ground_relation[b.level]
        results.append(LevelResult(
            level=b.level,
            formation_rl=float(b.formation_rl),
            depth_m=float(b.depth_m),
            area_m2=float(mask.sum()) * cell_area,
            cut_volume_m3=float(np.sum(cut_t[mask]) * cell_area),
            fill_volume_m3=float(np.sum(fill_t[mask]) * cell_area),
            lift_volume_m3=lift_volume,
            materials_m3=materials,
            unclassified_m3=unclassified,
            below_water_m3=below_water,
            rock_m3=rock,
            bulked_m3=bulked,
            max_cut_depth_m=float(cut_t[mask].max()) if mask.any() else 0.0,
            label=b.label,
            reference=b.reference,
            character=lg.character,
            area_in_cut_m2=lg.area_cut_m2,
            area_at_or_above_ground_m2=lg.area_fill_m2,
        ))
        previous_top = slab_bottom

    deepest = min((b.formation_rl for b in site.basements), default=None)
    final = np.full_like(ground_z, float(deepest)) if deepest is not None else ground_z
    cut_depth = np.clip(ground_z - final, 0.0, None)
    fill_depth = np.clip(final - ground_z, 0.0, None)

    total_cut = float(np.sum(cut_depth[mask]) * cell_area)
    total_fill = float(np.sum(fill_depth[mask]) * cell_area)
    over_exc = float(config.over_excavation_m * mask.sum() * cell_area)

    assumptions = [
        f"Calculation grid {config.cell_size:g} m ({int(mask.sum()):,} cells inside the excavation boundary).",
        f"Existing ground surface from {model.ground.source}.",
        f"Interpolation: {config.interpolation.upper()}"
        + (f" (power {config.idw_power:g}, {config.idw_neighbours} neighbours)."
           if config.interpolation == "idw" else "."),
        "Vertical sides assumed at the excavation boundary — batters and shoring are not modelled.",
    ]
    refs = {b.reference for b in site.basements}
    if "road" in refs and site.project.road_rl is not None:
        assumptions.append(f"Basement levels are set from the road level RL {site.project.road_rl:.2f} m, "
                           "not the mean ground datum.")
    platforms = [l.label for l in results if l.character.startswith("at or above")]
    if platforms:
        assumptions.append(f"{', '.join(platforms)} sits at or above existing ground across the footprint — "
                           "reported as a platform, with no bulk excavation counted.")
    if config.over_excavation_m:
        assumptions.append(f"Over-excavation allowance {config.over_excavation_m:g} m below the deepest formation.")
    assumptions.extend(model.notes)

    return CutFillResult(
        grid=grid,
        ground=model.ground,
        levels=results,
        level_ground=list(ground_relation.values()),
        mask=mask,
        excavation_area_m2=polygon_area(excavation_polygon if excavation_polygon is not None else grid.polygon),
        grid_area_m2=float(mask.sum()) * cell_area,
        plot_area_m2=site.survey.plot_area_m2 or 0.0,
        total_cut_m3=total_cut,
        total_fill_m3=total_fill,
        net_m3=total_cut - total_fill,
        total_bulked_m3=sum(r.bulked_m3 for r in results),
        materials_m3=materials_total,
        unclassified_m3=unclassified_total,
        below_water_m3=water_total,
        over_excavation_m3=over_exc,
        cut_depth_grid=cut_depth,
        fill_depth_grid=fill_depth,
        assumptions=assumptions,
    )
