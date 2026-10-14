"""Data model shared by the UI payload, the borehole database and the engine.

Elevations are reduced levels (RL) in metres on the project datum; depths are
metres below the bore's ground level. Coordinates are project grid metres.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Sequence

Point = tuple[float, float]


@dataclass
class SoilLayer:
    """One logged stratum in a borehole, as a depth range below ground level."""
    from_m: float
    to_m: float
    soil_type: str | None = None          # code as entered in the UI (A/B/C/D) or a real code
    description: str | None = None        # raw log description, if available
    uscs: str | None = None               # USCS symbol, if available
    spt_n: float | None = None            # representative SPT N over the layer

    @property
    def thickness(self) -> float:
        return self.to_m - self.from_m

    def top_rl(self, ground_rl: float) -> float:
        return ground_rl - self.from_m

    def base_rl(self, ground_rl: float) -> float:
        return ground_rl - self.to_m


@dataclass
class BorePoint:
    id: str
    x: float
    y: float
    ground_rl: float | None
    end_rl: float | None = None
    layers: list[SoilLayer] = field(default_factory=list)
    groundwater_rl: float | None = None    # standing water level, if recorded
    rockhead_rl: float | None = None       # explicit rockhead, else derived from the log

    @property
    def depth(self) -> float | None:
        if self.ground_rl is None or self.end_rl is None:
            return None
        return round(self.ground_rl - self.end_rl, 3)

    def sorted_layers(self) -> list[SoilLayer]:
        return sorted(self.layers, key=lambda l: l.from_m)


@dataclass
class Setbacks:
    north: float = 0.0
    south: float = 0.0
    east: float = 0.0
    west: float = 0.0

    def as_dict(self) -> dict[str, float]:
        return {"north": self.north, "south": self.south, "east": self.east, "west": self.west}


@dataclass
class BasementLevel:
    """One excavation level.

    `formation_rl` is always the absolute level the slab formation sits at.
    `depth_m` is how far below the level's reference it was entered — which is
    the site datum, the road level, or nothing at all when an RL was typed
    directly. `reference` records which, so a level entered against a high road
    can still be reported honestly when it lands at or above existing ground.
    """
    level: int
    depth_m: float
    formation_rl: float
    reference: str = "datum"            # datum | road | podium | absolute
    name: str | None = None

    @property
    def label(self) -> str:
        return self.name or f"B{self.level}"


@dataclass
class Contour:
    elev: float
    points: list[Point]


@dataclass
class Survey:
    boundary: list[Point]
    excavation_boundary: list[Point] | None = None
    excavation_source: str = "setbacks"      # "drawing" when the DXF carried its own line
    excavation_layer: str | None = None
    contours: list[Contour] = field(default_factory=list)
    survey_points: list[tuple[float, float, float]] = field(default_factory=list)
    working_area_boundary: list[Point] | None = None   # excavation boundary offset OUTWARD by the working-area setback
    plot_area_m2: float | None = None
    contour_interval_m: float | None = None
    ground_range_m: tuple[float | None, float | None] = (None, None)


@dataclass
class Project:
    id: str = "PRJ"
    site: str = "SITE"
    units: str = "m"
    datum_rl: float | None = None       # the level every depth is measured from — the road or the podium, as chosen
    road_rl: float | None = None        # finished road / entry level
    podium_rl: float | None = None      # podium level, when the site has one
    reference: str = "road"             # "road" | "podium" — which of the two the user chose for all calculations
    frl: float | None = None            # final required level — the design surface of the excavation
    source_file: str | None = None
    source_kind: str | None = None


@dataclass
class SiteModel:
    """Everything the excavation engine consumes — the Process button's payload."""
    project: Project
    survey: Survey
    bores: list[BorePoint]
    setbacks: Setbacks
    basements: list[BasementLevel]
    level_reference: str = "datum"      # how the levels were entered in the UI
    soil_investigation_available: bool = True
    working_setbacks: Setbacks = field(default_factory=Setbacks)   # excavation boundary → working area

    def design_rl(self) -> float | None:
        """The level the excavation is taken to: the FRL, else the deepest formation."""
        if self.project.frl is not None:
            return float(self.project.frl)
        return self.deepest_formation_rl()

    def bore(self, bore_id: str) -> BorePoint:
        for b in self.bores:
            if b.id == bore_id:
                return b
        raise KeyError(bore_id)

    def deepest_formation_rl(self) -> float | None:
        return min((b.formation_rl for b in self.basements), default=None)

    def max_depth(self) -> float | None:
        return max((b.depth_m for b in self.basements), default=None)

    def ground_points(self) -> list[tuple[float, float, float]]:
        """Bore ground levels as XYZ — the fallback surface when no survey exists."""
        return [(b.x, b.y, b.ground_rl) for b in self.bores if b.ground_rl is not None]


def densify(points: Sequence[Point], step: float) -> list[Point]:
    """Insert intermediate vertices so a polyline samples at roughly `step` metres."""
    out: list[Point] = []
    for i in range(len(points) - 1):
        (x0, y0), (x1, y1) = points[i], points[i + 1]
        d = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
        n = max(1, int(d // step))
        for k in range(n):
            t = k / n
            out.append((x0 + (x1 - x0) * t, y0 + (y1 - y0) * t))
    out.append(tuple(points[-1]))
    return out


def flatten(seq: Iterable[Iterable]) -> list:
    return [x for sub in seq for x in sub]
