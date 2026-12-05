"""Megosztás: előnézeti kép (Open Graph PNG) és megosztható oldal generálása."""
import hashlib
import html
import json
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import config, db

FONTS = Path(__file__).parent / "fonts"
W, H = 1200, 630
BLUE, INK, PAPER, MUTED = (42, 63, 176), (23, 26, 33), (255, 255, 255), (90, 97, 112)
RED, GREEN = (206, 41, 57), (63, 107, 71)
OG_DIR = config.DATA_DIR / "og"
OG_DIR.mkdir(parents=True, exist_ok=True)


def _f(name: str, size: int):
    return ImageFont.truetype(str(FONTS / name), size)


COND = "Archivo-CondensedExtraBold.ttf"
SEMI = "Archivo-SemiBold.ttf"
SERIF = "SourceSerif4-SemiboldItalic.ttf"


def _wrap(draw, text, font, width, max_lines):
    words, lines, cur = (text or "").split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if draw.textlength(t, font=font) <= width:
            cur = t
        else:
            if cur:
                lines.append(cur)
            cur = w
        if len(lines) == max_lines:
            break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    if len(lines) == max_lines and " ".join(lines) != " ".join(words):
        while lines[-1] and draw.textlength(lines[-1] + "…", font=font) > width:
            lines[-1] = lines[-1][:-1]
        lines[-1] = lines[-1].rstrip(" ,;:") + "…"
    return lines


def _frame():
    img = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 14], fill=BLUE)
    # lábléc: márkajel
    d.ellipse([60, H - 92, 108, H - 44], outline=BLUE, width=4)
    d.text((84, H - 67), "§", font=_f(SERIF, 34), fill=BLUE, anchor="mm")
    d.text((124, H - 68), "Közlöny Figyelő", font=_f(SEMI, 30), fill=INK, anchor="lm")
    return img, d


def _issue_card(it: dict) -> Image.Image:
    img, d = _frame()
    s = json.loads(it["summary_json"]) if it["summary_json"] else {}
    num = f"{it['serial']}." if it["serial"] is not None else "–"
    d.text((60, 70), num, font=_f(COND, 210), fill=BLUE, anchor="lt")
    nw = d.textlength(num, font=_f(COND, 210))
    d.text((90 + nw, 120), it["type"] or "", font=_f(SEMI, 34), fill=INK)
    d.text((90 + nw, 165), (it["pub_date"] or "")[:10].replace("-", ". ") + ".", font=_f(SEMI, 30), fill=MUTED)
    lines = _wrap(d, s.get("cimsor", ""), _f(SEMI, 46), W - 120, 3)
    for i, ln in enumerate(lines):
        d.text((60, 305 + i * 60), ln, font=_f(SEMI, 46), fill=INK)
    n = len(s.get("tetelek", []))
    if n:
        d.text((W - 60, H - 68), f"{n} tétel", font=_f(SEMI, 30), fill=MUTED, anchor="rm")
    return img


def _item_card(it: dict, t: dict) -> Image.Image:
    img, d = _frame()
    d.text((60, 62), "§", font=_f(SERIF, 120), fill=BLUE)
    d.text((150, 92), t.get("azonosito", ""), font=_f(SEMI, 36), fill=INK)
    d.text((150, 140), f"{it['title']}", font=_f(SEMI, 28), fill=MUTED)
    y = 220
    for ln in _wrap(d, t.get("cim", ""), _f(COND, 62), W - 120, 2):
        d.text((60, y), ln, font=_f(COND, 62), fill=INK)
        y += 70
    for ln in _wrap(d, t.get("leiras", ""), _f(SEMI, 32), W - 120, 3 if y < 320 else 2):
        d.text((60, y + 14), ln, font=_f(SEMI, 32), fill=MUTED)
        y += 44
    if t.get("hatalyba_datum"):
        d.text((W - 60, H - 68), f"Hatályba: {t['hatalyba_datum'].replace('-', '. ')}.", font=_f(SEMI, 30), fill=BLUE, anchor="rm")
    return img


def _hit_card(it: dict, h: dict) -> Image.Image:
    img, d = _frame()
    contra = "ellentmond" in h["viszony"]
    col = RED if contra else GREEN
    label = {"ellentmond": "Ellentmond", "részben ellentmond": "Részben ellentmond",
             "teljesít": "Teljesíti", "részben teljesít": "Részben teljesíti"}.get(h["viszony"], h["viszony"])
    # pecsét
    sf = _f(COND, 54)
    tw = int(d.textlength(label, font=sf))
    stamp = Image.new("RGBA", (tw + 60, 100), (0, 0, 0, 0))
    sd = ImageDraw.Draw(stamp)
    sd.rounded_rectangle([4, 4, tw + 56, 96], radius=10, outline=col, width=7)
    sd.text((30, 50), label, font=sf, fill=col, anchor="lm")
    stamp = stamp.rotate(4, expand=True, resample=Image.BICUBIC)
    img.paste(stamp, (W - stamp.width - 50, 40), stamp)
    p = h["igeret"]
    quote = p.get("idezet") if p.get("idezet_ellenorizve") else p.get("szoveg")
    y = 70
    for ln in _wrap(d, f"„{quote}”", _f(SERIF, 50), W - 120 - (stamp.width if y < 160 else 0), 3):
        d.text((60, y), ln, font=_f(SERIF, 50), fill=INK)
        y += 64
    who = ", ".join(x for x in [p.get("ki"), p.get("datum")] if x)
    d.text((60, y + 6), who, font=_f(SEMI, 28), fill=MUTED)
    y += 70
    d.line([60, y, W - 60, y], fill=(218, 221, 227), width=2)
    d.text((60, y + 22), "§", font=_f(SERIF, 54), fill=BLUE)
    d.text((110, y + 30), h["tetel"].get("azonosito", ""), font=_f(SEMI, 36), fill=INK)
    cim_lines = _wrap(d, h["tetel"].get("cim", ""), _f(SEMI, 30), W - 170, 2)
    for i, ln in enumerate(cim_lines):
        d.text((110, y + 78 + i * 40), ln, font=_f(SEMI, 30), fill=MUTED)
    yy = y + 78 + len(cim_lines) * 40 + 18
    room = max(0, (H - 120 - yy) // 42)
    for i, ln in enumerate(_wrap(d, h.get("indoklas", ""), _f(SEMI, 30), W - 170, min(3, room))):
        d.text((110, yy + i * 42), ln, font=_f(SEMI, 30), fill=INK)
    return img


def _cached(key: str, make) -> Path:
    path = OG_DIR / (hashlib.sha1(key.encode()).hexdigest()[:20] + ".png")
    if not path.exists():
        make().save(path, "PNG", optimize=True)
    return path


def image(kind: str, issue_id: int, idx: int | None = None) -> Path | None:
    it = db.get(issue_id)
    if not it or it["status"] != "done":
        return None
    ver = hashlib.sha1(((it["summary_json"] or "") + (it["promise_json"] or "")).encode()).hexdigest()[:10]
    if kind == "k":
        return _cached(f"k{issue_id}{ver}", lambda: _issue_card(it))
    if kind == "t":
        items = json.loads(it["summary_json"]).get("tetelek", [])
        if idx is None or not 0 <= idx < len(items):
            return None
        return _cached(f"t{issue_id}-{idx}{ver}", lambda: _item_card(it, items[idx]))
    if kind == "h":
        hits = json.loads(it["promise_json"] or "{}").get("talalatok", [])
        if idx is None or not 0 <= idx < len(hits):
            return None
        return _cached(f"h{issue_id}-{idx}{ver}", lambda: _hit_card(it, hits[idx]))
    return None


def page(kind: str, issue_id: int, idx: int | None, base: str) -> tuple[str, int]:
    it = db.get(issue_id)
    if not it:
        return "Nincs ilyen szám", 404
    s = json.loads(it["summary_json"]) if it["summary_json"] else {}
    title, desc, target = it["title"], s.get("cimsor", ""), f"/#/kozlony/{issue_id}"
    if kind == "t" and idx is not None:
        items = s.get("tetelek", [])
        if 0 <= idx < len(items):
            t = items[idx]
            title, desc, target = f"{t.get('azonosito')} – {t.get('cim')}", t.get("leiras", ""), f"/#/kozlony/{issue_id}/t/{idx}"
    elif kind == "h" and idx is not None:
        hits = json.loads(it["promise_json"] or "{}").get("talalatok", [])
        if 0 <= idx < len(hits):
            h = hits[idx]
            title = f"{h['viszony'].capitalize()}: „{h['igeret'].get('szoveg')}”"
            desc, target = f"{h['tetel'].get('azonosito')} – {h.get('indoklas', '')}", f"/#/kozlony/{issue_id}/h/{idx}"
    img = f"{base}/og/{kind}/{issue_id}" + (f"/{idx}" if idx is not None else "") + ".png"
    e = html.escape
    return f"""<!DOCTYPE html><html lang="hu"><head><meta charset="utf-8">
<title>{e(title)} – Közlöny Figyelő</title>
<meta name="description" content="{e(desc)}">
<meta property="og:type" content="article"><meta property="og:site_name" content="Közlöny Figyelő">
<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(desc)}">
<meta property="og:image" content="{e(img)}"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">
<meta property="og:url" content="{e(base + target)}"><meta name="twitter:card" content="summary_large_image">
<meta http-equiv="refresh" content="0; url={e(target)}">
</head><body><p><a href="{e(target)}">{e(title)}</a></p></body></html>""", 200
