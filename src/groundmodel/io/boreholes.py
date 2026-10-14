"""Borehole database reader — the Excel/CSV template a soil report is typed into.

Expected columns (case-insensitive, extra columns are ignored):

    BH, X, Y, GL, FROM, TO, SOIL, USCS, SPT, GWL, ROCKHEAD

One row per logged layer. `GL` is the bore's ground level (RL); FROM/TO are
depths below it. A bore with no layers may be given as a single row with FROM
and TO blank.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from ..models import BorePoint, SoilLayer

ALIASES = {
    "bh": "bh", "bore": "bh", "borehole": "bh", "hole": "bh", "id": "bh", "bore_id": "bh",
    "x": "x", "easting": "x", "e": "x",
    "y": "y", "northing": "y", "n": "y",
    "gl": "gl", "groundrl": "gl", "ground_rl": "gl", "ground level": "gl", "groundlevel": "gl", "rl": "gl",
    "from": "from", "from_m": "from", "depth from": "from", "top": "from",
    "to": "to", "to_m": "to", "depth to": "to", "bottom": "to",
    "soil": "soil", "stratum": "soil", "material": "soil", "soil type": "soil", "description": "desc",
    "desc": "desc", "log": "desc",
    "uscs": "uscs", "symbol": "uscs", "classification": "uscs",
    "spt": "spt", "n": "spt", "spt_n": "spt", "nvalue": "spt", "spt n": "spt",
    "gwl": "gwl", "water": "gwl", "groundwater": "gwl", "water_rl": "gwl",
    "rockhead": "rockhead", "rock": "rockhead", "rock_rl": "rockhead",
    "end": "end", "endrl": "end", "bore end": "end", "end_rl": "end", "termination": "end",
}


def _normalise(df: pd.DataFrame) -> pd.DataFrame:
    cols = {}
    for c in df.columns:
        key = str(c).strip().lower().replace("(m)", "").replace("  ", " ").strip()
        key = key.replace("_", "_") if key in ALIASES else key
        cols[c] = ALIASES.get(key, ALIASES.get(key.replace(" ", ""), key))
    return df.rename(columns=cols)


def read_boreholes(path: str | Path, sheet: str | int = 0) -> list[BorePoint]:
    path = Path(path)
    if path.suffix.lower() in {".xlsx", ".xlsm", ".xls"}:
        df = pd.read_excel(path, sheet_name=sheet)
    else:
        df = pd.read_csv(path)
    df = _normalise(df)

    required = {"bh", "x", "y", "gl"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"borehole file is missing column(s): {', '.join(sorted(missing))}")

    bores: list[BorePoint] = []
    for bh, rows in df.groupby("bh", sort=False):
        head = rows.iloc[0]
        layers = []
        for _, r in rows.iterrows():
            if pd.isna(r.get("from")) or pd.isna(r.get("to")):
                continue
            layers.append(SoilLayer(
                from_m=float(r["from"]), to_m=float(r["to"]),
                soil_type=None if pd.isna(r.get("soil")) else str(r["soil"]).strip(),
                description=None if pd.isna(r.get("desc")) else str(r["desc"]).strip(),
                uscs=None if pd.isna(r.get("uscs")) else str(r["uscs"]).strip(),
                spt_n=None if pd.isna(r.get("spt")) else float(r["spt"]),
            ))
        layers.sort(key=lambda l: l.from_m)
        end_rl = None
        if "end" in rows and not pd.isna(head.get("end")):
            end_rl = float(head["end"])
        elif layers:
            end_rl = float(head["gl"]) - layers[-1].to_m
        bores.append(BorePoint(
            id=str(bh).strip(), x=float(head["x"]), y=float(head["y"]),
            ground_rl=float(head["gl"]), end_rl=end_rl, layers=layers,
            groundwater_rl=None if "gwl" not in rows or pd.isna(head.get("gwl")) else float(head["gwl"]),
            rockhead_rl=None if "rockhead" not in rows or pd.isna(head.get("rockhead")) else float(head["rockhead"]),
        ))
    return bores


def merge_boreholes(site, bores: list[BorePoint], replace: bool = False) -> list[str]:
    """Fold a borehole database into a site loaded from the UI payload.

    Matching is by bore ID. Logs, water levels and rockhead from the database win
    where the UI has none (or everywhere when `replace` is set). Returns the
    notes worth showing the user.
    """
    notes: list[str] = []
    by_id = {b.id.upper(): b for b in bores}
    for target in site.bores:
        src = by_id.pop(target.id.upper(), None)
        if src is None:
            continue
        if src.layers and (replace or not target.layers):
            target.layers = src.layers
        if src.groundwater_rl is not None:
            target.groundwater_rl = src.groundwater_rl
        if src.rockhead_rl is not None:
            target.rockhead_rl = src.rockhead_rl
        if target.end_rl is None:
            target.end_rl = src.end_rl
        if target.ground_rl is None:
            target.ground_rl = src.ground_rl
    if by_id:
        extra = sorted(by_id)
        notes.append(f"{len(extra)} bore(s) in the database are not in the drawing: {', '.join(extra[:8])}"
                     + ("…" if len(extra) > 8 else ""))
    return notes
