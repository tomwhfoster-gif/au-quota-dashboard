"""Estimate how full the China and Korea beef safeguards are, from DAFF's
monthly beef shipments.

Neither country publishes a running count we can read automatically, so the
fill is estimated from Australian shipments. Plain calendar-year shipments
badly undercount, because both countries count beef when it clears customs:
beef shipped late in the previous year, and beef held in bonded stores until
1 January, counts against the new year's volume. So each market's estimate:

  counted by day X = DAFF beef & veal shipments from (1 Jan - carry_in_days)
                     up to (X - lag_days), spread evenly through each month

carry_in_days and lag_days were chosen by testing against the dates each
safeguard was actually reached (BACKTEST below). Re-check them each year once
the real trigger date is known.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta

# Volumes in tonnes shipped weight. "volume" is the level that actually
# applied, after any carry-over deduction from the previous year.
MARKETS = {
    "china": {
        "name": "China (ChAFTA / China safeguard)",
        "destination": "China",
        "carry_in_days": 110,
        "lag_days": 30,
        "years": {
            2025: {"volume": 191000, "note": "208,300 t published, less carry-over from 2024 (industry reporting)",
                   "reached": "2025-07-25"},
            2026: {"volume": 205000, "note": "China country-specific safeguard quota; 55% tariff above it",
                   "reached": "2026-06-18"},
            2027: {"volume": 209000, "note": "China country-specific safeguard quota"},
            2028: {"volume": 213000, "note": "China country-specific safeguard quota"},
        },
    },
    "korea": {
        "name": "Korea (KAFTA safeguard)",
        "destination": "South Korea",
        "carry_in_days": 60,
        "lag_days": 5,
        "years": {
            2024: {"volume": 188437, "note": "KAFTA safeguard volume", "reached": "2024-10-24"},
            2025: {"volume": 170659, "note": "192,206 t less 21,547 t carried over from 2024",
                   "reached": "2025-09-12"},
            2026: {"volume": 196050, "note": "KAFTA safeguard volume; 24% tariff above it", "reached": "2026-07-21"},
            2027: {"volume": 199971, "note": "PROVISIONAL: 2026 volume plus 2%, before deducting 2026 carry-over",
                   "provisional": True},
        },
    },
}


def daily_shipments(monthly: dict[str, float]) -> dict[date, float]:
    """Spread monthly tonnes evenly across the days of each month."""
    out = {}
    for month, tonnes in monthly.items():
        y, m = map(int, month.split("-"))
        n = calendar.monthrange(y, m)[1]
        for d in range(1, n + 1):
            out[date(y, m, d)] = tonnes / n
    return out


def counted_by(daily: dict[date, float], year: int, day: date, carry_in_days: int, lag_days: int) -> float:
    start = date(year, 1, 1) - timedelta(days=carry_in_days)
    end = day - timedelta(days=lag_days)
    total, d = 0.0, start
    while d <= end:
        total += daily.get(d, 0.0)
        d += timedelta(days=1)
    return total


def estimate_year(daily: dict[date, float], year: int, volume: float, carry_in_days: int, lag_days: int,
                  data_until: date) -> dict:
    """Estimated fill for one safeguard year.

    data_until is the last day covered by DAFF data. Estimates are only made
    up to (data_until + lag_days), because beyond that the shipments that
    would be counted aren't known yet.
    """
    last_day = min(date(year, 12, 31), data_until + timedelta(days=lag_days))
    reached = None
    d = date(year, 1, 1)
    curve = []
    while d <= last_day:
        c = counted_by(daily, year, d, carry_in_days, lag_days)
        if d.day == 1 or d == last_day:
            curve.append((d.isoformat(), round(c)))
        if reached is None and c >= volume - 0.5:  # allow for rounding
            reached = d
        d += timedelta(days=1)
    counted = counted_by(daily, year, last_day, carry_in_days, lag_days) if last_day >= date(year, 1, 1) else 0.0
    return {
        "estimate_as_at": last_day.isoformat() if last_day >= date(year, 1, 1) else None,
        "estimated_counted_t": round(counted),
        "estimated_pct": round(100 * counted / volume, 1) if volume else None,
        "estimated_reached": reached.isoformat() if reached else None,
        "curve": curve,
    }


def backtest(daily: dict[date, float], market: dict) -> list[dict]:
    rows = []
    for year, cfg in market["years"].items():
        if "reached" not in cfg:
            continue
        actual = date.fromisoformat(cfg["reached"])
        est = estimate_year(daily, year, cfg["volume"], market["carry_in_days"], market["lag_days"],
                            data_until=date(year, 12, 31))
        e = est["estimated_reached"]
        rows.append({"year": year, "actual": cfg["reached"], "estimated": e,
                     "days_out": (date.fromisoformat(e) - actual).days if e else None})
    return rows
