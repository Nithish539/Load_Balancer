"""Figure palette.

The categorical material colours are a fixed-order set validated for
colour-vision deficiency separation (OKLab ΔE ≥ 8 on every adjacent pair, chroma
and lightness in band). They carry identity only — they are not conventional
geological shading — so every figure also labels the strata directly. Swap in a
house palette by replacing MATERIAL_ORDER/MATERIAL_COLORS and re-validating.
"""
from __future__ import annotations

from matplotlib.colors import LinearSegmentedColormap

# fixed order — assign by position, never cycle
MATERIAL_ORDER = ("FILL", "EARTHWORK", "SOIL", "MD_GSS", "D_GSS", "CWR", "SOFT_ROCK", "SDR", "MWR", "HARD_ROCK", "SWR")
MATERIAL_COLORS = {
    "FILL": "#8C6D4F",
    "EARTHWORK": "#D55E00",
    "SOIL": "#2E7D64",
    "MD_GSS": "#E69F00",
    "D_GSS": "#B8860B",
    "CWR": "#7DB35C",
    "SOFT_ROCK": "#B58A2A",
    "SDR": "#56B4E9",
    "MWR": "#0072B2",
    "HARD_ROCK": "#A93A22",
    "SWR": "#3B3F8F",
    "UNKNOWN": "#9AA0A6",
}

# sequential, one hue light → dark, for cut depth (a magnitude)
CUT_CMAP = LinearSegmentedColormap.from_list(
    "cut", ["#FBF1E7", "#F0C9A6", "#DE9463", "#C0632C", "#8E3D12", "#5A2408"])
FILL_CMAP = LinearSegmentedColormap.from_list(
    "fill", ["#EAF1F6", "#B9D3E5", "#7FAFD0", "#4A85B0", "#255C86"])

# reserved status colours — never reused for a series
STATUS = {"high": "#2C7A4E", "medium": "#B07A0E", "low": "#A93226"}

INK = "#1B211D"
INK_2 = "#4C574F"
GRID = "#D6DCD3"
SURFACE = "#FCFCFB"


def material_color(code: str) -> str:
    return MATERIAL_COLORS.get(code, MATERIAL_COLORS["UNKNOWN"])
