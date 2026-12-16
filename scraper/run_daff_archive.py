"""Work through Internet Archive copies of DAFF's quota usage page and save the
in-year positions they show. Called at the end of run_daff_history.py.

Incremental: captures already processed are listed in
data/daff/archive_captures_done.csv, so each run only reads new ones (at most
MAX_PER_RUN, to stay polite to the archive). Problems here never fail the
daily run, because this data only fills in past years.
"""
from __future__ import annotations

import csv
import sys
import time
from datetime import date
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).parent))
from daff_archive import CDX, PAGE_URLS, ArchivedPosition, parse_capture, quota_year_for, settle_units  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "daff"
OUT = DATA / "archive_snapshots.csv"
DONE = DATA / "archive_captures_done.csv"
HISTORY = DATA / "history_final.csv"
MAX_PER_RUN = 40
PAUSE_SECONDS = 4
HEADERS = {"User-Agent": "au-quota-dashboard/0.1 (public quota tracker; github.com/tomwhfoster-gif/au-quota-dashboard)"}

FIELDS = list(ArchivedPosition.__dataclass_fields__)


def list_captures() -> list[tuple[str, str]]:
    caps = []
    for url in PAGE_URLS:
        r = requests.get(CDX, params={"url": url, "fl": "timestamp,original", "filter": "statuscode:200",
                                      "collapse": "digest"}, headers=HEADERS, timeout=60)
        r.raise_for_status()
        for line in r.text.splitlines():
            parts = line.split(" ")
            if len(parts) == 2:
                caps.append((parts[0], parts[1]))
    return sorted(set(caps))


def load_reference() -> dict[str, dict[str, float]]:
    ref: dict[str, dict[str, float]] = {}
    if HISTORY.exists():
        with HISTORY.open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if row["quota_total"]:
                    ref.setdefault(row["quota_id"], {})[row["quota_year"]] = float(row["quota_total"])
    # The current page is in tonnes, so its totals are a reference too
    snaps = DATA / "snapshots.csv"
    if snaps.exists():
        with snaps.open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if row["quota_total"] and row["as_at"]:
                    ref.setdefault(row["quota_id"], {}).setdefault(row["as_at"][:4], float(row["quota_total"]))
    return ref


def _fmt(v):
    if v is None:
        return ""
    if isinstance(v, float):
        v = round(v, 3)
        return str(int(v)) if v.is_integer() else str(v)
    return str(v)


def run() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    done = set()
    if DONE.exists():
        with DONE.open(encoding="utf-8") as f:
            done = {row["capture"] for row in csv.DictReader(f)}
    try:
        captures = [c for c in list_captures() if c[0] not in done]
    except Exception as e:  # noqa: BLE001
        print(f"archive: could not list captures ({e}); skipping this run")
        return
    print(f"archive: {len(captures)} captures not yet read; reading up to {MAX_PER_RUN}")
    reference = load_reference()

    existing = set()
    if OUT.exists():
        with OUT.open(encoding="utf-8") as f:
            existing = {(r["quota_id"], r["as_at"]) for r in csv.DictReader(f)}

    new_rows, done_rows = [], []
    for ts, original in captures[:MAX_PER_RUN]:
        status, n = "ok", 0
        try:
            r = requests.get(f"https://web.archive.org/web/{ts}id_/{original}", headers=HEADERS, timeout=(10, 60))
            r.raise_for_status()
            cap_date = date(int(ts[:4]), int(ts[4:6]), int(ts[6:8]))
            rows, layout = parse_capture(r.text, cap_date)
            for row in rows:
                if not row["as_at"] or row["shipped"] is None or not row["total"]:
                    continue
                row["year"] = quota_year_for(row["quota_id"], row["name"], row["as_at"])
            rows = [x for x in rows if "year" in x]
            settle_units(rows, reference)
            if layout == "current":   # current-layout tables are in tonnes unless the check above said kg
                for row in rows:
                    if row["scale"] is None:
                        row["scale"] = 1.0
            for row in rows:
                if row["scale"] is None or (row["quota_id"], row["as_at"]) in existing:
                    continue
                total, shipped = row["total"] / row["scale"], row["shipped"] / row["scale"]
                existing.add((row["quota_id"], row["as_at"]))
                unit = "head" if "cattle" in row["quota_id"] else "t"
                new_rows.append(ArchivedPosition(
                    quota_id=row["quota_id"], quota_year=row["year"], as_at=row["as_at"], capture=ts,
                    unit=unit, quota_total=total, shipped=shipped,
                    pct_shipped=round(100 * shipped / total, 2) if total else None, layout=layout))
                n += 1
            status = f"ok ({layout} layout, {n} new rows)"
        except Exception as e:  # noqa: BLE001
            status = f"failed: {type(e).__name__}: {str(e)[:120]}"
        print(f"archive: {ts} {status}")
        done_rows.append({"capture": ts, "url": original, "status": status})
        time.sleep(PAUSE_SECONDS)

    if new_rows:
        write_header = not OUT.exists()
        with OUT.open("a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            if write_header:
                w.writeheader()
            for p in new_rows:
                w.writerow({k: _fmt(v) for k, v in p.as_dict().items()})
    if done_rows:
        write_header = not DONE.exists()
        with DONE.open("a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["capture", "url", "status"])
            if write_header:
                w.writeheader()
            w.writerows(done_rows)
    print(f"archive: saved {len(new_rows)} new in-year positions from {len(done_rows)} captures")


if __name__ == "__main__":
    run()
