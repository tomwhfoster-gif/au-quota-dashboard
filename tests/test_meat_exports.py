import io
import sys
from datetime import date
from pathlib import Path

import pytest
from openpyxl import Workbook

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scraper"))
from meat_exports import ReportLayoutChanged, monthly_report_links, parse_report  # noqa: E402

HEAD_NEW = ["Destinations", None, None, "Chilled Beef & Veal CS", "Chilled Beef & Veal B-In", "Chilled Beef & Veal B-Out",
            None, "Chilled Beef & Veal Total", "Frozen Beef (exc bull ) CS", "Frozen Total", "Beef & Veal Total",
            "Total  Mutton", "Total Lamb", "Total Goat", "Pork Total", "Total Meats"]
HEAD_OLD = ["Destinations", "Chilled Beef & Veal CS", "Chilled Beef & Veal Total", "Frozen Total", "Beef & Veal Total",
            "Total  Mutton", "Total Lamb", "Total Goat", "Pork Total", "Total Meats"]


def book(rows):
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_new_layout_nov_2026():
    data = book([
        [None, "Report information"], [None, "Report type", "57 Destination Report"],
        [None, "Period", "Month Nov 26 (01 Nov 26 to 30 Nov 26)"], [],
        ["Monthly - 57 Destination Report - November 2026 - Tonnes Shipped Weight"],
        HEAD_NEW,
        ["United Kingdom", None, None, 0, 4.1078, 786.0617, None, 790.1695, 0, 23.9904, 814.1599, 599.5524, 1548.7906, 120.0157, 0, 3083.174],
        ["Total Aus", None, None, 2.4333, 631.1637, 29973.6923, None, 30607.2893, 0, 93846.8403, 124454.1296, 16375.9996, 25480.4388, 5469.2952, 2561.7912, 194384.4284],
    ])
    month, rows = parse_report(data)
    assert month == date(2026, 11, 1)
    got = {(r["destination"], r["product"]): r["tonnes"] for r in rows}
    assert got[("United Kingdom", "beef_veal")] == 814.1599
    assert got[("United Kingdom", "mutton")] == 599.5524
    assert got[("Total Aus", "beef_chilled")] == 30607.2893
    assert got[("Total Aus", "all_meat")] == 194384.4284


def test_old_layout_march_2017_padded_names():
    data = book([
        ["Monthly - 57 Destination Report - March 2017 - Tonnes Shipped Weight"],
        HEAD_OLD,
        ["Japan", 0, 10678.4855, 17566.9584, 28245.4439, 1, 2, 3, 0, 30000],
        ["USA East   ", 0, 4503.7498, 9035.7643, 13539.5141, 0, 0, 0, 0, 14000],
        ["Total Aus", 16.0974, 25020.2315, 60000, 85020.23, 9000, 20000, 1500, 300, 120000],
    ])
    month, rows = parse_report(data)
    assert month == date(2017, 3, 1)
    got = {(r["destination"], r["product"]): r["tonnes"] for r in rows}
    assert got[("USA East", "beef_veal")] == 13539.5141
    assert got[("Japan", "beef_frozen")] == 17566.9584


def test_missing_columns_raise():
    data = book([["Monthly - 57 Destination Report - May 2020 - Tonnes Shipped Weight"],
                 ["Destinations", "Something else"], ["Total Aus", 1]])
    with pytest.raises(ReportLayoutChanged):
        parse_report(data)


def test_link_discovery_keeps_monthly_only():
    html = """<main>
      <a href="/sites/default/files/documents/2611_m57dest.xlsx">2611 m57dest</a>
      <a href="/sites/default/files/documents/2611_f57dest.xlsx">2611 f57dest</a>
      <a href="/sites/default/files/documents/2611_c57dest.xlsx">2611 c57dest</a>
      <a href="/sites/default/files/documents/2608_m57d.xlsx">2608 m57dest</a>
      <a href="/sites/default/files/documents/3110_m57dest.xlsx">2110 m57dest</a>
      <a href="/sites/default/files/documents/2108_m57dest_0.xlsx">2108 m57dest</a>
      <a href="/sites/default/files/documents/qid96840_2111_m57dest.xlsx">2111 m57dest</a>
      <a href="/sites/default/files/documents/1512_m57dest.doc">1512 m57dest</a>
      <a href="/sites/default/files/documents/2611_mesp.xlsx">2611 mesp</a>
    </main>"""
    names = [u.rsplit("/", 1)[-1] for u in monthly_report_links(html)]
    assert names == ["2611_m57dest.xlsx", "2608_m57d.xlsx", "3110_m57dest.xlsx",
                     "2108_m57dest_0.xlsx", "qid96840_2111_m57dest.xlsx"]
