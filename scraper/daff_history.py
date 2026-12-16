"""Parse DAFF's historical quota pages (year-end 'final position' tables).

Seven pages, each a run of tables headed "Final position for the <year> quota
year ...". Layouts differ between pages and between years, so this matches
columns by keyword, converts kg to tonnes, maps names onto the same quota ids
the daily scraper uses, and flags figures that don't hang together rather than
silently "fixing" them.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, asdict

from bs4 import BeautifulSoup

BASE = "https://www.agriculture.gov.au/biosecurity-trade/export/from-australia/quota/usage/"

PAGES = {
    "red-meat": "historical-eu-us-red-meat-quota-position",
    "fta-dairy": "historical-fta-dairy-quota-position",
    "wto-dairy": "historical-wto-dairy-quota-position",
    "ia-cepa": "historical-ia-cepa",
    "jaepa": "historical-jaepa-quotas-usage",
    "ai-ecta": "historical-ai-ecta-quota-position",
    "uk-fta": "historical-uk-fta-quota-position",
}

AGREEMENT = {
    "red-meat": "EU/UK/US red meat", "fta-dairy": "EU/UK/US dairy", "wto-dairy": "EU/UK/US dairy",
    "ia-cepa": "IA-CEPA", "jaepa": "JAEPA", "ai-ecta": "AI-ECTA", "uk-fta": "A-UK FTA",
}

# Pages that publish in kilograms. The FTA and WTO dairy tables carry no unit,
# but their totals are a thousand times the tonnes shown on the current page.
KG_PAGES = {"red-meat", "fta-dairy", "wto-dairy", "uk-fta"}


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"\*+", "", name.lower())).strip()


def _dairy_letter(name: str) -> str | None:
    m = re.search(r"\(([A-Z])\)\s*$", name.strip())
    return m.group(1) if m else None


# Published name -> quota id used by the daily scraper. Names not listed here
# get an id of their own (e.g. discontinued quotas).
NAME_MAP = {
    "red-meat": {
        "eu hqb": "eu-uk-us-red-meat/eu-hqb", "uk hqb": "eu-uk-us-red-meat/uk-hqb",
        "usa beef": "eu-uk-us-red-meat/us-beef-combined",
        "eu sheepmeat": "eu-uk-us-red-meat/eu-sheepmeat", "uk sheepmeat": "eu-uk-us-red-meat/uk-sheepmeat",
    },
    "ia-cepa": {
        "potatoes": "ia-cepa/potatoes", "carrots": "ia-cepa/carrots", "oranges": "ia-cepa/oranges",
        "mandarins clementines wilkings and similar citrus hybrids":
            "ia-cepa/mandarins-clementines-wilkings-and-similar-citrus-hybrids",
        "lemons and limes": "ia-cepa/lemons-and-limes", "feed grains": "ia-cepa/feed-grains",
        "live male cattle": "ia-cepa/live-male-cattle",
    },
    "jaepa": {
        "bovine offal": "jaepa/bovine-offal", "pork": "jaepa/pork", "poultry": "jaepa/poultry",
        "preserved prepared meats 1": "jaepa/preserved-prepared-meats-1",
        "preserved prepared meats 2": "jaepa/preserved-prepared-meats-2",
        "apple juice": "jaepa/apple-juice", "orange juice": "jaepa/orange-juice", "honey": "jaepa/honey",
    },
    "ai-ecta": {
        "oranges and mandarins": "ai-ecta/oranges-and-mandarins/fcfs", "pears": "ai-ecta/pears/fcfs",
        "almonds": "ai-ecta/almonds/fcfs",
        "lentils": "ai-ecta/lentils/fcfs",   # annual total; the current page splits it by quarter
        "cotton": "ai-ecta/cotton",          # allocated + first come first served combined
    },
    "uk-fta": {
        "barley": "a-uk-fta/barley", "wheat and meslin": "a-uk-fta/wheat-and-meslin",
        "rice long grain": "a-uk-fta/rice-long-grain", "rice broken": "a-uk-fta/rice-broken",
        "milk cream yoghurt and whey": "a-uk-fta/milk-cream-yoghurt-and-whey",
        "butter": "a-uk-fta/butter", "cheese and curd": "a-uk-fta/cheese-and-curd",
        "beef meat": "a-uk-fta/beef-meat", "sheepmeat": "a-uk-fta/sheep-meat",
        "sugar oct sep": "a-uk-fta/sugar", "sugar may sep": "a-uk-fta/sugar",
    },
}
# US FTA dairy, matched on the letter code
FTA_DAIRY_LETTERS = {
    "A": "american-cheese-a/fcfs", "B": "butter-b/allocated", "D": "condensed-milk-d/fcfs",
    "F": "other-milk-powders-f/fcfs", "H": "cheddar-h/allocated", "I": "ice-cream-i/fcfs",
    "K": "skim-milk-powder-k/fcfs", "L": "other-dairy-products-l/fcfs", "M": "cream-m/fcfs",
    "O": "other-cheese-o/fcfs", "T": "swiss-cheese-t/fcfs", "U": "european-cheese-u/fcfs",
    "Z": "goya-cheese-z",
}
WTO_DAIRY_LETTERS = {
    "E": "eu-cheddar-bulk-e", "P": "eu-cheese-for-processing-p", "C": "us-cheddar-cheese-c",
    "G": "us-granular-cheese-g", "N": "nspf-cheese-n", "S": "us-swiss-cheese-s",
}


@dataclass
class FinalPosition:
    quota_id: str
    agreement: str
    quota_name: str          # as published
    quota_year: str          # as published: "2024", "2025-26"
    year_end: str | None     # "as at" date when the page gives one
    unit: str
    quota_total: float | None
    shipped: float | None
    balance: float | None
    pct_shipped: float | None
    non_quota: float | None
    source: str
    flags: str = ""

    def as_dict(self):
        return asdict(self)


def parse_number(text: str) -> float | None:
    t = re.sub(r"[\s,%​ ]", "", text or "")
    if t in ("", "-", "NA", "N/A"):
        return None
    try:
        return float(t)
    except ValueError:
        return None


TITLE_RE = re.compile(r"Final position for the (\d{4}(?:-\d{2})?) quota year(?:.*?\(as at (\d{1,2} \w+ \d{4})\))?", re.I)


def _title_for(table) -> str:
    if table.caption and TITLE_RE.search(table.caption.get_text(" ")):
        return " ".join(table.caption.get_text(" ").split())
    s = table.find_previous(string=TITLE_RE)
    return " ".join(str(s).split()) if s else ""


def _quota_id(page: str, name: str) -> str:
    agreement_slug = re.sub(r"[^a-z0-9]+", "-", AGREEMENT[page].lower()).strip("-")
    if page == "fta-dairy":
        letter = _dairy_letter(name)
        if letter in FTA_DAIRY_LETTERS:
            return f"eu-uk-us-dairy/{FTA_DAIRY_LETTERS[letter]}"
    if page == "wto-dairy":
        letter = _dairy_letter(name)
        if letter in WTO_DAIRY_LETTERS:
            return f"eu-uk-us-dairy/{WTO_DAIRY_LETTERS[letter]}"
    k = _key(re.sub(r"\(\d{4}-\d{2}\)", "", name))
    mapped = NAME_MAP.get(page, {}).get(k)
    return mapped or f"{agreement_slug}/{k.replace(' ', '-')}"


def _roles(headers: list[str]) -> dict[str, int]:
    roles = {}
    for i, h in enumerate(h.lower() for h in headers):
        if i == 0:
            roles["name"] = i
        elif h.startswith("total quota"):
            roles["total"] = i
        elif "certificates" in h:
            roles["certificates"] = i
        elif "non-quota" in h:
            roles["non_quota"] = i
        elif "% remaining" in h:
            roles["pct_remaining"] = i
        elif "%" in h or "volume issued %" in h:
            roles["pct"] = i
        elif ("shipped" in h or "issued" in h) and "shipped" not in roles:
            roles["shipped"] = i
        elif "remaining" in h or "unused" in h:
            roles["balance"] = i
    return roles


def parse_history_page(page: str, html: str) -> list[FinalPosition]:
    soup = BeautifulSoup(html, "html.parser")
    out: list[FinalPosition] = []
    unit_scale = 1000.0 if page in KG_PAGES else 1.0
    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        if not rows:
            continue
        title = _title_for(table)
        roles = None
        for tr in rows:
            cells = [" ".join(c.get_text(" ").split()) for c in tr.find_all(["th", "td"])]
            if not cells:
                continue
            # A title row inside the table switches the year (AI-ECTA does this)
            if len(cells) == 1:
                if TITLE_RE.search(cells[0]):
                    title = cells[0]
                continue
            if cells[0].lower() in ("quota type", "product") or (roles is None and parse_number(cells[1]) is None):
                roles = _roles(cells)
                continue
            if roles is None or "total" not in roles:
                continue
            m = TITLE_RE.search(title)
            if not m:
                continue
            year, as_at = m.group(1), m.group(2)
            name = cells[0]
            row_year = re.search(r"\((\d{4}-\d{2})\)", name)
            get = lambda r: cells[roles[r]] if r in roles and roles[r] < len(cells) else ""  # noqa: E731
            total_raw, shipped_raw = get("total"), get("shipped")
            total = parse_number(total_raw)
            shipped = parse_number(shipped_raw)
            balance = parse_number(get("balance"))
            non_quota = parse_number(get("non_quota"))
            flags = []
            if shipped is None and shipped_raw:
                flags.append(f"shipped shown as '{shipped_raw}'")
            if total is not None:
                total /= unit_scale
            if shipped is not None:
                shipped /= unit_scale
            if balance is not None:
                balance /= unit_scale
            if non_quota is not None:
                non_quota /= unit_scale
            if balance is None and total is not None and shipped is not None:
                balance = total - shipped
            pct = round(100 * shipped / total, 2) if (total and shipped is not None) else None

            reported_pct = parse_number(get("pct"))
            if reported_pct is None and "pct_remaining" in roles:
                rem = parse_number(get("pct_remaining"))
                reported_pct = None if rem is None else 100 - rem
            if shipped is not None and shipped < 0:
                flags.append("negative shipped figure")
            if pct is not None and reported_pct is not None and abs(pct - reported_pct) > 3:
                flags.append(f"DAFF shows {reported_pct:g}% but figures give {pct:g}%")
            if pct is not None and pct > 101:
                flags.append("shipped exceeds quota")
            if (total is not None and shipped is not None and balance is not None and total
                    and abs((total - shipped) - balance) > max(0.01 * total, 1)):
                flags.append("total minus shipped does not equal balance")

            unit = "t"
            if page == "ia-cepa" and "cattle" in name.lower():
                unit = "head"
            out.append(FinalPosition(
                quota_id=_quota_id(page, name), agreement=AGREEMENT[page],
                quota_name=re.sub(r"\s*\*+$", "", name), quota_year=row_year.group(1) if row_year else year,
                year_end=as_at, unit=unit, quota_total=total, shipped=shipped, balance=balance,
                pct_shipped=pct, non_quota=non_quota, source=BASE + PAGES[page], flags="; ".join(flags),
            ))

    # The AI-ECTA page repeats some years. Keep the first copy and note any conflict.
    seen: dict[tuple, FinalPosition] = {}
    deduped = []
    for r in out:
        k = (r.quota_id, r.quota_year)
        if k in seen:
            if (seen[k].quota_total, seen[k].shipped) != (r.quota_total, r.shipped):
                seen[k].flags = "; ".join(filter(None, [seen[k].flags, "page shows a second, different figure for this year"]))
            continue
        seen[k] = r
        deduped.append(r)

    # Same non-zero shipped figure two years running is usually a copy-paste slip.
    by_id: dict[str, list[FinalPosition]] = {}
    for r in deduped:
        by_id.setdefault(r.quota_id, []).append(r)
    for rs in by_id.values():
        rs.sort(key=lambda r: r.quota_year)
        for a, b in zip(rs, rs[1:]):
            if (a.shipped and a.shipped == b.shipped and a.shipped > 1
                    and (b.pct_shipped or 0) < 99):  # a quota full two years running is normal
                b.flags = "; ".join(filter(None, [b.flags, f"shipped identical to {a.quota_year}"]))
    return deduped
