"""Ígéret-figyelő: a közlönyben megjelent jogszabályok összevetése a kormány
ígéreteivel és nyilatkozataival.

1. lépés (jelöltek): a tartalomjegyzék + ígéretlista alapján az AI kiválasztja,
   mely tételek érinthetnek mely ígéreteket.
2. lépés (igazolás): a jelölt tételek EREDETI szövegrészletét is megkapja, és csak
   akkor jelez ellentmondást/teljesítést, ha a szöveg ezt alátámasztja.
"""
import json
import logging
import re

from . import db, summarizer

log = logging.getLogger(__name__)

# Kezdő lista – forrásokkal. A felületen bővíthető/javítható/kikapcsolható.
SEED = [
    {"szoveg": "Nem lesznek megszorítások.", "kategoria": "költségvetés", "ki": "Magyar Péter",
     "datum": "2026-01-05", "forras_url": "https://telex.hu/belfold/2026/01/05/magyar-peter-tanacs-zoltan-tisza-part-tervek-kampany-es-kormanyzas"},
    {"szoveg": "Adócsökkentés (a Tisza-program szerint).", "kategoria": "adózás", "ki": "Tisza-program",
     "datum": "2026-02", "forras_url": "https://www.economx.hu/magyar-gazdasag/2026/02/10/tisza-program-szaz-milliardos-igeretek-adocsokkentes-nyugdijemeles-euro-koltsegvetes-823701/"},
    {"szoveg": "Nyugdíjemelés (a Tisza-program szerint).", "kategoria": "nyugdíj", "ki": "Tisza-program",
     "datum": "2026-02", "forras_url": "https://www.economx.hu/magyar-gazdasag/2026/02/10/tisza-program-szaz-milliardos-igeretek-adocsokkentes-nyugdijemeles-euro-koltsegvetes-823701/"},
    {"szoveg": "A családi pótlék emelése / duplázása, már 2026-ban.", "kategoria": "családtámogatás", "ki": "Magyar Péter / Tisza",
     "datum": "2026-04", "forras_url": "https://telex.hu/g7/kozelet/2026/04/21/tisza-csaladi-potlek-nyugdij-iskolakezdesi-tamogatas-uj-kormany"},
    {"szoveg": "A társadalmi egyeztetések rendszerének megerősítése: a fontos jogszabálytervezeteket egyeztetésre bocsátják.", "kategoria": "jogalkotás", "ki": "Tisza-program",
     "datum": "2026", "forras_url": "https://www.origo.hu/belpol/2026/06/tisza-kormany-kampanyigeret-egyeztetes-magyar-peter"},
    {"szoveg": "A titkos kormányhatározatok, eltitkolt szerződések és megállapodások nyilvánosságra hozatala.", "kategoria": "átláthatóság", "ki": "Tisza-program",
     "datum": "2026", "forras_url": "https://telex.hu/belfold/2026/08/20/tisza-kormanyzat-elso-szaz-nap-intezkedesek-igeretek"},
    {"szoveg": "Az uniós források mielőbbi hazahozatala.", "kategoria": "EU", "ki": "Magyar Péter",
     "datum": "2026-01-05", "forras_url": "https://telex.hu/belfold/2026/01/05/magyar-peter-tanacs-zoltan-tisza-part-tervek-kampany-es-kormanyzas"},
    {"szoveg": "Minden adott lesz ahhoz, hogy a szabad sajtó virágozzon.", "kategoria": "sajtószabadság", "ki": "Magyar Péter",
     "datum": "2026-01-05", "forras_url": "https://telex.hu/belfold/2026/01/05/magyar-peter-tanacs-zoltan-tisza-part-tervek-kampany-es-kormanyzas"},
    {"szoveg": "A szociális dolgozók kétlépcsős béremelése.", "kategoria": "bérek", "tipus": "nyilatkozat", "ki": "Magyar Péter",
     "datum": "2026-09-03", "forras_url": "https://444.hu/2026/09/03/magyar-peter-magas-koltsegvetesi-hianyt-josolva-megy-neki-a-sajtotajekoztatojanak"},
    {"szoveg": "Az euró bevezetésének előkészítése az első ciklusban.", "kategoria": "gazdaság", "ki": "Tisza-program",
     "datum": "2026-02-07", "forras_url": "https://telex.hu/belfold/2026/02/07/tisza-part-teljes-program-vagyonado-euro-egeszsegugy-gyermekvedelem-propagandastop"},
]
SEED_NOTE = "Kezdő lista – a szó szerinti idézetet az app a forrásból automatikusan kikeresi és ellenőrzi."


def seed_if_empty():
    if db.promises_empty():
        for p in SEED:
            db.add_promise({**p, "megjegyzes": SEED_NOTE})
        log.info("Kezdő ígéretlista betöltve (%d tétel)", len(SEED))


SYSTEM = (
    "Tárgyilagos jogi elemző vagy. Feladatod összevetni, hogy a Magyar Közlönyben megjelent "
    "jogszabályok összhangban vannak-e a kormány korábbi ígéreteivel és nyilatkozataival. "
    "Pártatlan maradj: ne minősítsd politikailag a kormányt vagy az ellenzéket, csak a "
    "jogszabály szövegét vesd össze az ígéret szövegével. Ellentmondást csak akkor jelezz, ha "
    "a jogszabály tartalma egyértelműen az ígérettel ellentétes irányba mutat; teljesítést csak "
    "akkor, ha a jogszabály ténylegesen végrehajtja (vagy részben végrehajtja) az ígéretet. "
    "Ha bizonytalan vagy, vagy a kapcsolat csak közvetett, inkább hagyd ki, vagy jelöld "
    "alacsony bizonyossággal. Mindig magyarul válaszolj."
)

CANDIDATE_TOOL = {
    "name": "jeloltek",
    "description": "Azon (tétel, ígéret) párok, amelyek között érdemi kapcsolat lehet.",
    "input_schema": {
        "type": "object",
        "properties": {"parok": {"type": "array", "items": {
            "type": "object",
            "properties": {"tetel": {"type": "integer", "description": "a tétel sorszáma"},
                           "igeret": {"type": "integer", "description": "az ígéret azonosítója"}},
            "required": ["tetel", "igeret"]}}},
        "required": ["parok"],
    },
}

VERIFY_TOOL = {
    "name": "osszevetes",
    "description": "Az igazolt kapcsolatok rögzítése.",
    "input_schema": {
        "type": "object",
        "properties": {"talalatok": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "tetel": {"type": "integer"},
                "igeret": {"type": "integer"},
                "viszony": {"type": "string", "enum": ["ellentmond", "részben ellentmond", "teljesít", "részben teljesít", "nincs"]},
                "indoklas": {"type": "string", "description": "2-3 mondat: mit mond az ígéret, mit tartalmaz a jogszabály, miért ellentmondás/teljesítés"},
                "idezet": {"type": "string", "description": "rövid (max ~250 karakter) szó szerinti részlet a jogszabályból, amely alátámasztja"},
                "bizonyossag": {"type": "string", "enum": ["alacsony", "közepes", "magas"]},
            },
            "required": ["tetel", "igeret", "viszony", "indoklas", "bizonyossag"]}}},
        "required": ["talalatok"],
    },
}

MAX_CANDIDATES = 20
SNIPPET_CHARS = 6000


def wording(p: dict) -> str:
    """Az ígéret szó szerinti szövege, ha van ellenőrzött idézet; különben az összefoglalás."""
    if p.get("idezet") and p.get("idezet_ellenorizve"):
        return f"„{p['idezet']}”"
    return p["szoveg"]


def _id_pattern(azonosito: str) -> str | None:
    """A jogszabály azonosítójából kereshető minta (rugalmas szóközökkel)."""
    a = azonosito or ""
    m = re.search(r"\d+/\d{4}\.\s*\([^)]*\)", a) or re.search(r"\d{4}\.\s*évi\s+[IVXLCDM]+\.\s*törvény", a)
    key = m.group(0) if m else a[:30]
    key = key.strip()
    if len(key) < 6:
        return None
    return r"\s*".join(re.escape(ch) for ch in key if not ch.isspace())


def snippet(fulltext: str, item: dict) -> str:
    """A tétel szövegrészlete a közlönyből (a tartalomjegyzékbeli első előfordulást átugorva)."""
    pat = _id_pattern(item.get("azonosito", ""))
    if fulltext and pat:
        hits = [m.start() for m in re.finditer(pat, fulltext)]
        if hits:
            start = hits[1] if len(hits) > 1 else hits[0]
            return fulltext[max(0, start - 300): start + SNIPPET_CHARS]
    return ""


def check(title: str, summary: dict, fulltext: str) -> dict:
    plist = db.promises(active_only=True)
    items = summary.get("tetelek", []) if summary else []
    result = {"talalatok": [], "ellenorzott_igeretek": len(plist)}
    if not plist or not items:
        return result
    by_id = {p["id"]: p for p in plist}

    promises_txt = "\n".join(
        f"[{p['id']}] ({p.get('kategoria') or '-'}) {wording(p)} — {p.get('ki') or ''} {p.get('datum') or ''}"
        + (f" (határidő: {p['hatarido']})" if p.get("hatarido") else "")
        for p in plist)
    toc_txt = "\n".join(
        f"[{i}] {t.get('azonosito', '')} – {t.get('cim', '')}: {t.get('leiras', '')}"
        for i, t in enumerate(items))

    # 1) jelöltek
    cand = summarizer._call(
        CANDIDATE_TOOL,
        f"Kiadvány: {title}\n\n<igeretek>\n{promises_txt}\n</igeretek>\n\n"
        f"<tartalomjegyzek>\n{toc_txt}\n</tartalomjegyzek>\n\n"
        "Válaszd ki azokat a (tétel, ígéret) párokat, ahol a jogszabály érdemben érintheti az "
        "ígéretet (akár teljesíti, akár ellentmond neki). Ha nincs ilyen, adj üres listát.",
        max_tokens=2000,
        system=SYSTEM,
    )
    pairs = [(p["tetel"], p["igeret"]) for p in cand.get("parok", [])
             if 0 <= p.get("tetel", -1) < len(items) and p.get("igeret") in by_id]
    pairs = list(dict.fromkeys(pairs))[:MAX_CANDIDATES]
    if not pairs:
        return result

    # 2) igazolás az eredeti szöveg alapján
    blocks = []
    for ti in sorted({t for t, _ in pairs}):
        it = items[ti]
        related = [by_id[p] for t, p in pairs if t == ti]
        blocks.append(
            f"<tetel sorszam=\"{ti}\">\n{it.get('azonosito', '')} – {it.get('cim', '')}\n"
            f"Összefoglaló: {it.get('leiras', '')}\n"
            f"Kapcsolódó ígéretek: " + "; ".join(f"[{p['id']}] {wording(p)}" for p in related) + "\n"
            f"<eredeti_szoveg>\n{snippet(fulltext, it) or '(nem található, csak az összefoglaló alapján dönts, legfeljebb alacsony bizonyossággal)'}\n</eredeti_szoveg>\n</tetel>")
    ver = summarizer._call(
        VERIFY_TOOL,
        f"Kiadvány: {title}\n\nVizsgáld meg az alábbi jogszabályokat a megadott ígéretek fényében. "
        "Minden vizsgált párra adj választ (ha nincs érdemi kapcsolat: viszony = 'nincs').\n\n"
        + "\n\n".join(blocks),
        max_tokens=4000,
        system=SYSTEM,
    )

    for h in ver.get("talalatok", []):
        if h.get("viszony") in (None, "nincs") or h.get("igeret") not in by_id:
            continue
        ti = h.get("tetel")
        if not isinstance(ti, int) or not 0 <= ti < len(items):
            continue
        p = by_id[h["igeret"]]
        result["talalatok"].append({
            "viszony": h["viszony"],
            "bizonyossag": h.get("bizonyossag", "alacsony"),
            "indoklas": h.get("indoklas", ""),
            "idezet": (h.get("idezet") or "")[:400],
            "tetel": {k: items[ti].get(k) for k in ("azonosito", "cim", "oldal")},
            "igeret": {k: p.get(k) for k in ("id", "szoveg", "idezet", "idezet_ellenorizve", "ki", "datum", "forras_url", "kategoria")},
        })
    order = {"ellentmond": 0, "részben ellentmond": 1, "részben teljesít": 2, "teljesít": 3}
    result["talalatok"].sort(key=lambda x: order.get(x["viszony"], 9))
    return result


def contradictions(check_result: dict | None) -> list[dict]:
    return [h for h in (check_result or {}).get("talalatok", []) if "ellentmond" in h["viszony"]]
