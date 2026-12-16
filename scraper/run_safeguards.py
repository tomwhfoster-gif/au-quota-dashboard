"""Build the beef safeguard figures. Called at the end of run_daff_history.py.

Writes to data/safeguards/:
  estimates.json  China and Korea: estimated fill per year, monthly curve,
                  and how the method did against known trigger dates
  japan.csv       Japan: USDA Tokyo tracker figures (all fiscal years)
Problems here never fail the daily run.
"""
from __future__ import annotations

import calendar
import csv
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from safeguards import MARKETS, backtest, counted_by, daily_shipments, estimate_year  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MEAT = ROOT / "data" / "meat" / "exports_monthly.csv"
OUT = ROOT / "data" / "safeguards"


def load_beef(destination: str) -> dict[str, float]:
    with MEAT.open(encoding="utf-8") as f:
        return {r["month"]: float(r["tonnes"]) for r in csv.DictReader(f)
                if r["destination"] == destination and r["product"] == "beef_veal"}


def build_estimates() -> None:
    result = {"method": ("Estimated from DAFF monthly beef & veal shipments (tonnes shipped weight). "
                         "Counts shipments from carry_in_days before 1 January, lagged by lag_days, to allow "
                         "for customs clearance timing. Not an official figure."), "markets": {}}
    for key, m in MARKETS.items():
        monthly = load_beef(m["destination"])
        if not monthly:
            print(f"safeguards: no DAFF shipments found for {m['destination']}")
            continue
        last = max(monthly)
        y, mo = map(int, last.split("-"))
        data_until = date(y, mo, calendar.monthrange(y, mo)[1])
        daily = daily_shipments(monthly)
        years = {}
        for year, cfg in m["years"].items():
            if year == data_until.year + 1:
                # Next year hasn't started, but late-year shipments already count towards it
                so_far = counted_by(daily, year, date(year, 1, 1), m["carry_in_days"], m["lag_days"])
                years[str(year)] = {**cfg, "carry_in_so_far_t": round(so_far),
                                    "carry_in_so_far_pct": round(100 * so_far / cfg["volume"], 1)}
                continue
            if year > data_until.year:
                continue
            est = estimate_year(daily, year, cfg["volume"], m["carry_in_days"], m["lag_days"], data_until)
            years[str(year)] = {**cfg, **est}
        bt = backtest(daily, m)
        result["markets"][key] = {"name": m["name"], "destination": m["destination"],
                                  "carry_in_days": m["carry_in_days"], "lag_days": m["lag_days"],
                                  "daff_data_until": data_until.isoformat(), "years": years, "backtest": bt}
        print(f"safeguards: {key} backtest " + ", ".join(f"{b['year']}: {b['days_out']:+d} days"
                                                         if b["days_out"] is not None else f"{b['year']}: not reached"
                                                         for b in bt))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "estimates.json").write_text(json.dumps(result, indent=1), encoding="utf-8")


def build_japan() -> None:
    from fetch import get_bytes, get_page
    from usda_japan import LIST_PAGE, parse_tracker, pdf_text, tracker_links
    html, _ = get_page(LIST_PAGE, must_contain="Safeguard Tracker", log=lambda *_: None)
    links = tracker_links(html)
    rows = []
    for fy, url in sorted(links.items()):
        try:
            rows += parse_tracker(pdf_text(get_bytes(url)), fy)
            print(f"safeguards: Japan JFY{fy} tracker read")
        except Exception as e:  # noqa: BLE001
            print(f"safeguards: Japan JFY{fy} tracker could not be read ({type(e).__name__}: {e})")
    if rows:
        OUT.mkdir(parents=True, exist_ok=True)
        with (OUT / "japan.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    print(f"safeguards: Japan latest tracker is JFY{max(links) if links else '?'}")


def run() -> None:
    for step in (build_estimates, build_japan):
        try:
            step()
        except Exception as e:  # noqa: BLE001
            print(f"safeguards: {step.__name__} skipped ({type(e).__name__}: {e})")


if __name__ == "__main__":
    run()
