"""Collect DAFF's monthly red meat export reports (tonnes by destination).

Called at the end of run_daff_history.py. Incremental: files already read are
listed in data/meat/files_done.csv. Problems here never fail the daily run.

Output: data/meat/exports_monthly.csv with columns
    month (YYYY-MM), destination, product, tonnes, source
"""
from __future__ import annotations

import csv
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from fetch import get_bytes, get_page  # noqa: E402
from meat_exports import FIRST_YEAR, STATS_PAGE, YEAR_PAGE, monthly_report_links, parse_report  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "meat"
OUT = DATA / "exports_monthly.csv"
DONE = DATA / "files_done.csv"
MAX_PER_RUN = 80
FIELDS = ["month", "destination", "product", "tonnes", "source"]


def run() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    done = set()
    if DONE.exists():
        with DONE.open(encoding="utf-8") as f:
            done = {r["url"] for r in csv.DictReader(f) if r["status"].startswith("ok")}
    months_have = set()
    if OUT.exists():
        with OUT.open(encoding="utf-8") as f:
            months_have = {r["month"] for r in csv.DictReader(f)}

    pages = [STATS_PAGE] + [YEAR_PAGE.format(year=y) for y in range(date.today().year - 1, FIRST_YEAR - 1, -1)]
    links = []
    for page in pages:
        try:
            html, _ = get_page(page, must_contain="57", log=lambda *_: None)
            found = monthly_report_links(html)
            print(f"meat: {len(found)} monthly reports listed on {page.rsplit('/', 1)[-1]}")
            links += found
        except Exception as e:  # noqa: BLE001
            print(f"meat: could not read {page} ({e})")
    todo = [u for u in dict.fromkeys(links) if u not in done]
    print(f"meat: {len(todo)} reports not yet read; reading up to {MAX_PER_RUN}")

    new_rows, done_rows = [], []
    for url in todo[:MAX_PER_RUN]:
        try:
            month, rows = parse_report(get_bytes(url))
            key = month.strftime("%Y-%m")
            if key in months_have:
                status = f"ok (month {key} already held)"
            else:
                months_have.add(key)
                fname = url.rsplit("/", 1)[-1]
                new_rows += [{"month": key, **r, "source": fname} for r in rows]
                status = f"ok ({key}, {len(rows)} rows)"
        except Exception as e:  # noqa: BLE001
            status = f"failed: {type(e).__name__}: {str(e)[:150]}"
        print(f"meat: {url.rsplit('/', 1)[-1]} {status}")
        done_rows.append({"url": url, "status": status})
        time.sleep(1)

    if new_rows:
        new_file = not OUT.exists()
        with OUT.open("a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            if new_file:
                w.writeheader()
            w.writerows(new_rows)
    if done_rows:
        new_file = not DONE.exists()
        with DONE.open("a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["url", "status"])
            if new_file:
                w.writeheader()
            w.writerows(done_rows)
    print(f"meat: saved {len(new_rows)} rows from {len(done_rows)} reports")


if __name__ == "__main__":
    run()
