#!/usr/bin/env python3
"""Regenerate src/groundmodel/report/brandfont.py from the Untitled Sans OTFs.

Usage:  python3 tools/embed_fonts.py path/to/font/dir

The directory must hold UntitledSans-Regular.otf, UntitledSans-Medium.otf and
UntitledSans-Bold.otf. Each is subset to the characters the reports use (Latin,
punctuation, currency, arrows, maths and geometric symbols) and base64-encoded
into a Python module, so every report is one self-contained HTML file.

Needs fonttools:  pip install fonttools
"""
from __future__ import annotations

import base64
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

# what the reports actually set: Latin + the symbol blocks the prose and the
# formula cards draw on. Anything outside this never appears in a report.
UNICODES = (
    "U+0020-00FF,U+0131,U+0152-0153,U+0370-03FF,U+2000-206F,U+2070-209F,"
    "U+20A0-20BF,U+2100-214F,U+2150-218F,U+2190-21FF,U+2200-22FF,U+2300-23FF,"
    "U+25A0-25FF,U+2600-26FF,U+2700-27BF"
)
FACES = (("UntitledSans-Regular.otf", "400"),
         ("UntitledSans-Medium.otf", "500 600"),
         ("UntitledSans-Bold.otf", "700 800"))
OUT = Path(__file__).resolve().parent.parent / "src" / "groundmodel" / "report" / "brandfont.py"

HEADER = '''"""Untitled Sans, embedded.

GENERATED FILE — do not edit by hand.

The three Untitled Sans OTFs, subset to the characters the reports use and
base64-encoded, so a report is a single self-contained HTML file that prints
with the right typeface on a machine that has no fonts installed.

Regenerate with tools/embed_fonts.py after replacing the OTFs.
"""

FONT_CSS = (
'''


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    src = Path(argv[1])
    missing = [n for n, _ in FACES if not (src / n).is_file()]
    if missing:
        print("missing from %s: %s" % (src, ", ".join(missing)), file=sys.stderr)
        return 1

    with tempfile.TemporaryDirectory() as tmp, OUT.open("w", encoding="utf-8") as out:
        out.write(HEADER)
        for name, weight in FACES:
            sub = Path(tmp) / name
            subprocess.run(
                [sys.executable, "-m", "fontTools.subset", str(src / name),
                 f"--unicodes={UNICODES}", "--layout-features=*",
                 "--no-hinting", "--desubroutinize", f"--output-file={sub}"],
                check=True)
            b64 = base64.b64encode(sub.read_bytes()).decode()
            out.write(f'    \'@font-face{{font-family:"Untitled Sans";font-style:normal;'
                      f'font-weight:{weight};\'\n')
            out.write("    'font-display:block;src:url(data:font/otf;base64,'\n")
            for chunk in textwrap.wrap(b64, 110):
                out.write(f'    "{chunk}"\n')
            out.write("    ') format(\"opentype\")}'\n")
        out.write(")\n")
    print(f"wrote {OUT} ({OUT.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
