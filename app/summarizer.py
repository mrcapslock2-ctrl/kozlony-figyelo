"""AI-alapú összefoglaló készítése a Claude API-val.

Rövid közlönynél egyetlen hívás; hosszú közlönynél darabonként kigyűjti a
jogszabályokat, majd egy záró hívás készíti el az összegzést.
"""
import json
import re

import anthropic

from . import config

SYSTEM = (
    "Magyar jogi elemző vagy. A Magyar Közlöny (Magyarország hivatalos lapja) egy "
    "számát dolgozod fel, és közérthető, tárgyilagos magyar nyelvű összefoglalót "
    "készítesz belőle laikus olvasóknak. Csak azt írd le, ami a szövegben ténylegesen "
    "szerepel; ne találgass és ne értékelj politikailag. A jogszabályok azonosítóját "
    "(pl. '2026. évi XC. törvény', '512/2026. (XII. 4.) Korm. rendelet') pontosan add meg. "
    "A fő cél egy TELJES, pontokba szedett tartalomjegyzék: a számban megjelent MINDEN "
    "jogszabályt, határozatot, rendeletet, közleményt és személyi döntést külön tételként, "
    "a közlönyben szereplő sorrendben fel kell sorolni – semmit nem hagyhatsz ki és nem "
    "vonhatsz össze. A közlöny elején lévő tartalomjegyzéket használd ellenőrzésre, hogy "
    "minden tétel szerepeljen."
)

ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "tipus": {"type": "string", "description": "pl. törvény, kormányrendelet, miniszteri rendelet, kormányhatározat, KE határozat, AB határozat, egyéb"},
        "azonosito": {"type": "string", "description": "a jogszabály/határozat pontos száma"},
        "cim": {"type": "string", "description": "a jogszabály címe/tárgya"},
        "leiras": {"type": "string", "description": "1-2 mondatos közérthető összefoglaló: mit szabályoz, mi változik (személyi döntésnél: ki, milyen tisztség)"},
        "oldal": {"type": "integer", "description": "a kezdő oldalszám a közlönyben (a tartalomjegyzék vagy a [N. oldal] jelölés alapján)"},
        "erinti": {"type": "string", "description": "kiket érint (pl. vállalkozások, nyugdíjasok, önkormányzatok); üres, ha nem egyértelmű"},
        "hatalyba": {"type": "string", "description": "hatálybalépés szövegesen, ha szerepel; különben üres"},
        "hatalyba_datum": {"type": "string", "description": "a (legkorábbi) hatálybalépés napja ÉÉÉÉ-HH-NN formában. A 'kihirdetését követő napon' típusú szabályt a megjelenés napjából számold ki. Üres, ha nem állapítható meg."},
        "fontossag": {"type": "integer", "description": "1 (rutin) - 3 (széles kört érintő, jelentős)"},
    },
    "required": ["tipus", "azonosito", "cim", "leiras", "fontossag"],
}

FULL_TOOL = {
    "name": "kozlony_osszefoglalo",
    "description": "A közlönyszám strukturált összefoglalójának rögzítése.",
    "input_schema": {
        "type": "object",
        "properties": {
            "cimsor": {"type": "string", "description": "Egyetlen tömör mondat (max ~140 karakter) a szám legfontosabb tartalmáról – ez megy push értesítésbe."},
            "osszefoglalo": {"type": "string", "description": "3-6 mondatos áttekintés a szám egészéről."},
            "fontos": {"type": "array", "items": {"type": "string"}, "description": "A 3-6 legfontosabb, hétköznapi embereket/cégeket érintő változás, egy-egy mondatban."},
            "tetelek": {"type": "array", "items": ITEM_SCHEMA, "description": "Teljes tartalomjegyzék: a számban megjelent ÖSSZES tétel, a közlöny sorrendjében, kihagyás és összevonás nélkül."},
            "cimkek": {"type": "array", "items": {"type": "string"}, "description": "3-8 rövid témacímke kisbetűvel (pl. adózás, egészségügy, oktatás)."},
        },
        "required": ["cimsor", "osszefoglalo", "fontos", "tetelek", "cimkek"],
    },
}

ITEMS_TOOL = {
    "name": "kozlony_tetelek",
    "description": "A közlöny egy részletében szereplő jogszabályok/határozatok rögzítése.",
    "input_schema": {
        "type": "object",
        "properties": {"tetelek": {"type": "array", "items": ITEM_SCHEMA}},
        "required": ["tetelek"],
    },
}

REDUCE_TOOL = {
    **FULL_TOOL,
    "input_schema": {
        **FULL_TOOL["input_schema"],
        "properties": {k: v for k, v in FULL_TOOL["input_schema"]["properties"].items() if k != "tetelek"},
        "required": ["cimsor", "osszefoglalo", "fontos", "cimkek"],
    },
}


def _client() -> anthropic.Anthropic:
    key = config.api_key()
    if not key:
        raise RuntimeError("Nincs megadva a Claude API-kulcs (a felületen: 🔔 → Claude API-kulcs).")
    return anthropic.Anthropic(api_key=key, max_retries=4)


def _extract_json(text: str):
    """Ha a modell szövegben adta a JSON-t, kiolvassuk belőle."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        return json.loads(text[start:end + 1])
    except ValueError:
        return None


def _call(tool: dict, user_text: str, max_tokens: int = 16000, system: str | None = None) -> dict:
    """Strukturált válasz kérése egy eszköz (tool) sémája szerint.

    Nem kényszerítjük a tool_choice-szal (nem minden modell támogatja); a rendszer-
    üzenet írja elő az eszköz használatát. Ha a modell mégis szövegben válaszol, a
    JSON-t abból olvassuk ki, ha nincs benne, egyszer újra kérjük.
    """
    sys_text = (system or SYSTEM) + (
        f"\n\nA választ KIZÁRÓLAG a(z) `{tool['name']}` eszköz egyetlen meghívásával add meg, "
        "más szöveg nélkül.")
    messages: list = [{"role": "user", "content": user_text}]
    client = _client()
    for _ in range(2):
        msg = client.messages.create(
            model=config.ANTHROPIC_MODEL,
            max_tokens=max_tokens,
            system=sys_text,
            tools=[tool],
            messages=messages,
        )
        text_parts = []
        for block in msg.content:
            if block.type == "tool_use" and block.name == tool["name"]:
                return block.input
            if block.type == "text":
                text_parts.append(block.text)
        parsed = _extract_json("".join(text_parts))
        if isinstance(parsed, dict):
            return parsed
        messages = messages + [
            {"role": "assistant", "content": msg.content},
            {"role": "user", "content": f"Kérlek, most hívd meg a(z) `{tool['name']}` eszközt a válasszal."},
        ]
    raise RuntimeError("A modell nem adott vissza strukturált választ.")


def chunk(text: str, size: int) -> list[str]:
    """Oldalhatárok mentén darabol, hogy egy oldal ne vágódjon ketté."""
    if len(text) <= size:
        return [text]
    chunks, cur = [], ""
    for piece in re.split(r"\n\n(?=\[\d+\. oldal\])", text):
        if len(cur) + len(piece) > size and cur:
            chunks.append(cur)
            cur = ""
        while len(piece) > size:  # extrém hosszú oldal
            chunks.append(piece[:size])
            piece = piece[size:]
        cur += ("\n\n" if cur else "") + piece
    if cur:
        chunks.append(cur)
    return chunks


TYPE_HINTS = {
    "Magyar Közlöny": "",
    "Hivatalos Értesítő": (
        "Ez a Hivatalos Értesítő (a Magyar Közlöny melléklete): jellemzően miniszteri és egyéb "
        "utasítások, közlemények, hirdetmények, pályázati felhívások, alapító okiratok, "
        "személyi hírek. Ezeket is tételenként sorold fel."),
    "Indokolások Tára": (
        "Ez az Indokolások Tára: a Magyar Közlönyben megjelent jogszabályok hivatalos indokolásai. "
        "Tételenként add meg, MELYIK jogszabály indokolása (az azonosító legyen a jogszabály "
        "pontos száma), és a leírásban foglald össze a jogalkotó fő érveit, céljait."),
}


def _header(title: str, pub_date: str | None, type_: str | None) -> str:
    h = f"Kiadvány: {title}"
    if pub_date:
        h += f"\nMegjelenés napja: {pub_date[:10]}"
    hint = TYPE_HINTS.get(type_ or "", "")
    return h + (f"\n{hint}" if hint else "")


def summarize(title: str, text: str, pub_date: str | None = None, type_: str | None = None) -> dict:
    head = _header(title, pub_date, type_)
    parts = chunk(text, config.CHUNK_CHARS)
    if len(parts) == 1:
        return _call(FULL_TOOL, f"{head}\n\n<kozlony>\n{text}\n</kozlony>")

    # 1) darabonként a tételek kigyűjtése
    items: list[dict] = []
    for i, part in enumerate(parts, 1):
        res = _call(
            ITEMS_TOOL,
            f"{head}\n{i}/{len(parts)}. részlet.\n"
            "Gyűjtsd ki pontokba szedve az ebben a részletben KEZDŐDŐ összes tételt (jogszabály, határozat, közlemény, személyi döntés), sorrendben, kihagyás nélkül "
            "(a tartalomjegyzéket ne vedd külön tételnek).\n\n"
            f"<reszlet>\n{part}\n</reszlet>",
        )
        items.extend(res.get("tetelek", []))

    # 2) duplikátumok kiszűrése azonosító alapján
    seen, uniq = set(), []
    for it in items:
        key = (it.get("azonosito") or it.get("cim") or "").strip().lower()
        if key and key in seen:
            continue
        seen.add(key)
        uniq.append(it)

    # 3) összegzés a tételekből
    overview = _call(
        REDUCE_TOOL,
        f"{head}\nAz alábbi tételek jelentek meg ebben a számban. "
        "Készíts belőlük összefoglalót.\n\n"
        f"<tetelek>\n{json.dumps(uniq, ensure_ascii=False, indent=1)}\n</tetelek>",
        max_tokens=3000,
    )
    overview["tetelek"] = uniq
    return overview
