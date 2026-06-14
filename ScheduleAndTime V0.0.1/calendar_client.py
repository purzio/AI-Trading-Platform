# ─────────────────────────────────────────────
#  ScheduleAndTime V0.0.1 / calendar_client.py
#  Fetches the free Forex Factory weekly economic calendar and caches it
#  to disk so the pipeline can evaluate news rules every cycle without
#  hammering the feed.
#
#  Feed:   https://nfs.faireconomy.media/ff_calendar_thisweek.json
#          (no API key; one JSON document covering the current week)
#  Cache:  Data/TimeAndSchedule/calendar_cache.json
#          {"fetched_at": "...iso...", "events": [raw feed items]}
#
#  Discipline: network failure NEVER raises to the caller - the stale
#  cache (if any) is served instead, and the age is reported so the
#  consumer can see staleness in market_context.json.
# ─────────────────────────────────────────────

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Tuple

# Use the Windows system certificate store for TLS verification. Required
# when antivirus/HTTPS-inspection software re-signs traffic with a root
# certificate that only exists in the OS store (certifi can't validate it).
# Must be injected BEFORE requests creates any SSL context.
try:
    import truststore
    truststore.inject_into_ssl()
    _TRUSTSTORE_ACTIVE = True
except ImportError:
    _TRUSTSTORE_ACTIVE = False

import requests

FEED_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
FETCH_TIMEOUT_SECONDS = 15


def _read_cache(cache_path: Path) -> Optional[dict]:
    try:
        with open(cache_path, "r", encoding="utf-8") as f:
            doc = json.load(f)
        if isinstance(doc, dict) and "events" in doc and "fetched_at" in doc:
            return doc
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        pass
    return None


def _write_cache(cache_path: Path, events: list) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    doc = {
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "events": events,
    }
    tmp = cache_path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f)
    tmp.replace(cache_path)


def _cache_age_minutes(doc: dict) -> Optional[float]:
    try:
        fetched = datetime.fromisoformat(doc["fetched_at"])
        if fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - fetched).total_seconds() / 60.0
    except (KeyError, ValueError):
        return None


def _fetch_feed(logger=None) -> Optional[list]:
    try:
        resp = requests.get(FEED_URL, timeout=FETCH_TIMEOUT_SECONDS)
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, list):
            return data
        if logger:
            logger.warning(f"Calendar feed returned non-list payload: {type(data)}")
    except Exception as e:
        if logger:
            logger.warning(f"Calendar feed fetch failed: {e}")
            if not _TRUSTSTORE_ACTIVE and "CERTIFICATE_VERIFY_FAILED" in str(e):
                logger.warning(
                    "TLS verification failed and 'truststore' is not installed. "
                    "Run setup.bat (or: python -m pip install truststore) to use "
                    "the Windows certificate store."
                )
    return None


def parse_events(raw_events: list) -> List[dict]:
    """
    Normalize raw feed items to:
        {"title", "currency", "impact", "time_utc": aware datetime}
    Items with unparseable dates are dropped.
    """
    out = []
    for item in raw_events or []:
        try:
            when = datetime.fromisoformat(str(item.get("date", "")))
            if when.tzinfo is None:
                continue
            out.append({
                "title":    str(item.get("title", "")).strip(),
                "currency": str(item.get("country", "")).strip().upper(),
                "impact":   str(item.get("impact", "")).strip(),
                "time_utc": when.astimezone(timezone.utc),
            })
        except (ValueError, TypeError):
            continue
    out.sort(key=lambda e: e["time_utc"])
    return out


def get_events(cache_path: Path, refresh_minutes: int,
               logger=None) -> Tuple[List[dict], Optional[float]]:
    """
    Return (parsed_events, cache_age_minutes).

    Refreshes the on-disk cache when it is missing or older than
    `refresh_minutes`. On fetch failure the stale cache is served.
    An empty list with age None means no data has ever been fetched.
    """
    doc = _read_cache(cache_path)
    age = _cache_age_minutes(doc) if doc else None

    needs_refresh = doc is None or age is None or age >= max(1, refresh_minutes)
    if needs_refresh:
        fresh = _fetch_feed(logger)
        if fresh is not None:
            _write_cache(cache_path, fresh)
            doc = _read_cache(cache_path)
            age = _cache_age_minutes(doc) if doc else None
            if logger:
                logger.info(f"Calendar feed refreshed: {len(fresh)} events cached.")
        elif doc is not None and logger:
            logger.warning(
                f"Calendar refresh failed; serving stale cache "
                f"({age:.0f} min old)." if age is not None else
                "Calendar refresh failed; serving stale cache."
            )

    if doc is None:
        return [], None
    return parse_events(doc.get("events", [])), age
