"""A deliberately exact site: flat ground, square plot, uniform logs.

Volumes on this site have closed-form answers, so the tests check arithmetic
rather than re-implementing the engine.
"""
from __future__ import annotations

from groundmodel.models import BasementLevel, BorePoint, Project, Setbacks, SiteModel, SoilLayer, Survey

GROUND_RL = 100.0
SQUARE = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)]


def flat_site(levels=(4.0, 8.0), setback=0.0, gwl=None) -> SiteModel:
    bores = []
    for i, (x, y) in enumerate([(10, 10), (90, 10), (90, 90), (10, 90), (50, 50)], start=1):
        bores.append(BorePoint(
            id=f"BH{i}", x=float(x), y=float(y), ground_rl=GROUND_RL, end_rl=GROUND_RL - 20.0,
            groundwater_rl=gwl,
            layers=[
                SoilLayer(0.0, 5.0, "D_GSS"),
                SoilLayer(5.0, 20.0, "SDR"),
            ],
        ))
    survey = Survey(boundary=list(SQUARE), plot_area_m2=10000.0)
    basements = [BasementLevel(i + 1, d, GROUND_RL - d) for i, d in enumerate(levels)]
    return SiteModel(
        project=Project(id="TEST", site="FLAT", datum_rl=GROUND_RL),
        survey=survey,
        bores=bores,
        setbacks=Setbacks(setback, setback, setback, setback),
        basements=basements,
    )
