import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scraper"))
from daff_archive import num, parse_capture, quota_year_for, settle_units  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
REF = {  # year-end totals in tonnes, as in history_final.csv
    "eu-uk-us-red-meat/eu-hqb": {"2017-18": 7150, "2020-21": 7150},
    "eu-uk-us-red-meat/us-beef-combined": {"2017": 423214, "2021": 438214},
    "eu-uk-us-red-meat/eu-sheepmeat": {"2017": 19186},
    "eu-uk-us-red-meat/uk-sheepmeat": {"2021": 15349},
    "jaepa/bovine-offal": {"2017": 18200, "2021": 19800},
    "eu-uk-us-dairy/cheddar-h/allocated": {"2017": 1069, "2021": 1264},
    "eu-uk-us-dairy/other-cheese-o/fcfs": {"2021": 7642},
    "ia-cepa/live-male-cattle": {"2021": 598000},
    "ia-cepa/potatoes": {"2021": 10000},
}


def prepared(name, cap):
    rows, layout = parse_capture((FIX / name).read_text(encoding="utf-8"), cap)
    for r in rows:
        r["year"] = quota_year_for(r["quota_id"], r["name"], r["as_at"], r.get("header", ""))
    settle_units(rows, REF)
    return {r["quota_id"]: r for r in rows}, layout


def test_num_handles_old_page_typos():
    assert num("2, 307,000") == 2307000
    assert num("7,492,000i") == 7492000
    assert num("+0") == 0
    assert num("NA") is None


def test_2017_old_layout():
    rows, layout = prepared("archive_usage_2017-09.html", date(2017, 9, 1))
    assert layout == "old"
    hqb = rows["eu-uk-us-red-meat/eu-hqb"]
    assert hqb["year"] == "2017-18" and hqb["scale"] == 1000 and hqb["shipped"] / 1000 == 660.507
    beef = rows["eu-uk-us-red-meat/us-beef-combined"]
    assert beef["as_at"] == "2017-07-13" and beef["year"] == "2017"
    offal = rows["jaepa/bovine-offal"]
    assert offal["scale"] == 1 and offal["shipped"] == 6726 and offal["year"] == "2017"
    assert rows["eu-uk-us-dairy/cheddar-h/allocated"]["scale"] == 1000
    assert "jaepa/total-for-year-4" not in rows  # quarterly offal table skipped


def test_2021_old_layout_pools_and_units():
    rows, _ = prepared("archive_usage_2021-06.html", date(2021, 6, 1))
    assert rows["eu-uk-us-dairy/cheddar-h/allocated"]["shipped"] == 372031
    assert rows["eu-uk-us-dairy/butter-b/new-entrant"]["total"] == 80000
    assert rows["eu-uk-us-dairy/other-cheese-o/fcfs"]["scale"] == 1000
    assert rows["eu-uk-us-red-meat/uk-sheepmeat"]["shipped"] == 5394828
    cattle = rows["ia-cepa/live-male-cattle"]
    assert cattle["scale"] == 1 and cattle["shipped"] == 121385
    assert rows["jaepa/bovine-offal"]["year"] == "2021"  # 14 May 2021 is in the 2021 Japanese FY


def test_current_layout_capture_uses_daily_parser():
    rows, layout = prepared("daff_usage_2026-12-15.html", date(2026, 12, 16))
    assert layout == "current"
    assert rows["a-uk-fta/beef-meat"]["shipped"] == 20839


def test_jaepa_fiscal_year():
    assert quota_year_for("jaepa/pork", "Pork", "2018-02-10") == "2017"
    assert quota_year_for("jaepa/pork", "Pork", "2018-04-10") == "2018"


def test_jaepa_year_from_header_beats_date():
    # 29 March 2018 page already showing the Year 5 (2018) table
    assert quota_year_for("jaepa/pork", "Pork", "2018-03-29", "Total quota for Year 5 (tonnes)") == "2018"


def test_stale_tables_dropped_or_refiled():
    from daff_archive import check_against_year_end
    ref = {"q/a": {"2018": 713, "2019": 756}}
    rows = [
        {"quota_id": "q/a", "year": "2019", "as_at": "2019-10-29", "total": 713000, "scale": 1000},  # stale: dropped
        {"quota_id": "q/a", "year": "2019", "as_at": "2019-01-03", "total": 713000, "scale": 1000},  # closing 2018: refiled
        {"quota_id": "q/a", "year": "2019", "as_at": "2019-05-01", "total": 756000, "scale": 1000},  # fine
    ]
    kept = check_against_year_end(rows, ref)
    assert [(r["as_at"], r["year"]) for r in kept] == [("2019-01-03", "2018"), ("2019-05-01", "2019")]


def test_goya_has_no_pool():
    rows, _ = prepared("archive_usage_2021-06.html", date(2021, 6, 1))
    assert all("goya-cheese-z/" not in q for q in rows)
