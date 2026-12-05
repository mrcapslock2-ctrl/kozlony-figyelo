"""Ígéretek állapota és idővonala a közlönyökben talált események alapján."""
import json
from datetime import date

from . import db

STATUSES = {
    "teljesült": "A közlönyben megjelent jogszabály teljesíti.",
    "részben teljesült": "Megjelent jogszabály részben teljesíti.",
    "vegyes": "Van teljesítő és ellentmondó jogszabály is.",
    "ellentmondás": "Megjelent jogszabály ellentmond neki.",
    "határidő lejárt": "A vállalt határidő elmúlt, teljesítő jogszabály nem jelent meg.",
    "nincs még intézkedés": "Eddig nem jelent meg kapcsolódó jogszabály.",
}


def events_by_promise() -> dict[int, list[dict]]:
    idx: dict[int, list[dict]] = {}
    for r in db.all_done_issues("id,title,type,serial,pub_date,promise_json"):
        if not r["promise_json"]:
            continue
        for h in json.loads(r["promise_json"]).get("talalatok", []):
            pid = h.get("igeret", {}).get("id")
            if pid is None:
                continue
            idx.setdefault(pid, []).append({
                "datum": r["pub_date"], "issue": {"id": r["id"], "title": r["title"], "serial": r["serial"]},
                "viszony": h["viszony"], "bizonyossag": h.get("bizonyossag"), "tetel": h.get("tetel"),
                "indoklas": h.get("indoklas"),
            })
    for ev in idx.values():
        ev.sort(key=lambda e: e["datum"] or "")
    return idx


def compute(p: dict, events: list[dict], today: date | None = None) -> str:
    if p.get("kezi_allapot"):
        return p["kezi_allapot"]
    solid = [e for e in events if e.get("bizonyossag") != "alacsony"] or events
    v = {e["viszony"] for e in solid}
    full, part = "teljesít" in v, "részben teljesít" in v
    contra = bool(v & {"ellentmond", "részben ellentmond"})
    if (full or part) and contra:
        return "vegyes"
    if full:
        return "teljesült"
    if part:
        return "részben teljesült"
    if contra:
        return "ellentmondás"
    if p.get("hatarido") and p["hatarido"] < (today or date.today()).isoformat():
        return "határidő lejárt"
    return "nincs még intézkedés"


def with_status(plist: list[dict]) -> list[dict]:
    idx = events_by_promise()
    out = []
    for p in plist:
        ev = idx.get(p["id"], [])
        st = compute(p, ev)
        out.append({**p, "statusz": st, "statusz_leiras": STATUSES.get(st, ""),
                    "kezi": bool(p.get("kezi_allapot")), "esemenyek": ev})
    return out
