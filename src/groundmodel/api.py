"""HTTP API for the Cut & Fill UI.

The browser keeps the drawing, the validation and the payload; this service
keeps the algorithms. It runs on the standard library alone (``python -m
groundmodel.api``), and exposes the same routes through FastAPI when that is
installed (``create_fastapi_app()``), so a deployment can pick either.

Routes
------
GET  /health              liveness + engine version
GET  /methods             the methods on offer and the default options
POST /calculate           body: {"payload": <UI payload>, "methods": [...], "options": {...}}
                          (a bare UI payload with a top-level "methods" list is accepted too)
POST /template/borelogs   body: {"bores": ["BH1", …], "project": "EW-01"} → .xlsx bore-log template
POST /report              body: {"payload": ..., "method": "average"|"simpson"|"surface", "methods": [...], "options": {...}}
                          → application/pdf: that method's report, titled with the project and a timestamp,
                            with the data, plan, and the entire calculation and values used
POST /boundary            body: {"file": <base64 .kml/.kmz>} → the outlines in the file, ranked,
                          projected into the UTM zone of the site
POST /terrain             body: {"lonlat": [[lon, lat], …], "bores": [...]} → contours and lattice
                          heights from the Copernicus GLO-30 DEM, for a site with no survey.
                          A drawing sends {"boundary": [[x, y], …], "epsg": "EPSG:32644"}
                          instead — project metres plus the CRS they are drawn in
"""
from __future__ import annotations

import base64
import binascii
import json
import re
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .config import EngineConfig
from .core.methods import METHODS, MethodOptions, calculate, prepare
from .io.payload import site_from_payload
from .validation import blockers, validate_site

VERSION = "0.5.0"


class ApiError(Exception):
    def __init__(self, status: int, message: str, **extra):
        super().__init__(message)
        self.status = status
        self.body = {"error": message, **extra}


def describe_methods() -> dict:
    o = MethodOptions()
    return {
        "version": VERSION,
        "methods": [
            {"id": "average", "label": METHODS["average"],
             "summary": "Exact footprint area × mean of the spot depths on a regular lattice."},
            {"id": "simpson", "label": METHODS["simpson"],
             "summary": "Cut areas on equally spaced parallel sections combined with Simpson's rule."},
            {"id": "surface", "label": METHODS["surface"],
             "summary": "Exact prism volumes on a TIN of the contours, clipped to the footprint."},
        ],
        "defaultOptions": {
            "sectionSpacingM": o.section_spacing_m, "sectionAxis": o.section_axis,
            "sectionSampleM": o.section_sample_m, "latticeM": None,
            "tinPointStepM": o.tin_point_step_m, "tinMinAreaM2": o.tin_min_area_m2,
        },
        "requiresBoreData": False,
        "materialSplitRequiresBoreData": True,
    }


def _load(body: dict, preloaded_site=None):
    """Common front half: payload → validated site, method list, options.

    `preloaded_site` lets a caller that already built a `SiteModel` outside the
    payload — the CLI's `report --boreholes`, which merges a workbook into the
    site before reporting — skip `site_from_payload` and validate/calculate
    against that site instead, without duplicating this function's checks.
    """
    if not isinstance(body, dict):
        raise ApiError(400, "Request body must be a JSON object.")
    payload = body.get("payload", body)
    methods = body.get("methods") or payload.get("methods") or list(METHODS)
    options = body.get("options") or payload.get("calculationOptions") or {}
    if not isinstance(methods, list) or not methods:
        raise ApiError(400, "Choose at least one method.", methods=list(METHODS))
    bad = [m for m in methods if m not in METHODS]
    if bad:
        raise ApiError(400, f"Unknown method(s): {', '.join(map(str, bad))}", methods=list(METHODS))
    if preloaded_site is not None:
        site = preloaded_site
    else:
        try:
            site = site_from_payload(payload)
        except (KeyError, TypeError, ValueError) as exc:
            raise ApiError(400, f"Payload could not be read: {exc}")
    try:
        issues = validate_site(site)
    except (TypeError, KeyError, AttributeError) as exc:
        raise ApiError(422, f"Payload has a missing or null value the engine cannot validate: {type(exc).__name__}: {exc}. "
                            "Check bore ground levels, bore logs and the basement levels in the UI.")
    hard = blockers(issues)
    if hard:
        raise ApiError(422, "Payload failed validation.",
                       blockers=[i.message for i in hard],
                       warnings=[i.message for i in issues if i.severity == "warning"])
    return payload, site, methods, options, issues


def handle_calculate(body: dict, config: EngineConfig | None = None) -> dict:
    """Validate the payload, run the requested methods, return the JSON result."""
    payload, site, methods, options, issues = _load(body)
    t0 = time.perf_counter()
    try:
        result = calculate(site, config or EngineConfig(), methods, options)
    except ValueError as exc:
        raise ApiError(422, str(exc))
    result["warnings"] = [i.message for i in issues if i.severity == "warning"]
    result["engine"] = {"version": VERSION, "seconds": round(time.perf_counter() - t0, 3)}
    return result


def handle_template(body: dict) -> tuple[bytes, str]:
    """Excel bore-log template pre-filled with the drawing's bore numbers."""
    from .report.logtemplate import build_log_template
    if not isinstance(body, dict):
        raise ApiError(400, "Request body must be a JSON object.")
    ids = [str(b) for b in (body.get("bores") or []) if str(b).strip()]
    project = str(body.get("project") or "")
    data = build_log_template(ids, project)
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", project).strip("_") or "cutfill"
    return data, f"{safe}_bore-log-template.xlsx"


def _file_bytes(body: dict, field: str = "file") -> bytes:
    if not isinstance(body, dict):
        raise ApiError(400, "Request body must be a JSON object.")
    raw = body.get(field)
    if not isinstance(raw, str) or not raw.strip():
        raise ApiError(400, f'Send the file base64-encoded in "{field}".')
    if "," in raw[:64] and raw.lstrip().startswith("data:"):
        raw = raw.split(",", 1)[1]              # data: URL from a browser FileReader
    try:
        return base64.b64decode(raw, validate=False)
    except (binascii.Error, ValueError) as exc:
        raise ApiError(400, f"Could not decode the file: {exc}")


def handle_boundary(body: dict) -> dict:
    """Read the outlines out of a KML/KMZ and project them into the site's UTM zone.

    Returns every candidate rather than choosing: KML has no notion of "the site
    boundary", and picking the wrong parcel stays invisible until someone has
    priced the earthworks off it.
    """
    from .io import kml

    data = _file_bytes(body)
    if len(data) > Handler.max_body:
        raise ApiError(413, "File is too large.")
    try:
        found, crs, zone, warnings = kml.candidates(data)
    except ValueError as exc:
        raise ApiError(422, str(exc))
    except Exception as exc:
        raise ApiError(422, f"The file could not be read as KML/KMZ: {type(exc).__name__}: {exc}")

    return {
        "crs": crs, "utmZone": zone, "suggested": 0,
        "candidates": [c.as_dict(i) for i, c in enumerate(found)],
        "warnings": warnings,
        "source": {"file": body.get("name"), "kind": "kml"},
    }


def handle_terrain(body: dict) -> dict:
    """Contours and lattice heights from the public DEM, for a site with no survey.

    The response's ``survey`` block is shaped so a client can splice it straight
    into its payload, and ``provenance`` carries what the report has to state
    about where the ground surface came from.
    """
    from .io import terrain as T
    from .io.kml import to_utm, utm_zone
    from .models import BorePoint

    from .io.kml import from_utm, utm_from_epsg, utm_plausible

    if not isinstance(body, dict):
        raise ApiError(400, "Request body must be a JSON object.")
    lonlat = [(float(p[0]), float(p[1])) for p in body.get("lonlat") or []]

    # A drawing states its boundary in project metres, not lon/lat, so it sends the ring
    # and the CRS it was drawn in. KML keeps sending "lonlat" — the spec makes that
    # unambiguous — and everything past this point is the same for both.
    if not lonlat and body.get("boundary"):
        try:
            ring = [(float(p[0]), float(p[1])) for p in body["boundary"]]
        except (TypeError, ValueError, IndexError) as exc:
            raise ApiError(400, f'"boundary" must be [[x, y], …]: {exc}')
        if len(ring) < 3:
            raise ApiError(400, "Send a boundary of at least three points.")
        if not body.get("epsg"):
            raise ApiError(400, 'A projected boundary needs the CRS it is drawn in, '
                                'e.g. "epsg": "EPSG:32644". Nothing is guessed: the wrong '
                                "zone returns plausible elevations for the wrong place.")
        try:
            zone, south = utm_from_epsg(body["epsg"])
        except ValueError as exc:
            raise ApiError(422, str(exc))
        bad = [p for p in ring if not utm_plausible(p[0], p[1], south)]
        if bad:
            raise ApiError(422,
                           f"These coordinates do not read as {body['epsg']} eastings and "
                           f"northings (e.g. {bad[0][0]:.1f}, {bad[0][1]:.1f}) — the drawing is "
                           "probably on a local site grid, which cannot be located on the DEM.")
        lonlat = [from_utm(x, y, zone, south) for x, y in ring]

    if len(lonlat) < 3:
        raise ApiError(400, 'Send the boundary as WGS84 "lonlat": [[lon, lat], …], or as '
                            '"boundary" + "epsg" when it is in project metres.')

    grid = float(body.get("gridM") or T.DEFAULT_GRID_M)
    interval = float(body.get("contourIntervalM") or T.DEFAULT_INTERVAL_M)
    pad = float(body.get("padM") or T.DEFAULT_PAD_M)
    if not 1.0 <= grid <= 100.0:
        raise ApiError(400, '"gridM" must be between 1 and 100.')
    if not 0.1 <= interval <= 50.0:
        raise ApiError(400, '"contourIntervalM" must be between 0.1 and 50.')

    warnings: list[str] = []
    if interval < 1.0:
        warnings.append(f"A {interval:g} m contour interval is finer than GLO-30's vertical "
                        "accuracy (about 2-4 m) supports; 1 m or coarser is defensible.")

    try:
        t0 = time.perf_counter()
        ground = T.fetch(lonlat, grid_m=grid, pad_m=pad)
    except T.TerrainUnavailable as exc:
        raise ApiError(503, str(exc))
    except (ValueError, OSError) as exc:
        raise ApiError(502, f"DEM could not be read: {exc}")

    bores = [BorePoint(id=str(b.get("id") or f"BH{i + 1}"), x=float(b["x"]), y=float(b["y"]),
                       ground_rl=float(b["groundRL"]))
             for i, b in enumerate(body.get("bores") or [])
             if b.get("x") is not None and b.get("y") is not None
             and b.get("groundRL") is not None]
    tie = T.datum_tie(ground, bores)
    if tie:
        ground.shift(tie.offset_m)
        warnings.append(tie.note)
    else:
        warnings.append("No bore ground levels were supplied, so the DEM keeps its own "
                        "vertical datum (EGM2008); it will not agree with site RLs until "
                        "it is tied to a bore or a benchmark.")

    zone, _ = utm_zone(sum(p[0] for p in lonlat) / len(lonlat),
                       sum(p[1] for p in lonlat) / len(lonlat))
    south = sum(p[1] for p in lonlat) / len(lonlat) < 0
    boundary = [to_utm(lon, lat, zone, south) for lon, lat in lonlat]

    cs = T.contours(ground, interval, boundary)
    pts = T.survey_points(ground, boundary)
    if not pts:
        raise ApiError(502, "The DEM returned no usable heights inside the boundary.")
    over = T.NATIVE_M / grid
    if over > 10.0:
        warnings.append(
            f"A {grid:g} m lattice is {over:.0f}x finer than the {T.NATIVE_M:g} m DEM it is "
            f"drawn from, so {len(pts):,} points carry no more detail than the "
            f"{max(1, round(len(pts) / (over * over))):,} that a {T.NATIVE_M:g} m grid would "
            "give — and a document that size is slow to draw.")
    gaps = T.voids_inside(ground, boundary)
    if gaps:
        warnings.append(f"{gaps} lattice cell(s) inside the boundary had no DEM value "
                        f"({gaps / (gaps + len(pts)):.1%} of the site) and were left out.")

    zs = [p[2] for p in pts]
    prov = T.provenance(ground, interval, tie)
    # the sampling lattice itself, so a client can draw what the points sit on — the same
    # mesh the KML carries, in project metres alongside the contours
    mesh = [[[round(float(x), 2), round(float(y), 2)] for x, y in run]
            for run in T.grid_lines(ground, boundary)]

    # `boundary` above is UTM — the frame this whole module works in, and the one a
    # drawing's own local coordinates are already required to match (its EPSG zone
    # says so). A KML-sourced boundary is different: the caller's own boundary sits in
    # a small local tangent-plane frame (see io.kml.to_local), not UTM, so the contours,
    # points and grid this endpoint hands back have to move into that same frame too —
    # otherwise the caller ends up interpolating a UTM-scale point cloud against a
    # near-zero-scale grid, which silently collapses to one flat nearest-neighbour value.
    # `localOrigin` — [lon, lat] — is how the caller says which frame that is.
    local_origin = body.get("localOrigin")
    out_cs, out_pts, out_mesh = cs, pts, mesh
    if local_origin:
        try:
            origin = (float(local_origin[0]), float(local_origin[1]))
        except (TypeError, ValueError, IndexError) as exc:
            raise ApiError(400, f'"localOrigin" must be [lon, lat]: {exc}')
        out_cs, out_pts, out_mesh = T.reprojected(cs, pts, mesh, zone=zone, south=south, origin=origin)

    out = {
        "survey": {
            "contours": out_cs,
            "surveyPoints": out_pts,
            "gridLines": out_mesh,
            "contourIntervalM": interval,
            "groundElevationRangeM": [round(min(zs), 3), round(max(zs), 3)],
        },
        "provenance": prov,
        "warnings": warnings,
        "engine": {"version": VERSION, "seconds": round(time.perf_counter() - t0, 3)},
    }
    if body.get("kml"):
        # always the geographic (UTM-derived) version, whatever `localOrigin` said —
        # this is for a human to look at on a map, not for the calculation
        out["kml"] = T.to_kml(
            ground, cs, pts, boundary,
            name=body.get("name") or "Generated ground",
            note=f"{prov['source']} - {prov['note']} "
                 f"Contour interval {interval:g} m. Fetched {prov['fetched']}.")
    return out


def handle_report(body: dict, config: EngineConfig | None = None, *,
                  preloaded_site=None, borehole_source: dict | None = None) -> tuple[bytes, str, str]:
    """Run the methods and render one of them as a report.

    `format` chooses the document: "html" (default) is the styled Excavation Volume
    Report — a self-contained page that prints to PDF from the browser — and "pdf"
    is the plain matplotlib rendering kept for scripted use.

    `preloaded_site` and `borehole_source` carry a borehole workbook merged in by
    the caller (the CLI's `report --boreholes`) through to the HTML report's
    Inputs section; both are ignored for the plain-PDF format.
    Returns (bytes, file name, media type).
    """
    payload, site, methods, options, issues = _load(body, preloaded_site)
    fmt = str(body.get("format") or "html").lower()
    if fmt not in ("html", "pdf"):
        raise ApiError(400, 'Report "format" must be "html" or "pdf".')
    method = body.get("method") or (methods[0] if len(methods) == 1 else None)
    if method not in METHODS:
        raise ApiError(400, "Say which method to report: \"method\": \"average\" | \"simpson\" | \"surface\".")
    if method not in methods:
        methods = [method] + [m for m in methods]
    cfg = config or EngineConfig()
    try:
        ctx = prepare(site, cfg)
        result = calculate(site, cfg, methods, options, context=ctx)
    except ValueError as exc:
        raise ApiError(422, str(exc))
    result["warnings"] = [i.message for i in issues if i.severity == "warning"]
    now = datetime.now()
    pid = (payload.get("project") or {}).get("id") or site.project.id or "cutfill"
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", str(pid)).strip("_") or "cutfill"
    stem = f"{safe}_{method}_{now.strftime('%Y%m%d-%H%M')}"
    if fmt == "pdf":
        from .report.methodpdf import build_method_pdf
        data = build_method_pdf(site, payload, result, method, ctx, generated=now, engine_version=VERSION)
        return data, f"{stem}.pdf", "application/pdf"
    from .report.htmlreport import build_method_html
    html = build_method_html(site, payload, result, method, ctx, generated=now,
                             engine_version=VERSION, config=cfg, borehole_source=borehole_source)
    return html.encode("utf-8"), f"{stem}.html", "text/html; charset=utf-8"


# --------------------------------------------------------------------------- #
#  Standard-library server
# --------------------------------------------------------------------------- #

class Handler(BaseHTTPRequestHandler):
    server_version = f"groundmodel/{VERSION}"
    max_body = 64 * 1024 * 1024

    def _send(self, status: int, body: dict):
        data = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self._cors()
        self.end_headers()
        self.wfile.write(data)

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Expose-Headers", "Content-Disposition")

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        if path in ("/", "/health"):
            self._send(200, {"ok": True, "service": "groundmodel", "version": VERSION})
        elif path == "/methods":
            self._send(200, describe_methods())
        else:
            self._send(404, {"error": f"No route {path}"})

    def _send_file(self, data: bytes, name: str, mime: str = "application/pdf"):
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Disposition", f'attachment; filename="{name}"')
        self.send_header("Content-Length", str(len(data)))
        self._cors()
        self.send_header("Access-Control-Expose-Headers", "Content-Disposition")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        path = self.path.split("?", 1)[0].rstrip("/")
        if path not in ("/calculate", "/report", "/template/borelogs", "/boundary", "/terrain"):
            self._send(404, {"error": f"No route {path}"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > self.max_body:
            self._send(413 if length > self.max_body else 400, {"error": "Missing or oversized body."})
            return
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except json.JSONDecodeError as exc:
            self._send(400, {"error": f"Body is not valid JSON: {exc}"})
            return
        try:
            if path == "/report":
                data, name, mime = handle_report(body, self.server.config)
                self._send_file(data, name, mime)
            elif path == "/template/borelogs":
                data, name = handle_template(body)
                self._send_file(data, name, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            elif path == "/boundary":
                self._send(200, handle_boundary(body))
            elif path == "/terrain":
                self._send(200, handle_terrain(body))
            else:
                self._send(200, handle_calculate(body, self.server.config))
        except ApiError as exc:
            self._send(exc.status, exc.body)
        except Exception as exc:  # pragma: no cover - surfaced to the client rather than dropped
            self._send(500, {"error": f"Calculation failed: {type(exc).__name__}: {exc}"})

    def log_message(self, fmt, *args):
        if getattr(self.server, "quiet", False):
            return
        super().log_message(fmt, *args)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, addr, config: EngineConfig | None = None, quiet: bool = False):
        super().__init__(addr, Handler)
        self.config = config or EngineConfig()
        self.quiet = quiet


def serve(host: str = "127.0.0.1", port: int = 8765, config: EngineConfig | None = None,
          quiet: bool = False) -> None:
    srv = Server((host, port), config, quiet)
    if not quiet:
        print(f"groundmodel API {VERSION} listening on http://{host}:{port}  (POST /calculate)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


# --------------------------------------------------------------------------- #
#  FastAPI, when available
# --------------------------------------------------------------------------- #

def create_fastapi_app(config: EngineConfig | None = None):
    """Same routes on FastAPI: ``uvicorn groundmodel.api:app``."""
    from fastapi import FastAPI, Request
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.responses import JSONResponse

    cfg = config or EngineConfig()
    app = FastAPI(title="groundmodel", version=VERSION)
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

    @app.get("/health")
    def health():
        return {"ok": True, "service": "groundmodel", "version": VERSION}

    @app.get("/methods")
    def methods():
        return describe_methods()

    @app.post("/calculate")
    async def calc(request: Request):
        try:
            return handle_calculate(await request.json(), cfg)
        except ApiError as exc:
            return JSONResponse(exc.body, status_code=exc.status)

    @app.post("/boundary")
    async def boundary(request: Request):
        try:
            return handle_boundary(await request.json())
        except ApiError as exc:
            return JSONResponse(exc.body, status_code=exc.status)

    @app.post("/terrain")
    async def terrain(request: Request):
        try:
            return handle_terrain(await request.json())
        except ApiError as exc:
            return JSONResponse(exc.body, status_code=exc.status)

    @app.post("/template/borelogs")
    async def template(request: Request):
        from fastapi.responses import Response
        try:
            data, name = handle_template(await request.json())
        except ApiError as exc:
            return JSONResponse(exc.body, status_code=exc.status)
        return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{name}"',
                                 "Access-Control-Expose-Headers": "Content-Disposition"})

    @app.post("/report")
    async def report(request: Request):
        from fastapi.responses import Response
        try:
            data, name, mime = handle_report(await request.json(), cfg)
        except ApiError as exc:
            return JSONResponse(exc.body, status_code=exc.status)
        return Response(data, media_type=mime,
                        headers={"Content-Disposition": f'attachment; filename="{name}"',
                                 "Access-Control-Expose-Headers": "Content-Disposition"})

    return app


try:  # module-level app for `uvicorn groundmodel.api:app`
    app = create_fastapi_app()
except Exception:  # FastAPI not installed
    app = None


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Serve the groundmodel calculation API.")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--cell", type=float, default=1.0, help="engine grid cell size, m")
    a = ap.parse_args()
    serve(a.host, a.port, EngineConfig(cell_size=a.cell))
