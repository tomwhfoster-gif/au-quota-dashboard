"""Parse the DAFF 'Quota usage reports' page into tidy quota records.

Page: https://www.agriculture.gov.au/biosecurity-trade/export/from-australia/quota/usage

Layout (as at Dec 2026): one <h2> per agreement, then collapsible <h3><button>
headings, each followed by a <table>. Each button holds the table title and an
"(as at <date>)" stamp. Column labels vary between tables, so columns are
matched by keyword rather than by position.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict
from datetime import date, datetime

from bs4 import BeautifulSoup, Tag

SOURCE_URL = "https://www.agriculture.gov.au/biosecurity-trade/export/from-australia/quota/usage"

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july",
     "august", "september", "october", "november", "december"], start=1)}


class LayoutChanged(Exception):
    """Raised when the page no longer looks the way the parser expects."""


@dataclass
class QuotaRecord:
    quota_id: str              # stable key, e.g. "auk-fta/beef-meat"
    agreement: str             # e.g. "A-UK FTA"
    table_title: str
    quota_name: str
    sub_period: str | None     # e.g. "Quarter 1 (Jan - Mar)" for lentils
    unit: str                  # "t" or "head"
    quota_year_label: str | None  # e.g. "Year 4", "2026-27"
    as_at: str | None          # ISO date the figures relate to
    quota_total: float | None
    shipped: float | None
    balance: float | None
    pct_shipped: float | None  # computed from shipped / total where possible
    status: str | None         # e.g. "FULL", FCFS "Yes"
    extra: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return asdict(self)


# ---------- small helpers ----------

def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("\xa0", " ")).strip()


def _slug(text: str) -> str:
    text = re.sub(r"\(.*?\)|\*+|#", "", text.lower())
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def parse_number(text: str) -> float | None:
    t = _clean(text).replace(",", "")
    if t in ("", "-", "NA", "N/A", "na", "n/a"):
        return None
    try:
        return float(t)
    except ValueError:
        return None


def parse_as_at(title: str, reference: date) -> str | None:
    """Pull 'as at 7 December 2026' from a title. If the year is missing,
    assume the most recent such date on or before the reference date."""
    m = re.search(r"as at (\d{1,2}) ([A-Za-z]+)(?: (\d{4}))?", title, re.I)
    if not m:
        return None
    day, month_name, year = m.groups()
    month = MONTHS.get(month_name.lower())
    if not month:
        return None
    if year:
        return date(int(year), month, int(day)).isoformat()
    guess = date(reference.year, month, int(day))
    if guess > reference:
        guess = date(reference.year - 1, month, int(day))
    return guess.isoformat()


def _agreement_label(h2_text: str, h2_id: str | None) -> str:
    known = {
        "ai-ecta": "AI-ECTA",
        "auk-fta": "A-UK FTA",
        "eu-uk-us-red-meat": "EU/UK/US red meat",
        "ia-cepa": "IA-CEPA",
        "jaepa": "JAEPA",
    }
    if h2_id and h2_id in known:
        return known[h2_id]
    if "dairy" in h2_text.lower():
        return "EU/UK/US dairy"
    return _clean(re.sub(r"quota position", "", h2_text, flags=re.I))


def _expand_rows(table: Tag) -> list[list[str]]:
    """Return the body rows as a grid, filling in cells covered by rowspan."""
    rows = table.find("tbody").find_all("tr") if table.find("tbody") else table.find_all("tr")[1:]
    grid: list[list[str]] = []
    carry: dict[int, tuple[str, int]] = {}  # column -> (text, rows left)
    for tr in rows:
        cells = tr.find_all(["td", "th"])
        out: list[str] = []
        col = 0
        it = iter(cells)
        while True:
            if col in carry:
                text, left = carry[col]
                out.append(text)
                carry[col] = (text, left - 1)
                if carry[col][1] <= 0:
                    del carry[col]
                col += 1
                continue
            cell = next(it, None)
            if cell is None:
                break
            text = _clean(cell.get_text(" "))
            span = int(cell.get("rowspan", 1) or 1)
            if span > 1:
                carry[col] = (text, span - 1)
            out.append(text)
            col += 1
        grid.append(out)
    return grid


def _classify_columns(headers: list[str]) -> dict[str, int]:
    """Map our field names to column positions using keywords."""
    roles: dict[str, int] = {}
    for i, raw in enumerate(headers):
        h = raw.lower()
        if i == 0:
            roles["name"] = i
        elif h.startswith("combined access"):
            roles["combined_total"] = i
        elif h.startswith("total quota") or h.startswith("access amount"):
            roles["total"] = i
        elif "% remaining" in h:
            roles["pct_remaining"] = i
        elif h.startswith("%"):
            roles["pct_shipped_reported"] = i
        elif "non-quota" in h:
            roles["non_quota"] = i
        elif "shipped" in h or h.startswith("issued"):
            roles["shipped"] = i
        elif "remaining" in h:
            roles["balance"] = i
        elif "status" in h or "fcfs available" in h:
            roles["status"] = i
        elif h in ("unreserved", "unallocated"):
            roles[h] = i
        else:
            roles[f"col_{i}"] = i
    for needed in ("name", "total"):
        if needed not in roles and "combined_total" not in roles:
            raise LayoutChanged(f"Could not find '{needed}' column in headers {headers}")
    return roles


def _year_label(headers: list[str], name: str) -> str | None:
    m = re.search(r"\((\d{4}-\d{2})\)", name)
    if m:
        return m.group(1)
    for h in headers:
        m = re.search(r"Year (\d+)", h)
        if m:
            return f"Year {m.group(1)}"
    return None


# ---------- main parse ----------

def parse_usage_page(html: str, reference: date | None = None) -> tuple[list[QuotaRecord], dict]:
    reference = reference or date.today()
    soup = BeautifulSoup(html, "html.parser")

    page_updated = None
    m = re.search(r"last updated:?\s*(\d{1,2} [A-Za-z]+ \d{4})", soup.get_text(" "), re.I)
    if m:
        page_updated = datetime.strptime(m.group(1), "%d %B %Y").date().isoformat()

    records: list[QuotaRecord] = []
    tables_seen = 0
    for table in soup.find_all("table"):
        tables_seen += 1
        h3 = table.find_previous("h3")
        h2 = table.find_previous("h2")  # nearest agreement heading
        if h3 is None or h2 is None:
            raise LayoutChanged("Table found without its heading")
        title = _clean(h3.get_text(" "))
        agreement = _agreement_label(_clean(h2.get_text(" ")), h2.get("id"))
        as_at = parse_as_at(title, reference)

        header_row = table.find("thead").find("tr") if table.find("thead") else table.find("tr")
        headers = [_clean(th.get_text(" ")) for th in header_row.find_all(["th", "td"])]
        roles = _classify_columns(headers)
        unit = "t/head" if "tn/head" in " ".join(headers).lower() else "t"
        new_entrant = headers[0].lower().startswith("new entrant")
        fcfs = "first come first served" in title.lower()
        allocated = "allocated" in title.lower()

        group = None
        for row in _expand_rows(table):
            if not row or not row[0]:
                continue
            name = row[0]
            values = {k: (row[i] if i < len(row) else "") for k, i in roles.items()}
            numeric_cells = [parse_number(v) for k, v in values.items() if k != "name"]
            if all(v is None for v in numeric_cells) and not values.get("status"):
                group = name  # e.g. "Lentils" heading row with quarters below it
                continue
            sub_period = None
            if group and re.match(r"quarter \d", name, re.I):
                sub_period, name = name, group
            else:
                group = None

            total = parse_number(values.get("total", ""))
            shipped = parse_number(values.get("shipped", ""))
            balance = parse_number(values.get("balance", ""))
            extra = {}
            if "pct_remaining" in values:
                extra["pct_remaining_reported"] = parse_number(values["pct_remaining"])
            if "pct_shipped_reported" in values:
                extra["pct_shipped_reported"] = parse_number(values["pct_shipped_reported"])
            for k in ("non_quota", "unreserved", "unallocated", "combined_total"):
                if k in values:
                    extra[k] = parse_number(values[k])
            if new_entrant:
                extra["pool"] = "new entrant"
            elif fcfs:
                extra["pool"] = "first come first served"
            elif allocated:
                extra["pool"] = "allocated"

            row_unit = unit
            if unit == "t/head":
                row_unit = "head" if "cattle" in name.lower() else "t"

            # US beef: WTO and FTA access amounts share one combined figure and
            # one shipped figure (rowspan). Keep the per-arrangement rows for
            # their status, and add one combined record that carries the fill.
            if "combined_total" in values:
                extra["shipped_combined"] = shipped
                shipped = None

            pct = round(100 * shipped / total, 2) if (shipped is not None and total) else None
            if balance is None and total is not None and shipped is not None:
                balance = round(total - shipped, 3)

            clean_name = _clean(re.sub(r"\*+|#", "", name))
            pool_tag = {"new entrant": "new-entrant", "first come first served": "fcfs",
                        "allocated": "allocated"}.get(extra.get("pool"), "")
            qid_parts = [_slug(agreement), _slug(clean_name)]
            if re.search(r"\((\w)\)", clean_name):  # keep US dairy letter codes distinct
                qid_parts[-1] += "-" + re.search(r"\((\w)\)", clean_name).group(1).lower()
            if pool_tag and agreement in ("AI-ECTA", "EU/UK/US dairy"):
                qid_parts.append(pool_tag)
            if sub_period:
                qid_parts.append(_slug(sub_period.split("(")[0]))
            records.append(QuotaRecord(
                quota_id="/".join(p for p in qid_parts if p),
                agreement=agreement,
                table_title=title,
                quota_name=clean_name,
                sub_period=sub_period,
                unit=row_unit,
                quota_year_label=_year_label(headers, name),
                as_at=as_at,
                quota_total=total,
                shipped=shipped,
                balance=balance,
                pct_shipped=pct,
                status=values.get("status") or None,
                extra=extra,
            ))

        # One combined record for US beef
        if "combined_total" in roles:
            grid = _expand_rows(table)
            comb_total = parse_number(grid[0][roles["combined_total"]])
            comb_shipped = parse_number(grid[0][roles["shipped"]])
            records.append(QuotaRecord(
                quota_id=f"{_slug(agreement)}/us-beef-combined",
                agreement=agreement, table_title=title,
                quota_name="US Beef (WTO + FTA combined)", sub_period=None, unit="t",
                quota_year_label=None, as_at=as_at,
                quota_total=comb_total, shipped=comb_shipped,
                balance=round(comb_total - comb_shipped, 3) if comb_total and comb_shipped is not None else None,
                pct_shipped=round(100 * comb_shipped / comb_total, 2) if comb_total and comb_shipped is not None else None,
                status=None, extra={"note": "Beef exports to the US are unlimited under AUSFTA since 2023; above the combined amount the AUSFTA safeguard can apply if US price conditions are met."},
            ))

    # Rows that only differ by a bracketed label, e.g. "US Beef (WTO)" and
    # "US Beef (FTA)", get that label added to their id.
    counts: dict[str, int] = {}
    for r in records:
        counts[r.quota_id] = counts.get(r.quota_id, 0) + 1
    for r in records:
        if counts[r.quota_id] > 1:
            label = re.search(r"\(([^)]+)\)", r.quota_name)
            if label:
                r.quota_id += "-" + _slug(label.group(1))
    ids = [r.quota_id for r in records]
    if len(ids) != len(set(ids)):
        raise LayoutChanged(f"Duplicate quota ids: {sorted({i for i in ids if ids.count(i) > 1})}")

    meta = {"source_url": SOURCE_URL, "page_last_updated": page_updated,
            "tables_parsed": tables_seen, "records": len(records)}
    return records, meta
