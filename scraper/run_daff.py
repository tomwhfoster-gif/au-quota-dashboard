"""Fetch the DAFF quota usage page, check it, and add any new figures to the history.

Usage:
    python scraper/run_daff.py                 # fetch live page
    python scraper/run_daff.py --html FILE     # parse a saved copy instead (for testing)

Exit code is non-zero if the page could not be fetched or no longer looks right,
so a scheduled run shows as failed (and GitHub emails the owner).
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).parent))
from daff_usage import SOURCE_URL, LayoutChanged, parse_usage_page  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "daff"
SNAPSHOTS = DATA / "snapshots.csv"
QUOTAS = DATA / "quotas.json"
LATEST = DATA / "latest.json"
RAW = DATA / "raw"

SNAPSHOT_FIELDS = ["quota_id", "as_at", "first_seen", "quota_year_label",
                   "quota_total", "shipped", "balance", "pct_shipped", "status"]

# Agreements and quotas that must be on the page. If one disappears the run
# fails, so a layout change can't silently drop data.
EXPECTED_AGREEMENTS = {"AI-ECTA", "A-UK FTA", "EU/UK/US dairy", "EU/UK/US red meat", "IA-CEPA", "JAEPA"}
EXPECTED_QUOTAS = {
    "a-uk-fta/beef-meat", "a-uk-fta/sheep-meat",
    "eu-uk-us-red-meat/eu-hqb", "eu-uk-us-red-meat/eu-sheepmeat",
    "eu-uk-us-red-meat/uk-sheepmeat", "eu-uk-us-red-meat/us-beef-combined",
    "ia-cepa/live-male-cattle", "jaepa/bovine-offal", "ai-ecta/almonds/fcfs",
}

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; au-quota-dashboard/0.1; public data tracker)"}


def fetch(url: str, attempts: int = 3) -> str:
    last = None
    for i in range(attempts):
        try:
            r = requests.get(url, headers=HEADERS, timeout=60)
            r.raise_for_status()
            return r.text
        except requests.RequestException as e:
            last = e
            time.sleep(10 * (i + 1))
    raise RuntimeError(f"Could not fetch {url}: {last}")


def validate(records, meta, today: date) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    if meta["tables_parsed"] < 10:
        errors.append(f"Only {meta['tables_parsed']} tables found (expected 13 or so)")
    agreements = {r.agreement for r in records}
    for a in EXPECTED_AGREEMENTS - agreements:
        errors.append(f"Agreement missing from page: {a}")
    ids = {r.quota_id for r in records}
    for q in EXPECTED_QUOTAS - ids:
        errors.append(f"Quota missing from page: {q}")
    for r in records:
        if r.quota_total is None or r.quota_total <= 0:
            errors.append(f"{r.quota_id}: no quota total")
        if r.shipped is not None and r.shipped < 0:
            errors.append(f"{r.quota_id}: negative shipped figure")
        if (r.shipped is not None and r.quota_total and r.shipped > r.quota_total * 1.02
                and not r.quota_id.endswith("us-beef-combined")):
            warnings.append(f"{r.quota_id}: shipped {r.shipped} exceeds quota {r.quota_total}")
        if r.as_at is None:
            warnings.append(f"{r.quota_id}: no 'as at' date in table title")
        elif r.as_at > today.isoformat():
            errors.append(f"{r.quota_id}: 'as at' date {r.as_at} is in the future")
        elif (today - date.fromisoformat(r.as_at)).days > 120:
            warnings.append(f"{r.quota_id}: figures are more than 120 days old ({r.as_at})")
        rep = r.extra.get("pct_shipped_reported")
        if rep is not None and r.pct_shipped is not None and abs(rep - r.pct_shipped) > 2:
            warnings.append(f"{r.quota_id}: DAFF shows {rep}% but figures give {r.pct_shipped}%")
    return errors, warnings


def load_snapshots() -> list[dict]:
    if not SNAPSHOTS.exists():
        return []
    with SNAPSHOTS.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _fmt(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def update_history(records, today: date) -> tuple[int, list[str]]:
    """Append a row for each quota whose figures are new. Returns rows added and warnings."""
    rows = load_snapshots()
    latest: dict[str, dict] = {}
    for row in rows:
        latest[row["quota_id"]] = row  # file is in time order
    added, warnings = 0, []
    new_rows = []
    for r in records:
        row = {"quota_id": r.quota_id, "as_at": r.as_at or "", "first_seen": today.isoformat(),
               "quota_year_label": r.quota_year_label or "", "quota_total": _fmt(r.quota_total),
               "shipped": _fmt(r.shipped), "balance": _fmt(r.balance),
               "pct_shipped": _fmt(r.pct_shipped), "status": r.status or ""}
        prev = latest.get(r.quota_id)
        same = prev and all(prev[k] == row[k] for k in
                            ("as_at", "quota_total", "shipped", "balance", "status"))
        if same:
            continue
        if prev and prev["shipped"] and row["shipped"] and prev["quota_total"] == row["quota_total"]:
            if float(row["shipped"]) < float(prev["shipped"]):
                warnings.append(f"{r.quota_id}: shipped fell from {prev['shipped']} to {row['shipped']}"
                                " (correction, or a new quota year)")
        new_rows.append(row)
        added += 1
    if new_rows:
        DATA.mkdir(parents=True, exist_ok=True)
        write_header = not SNAPSHOTS.exists()
        with SNAPSHOTS.open("a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=SNAPSHOT_FIELDS)
            if write_header:
                w.writeheader()
            w.writerows(new_rows)
    return added, warnings


def write_reference(records, meta, now: datetime):
    DATA.mkdir(parents=True, exist_ok=True)
    quotas = json.loads(QUOTAS.read_text()) if QUOTAS.exists() else {}
    for r in records:
        q = quotas.setdefault(r.quota_id, {"first_seen": now.date().isoformat()})
        q.update({"agreement": r.agreement, "quota_name": r.quota_name, "sub_period": r.sub_period,
                  "unit": r.unit, "pool": r.extra.get("pool"), "table_title": r.table_title,
                  "last_seen": now.date().isoformat()})
        if "note" in r.extra:
            q["note"] = r.extra["note"]
    QUOTAS.write_text(json.dumps(dict(sorted(quotas.items())), indent=1, ensure_ascii=False))
    LATEST.write_text(json.dumps({
        "fetched_at": now.isoformat(timespec="seconds"),
        **meta,
        "records": [r.as_dict() for r in records],
    }, indent=1, ensure_ascii=False))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--html", help="parse a saved HTML file instead of fetching")
    ap.add_argument("--today", help="override today's date (YYYY-MM-DD), for testing")
    args = ap.parse_args()

    now = datetime.now(timezone.utc)
    today = date.fromisoformat(args.today) if args.today else now.astimezone().date()

    try:
        html = Path(args.html).read_text(encoding="utf-8") if args.html else fetch(SOURCE_URL)
    except Exception as e:  # noqa: BLE001
        print(f"FETCH FAILED: {e}")
        return 2
    try:
        records, meta = parse_usage_page(html, reference=today)
    except LayoutChanged as e:
        print(f"PAGE LAYOUT CHANGED: {e}")
        return 3

    errors, warnings = validate(records, meta, today)
    for w in warnings:
        print(f"warning: {w}")
    if errors:
        for e in errors:
            print(f"ERROR: {e}")
        print("Nothing saved because the page failed its checks.")
        return 4

    added, hist_warnings = update_history(records, today)
    for w in hist_warnings:
        print(f"warning: {w}")
    write_reference(records, meta, now)
    if added and not args.html:
        # Keep a copy of the page whenever its figures change, so the history
        # can be re-read later if the parser is improved.
        RAW.mkdir(parents=True, exist_ok=True)
        (RAW / f"usage_{today.isoformat()}.html").write_text(html, encoding="utf-8")
    print(f"OK: {meta['records']} quotas read, page last updated {meta['page_last_updated']}, "
          f"{added} new history rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
