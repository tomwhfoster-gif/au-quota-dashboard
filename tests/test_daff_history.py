"""Tests for the historical-page parser, using small copies of the real table
layouts (including the quirks found on DAFF's pages in Dec 2026)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scraper"))
from daff_history import parse_history_page  # noqa: E402


def table(caption, header, rows, heading=None):
    cap = f"<caption>{caption}</caption>" if caption else ""
    head = f"<h3>{heading}</h3>" if heading else ""
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    ths = "".join(f"<th>{h}</th>" for h in header)
    return f"{head}<table>{cap}<thead><tr>{ths}</tr></thead><tbody>{body}</tbody></table>"


def by_key(rows):
    return {(r.quota_id, r.quota_year): r for r in rows}


def test_red_meat_kg_to_tonnes_and_hqb_year():
    html = table("Final position for the 2023 quota year for EU, UK and US Red Meat quotas",
                 ["Quota type", "Total quota (kg)", "Shipped (kg)", "% quota shipped", "Balance remaining (kg)", "Non-quota shipments (kg)"],
                 [["EU HQB (2022-23)", "3,389,000", "2,562,315", "76%", "826,685", "74,401"],
                  ["USA Beef", "448,214,000", "220,549,650", "49%", "227,664,350", "472,255"],
                  ["UK Sheepmeat", "13,335,000", "11,635,387", "87%", "1,699,613", "N/A"]])
    r = by_key(parse_history_page("red-meat", html))
    hqb = r[("eu-uk-us-red-meat/eu-hqb", "2022-23")]
    assert hqb.quota_total == 3389 and hqb.shipped == 2562.315 and hqb.non_quota == 74.401
    assert r[("eu-uk-us-red-meat/us-beef-combined", "2023")].quota_total == 448214
    assert r[("eu-uk-us-red-meat/uk-sheepmeat", "2023")].non_quota is None
    assert all(not x.flags for x in r.values())


def test_fta_dairy_heading_letters_and_bad_cells():
    html = table(None, ["Quota type", "Total quota", "Total shipped", "% shipped", "Unused quota"],
                 [["Butter (B)", "2,479,000", "468,441", "19", "2,010,559"],
                  ["Other Dairy Products (L)", "4,039,000", "Add", "Add", "3,475,948"],
                  ["Other Cheese (O)", "6,930,000", "22,658​​", "0", "6,907,342"],
                  ["Goya Cheese (Z)", "5,457,000", "0", "0", "5,457,000"]],
                 heading="Final position for the 2022 quota year for FTA Dairy quotas")
    r = by_key(parse_history_page("fta-dairy", html))
    assert r[("eu-uk-us-dairy/butter-b/allocated", "2022")].quota_total == 2479
    assert "shipped shown as 'Add'" in r[("eu-uk-us-dairy/other-dairy-products-l/fcfs", "2022")].flags
    assert r[("eu-uk-us-dairy/other-cheese-o/fcfs", "2022")].shipped == 22.658  # zero-width spaces stripped
    assert ("eu-uk-us-dairy/goya-cheese-z", "2022") in r


def test_wto_dairy_skips_no_usage_note_table():
    note = ("<table><caption>These tables show final WTO Dairy quotas positions for 2007 - 2023</caption>"
            "<tr><td>Final position for the 2023 quota year for WTO Dairy quotas There was no usage</td></tr></table>")
    html = note + table("Final position for the 2021 quota year for WTO Dairy quotas",
                        ["Quota type", "Total quota", "Shipped", "% Quota shipped", "Balance remaining"],
                        [["EU Cheddar Bulk (E)", "3,711,000", "0", "0%", "3,711,000"],
                         ["Swiss Cheese (S)", "290,300", "0", "0%", "290,300"]])
    rows = parse_history_page("wto-dairy", html)
    assert {r.quota_id for r in rows} == {"eu-uk-us-dairy/eu-cheddar-bulk-e", "eu-uk-us-dairy/us-swiss-cheese-s"}
    assert all(r.quota_year == "2021" for r in rows)


def test_ai_ecta_merged_table_duplicates_and_negative():
    hdr = ["Quota type", "Total quota(TN)", "Shipped (to nearest TN)", "% quota shipped"]
    merged = ("<table><caption>Final position for the 2025 quota year (as at 31 December 2025)</caption>"
              + "<tr>" + "".join(f"<th>{h}</th>" for h in hdr) + "</tr>"
              + "<tr><td>Almonds</td><td>34,000</td><td>23,898</td><td>70</td></tr>"
              + "<tr><td colspan='4'>Final position for the 2024 quota year (as at 31 December 2024)</td></tr>"
              + "<tr><td>Almonds</td><td>34,000</td><td>24,454</td><td>72</td></tr></table>")
    html = (merged
            + table("Final position for the 2024 quota year (as at 31 December 2024)", hdr,
                    [["Almonds", "34,000", "24,454", "72"]])
            + table("Final position for the 2023 quota year (as at 31 December 2023)", hdr,
                    [["Oranges and mandarins", "13,700", "-5,684", "41"], ["Lentils *", "150,000", "0", "0"]]))
    rows = parse_history_page("ai-ecta", html)
    r = by_key(rows)
    assert len([x for x in rows if x.quota_id == "ai-ecta/almonds/fcfs"]) == 2  # 2025 and 2024, duplicate dropped
    assert r[("ai-ecta/almonds/fcfs", "2024")].shipped == 24454
    assert r[("ai-ecta/almonds/fcfs", "2025")].year_end == "31 December 2025"
    assert "negative shipped figure" in r[("ai-ecta/oranges-and-mandarins/fcfs", "2023")].flags
    assert r[("ai-ecta/lentils/fcfs", "2023")].quota_name == "Lentils"


def test_ia_cepa_bad_decimal_and_pct_mismatch():
    hdr = ["Quota type", "Total quota for Year 3 (tonne/head)", "Issued amount (to the nearest tonne)", "% used", "Number of certificates issued"]
    html = table("Final position for the 2022 quota year (as at 31 December 2022)", hdr,
                 [["Lemons and limes", "5.253", "650", "12", "31"], ["Live male cattle", "621,920", "253,476", "41", "267"]])
    r = by_key(parse_history_page("ia-cepa", html))
    assert "DAFF shows 12%" in r[("ia-cepa/lemons-and-limes", "2022")].flags
    cattle = r[("ia-cepa/live-male-cattle", "2022")]
    assert cattle.unit == "head" and not cattle.flags


def test_jaepa_pct_remaining_and_product_header():
    hdr = ["Product", "Total quota for Year 2 (tonnes)", "Issued amount (to the nearest tonne)", "% remaining", "Number of certificates issued"]
    html = table("Final position for the 2015 quota year (as at 31 March 2016) for each of the JAEPA quotas", hdr,
                 [["Bovine offal", "17,400", "17,399", "0.0", "4,203"], ["Honey", "88", "86.4", "1.8", "13"]])
    r = by_key(parse_history_page("jaepa", html))
    assert r[("jaepa/bovine-offal", "2015")].shipped == 17399
    assert r[("jaepa/bovine-offal", "2015")].year_end == "31 March 2016"
    assert not r[("jaepa/honey", "2015")].flags


def test_uk_fta_sugar_and_repeat_flag():
    hdr = lambda y: ["Quota type", f"Total quota Year {y} (kg)", "Shipped (kg)", "% shipped"]  # noqa: E731
    html = (table("Final position for the 2025 quota year (as at 31 December 2025)", hdr(3),
                  [["Wheat and meslin", "80,000,000", "6,623,240", "8"], ["Sugar (Oct-Sep)", "120,000,000", "0", "0"]])
            + table("Final position for the 2024 quota year (as at 31 December 2024)", hdr(2),
                    [["Wheat and meslin", "80,000,000", "6,623,240", "8"], ["Sheepmeat", "30,556,000", "10,879,737", "36"]]))
    r = by_key(parse_history_page("uk-fta", html))
    assert r[("a-uk-fta/sugar", "2025")].quota_total == 120000
    assert r[("a-uk-fta/sheep-meat", "2024")].shipped == 10879.737
    assert "shipped identical to 2024" in r[("a-uk-fta/wheat-and-meslin", "2025")].flags
