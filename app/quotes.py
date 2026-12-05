"""Szó szerinti idézetek kikeresése és ellenőrzése.

Az AI kimásolja a forrásból azt a mondatot, amelyben az ígéret elhangzott; a
program ezután betű szerint (csak a szóközöket és idézőjel-típusokat
egységesítve) ellenőrzi, hogy a mondat valóban szerepel-e a forrásban.
Csak az ellenőrzött idézetet fogadjuk el szó szerintinek.
"""
import logging

from . import db, summarizer, webtext

log = logging.getLogger(__name__)
MAX_SOURCE_CHARS = 60000

SYSTEM = (
    "Pontos forráskezelő vagy. A feladatod egy megadott ígéret SZÓ SZERINTI megfogalmazásának "
    "kikeresése egy forrásszövegből. Az idézetet karakterre pontosan, változtatás, javítás, "
    "rövidítés és összevonás nélkül másold ki a forrásból (egy vagy legfeljebb két egymást követő "
    "mondat). Ha a forrásban nem szerepel ilyen kijelentés, ezt jelezd – ne fogalmazz meg sajátot."
)

TOOL = {
    "name": "idezet",
    "description": "A szó szerinti idézet rögzítése.",
    "input_schema": {
        "type": "object",
        "properties": {
            "talalt": {"type": "boolean"},
            "idezet": {"type": "string", "description": "a forrásból karakterre pontosan kimásolt mondat(ok)"},
            "beszelo": {"type": "string", "description": "a forrás szerint ki mondta/írta (ha kiderül)"},
        },
        "required": ["talalt"],
    },
}


def find(promise_text: str, source_text: str) -> dict:
    res = summarizer._call(
        TOOL,
        f"Ígéret (összefoglalva): {promise_text}\n\n<forras>\n{source_text[:MAX_SOURCE_CHARS]}\n</forras>",
        max_tokens=800, system=SYSTEM)
    q = (res.get("idezet") or "").strip()
    if not res.get("talalt") or not q:
        return {"ok": False, "hiba": "A forrásban nem található ilyen kijelentés."}
    if not webtext.contains_verbatim(source_text, q):
        return {"ok": False, "hiba": "Az AI által adott idézet nem egyezik betű szerint a forrással.", "jelolt": q}
    return {"ok": True, "idezet": q[:600], "beszelo": res.get("beszelo")}


def verify_promise(pid: int) -> dict:
    """Egy ígéret forrásának letöltése és a szó szerinti idézet eltárolása."""
    p = db.get_promise(pid)
    if not p:
        return {"ok": False, "hiba": "Nincs ilyen ígéret."}
    if not p.get("forras_url"):
        db.update_promise(pid, {"idezet_hiba": "Nincs megadva forrás."})
        return {"ok": False, "hiba": "Nincs megadva forrás."}
    try:
        page = webtext.fetch(p["forras_url"])
    except Exception as e:
        msg = f"A forrás nem tölthető le ({type(e).__name__})."
        db.update_promise(pid, {"idezet_hiba": msg})
        return {"ok": False, "hiba": msg}
    # ha már van idézet (pl. kézzel beírva), csak ellenőrizzük
    if p.get("idezet") and webtext.contains_verbatim(page["text"], p["idezet"]):
        db.update_promise(pid, {"idezet_ellenorizve": 1, "idezet_hiba": None})
        return {"ok": True, "idezet": p["idezet"]}
    res = find(p.get("idezet") or p["szoveg"], page["text"])
    if res["ok"]:
        db.update_promise(pid, {"idezet": res["idezet"], "idezet_ellenorizve": 1, "idezet_hiba": None})
    else:
        db.update_promise(pid, {"idezet_ellenorizve": 0, "idezet_hiba": res["hiba"]})
    return res


def verify_missing() -> int:
    """Minden olyan ígéretre lefut, amelynek még nincs ellenőrzött idézete."""
    n = 0
    for p in db.promises(allapot="elfogadott"):
        if not p["idezet_ellenorizve"] and p.get("forras_url") and not p.get("idezet_hiba"):
            try:
                verify_promise(p["id"])
                n += 1
            except Exception:
                log.exception("Idézet-ellenőrzési hiba: %s", p["id"])
    return n
