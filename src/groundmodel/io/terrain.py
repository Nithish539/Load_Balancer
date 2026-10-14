"""Existing ground from a public DEM, for a site with no survey yet.

Copernicus GLO-30 Cloud-Optimised GeoTIFFs on AWS Open Data, read by window
through GDAL's virtual filesystem: no API key, no quota, no per-request cost,
and the result can be stored and re-read, so a report regenerates identically
years later.

Two things this module will not let you forget:

*   **GLO-30 is a DSM.** It carries buildings and vegetation, not bare earth.
    On a wooded or built site it reads canopy and roofs as ground and inflates
    the cut. :func:`datum_tie` is the check that says whether that has
    happened — the *scatter* of the bore residuals, not their mean.
*   **30 m is the real resolution.** The output lattice is finer (5 m by
    default) because marching squares on a 30 m grid gives blocky contours and
    a poorly conditioned TIN. That is resampling, not measurement, and the
    provenance block says so.

Needs rasterio: ``pip install groundmodel[terrain]``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from statistics import median

from .kml import from_utm, to_local, to_utm, utm_zone

BUCKET = ("/vsicurl/https://copernicus-dem-30m.s3.eu-central-1.amazonaws.com"
          "/{t}/{t}.tif")
SOURCE = "Copernicus DEM GLO-30"
NATIVE_M = 30.0            # the posting of the data — the real information content
DEFAULT_GRID_M = 5.0       # output lattice: smoother contours, better TIN
DEFAULT_PAD_M = 100.0
DEFAULT_INTERVAL_M = 1.0
TIE_LIMIT_M = 1.5          # bore-residual scatter above which the DEM is not bare ground


class TerrainUnavailable(RuntimeError):
    """rasterio missing, or no DEM tile covers the site."""


@dataclass
class Terrain:
    z: "object"                       # 2-D array, row 0 northernmost
    xs: "object"                      # easting of each column, ascending
    ys: "object"                      # northing of each row, descending
    crs: str
    zone: int
    grid_m: float
    fetched: str
    south: bool = False
    tiles: list[str] = field(default_factory=list)
    voids: int = 0

    def sample(self, x: float, y: float) -> float | None:
        """Bilinear height at a projected point, or None outside the grid."""
        import numpy as np
        nx, ny = len(self.xs), len(self.ys)
        fx = (x - float(self.xs[0])) / self.grid_m
        fy = (float(self.ys[0]) - y) / self.grid_m
        if not (0.0 <= fx <= nx - 1) or not (0.0 <= fy <= ny - 1):
            return None
        i, j = int(min(fx, nx - 2)), int(min(fy, ny - 2))
        tx, ty = fx - i, fy - j
        q = self.z[j:j + 2, i:i + 2]
        if not np.isfinite(q).all():
            return None
        v = (q[0, 0] * (1 - tx) * (1 - ty) + q[0, 1] * tx * (1 - ty)
             + q[1, 0] * (1 - tx) * ty + q[1, 1] * tx * ty)
        return float(v)

    def shift(self, dz: float) -> None:
        self.z = self.z - dz


MIN_TIE_BORES = 3          # below this a dispersion estimate says nothing


@dataclass
class DatumTie:
    """How the DEM compares with the bore ground levels."""
    offset_m: float
    max_deviation_m: float                # worst single bore — what decides the verdict
    per_bore: list[tuple[str, float]]
    outliers: list[str]
    trustworthy: bool
    scatter_m: float | None = None        # MAD-sigma; None when too few bores to mean anything

    @property
    def weak(self) -> bool:
        return len(self.per_bore) < MIN_TIE_BORES

    @property
    def note(self) -> str:
        n = len(self.per_bore)
        if not self.trustworthy:
            return (f"DEM disagrees with the bore ground levels at "
                    f"{len(self.outliers)} of {n} bore(s) "
                    f"({', '.join(self.outliers)}; worst {self.max_deviation_m:.2f} m). "
                    f"GLO-30 is a surface model and carries buildings and vegetation, so the "
                    f"ground there is probably under canopy or a roof. Treat these contours "
                    f"as indicative only.")
        spread = "" if self.scatter_m is None else f", scatter {self.scatter_m:.2f} m"
        weak = (f" Only {n} bore(s) — the tie rests on very little, so the vertical "
                f"datum is provisional.") if self.weak else ""
        return (f"DEM tied to the site datum on {n} bore(s): {self.offset_m:+.2f} m, "
                f"worst bore {self.max_deviation_m:.2f} m{spread}.{weak}")

    def as_dict(self) -> dict:
        return {"offsetM": round(self.offset_m, 3),
                "scatterM": None if self.scatter_m is None else round(self.scatter_m, 3),
                "maxDeviationM": round(self.max_deviation_m, 3),
                "trustworthy": self.trustworthy, "weak": self.weak,
                "outliers": list(self.outliers),
                "perBore": [[b, round(d, 3)] for b, d in self.per_bore]}


def tile_name(lat: int, lon: int) -> str:
    ns, ew = ("N" if lat >= 0 else "S"), ("E" if lon >= 0 else "W")
    return f"Copernicus_DSM_COG_10_{ns}{abs(lat):02d}_00_{ew}{abs(lon):03d}_00_DEM"


def fetch(lonlat, grid_m: float = DEFAULT_GRID_M, pad_m: float = DEFAULT_PAD_M) -> Terrain:
    """DEM over a WGS84 outline, resampled onto a regular UTM lattice."""
    try:
        import numpy as np
        import rasterio
        from rasterio.merge import merge
        from rasterio.transform import from_origin
        from rasterio.warp import Resampling, reproject
    except ImportError as exc:
        raise TerrainUnavailable(
            "Reading the DEM needs rasterio: pip install groundmodel[terrain]") from exc

    lons = [float(p[0]) for p in lonlat]
    lats = [float(p[1]) for p in lonlat]
    if len(lons) < 3:
        raise ValueError("Need an outline of at least three points.")
    lat0 = sum(lats) / len(lats)
    zone, crs = utm_zone(sum(lons) / len(lons), lat0)
    south = lat0 < 0

    dlat = pad_m / 110_574.0
    dlon = pad_m / max(1.0, 111_320.0 * math.cos(math.radians(lat0)))
    w, e = min(lons) - dlon, max(lons) + dlon
    s, n = min(lats) - dlat, max(lats) + dlat

    srcs, names = [], []
    for la in range(math.floor(s), math.floor(n) + 1):
        for lo in range(math.floor(w), math.floor(e) + 1):
            name = tile_name(la, lo)
            try:
                srcs.append(rasterio.open(BUCKET.format(t=name)))
                names.append(name)
            except rasterio.errors.RasterioIOError:
                continue                     # ocean, or no tile published there
    if not srcs:
        raise TerrainUnavailable(
            "No Copernicus GLO-30 tile covers this outline (open sea, or the site "
            "coordinates are not where you expect).")
    try:
        mosaic, src_tf = merge(srcs, bounds=(w, s, e, n))
        nodata = srcs[0].nodata
    finally:
        for f in srcs:
            f.close()

    band = mosaic[0].astype("float32")
    if nodata is not None:
        band[band == nodata] = np.nan
    band[band < -1000.0] = np.nan

    proj = [to_utm(lon, lat, zone, south) for lon, lat in lonlat]
    xmin = min(p[0] for p in proj) - pad_m
    xmax = max(p[0] for p in proj) + pad_m
    ymin = min(p[1] for p in proj) - pad_m
    ymax = max(p[1] for p in proj) + pad_m
    nx = max(2, int(round((xmax - xmin) / grid_m)) + 1)
    ny = max(2, int(round((ymax - ymin) / grid_m)) + 1)

    dst = np.full((ny, nx), np.nan, dtype="float32")
    reproject(band, dst,
              src_transform=src_tf, src_crs="EPSG:4326", src_nodata=np.nan,
              dst_transform=from_origin(xmin, ymax, grid_m, grid_m), dst_crs=crs,
              dst_nodata=np.nan,
              resampling=Resampling.cubic)        # 6x upsample: bilinear facets visibly

    return Terrain(
        z=dst,
        xs=xmin + np.arange(nx) * grid_m,
        ys=ymax - np.arange(ny) * grid_m,
        crs=crs, zone=zone, grid_m=grid_m, south=south,
        fetched=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        tiles=names, voids=int(np.isnan(dst).sum()),
    )


def contours(terrain: Terrain, interval_m: float = DEFAULT_INTERVAL_M,
             boundary=None) -> list[dict]:
    """Contour polylines grouped by level, in the UI's ``{elev, segs}`` shape.

    The browser renderer and ``io.payload._contours`` both read ``segs``; only
    the engine reads ``points``, so ``segs`` is the shape that works everywhere.

    The lattice deliberately runs past the site so marching squares closes
    cleanly at the edge, so pass `boundary` to cut the result back to the site —
    otherwise the contours trail off across the neighbours.
    """
    import numpy as np
    # A bare Figure, not pyplot: this runs inside the threaded server, where pyplot
    # would bring up whatever interactive backend the host defaults to and then fail
    # (or crash Tk) off the main thread. A standalone Figure touches no backend and
    # keeps no global state, so nothing needs closing either.
    from matplotlib.figure import Figure

    from ..core.geometry import clip_polyline

    z = terrain.z
    finite = z[np.isfinite(z)]
    if finite.size == 0:
        return []
    lo = math.floor(float(finite.min()) / interval_m) * interval_m
    hi = math.ceil(float(finite.max()) / interval_m) * interval_m
    levels = np.arange(lo, hi + interval_m * 0.5, interval_m)
    if len(levels) < 2:
        return []

    cs = Figure().add_subplot(111).contour(
        np.asarray(terrain.xs), np.asarray(terrain.ys), z, levels=levels)
    out = []
    for lv, segs in zip(cs.levels, cs.allsegs):
        runs = []
        for sg in segs:
            if len(sg) < 2:
                continue
            runs.extend(clip_polyline(sg, boundary) if boundary is not None else [sg])
        # centimetres: the DXF importer rounds the same way, and anything finer
        # would be false precision on a 30 m DEM
        usable = [[[round(float(a), 2), round(float(b), 2)] for a, b in r]
                  for r in runs if len(r) > 1]
        if usable:
            out.append({"elev": round(float(lv), 3), "segs": usable})
    return out


def survey_points(terrain: Terrain, boundary) -> list[list[float]]:
    """Lattice heights inside the boundary, as the payload's ``[x, y, z]``."""
    import numpy as np
    from ..core.geometry import points_in_polygon

    gx, gy = np.meshgrid(np.asarray(terrain.xs), np.asarray(terrain.ys))
    keep = points_in_polygon(gx, gy, boundary) & np.isfinite(terrain.z)
    return [[round(float(a), 2), round(float(b), 2), round(float(c), 2)]
            for a, b, c in zip(gx[keep], gy[keep], terrain.z[keep])]


def grid_lines(terrain: Terrain, boundary) -> list[list[tuple[float, float]]]:
    """The sampling lattice itself, as polylines clipped to the boundary.

    The elevation points sit on the crossings of this mesh; drawing it makes the
    spacing legible instead of something the reader has to infer from the gaps
    between labels.
    """
    from ..core.geometry import clip_polyline

    xs = [float(v) for v in terrain.xs]
    ys = [float(v) for v in terrain.ys]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)

    out: list[list[tuple[float, float]]] = []
    for x in xs:
        out.extend(clip_polyline([(x, y0), (x, y1)], boundary))
    for y in ys:
        out.extend(clip_polyline([(x0, y), (x1, y)], boundary))
    return out


def reprojected(cs: list[dict], pts: list[list[float]], mesh: list, *,
                 zone: int, south: bool, origin: tuple[float, float]):
    """Contours, survey points and grid lines, from UTM into the local tangent-plane
    frame a KML-derived boundary is drawn in (see ``io.kml.to_local``).

    Only called for a KML-sourced boundary — a DXF's own local coordinates are
    already required to *be* UTM (the caller supplies the EPSG zone), so its
    frame already agrees with this module's and no reprojection is needed there.
    Elevation is untouched; only x, y move.
    """
    def pt(x: float, y: float) -> list[float]:
        lon, lat = from_utm(x, y, zone, south)
        lx, ly = to_local(lon, lat, origin[0], origin[1])
        return [round(lx, 2), round(ly, 2)]

    cs2 = [{"elev": c["elev"], "segs": [[pt(x, y) for x, y in seg] for seg in c["segs"]]}
           for c in cs]
    pts2 = [[*pt(x, y), z] for x, y, z in pts]
    mesh2 = [[pt(x, y) for x, y in run] for run in mesh]
    return cs2, pts2, mesh2


def voids_inside(terrain: Terrain, boundary) -> int:
    """Lattice cells inside the boundary with no DEM value.

    The lattice runs past the site by the pad, and the reprojected source window
    does not reach every corner of it, so ``Terrain.voids`` is normally non-zero
    and entirely outside the site. Only the cells inside the boundary matter.
    """
    import numpy as np
    from ..core.geometry import points_in_polygon

    gx, gy = np.meshgrid(np.asarray(terrain.xs), np.asarray(terrain.ys))
    return int((points_in_polygon(gx, gy, boundary) & ~np.isfinite(terrain.z)).sum())


def datum_tie(terrain: Terrain, bores, limit_m: float = TIE_LIMIT_M) -> DatumTie | None:
    """Compare the DEM with the bore ground levels.

    The median residual is the datum shift — GLO-30 heights are on EGM2008 and
    site RLs are on a local benchmark, so a constant offset is expected and
    harmless. The interesting result is whether every bore agrees with it.

    The offset is a median so one bore under a tree cannot poison it. The
    *verdict*, though, is the worst single deviation, not the MAD: MAD has a 50%
    breakdown point, so it would shrug off a third of the bores sitting on
    canopy — which is precisely the contamination this check exists to catch.
    """
    pairs: list[tuple[str, float]] = []
    for b in bores:
        if getattr(b, "ground_rl", None) is None:
            continue
        v = terrain.sample(float(b.x), float(b.y))
        if v is not None:
            pairs.append((str(b.id), v - float(b.ground_rl)))
    if not pairs:
        return None
    res = [d for _, d in pairs]
    off = median(res)
    worst = max(abs(d - off) for d in res)
    outliers = [b for b, d in pairs if abs(d - off) > limit_m]
    # MAD carries the normal-consistency factor, which on two or three residuals can
    # exceed the largest deviation it is meant to describe. Report it only when it means
    # something; the verdict never depends on it.
    scatter = (median(abs(d - off) for d in res) * 1.4826
               if len(res) >= MIN_TIE_BORES else None)
    return DatumTie(off, worst, pairs, outliers, not outliers, scatter)


def to_kml(terrain: Terrain, contour_list, points, boundary, *,
           name: str | None = None, note: str = "") -> str:
    """The generated ground as a KML document, for the user to look at.

    Geometry comes back from project metres to WGS84 through
    :func:`io.kml.from_utm`, so this needs no GDAL and the result drops straight
    into the browser's existing OpenLayers KML viewer.
    """
    from xml.sax.saxutils import escape

    from .kml import from_utm

    zone, south = terrain.zone, terrain.south

    def ll(seq):
        return " ".join(f"{lon:.8f},{lat:.8f},0"
                        for lon, lat in (from_utm(x, y, zone, south) for x, y in seq))

    levels = [c["elev"] for c in contour_list]
    lo, hi = (min(levels), max(levels)) if levels else (0.0, 0.0)

    def kind(name: str) -> str:
        # ExtendedData rather than the folder, because a KML reader hands
        # ExtendedData back as a feature property while folders are structure the
        # reader flattens away — this is what lets the viewer map features to roles.
        return (f'<ExtendedData><Data name="kind"><value>{name}</value></Data>'
                "</ExtendedData>")

    lines = []
    for c in contour_list:
        major = abs(c["elev"] % 5.0) < 1e-6
        for seg in c["segs"]:
            lines.append(
                f"<Placemark><name>{c['elev']:g} m</name>"
                f"<styleUrl>#{'major' if major else 'minor'}</styleUrl>"
                f"{kind('contour')}"
                f"<LineString><tessellate>1</tessellate>"
                f"<coordinates>{ll(seg)}</coordinates></LineString></Placemark>")

    pins = []
    for x, y, z in points:
        lon, lat = from_utm(x, y, zone, south)
        pins.append(f"<Placemark><name>{z:.2f}</name><styleUrl>#pt</styleUrl>"
                    f"{kind('point')}"
                    f"<Point><coordinates>{lon:.8f},{lat:.8f},0</coordinates></Point></Placemark>")

    mesh = [f'<Placemark><styleUrl>#grid</styleUrl>{kind("grid")}'
            f"<LineString><tessellate>1</tessellate>"
            f"<coordinates>{ll(run)}</coordinates></LineString></Placemark>"
            for run in grid_lines(terrain, boundary)]

    title = escape(name or f"Generated ground {lo:g}-{hi:g} m")
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
        f"<name>{title}</name>"
        f"<description>{escape(note or SOURCE)}</description>"
        '<Style id="major"><LineStyle><color>ff1e40a0</color><width>2.4</width></LineStyle></Style>'
        '<Style id="minor"><LineStyle><color>ff3e6c8c</color><width>1.1</width></LineStyle></Style>'
        '<Style id="bnd"><LineStyle><color>ff2222dd</color><width>3</width></LineStyle>'
        "<PolyStyle><fill>0</fill></PolyStyle></Style>"
        '<Style id="pt"><IconStyle><scale>0.35</scale><Icon><href>'
        "http://maps.google.com/mapfiles/kml/shapes/placemark_circle.png"
        "</href></Icon></IconStyle><LabelStyle><scale>0</scale></LabelStyle></Style>"
        # A light grey line the contours sit on top of. Half-opaque rather than the
        # faint hairline Google Earth can carry: the browser draws this over an OSM
        # basemap, where anything lighter disappears entirely.
        '<Style id="grid"><LineStyle><color>806a6a6a</color><width>1</width></LineStyle></Style>'
        "<Placemark><name>Site boundary</name><styleUrl>#bnd</styleUrl>"
        f"{kind('boundary')}"
        "<Polygon><tessellate>1</tessellate><outerBoundaryIs><LinearRing>"
        f"<coordinates>{ll(list(boundary) + [boundary[0]])}</coordinates>"
        "</LinearRing></outerBoundaryIs></Polygon></Placemark>"
        f"<Folder><name>Sampling grid ({terrain.grid_m:g} m, {len(mesh)} lines)</name>"
        f"{''.join(mesh)}</Folder>"
        f"<Folder><name>Contours ({len(lines)} lines, {lo:g}-{hi:g} m)</name>"
        f"{''.join(lines)}</Folder>"
        f"<Folder><name>Elevation points ({len(pins)})</name>"
        f"{''.join(pins)}</Folder>"
        "</Document></kml>")


def provenance(terrain: Terrain, interval_m: float, tie: DatumTie | None) -> dict:
    """What the report has to be able to state about where the ground came from."""
    return {
        "source": SOURCE,
        "model": "DSM",
        "bareEarth": False,
        "nativeResolutionM": NATIVE_M,
        "gridM": terrain.grid_m,
        "oversampleFactor": round(NATIVE_M / terrain.grid_m, 2),
        "contourIntervalM": interval_m,
        "verticalDatum": "EGM2008" if tie is None else "site datum (tied to bores)",
        "crs": terrain.crs,
        "tiles": terrain.tiles,
        "voidCells": terrain.voids,
        "fetched": terrain.fetched,
        "datumTie": tie.as_dict() if tie else None,
        "note": (f"Lattice interpolated to {terrain.grid_m:g} m from {NATIVE_M:g} m "
                 f"Copernicus posts; horizontal detail below {NATIVE_M:g} m is "
                 f"interpolation, not measurement."),
    }
