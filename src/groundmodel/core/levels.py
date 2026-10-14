"""Where each excavation level actually sits.

Levels reach the engine as a depth below something. Which something matters: a
basement entered 3.2 m below a road that runs 3 m above the plot is not an
excavation at all — it is a platform. This module resolves every level to an
absolute RL and then says, against the real ground, what each one is.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..models import BasementLevel, SiteModel


def reference_rl(site: SiteModel, reference: str) -> float | None:
    if reference == "road":
        return site.project.road_rl if site.project.road_rl is not None else site.project.datum_rl
    if reference == "podium":
        return site.project.podium_rl if site.project.podium_rl is not None else site.project.datum_rl
    if reference == "absolute":
        return None
    return site.project.datum_rl


def resolve_levels(site: SiteModel, *, road_rl: float | None = None,
                   level_reference: str | None = None) -> list[BasementLevel]:
    """Recompute formation RLs when the reference level or road level changes.

    Called with neither argument this is a no-op — the payload's own RLs stand.
    """
    if road_rl is not None:
        site.project.road_rl = road_rl
    if level_reference:
        site.level_reference = level_reference

    out = []
    for b in site.basements:
        ref = level_reference or b.reference or site.level_reference
        base = reference_rl(site, ref)
        if ref == "absolute" or base is None:
            out.append(BasementLevel(b.level, b.depth_m, b.formation_rl, "absolute", b.name))
        else:
            out.append(BasementLevel(b.level, b.depth_m, round(base - b.depth_m, 3), ref, b.name))
    out.sort(key=lambda b: b.formation_rl, reverse=True)
    site.basements = out
    return out


@dataclass
class LevelGround:
    """How one level meets the existing ground across the footprint."""
    level: int
    label: str
    formation_rl: float
    reference: str
    depth_m: float
    area_cut_m2: float
    area_fill_m2: float
    mean_cut_depth_m: float
    max_cut_depth_m: float
    max_fill_depth_m: float

    @property
    def character(self) -> str:
        """What this level really is once the terrain is taken into account."""
        total = self.area_cut_m2 + self.area_fill_m2
        if total <= 0:
            return "empty"
        cut_share = self.area_cut_m2 / total
        if cut_share >= 0.98:
            return "full excavation"
        if cut_share <= 0.02:
            return "at or above ground — platform, not excavation"
        if cut_share >= 0.5:
            return f"mostly excavation ({cut_share*100:.0f}% of the footprint in cut)"
        return f"mostly at or above ground ({(1-cut_share)*100:.0f}% of the footprint in fill)"

    def as_row(self) -> dict:
        return {
            "Level": self.label,
            "Entered as": f"{self.depth_m:.2f} m below {self.reference}",
            "Formation RL (m)": round(self.formation_rl, 3),
            "Character": self.character,
            "Area in cut (m²)": round(self.area_cut_m2, 1),
            "Area at/above ground (m²)": round(self.area_fill_m2, 1),
            "Mean cut depth (m)": round(self.mean_cut_depth_m, 3),
            "Max cut depth (m)": round(self.max_cut_depth_m, 3),
            "Max fill depth (m)": round(self.max_fill_depth_m, 3),
        }


def level_ground_relationship(levels, ground_z: np.ndarray, mask: np.ndarray,
                              cell_area: float) -> list[LevelGround]:
    out = []
    for b in levels:
        cut = np.clip(ground_z - b.formation_rl, 0.0, None)
        fill = np.clip(b.formation_rl - ground_z, 0.0, None)
        in_cut = (cut > 1e-9) & mask
        in_fill = (fill > 1e-9) & mask
        out.append(LevelGround(
            level=b.level,
            label=b.label,
            formation_rl=float(b.formation_rl),
            reference=b.reference,
            depth_m=float(b.depth_m),
            area_cut_m2=float(in_cut.sum()) * cell_area,
            area_fill_m2=float(in_fill.sum()) * cell_area,
            mean_cut_depth_m=float(cut[in_cut].mean()) if in_cut.any() else 0.0,
            max_cut_depth_m=float(cut[mask].max()) if mask.any() else 0.0,
            max_fill_depth_m=float(fill[mask].max()) if mask.any() else 0.0,
        ))
    return out
