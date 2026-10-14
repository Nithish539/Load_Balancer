"""One method's excavation volume report, as a self-contained HTML document.

The layout mirrors the approved sample: a hero panel with the headline volume,
a meta grid, section 01 (result cards, material split, notes, the other methods),
the input file image and the 3D site model images, appendix A (the method's own
arithmetic, including the full station table), appendix B (cost and programme),
appendix C (engine settings) and, last, appendix D (every input used — the full
bore log included — placed on the closing page).

The document carries its own CSS and prints to A4 — "Print / Save as PDF" in the
browser produces the PDF. Nothing is loaded from the network, so the file can be
saved, mailed or archived on its own.
"""
from __future__ import annotations

import base64
from datetime import datetime
from html import escape

from ..config import EngineConfig

METHODS = {
    "average": "Average (mean-depth) method",
    "simpson": "Simpson's (prismoidal) method",
    "surface": "3D surface-to-surface",
}
METHOD_RULE = {
    "average": "Average (mean-depth) rule",
    "simpson": "Simpson's (prismoidal) rule",
    "surface": "3D surface-to-surface (TIN prisms)",
}
FORMULA = {
    "average": "V = A × d̄     ·     d̄ = Σd / n",
    "simpson": "V = d/3 · [ A₀ + 4A₁ + 2A₂ + … + 4Aₙ₋₁ + Aₙ ]",
    "surface": "V = Σ A△ · (d₁ + d₂ + d₃)/3",
}
PROSE = {
    "average": ("Cut depth d = existing ground RL − FRL (zero where the ground is below the FRL) is sampled on a "
                "regular lattice of spot points inside the footprint. The volume is the exact footprint area "
                "multiplied by the mean spot depth. Material volumes use the mean thickness of each stratum inside "
                "the cut column at the same spots."),
    "simpson": ("Parallel cross-sections are taken at equal spacing across the footprint. On each, the cut area is "
                "the integral of (ground − FRL) along the section (trapezoidal rule at the sampling step). Simpson's "
                "rule then combines the section areas with weights 1, 4, 2, 4 … 4, 1 and multiplies by d/3. The same "
                "rule is applied to each material's section areas."),
    "surface": ("A triangulated irregular network (TIN) of the existing ground is built from the contour vertices and "
                "the footprint outline. For every triangle the prism between the ground facet and the FRL plane is "
                "integrated exactly (area × mean vertex depth). Triangles that straddle the footprint edge or the FRL "
                "plane are quartered until small, then kept or dropped by their centroid."),
}
UNCLASSIFIED = "UNCLASSIFIED"

# a neutral mark for the hero panel — replace it with your own via project.logoSvg
# The Phoenix bird. A caller may override it with project["logoSvg"].
DEFAULT_MARK = ('<svg viewBox="478 11 257 174" aria-hidden="true">'
                '<g fill="currentColor" fill-rule="evenodd">'
                '<path d="M 511 83 L 510 85 L 510 92 L 513 98 L 519 104 L 527 108 L 529 108 L 530 109 L 535 110 L 540 113 L 542 113 L 550 117 L 553 117 L 563 122 L 565 122 L 570 125 L 572 125 L 576 128 L 579 129 L 583 133 L 585 133 L 586 131 L 586 123 L 584 119 L 578 113 L 562 105 L 560 105 L 559 104 L 554 103 L 544 98 L 542 98 L 539 96 L 537 96 L 536 95 L 531 94 L 524 90 L 522 90 L 516 87 L 512 83 Z"/>'
                '<path d="M 495 50 L 494 57 L 495 58 L 496 63 L 497 65 L 504 71 L 514 76 L 516 76 L 517 77 L 522 78 L 529 82 L 531 82 L 534 84 L 539 85 L 553 92 L 555 92 L 561 95 L 563 95 L 570 99 L 572 99 L 575 101 L 580 102 L 590 107 L 592 109 L 597 111 L 603 117 L 605 115 L 605 113 L 606 112 L 606 107 L 605 106 L 605 104 L 602 100 L 602 99 L 596 94 L 584 88 L 579 87 L 570 82 L 568 82 L 565 80 L 560 79 L 551 74 L 549 74 L 546 72 L 541 71 L 529 65 L 527 65 L 524 63 L 522 63 L 514 59 L 512 59 L 502 54 L 496 49 Z"/>'
                '<path d="M 481 17 L 481 25 L 483 29 L 487 34 L 493 37 L 495 39 L 497 39 L 504 43 L 506 43 L 512 46 L 514 46 L 523 51 L 525 51 L 531 54 L 533 54 L 542 59 L 544 59 L 550 62 L 552 62 L 559 66 L 561 66 L 564 68 L 569 69 L 576 73 L 578 73 L 586 77 L 589 77 L 613 89 L 622 98 L 622 99 L 624 101 L 626 105 L 626 107 L 629 112 L 629 114 L 630 116 L 633 119 L 635 123 L 642 127 L 644 127 L 645 128 L 657 128 L 658 127 L 660 127 L 661 126 L 666 125 L 668 123 L 672 121 L 685 109 L 689 107 L 692 104 L 694 103 L 696 103 L 697 102 L 703 102 L 704 103 L 694 113 L 693 116 L 688 122 L 687 125 L 685 127 L 681 135 L 678 138 L 676 143 L 671 148 L 671 149 L 668 152 L 668 153 L 649 172 L 648 172 L 643 177 L 642 177 L 639 180 L 638 180 L 639 182 L 645 182 L 646 181 L 650 181 L 651 180 L 656 179 L 660 177 L 662 175 L 665 174 L 667 172 L 668 172 L 681 160 L 681 159 L 689 150 L 692 144 L 697 138 L 702 128 L 705 125 L 705 124 L 707 122 L 709 118 L 711 116 L 712 116 L 719 109 L 721 109 L 722 108 L 725 108 L 726 107 L 731 107 L 732 106 L 731 104 L 725 98 L 723 97 L 720 97 L 719 96 L 717 96 L 712 91 L 706 88 L 702 88 L 701 87 L 676 87 L 675 86 L 672 86 L 670 85 L 670 90 L 673 94 L 673 95 L 676 98 L 670 104 L 669 104 L 663 110 L 662 110 L 660 112 L 658 113 L 656 113 L 655 114 L 649 114 L 647 113 L 643 109 L 640 103 L 639 98 L 637 94 L 633 89 L 633 88 L 625 80 L 624 80 L 616 74 L 594 63 L 589 62 L 577 56 L 575 56 L 574 55 L 569 54 L 562 50 L 560 50 L 557 48 L 555 48 L 552 46 L 550 46 L 545 43 L 543 43 L 533 38 L 530 38 L 519 32 L 517 32 L 516 31 L 511 30 L 498 23 L 496 23 L 494 22 L 492 20 L 489 19 L 484 14 L 483 14 Z"/>'
                '</g></svg>')


def _f(v, d=2) -> str:
    """Thousands-separated fixed decimals; an em dash for nothing."""
    if v is None:
        return "—"
    try:
        return f"{float(v):,.{d}f}"
    except (TypeError, ValueError):
        return escape(str(v))


def _g(v, d=2) -> str:
    """Like _f, but trims a trailing .00 — for values quoted in prose."""
    s = _f(v, d)
    return s[:-(d + 1)] if d and s.endswith("." + "0" * d) else s


def _short(code: str, name: str) -> str:
    """A column-width label: the parenthetical abbreviation, the configured short name, or the name."""
    from ..config import DEFAULT_MATERIAL_SHORT
    if code in DEFAULT_MATERIAL_SHORT:
        return DEFAULT_MATERIAL_SHORT[code]
    if "(" in name and name.rstrip().endswith(")"):
        inner = name[name.rindex("(") + 1:-1].strip()
        if len(inner) <= 14:
            return inner
    return name if len(name) <= 14 else name[:13] + "…"


def _e(v) -> str:
    return escape("" if v is None else str(v))


def _img_data_uri(png_bytes: bytes) -> str:
    """Embed a PNG inline, so the report stays one self-contained file."""
    return "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")


try:  # the embedded typeface; a source tree without it still renders, in the fallback stack
    from .brandfont import FONT_CSS
except ImportError:  # pragma: no cover
    FONT_CSS = ""

CSS = """
*{box-sizing:border-box}
:root{
  --ink:#18222d; --ink-2:#55636f; --ink-3:#7f8a95;
  --line:#e2e8ef; --line-2:#cfd9e3;
  --blue:#0078F2; --blue-d:#0061CC; --navy:#20303C;
  --tint:#f2f8fd; --tint-2:#e8f1fb;
  --amber:#a9761a; --amber-bg:#fff8e8; --amber-line:#e6b63f;
  --green:#1f7a4d; --green-bg:#dcf1e4;
  /* Untitled Sans is the only typeface; the stack behind it supplies nothing but
     the few symbol glyphs (arrows, maths signs) the face does not carry. */
  --sans:"Untitled Sans",-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
  --mono:"Untitled Sans",-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
}
html{-webkit-print-color-adjust:exact;print-color-adjust:exact}
body{margin:0;background:#eef1f5;color:var(--ink);font-family:var(--sans);font-size:12px;line-height:1.5}
.sheet{max-width:186mm;margin:0 auto;padding:10mm 0 16mm}
@media screen{.sheet{background:#fff;padding:12mm 10mm;margin:14px auto;box-shadow:0 2px 18px rgba(24,34,45,.12);border-radius:6px}}

/* toolbar (screen only) */
.toolbar{max-width:186mm;margin:14px auto -4px;display:flex;align-items:center;gap:12px;font-size:12px;color:var(--ink-2)}
.toolbar button{font:600 12.5px var(--sans);background:var(--blue);color:#fff;border:0;border-radius:6px;padding:8px 14px;cursor:pointer}
.toolbar button:hover{background:var(--blue-d)}
@media print{.toolbar{display:none}}

/* hero */
.hero{position:relative;border-radius:10px;padding:22px 24px 20px;color:#fff;overflow:hidden;
  background:linear-gradient(102deg,#0061CC 0%,#0078F2 52%,#2C93FF 100%)}
.hero .mark{position:absolute;top:18px;right:22px;width:78px;color:#fff;opacity:.95}
.hero .mark svg{width:100%;height:auto;display:block}
.hero .eyebrow{font-family:var(--mono);font-size:10px;letter-spacing:.18em;text-transform:uppercase;opacity:.82}
.hero h1{margin:6px 0 2px;font-size:27px;line-height:1.15;font-weight:700;letter-spacing:-.01em}
.hero .big{font-family:var(--mono);font-size:26px;font-weight:700;letter-spacing:-.01em;margin-top:6px}
.hero .big sup{font-size:.55em;font-weight:600}
.hero .big .bt{font-family:var(--mono);font-size:.4em;font-weight:600;letter-spacing:.14em;text-transform:uppercase;opacity:.82;margin-left:9px}
.hero .big + .big{margin-top:2px}
.hero .sub{font-family:var(--mono);font-size:11px;opacity:.9;margin-top:10px}
.hero .herochips{margin-top:12px;display:flex;flex-wrap:wrap;gap:10px}
.hero .herocost{display:inline-flex;align-items:baseline;gap:10px;background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.34);border-radius:7px;padding:6px 12px}
.hero .herocost .hl{font-family:var(--mono);font-size:9.5px;letter-spacing:.14em;text-transform:uppercase;opacity:.85}
.hero .herocost .hv{font-family:var(--mono);font-size:17px;font-weight:700;letter-spacing:-.01em}
.hero .herocost .hn{font-family:var(--mono);font-size:10px;opacity:.8}

/* meta grid */
.meta{display:grid;grid-template-columns:1fr 1fr;border:1px solid var(--line);border-radius:8px;overflow:hidden;margin-top:12px}
.meta > div{padding:10px 14px;border-right:1px solid var(--line);border-bottom:1px solid var(--line);min-width:0}
.meta > div:nth-child(2n){border-right:0}
.meta > div:nth-last-child(-n+2){border-bottom:0}
.meta .k{font-family:var(--mono);font-size:9.5px;letter-spacing:.12em;text-transform:uppercase;color:var(--ink-3)}
.meta .v{font-family:var(--mono);font-size:11.5px;margin-top:3px;word-break:break-word}
.meta .v .dim{color:var(--ink-3)}

/* headings */
.sec{display:flex;align-items:center;gap:11px;margin:26px 0 14px;break-after:avoid}
.sec .badge{flex:none;width:26px;height:26px;border-radius:7px;display:grid;place-items:center;color:#fff;
  font-family:var(--mono);font-size:11px;font-weight:700;background:var(--blue)}
.sec .badge.navy{background:var(--navy)}
.sec h2{margin:0;font-size:18px;font-weight:700;letter-spacing:-.01em}
.bar{display:flex;align-items:center;gap:8px;margin:20px 0 9px;font-size:13px;font-weight:700;break-after:avoid}
.bar::before{content:"";width:3px;height:15px;border-radius:2px;background:var(--blue);flex:none}
.bar.sm{font-family:var(--mono);font-size:10px;letter-spacing:.11em;text-transform:uppercase;font-weight:600;color:var(--ink-2)}
.bar.sm::before{height:11px}
.cap{margin:7px 0 0;font-size:11px;color:var(--ink-3)}

/* result cards */
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
.stat{border:1px solid var(--line);border-top:3px solid var(--blue);border-radius:8px;padding:11px 13px 12px;break-inside:avoid}
.stat.b2{border-top-color:#2f92e2}.stat.amber{border-top-color:var(--amber-line)}
.stat.dark{border-top-color:var(--navy)}.stat.green{border-top-color:#4aa97a}
.stat .k{font-family:var(--mono);font-size:9px;letter-spacing:.11em;text-transform:uppercase;color:var(--ink-3)}
.stat .v{font-family:var(--mono);font-size:19px;font-weight:700;margin-top:5px;letter-spacing:-.02em}
.stat .v small{font-size:10px;font-weight:600;color:var(--ink-2);margin-left:2px}
.stat .v.sm{font-size:15px}
.stat .s{font-family:var(--mono);font-size:10px;color:var(--ink-3);margin-top:4px}

/* tables */
table{border-collapse:collapse;width:100%;font-size:11.5px}
.tbl{border:1px solid var(--line);border-radius:8px;overflow:hidden}
.tbl thead th{background:var(--blue);color:#fff;font-weight:600;font-size:11px;text-align:right;padding:7px 12px;white-space:nowrap}
.tbl.navy thead th{background:var(--navy)}
.tbl thead th:first-child{text-align:left}
.tbl td{padding:6px 12px;text-align:right;font-family:var(--mono);border-top:1px solid var(--line)}
.tbl td:first-child{text-align:left;font-family:var(--sans);font-weight:600}
.tbl tbody tr:nth-child(even){background:var(--tint)}
.tbl tbody tr{break-inside:avoid}
.tbl tr.hi{background:var(--tint-2)!important}
.tbl tr.frl{background:var(--amber-bg)!important;color:var(--amber);font-weight:700}
.tbl tr.frl td{color:var(--amber)}
.tbl tfoot td{background:var(--tint);border-top:1px solid var(--line-2);font-family:var(--mono);text-align:right;padding:7px 12px}
.tbl thead{display:table-header-group}
.tbl.keep{break-inside:avoid}
.tbl.stations{table-layout:fixed;font-size:9.5px}
.tbl.stations th{white-space:normal;font-size:10px;line-height:1.25}
.tbl.stations th,.tbl.stations td{padding:4px 6px;overflow:hidden}
.tbl.stations th:first-child,.tbl.stations td:first-child{width:30px}
.pill{display:inline-block;min-width:22px;padding:1px 7px;border-radius:9px;font-family:var(--mono);font-size:10px;font-weight:700;color:#fff}
.pill.w1{background:var(--navy)}.pill.w4{background:#7cc9a4;color:#10402a}
.pill.w2{background:#8ec6ea;color:#123a55}
.pill.share{background:var(--green-bg);color:var(--green)}
.diff{color:var(--amber);font-weight:600}
.muted{color:var(--ink-3)}
.idx{color:var(--ink-3)}

/* key / value table */
.kv{border:1px solid var(--line);border-radius:8px;overflow:hidden}
.kv td{border-top:1px solid var(--line);padding:8px 13px;vertical-align:top}
.kv tr:first-child td{border-top:0}
.kv td.k{width:34%;background:var(--tint-2);font-weight:600;font-size:11.5px}
.kv td.v{font-family:var(--mono);font-size:11.5px}
.kv td.v .dim{color:var(--ink-3)}
.kv tr{break-inside:avoid}

/* callouts */
.callout{border-left:3px solid var(--amber-line);background:var(--amber-bg);border-radius:0 8px 8px 0;padding:11px 15px;margin-top:16px;break-inside:avoid}
.callout .ct{font-family:var(--mono);font-size:9.5px;letter-spacing:.12em;text-transform:uppercase;color:var(--amber);font-weight:700}
.callout ul{margin:7px 0 0;padding-left:17px}
.callout li{margin:3px 0}
.callout.blue{border-left-color:var(--blue);background:#eef6fd}
.callout.blue .ct{color:var(--blue-d)}
.repfig{max-width:100%;height:auto;border:1px solid var(--line);border-radius:8px;margin-top:8px;display:block;
  break-inside:avoid;page-break-inside:avoid}

/* method */
.formula{border-radius:9px;padding:15px 18px;color:#fff;margin-top:4px;break-inside:avoid;
  background:linear-gradient(102deg,#0b60c0,#2f92e2)}
.formula .eyebrow{font-family:var(--mono);font-size:9.5px;letter-spacing:.16em;text-transform:uppercase;opacity:.85}
.formula .f{font-family:var(--mono);font-size:16px;white-space:pre-wrap;font-weight:700;margin-top:7px;letter-spacing:.01em}
.prose{margin:12px 0 0;font-size:12px;color:var(--ink-2);max-width:52em}
.chips{display:flex;align-items:center;gap:9px;flex-wrap:wrap;margin-top:12px;font-size:11px;color:var(--ink-2)}
.chips .lbl{font-size:11px;color:var(--ink-3)}
.fp{background:var(--tint);border-radius:8px;padding:12px 15px;margin-top:18px;break-inside:avoid}
.fp h4{margin:0;font-size:14px;font-weight:700;color:var(--blue-d)}
.fp .line{font-family:var(--mono);font-size:11px;color:var(--ink-2);margin-top:6px}
.calcbox{border:1px solid var(--line);border-radius:8px;padding:11px 15px;margin-top:9px;break-inside:avoid}
.calcbox .row{display:flex;justify-content:space-between;gap:18px;font-family:var(--mono);font-size:11.5px;padding:3px 0}
.calcbox .row.big{font-weight:700}
.calcbox .row .r{text-align:right;white-space:nowrap}
.calcbox .row .r b{color:var(--blue)}
footer{margin-top:26px;padding-top:9px;border-top:1px solid var(--line);display:flex;justify-content:space-between;
  gap:14px;font-family:var(--mono);font-size:9.5px;color:var(--ink-3)}
.pagebreak{break-before:page}
@page{size:A4;margin:14mm}
@media print{
  body{background:#fff}
  .sheet{max-width:none;margin:0;padding:0;box-shadow:none}
}
"""


def _stat(k: str, value: str, sub: str = "", cls: str = "", small: bool = False) -> str:
    sub_html = f'<div class="s">{sub}</div>' if sub else ""
    return (f'<div class="stat {cls}"><div class="k">{k}</div>'
            f'<div class="v{" sm" if small else ""}">{value}</div>{sub_html}</div>')


def _commercial(payload: dict, result: dict, m: dict) -> dict:
    """Cost, programme and the net excavation ratio, from the payload's rates block.

    Cost is charged on the cut itself: the total over the working area, the basement
    footprint plus the working strip. Only the programme applies a bulkage factor,
    since what has to be moved and hauled is the loose volume, not the in-situ one.
    A bulkageFactor on a rate is still honoured if a caller sends one, so older payloads
    price the same way they always did.
    Returns an empty dict when the payload carries no commercial block at all.
    """
    com = payload.get("commercial") or {}
    if not com:
        return {}
    rates = com.get("rates") or {}
    dur = com.get("duration") or {}
    cur = rates.get("currency") or ""
    work = m["workingArea"]
    qty = float(m["totalCutM3"])
    areas = result["areas"]
    plot = areas.get("plotM2") or 0.0

    out: dict = {"currency": cur, "qty": qty, "mode": rates.get("mode") or "average",
                 "rows": [], "cost": None, "bulkQty": None, "avgRate": None, "bulkFactor": None,
                 "netAreaPct": (100.0 * areas.get("workingAreaM2", 0.0) / plot) if plot else None}

    if out["mode"] == "soil":
        by = work.get("byMaterialM3") or {}
        per = rates.get("bySoil") or {}
        bulk_total = 0.0
        cost_total = 0.0
        priced = False
        for code, vol in by.items():
            if abs(vol) < 1e-9:
                continue
            cfgr = per.get(code) or {}
            rate = cfgr.get("rate")
            bfactor = cfgr.get("bulkageFactor")
            bfactor = 1.0 if bfactor is None else float(bfactor)
            bvol = float(vol) * bfactor
            row_cost = bvol * float(rate) if rate else None
            if rate:
                priced = True
                cost_total += row_cost
            bulk_total += bvol
            out["rows"].append({"code": code, "qty": float(vol), "bulkFactor": bfactor,
                                "bulkQty": bvol, "rate": rate, "cost": row_cost})
        out["bulkQty"] = bulk_total
        out["cost"] = cost_total if priced else None
    else:
        bfactor = rates.get("bulkageFactor")
        bfactor = 1.0 if bfactor is None else float(bfactor)
        rate = rates.get("averageRate")
        out["bulkFactor"] = bfactor
        out["avgRate"] = rate
        out["bulkQty"] = qty * bfactor
        out["cost"] = out["bulkQty"] * float(rate) if rate else None

    # programme — its own bulkage, which may differ from the rate's
    dfactor = dur.get("bulkageFactor")
    dfactor = 1.0 if dfactor is None else float(dfactor)
    dpm = float(dur.get("workingDaysPerMonth") or 0)
    dq = qty * dfactor
    d = {"mode": dur.get("mode") or "target", "bulkQty": dq, "bulkFactor": dfactor,
         "daysPerMonth": dpm, "days": None, "months": None, "perDay": None}
    if dpm > 0:
        if d["mode"] == "target" and dur.get("targetMonths"):
            d["months"] = float(dur["targetMonths"])
            d["days"] = d["months"] * dpm
            d["perDay"] = dq / d["days"] if d["days"] else None
        elif d["mode"] == "daily" and dur.get("perDayM3"):
            d["perDay"] = float(dur["perDayM3"])
            d["days"] = dq / d["perDay"]
            d["months"] = d["days"] / dpm
    out["duration"] = d
    return out


def _money(cur: str, v, d: int = 0) -> str:
    return "—" if v is None else f"{cur}{_f(v, d)}"


def _money_indian(cur: str, v) -> str:
    """Total Cost only, Indian numbering: crores at 1,00,00,000 and above, lakhs below it."""
    if v is None:
        return "—"
    v = float(v)
    return f"{cur}{_f(v / 1e7, 2)} Cr" if abs(v) >= 1e7 else f"{cur}{_f(v / 1e5, 2)} L"


def _setback_rows(payload: dict) -> list[tuple[str, str]]:
    sb = payload.get("setbacksM") or {}
    sv = payload.get("survey") or {}
    rows = []
    exc = sb.get("excavation")
    if sv.get("excavationSource") == "drawing" or exc is None:
        rows.append(("Basement setback",
                     f'not applied <span class="dim">— excavation line read from layer '
                     f'{_e(sv.get("excavationLayer") or "—")} in the drawing</span>'))
    else:
        rule = sb.get("excavationRule") or {}
        note = ""
        if rule:
            note = (f'<span class="dim"> ({_g(rule.get("basement1M"), 1)} m for basement 1 + '
                    f'{_g(rule.get("perAdditionalBasementM"), 1)} m each additional → {rule.get("basements")} '
                    f'basements = {_f(rule.get("derivedM"), 2)} m'
                    f'{"" if rule.get("auto") else ", overridden manually"})</span>')
        rows.append(("Basement setback",
                     f'N {_f(exc.get("north"))} · S {_f(exc.get("south"))} · E {_f(exc.get("east"))} · '
                     f'W {_f(exc.get("west"))} m{note}'))
    wa = sb.get("workingArea") or {}
    rows.append(("Working-area setback",
                 f'N {_f(wa.get("north"))} · S {_f(wa.get("south"))} · E {_f(wa.get("east"))} · '
                 f'W {_f(wa.get("west"))} m <span class="dim">(outward from the basement line, inside the plot)</span>'))
    return rows


def build_method_html(site, payload: dict, result: dict, method: str, ctx, *,
                      generated: datetime | None = None, engine_version: str = "",
                      config: EngineConfig | None = None,
                      borehole_source: dict | None = None) -> str:
    """Render one method's report as a complete HTML document.

    The Inputs section always carries the full borehole soil profile — every
    logged bore and layer already present in `payload["borePoints"]`, however
    it arrived there (typed in the UI, or an uploaded Excel/CSV workbook merged
    client-side before the payload was built; the payload itself carries no
    provenance flag distinguishing the two).

    `borehole_source` is a second, CLI-only path on top of that: when a
    borehole workbook was merged in separately from the payload (`groundmodel
    report --boreholes workbook.xlsx`), it carries `file`, the `bores` read
    from it, a `layerCounts` map and any `notes` from the merge, rendered
    alongside the bore log as which workbook supplied it.
    """
    from .plot3d import site_model_image_pair
    from .plots import survey_plan_image

    m = next((x for x in result["methods"] if x["method"] == method), None)
    if m is None:
        raise ValueError(f"Method {method} is not in the result.")
    cfg = config or EngineConfig()
    generated = generated or datetime.now()
    stamp = generated.strftime("%Y-%m-%d %H:%M")
    ver = f"engine v{engine_version}" if engine_version else "engine"

    proj = payload.get("project") or {}
    pid = proj.get("id") or site.project.id or "—"
    psite = proj.get("site") or site.project.site or "—"
    src = (proj.get("source") or {})
    sv = payload.get("survey") or {}
    areas = result["areas"]
    names = {x["code"]: x["name"] for x in result.get("materials", [])}
    for x in m.get("materials", []):
        names.setdefault(x["code"], x["name"])
    names.setdefault(UNCLASSIFIED, "Unclassified (below logged depth)")
    ref = (result.get("referenceLevel") or "road").capitalize()

    com = _commercial(payload, result, m)
    cur = com.get("currency", "")
    exc, work, strip = m["excavation"], m["workingArea"], m["workingStrip"]
    codes = [c for c in work["byMaterialM3"] if abs(work["byMaterialM3"][c]) > 1e-9 or abs(exc["byMaterialM3"].get(c, 0)) > 1e-9]
    total = m["totalCutM3"]

    out: list[str] = []
    a = out.append

    # ---------------------------------------------------------------- hero
    # The headline states the work this job actually involves. A pure dig reads as the
    # cut, exactly as it always has; a pure deposit reads as the fill, because "0 m³
    # total cut volume" says nothing about a site that needs 578,000 m³ brought in; and
    # a job that does both states both, tagged, rather than hiding one in a chip.
    NIL = 0.05                                           # m³ — below this a figure is nil, not small
    fill_total = float(m.get("totalFillM3") or 0.0)
    has_cut, has_fill = float(total) >= NIL, fill_total >= NIL
    if has_cut and has_fill:
        hero_lines = [(total, "cut"), (fill_total, "fill")]
        hero_label = "total cut and fill volume"
    elif has_fill:                                       # nothing to dig — the deposit is the job
        hero_lines = [(fill_total, "")]
        hero_label = "total fill volume"
    else:                                                # cut-only, and the nil/nil empty state
        hero_lines = [(total, "")]
        hero_label = "total cut volume"
    big_parts = []
    for v, t in hero_lines:
        tag = f'<span class="bt">{t}</span>' if t else ""
        big_parts.append(f'  <div class="big">{_f(v, 0)} <sup>m³</sup>{tag}</div>')
    big = "\n".join(big_parts)

    chips = []
    if not has_fill:      # the fill is nil: say so here, since no headline line carries it
        chips.append('<div class="herocost"><span class="hl">Fill volume</span>'
                     '<span class="hv">0 m³</span>'
                     '<span class="hn">no deposit required</span></div>')
    if com.get("cost") is not None:
        # cost is charged on the cut, so a nil-cut job prices at zero — say why, rather
        # than leaving a bare ₹0.00 to read as "this job is free".
        basis = f'on {_f(com["qty"], 0)} m³ of cut' if has_cut else "no cut to price — fill is not costed"
        chips.append(f'<div class="herocost"><span class="hl">Total cost</span>'
                     f'<span class="hv">{_money_indian(cur, com["cost"])}</span>'
                     f'<span class="hn">{basis}</span></div>')
    hero_cost = f'<div class="herochips">{"".join(chips)}</div>' if chips else ""
    mark = proj.get("logoSvg") or DEFAULT_MARK
    a(f'''<div class="hero">
  <div class="mark">{mark}</div>
  <div class="eyebrow">Phoenix 4Sight Cut &amp; Fill</div>
  <h1>Excavation Volume Report</h1>
{big.rstrip()}
  <div class="sub">{hero_label} · {_e(METHODS[method])} · {_e(ver)}</div>
  {hero_cost}
</div>''')

    a(f'''<div class="meta">
  <div><div class="k">Project / site</div><div class="v">{_e(pid)} / {_e(psite)}</div></div>
  <div><div class="k">Generated</div><div class="v">{stamp} · {_e(ver)}</div></div>
  <div><div class="k">Source drawing</div><div class="v">{_e(src.get("file") or site.project.source_file or "—")}
      <span class="dim">({_e(src.get("kind") or "—")})</span></div></div>
  <div><div class="k">{_e(ref)} elevation / FRL</div><div class="v">RL {_f(result.get("referenceRL"))} m / RL {_f(result["designRL"])} m</div></div>
</div>''')

    # ------------------------------------------------------------ 01 result
    a('<div class="sec"><span class="badge">01</span><h2>Result</h2></div>')
    a('<div class="stats">')
    a(_stat("Total cut · working area", f'{_f(total)} <small>m³</small>',
            f'over {_f(work["areaM2"], 1)} m² — the whole dig'))
    a(_stat("Total fill · working area", f'{_f(fill_total)} <small>m³</small>',
            "no deposit required — the FRL sits below the ground everywhere" if fill_total < 0.05
            else f'over the same {_f(work["areaM2"], 1)} m² — where the ground sits below the FRL', cls="dark"))
    a(_stat("Cut — basement boundary", f'{_f(exc["cutM3"])} <small>m³</small>',
            f'over {_f(exc["areaM2"], 1)} m²', cls="b2"))
    a(_stat("Working strip · priced sep.", f'{_f(strip["cutM3"])} <small>m³</small>',
            f'over {_f(strip["areaM2"], 1)} m²', cls="amber"))
    a(_stat("Mean / max cut depth", f'{_f(work["meanDepthM"])} / {_f(work["maxDepthM"])} <small>m</small>',
            "below FRL", cls="dark"))
    a(_stat("Plot / dig / not excav.",
            f'{_f(areas["plotM2"], 1)} / {_f(areas["workingAreaM2"], 1)} / {_f(areas["notExcavatedM2"], 1)} <small>m²</small>',
            "", cls="green", small=True))
    a('</div>')

    # ---- what it costs and how long it takes ----
    if com:
        d = com["duration"]
        a('<div class="stats">')
        a(_stat("Net excavation area",
                f'{_f(com["netAreaPct"], 1)} <small>%</small>',
                "dig ÷ plot area", cls="green"))
        a(_stat("Quantity to move", f'{_f(d["bulkQty"], 0)} <small>m³</small>',
                "cut + bulkage factor", cls="dark"))
        a(_stat("Quantity required to fill", f'{_f(fill_total, 0)} <small>m³</small>',
                "nil — no ground below FRL" if fill_total < 0.05
                else "where ground &lt; FRL — to import and place", cls="dark"))
        a(_stat("Total cost", _money_indian(cur, com["cost"]),
                "no rate entered" if com["cost"] is None else
                (f'average {_money(cur, com["avgRate"], 2)}/m³' if com["mode"] != "soil" else "soil-type-wise rates")))
        if d["mode"] == "target":
            a(_stat("Required per day", f'{_f(d["perDay"], 0)} <small>m³/day</small>',
                    f'to finish in {_f(d["months"], 1)} months', cls="amber"))
        else:
            a(_stat("Duration", f'{_f(d["months"], 1)} <small>months</small>',
                    f'at {_f(d["perDay"], 0)} m³/day', cls="amber"))
        a(_stat("Working days", f'{_f(d["days"], 0)} <small>days</small>',
                f'{_f(d["daysPerMonth"], 0)} days a month', cls="b2", small=True))
        a('</div>')

    # by material
    a('<div class="bar">By material</div>')
    a('<table class="tbl"><thead><tr><th>Material</th><th>Basement m³</th><th>Strip m³</th>'
      '<th>Total m³</th><th>Share</th></tr></thead><tbody>')
    for c in codes:
        tot_c = work["byMaterialM3"].get(c, 0.0)
        share = 100 * tot_c / total if total else 0.0
        a(f'<tr><td>{_e(names.get(c, c))}</td><td>{_f(exc["byMaterialM3"].get(c, 0.0), 1)}</td>'
          f'<td>{_f(strip["byMaterialM3"].get(c, 0.0), 1)}</td><td>{_f(tot_c, 1)}</td>'
          f'<td><span class="pill share">{share:.1f}%</span></td></tr>')
    a('</tbody></table>')
    if fill_total >= 0.05:
        a(f'<p class="cap">These rows split the cut only. The {_f(fill_total)} m³ of fill is '
          f'material brought in, so it carries no bore-log classification.</p>')

    # notes
    notes = list(m.get("notes") or [])
    if not result.get("soilInvestigationUsed"):
        notes.append("No soil investigation in use — the whole cut is reported as Earthwork.")
    if notes:
        a('<div class="callout"><div class="ct">Notes</div><ul>')
        for n in notes:
            a(f"<li>{_e(n)}</li>")
        a('</ul></div>')

    # other methods
    others = result["methods"]
    if len(others) > 1:
        a('<div class="bar">Other methods run on the same input</div>')
        a('<table class="tbl navy keep"><thead><tr><th>Method</th><th>Cut m³</th><th>Fill m³</th>'
          '<th>Difference</th></tr></thead><tbody>')
        for x in others:
            here = x["method"] == method
            diff = x["totalCutM3"] - total
            d_txt = '<span class="muted">baseline</span>' if here else \
                f'<span class="diff">{"+" if diff >= 0 else "−"}{_f(abs(diff), 1)}</span>'
            a(f'<tr class="{"hi" if here else ""}"><td>{_e(x["label"])}'
              f'{" · <span class=muted style=font-family:var(--mono);font-size:10px>this report</span>" if here else ""}</td>'
              f'<td>{_f(x["totalCutM3"], 1)}</td><td>{_f(x.get("totalFillM3") or 0.0, 1)}</td>'
              f'<td>{d_txt}</td></tr>')
        a('</tbody></table>')
        c = result.get("comparison") or {}
        a(f'<p class="cap">Spread across all methods run: {_f(c.get("spreadM3"), 1)} m³ '
          f'({_f(c.get("spreadPct"), 2)} %) on the cut, {_f(c.get("fillSpreadM3"), 1)} m³ '
          f'({_f(c.get("fillSpreadPct"), 2)} %) on the fill.</p>')

    # ------------------------------------------------------- input file image
    a('<div class="bar">Input File Image</div>')
    a('<p class="cap">Survey plan extracted from the uploaded DXF/KML — the plot boundary, '
      'excavation and working-area lines, contours and bore points as read from the drawing.</p>')
    a(f'<img class="repfig" src="{_img_data_uri(survey_plan_image(site))}" alt="Survey plan" />')

    # ------------------------------------------------- 3D model of the site
    a('<div class="sec"><span class="badge">3D</span><h2>Images of 3D Model of Site Plan</h2></div>')
    img_no_sub, img_no_strata = site_model_image_pair(site, ctx)
    a(f'<img class="repfig" src="{_img_data_uri(img_no_sub)}" alt="3D model without subsurface block" />')
    a(f'<img class="repfig" src="{_img_data_uri(img_no_strata)}" alt="3D model without strata LOPs" />')

    # ------------------------------------------------------------- D inputs
    # Built here (same place in the calculation as before, so every value below
    # is unchanged) but emitted at the very end of the document — see
    # `out.extend(inputs_html)` ahead of the footer — so the report's last page
    # is the full list of what the calculation consumed, lettered D because it
    # now reads after A (Method), B (Cost) and C (Engine settings) on the page.
    inputs_html: list[str] = []
    ai = inputs_html.append
    ai('<div class="sec pagebreak"><span class="badge navy">D</span><h2>Inputs — calculation values used</h2></div>')
    rng = sv.get("groundElevationRangeM") or [None, None]
    g = result["ground"]
    rows = [
        ("Project / site", f"{_e(pid)} / {_e(psite)}"),
        ("Drawing", f'{_e(src.get("file") or "—")} <span class="dim">· units {_e(proj.get("units") or "m")}</span>'),
        ("Plot boundary", f'{len(sv.get("boundary") or [])} vertices · {_f(areas["plotM2"])} m²'),
        ("Contours", f'{len(sv.get("contours") or [])} strings · interval {_f(sv.get("contourIntervalM"))} m '
                     f'· ground RL {_f(rng[0])}–{_f(rng[1])} m'),
        ("Existing ground surface", f'{_e(g["source"])} · RL {_f(g["min"])}–{_f(g["max"])} m · mean {_f(g["mean"])} m'),
        ("Road elevation", f'RL {_f(result.get("roadRL"))} m'
                           f'{" <span class=dim>(reference for every depth)</span>" if (result.get("referenceLevel") or "road") == "road" else ""}'),
        ("Podium elevation", (f'RL {_f(result.get("podiumRL"))} m' if result.get("podiumRL") is not None else "—")
                             + (" <span class=dim>(reference for every depth)</span>" if result.get("referenceLevel") == "podium" else "")),
    ]
    b = payload.get("basements") or {}
    if b.get("mode") == "frl":
        rows.append(("FRL entry", "typed directly"))
    else:
        rows.append(("FRL entry", f'{b.get("count", 0)} basement(s) + {_f(b.get("additionalDepthM"))} m additional'))
    rows += _setback_rows(payload)
    rows += [
        ("Basement (excavation) area", f'{_f(areas["excavationM2"])} m²'),
        ("Working area / strip", f'{_f(areas["workingAreaM2"])} / {_f(areas["workingStripM2"])} m²'),
        ("Soil investigation", "used — materials from the bore logs" if result.get("soilInvestigationUsed")
         else '<span class="dim">not used — whole cut reported as Earthwork</span>'),
    ]
    bores = payload.get("borePoints") or []
    if bores:
        logged = [x for x in bores if x.get("soilProfile")]
        rows.append(("Bore points", f'{len(bores)} in the payload · {len(logged)} logged and used'))
    ai('<table class="kv"><tbody>')
    for k, v in rows:
        ai(f'<tr><td class="k">{k}</td><td class="v">{v}</td></tr>')
    ai('</tbody></table>')

    # borehole soil profile — every logged layer, exactly as it reached the
    # payload (typed in the UI or merged from an uploaded Excel/CSV workbook;
    # the payload carries no provenance flag, so this is every logged bore)
    logged_bores = [x for x in bores if x.get("soilProfile")]
    if logged_bores:
        ai('<div class="bar">Borehole soil profile</div>')
        ai('<table class="tbl"><thead><tr><th>Bore</th><th>Ground RL (m)</th><th>From (m)</th>'
          '<th>To (m)</th><th style="text-align:left">Soil type</th></tr></thead><tbody>')
        for bp in logged_bores:
            layers = sorted(bp.get("soilProfile") or [],
                            key=lambda l: l.get("fromM") if l.get("fromM") is not None else 0.0)
            for i, l in enumerate(layers):
                bid = _e(bp.get("id")) if i == 0 else ""
                grl = _f(bp.get("groundRL")) if i == 0 else ""
                ai(f'<tr><td>{bid}</td><td>{grl}</td><td>{_f(l.get("fromM"), 2)}</td>'
                  f'<td>{_f(l.get("toM"), 2)}</td>'
                  f'<td style="text-align:left;font-family:var(--sans)">{_e(l.get("soilType") or "—")}</td></tr>')
        ai('</tbody></table>')

    # basement levels
    lv = b.get("levels") or []
    if lv:
        ai('<div class="bar">Basement formation levels</div>')
        ai(f'<table class="tbl"><thead><tr><th>Level</th><th>Formation RL (m)</th>'
          f'<th>Below {_e((result.get("referenceLevel") or "road"))} (m)</th><th>Thickness (m)</th></tr></thead><tbody>')
        for l in lv:
            frl = l.get("isFrl")
            ai(f'<tr class="{"frl" if frl else ""}"><td>{_e(l.get("name") or "L" + str(l.get("level")))}'
              f'{" <span style=font-weight:400>design surface</span>" if frl else ""}</td>'
              f'<td>{_f(l.get("formationRL"))}</td><td>{_f(l.get("depthM"))}</td>'
              f'<td>{_f(l.get("thicknessM"))}</td></tr>')
        ai('</tbody></table>')
        ai(f'<p class="cap">Total depth below {_e(result.get("referenceLevel") or "road")} '
          f'{_f(b.get("totalDepthM"))} m · FRL (design surface) RL {_f(b.get("frlRL"))} m.</p>')

    model_notes = list(result.get("notes") or [])
    if model_notes:
        ai('<div class="callout blue"><div class="ct">Model notes</div><ul>')
        for n in model_notes:
            ai(f"<li>{_e(n)}</li>")
        ai('</ul></div>')

    # borehole workbook — only present when one was merged in as a separate
    # input (the CLI's `report --boreholes workbook.xlsx`)
    if borehole_source:
        ai('<div class="bar">Borehole workbook uploaded</div>')
        bs_rows = [
            ("Workbook file", _e(borehole_source.get("file") or "—")),
            ("Bores read from file", str(len(borehole_source.get("bores") or []))),
        ]
        ai('<table class="kv"><tbody>')
        for k, v in bs_rows:
            ai(f'<tr><td class="k">{k}</td><td class="v">{v}</td></tr>')
        ai('</tbody></table>')
        counts = borehole_source.get("layerCounts") or {}
        bh_ids = borehole_source.get("bores") or []
        if bh_ids:
            ai('<div class="bar sm">Layers logged, per bore (from the workbook)</div>')
            ai('<table class="tbl"><thead><tr><th>Bore</th><th>Logged layers</th></tr></thead><tbody>')
            for bid in bh_ids:
                ai(f'<tr><td>{_e(bid)}</td><td>{counts.get(bid, 0)}</td></tr>')
            ai('</tbody></table>')
        notes_b = borehole_source.get("notes") or []
        if notes_b:
            ai('<div class="callout blue"><div class="ct">Borehole workbook notes</div><ul>')
            for n in notes_b:
                ai(f"<li>{_e(n)}</li>")
            ai('</ul></div>')

    # ------------------------------------------------------------- B method
    a(f'<div class="sec pagebreak"><span class="badge navy">A</span><h2>Method — {_e(METHOD_RULE[method])}</h2></div>')
    a(f'<div class="formula"><div class="eyebrow">Volume formula</div><div class="f">{_e(FORMULA[method])}</div></div>')
    a(f'<p class="prose">{_e(PROSE[method])}</p>')
    if method == "simpson":
        a('<div class="chips"><span class="lbl">Section weights:</span>'
          '<span class="pill w1">1</span> end sections'
          '<span class="pill w4">4</span> odd stations'
          '<span class="pill w2">2</span> even stations</div>')

    for label, fp, det in (("Basement boundary", exc, m["detail"]),
                           ("Working area", work, m["workingDetail"])):
        a(_footprint_block(method, label, fp, det, names, codes))

    a('<div class="bar">Working strip = working area − basement boundary</div>')
    a('<table class="kv"><tbody>')
    a(f'<tr><td class="k">Cut</td><td class="v">{_f(work["cutM3"])} − {_f(exc["cutM3"])} = '
      f'<b>{_f(strip["cutM3"])} m³</b></td></tr>')
    a(f'<tr><td class="k">Area</td><td class="v">{_f(work["areaM2"])} − {_f(exc["areaM2"])} = '
      f'<b>{_f(strip["areaM2"])} m²</b></td></tr>')
    for c in codes:
        a(f'<tr><td class="k">{_e(names.get(c, c))}</td><td class="v">{_f(work["byMaterialM3"].get(c, 0.0))} − '
          f'{_f(exc["byMaterialM3"].get(c, 0.0))} = <b>{_f(strip["byMaterialM3"].get(c, 0.0))} m³</b></td></tr>')
    a('</tbody></table>')

    # ------------------------------------------------------------ C engine
    # ------------------------------------------------- C cost and programme
    if com:
        d = com["duration"]
        a('<div class="sec pagebreak"><span class="badge navy">B</span><h2>Cost and programme</h2></div>')
        if com["mode"] == "soil" and com["rows"]:
            a('<p class="prose">Rates are given for each soil and rock class the bore logs turned up. '
              'The quantity priced is the cut over the working area — the basement footprint and the '
              'working strip together — split by class from the strata model.</p>')
            a('<div class="bar">Cost by soil class</div>')
            a('<table class="tbl"><thead><tr><th>Soil / rock class</th><th>Cut m³</th>'
              '<th>Rate /m³</th><th>Cost</th></tr></thead><tbody>')
            for r in com["rows"]:
                a(f'<tr><td>{_e(names.get(r["code"], r["code"]))}</td>'
                  f'<td>{_f(r["qty"], 1)}</td>'
                  f'<td>{_money(cur, r["rate"], 2)}</td>'
                  f'<td>{_money(cur, r["cost"])}</td></tr>')
            a('</tbody><tfoot><tr><td>Total</td>'
              f'<td>{_f(com["qty"], 1)}</td><td></td>'
              f'<td>{_money_indian(cur, com["cost"])}</td></tr></tfoot></table>')
        else:
            a('<p class="prose">One average rate is applied to the whole dig.</p>')
            a('<table class="tbl kv"><tbody>')
            for k, v in [("Basis", "Average rate over the whole cut"),
                         ("Cut · working area", f'{_f(com["qty"], 1)} m³'),
                         ("Rate", f'{_money(cur, com["avgRate"], 2)} per m³'),
                         ("Total cost", f'<strong>{_money_indian(cur, com["cost"])}</strong>')]:
                a(f'<tr><td class="k">{_e(k)}</td><td class="v">{v}</td></tr>')
            a('</tbody></table>')

        a('<div class="bar">Programme</div>')
        a('<table class="tbl kv"><tbody>')
        basis = ("Target duration — the daily output it demands"
                 if d["mode"] == "target" else "Per-day excavation — the duration it implies")
        prog = [("Basis", basis),
                ("Bulkage factor", _f(d["bulkFactor"], 2)),
                ("Quantity to move", f'{_f(d["bulkQty"], 1)} m³ bulked'),
                ("Quantity required to fill", f'{_f(m.get("totalFillM3") or 0.0, 1)} m³ in place'),
                ("Working days per month", _f(d["daysPerMonth"], 0)),
                ("Duration", f'{_f(d["months"], 1)} months'),
                ("Working days", _f(d["days"], 0)),
                ("Excavation per working day", f'{_f(d["perDay"], 0)} m³')]
        for k, v in prog:
            a(f'<tr><td class="k">{_e(k)}</td><td class="v">{v}</td></tr>')
        a('</tbody></table>')
        if abs(d["bulkQty"] - com["qty"]) > 0.5:
            a(f'<p class="cap">The programme moves the loose volume — the cut lifted by the bulkage '
              f'factor of {_f(d["bulkFactor"], 2)} — so the quantity above ({_f(d["bulkQty"], 1)} m³) is '
              f'larger than the priced cut ({_f(com["qty"], 1)} m³).</p>')
        a(f'<p class="cap">Net excavation area = working area ÷ plot area × 100 = '
          f'{_f(areas["workingAreaM2"], 1)} ÷ {_f(areas["plotM2"], 1)} × 100 = '
          f'{_f(com["netAreaPct"], 1)} %.</p>')

    a('<div class="sec pagebreak"><span class="badge navy">C</span><h2>Engine settings</h2></div>')
    opts = result.get("options") or {}
    opt_txt = " · ".join(f"{k} = {v}" for k, v in opts.items())
    a('<table class="kv"><tbody>')
    a(f'<tr><td class="k">Engine grid</td><td class="v">{_g(ctx.grid.cell_size, 2)} m cells · '
      f'{int(ctx.grid.mask.sum()):,} inside the plot</td></tr>')
    a(f'<tr><td class="k">Ground interpolation</td><td class="v">{_e(ctx.ground.source)}</td></tr>')
    a(f'<tr><td class="k">Strata interpolation</td><td class="v">{_e(cfg.interpolation)} · '
      f'{len(ctx.model.strata)} stratum surface(s) from {len(ctx.model.columns)} logged bore(s)</td></tr>')
    a(f'<tr><td class="k">Options</td><td class="v">{_e(opt_txt)}</td></tr>')
    a(f'<tr><td class="k">Engine version</td><td class="v">{_e(engine_version or "—")}</td></tr>')
    a('</tbody></table>')

    # the inputs section, moved to the last page — see where `inputs_html` was built, above
    out.extend(inputs_html)

    a(f'<footer><span>Phoenix 4Sight Cut &amp; Fill · Excavation Volume Report</span>'
      f'<span>{_e(METHODS[method])} · {_e(ver)}</span></footer>')

    title = f"Phoenix 4Sight Cut & Fill Report — {pid} — {METHODS[method]}"
    body = "\n".join(out)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)}</title>
<style>{FONT_CSS}</style>
<style>{CSS}</style></head>
<body>
<div class="toolbar">
  <button type="button" onclick="window.print()">Print / Save as PDF</button>
  <span>A4 · use “Save as PDF” in the print dialog. Background graphics must stay on.</span>
</div>
<div class="sheet">
{body}
</div>
<script>
  // open the print dialog once the document is laid out; add #noprint to the URL to skip it
  (function () {{
    if (location.hash === "#noprint") return;
    var fire = function () {{ setTimeout(function () {{ window.print(); }}, 400); }};
    if (document.readyState === "complete") fire(); else window.addEventListener("load", fire);
  }})();
</script>
</body></html>"""


def _footprint_block(method: str, label: str, fp: dict, det: dict, names: dict, codes: list[str]) -> str:
    """One footprint: the headline line, the arithmetic box and the detail table."""
    o: list[str] = []
    a = o.append
    if method == "simpson":
        axis = "N–S sections at constant easting" if det["axis"] == "x" else "E–W sections at constant northing"
        line = (f'{_f(fp["areaM2"])} m² · {det["stations"]} sections ({det["intervals"]} intervals) · '
                f'spacing d {det["spacingM"]:.4f} m · sampling {_g(det["sampleM"], 1)} m · {axis}')
    elif method == "average":
        line = (f'{_f(fp["areaM2"])} m² · {det["spots"]:,} spot depths on a {_g(det["latticeM"], 1)} m lattice')
    else:
        line = (f'{_f(fp["areaM2"])} m² · TIN of {det["tinTriangles"]:,} triangles from {_e(det["tinSource"])} · '
                f'{det["exactPrisms"]:,} exact + {det["refinedPrisms"]:,} refined prisms')
    a(f'<div class="fp"><h4>{_e(label)}</h4><div class="line">{line}</div></div>')

    a('<div class="calcbox">')
    if method == "simpson":
        a(f'<div class="row"><span>Σ wᵢ·Aᵢ</span><span class="r">{_f(det["sumWeightedM2"], 3)} m²</span></div>')
        a(f'<div class="row big"><span>V = d/3 · Σ wᵢ·Aᵢ</span><span class="r">{det["spacingM"]:.4f} / 3 × '
          f'{_f(det["sumWeightedM2"], 3)} = <b>{_f(fp["cutM3"])} m³</b></span></div>')
    elif method == "average":
        a(f'<div class="row"><span>Σ cut depth · mean d̄ = Σd / n</span><span class="r">{_f(det["sumDepthM"], 3)} / '
          f'{det["spots"]:,} = {_f(det["meanDepthM"], 4)} m</span></div>')
        a(f'<div class="row"><span>Depth percentiles p10 / p50 / p90</span><span class="r">'
          + " / ".join(_f(det["depthPercentiles"][str(p)], 3) for p in (10, 50, 90)) + ' m</span></div>')
        a(f'<div class="row big"><span>V = A × d̄</span><span class="r">{_f(fp["areaM2"])} × '
          f'{_f(det["meanDepthM"], 4)} = <b>{_f(fp["cutM3"])} m³</b></span></div>')
    else:
        a(f'<div class="row"><span>Prisms integrated exactly</span><span class="r">{det["exactPrisms"]:,} → '
          f'{_f(det["exactVolumeM3"])} m³</span></div>')
        a(f'<div class="row"><span>Boundary / crossing prisms refined to ≤ {_g(det["minTriangleM2"], 2)} m²</span>'
          f'<span class="r">{det["refinedPrisms"]:,} → {_f(det["refinedVolumeM3"])} m³</span></div>')
        a(f'<div class="row big"><span>V = Σ exact + Σ refined</span><span class="r">{_f(det["exactVolumeM3"])} + '
          f'{_f(det["refinedVolumeM3"])} = <b>{_f(fp["cutM3"])} m³</b></span></div>')
    a(f'<div class="row"><span>Fill (ground below FRL)</span><span class="r">{_f(fp["fillM3"])} m³</span></div>')
    a('</div>')

    # the detail table
    if method == "simpson":
        mats = [c for c in codes if c in fp["byMaterialM3"]]
        a('<div class="bar sm">Station table · chainage from first extent</div>')
        a('<table class="tbl stations"><thead><tr><th>#</th><th>Chainage m</th><th>Width m</th><th>Cut m²</th>'
          + "".join(f"<th>{_e(_short(c, names.get(c, c)))} m²</th>" for c in mats)
          + '<th>w</th><th>w·A</th></tr></thead><tbody>')
        for i, r in enumerate(det["sections"]):
            w = r["weight"]
            a(f'<tr><td class="idx">{i}</td><td>{_f(r["chainage"])}</td><td>{_f(r["widthM"])}</td>'
              f'<td>{_f(r["cutAreaM2"])}</td>'
              + "".join(f'<td>{_f(r["byMaterialM2"].get(c, 0.0))}</td>' for c in mats)
              + f'<td><span class="pill w{w}">{w}</span></td><td>{_f(r["weightedM2"])}</td></tr>')
        a(f'</tbody><tfoot><tr><td colspan="{6 + len(mats)}">Mean / max cut depth '
          f'<b>{_f(fp["meanDepthM"], 3)}</b> / <b>{_f(fp["maxDepthM"], 3)}</b> m</td></tr></tfoot></table>')
        legend = [f"{_e(_short(c, names.get(c, c)))} = {_e(names.get(c, c))}" for c in mats
                  if _short(c, names.get(c, c)) != names.get(c, c)]
        if legend:
            a(f'<p class="cap">Columns: {" · ".join(legend)}. w is the Simpson weight, w·A the weighted section area.</p>')
    elif method == "average":
        a('<div class="bar sm">Material split · mean thickness in the cut column</div>')
        a('<table class="tbl"><thead><tr><th>Material</th><th>Mean thickness m</th><th>× area m²</th>'
          '<th>= m³</th></tr></thead><tbody>')
        for c, t in det["materialMeanThicknessM"].items():
            if c not in fp["byMaterialM3"]:
                continue
            a(f'<tr><td>{_e(names.get(c, c))}</td><td>{_f(t, 4)}</td><td>{_f(fp["areaM2"])}</td>'
              f'<td>{_f(fp["byMaterialM3"][c])}</td></tr>')
        a(f'</tbody><tfoot><tr><td colspan="4">Mean / max cut depth <b>{_f(fp["meanDepthM"], 3)}</b> / '
          f'<b>{_f(fp["maxDepthM"], 3)}</b> m</td></tr></tfoot></table>')
    else:
        a('<div class="bar sm">Material split · by prism centroid</div>')
        a('<table class="tbl"><thead><tr><th>Material</th><th>m³</th><th>Share</th></tr></thead><tbody>')
        for c in codes:
            if c not in fp["byMaterialM3"]:
                continue
            v = fp["byMaterialM3"][c]
            a(f'<tr><td>{_e(names.get(c, c))}</td><td>{_f(v)}</td>'
              f'<td><span class="pill share">{(100 * v / (fp["cutM3"] or 1)):.1f}%</span></td></tr>')
        a(f'</tbody><tfoot><tr><td colspan="3">Mean / max cut depth <b>{_f(fp["meanDepthM"], 3)}</b> / '
          f'<b>{_f(fp["maxDepthM"], 3)}</b> m</td></tr></tfoot></table>')
    return "\n".join(o)
