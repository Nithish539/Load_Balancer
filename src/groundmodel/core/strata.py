"""Borehole logs → a stack of 3D stratum surfaces.

The rules here are the part a geotechnical engineer must own: how raw log
descriptions collapse into material codes, and how contacts are carried between
boreholes. Interpolation is deliberately kept simple and auditable; anywhere the
model interpolates across a bore where the stratum is absent, it is reported.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import numpy as np

from .geometry import Grid
from .surfaces import Surface, surface_from_points

# Description → code rules, applied in order. Extend for the site's geology.
DESCRIPTION_RULES: list[tuple[str, str]] = [
    (r"\b(fill|made\s*ground|made-up|topsoil)\b", "FILL"),
    (r"\b(completely\s*weathered|cwr|residual)\b", "CWR"),
    (r"\b(severely\s*disintegrated|disintegrated|highly\s*weathered|sdr)\b", "SDR"),
    (r"\b(moderately\s*weathered|mwr)\b", "MWR"),
    (r"\b(slightly\s*weathered|swr)\b", "SWR"),
    (r"\b(hard\s*rock|fresh\s*rock|fresh|granite|basalt|gneiss|limestone|sandstone|ucs)\b", "HARD_ROCK"),
    (r"\b(weathered\s*rock|soft\s*rock|shale|laterite)\b", "SOFT_ROCK"),
    (r"\b(earthwork)\b", "EARTHWORK"),
    (r"\b(medium\s*dense|loose)\b", "MD_GSS"),
    (r"\b(dense)\b", "D_GSS"),
    (r"\b(gravel|cobble|boulder|sand|silt|clay|soil)\b", "SOIL"),
]

USCS_RULES: list[tuple[str, str]] = [
    (r"^(GW|GP|GM|GC)", "GRAVEL"),
    (r"^(SW|SP|SM|SC)", "SAND"),
    (r"^(ML|MH|OL)", "SILT"),
    (r"^(CL|CI|CH|OH)", "CLAY"),
    (r"^(PT)", "FILL"),
]


def normalise_code(layer, type_map: dict[str, str]) -> str:
    """Resolve one logged layer to a material code.

    Priority: an explicit code the UI already carries, then USCS, then the
    free-text description (the user's own wording from a bulk upload). Codes
    derived from USCS or a description (CLAY, WR, HR …) are mapped through
    `type_map` onto the stack the model is built from. Unknown values are kept
    verbatim so nothing is silently reclassified.
    """
    raw = (layer.soil_type or "").strip()
    if raw:
        mapped = type_map.get(raw.upper())
        if mapped:
            return mapped
        if raw.upper() in {"FILL", "CLAY", "SILT", "SAND", "GRAVEL", "WR", "HR", "SOIL", "SOFT_ROCK", "HARD_ROCK", "EARTHWORK",
                           "MD_GSS", "D_GSS", "CWR", "SDR", "MWR", "SWR"}:
            return raw.upper()
    if layer.uscs:
        for pattern, code in USCS_RULES:
            if re.match(pattern, layer.uscs.strip().upper()):
                return type_map.get(code, code)
    if layer.description:
        text = layer.description.lower()
        direct = type_map.get(text.strip().upper())        # e.g. "Soft Rock" typed as the description
        if direct:
            return direct
        for pattern, code in DESCRIPTION_RULES:
            if re.search(pattern, text):
                return type_map.get(code, code)
    return raw.upper() or "UNKNOWN"


@dataclass
class BoreStratum:
    code: str
    top_rl: float
    base_rl: float

    @property
    def thickness(self) -> float:
        return self.top_rl - self.base_rl


@dataclass
class BoreColumn:
    """One borehole reduced to material codes against absolute levels."""
    bore_id: str
    x: float
    y: float
    ground_rl: float
    strata: list[BoreStratum] = field(default_factory=list)

    def code_at(self, rl: float) -> str | None:
        for s in self.strata:
            if s.base_rl - 1e-9 <= rl <= s.top_rl + 1e-9:
                return s.code
        return None

    def top_of(self, code: str) -> float | None:
        for s in self.strata:
            if s.code == code:
                return s.top_rl
        return None

    def base_of(self, code: str) -> float | None:
        base = None
        for s in self.strata:
            if s.code == code:
                base = s.base_rl
        return base


def build_columns(bores, config) -> list[BoreColumn]:
    """Convert depth ranges to RLs, merging adjacent layers of the same code."""
    cols = []
    for b in bores:
        if b.ground_rl is None or not b.layers:
            continue                                       # unlogged bores are ignored — the model uses the logged ones only
        strata: list[BoreStratum] = []
        for layer in b.sorted_layers():
            if layer.from_m is None or layer.to_m is None:
                continue                                   # incomplete row — the UI blocks these, be safe anyway
            code = normalise_code(layer, config.type_map)
            top = b.ground_rl - layer.from_m
            base = b.ground_rl - layer.to_m
            if strata and strata[-1].code == code and abs(strata[-1].base_rl - top) < 1e-6:
                strata[-1] = BoreStratum(code, strata[-1].top_rl, base)
            else:
                strata.append(BoreStratum(code, top, base))
        cols.append(BoreColumn(b.id, b.x, b.y, b.ground_rl, strata))
    return cols


@dataclass
class StratumSurfaces:
    """Top and base grids for one material code."""
    code: str
    top: Surface
    base: Surface
    bores_present: list[str]
    bores_absent: list[str]

    @property
    def coverage(self) -> float:
        n = len(self.bores_present) + len(self.bores_absent)
        return len(self.bores_present) / n if n else 0.0


@dataclass
class GroundModel:
    """The stack: existing ground, each stratum, rockhead and groundwater."""
    grid: Grid
    ground: Surface
    strata: list[StratumSurfaces]
    rockhead: Surface | None = None
    groundwater: Surface | None = None
    columns: list[BoreColumn] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def codes(self) -> list[str]:
        return [s.code for s in self.strata]

    def stratum(self, code: str) -> StratumSurfaces | None:
        for s in self.strata:
            if s.code == code:
                return s
        return None

    def thickness_between(self, code: str, upper_z: np.ndarray, lower_z: np.ndarray) -> np.ndarray:
        """Thickness of one material inside a slab bounded by two elevation grids."""
        s = self.stratum(code)
        if s is None:
            return np.zeros_like(upper_z)
        top = np.minimum(s.top.z, upper_z)
        base = np.maximum(s.base.z, lower_z)
        return np.clip(top - base, 0.0, None)


def assumed_ground_model(site, grid: Grid, ground: Surface, config, reason: str) -> GroundModel:
    """One material for the whole plot, deep enough to cover the excavation.

    Used when the project has no soil investigation: every volume is then
    reported against that single material rather than being left unclassified.
    """
    deepest = min((b.formation_rl for b in site.basements), default=None)
    if deepest is None:
        depth = 10.0
    else:
        depth = float(np.max(np.clip(ground.z - deepest, 0.0, None))) + config.assumed_soil_margin_m
    depth = max(depth, config.assumed_soil_margin_m)

    code = config.assumed_soil_code
    top = Surface(f"Top of {code}", grid, ground.z.copy(), reason)
    base = Surface(f"Base of {code}", grid, ground.z - depth, f"{depth:.2f} m assumed below ground")
    strata = [StratumSurfaces(code, top, base, [b.id for b in site.bores], [])]
    note = (f"{reason} — the whole plot is taken as {config.material_name(code)} to "
            f"{depth:.2f} m below existing ground, and every volume is reported against it.")
    return GroundModel(grid, ground, strata, columns=[], notes=[note])


def build_ground_model(site, grid: Grid, ground: Surface, config) -> GroundModel:
    """Interpolate a contact surface for every material found in the logs."""
    if not getattr(site, "soil_investigation_available", True):
        return assumed_ground_model(site, grid, ground, config, "No soil investigation for this plot")

    columns = build_columns(site.bores, config)
    notes: list[str] = []
    if not columns:
        return assumed_ground_model(site, grid, ground, config, "No usable borehole logs")

    found = {s.code for c in columns for s in c.strata}
    order = [c for c in config.stack_order if c in found]
    order += sorted(found - set(order))

    surfaces: list[StratumSurfaces] = []
    previous_base: Surface = ground

    rank = {c: i for i, c in enumerate(order)}
    for code in order:
        top_pts, base_pts, present, absent = [], [], [], []
        for c in columns:
            top, base = c.top_of(code), c.base_of(code)
            if top is None or base is None:
                # absent in this bore: the stratum pinches out here — a zero-thickness contact at the level
                # where it would sit in this column (base of the nearest logged stratum above it in the stack,
                # else the ground), so its thickness is never carried across bores that did not log it
                absent.append(c.bore_id)
                above = [s.base_rl for s in c.strata if rank.get(s.code, 99) < rank[code]]
                pinch = min(above) if above else c.ground_rl
                top_pts.append((c.x, c.y, c.ground_rl - pinch))
                base_pts.append((c.x, c.y, c.ground_rl - pinch))
                continue
            present.append(c.bore_id)
            top_pts.append((c.x, c.y, c.ground_rl - top))
            base_pts.append((c.x, c.y, c.ground_rl - base))

        if not present:
            continue

        # contacts are interpolated as depths below ground and hung from the DTM, so the strata follow the
        # terrain between bores (interpolating absolute levels would leave the stack floating below high ground)
        top_d = surface_from_points(f"Top of {code}", grid, top_pts, config, source=f"{len(top_pts)} bore contacts")
        base_d = surface_from_points(f"Base of {code}", grid, base_pts, config, source=f"{len(base_pts)} bore contacts")
        top_s = Surface(top_d.name, grid, ground.z - np.clip(top_d.z, 0.0, None), top_d.source)
        base_s = Surface(base_d.name, grid, ground.z - np.clip(base_d.z, 0.0, None), base_d.source)

        # keep the stack consistent: no contact above the surface below it
        top_s = top_s.clipped_below(previous_base)
        base_s = base_s.clipped_below(top_s)
        previous_base = base_s

        if absent:
            notes.append(
                f"{code}: absent in {len(absent)} of {len(columns)} bores "
                f"({', '.join(absent[:6])}{'…' if len(absent) > 6 else ''}) — "
                "the stratum is pinched out to zero thickness at those bores, review before relying on it."
            )
        surfaces.append(StratumSurfaces(code, top_s, base_s, present, absent))

    rockhead = None
    rock_tops = []
    for c in columns:
        tops = [s.top_rl for s in c.strata if s.code in config.rock_codes]
        explicit = next((b.rockhead_rl for b in site.bores
                         if b.id == c.bore_id and b.rockhead_rl is not None), None)
        rl = explicit if explicit is not None else (max(tops) if tops else None)
        if rl is not None:
            rock_tops.append((c.x, c.y, rl))
    if rock_tops:
        rockhead = surface_from_points("Rockhead", grid, rock_tops, config,
                                       source=f"{len(rock_tops)} bores")
        if len(rock_tops) < len(columns):
            notes.append(f"Rockhead proved in {len(rock_tops)} of {len(columns)} bores — "
                         "the surface is extrapolated elsewhere.")

    groundwater = None
    gw = [(b.x, b.y, b.groundwater_rl) for b in site.bores if b.groundwater_rl is not None]
    if gw:
        groundwater = surface_from_points("Groundwater", grid, gw, config, source=f"{len(gw)} bores")
    elif config.groundwater_default_rl is not None:
        from .surfaces import plane
        groundwater = plane("Groundwater", grid, config.groundwater_default_rl, "assumed level")
        notes.append(f"No water levels logged — an assumed water table at RL "
                     f"{config.groundwater_default_rl:.2f} m was used.")
    else:
        notes.append("No groundwater levels recorded — dewatering volumes are not reported.")

    return GroundModel(grid, ground, surfaces, rockhead, groundwater, columns, notes)
