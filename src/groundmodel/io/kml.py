"""Read a site boundary out of a KML or KMZ file.

KML is a presentation format: it has no notion of "the site boundary", only a
bag of placemarks. So this returns every closed outline it finds as a
*candidate*, ranked, and leaves the choice to the caller — silently picking the
wrong parcel is the one failure mode that survives all the way to a priced
quantity.

Coordinates in KML are always WGS84 lon,lat[,alt] (the spec mandates it), so
the working CRS can be derived from the outline itself: the UTM zone of its
centroid. Altitude is ignored — under the usual ``clampToGround`` it is a
display artefact, not a surveyed level.

Standard library only: no GDAL, no network.
"""
from __future__ import annotations

import io
import math
import re
import zipfile
from dataclasses import dataclass

from ..core.geometry import clean_polygon, polygon_area

# WGS84 / UTM
_A = 6378137.0
_F = 1.0 / 298.257223563
_E2 = _F * (2.0 - _F)
_K0 = 0.9996

_DOCTYPE = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.I)

# Names that say "this is the outline" beat names that merely say "this is land":
# a file often holds several parcels, and every one of them is a "plot".
_STRONG = re.compile(r"boundar|perimeter|outline|extent", re.I)
_WEAK = re.compile(r"\b(site|plot|parcel|land|property)\b", re.I)


def _name_score(name: str) -> int:
    if _STRONG.search(name or ""):
        return 2
    if _WEAK.search(name or ""):
        return 1
    return 0

MAX_ENTRIES = 64
MAX_UNPACKED = 64 * 1024 * 1024


@dataclass
class Candidate:
    """One closed outline found in the file."""
    name: str
    kind: str                       # Polygon | LineString
    lonlat: list[tuple[float, float]]
    points: list[tuple[float, float]]      # projected, metres
    area_m2: float
    has_holes: bool
    was_closed: bool                # the source ring was explicitly closed

    def as_dict(self, index: int) -> dict:
        return {
            "index": index, "name": self.name, "kind": self.kind,
            "areaM2": round(self.area_m2, 2),
            "areaHa": round(self.area_m2 / 10_000.0, 4),
            "vertices": len(self.points),
            "hasHoles": self.has_holes, "wasClosed": self.was_closed,
            "points": [[round(x, 3), round(y, 3)] for x, y in self.points],
            "lonlat": [[round(a, 8), round(b, 8)] for a, b in self.lonlat],
        }


# --------------------------------------------------------------------------- #
#  Projection — WGS84 geographic to UTM (Snyder series, sub-mm within a zone)
# --------------------------------------------------------------------------- #

def utm_zone(lon: float, lat: float) -> tuple[int, str]:
    """UTM zone number and EPSG code for a lon/lat."""
    zone = int((lon + 180.0) // 6.0) + 1
    zone = min(60, max(1, zone))
    return zone, f"EPSG:{(32600 if lat >= 0 else 32700) + zone}"


def utm_from_epsg(code) -> tuple[int, bool]:
    """UTM zone and hemisphere behind an EPSG code, e.g. "EPSG:32644" → (44, False).

    Only the WGS84 UTM blocks are accepted (326xx north, 327xx south). Anything
    else — a national grid, a local site grid, a geographic CRS — has no business
    being read as UTM, so it is refused rather than silently mis-projected.
    """
    text = str(code).strip().upper().replace("EPSG:", "").strip()
    if not text.isdigit():
        raise ValueError(f'"{code}" is not an EPSG code like "EPSG:32644".')
    n = int(text)
    zone = n % 100
    band = n // 100
    if band not in (326, 327) or not 1 <= zone <= 60:
        raise ValueError(
            f"EPSG:{n} is not a WGS84 UTM zone. The DEM lookup needs the drawing in "
            "UTM — EPSG:326nn north or EPSG:327nn south (Hyderabad is EPSG:32644).")
    return zone, band == 327


def utm_plausible(x: float, y: float, south: bool = False) -> bool:
    """Do these read as a UTM easting/northing at all?

    A local site grid with an invented origin (a few thousand metres, say) would
    otherwise project to somewhere real and return elevations for it.
    """
    if not 100_000.0 <= x <= 900_000.0:
        return False
    return 0.0 <= y <= 10_000_000.0


def to_utm(lon: float, lat: float, zone: int, south: bool | None = None) -> tuple[float, float]:
    """Forward UTM projection. Returns easting, northing in metres.

    `south` selects the false northing. It defaults to this point's own
    hemisphere; pass it explicitly for a ring that straddles the equator, so
    every vertex lands on one consistent origin.
    """
    if south is None:
        south = lat < 0.0
    lon0 = math.radians(zone * 6.0 - 183.0)
    phi, lam = math.radians(lat), math.radians(lon)
    ep2 = _E2 / (1.0 - _E2)
    sin_p, cos_p, tan_p = math.sin(phi), math.cos(phi), math.tan(phi)

    n = _A / math.sqrt(1.0 - _E2 * sin_p * sin_p)
    t = tan_p * tan_p
    c = ep2 * cos_p * cos_p
    a = (lam - lon0) * cos_p
    e4, e6 = _E2 * _E2, _E2 * _E2 * _E2
    m = _A * ((1.0 - _E2 / 4.0 - 3.0 * e4 / 64.0 - 5.0 * e6 / 256.0) * phi
              - (3.0 * _E2 / 8.0 + 3.0 * e4 / 32.0 + 45.0 * e6 / 1024.0) * math.sin(2.0 * phi)
              + (15.0 * e4 / 256.0 + 45.0 * e6 / 1024.0) * math.sin(4.0 * phi)
              - (35.0 * e6 / 3072.0) * math.sin(6.0 * phi))

    x = _K0 * n * (a + (1.0 - t + c) * a ** 3 / 6.0
                   + (5.0 - 18.0 * t + t * t + 72.0 * c - 58.0 * ep2) * a ** 5 / 120.0) + 500000.0
    y = _K0 * (m + n * tan_p * (a * a / 2.0
                                + (5.0 - t + 9.0 * c + 4.0 * c * c) * a ** 4 / 24.0
                                + (61.0 - 58.0 * t + t * t + 600.0 * c - 330.0 * ep2) * a ** 6 / 720.0))
    if south:
        y += 10_000_000.0
    return x, y


def from_utm(x: float, y: float, zone: int, south: bool = False) -> tuple[float, float]:
    """Inverse UTM. Returns lon, lat in degrees.

    The counterpart of :func:`to_utm`, so geometry computed in project metres
    can be written back out as WGS84 — for a KML, or for a web map — without
    pulling in GDAL.
    """
    lon0 = zone * 6.0 - 183.0
    if south:
        y -= 10_000_000.0
    ep2 = _E2 / (1.0 - _E2)
    e4, e6 = _E2 * _E2, _E2 * _E2 * _E2

    m = y / _K0
    mu = m / (_A * (1.0 - _E2 / 4.0 - 3.0 * e4 / 64.0 - 5.0 * e6 / 256.0))
    e1 = (1.0 - math.sqrt(1.0 - _E2)) / (1.0 + math.sqrt(1.0 - _E2))
    phi1 = (mu
            + (3.0 * e1 / 2.0 - 27.0 * e1 ** 3 / 32.0) * math.sin(2.0 * mu)
            + (21.0 * e1 ** 2 / 16.0 - 55.0 * e1 ** 4 / 32.0) * math.sin(4.0 * mu)
            + (151.0 * e1 ** 3 / 96.0) * math.sin(6.0 * mu)
            + (1097.0 * e1 ** 4 / 512.0) * math.sin(8.0 * mu))

    sin1, cos1, tan1 = math.sin(phi1), math.cos(phi1), math.tan(phi1)
    c1 = ep2 * cos1 * cos1
    t1 = tan1 * tan1
    n1 = _A / math.sqrt(1.0 - _E2 * sin1 * sin1)
    r1 = _A * (1.0 - _E2) / (1.0 - _E2 * sin1 * sin1) ** 1.5
    d = (x - 500000.0) / (n1 * _K0)

    phi = phi1 - (n1 * tan1 / r1) * (
        d * d / 2.0
        - (5.0 + 3.0 * t1 + 10.0 * c1 - 4.0 * c1 * c1 - 9.0 * ep2) * d ** 4 / 24.0
        + (61.0 + 90.0 * t1 + 298.0 * c1 + 45.0 * t1 * t1
           - 252.0 * ep2 - 3.0 * c1 * c1) * d ** 6 / 720.0)
    lam = (d
           - (1.0 + 2.0 * t1 + c1) * d ** 3 / 6.0
           + (5.0 - 2.0 * c1 + 28.0 * t1 - 3.0 * c1 * c1
              + 8.0 * ep2 + 24.0 * t1 * t1) * d ** 5 / 120.0) / cos1
    return lon0 + math.degrees(lam), math.degrees(phi)


def to_local(lon: float, lat: float, origin_lon: float, origin_lat: float) -> tuple[float, float]:
    """Local planar [x, y] metres around a given origin — a small-plot approximation
    (accurate to a few centimetres over a plot-sized area), not a real projection.

    This is the exact counterpart of the ``project()`` function in the frontend's
    ``lib/kml.js``, which is what a KML-derived plot boundary is drawn in: same
    formula, same Earth radius. It exists so a generated ground surface's points
    (fetched and computed in real UTM — see ``io/terrain.py``) can be brought into
    that *same* local frame before being merged with the boundary, rather than
    handed over in UTM metres while the boundary sits in this local one. Mixing
    the two is what silently collapses an interpolated surface to one flat value:
    every query point in the (near-zero) local frame ends up nowhere near the
    (hundreds-of-thousands) UTM data cloud it is supposed to interpolate.
    """
    rad = math.pi / 180.0
    x = (lon - origin_lon) * rad * _A * math.cos(origin_lat * rad)
    y = (lat - origin_lat) * rad * _A
    return x, y


# --------------------------------------------------------------------------- #
#  Parsing
# --------------------------------------------------------------------------- #

def kml_bytes(data: bytes) -> bytes:
    """The KML document out of either a bare .kml or a .kmz archive."""
    if not data[:2] == b"PK":
        return data
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ENTRIES:
            raise ValueError(f"KMZ holds {len(infos)} entries; refusing more than {MAX_ENTRIES}.")
        if sum(i.file_size for i in infos) > MAX_UNPACKED:
            raise ValueError("KMZ expands beyond the size limit.")
        names = [i.filename for i in infos if i.filename.lower().endswith(".kml")]
        if not names:
            raise ValueError("KMZ contains no .kml document.")
        # the spec says the first .kml in the archive; doc.kml by convention
        pick = next((n for n in names if n.lower().endswith("doc.kml")), names[0])
        return zf.read(pick)


def _strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _coords(text: str) -> list[tuple[float, float]]:
    """A KML <coordinates> block: whitespace-separated lon,lat[,alt] triples."""
    out: list[tuple[float, float]] = []
    for tok in (text or "").split():
        parts = tok.split(",")
        if len(parts) < 2:
            continue
        try:
            lon, lat = float(parts[0]), float(parts[1])
        except ValueError:
            continue
        if -180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0:
            out.append((lon, lat))
    return out


def _parse(data: bytes):
    if _DOCTYPE.search(data[:16384]):
        raise ValueError("KML carries a DOCTYPE or ENTITY declaration; refusing to parse it.")
    try:
        from defusedxml.ElementTree import fromstring       # noqa: F401
    except ImportError:
        from xml.etree.ElementTree import fromstring
    return fromstring(data)


def candidates(data: bytes) -> tuple[list[Candidate], str, int, list[str]]:
    """Every usable outline in the file, best first.

    Returns (candidates, crs, utm zone, warnings).
    """
    root = _parse(kml_bytes(data))
    warnings: list[str] = []
    found: list[Candidate] = []

    for pm in root.iter():
        if _strip_ns(pm.tag) != "Placemark":
            continue
        name = ""
        for ch in pm:
            if _strip_ns(ch.tag) == "name" and ch.text:
                name = ch.text.strip()
                break

        for geom in pm.iter():
            kind = _strip_ns(geom.tag)
            if kind == "Polygon":
                outer = next((e for e in geom.iter()
                              if _strip_ns(e.tag) == "outerBoundaryIs"), None)
                if outer is None:
                    continue
                ring = next((e for e in outer.iter()
                             if _strip_ns(e.tag) == "coordinates"), None)
                holes = any(_strip_ns(e.tag) == "innerBoundaryIs" for e in geom.iter())
                if ring is None:
                    continue
                found.append(_build(name or "Polygon", "Polygon", _coords(ring.text), holes))
            elif kind == "LineString":
                ring = next((e for e in geom.iter()
                             if _strip_ns(e.tag) == "coordinates"), None)
                if ring is None:
                    continue
                pts = _coords(ring.text)
                if len(pts) >= 4 and _closes(pts):
                    found.append(_build(name or "LineString", "LineString", pts, False))

    found = [c for c in found if c is not None and len(c.points) >= 3]
    if not found:
        raise ValueError("No closed outline found. The file needs a Polygon, or a "
                         "LineString whose last point returns to its first.")

    lons = [p[0] for c in found for p in c.lonlat]
    lats = [p[1] for c in found for p in c.lonlat]
    zone, crs = utm_zone(sum(lons) / len(lons), sum(lats) / len(lats))
    if max(lons) - min(lons) > 3.0:
        warnings.append("The outlines span more than one UTM zone; distances near the "
                        "edge will be distorted.")

    for c in found:
        if c.has_holes:
            warnings.append(f"'{c.name}' has inner rings (holes). Only its outer ring is used.")
        if c.kind == "LineString":
            warnings.append(f"'{c.name}' is a path, not a polygon; it closes on itself so it "
                            "was read as an outline.")

    found.sort(key=lambda c: (_name_score(c.name), c.area_m2), reverse=True)
    return found, crs, zone, warnings


def _closes(pts, tol: float = 1e-9) -> bool:
    return abs(pts[0][0] - pts[-1][0]) < tol and abs(pts[0][1] - pts[-1][1]) < tol


def _build(name: str, kind: str, lonlat, has_holes: bool) -> Candidate | None:
    if len(lonlat) < 3:
        return None
    was_closed = _closes(lonlat)
    lon0 = sum(p[0] for p in lonlat) / len(lonlat)
    lat0 = sum(p[1] for p in lonlat) / len(lonlat)
    zone, _ = utm_zone(lon0, lat0)
    south = lat0 < 0
    projected = clean_polygon([to_utm(lon, lat, zone, south) for lon, lat in lonlat])
    if len(projected) < 3:
        return None
    return Candidate(name=name, kind=kind, lonlat=list(lonlat), points=projected,
                     area_m2=polygon_area(projected), has_holes=has_holes,
                     was_closed=was_closed)


def boundary(data: bytes) -> tuple[list[tuple[float, float]], str, float]:
    """Convenience: the best candidate's projected ring, its CRS and its area."""
    found, crs, _zone, _warn = candidates(data)
    best = found[0]
    return best.points, crs, best.area_m2
