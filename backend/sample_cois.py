"""Generate FICTIONAL sample certificates of insurance (ACORD 25-style
layout) for the demo and tests. Every name, policy number and limit here
is made up. Run: python sample_cois.py  -> writes PDFs to ./sample_cois/"""
from __future__ import annotations

from datetime import date, timedelta
from io import BytesIO
from zlib import crc32
from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas


def make_coi(insured: str, gl_occ: int, gl_agg: int, auto_csl: int | None,
             workers_comp: bool, additional_insured: str | None,
             expires: date, holder: str = "Northgate Property Management") -> bytes:
    eff = expires - timedelta(days=365)
    d = lambda x: x.strftime("%m/%d/%Y")
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    w, h = letter
    y = h - 50

    def line(txt, size=9, bold=False, dy=14, x=40):
        nonlocal y
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        c.drawString(x, y, txt)
        y -= dy

    line("CERTIFICATE OF LIABILITY INSURANCE", 14, True, 18)
    line("SAMPLE - FICTIONAL DATA FOR DEMO ONLY (ACORD 25-style layout)", 8, False, 20)
    line("PRODUCER: Example Insurance Agency (fictional)")
    line("INSURED:", bold=True, dy=12)
    line(insured, dy=20)
    line("COVERAGES", 10, True, 16)
    line("COMMERCIAL GENERAL LIABILITY", bold=True, dy=12)
    line(f"POLICY NUMBER GL-{crc32((insured).encode()) % 900000 + 100000}  POLICY EFF {d(eff)}  POLICY EXP {d(expires)}", dy=12)
    line(f"EACH OCCURRENCE ${gl_occ:,}", dy=12)
    line(f"GENERAL AGGREGATE ${gl_agg:,}", dy=18)
    if auto_csl:
        line("AUTOMOBILE LIABILITY", bold=True, dy=12)
        line(f"POLICY NUMBER AU-{crc32((insured + 'a').encode()) % 900000 + 100000}  POLICY EFF {d(eff)}  POLICY EXP {d(expires)}", dy=12)
        line(f"COMBINED SINGLE LIMIT ${auto_csl:,}", dy=18)
    if workers_comp:
        line("WORKERS COMPENSATION AND EMPLOYERS' LIABILITY", bold=True, dy=12)
        line(f"POLICY NUMBER WC-{crc32((insured + 'w').encode()) % 900000 + 100000}  POLICY EFF {d(eff)}  POLICY EXP {d(expires)}", dy=12)
        line("E.L. EACH ACCIDENT $500,000", dy=18)
    line("DESCRIPTION OF OPERATIONS / LOCATIONS / VEHICLES", bold=True, dy=12)
    if additional_insured:
        line(f"{additional_insured} is included as additional insured with respect to general liability.", dy=18)
    else:
        line("Roofing and repair work at client properties.", dy=18)
    line("CERTIFICATE HOLDER", bold=True, dy=12)
    line(holder, dy=12)
    line("400 Example Ave, Springfield (fictional)", dy=24)
    line("AUTHORIZED REPRESENTATIVE: (sample)", 8)
    c.showPage()
    c.save()
    return buf.getvalue()


def demo_files(today: date | None = None) -> dict[str, bytes]:
    today = today or date.today()
    return {
        # first upload: limits too low and no additional insured wording
        "ridgeline-roofing-coi.pdf": make_coi(
            "Ridgeline Roofing LLC", 1_000_000, 1_000_000, 1_000_000, True, None,
            today + timedelta(days=365)),
        # corrected certificate from the broker
        "ridgeline-roofing-coi-updated.pdf": make_coi(
            "Ridgeline Roofing LLC", 1_000_000, 2_000_000, 1_000_000, True,
            "Northgate Property Management", today + timedelta(days=365)),
    }


if __name__ == "__main__":
    out = Path(__file__).parent / "sample_cois"
    out.mkdir(exist_ok=True)
    for name, data in demo_files().items():
        (out / name).write_bytes(data)
        print("wrote", out / name)
