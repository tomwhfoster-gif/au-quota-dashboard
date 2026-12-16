"""Read DAFF's monthly '57 Destination Report' red meat export files.

Each Excel file holds one month of shipments (tonnes shipped weight) by
destination and product. The layout moved between years (older files start
with the title row; newer ones have a 'Report information' block first, and
the columns sit further right), so rows and columns are found by their labels.

Files are listed on DAFF's yearly red meat statistics pages (2016 onwards are
Excel; earlier years are Word documents and are not read).
"""
from __future__ import annotations

import io
import re
from datetime import date

from bs4 import BeautifulSoup
from openpyxl import load_workbook

SITE = "https://www.agriculture.gov.au"
STATS_PAGE = SITE + "/biosecurity-trade/export/controlled-goods/meat/statistics"
YEAR_PAGE = STATS_PAGE + "/red-meat-stats-{year}"
FIRST_YEAR = 2016

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july",
     "august", "september", "october", "november", "december"], start=1)}

# Columns kept, by their label in the report -> our product name
PRODUCTS = {
    "chilled beef & veal total": "beef_chilled",
    "frozen total": "beef_frozen",
    "beef & veal total": "beef_veal",
    "total mutton": "mutton",
    "total lamb": "lamb",
    "total goat": "goat",
    "pork total": "pork",
    "total meats": "all_meat",
}


class ReportLayoutChanged(Exception):
    pass


def _clean(v) -> str:
    return re.sub(r"\s+", " ", str(v or "").replace("&amp;", "&")).strip()


def monthly_report_links(html: str) -> list[str]:
    """Absolute URLs of monthly 57-destination Excel files on a stats page."""
    soup = BeautifulSoup(html, "html.parser")
    urls = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        name = href.rsplit("/", 1)[-1].lower()
        # m57dest / m57d = monthly; f57 and c57 are year-to-date versions
        if re.search(r"(^|_)m57d(est)?(_\d+)?\.xlsx$", name):
            urls.append(href if href.startswith("http") else SITE + href)
    return list(dict.fromkeys(urls))


def parse_report(data: bytes) -> tuple[date, list[dict]]:
    """Return (month, rows) where rows are {destination, product, tonnes}."""
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    ws = wb.worksheets[0]
    month = None
    header_idx = None
    rows_out = []
    for row in ws.iter_rows(values_only=True):
        cells = [_clean(c) for c in row]
        if not any(cells):
            continue
        first = cells[0]
        if month is None:
            m = re.search(r"Monthly - 57 Destination Report - ([A-Za-z]+) (\d{4})", " ".join(cells))
            if m and m.group(1).lower() in MONTHS:
                month = date(int(m.group(2)), MONTHS[m.group(1).lower()], 1)
                continue
        if header_idx is None:
            if first.lower() == "destinations":
                labels = [c.lower() for c in cells]
                header_idx = {PRODUCTS[l]: i for i, l in enumerate(labels) if l in PRODUCTS}
                missing = {"beef_veal", "mutton", "lamb"} - set(header_idx)
                if missing:
                    raise ReportLayoutChanged(f"columns not found: {sorted(missing)}")
            continue
        if not first:
            continue
        for product, i in header_idx.items():
            v = row[i] if i < len(row) else None
            if v in (None, ""):
                continue
            try:
                tonnes = float(v)
            except (TypeError, ValueError):
                continue
            rows_out.append({"destination": first, "product": product, "tonnes": round(tonnes, 4)})
    wb.close()
    if month is None:
        raise ReportLayoutChanged("report month not found in title")
    if header_idx is None:
        raise ReportLayoutChanged("'Destinations' header row not found")
    if not any(r["destination"] == "Total Aus" for r in rows_out):
        raise ReportLayoutChanged("'Total Aus' row not found")
    return month, rows_out
