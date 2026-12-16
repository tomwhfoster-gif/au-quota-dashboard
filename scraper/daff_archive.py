"""Read Internet Archive copies of DAFF's quota usage page to recover
in-year fill positions from past years (2017 onwards).

The page layout has changed over time. Copies from 2022 on mostly match the
current layout, so the daily parser is tried first. Older copies use a simpler
layout (one <h3> title per table, no agreement headings, kilograms rather than
tonnes), handled by `parse_old_layout` below.

Units are settled by comparing each quota's total with the published year-end
total for that quota, so a table in kg can't be mistaken for tonnes.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, asdict
from datetime import date

from bs4 import BeautifulSoup

from daff_history import FTA_DAIRY_LETTERS, _dairy_letter, _quota_id, _roles
from daff_usage import LayoutChanged, parse_as_at, parse_usage_page

CDX = "https://web.archive.org/cdx/search/cdx"
PAGE_URLS = [
    "agriculture.gov.au/export/from-australia/quota/usage",                    # 2017-2021
    "agriculture.gov.au/biosecurity-trade/export/from-australia/quota/usage",  # 2022 on
]
KNOWN_AGREEMENTS = {"AI-ECTA", "A-UK FTA", "EU/UK/US dairy", "EU/UK/US red meat", "IA-CEPA", "JAEPA"}


@dataclass
class ArchivedPosition:
    quota_id: str
    quota_year: str
    as_at: str
    capture: str          # archive timestamp, e.g. 20170901123456
    unit: str
    quota_total: float | None
    shipped: float | None
    pct_shipped: float | None
    layout: str           # "current" or "old"

    def as_dict(self):
        return asdict(self)


def num(text: str) -> float | None:
    """Lenient number reader for old pages: '2, 307,000', '7,492,000i', '+0'."""
    t = re.sub(r"[^0-9.\-]", "", text or "")
    if t in ("", "-", ".", "-."):
        return None
    try:
        return float(t)
    except ValueError:
        return None


def _page_for_title(title: str) -> str | None:
    t = title.lower()
    if "by quarter" in t or "first come first served eu hqb" in t:
        return None
    if "jaepa" in t:
        return "jaepa"
    if "ia-cepa" in t:
        return "ia-cepa"
    if "ai-ecta" in t:
        return "ai-ecta"
    if "a-uk" in t or "uk fta" in t:
        return "uk-fta"
    if "fta dairy" in t:
        return "fta-dairy"
    if "wto dairy" in t:
        return "wto-dairy"
    if "hqb" in t or "sheepmeat" in t or "sheepm" in t or "us beef" in t:
        return "red-meat"
    return None


def _pool(title: str, header0: str) -> str | None:
    t = (title + " " + header0).lower()
    if "new entrant" in t:
        return "new-entrant"
    if "first come first served" in t:
        return "fcfs"
    if "allocated" in t:
        return "allocated"
    return None


def parse_old_layout(html: str, capture_date: date) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for table in soup.find_all("table"):
        h = table.find_previous(["h2", "h3", "h4"])
        title = " ".join(h.get_text(" ").replace("​", "").split()) if h else ""
        page = _page_for_title(title)
        as_at = parse_as_at(title, capture_date)
        if not page or not as_at:
            continue
        rows = table.find_all("tr")
        header = [" ".join(c.get_text(" ").replace("\xa0", " ").split()) for c in rows[0].find_all(["th", "td"])]
        roles = _roles(header)
        if "total" not in roles or "shipped" not in roles:
            continue
        pool = _pool(title, header[0])
        for tr in rows[1:]:
            cells = [" ".join(c.get_text(" ").replace("​", "").split()) for c in tr.find_all(["th", "td"])]
            if len(cells) < len(header) or not cells[0] or cells[0].lower().startswith("total"):
                continue
            name = cells[0]
            qid = _quota_id(page, name)
            if page == "fta-dairy" and pool:
                letter = _dairy_letter(name)
                mapped = FTA_DAIRY_LETTERS.get(letter, "") if letter else ""
                if "/" in mapped:  # only quotas that are split into pools today
                    qid = f"eu-uk-us-dairy/{mapped.split('/')[0]}/{pool}"
            if page == "ai-ecta" and name.lower().startswith("cotton") and pool:
                qid = f"ai-ecta/cotton/{pool}"
            out.append({"quota_id": qid, "name": name, "as_at": as_at,
                        "total": num(cells[roles["total"]]), "shipped": num(cells[roles["shipped"]]),
                        "header": " ".join(header), "page": page})
    return out


def parse_capture(html: str, capture_date: date) -> tuple[list[dict], str]:
    """Return raw rows (units not yet settled) and which layout was used."""
    try:
        records, _ = parse_usage_page(html, reference=capture_date)
        if len({r.agreement for r in records} & KNOWN_AGREEMENTS) >= 4:
            rows = []
            for r in records:
                rows.append({"quota_id": r.quota_id, "name": r.quota_name, "as_at": r.as_at,
                             "total": r.quota_total, "shipped": r.shipped, "header": r.table_title,
                             "page": None, "year_label": r.quota_year_label})
            return rows, "current"
    except (LayoutChanged, AttributeError, IndexError, ValueError):
        pass
    return parse_old_layout(html, capture_date), "old"


def quota_year_for(quota_id: str, name: str, as_at: str, header: str = "") -> str:
    m = re.search(r"\((\d{4}-\d{2})\)", name)
    if m:
        return m.group(1)
    d = date.fromisoformat(as_at)
    if quota_id.startswith("jaepa/"):
        # JAEPA tables name the agreement year (Year 1 = 2014, April to March).
        # DAFF sometimes shows the new year's table before 1 April, so trust this first.
        y = re.search(r"Year\W+(\d+)", header)
        if y:
            return str(2013 + int(y.group(1)))
        # otherwise Japanese fiscal year, April to March
        return str(d.year if d.month >= 4 else d.year - 1)
    if quota_id in ("eu-uk-us-red-meat/eu-hqb", "eu-uk-us-red-meat/uk-hqb"):  # July to June
        start = d.year if d.month >= 7 else d.year - 1
        return f"{start}-{str(start + 1)[2:]}"
    return str(d.year)


def settle_units(rows: list[dict], reference_totals: dict[str, dict[str, float]]) -> list[dict]:
    """Pick tonnes or kg for each row by comparing with known year-end totals.

    reference_totals maps quota_id -> {quota_year: total in tonnes}.
    """
    for r in rows:
        ref = reference_totals.get(r["quota_id"], {})
        total = r["total"]
        scale = None
        if ref and total:
            nearest = ref.get(r["year"]) or ref[min(ref, key=lambda y: abs(int(y[:4]) - int(r["year"][:4])))]
            candidates = {1.0: abs(total - nearest), 1000.0: abs(total / 1000 - nearest)}
            scale = min(candidates, key=candidates.get)
            if candidates[scale] > 0.6 * nearest:   # neither fits: leave it out rather than guess
                scale = None
        if scale is None:
            h = r["header"].lower()
            if "kg" in h:
                scale = 1000.0
            elif "tn" in h or "tonne" in h or "head" in h:
                scale = 1.0
        r["scale"] = scale
    return rows


def check_against_year_end(rows: list[dict], reference: dict[str, dict[str, float]]) -> list[dict]:
    """Drop rows whose quota total doesn't match the year-end total for the
    year we assigned. Early in a year DAFF sometimes still shows last year's
    tables (or a stale table left over from an older year), and those would
    otherwise be filed under the wrong year.

    A table showing last year's totals in January to March is kept, filed
    under last year, because it's that year's closing position.
    """
    kept = []
    for r in rows:
        ref = reference.get(r["quota_id"], {})
        total_t = r["total"] / r["scale"]
        if not ref or r["year"] not in ref:
            kept.append(r)
            continue
        if abs(total_t - ref[r["year"]]) <= 0.01 * ref[r["year"]]:
            kept.append(r)
            continue
        if re.fullmatch(r"\d{4}", r["year"]) and int(r["as_at"][5:7]) <= 3:
            prev = str(int(r["year"]) - 1)
            if prev in ref and abs(total_t - ref[prev]) <= 0.01 * ref[prev]:
                r["year"] = prev
                kept.append(r)
                continue
        r["dropped"] = f"total {total_t:g} does not match {r['year']} year-end total {ref[r['year']]:g}"
    return kept
