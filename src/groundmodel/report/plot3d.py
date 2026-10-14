"""A 3D perspective of the modelled site — ground, strata, bore columns, FRL plane.

Server-side equivalent of the browser's 3D Ground Model viewer
(`lib/viewer3d.js`), built with matplotlib's mplot3d so the Excavation Volume
Report's "Images of 3D Model of Site Plan" section needs no browser and no
WebGL. The subsurface solid block the browser can optionally draw is never
rendered here — both report images are the "without subsurface block" view —
and `show_strata` toggles whether bore columns are banded by the logged
material (the browser's "Strata tops" layer) or drawn as a single plain line.
"""
from __future__ import annotations

import io

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from mpl_toolkits.mplot3d import Axes3D  # noqa: F401 — registers the '3d' projection
from mpl_toolkits.mplot3d import proj3d
from mpl_toolkits.mplot3d.art3d import Line3DCollection, Poly3DCollection
from PIL import Image

from .palette import INK, INK_2, material_color

# mplot3d projects and z-sorts every facet/line it is given in pure Python, so an
# uncapped engine grid (tens of thousands of cells) or a drawing with many contour
# strings and boundary vertices can take tens of seconds to render — twice, since
# the report embeds two of these images. SURFACE_SAMPLES bounds the ground mesh to
# a fixed resolution regardless of the grid size (matplotlib then downsamples the
# input arrays itself via `rcount`/`ccount`); the contour, boundary-edge and
# bore-column lines are each batched into one Line3DCollection instead of being
# added as dozens-to-hundreds of separate artists.
SURFACE_SAMPLES = 70


def _ring(poly) -> np.ndarray:
    p = np.asarray(poly, dtype=float)
    return np.vstack([p, p[:1]])


def _content_bbox(png_bytes: bytes) -> tuple[int, int, int, int] | None:
    """(top, bottom, left, right) of the non-near-white pixels, or None if blank.

    Axes3D sizes its own "tight" bounding box to the full cube the camera could
    rotate to, not what the current view actually draws, so a compact or steeply
    angled footprint ends up as a small island of content in a mostly blank image
    however the box aspect or camera is tuned. This is what lets the caller crop
    to what is actually drawn instead.
    """
    img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    arr = np.asarray(img)
    content = np.any(arr < 248, axis=-1)
    rows = np.where(content.any(axis=1))[0]
    cols = np.where(content.any(axis=0))[0]
    if rows.size == 0 or cols.size == 0:
        return None
    return int(rows[0]), int(rows[-1]), int(cols[0]), int(cols[-1])


def _crop_to_box(png_bytes: bytes, box: tuple[int, int, int, int], pad: int = 14) -> bytes:
    img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    w, h = img.size
    top, bottom, left, right = box
    top, bottom = max(0, top - pad), min(h, bottom + pad + 1)
    left, right = max(0, left - pad), min(w, right + pad + 1)
    out = io.BytesIO()
    img.crop((left, top, right, bottom)).save(out, format="PNG")
    return out.getvalue()


def _tight_crop(png_bytes: bytes, pad: int = 14) -> bytes:
    box = _content_bbox(png_bytes)
    return png_bytes if box is None else _crop_to_box(png_bytes, box, pad)


def _best_azimuth(boundary, *, elev: float, box_aspect: tuple[float, float, float],
                  candidates_deg=tuple(range(0, 180, 15))) -> float:
    """The azimuth, among `candidates_deg`, whose projection of the plot boundary
    comes out widest relative to its height, for this exact elev/box_aspect.

    A fixed azimuth is fragile: it only looks right for a footprint oriented
    the way it happened to be tuned against. This measures the actual projected
    width:height of the real boundary — via matplotlib's own projection matrix,
    not a rendered image — for each candidate, and keeps the one that reads
    widest, so the camera adapts to whatever direction the site actually runs
    in, not just the test shapes a fixed angle was checked against.
    """
    # a bare Figure, not pyplot: get_proj() only needs the axes' own state
    # (view angles, box aspect, data limits), not a rendered canvas, and
    # plt.figure()'s global figure-manager bookkeeping is what made this slow
    # (~1s for 12 candidates) — Figure() directly drops that to ~0.01s
    from matplotlib.figure import Figure
    pts = np.asarray(boundary, dtype=float)
    best_az, best_ratio = float(candidates_deg[0]), -1.0
    for az in candidates_deg:
        fig = Figure()
        ax = fig.add_subplot(111, projection="3d")
        ax.set_proj_type("ortho")
        ax.set_box_aspect(box_aspect)
        ax.set_xlim3d(pts[:, 0].min(), pts[:, 0].max())
        ax.set_ylim3d(pts[:, 1].min(), pts[:, 1].max())
        ax.set_zlim3d(0.0, 1.0)
        ax.view_init(elev=elev, azim=az)
        xs, ys, _ = proj3d.proj_transform(pts[:, 0], pts[:, 1], np.zeros(len(pts)), ax.get_proj())
        w, h = float(xs.max() - xs.min()), float(ys.max() - ys.min())
        ratio = w / h if h > 1e-9 else 0.0
        if ratio > best_ratio:
            best_ratio, best_az = ratio, float(az)
    return best_az


def _render_raw(site, ctx, *, show_strata: bool, title: str,
                elev: float, azim: float,
                box_aspect: tuple[float, float, float],
                view_extent: tuple[float, float, float, float] | None = None,
                chrome: bool = True) -> bytes:
    """One uncropped PNG. Two things keep it readable whatever the footprint's shape:

    * Orthographic projection (`set_proj_type("ortho")`) — perspective projection
      makes a compact, roughly square footprint read as a sharp pointed peak at a
      low viewing angle, with the bore columns crowded together.
    * `box_aspect` is fixed wide (x stretched well past y) rather than derived
      from the site's own proportions, so a compact site and a long ridge like
      SITE-A both render as a wide, landscape-filling scene instead of the wide
      one looking flat and the compact one looking like a narrow spike.

    `view_extent` — (x0, x1, y0, y1) — restricts the camera to that window
    instead of the whole engine grid, for the borehole-focused image; the north
    arrow is anchored relative to whichever extent is actually in view.
    """
    grid = ctx.grid
    ground = ctx.ground
    model = ctx.model

    fig = plt.figure(figsize=(14, 6), dpi=200)
    ax = fig.add_subplot(111, projection="3d")
    ax.set_proj_type("ortho")
    ax.set_facecolor("white")
    fig.patch.set_facecolor("white")

    X, Y, Z = grid.X, grid.Y, ground.z
    Zm = np.where(grid.mask, Z, np.nan)
    ax.plot_surface(X, Y, Zm, cmap="summer", linewidth=0, antialiased=False, alpha=0.92,
                     rcount=SURFACE_SAMPLES, ccount=SURFACE_SAMPLES)

    # draped contours, exactly as logged in the survey — one collection, not one
    # artist per string (a dense drawing can carry dozens of them)
    contour_segs = [np.column_stack([np.asarray(c.points, dtype=float),
                                     np.full(len(c.points), c.elev)])
                    for c in (site.survey.contours or []) if len(c.points) >= 2]
    if contour_segs:
        ax.add_collection3d(Line3DCollection(contour_segs, colors="#2B2F33", linewidths=0.5, alpha=0.6))

    # plot boundary and excavation boundary, draped at ground height, with vertical
    # edges down to the FRL plane — the block's outline, with no filled side faces.
    # Each outline is one polyline (cheap); the per-vertex verticals are batched.
    edge_segs, edge_colors = [], []
    for poly, color, lw in ((site.survey.boundary, "#C0392B", 1.6),
                            (site.survey.excavation_boundary, "#C0392B", 1.1)):
        if not poly:
            continue
        ring = _ring(poly)
        zz = ground.at(ring[:, 0], ring[:, 1])
        ax.plot(ring[:, 0], ring[:, 1], zz, color=color, lw=lw)
        for (x, y), z in zip(ring, zz):
            edge_segs.append([[x, y, ctx.design_rl], [x, y, z]])
            edge_colors.append(color)
    if edge_segs:
        ax.add_collection3d(Line3DCollection(edge_segs, colors=edge_colors, linewidths=0.6, alpha=0.5))

    # FRL plane, translucent, under the excavation footprint
    fp = site.survey.excavation_boundary or site.survey.boundary
    if fp:
        verts = [[(x, y, ctx.design_rl) for x, y in fp]]
        ax.add_collection3d(Poly3DCollection(verts, facecolor="#E6A6A0", edgecolor="none", alpha=0.35))

    # bore columns — banded by the engine's own normalised strata when show_strata is on,
    # a single line otherwise; either way, drawn from the same model the volumes use.
    # One batched collection rather than one artist per layer per bore.
    cols_by_id = {c.bore_id: c for c in model.columns}
    col_segs, col_colors, col_widths = [], [], []
    for b in site.bores:
        if b.ground_rl is None:
            continue
        col = cols_by_id.get(b.id)
        bottom = b.end_rl if b.end_rl is not None else ctx.design_rl
        if show_strata and col and col.strata:
            for s in col.strata:
                col_segs.append([[b.x, b.y, s.base_rl], [b.x, b.y, s.top_rl]])
                col_colors.append(material_color(s.code))
                col_widths.append(7.0)
            deepest = col.strata[-1].base_rl
            if bottom is not None and bottom < deepest - 1e-6:
                col_segs.append([[b.x, b.y, bottom], [b.x, b.y, deepest]])
                col_colors.append(material_color("UNKNOWN"))
                col_widths.append(7.0)
        else:
            top = b.ground_rl
            base = bottom if bottom is not None else top
            col_segs.append([[b.x, b.y, base], [b.x, b.y, top]])
            col_colors.append("#1F3864")
            col_widths.append(7.0)
        ax.text(b.x, b.y, b.ground_rl, f" {b.id} ", fontsize=6.5, color=INK, zorder=10,
                bbox=dict(boxstyle="round,pad=0.25", facecolor="white",
                         edgecolor="#D6DCD3", linewidth=0.6, alpha=0.92))
    if col_segs:
        ax.add_collection3d(Line3DCollection(col_segs, colors=col_colors, linewidths=col_widths,
                                             capstyle="butt"))

    # north arrow — a short +Y (northing) line next to the model, so the view's
    # own orientation reads correctly whatever the camera angle. Anchored to
    # whichever extent is actually in view, not always the whole engine grid,
    # so it stays visible (and sensibly placed) on the borehole-focused image.
    x0, x1, y0, y1 = view_extent if view_extent is not None else grid.extent
    arrow_x = x1 + 0.10 * (x1 - x0)
    arrow_y0 = (y0 + y1) / 2 - 0.08 * (y1 - y0)
    arrow_len = 0.16 * (y1 - y0)
    arrow_z = ctx.design_rl
    ax.plot([arrow_x, arrow_x], [arrow_y0, arrow_y0 + arrow_len], [arrow_z, arrow_z],
            color=INK_2, lw=1.0)
    ax.text(arrow_x, arrow_y0 + arrow_len, arrow_z, " N", fontsize=9, color=INK_2)

    if chrome:
        # background grid and X/Y/Z axis markings — light panes and gridlines, with
        # the axes labelled and ticked, so the model carries its own scale reference
        for axis in (ax.xaxis, ax.yaxis, ax.zaxis):
            axis.pane.set_facecolor((0.96, 0.96, 0.97, 0.6))
            axis.pane.set_edgecolor("#C9CED4")
            axis._axinfo["grid"]["color"] = (0.82, 0.85, 0.88, 0.8)
            axis._axinfo["grid"]["linewidth"] = 0.6
        ax.grid(True)
        # plain tick numbers, not matplotlib's "+1.93e6"-style shared offset — that
        # offset text sits right where the axis label wants to go and the two collide
        for axis in (ax.xaxis, ax.yaxis):
            fmt = axis.get_major_formatter()
            fmt.set_useOffset(False)
            fmt.set_scientific(False)
        ax.set_xlabel("Easting (m)", fontsize=9, color=INK_2, labelpad=14)
        ax.set_ylabel("Northing (m)", fontsize=9, color=INK_2, labelpad=18)
        ax.set_zlabel("RL (m)", fontsize=9, color=INK_2, labelpad=8)
        ax.tick_params(axis="both", which="major", labelsize=7.5, colors=INK_2)
    else:
        # a bare scene — no axis box, ticks or labels, so the terrain and the
        # bore columns are the only thing the reader's eye has to read
        ax.set_axis_off()

    if view_extent is not None:
        vx0, vx1, vy0, vy1 = view_extent
        ax.set_xlim3d(vx0, vx1)
        ax.set_ylim3d(vy0, vy1)
    ax.set_box_aspect(box_aspect)
    ax.view_init(elev=elev, azim=azim)
    if title:
        ax.set_title(title, fontsize=11, color=INK, pad=0)

    buf = io.BytesIO()
    fig.tight_layout()
    fig.savefig(buf, format="png", facecolor="white", bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def site_model_3d_image(site, ctx, *, show_strata: bool = True, title: str = "",
                        elev: float = 22, azim: float | None = None,
                        box_aspect: tuple[float, float, float] = (2.4, 1.0, 0.55),
                        view_extent: tuple[float, float, float, float] | None = None,
                        chrome: bool = True) -> bytes:
    """One image, cropped to its own content. See `site_model_image_pair` for the
    pair the report actually embeds. `azim=None` measures the best angle for
    this site's own boundary (see `_best_azimuth`) instead of assuming one."""
    if azim is None:
        azim = _best_azimuth(site.survey.boundary, elev=elev, box_aspect=box_aspect)
    raw = _render_raw(site, ctx, show_strata=show_strata, title=title,
                      elev=elev, azim=azim, box_aspect=box_aspect,
                      view_extent=view_extent, chrome=chrome)
    return _tight_crop(raw)


def site_model_image_pair(site, ctx) -> tuple[bytes, bytes]:
    """The two report images: whole-site extent, bore columns banded by
    material, background grid and X/Y/Z axis markings, moderate exaggeration.

    They differ only in camera azimuth. The first uses the angle measured from
    the site's own boundary (`_best_azimuth`), which reads widest; the second
    uses the fixed −45° isometric corner, so the pair shows the model from two
    sides rather than repeating one view.
    """
    box, elev = (2.4, 1.0, 0.55), 22
    azim = _best_azimuth(site.survey.boundary, elev=elev, box_aspect=box)
    raw1 = _render_raw(site, ctx, show_strata=True, title="", elev=elev, azim=azim, box_aspect=box)
    # second image: the same model from the fixed south-west isometric corner
    # (azimuth −45°), so the pair shows the site from two different sides
    raw2 = _render_raw(site, ctx, show_strata=True, title="", elev=elev, azim=-45, box_aspect=box)
    return _tight_crop(raw1), _tight_crop(raw2)
