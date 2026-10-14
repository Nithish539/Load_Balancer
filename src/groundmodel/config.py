"""Engine settings — every assumption the calculation makes is named here."""
from __future__ import annotations

from dataclasses import dataclass, field


# The soil / rock classes the borehole log offers, in the engine's codes, top-down
# in the order the strata model stacks them (fill and soils, then rock by
# decreasing weathering grade). EARTHWORK doubles as the material assumed for the
# whole plot when there is no soil investigation.
MATERIAL_CODES: tuple[str, ...] = ("FILL", "EARTHWORK", "SOIL", "MD_GSS", "D_GSS", "CWR",
                                   "SOFT_ROCK", "SDR", "MWR", "HARD_ROCK", "SWR")

# The classes the UI offers (by code or by their full wording), the legacy
# four-type list and A–D placeholders, and the usual geotechnical codes — all
# mapped onto the engine's stratum codes.
DEFAULT_TYPE_MAP: dict[str, str] = {
    # the borehole log's own classes
    "FILL": "FILL",
    "MD_GSS": "MD_GSS", "MEDIUM DENSE GRAVELLY SAND WITH SILT": "MD_GSS",
    "D_GSS": "D_GSS", "DENSE GRAVELLY SAND WITH SILT": "D_GSS",
    "CWR": "CWR", "COMPLETELY WEATHERED ROCK": "CWR", "COMPLETELY WEATHERED ROCK (CWR)": "CWR",
    "SDR": "SDR", "SEVERELY DISINTEGRATED ROCK": "SDR", "SEVERELY DISINTEGRATED ROCK (SDR)": "SDR",
    "MWR": "MWR", "MODERATELY WEATHERED ROCK": "MWR", "MODERATELY WEATHERED ROCK (MWR)": "MWR",
    "SWR": "SWR", "SLIGHTLY WEATHERED ROCK": "SWR", "SLIGHTLY WEATHERED ROCK (SWR)": "SWR",
    "SOIL": "SOIL",
    "SOFT_ROCK": "SOFT_ROCK", "SOFT ROCK": "SOFT_ROCK",
    "HARD_ROCK": "HARD_ROCK", "HARD ROCK": "HARD_ROCK",
    "EARTHWORK": "EARTHWORK",
    # legacy placeholders from the first UI build
    "A": "SOIL", "B": "SOIL", "C": "SOFT_ROCK", "D": "HARD_ROCK",
    # geotechnical codes from USCS / description rules
    "CLAY": "SOIL", "SILT": "SOIL", "SAND": "SOIL", "GRAVEL": "SOIL",
    "WR": "SOFT_ROCK", "HR": "HARD_ROCK",
}

# Top-down stack order — fill and soils first, then rock by decreasing weathering
# grade. A stratum missing from a bore is simply skipped there.
DEFAULT_STACK_ORDER: tuple[str, ...] = MATERIAL_CODES

DEFAULT_MATERIAL_NAMES: dict[str, str] = {
    "FILL": "Fill",
    "EARTHWORK": "Earthwork",
    "SOIL": "Soil",
    "MD_GSS": "Medium dense gravelly sand with silt",
    "D_GSS": "Dense gravelly sand with silt",
    "CWR": "Completely weathered rock (CWR)",
    "SOFT_ROCK": "Soft Rock",
    "SDR": "Severely disintegrated rock (SDR)",
    "MWR": "Moderately weathered rock (MWR)",
    "HARD_ROCK": "Hard Rock",
    "SWR": "Slightly weathered rock (SWR)",
}

# Compact labels for narrow table columns (the station table in the report).
DEFAULT_MATERIAL_SHORT: dict[str, str] = {
    "FILL": "Fill", "EARTHWORK": "Earthwork", "SOIL": "Soil", "MD_GSS": "MD sand", "D_GSS": "D sand",
    "CWR": "CWR", "SOFT_ROCK": "Soft rock", "SDR": "SDR", "MWR": "MWR", "HARD_ROCK": "Hard rock",
    "SWR": "SWR", "UNCLASSIFIED": "Uncl.",
}

# Bulking (swell) factors: loose volume / in-situ volume, for haulage estimates.
DEFAULT_BULKING: dict[str, float] = {
    "FILL": 1.25, "EARTHWORK": 1.25, "SOIL": 1.25, "MD_GSS": 1.25, "D_GSS": 1.25,
    "CWR": 1.30, "SOFT_ROCK": 1.40, "SDR": 1.40, "MWR": 1.45, "HARD_ROCK": 1.55, "SWR": 1.55,
}


@dataclass
class EngineConfig:
    """Grid, interpolation and material assumptions for one run."""

    cell_size: float = 1.0                 # calculation grid, metres
    interpolation: str = "idw"             # idw | linear | nearest
    idw_power: float = 2.0
    idw_neighbours: int = 8

    type_map: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_TYPE_MAP))
    stack_order: tuple[str, ...] = DEFAULT_STACK_ORDER
    material_names: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_MATERIAL_NAMES))
    bulking: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_BULKING))
    rock_codes: tuple[str, ...] = ("SOFT_ROCK", "SDR", "MWR", "HARD_ROCK", "SWR")   # CWR behaves as soil; rockhead = top of the first of these

    # Used when the payload says no soil investigation is available: the whole
    # plot is taken as this one material, deep enough to cover the excavation.
    assumed_soil_code: str = "EARTHWORK"
    assumed_soil_margin_m: float = 2.0

    # Ground surface source: "survey" uses contours/survey points, "boreholes"
    # interpolates bore ground levels, "auto" prefers survey and falls back.
    ground_source: str = "auto"

    # Terrain from contours is triangulated (TIN), the way a survey DTM is built;
    # IDW over contour strings terraces the surface. Set to None to follow
    # `interpolation` for the ground surface too.
    ground_interpolation: str | None = "linear"

    # Confidence banding as multiples of the mean nearest-neighbour bore spacing.
    confidence_high: float = 0.75
    confidence_medium: float = 1.5

    # Working allowances applied on top of the excavation boundary.
    over_excavation_m: float = 0.0         # tolerance below formation, e.g. blinding
    groundwater_default_rl: float | None = None

    def material_name(self, code: str) -> str:
        return self.material_names.get(code, code)

    def bulking_factor(self, code: str) -> float:
        return self.bulking.get(code, 1.25)
