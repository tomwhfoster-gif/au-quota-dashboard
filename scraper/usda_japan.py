"""Read USDA Tokyo's 'Safeguard Tracker' PDFs for Japan's beef safeguards.

Each Japanese fiscal year (April to March) has its own tracker, linked from
https://www.usdajapan.org/usjta/ and updated roughly monthly. For beef, the
tracker has two rows (from JFY2023; earlier years have one):
  1. the US-only trigger under the US-Japan Trade Agreement
  2. the combined trigger for imports from the US and the original CPTPP
     members, Australia included. This is the one that matters for Australia.
Figures are Japan Customs data, in tonnes.
"""
from __future__ import annotations

import io
import re

from bs4 import BeautifulSoup

LIST_PAGE = "https://www.usdajapan.org/usjta/"

ROW_RE = re.compile(r"([\d,]{3,})\s+([\d,]+)\s+(\d{1,2}/\d{1,2}/\d{4})\s+([\d,]+)\s+(\d+)\s*%")


def tracker_links(html: str) -> dict[int, str]:
    """{fiscal_year: url} for every 'Safeguard Tracker for JFY ....' link."""
    soup = BeautifulSoup(html, "html.parser")
    out = {}
    for a in soup.find_all("a", href=True):
        m = re.search(r"Safeguard Tracker for JFY\s*(\d{4})", a.get_text(" "))
        if m:
            out[int(m.group(1))] = a["href"]
    return out


def pdf_text(data: bytes) -> str:
    from pypdf import PdfReader
    return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages)


def _n(s: str) -> float:
    return float(s.replace(",", ""))


def _iso(us_date: str) -> str:
    m, d, y = us_date.split("/")
    return f"{y}-{int(m):02d}-{int(d):02d}"


def parse_tracker(text: str, fiscal_year: int) -> list[dict]:
    """Beef rows from a tracker's text. The beef rows come first in the table."""
    updated = re.search(r"Updated:?\s*(\d{1,2}/\d{1,2}/\d{4})", text)
    pork_at = text.find("Pork")
    # Beef rows come first in the table, before the first pork entry
    beef = [m.groups() for m in ROW_RE.finditer(text) if pork_at < 0 or m.start() < pork_at][:2]
    if not beef:
        raise ValueError("no beef trigger rows found in tracker")
    out = []
    labels = (["us_only", "us_plus_cptpp"] if len(beef) == 2 else ["us_only"])
    for label, (trigger, imports, as_of, room, pct) in zip(labels, beef):
        out.append({
            "fiscal_year": fiscal_year, "trigger": label,
            "trigger_level_t": _n(trigger), "imports_to_date_t": _n(imports), "as_of": _iso(as_of),
            "room_remaining_t": _n(room), "pct_filled": float(pct),
            "tracker_updated": _iso(updated.group(1)) if updated else None,
        })
    return out
