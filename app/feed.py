"""A magyarkozlony.hu RSS feed letöltése és feldolgozása."""
from email.utils import parsedate_to_datetime

import feedparser
import httpx

from . import config


def _get(entry, *keys):
    for k in keys:
        v = entry.get(k)
        if v:
            return v
    return None


def parse(xml: bytes | str) -> list[dict]:
    feed = feedparser.parse(xml)
    items = []
    for e in feed.entries:
        pdf_url = None
        for enc in e.get("enclosures", []) or []:
            if "pdf" in (enc.get("type") or "") or enc.get("href", "").endswith("letoltes"):
                pdf_url = enc.get("href") or enc.get("url")
                break
        pub_date = None
        if e.get("published"):
            try:
                pub_date = parsedate_to_datetime(e.published).isoformat()
            except (TypeError, ValueError):
                pub_date = e.published
        # feedparser a mag:type mezőt "mag_type" kulcsként adja vissza
        type_ = _get(e, "mag_type") or _guess_type(e.get("title", ""))
        year = _get(e, "mag_year")
        serial = _get(e, "mag_serial")
        items.append({
            "guid": e.get("id") or e.get("link"),
            "title": e.get("title", "").strip(),
            "type": type_,
            "year": int(year) if year and str(year).isdigit() else None,
            "serial": int(serial) if serial and str(serial).isdigit() else None,
            "pub_date": pub_date,
            "view_url": e.get("link"),
            "pdf_url": pdf_url,
        })
    return items


def _guess_type(title: str) -> str:
    # "Magyar Közlöny 2026. évi 187. szám" -> "Magyar Közlöny"
    for sep in (" 19", " 20"):
        if sep in title:
            return title.split(sep)[0].strip()
    return title


def fetch() -> list[dict]:
    r = httpx.get(config.FEED_URL, timeout=30, follow_redirects=True,
                  headers={"User-Agent": config.USER_AGENT})
    r.raise_for_status()
    return parse(r.content)
