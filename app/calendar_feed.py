"""Hatálybalépési naptár: lista + feliratkozható iCalendar (.ics) feed."""
import json
import re
from datetime import date, datetime, timedelta, timezone

from . import config, db

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def entries(start: str | None = None, end: str | None = None, q: str = "") -> list[dict]:
    out = []
    for r in db.all_done_issues("id,title,type,serial,pub_date,summary_json"):
        if not r["summary_json"]:
            continue
        for i, t in enumerate(json.loads(r["summary_json"]).get("tetelek", [])):
            d = (t.get("hatalyba_datum") or "").strip()
            if not _DATE.match(d):
                continue
            if (start and d < start) or (end and d > end):
                continue
            if q and q.lower() not in f"{t.get('azonosito','')} {t.get('cim','')} {t.get('leiras','')}".lower():
                continue
            out.append({"datum": d, "idx": i, "azonosito": t.get("azonosito"), "cim": t.get("cim"),
                        "leiras": t.get("leiras"), "erinti": t.get("erinti"), "hatalyba": t.get("hatalyba"),
                        "fontossag": t.get("fontossag", 1),
                        "issue": {"id": r["id"], "title": r["title"], "type": r["type"], "serial": r["serial"]}})
    out.sort(key=lambda e: (e["datum"], -(e["fontossag"] or 1)))
    return out


def _esc(s: str) -> str:
    return (s or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> str:
    """RFC 5545: 75 oktetenként sortörés."""
    b = line.encode("utf-8")
    if len(b) <= 75:
        return line
    parts, cur = [], b""
    for ch in line:
        e = ch.encode("utf-8")
        if len(cur) + len(e) > (75 if not parts else 74):
            parts.append(cur.decode("utf-8"))
            cur = b""
        cur += e
    parts.append(cur.decode("utf-8"))
    return "\r\n ".join(parts)


def ics(base_url: str, min_importance: int = 1) -> str:
    start = (date.today() - timedelta(days=60)).isoformat()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Kozlony Figyelo//HU", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", "X-WR-CALNAME:Hatálybalépések – Közlöny Figyelő", "X-WR-TIMEZONE:Europe/Budapest"]
    for e in entries(start=start):
        if (e["fontossag"] or 1) < min_importance:
            continue
        d = e["datum"].replace("-", "")
        nxt = (date.fromisoformat(e["datum"]) + timedelta(days=1)).strftime("%Y%m%d")
        url = f"{base_url}/s/k/{e['issue']['id']}/{e['idx']}"
        desc = f"{e['cim'] or ''}\n\n{e['leiras'] or ''}\n\nForrás: {e['issue']['title']}\n{url}"
        lines += ["BEGIN:VEVENT", f"UID:{e['issue']['id']}-{e['idx']}@kozlony-figyelo", f"DTSTAMP:{stamp}",
                  f"DTSTART;VALUE=DATE:{d}", f"DTEND;VALUE=DATE:{nxt}",
                  f"SUMMARY:{_esc('Hatályba lép: ' + (e['azonosito'] or e['cim'] or ''))}",
                  f"DESCRIPTION:{_esc(desc)}", f"URL:{url}", "TRANSP:TRANSPARENT", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(l) for l in lines) + "\r\n"
