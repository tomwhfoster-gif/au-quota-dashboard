"""Get a government web page, trying several routes.

The DAFF site does not answer GitHub's servers reliably (first run timed out),
so this tries, in order:
  1. a request that mimics Chrome's network fingerprint (curl_cffi), which
     is what worked on the first live run
  2. a normal request with full browser headers
  3. the Internet Archive: ask it to save a fresh copy, then read that copy

It returns the page and the name of the route that worked, so the run log
shows which one is doing the job.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import requests

BROWSER_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-AU,en;q=0.9",
    "Cache-Control": "no-cache",
}


def _looks_ok(html: str, must_contain: str) -> bool:
    return bool(html) and must_contain in html


def _direct(url, must_contain, log):
    r = requests.get(url, headers=BROWSER_HEADERS, timeout=(10, 30))
    log(f"  direct: HTTP {r.status_code}, {len(r.text)} chars")
    r.raise_for_status()
    return r.text


def _impersonate(url, must_contain, log):
    from curl_cffi import requests as creq
    r = creq.get(url, impersonate="chrome", timeout=30)
    log(f"  chrome-fingerprint: HTTP {r.status_code}, {len(r.text)} chars")
    r.raise_for_status()
    return r.text


def _archive(url, must_contain, log, max_age_hours=36):
    """Ask the Internet Archive to capture the page now, then read the capture."""
    try:
        s = requests.get(f"https://web.archive.org/save/{url}", headers=BROWSER_HEADERS, timeout=(10, 120))
        log(f"  archive save request: HTTP {s.status_code}")
    except requests.RequestException as e:
        log(f"  archive save request failed ({e}); will look for a recent copy anyway")
    for _ in range(4):
        a = requests.get("https://archive.org/wayback/available", params={"url": url}, timeout=30).json()
        snap = (a.get("archived_snapshots") or {}).get("closest") or {}
        ts = snap.get("timestamp")
        if ts:
            taken = datetime.strptime(ts, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
            age = datetime.now(timezone.utc) - taken
            log(f"  archive copy from {taken:%Y-%m-%d %H:%M} UTC")
            if age <= timedelta(hours=max_age_hours):
                # "id_" gives the page exactly as captured, without the archive's toolbar
                r = requests.get(f"https://web.archive.org/web/{ts}id_/{url}", timeout=(10, 60))
                r.raise_for_status()
                return r.text
        time.sleep(20)
    raise RuntimeError("no archive copy recent enough")


ROUTES = [("chrome-fingerprint", _impersonate), ("direct", _direct), ("internet-archive", _archive)]


def get_page(url: str, must_contain: str, log=print) -> tuple[str, str]:
    errors = []
    for name, fn in ROUTES:
        log(f"Trying {name}...")
        try:
            html = fn(url, must_contain, log)
            if _looks_ok(html, must_contain):
                return html, name
            errors.append(f"{name}: page came back without the expected content")
            log(f"  {name}: page came back without the expected content")
        except Exception as e:  # noqa: BLE001
            errors.append(f"{name}: {type(e).__name__}: {e}")
            log(f"  {name} failed: {type(e).__name__}: {e}")
    raise RuntimeError("All routes failed:\n  " + "\n  ".join(errors))


def get_bytes(url: str, log=print) -> bytes:
    """Download a file (e.g. an Excel report), Chrome route first, then a plain request."""
    errors = []
    try:
        from curl_cffi import requests as creq
        r = creq.get(url, impersonate="chrome", timeout=60)
        r.raise_for_status()
        return r.content
    except Exception as e:  # noqa: BLE001
        errors.append(f"chrome-fingerprint: {type(e).__name__}: {e}")
    try:
        r = requests.get(url, headers=BROWSER_HEADERS, timeout=(10, 60))
        r.raise_for_status()
        return r.content
    except Exception as e:  # noqa: BLE001
        errors.append(f"direct: {type(e).__name__}: {e}")
    raise RuntimeError(f"Could not download {url}: " + " | ".join(errors))
