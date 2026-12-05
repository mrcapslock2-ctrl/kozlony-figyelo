"""Kormányzati nyilatkozatok figyelése (kormany.hu + opcionális RSS források).

Az új közleményekből az AI kigyűjti a konkrét, jövőre vonatkozó vállalásokat
SZÓ SZERINT; a program ellenőrzi, hogy az idézet betű szerint szerepel a
forrásban. A találatok „javasolt” állapotba kerülnek – csak jóváhagyás után
figyeli őket az Ígéret-figyelő.
"""
import difflib
import logging
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlparse

import feedparser
import httpx

from . import config, db, summarizer, webtext

log = logging.getLogger(__name__)

SYSTEM = (
    "Tárgyilagos elemző vagy. Kormányzati közleményekből és nyilatkozatokból gyűjtöd ki a kormány "
    "KONKRÉT, JÖVŐRE VONATKOZÓ vállalásait (mit fog tenni, mikorra, kinek). Nem vállalás: múltbeli "
    "intézkedés leírása, általános értékítélet, ellenzék bírálata, háttér-információ. Minden "
    "vállaláshoz az eredeti szövegből karakterre pontosan, változtatás nélkül másold ki azt az "
    "egy-két mondatot, amelyben elhangzik. Politikailag ne minősíts."
)

TOOL = {
    "name": "vallalasok",
    "description": "A szövegben szereplő konkrét kormányzati vállalások.",
    "input_schema": {
        "type": "object",
        "properties": {"vallalasok": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "idezet": {"type": "string", "description": "a forrásból karakterre pontosan kimásolt mondat(ok)"},
                "szoveg": {"type": "string", "description": "a vállalás tömör, egy mondatos összefoglalása"},
                "ki": {"type": "string", "description": "ki tette a vállalást (név/tisztség, vagy 'Magyarország Kormánya')"},
                "kategoria": {"type": "string", "description": "egy-két szavas téma kisbetűvel"},
                "hatarido": {"type": "string", "description": "vállalt határidő ÉÉÉÉ-HH-NN formában, ha egyértelmű; különben üres"},
            },
            "required": ["idezet", "szoveg", "kategoria"]}}},
        "required": ["vallalasok"],
    },
}


def _iso(d) -> str | None:
    if not d:
        return None
    try:
        return parsedate_to_datetime(d).isoformat()
    except (TypeError, ValueError):
        return str(d)


def discover() -> list[dict]:
    """Új cikkek felderítése a beállított forrásokból."""
    found: dict[str, dict] = {}
    for src in config.STATEMENT_PAGES:
        try:
            page = webtext.fetch(src)
        except Exception as e:
            log.warning("Nem tölthető le: %s (%s)", src, e)
            continue
        host = urlparse(src).netloc
        for href in page["links"]:
            u = urljoin(src, href).split("#")[0].split("?")[0]
            pu = urlparse(u)
            if pu.netloc == host and pu.path.startswith("/hirek/") and pu.path.count("/") == 2 and len(pu.path) > 10:
                found.setdefault(u, {"url": u, "source": host})
    for feed_url in config.STATEMENT_FEEDS:
        try:
            r = httpx.get(feed_url, timeout=30, follow_redirects=True, headers={"User-Agent": config.USER_AGENT})
            for e in feedparser.parse(r.content).entries:
                if e.get("link"):
                    found.setdefault(e.link, {"url": e.link, "title": e.get("title"),
                                              "published": _iso(e.get("published")),
                                              "source": urlparse(feed_url).netloc})
        except Exception as e:
            log.warning("RSS hiba: %s (%s)", feed_url, e)
    return list(found.values())


def _is_duplicate(new: dict, existing: list[dict]) -> bool:
    nq = webtext.normalize(new["idezet"]).lower()
    ns = new.get("szoveg", "").lower()
    for p in existing:
        if p.get("idezet") and webtext.normalize(p["idezet"]).lower() == nq:
            return True
        if difflib.SequenceMatcher(None, ns, (p.get("szoveg") or "").lower()).ratio() > 0.88:
            return True
    return False


def extract(st: dict) -> int:
    page = webtext.fetch(st["url"])
    text = page["text"]
    published = st.get("published") or page.get("published")
    title = st.get("title") or page.get("title")
    db.update_statement(st["id"], title=title, published=published)
    if len(text) < 150:
        db.update_statement(st["id"], status="done", found=0)
        return 0
    res = summarizer._call(TOOL, f"Cím: {title}\nDátum: {published}\n\n<szoveg>\n{text[:40000]}\n</szoveg>",
                           max_tokens=3000, system=SYSTEM)
    existing = db.promises(allapot=None)
    added = 0
    for v in res.get("vallalasok", []):
        q = (v.get("idezet") or "").strip()
        if not webtext.contains_verbatim(text, q):
            log.info("Nem szó szerinti idézet, kihagyva: %s", q[:80])
            continue
        if _is_duplicate(v, existing):
            continue
        hatarido = (v.get("hatarido") or "").strip()
        try:
            datetime.strptime(hatarido, "%Y-%m-%d")
        except ValueError:
            hatarido = None
        rec = {"szoveg": v["szoveg"].strip(), "idezet": q[:600], "idezet_ellenorizve": 1,
               "ki": v.get("ki") or "Magyarország Kormánya", "kategoria": v.get("kategoria"),
               "tipus": "nyilatkozat", "datum": (published or "")[:10] or None, "forras_url": st["url"],
               "hatarido": hatarido, "allapot": "javasolt", "aktiv": 0, "statement_id": st["id"]}
        db.add_promise(rec)
        existing.append(rec)
        added += 1
    db.update_statement(st["id"], status="done", found=added)
    return added


def run_once() -> dict:
    if not config.STATEMENTS_ENABLED:
        return {"status": "disabled"}
    first = not db.known_statement_urls()
    new = [s for s in discover() if s["url"] not in db.known_statement_urls()]
    for i, s in enumerate(new):
        db.add_statement(s)
    if first and new:
        # első indulás: csak a legutóbbi néhány cikket dolgozzuk fel
        keep = {s["url"] for s in new[:config.STATEMENT_BACKFILL]}
        for st in db.pending_statements(limit=10000):
            if st["url"] not in keep:
                db.update_statement(st["id"], status="done")
    added = 0
    for st in db.pending_statements():
        try:
            added += extract(st)
        except Exception as e:
            log.exception("Nyilatkozat-feldolgozási hiba: %s", st["url"])
            db.update_statement(st["id"], status="error", error=str(e)[:300])
    return {"status": "ok", "new_articles": len(new), "new_suggestions": added}
