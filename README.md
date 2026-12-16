# Australian agricultural quota dashboard

Tracks how full Australia's export tariff rate quotas and partner-country safeguards are.

## What's built so far

**DAFF quota usage scraper** (`scraper/run_daff.py`)

- Reads every table on DAFF's [quota usage page](https://www.agriculture.gov.au/biosecurity-trade/export/from-australia/quota/usage): AI-ECTA, A-UK FTA, EU/UK/US dairy, EU/UK/US red meat, IA-CEPA and JAEPA (63 quota lines as at December 2026).
- Checks the page before saving anything. If a table, agreement or key quota goes missing, the run fails and nothing is written.
- Adds a row to `data/daff/snapshots.csv` only when a quota's figures or "as at" date change, so the file builds a clean fill history over time.
- Writes `data/daff/latest.json` (current position, for the dashboard) and `data/daff/quotas.json` (names, agreement, unit and pool for each quota).
- Saves a copy of the page in `data/daff/raw/` whenever figures change.

**Daily run** (`.github/workflows/update-daff.yml`) runs the tests, then the scraper, every morning and commits any new figures.

## Data notes

- `quota_id` is the stable key, e.g. `a-uk-fta/beef-meat`, `ai-ecta/lentils/fcfs/quarter-2`.
- `pct_shipped` is calculated from shipped ÷ total. DAFF's own rounded percentage is kept in `extra.pct_shipped_reported`.
- JAEPA reports "issued amount" rather than shipped. It is stored as `shipped`.
- US beef: the WTO and FTA rows hold their access amounts and CBP status. The fill figure sits on `us-beef-combined`, which can go above 100% because beef exports to the US have been unlimited under AUSFTA since 2023.
- Live male cattle (IA-CEPA) is in head, everything else in tonnes.

## Still to come

1. Year-end history from DAFF's historical pages.
2. Fill curves for past years, rebuilt from monthly export statistics.
3. China, Korea and Japan beef safeguards.
4. The dashboard page.
