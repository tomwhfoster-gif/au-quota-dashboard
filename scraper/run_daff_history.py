"""Fetch DAFF's historical quota pages and write the year-end history.

Usage:
    python scraper/run_daff_history.py

Writes data/daff/history_final.csv (one row per quota per year, tonnes or head)
and data/daff/history_flags.txt (figures on DAFF's pages that don't add up).
The file is rebuilt in full each run, because DAFF only adds a year at a time.
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from daff_history import BASE, PAGES, FinalPosition, parse_history_page  # noqa: E402
from fetch import get_page  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "daff" / "history_final.csv"
FLAGS = ROOT / "data" / "daff" / "history_flags.txt"

FIELDS = list(FinalPosition.__dataclass_fields__)

# Fewest rows each page must give before we trust it (well under the Dec 2026 counts)
MIN_ROWS = {"red-meat": 50, "fta-dairy": 180, "wto-dairy": 60, "ia-cepa": 35,
            "jaepa": 70, "ai-ecta": 12, "uk-fta": 25}


def _fmt(v):
    if v is None:
        return ""
    if isinstance(v, float):
        v = round(v, 3)
        return str(int(v)) if v.is_integer() else str(v)
    return str(v)


def main() -> int:
    all_rows: list[FinalPosition] = []
    problems = []
    for key, slug in PAGES.items():
        try:
            html, route = get_page(BASE + slug, must_contain="Final position")
        except Exception as e:  # noqa: BLE001
            problems.append(f"{key}: could not fetch ({e})")
            continue
        rows = parse_history_page(key, html)
        print(f"{key}: {len(rows)} rows via {route}")
        if len(rows) < MIN_ROWS[key]:
            problems.append(f"{key}: only {len(rows)} rows (expected at least {MIN_ROWS[key]})")
            continue
        all_rows.extend(rows)

    if problems:
        for p in problems:
            print(f"ERROR: {p}")
        print("Nothing saved.")
        return 4

    all_rows.sort(key=lambda r: (r.quota_id, r.quota_year))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for r in all_rows:
            w.writerow({k: _fmt(v) for k, v in r.as_dict().items()})
    flagged = [r for r in all_rows if r.flags]
    FLAGS.write_text(
        "Figures on DAFF's historical pages that don't add up. They are kept as published.\n\n"
        + "\n".join(f"{r.quota_id} {r.quota_year}: {r.flags}" for r in flagged) + "\n",
        encoding="utf-8")
    print(f"OK: {len(all_rows)} year-end rows saved, {len(flagged)} flagged")

    # Monthly red meat export statistics. Never fails the run.
    try:
        import run_meat_exports
        run_meat_exports.run()
    except Exception as e:  # noqa: BLE001
        print(f"meat export step skipped: {type(e).__name__}: {e}")

    # Beef safeguard estimates (China, Korea) and Japan tracker. Never fails the run.
    try:
        import run_safeguards
        run_safeguards.run()
    except Exception as e:  # noqa: BLE001
        print(f"safeguard step skipped: {type(e).__name__}: {e}")

    # In-year positions from archived copies of the usage page. Never fails the run.
    try:
        import run_daff_archive
        run_daff_archive.run()
    except Exception as e:  # noqa: BLE001
        print(f"archive step skipped: {type(e).__name__}: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
