import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scraper"))
from safeguards import counted_by, daily_shipments, estimate_year  # noqa: E402
from usda_japan import parse_tracker, tracker_links  # noqa: E402


def test_daily_spread_and_carry_in():
    daily = daily_shipments({"2025-12": 31000, "2026-01": 31000})
    # 1 Jan 2026, counting 31 days back and no lag: all of December plus 1 Jan
    assert round(counted_by(daily, 2026, date(2026, 1, 1), 31, 0)) == 32000
    # with a 31-day lag nothing from January counts yet on 31 Jan
    assert round(counted_by(daily, 2026, date(2026, 1, 31), 0, 31)) == 0


def test_estimate_reaches_volume():
    monthly = {f"2026-{m:02d}": 30000 for m in range(1, 13)}
    est = estimate_year(daily_shipments(monthly), 2026, 90000, 0, 0, date(2026, 12, 31))
    assert est["estimated_reached"] == "2026-03-31"
    assert est["estimated_pct"] == 400.0


def test_estimate_stops_where_data_stops():
    monthly = {"2026-01": 31000, "2026-02": 28000}
    est = estimate_year(daily_shipments(monthly), 2026, 1_000_000, 0, 10, date(2026, 2, 28))
    assert est["estimate_as_at"] == "2026-03-10"
    assert est["estimated_reached"] is None


TRACKER = """Updated: 03/31/2026
Products HS Code(s) Trigger Level (MT) Actual Imports (MT) to Date As of (Date) Room Remaining Under Trigger (MT) Percentage Filled
266,200 175,327 3/10/2026 90,873 66%
672,600 484,051 3/10/2026 188,549 72%
Pork
265,170 170,039 1/31/2026 95,131 64%
USJTA Safeguard Tracker Japanese Fiscal Year 2025 (April 1, 2025 - March 31, 2026)
Beef* 020110000"""


def test_usda_tracker_beef_rows():
    rows = parse_tracker(TRACKER, 2025)
    assert [r["trigger"] for r in rows] == ["us_only", "us_plus_cptpp"]
    agg = rows[1]
    assert agg["trigger_level_t"] == 672600 and agg["imports_to_date_t"] == 484051
    assert agg["as_of"] == "2026-03-10" and agg["pct_filled"] == 72 and agg["tracker_updated"] == "2026-03-31"


def test_tracker_links():
    html = ('<a href="https://www.usdajapan.org/download/11808/">Safeguard Tracker for JFY 2025 (Updated March 31, 2026)</a>'
            '<a href="https://www.usdajapan.org/download/11385/">Safeguard Tracker for JFY 2024</a>'
            '<a href="https://www.usdajapan.org/download/11802/">CSQ Tracker for JFY 2025</a>')
    assert tracker_links(html) == {2025: "https://www.usdajapan.org/download/11808/",
                                   2024: "https://www.usdajapan.org/download/11385/"}
