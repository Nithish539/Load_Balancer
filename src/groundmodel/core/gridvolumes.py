"""Cell-by-cell soil volumes — the block-by-block answer, not just site totals.

Two products:

* **Plot profile** — for every 1 m × 1 m block over the whole parcel, the volume
  of each soil type between existing ground and the base of the modelled strata.
  This is the extrapolated ground model expressed as numbers rather than
  surfaces, and it covers the parcel, not only the excavation footprint.
* **Level volumes** — for every block inside the excavation footprint, the depth
  to be dug for each basement level and the volume of each soil type in that
  lift.

Volumes are cell area × thickness, so with a 1 m grid the numbers read directly
as cubic metres per block.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from .geometry import Grid
from .strata import GroundModel


@dataclass
class LevelGrid:
    """Per-cell result for one excavation level."""
    level: int
    label: str
    formation_rl: float
    cut_depth: np.ndarray                       # m, zero where the level is at or above ground
    fill_depth: np.ndarray                      # m, where the level sits above ground
    lift_thickness: np.ndarray                  # m, this level only
    materials: dict[str, np.ndarray] = field(default_factory=dict)   # code -> thickness in the lift
    unclassified: np.ndarray | None = None

    def totals(self, mask: np.ndarray, cell_area: float) -> dict[str, float]:
        out = {code: float(t[mask].sum()) * cell_area for code, t in self.materials.items()}
        if self.unclassified is not None:
            out["UNCLASSIFIED"] = float(self.unclassified[mask].sum()) * cell_area
        return out


@dataclass
class GridVolumes:
    grid: Grid
    cell_area: float
    plot_mask: np.ndarray
    excavation_mask: np.ndarray
    ground_rl: np.ndarray
    model_base_rl: np.ndarray
    profile: dict[str, np.ndarray]              # code -> thickness over the whole plot
    levels: list[LevelGrid]

    # ---------------------------------------------------------------- tables
    def profile_table(self) -> pd.DataFrame:
        """One row per block over the whole plot, one column per soil type."""
        m = self.plot_mask
        data = {
            "x": self.grid.X[m], "y": self.grid.Y[m],
            "ground_rl": np.round(self.ground_rl[m], 3),
            "model_base_rl": np.round(self.model_base_rl[m], 3),
            "in_excavation": self.excavation_mask[m],
        }
        total = np.zeros(int(m.sum()))
        for code, t in self.profile.items():
            v = t[m] * self.cell_area
            data[f"{code}_m3"] = np.round(v, 4)
            total += v
        data["modelled_m3"] = np.round(total, 4)
        return pd.DataFrame(data)

    def level_table(self, lg: LevelGrid) -> pd.DataFrame:
        m = self.excavation_mask
        data = {
            "x": self.grid.X[m], "y": self.grid.Y[m],
            "ground_rl": np.round(self.ground_rl[m], 3),
            "formation_rl": round(lg.formation_rl, 3),
            "cut_depth_m": np.round(lg.cut_depth[m], 3),
            "fill_depth_m": np.round(lg.fill_depth[m], 3),
            "lift_thickness_m": np.round(lg.lift_thickness[m], 3),
        }
        total = np.zeros(int(m.sum()))
        for code, t in lg.materials.items():
            v = t[m] * self.cell_area
            data[f"{code}_m3"] = np.round(v, 4)
            total += v
        if lg.unclassified is not None:
            v = lg.unclassified[m] * self.cell_area
            data["UNCLASSIFIED_m3"] = np.round(v, 4)
            total += v
        data["lift_m3"] = np.round(total, 4)
        return pd.DataFrame(data)

    def block_table(self, config, levels: list[LevelGrid] | None = None) -> pd.DataFrame:
        """The summary, block by block: one row per grid block per level.

        Same columns as `summary_table`, with the block's coordinates, ground and
        formation levels and dug depth in front of them — so tab 1 and tab 2 of
        the report read identically, one at site scale and one at block scale.
        """
        m = self.excavation_mask
        levels = levels or self.levels
        codes = sorted({c for lg in levels for c in lg.materials})
        x, y, ground = self.grid.X[m], self.grid.Y[m], self.ground_rl[m]

        frames = []
        for lg in levels:
            data = {
                "Level": lg.label,
                "X": np.round(x, 3),
                "Y": np.round(y, 3),
                "Ground RL (m)": np.round(ground, 3),
                "Formation RL (m)": round(lg.formation_rl, 3),
                "Cut depth (m)": np.round(lg.cut_depth[m], 3),
                "Lift thickness (m)": np.round(lg.lift_thickness[m], 3),
            }
            total = np.zeros(int(m.sum()))
            for code in codes:
                t = lg.materials.get(code)
                v = (t[m] * self.cell_area) if t is not None else np.zeros(int(m.sum()))
                data[f"{config.material_name(code)} (m³)"] = np.round(v, 3)
                total += v
            unk = (lg.unclassified[m] * self.cell_area) if lg.unclassified is not None else np.zeros(int(m.sum()))
            data["Below logged depth (m³)"] = np.round(unk, 3)
            data["Lift total (m³)"] = np.round(total + unk, 3)
            frames.append(pd.DataFrame(data))

        return pd.concat(frames, ignore_index=True)

    def summary_table(self, config) -> pd.DataFrame:
        """Soil-type volume for every level, plus the site total — the end goal."""
        rows = []
        codes = sorted({c for lg in self.levels for c in lg.materials})
        for lg in self.levels:
            totals = lg.totals(self.excavation_mask, self.cell_area)
            row = {"Level": lg.label, "Formation RL (m)": round(lg.formation_rl, 3)}
            for code in codes:
                row[f"{config.material_name(code)} (m³)"] = round(totals.get(code, 0.0), 1)
            row["Below logged depth (m³)"] = round(totals.get("UNCLASSIFIED", 0.0), 1)
            row["Lift total (m³)"] = round(sum(totals.values()), 1)
            rows.append(row)
        if rows:
            total = {"Level": "TOTAL", "Formation RL (m)": None}
            for key in rows[0]:
                if key.endswith("(m³)"):
                    total[key] = round(sum(r.get(key, 0.0) or 0.0 for r in rows), 1)
            rows.append(total)
        return pd.DataFrame(rows)

    # ---------------------------------------------------------------- output
    @staticmethod
    def _trim(df: pd.DataFrame) -> pd.DataFrame:
        """Drop soil columns that are zero everywhere — they only pad the file."""
        drop = [c for c in df.columns
                if c.endswith("_m3") and c not in ("lift_m3", "modelled_m3") and not df[c].any()]
        return df.drop(columns=drop)

    def write_csvs(self, out_dir: str | Path, config, compress: bool = False) -> dict[str, str]:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        suffix = ".csv.gz" if compress else ".csv"
        written = {}

        p = out / f"grid_soil_profile{suffix}"
        self._trim(self.profile_table()).to_csv(p, index=False, float_format="%.3f")
        written["plot_profile"] = str(p)

        for lg in self.levels:
            p = out / f"grid_volumes_{lg.label.replace(' ', '_')}{suffix}"
            self._trim(self.level_table(lg)).to_csv(p, index=False, float_format="%.3f")
            written[f"level_{lg.label}"] = str(p)

        p = out / "volumes_by_level_and_soil.csv"
        self.summary_table(config).to_csv(p, index=False)
        written["summary"] = str(p)
        return written


def compute_grid_volumes(site, grid: Grid, model: GroundModel, config,
                         excavation_mask: np.ndarray) -> GridVolumes:
    ground = model.ground.z
    plot_mask = grid.mask

    # base of the modelled ground: the deepest stratum base anywhere on the grid
    base = ground.copy()
    for s in model.strata:
        base = np.minimum(base, s.base.z)

    profile = {}
    for s in model.strata:
        t = np.clip(np.minimum(s.top.z, ground) - s.base.z, 0.0, None)
        if float(t[plot_mask].sum()) > 0:
            profile[s.code] = t

    levels: list[LevelGrid] = []
    previous_top = ground.copy()
    for b in sorted(site.basements, key=lambda x: x.formation_rl, reverse=True):
        formation = np.full_like(ground, float(b.formation_rl))
        slab_top = np.minimum(previous_top, ground)
        slab_bottom = np.minimum(formation, ground)
        lift = np.clip(slab_top - slab_bottom, 0.0, None)

        materials, classified = {}, np.zeros_like(lift)
        for code in model.codes():
            t = model.thickness_between(code, slab_top, slab_bottom)
            classified += t
            if float(t[excavation_mask].sum()) > 0:
                materials[code] = t
        unclassified = np.clip(lift - classified, 0.0, None)

        levels.append(LevelGrid(
            level=b.level, label=b.label, formation_rl=float(b.formation_rl),
            cut_depth=np.clip(ground - formation, 0.0, None),
            fill_depth=np.clip(formation - ground, 0.0, None),
            lift_thickness=lift, materials=materials, unclassified=unclassified,
        ))
        previous_top = slab_bottom

    return GridVolumes(grid, grid.cell_area, plot_mask, excavation_mask, ground, base, profile, levels)
