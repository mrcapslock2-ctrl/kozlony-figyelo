"""PDF letöltése és szövegének kinyerése."""
import io
import re

import httpx
from pypdf import PdfReader

from . import config


def download(url: str) -> bytes:
    r = httpx.get(url, timeout=120, follow_redirects=True,
                  headers={"User-Agent": config.USER_AGENT})
    r.raise_for_status()
    return r.content


def extract(pdf_bytes: bytes) -> tuple[str, int]:
    reader = PdfReader(io.BytesIO(pdf_bytes))
    parts = []
    for i, page in enumerate(reader.pages, start=1):
        try:
            t = page.extract_text() or ""
        except Exception:  # sérült oldal esetén se álljon meg
            t = ""
        t = re.sub(r"[ \t]+", " ", t)
        t = re.sub(r"\n{3,}", "\n\n", t).strip()
        if t:
            parts.append(f"[{i}. oldal]\n{t}")
    return "\n\n".join(parts), len(reader.pages)
