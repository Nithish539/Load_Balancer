"""One PDF per volume method — the dashboard's "Save as PDF".

Built with matplotlib only (no reportlab dependency). Each report carries the
project name and a date-time stamp in its title, the result data, a cut-depth
plan, a method-specific figure, and an appendix with the entire calculation and
every value it used, so the number on page one can be audited from the pages
behind it.
"""
from __future__ import annotations

import io
import textwrap
from datetime import datetime

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402

from ..core.geometry import points_in_polygon, polygon_area  # noqa: E402
from ..core.methods import METHODS, UNCLASSIFIED  # noqa: E402

A4 = (8.27, 11.69)
MARGIN_X = 0.7
TOP = A4[1] - 0.7
BOTTOM = 0.7
MONO = "monospace"
SANS = "sans-serif"

MAT_COLOR = {"FILL": "#8C6D4F", "EARTHWORK": "#2C6E9B", "SOIL": "#2E7D64", "MD_GSS": "#D8A03A", "D_GSS": "#B07A1E",
             "CWR": "#6FA85A", "SOFT_ROCK": "#B58A2A", "SDR": "#4C9BC7", "MWR": "#2E6E9E", "HARD_ROCK": "#A93A22",
             "SWR": "#3B3F8F", UNCLASSIFIED: "#9AA39B"}


def _fmt(v, d=1) -> str:
    if v is None:
        return "—"
    try:
        return f"{float(v):,.{d}f}"
    except (TypeError, ValueError):
        return str(v)


def _text(fig, x_in: float, y_in: float, text: str, **kw):
    """fig.text in inches from the bottom-left corner (matplotlib wants figure fractions)."""
    fig.text(x_in / A4[0], y_in / A4[1], text, **kw)


class Doc:
    """A4 pages with a text cursor. Text is monospace so tables line up."""

    def __init__(self, pdf: PdfPages, header: str):
        self.pdf = pdf
        self.header = header
        self.fig = None
        self.y = TOP
        self.page_no = 0

    # -- page management ---------------------------------------------------
    def new_page(self):
        self.close_page()
        self.page_no += 1
        self.fig = plt.figure(figsize=A4)
        _text(self.fig, MARGIN_X, A4[1] - 0.42, self.header, family=SANS, size=7.5, color="#6F7A70")
        _text(self.fig, A4[0] - MARGIN_X, A4[1] - 0.42, f"page {self.page_no}", family=SANS, size=7.5,
                      color="#6F7A70", ha="right")
        self.fig.add_artist(plt.Line2D([MARGIN_X / A4[0], 1 - MARGIN_X / A4[0]],
                                       [(A4[1] - 0.5) / A4[1]] * 2, color="#D2D9CD", lw=0.6))
        self.y = TOP - 0.15

    def close_page(self):
        if self.fig is not None:
            self.pdf.savefig(self.fig)
            plt.close(self.fig)
            self.fig = None

    def need(self, inches: float):
        if self.fig is None or self.y - inches < BOTTOM:
            self.new_page()

    # -- text ---------------------------------------------------------------
    def h1(self, text: str):
        self.need(0.6)
        _text(self.fig, MARGIN_X, self.y - 0.25, text, family=SANS, size=15, weight="bold", color="#17201B")
        self.y -= 0.5

    def h2(self, text: str):
        self.need(0.45)
        self.y -= 0.08
        _text(self.fig, MARGIN_X, self.y - 0.18, text, family=SANS, size=10.5, weight="bold", color="#1F5C4A")
        self.y -= 0.36

    def para(self, text: str, size: float = 8.2, width: int = 100, color="#17201B"):
        for line in textwrap.wrap(text, width=width) or [""]:
            self.line(line, size=size, family=SANS, color=color)
        self.y -= 0.04

    def line(self, text: str, size: float = 7.6, family: str = MONO, color="#17201B", indent: float = 0.0):
        step = size / 72 * 1.45
        self.need(step)
        _text(self.fig, MARGIN_X + indent, self.y - step * 0.8, text, family=family, size=size, color=color)
        self.y -= step

    def kv(self, rows: list[tuple[str, str]], key_w: int = 34):
        for k, v in rows:
            self.line(f"{k:<{key_w}} {v}")
        self.y -= 0.06

    def table(self, header: list[str], rows: list[list], widths: list[int], align: str | None = None):
        align = align or ("<" + ">" * (len(header) - 1))
        fmt_row = lambda cells: " ".join(f"{str(c):{a}{w}}" for c, a, w in zip(cells, align, widths))
        self.line(fmt_row(header), color="#4C574F")
        self.line("-" * (sum(widths) + len(widths) - 1), color="#B5BFB0")
        for r in rows:
            self.line(fmt_row(r))
        self.y -= 0.08

    def gap(self, inches: float = 0.12):
        self.y -= inches

    # -- figures -----------------------------------------------------------
    def figure(self, height: float, draw):
        """Reserve `height` inches, give `draw(ax)` an axes spanning the text width."""
        self.need(height + 0.1)
        w = A4[0] - 2 * MARGIN_X
        ax = self.fig.add_axes([MARGIN_X / A4[0], (self.y - height) / A4[1], w / A4[0], height / A4[1]])
        draw(ax)
        self.y -= height + 0.12


# --------------------------------------------------------------------------- #

def _material_rows(m: dict, names: dict) -> list[list]:
    tot = m["totalCutM3"] or 1.0
    rows = []
    for code, v in m["excavation"]["byMaterialM3"].items():
        rows.append([names.get(code, code), _fmt(v, 1), _fmt(m["workingArea"]["byMaterialM3"].get(code, 0), 1),
                     _fmt(m["workingStrip"]["byMaterialM3"].get(code, 0), 1), f"{100 * v / tot:5.1f}%"])
    return rows


def _levels_text(payload: dict) -> list[tuple[str, str]]:
    b = payload.get("basements") or {}
    rows = []
    if b.get("mode") == "frl":
        rows.append(("FRL entry", "typed directly"))
    else:
        rows.append(("FRL entry", f"{b.get('count', 0)} basement(s) + {_fmt(b.get('additionalDepthM'), 2)} m additional"))
    for lv in b.get("levels", []):
        rows.append((f"  {lv.get('name', 'L' + str(lv.get('level')))}",
                     f"formation RL {_fmt(lv.get('formationRL'), 2)} m · {_fmt(lv.get('depthM'), 2)} m below road"
                     + (f" · thickness {_fmt(lv.get('thicknessM'), 2)} m" if lv.get("thicknessM") is not None else "")))
    rows.append(("Total depth below road", f"{_fmt(b.get('totalDepthM'), 2)} m"))
    rows.append(("FRL (design surface)", f"RL {_fmt(b.get('frlRL'), 2)} m"))
    return rows


def _setback_text(payload: dict) -> list[tuple[str, str]]:
    sb = payload.get("setbacksM") or {}
    rows = []
    exc = sb.get("excavation")
    src = (payload.get("survey") or {}).get("excavationSource")
    if src == "drawing" or exc is None:
        rows.append(("Excavation boundary", f"from the drawing (layer {(payload.get('survey') or {}).get('excavationLayer') or '—'})"))
    else:
        rows.append(("Excavation setback", f"N {_fmt(exc.get('north'), 2)} · S {_fmt(exc.get('south'), 2)} · "
                                           f"E {_fmt(exc.get('east'), 2)} · W {_fmt(exc.get('west'), 2)} m"))
        rule = sb.get("excavationRule") or {}
        if rule:
            rows.append(("  rule", (f"{_fmt(rule.get('basement1M'), 1)} m for basement 1 + {_fmt(rule.get('perAdditionalBasementM'), 1)} m per "
                                    f"additional basement → {rule.get('basements')} basement(s) = {_fmt(rule.get('derivedM'), 2)} m"
                                    + ("" if rule.get("auto") else " (overridden manually)"))))
    wa = sb.get("workingArea") or {}
    rows.append(("Working-area setback", f"N {_fmt(wa.get('north'), 2)} · S {_fmt(wa.get('south'), 2)} · "
                                         f"E {_fmt(wa.get('east'), 2)} · W {_fmt(wa.get('west'), 2)} m (outward from the excavation line, inside the plot)"))
    return rows


def _plan(ax, ctx, site, m: dict):
    grid, col = ctx.grid, ctx.col
    depth = np.clip(ctx.ground.z - ctx.design_rl, 0.0, None)
    masked = np.where(grid.mask, depth, np.nan)
    minx, maxx, miny, maxy = grid.extent
    im = ax.imshow(masked, origin="lower", extent=(minx, maxx, miny, maxy), cmap="YlOrBr", aspect="equal")
    cb = plt.colorbar(im, ax=ax, fraction=0.035, pad=0.02)
    cb.set_label("cut depth below FRL (m)", size=7)
    cb.ax.tick_params(labelsize=6)
    for poly, style, label in ((site.survey.boundary, dict(color="#17201B", lw=0.9), "plot boundary"),
                               (ctx.exc_poly, dict(color="#A93A22", lw=1.1), "excavation boundary"),
                               (ctx.work_poly, dict(color="#1F5C4A", lw=0.9, ls="--"), "working area")):
        if poly:
            p = np.asarray(list(poly) + [poly[0]])
            ax.plot(p[:, 0], p[:, 1], label=label, **style)
    for b in site.bores:
        ax.plot(b.x, b.y, "o", ms=2.5, color="#17201B")
        ax.annotate(b.id, (b.x, b.y), xytext=(2, 2), textcoords="offset points", size=5)
    ax.set_title(f"Cut-depth plan — FRL RL {ctx.design_rl:.2f} m", size=8)
    ax.tick_params(labelsize=6)
    ax.legend(fontsize=6, loc="lower right")


def _method_figure(ax, method: str, m: dict, ctx, site):
    d = m["detail"]
    if method == "simpson":
        rows = d["sections"]
        ch = [r["chainage"] for r in rows]
        areas = [r["cutAreaM2"] for r in rows]
        colors = ["#1F5C4A" if r["weight"] == 4 else "#63C4A0" if r["weight"] == 2 else "#17201B" for r in rows]
        ax.bar(ch, areas, width=d["spacingM"] * 0.8, color=colors)
        ax.set_xlabel(f"chainage along {'easting' if d['axis'] == 'x' else 'northing'} (m)", size=7)
        ax.set_ylabel("cut area on section (m²)", size=7)
        ax.set_title(f"Simpson's stations — {d['stations']} sections {d['spacingM']:.3f} m apart "
                     f"(weights 1 · 4 · 2 shown dark / green / light)", size=8)
    elif method == "average":
        lattice = d["latticeM"]
        # re-sample the spot depths from the model for the histogram
        from ..core.geometry import Grid
        g = Grid(ctx.exc_poly, lattice)
        X, Y = g.X[g.mask], g.Y[g.mask]
        depth = ctx.col.depth(X, Y)
        ax.hist(depth, bins=40, color="#1F5C4A")
        ax.axvline(d["meanDepthM"], color="#A93A22", lw=1.2, label=f"mean {d['meanDepthM']:.3f} m")
        ax.set_xlabel("spot cut depth (m)", size=7)
        ax.set_ylabel("spots", size=7)
        ax.set_title(f"Average method — {d['spots']:,} spot depths on a {lattice:g} m lattice", size=8)
        ax.legend(fontsize=7)
    else:
        from scipy.spatial import Delaunay
        from ..core.methods import MethodOptions, _tin_points
        P, _ = _tin_points(ctx.col, site, ctx.ground, ctx.exc_poly, MethodOptions(tin_point_step_m=d.get("pointStepM", 2.0)))
        tri = Delaunay(P[:, :2])
        ax.triplot(P[:, 0], P[:, 1], tri.simplices, lw=0.25, color="#4C574F")
        p = np.asarray(list(ctx.exc_poly) + [ctx.exc_poly[0]])
        ax.plot(p[:, 0], p[:, 1], color="#A93A22", lw=1.1)
        ax.set_aspect("equal")
        ax.set_title(f"TIN of the existing ground — {d['tinTriangles']:,} triangles from {d['tinSource']}", size=8)
    ax.tick_params(labelsize=6)


def _working(doc: Doc, method: str, label: str, fp: dict, det: dict, names: dict, design_rl: float):
    """The full arithmetic for one footprint."""
    doc.h2(f"{label} — {fp['areaM2']:,.2f} m² footprint")
    if method == "average":
        doc.kv([
            ("Lattice spacing", f"{det['latticeM']:g} m"),
            ("Spot depths inside footprint (n)", f"{det['spots']:,}"),
            ("Σ cut depth", f"{_fmt(det['sumDepthM'], 3)} m"),
            ("Mean cut depth  d̄ = Σd / n", f"{_fmt(det['sumDepthM'], 3)} / {det['spots']:,} = {_fmt(det['meanDepthM'], 4)} m"),
            ("Depth percentiles p10 / p50 / p90", " / ".join(_fmt(det['depthPercentiles'][str(p)], 3) for p in (10, 50, 90))),
            ("Footprint area  A", f"{fp['areaM2']:,.2f} m²"),
            ("Cut volume  V = A × d̄", f"{fp['areaM2']:,.2f} × {_fmt(det['meanDepthM'], 4)} = {fp['cutM3']:,.2f} m³"),
            ("Fill  (ground below FRL)", f"{fp['fillM3']:,.2f} m³"),
        ])
        rows = [[names.get(c, c), _fmt(t, 4), f"{fp['areaM2']:,.2f}", _fmt(fp['byMaterialM3'].get(c, 0.0), 2)]
                for c, t in det["materialMeanThicknessM"].items() if c in fp["byMaterialM3"]]
        doc.table(["Material", "mean thickness m", "× area m²", "= m³"], rows, [30, 18, 16, 16])
    elif method == "simpson":
        doc.kv([
            ("Sections", f"{det['stations']} at constant {'easting' if det['axis'] == 'x' else 'northing'} ({det['intervals']} intervals)"),
            ("Spacing  d", f"{det['spacingM']:.4f} m (requested {det['requestedSpacingM']:g} m, fitted to an even interval count)"),
            ("Sampling along each section", f"{det['sampleM']:g} m, trapezoidal area"),
            ("Σ wᵢ·Aᵢ", f"{_fmt(det['sumWeightedM2'], 3)} m²"),
            ("Cut volume  V = d/3 · Σ wᵢ·Aᵢ", f"{det['spacingM']:.4f} / 3 × {_fmt(det['sumWeightedM2'], 3)} = {fp['cutM3']:,.2f} m³"),
            ("Fill  (same rule on fill areas)", f"{fp['fillM3']:,.2f} m³"),
        ])
        mats = [c for c in fp["byMaterialM3"]]
        rows = [[names.get(c, c), _fmt(det['sumWeightedByMaterialM2'].get(c, 0.0), 3), f"{det['spacingM']:.4f}/3", _fmt(fp['byMaterialM3'][c], 2)] for c in mats]
        doc.table(["Material", "Σ w·A m²", "× d/3", "= m³"], rows, [30, 18, 12, 16])
        doc.line("Station table (chainage from the first extent; weights 1, 4, 2, … 4, 1):", family=SANS, size=8)
        hdr = ["#", "chainage m", "width m", "cut m²"] + [names.get(c, c)[:10] for c in mats] + ["w", "w·A"]
        widths = [4, 11, 9, 10] + [10] * len(mats) + [2, 11]
        rows = []
        for i, r in enumerate(det["sections"]):
            rows.append([i, _fmt(r["chainage"], 2), _fmt(r["widthM"], 2), _fmt(r["cutAreaM2"], 2)]
                        + [_fmt(r["byMaterialM2"].get(c, 0.0), 2) for c in mats] + [r["weight"], _fmt(r["weightedM2"], 2)])
        doc.table(hdr, rows, widths)
    else:
        doc.kv([
            ("TIN points / triangles", f"{det['tinPoints']:,} / {det['tinTriangles']:,} ({det['tinSource']})"),
            ("Contour sampling step", f"{det.get('pointStepM', 2.0):g} m"),
            ("Prisms integrated exactly", f"{det['exactPrisms']:,} → {_fmt(det['exactVolumeM3'], 2)} m³  (A_tri × mean vertex depth)"),
            ("Boundary / crossing prisms", f"{det['refinedPrisms']:,} refined to ≤ {det['minTriangleM2']:g} m² over {det['refinementLevels']} levels → {_fmt(det['refinedVolumeM3'], 2)} m³"),
            ("Cut volume  V = Σ exact + Σ refined", f"{_fmt(det['exactVolumeM3'], 2)} + {_fmt(det['refinedVolumeM3'], 2)} = {fp['cutM3']:,.2f} m³"),
            ("Fill  (ground below FRL)", f"{fp['fillM3']:,.2f} m³"),
            ("Material split", "each prism's volume shared by the strata thicknesses in the column at its centroid"),
        ])
        rows = [[names.get(c, c), _fmt(v, 2), f"{100 * v / (fp['cutM3'] or 1):5.1f}%"] for c, v in fp["byMaterialM3"].items()]
        doc.table(["Material", "m³", "share"], rows, [30, 16, 8])
    doc.kv([("Mean / max cut depth", f"{_fmt(fp['meanDepthM'], 3)} / {_fmt(fp['maxDepthM'], 3)} m")])


def build_method_pdf(site, payload: dict, result: dict, method: str, ctx, *, generated: datetime | None = None,
                     engine_version: str = "") -> bytes:
    """Render one method's report to PDF bytes."""
    m = next((x for x in result["methods"] if x["method"] == method), None)
    if m is None:
        raise ValueError(f"Method {method} is not in the result.")
    generated = generated or datetime.now()
    stamp = generated.strftime("%Y-%m-%d %H:%M")
    proj = payload.get("project") or {}
    pid, psite = proj.get("id") or site.project.id, proj.get("site") or site.project.site or ""
    title = f"{pid}{' · ' + psite if psite else ''} — {METHODS[method]} — {stamp}"
    names = {x["code"]: x["name"] for x in result.get("materials", [])}
    for x in m.get("materials", []):
        names.setdefault(x["code"], x["name"])

    buf = io.BytesIO()
    with PdfPages(buf) as pdf:
        pdf.infodict().update({"Title": title, "Author": "Cut & Fill module", "Subject": METHODS[method],
                               "CreationDate": generated, "ModDate": generated})
        doc = Doc(pdf, f"Cut & Fill — {pid}{' · ' + psite if psite else ''} — {METHODS[method]} — generated {stamp}")
        doc.new_page()

        # ---- page 1: title + summary ----
        _text(doc.fig, MARGIN_X, doc.y - 0.1, "CUT & FILL · EXCAVATION VOLUME", family=SANS, size=8, color="#1F5C4A", weight="bold")
        doc.y -= 0.3
        doc.h1(f"{pid}{' · ' + psite if psite else ''}")
        _text(doc.fig, MARGIN_X, doc.y - 0.05, METHODS[method], family=SANS, size=12, color="#4C574F")
        doc.y -= 0.35
        doc.kv([
            ("Generated", stamp + (f" · engine v{engine_version}" if engine_version else "")),
            ("Source drawing", f"{(proj.get('source') or {}).get('file') or site.project.source_file or '—'} ({(proj.get('source') or {}).get('kind') or ''})"),
            (f"{(result.get('referenceLevel') or 'road').capitalize()} elevation (reference) / FRL",
             f"RL {_fmt(result.get('referenceRL', result.get('roadRL')), 2)} m / RL {_fmt(result['designRL'], 2)} m"),
        ])
        doc.h2("Result")
        doc.kv([
            ("Total cut — working area (footprint + strip)", f"{m['totalCutM3']:,.1f} m³   over {m['workingArea']['areaM2']:,.1f} m²"),
            ("Cut — excavation boundary (footprint)", f"{m['excavation']['cutM3']:,.1f} m³   over {m['excavation']['areaM2']:,.1f} m²"),
            ("Cut — working strip (priced separately)", f"{m['workingStrip']['cutM3']:,.1f} m³   over {m['workingStrip']['areaM2']:,.1f} m²"),
            ("Fill where ground is below FRL", f"{m['totalFillM3']:,.1f} m³"),
            ("Mean / max cut depth", f"{_fmt(m['workingArea']['meanDepthM'], 2)} / {_fmt(m['workingArea']['maxDepthM'], 2)} m"),
            ("Plot / working area / not excavated", f"{result['areas']['plotM2']:,.1f} / {result['areas']['workingAreaM2']:,.1f} / {result['areas']['notExcavatedM2']:,.1f} m²"),
        ])
        doc.h2("By material")
        doc.table(["Material", "excavation m³", "working m³", "strip m³", "share"],
                  _material_rows(m, names), [34, 16, 14, 12, 8])

        def bar(ax):
            by = m["excavation"]["byMaterialM3"]
            tot = sum(by.values()) or 1
            left = 0
            for c, v in by.items():
                ax.barh([0], [v / tot], left=left, color=MAT_COLOR.get(c, "#888"), label=f"{names.get(c, c)} {v:,.0f} m³")
                left += v / tot
            ax.set_xlim(0, 1); ax.set_yticks([]); ax.set_xticks([])
            for s in ax.spines.values(): s.set_visible(False)
            ax.legend(fontsize=6.5, loc="upper center", bbox_to_anchor=(0.5, -0.1), ncol=min(4, len(by)), frameon=False)
        doc.figure(0.55, bar)
        doc.gap(0.3)
        if m.get("notes"):
            doc.h2("Notes")
            for n in m["notes"]:
                doc.para("• " + n)
        comp = result.get("comparison") or {}
        others = [x for x in result["methods"] if x["method"] != method]
        if others:
            doc.h2("Other methods run on the same input")
            doc.table(["Method", "cut m³", "difference"],
                      [[x["label"], f"{x['totalCutM3']:,.1f}", f"{x['totalCutM3'] - m['totalCutM3']:+,.1f}"] for x in others],
                      [34, 14, 14])
            doc.para(f"Spread across all methods run: {comp.get('spreadM3', 0):,.1f} m³ ({comp.get('spreadPct', 0):.2f} %).", size=7.5)

        # ---- page 2: plan ----
        doc.new_page()
        doc.h1("Plan")
        doc.figure(5.6, lambda ax: _plan(ax, ctx, site, m))
        doc.h2("Method view")
        doc.gap(0.25)
        doc.figure(3.1, lambda ax: _method_figure(ax, method, m, ctx, site))

        # ---- appendix: inputs ----
        doc.new_page()
        doc.h1("Calculation and values used")
        doc.h2("A · Inputs")
        sv = payload.get("survey") or {}
        doc.kv([
            ("Project / site", f"{pid} / {psite or '—'}"),
            ("Drawing", f"{(proj.get('source') or {}).get('file') or '—'}; units {proj.get('units', 'm')}"),
            ("Plot boundary", f"{len(sv.get('boundary', []))} vertices, {result['areas']['plotM2']:,.2f} m²"),
            ("Contours", f"{len(sv.get('contours', []))} strings, interval {_fmt(sv.get('contourIntervalM'), 2)} m, "
                         f"ground RL {_fmt((sv.get('groundElevationRangeM') or [None, None])[0], 2)}–{_fmt((sv.get('groundElevationRangeM') or [None, None])[1], 2)} m"),
            ("Existing ground surface", f"{result['ground']['source']}; RL {_fmt(result['ground']['min'], 2)}–{_fmt(result['ground']['max'], 2)} m, mean {_fmt(result['ground']['mean'], 2)} m"),
            ("Road elevation", f"RL {_fmt(result.get('roadRL'), 2)} m"
                               + (" (reference for every depth)" if (result.get("referenceLevel") or "road") == "road" else "")),
            ("Podium elevation", (f"RL {_fmt(result.get('podiumRL'), 2)} m" if result.get("podiumRL") is not None else "—")
                                 + (" (reference for every depth)" if result.get("referenceLevel") == "podium" else "")),
        ] + _levels_text(payload) + _setback_text(payload) + [
            ("Excavation area", f"{result['areas']['excavationM2']:,.2f} m²"),
            ("Working area (excavation boundary + working-area setback outward) / working strip", f"{result['areas']['workingAreaM2']:,.2f} / {result['areas']['workingStripM2']:,.2f} m²"),
            ("Not excavated (plot − working area)", f"{result['areas']['notExcavatedM2']:,.2f} m²"),
            ("Soil investigation", "used — materials from the bore logs" if result.get("soilInvestigationUsed")
                                   else "not used — whole cut reported as Earthwork"),
        ])
        bores = payload.get("borePoints") or []
        if bores:
            doc.h2(f"Bore points used ({len(bores)})")
            rows = []
            for b in bores:
                prof = " | ".join(
                    f"{_fmt(l.get('fromM'), 2)}–{_fmt(l.get('toM'), 2)} {(l.get('soilType') or '?')}"
                    + (f" ({l['description']})" if l.get("description") else "")
                    for l in b.get("soilProfile", []))
                rows.append([b["id"], _fmt(b.get("x"), 2), _fmt(b.get("y"), 2), _fmt(b.get("groundRL"), 2), _fmt(b.get("depthM"), 1), prof[:58]])
            doc.table(["Bore", "x", "y", "ground RL", "depth", "log (from–to m, type)"], rows, [6, 12, 13, 10, 6, 58], align="<>>>><")
        if result.get("notes") or result.get("warnings"):
            doc.h2("Model notes")
            for n in (result.get("warnings") or []) + (result.get("notes") or []):
                doc.para("• " + n, size=7.5)

        # ---- appendix: the arithmetic ----
        doc.h2("B · Method")
        doc.para(f"{METHODS[method]}.  {m['detail'].get('formula', '')}", size=8.5)
        doc.para({
            "average": "Cut depth d = existing ground RL − FRL (zero where the ground is below the FRL) is sampled on a regular lattice of spot points inside the footprint. The volume is the exact footprint area multiplied by the mean spot depth. Material volumes use the mean thickness of each stratum inside the cut column at the same spots.",
            "simpson": "Parallel cross-sections are taken at equal spacing across the footprint. On each, the cut area is the integral of (ground − FRL) along the section (trapezoidal rule at the sampling step). Simpson's rule then combines the section areas with weights 1, 4, 2, 4 … 4, 1 and multiplies by d/3. The same rule is applied to each material's section areas.",
            "surface": "A triangulated irregular network (TIN) of the existing ground is built from the contour vertices and the footprint outline. For every triangle the prism between the ground facet and the FRL plane is integrated exactly (area × mean vertex depth). Triangles that straddle the footprint edge or the FRL plane are quartered until small, then kept or dropped by their centroid.",
        }[method], size=8)
        _working(doc, method, "Excavation boundary", m["excavation"], m["detail"], names, result["designRL"])
        _working(doc, method, "Working area", m["workingArea"], m["workingDetail"], names, result["designRL"])
        doc.h2("Working strip = working area − excavation boundary")
        doc.para("The working area is the excavation boundary pushed outward by the working-area setback, so it is the larger of the two; the strip between them is the room for workers, excavated as well and priced on its own.", size=8)
        doc.kv([
            ("Cut", f"{m['workingArea']['cutM3']:,.2f} − {m['excavation']['cutM3']:,.2f} = {m['workingStrip']['cutM3']:,.2f} m³"),
            ("Area", f"{m['workingArea']['areaM2']:,.2f} − {m['excavation']['areaM2']:,.2f} = {m['workingStrip']['areaM2']:,.2f} m²"),
        ] + [(f"  {names.get(c, c)}", f"{m['workingArea']['byMaterialM3'].get(c, 0):,.2f} − {m['excavation']['byMaterialM3'].get(c, 0):,.2f} = {v:,.2f} m³")
             for c, v in m["workingStrip"]["byMaterialM3"].items()])
        opts = result.get("options") or {}
        doc.h2("C · Engine settings")
        doc.kv([
            ("Engine grid", f"{ctx.grid.cell_size:g} m cells, {int(ctx.grid.mask.sum()):,} inside the plot"),
            ("Ground interpolation", result["ground"]["source"]),
            ("Options", ", ".join(f"{k} = {v}" for k, v in opts.items())),
            ("Engine version", engine_version or "—"),
        ])
        doc.close_page()
    return buf.getvalue()
