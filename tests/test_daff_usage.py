import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scraper"))
from daff_usage import LayoutChanged, parse_as_at, parse_number, parse_usage_page  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "daff_usage_2026-12-15.html"


@pytest.fixture(scope="module")
def parsed():
    records, meta = parse_usage_page(FIXTURE.read_text(encoding="utf-8"), reference=date(2026, 12, 16))
    return {r.quota_id: r for r in records}, meta


def test_page_meta(parsed):
    _, meta = parsed
    assert meta["tables_parsed"] == 13
    assert meta["page_last_updated"] == "2026-12-15"


def test_ids_unique_and_complete(parsed):
    recs, meta = parsed
    assert len(recs) == meta["records"] == 63


def test_uk_beef(parsed):
    r = parsed[0]["a-uk-fta/beef-meat"]
    assert (r.quota_total, r.shipped, r.balance) == (60000, 20839, 39160)
    assert r.as_at == "2026-12-07" and r.quota_year_label == "Year 4"


def test_lentil_quarters(parsed):
    recs = parsed[0]
    q = [recs[f"ai-ecta/lentils/fcfs/quarter-{i}"] for i in range(1, 5)]
    assert all(r.quota_name == "Lentils" and r.quota_total == 37500 for r in q)
    assert q[3].shipped == 37500  # "37500" written without a comma on the page


def test_as_at_without_year(parsed):
    # First AI-ECTA table says "as at 7 December" with no year
    assert parsed[0]["ai-ecta/almonds/fcfs"].as_at == "2026-12-07"


def test_us_beef(parsed):
    recs = parsed[0]
    assert recs["eu-uk-us-red-meat/us-beef-wto"].status == "FULL"
    assert recs["eu-uk-us-red-meat/us-beef-fta"].quota_total == 71695
    c = recs["eu-uk-us-red-meat/us-beef-combined"]
    assert (c.quota_total, c.shipped) == (449909, 501801)


def test_jaepa_issued_and_pct_remaining(parsed):
    r = parsed[0]["jaepa/bovine-offal"]
    assert r.shipped == 1103 and r.extra["pct_remaining_reported"] == 94


def test_live_cattle_in_head(parsed):
    assert parsed[0]["ia-cepa/live-male-cattle"].unit == "head"
    assert parsed[0]["ia-cepa/feed-grains"].unit == "t"


def test_us_dairy_pools_distinct(parsed):
    recs = parsed[0]
    assert recs["eu-uk-us-dairy/butter-b/allocated"].quota_total == 2790
    assert recs["eu-uk-us-dairy/butter-b/new-entrant"].quota_total == 80


def test_helpers():
    assert parse_number("1,465.5") == 1465.5
    assert parse_number("NA") is None
    assert parse_as_at("x (as at 15 December 2026)", date(2027, 1, 2)) == "2026-12-15"
    assert parse_as_at("x (as at 30 December)", date(2027, 1, 2)) == "2026-12-30"


def test_layout_change_detected():
    bad = "<h2>X</h2><h3><button>T (as at 1 May 2026)</button></h3><table><tr><th>A</th><th>B</th></tr><tr><td>a</td><td>1</td></tr></table>"
    with pytest.raises(LayoutChanged):
        parse_usage_page(bad, reference=date(2026, 6, 1))
