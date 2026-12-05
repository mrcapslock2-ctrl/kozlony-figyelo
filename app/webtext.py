"""Weboldalak letöltése és olvasható szöveggé alakítása (cikkek, közlemények)."""
import re
from datetime import datetime

import httpx
from bs4 import BeautifulSoup

from . import config

DROP = ["script", "style", "noscript", "nav", "header", "footer", "aside", "form", "svg", "iframe", "figure"]


def fetch_html(url: str) -> str:
    r = httpx.get(url, timeout=30, follow_redirects=True,
                  headers={"User-Agent": config.USER_AGENT, "Accept-Language": "hu-HU,hu;q=0.9"})
    r.raise_for_status()
    return r.text


def _meta(soup, *names):
    for n in names:
        tag = soup.find("meta", attrs={"property": n}) or soup.find("meta", attrs={"name": n})
        if tag and tag.get("content"):
            return tag["content"].strip()
    return None


def parse(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    title = _meta(soup, "og:title") or (soup.h1.get_text(" ", strip=True) if soup.h1 else None) \
        or (soup.title.get_text(strip=True) if soup.title else "")
    published = _meta(soup, "article:published_time", "og:published_time", "date", "pubdate")
    if not published:
        t = soup.find("time", attrs={"datetime": True})
        published = t["datetime"] if t else None
    if not published:  # pl. "2026. 12. 04."
        m = re.search(r"(20\d\d)\.\s*(\d{1,2})\.\s*(\d{1,2})\.", soup.get_text(" "))
        if m:
            try:
                published = datetime(int(m[1]), int(m[2]), int(m[3])).date().isoformat()
            except ValueError:
                pass
    for t in soup(DROP):
        t.decompose()
    root = soup.find("article") or soup.find("main") or soup.body or soup
    blocks = [b.get_text(" ", strip=True) for b in root.find_all(["h2", "h3", "p", "li", "blockquote"])]
    text = "\n".join(b for b in blocks if len(b) > 1)
    if len(text) < 200:
        text = root.get_text("\n", strip=True)
    return {"title": title, "published": published, "text": text, "links": [a.get("href") for a in soup.find_all("a", href=True)]}


def fetch(url: str) -> dict:
    return parse(fetch_html(url))


# --- szó szerinti egyezés ellenőrzése ---
_TRANS = str.maketrans({"„": '"', "”": '"', "“": '"', "»": '"', "«": '"', "’": "'", "‘": "'",
                        "–": "-", "—": "-", "­": "", " ": " "})


def normalize(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").translate(_TRANS)).strip()


def contains_verbatim(haystack: str, quote: str) -> bool:
    q = normalize(quote).strip(' ".')
    return len(q) >= 12 and q in normalize(haystack)
