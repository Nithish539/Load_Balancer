"""Figures: cut-depth plan, borehole/section drawings, confidence map, volume bars."""
from __future__ import annotations

import io
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch
import matplotlib.patheffects as pe

from .palette import CUT_CMAP, GRID, INK, INK_2, MATERIAL_ORDER, STATUS, SURFACE, material_color


HALO = [pe.withStroke(linewidth=2.4, foreground="white")]


def _plain_coords(ax):
    ax.ticklabel_format(style="plain", useOffset=False)
    ax.tick_params(axis="x", labelrotation=20)


def _frame(ax):
    ax.set_facecolor(SURFACE)
    for s in ax.spines.values():
        s.set_color(GRID)
    ax.tick_params(colors=INK_2, labelsize=8)
    ax.xaxis.label.set_color(INK_2)
    ax.yaxis.label.set_color(INK_2)
    ax.title.set_color(INK)


def plan_cut_depth(result, site, out: str | Path, title: str = "Cut depth to deepest formation"):
    grid = result.grid
    fig, ax = plt.subplots(figsize=(8.5, 7.2), dpi=150)
    _frame(ax)

    z = np.where(grid.mask, result.cut_depth_grid, np.nan)
    im = ax.imshow(z, origin="lower", extent=grid.extent, cmap=CUT_CMAP, interpolation="nearest")
    cb = fig.colorbar(im, ax=ax, shrink=0.82, pad=0.02)
    cb.set_label("Cut depth (m)", color=INK_2, fontsize=9)
    cb.ax.tick_params(colors=INK_2, labelsize=8)

    b = np.array(site.survey.boundary + [site.survey.boundary[0]])
    ax.plot(b[:, 0], b[:, 1], color=INK, lw=1.6, label="Plot boundary")
    if site.survey.excavation_boundary:
        e = np.array(site.survey.excavation_boundary + [site.survey.excavation_boundary[0]])
        ax.plot(e[:, 0], e[:, 1], color="#A93226", lw=1.4, ls="--", label="Excavation boundary")

    xs = [bp.x for bp in site.bores]
    ys = [bp.y for bp in site.bores]
    ax.scatter(xs, ys, s=26, facecolor="#1F5C4A", edgecolor="white", linewidth=0.8, zorder=5, label="Bore point")
    for bp in site.bores:
        ax.annotate(bp.id, (bp.x, bp.y), textcoords="offset points", xytext=(5, 4),
                    fontsize=7, color=INK, path_effects=HALO)

    ax.set_title(title, fontsize=12, loc="left", pad=10)
    ax.set_xlabel("Easting (m)")
    ax.set_ylabel("Northing (m)")
    ax.set_aspect("equal")
    _plain_coords(ax)
    ax.legend(loc="lower left", fontsize=8, frameon=True, facecolor=SURFACE, edgecolor=GRID)
    fig.tight_layout()
    fig.savefig(out, facecolor="white")
    plt.close(fig)
    return Path(out)


def survey_plan_image(site) -> bytes:
    """Plan-view PNG of the survey geometry — the boundary, excavation and
    working-area lines, contours and bore points exactly as the browser
    extracted them from the uploaded DXF/KML and carried in the payload.

    Returns PNG bytes rather than writing a file, so the Excavation Volume
    Report's "Input File Image" section can embed it inline (no separate
    file for a self-contained, mailable report).
    """
    fig, ax = plt.subplots(figsize=(8.5, 7.2), dpi=150)
    _frame(ax)

    b = np.array(list(site.survey.boundary) + [site.survey.boundary[0]])
    ax.plot(b[:, 0], b[:, 1], color=INK, lw=1.6, label="Plot boundary")
    if site.survey.excavation_boundary:
        e = np.array(list(site.survey.excavation_boundary) + [site.survey.excavation_boundary[0]])
        ax.plot(e[:, 0], e[:, 1], color="#A93226", lw=1.3, ls="--", label="Excavation boundary")
    if site.survey.working_area_boundary:
        w = np.array(list(site.survey.working_area_boundary) + [site.survey.working_area_boundary[0]])
        ax.plot(w[:, 0], w[:, 1], color="#0072B2", lw=1.1, ls=":", label="Working area")

    for c in site.survey.contours or []:
        if len(c.points) < 2:
            continue
        pts = np.array(c.points)
        ax.plot(pts[:, 0], pts[:, 1], color="#9AA0A6", lw=0.5, alpha=0.8, zorder=1)

    xs = [bp.x for bp in site.bores]
    ys = [bp.y for bp in site.bores]
    if xs:
        ax.scatter(xs, ys, s=26, facecolor="#1F5C4A", edgecolor="white", linewidth=0.8, zorder=5, label="Bore point")
        for bp in site.bores:
            ax.annotate(bp.id, (bp.x, bp.y), textcoords="offset points", xytext=(5, 4),
                        fontsize=7, color=INK, path_effects=HALO)

    title = f"Survey plan — {site.project.source_file or 'input drawing'}"
    ax.set_title(title, fontsize=12, loc="left", pad=10)
    ax.set_xlabel("Easting (m)")
    ax.set_ylabel("Northing (m)")
    ax.set_aspect("equal")
    _plain_coords(ax)
    ax.legend(loc="lower left", fontsize=8, frameon=True, facecolor=SURFACE, edgecolor=GRID)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor="white", bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def confidence_map(conf, site, out: str | Path):
    grid = conf.grid
    fig, ax = plt.subplots(figsize=(8.5, 7.2), dpi=150)
    _frame(ax)

    cls = np.where(grid.mask, conf.classes.astype(float), np.nan)
    cmap = matplotlib.colors.ListedColormap([STATUS["high"], STATUS["medium"], STATUS["low"]])
    ax.imshow(cls, origin="lower", extent=grid.extent, cmap=cmap, vmin=-0.5, vmax=2.5,
              interpolation="nearest", alpha=0.75)

    b = np.array(site.survey.boundary + [site.survey.boundary[0]])
    ax.plot(b[:, 0], b[:, 1], color=INK, lw=1.6)
    ax.scatter([bp.x for bp in site.bores], [bp.y for bp in site.bores],
               s=26, facecolor="white", edgecolor=INK, linewidth=1.0, zorder=5)
    for bp in site.bores:
        ax.annotate(bp.id, (bp.x, bp.y), textcoords="offset points", xytext=(5, 4), fontsize=7,
                    color=INK, path_effects=HALO)

    frac = conf.area_fraction()
    handles = [
        Patch(facecolor=STATUS["high"], label=f"High — within {conf.high_radius_m:.0f} m  ({frac['high']*100:.0f}%)"),
        Patch(facecolor=STATUS["medium"], label=f"Medium — within {conf.medium_radius_m:.0f} m  ({frac['medium']*100:.0f}%)"),
        Patch(facecolor=STATUS["low"], label=f"Low — beyond {conf.medium_radius_m:.0f} m  ({frac['low']*100:.0f}%)"),
    ]
    ax.legend(handles=handles, loc="lower left", fontsize=8, frameon=True, facecolor=SURFACE, edgecolor=GRID)
    ax.set_title(f"Ground model confidence — mean bore spacing {conf.spacing_m:.0f} m",
                 fontsize=12, loc="left", pad=10)
    ax.set_xlabel("Easting (m)")
    ax.set_ylabel("Northing (m)")
    ax.set_aspect("equal")
    _plain_coords(ax)
    fig.tight_layout()
    fig.savefig(out, facecolor="white")
    plt.close(fig)
    return Path(out)


def section_plot(section, out: str | Path, config=None):
    fig, ax = plt.subplots(figsize=(11, 5.2), dpi=150)
    _frame(ax)
    c = section.chainage

    codes = list(section.strata.keys())
    for code in codes:
        top, base = section.strata[code]
        drawn = top - base > 0.01
        if not drawn.any():
            continue
        ax.fill_between(c, base, top, where=drawn, facecolor=material_color(code),
                        edgecolor="white", linewidth=0.4, alpha=0.85, zorder=2)
        i = int(np.argmax(drawn))
        j = len(c) - 1 - int(np.argmax(drawn[::-1]))
        mid = (i + j) // 2
        if drawn[mid]:
            label = config.material_name(code) if config else code
            ax.annotate(label, (c[mid], (top[mid] + base[mid]) / 2), ha="center", va="center",
                        fontsize=8, color=INK, zorder=6, path_effects=HALO)

    ax.plot(c, section.ground, color=INK, lw=1.8, zorder=4, label="Existing ground")
    if section.groundwater is not None:
        ax.plot(c, section.groundwater, color="#0072B2", lw=1.2, ls="-.", zorder=4, label="Groundwater")

    for name, rl in section.formations:
        ax.axhline(rl, color="#A93226", lw=1.0, ls="--", zorder=3)
        ax.annotate(f"{name}  RL {rl:.2f}", (c[-1], rl), textcoords="offset points", xytext=(-4, 3),
                    ha="right", fontsize=7.5, color="#A93226")

    for bore_id, ch, offset in section.nearby_bores:
        ax.axvline(ch, color=INK_2, lw=0.7, ls=":", zorder=3)
        ax.annotate(f"{bore_id} ({offset:.0f} m off)", (ch, ax.get_ylim()[1]),
                    rotation=90, va="top", ha="right", fontsize=7, color=INK_2)

    ax.set_title(section.name, fontsize=12, loc="left", pad=10)
    ax.set_xlabel("Chainage (m)")
    ax.set_ylabel("Reduced level (m)")
    ax.grid(True, color=GRID, lw=0.6, alpha=0.7)
    ax.set_axisbelow(True)
    ax.legend(loc="lower right", fontsize=8, frameon=True, facecolor=SURFACE, edgecolor=GRID)
    fig.tight_layout()
    fig.savefig(out, facecolor="white")
    plt.close(fig)
    return Path(out)


def volume_by_level(result, config, out: str | Path):
    """Stacked lift volumes by material — one bar per basement level."""
    levels = result.levels
    codes = [c for c in MATERIAL_ORDER if any(c in l.materials_m3 for l in levels)]
    extra = sorted({c for l in levels for c in l.materials_m3} - set(codes))
    codes += extra

    fig, ax = plt.subplots(figsize=(8.5, 4.6), dpi=150)
    _frame(ax)
    x = np.arange(len(levels))
    bottom = np.zeros(len(levels))
    for code in codes:
        vals = np.array([l.materials_m3.get(code, 0.0) for l in levels])
        ax.bar(x, vals, bottom=bottom, width=0.62, color=material_color(code),
               edgecolor="white", linewidth=1.2, label=config.material_name(code))
        bottom += vals
    unknown = np.array([l.unclassified_m3 for l in levels])
    if unknown.sum() > 0:
        ax.bar(x, unknown, bottom=bottom, width=0.62, color=material_color("UNKNOWN"),
               edgecolor="white", linewidth=1.2, hatch="//", label="Below logged depth")
        bottom += unknown

    for xi, total in zip(x, bottom):
        ax.annotate(f"{total:,.0f}", (xi, total), textcoords="offset points", xytext=(0, 4),
                    ha="center", fontsize=8.5, color=INK)

    ax.set_xticks(x, [f"B{l.level}\nRL {l.formation_rl:.2f}" for l in levels], fontsize=8.5)
    ax.set_ylabel("In-situ volume in lift (m³)")
    ax.set_title("Excavation volume by level and material", fontsize=12, loc="left", pad=10)
    ax.grid(True, axis="y", color=GRID, lw=0.6, alpha=0.7)
    ax.set_axisbelow(True)
    ax.legend(fontsize=8, frameon=True, facecolor=SURFACE, edgecolor=GRID, ncols=2)
    fig.tight_layout()
    fig.savefig(out, facecolor="white")
    plt.close(fig)
    return Path(out)
