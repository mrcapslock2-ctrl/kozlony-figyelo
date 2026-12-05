"""Magyar Közlöny Figyelő – webszerver és ütemező."""
import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
import json
import re

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import calendar_feed, config, db, promises, push, quotes, share, statements, worker
from . import status as pstatus

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
STATIC = Path(__file__).resolve().parent.parent / "static"
scheduler = BackgroundScheduler(timezone="Europe/Budapest")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init()
    promises.seed_if_empty()
    push.vapid()
    scheduler.add_job(worker.run_once, "interval", minutes=config.POLL_MINUTES,
                      id="poll", max_instances=1, coalesce=True)
    if config.STATEMENTS_ENABLED:
        scheduler.add_job(statements.run_once, "interval", minutes=config.STATEMENT_POLL_MINUTES,
                          id="statements", max_instances=1, coalesce=True)
    scheduler.add_job(quotes.verify_missing, "interval", hours=6, id="quotes", max_instances=1)
    scheduler.start()
    threading.Thread(target=_startup_jobs, daemon=True).start()  # azonnali első kör
    yield
    scheduler.shutdown(wait=False)


def _startup_jobs():
    if config.api_key():
        # új verzió indulásakor minden korábban elakadt szám újrapróbálása
        db.reset_errors()
    worker.run_once()
    if config.api_key():
        quotes.verify_missing()
        if config.STATEMENTS_ENABLED:
            statements.run_once()


app = FastAPI(title="Magyar Közlöny Figyelő", lifespan=lifespan)


def _base(request: Request) -> str:
    return config.PUBLIC_URL or str(request.base_url).rstrip("/")


def law_key(azonosito: str) -> str:
    """Jogszabály-azonosító összehasonlítható alakja (Indokolások Tára párosításhoz)."""
    a = (azonosito or "").lower().replace("rendelete", "rendelet").replace("határozata", "határozat")
    a = re.sub(r"\s+", "", a)
    m = re.search(r"\d+/\d{4}\.\([^)]*\)[^\s,;]*", a) or re.search(r"\d{4}\.évi[ivxlcdm]+\.törvény", a)
    return m.group(0) if m else a


def _admin(token: str | None):
    if config.ADMIN_TOKEN and token != config.ADMIN_TOKEN:
        raise HTTPException(401, "Érvénytelen admin token")


@app.get("/api/issues")
def issues(limit: int = 30, offset: int = 0, q: str = "", type: str = ""):
    return [db.row_to_dict(r) for r in db.list_issues(min(limit, 100), offset, q.strip(), type, exclude=config.INLINE_TYPES)]


@app.get("/api/issues/{issue_id}")
def issue(issue_id: int):
    r = db.get(issue_id)
    if not r:
        raise HTTPException(404, "Nincs ilyen szám")
    d = db.row_to_dict(r)
    if d["summary"] and d["type"] in ("Magyar Közlöny", "Indokolások Tára"):
        _link_explanations(d)
    return d


def _link_explanations(d: dict):
    """Jogszabály ↔ hivatalos indoklás párosítása (Magyar Közlöny ↔ Indokolások Tára)."""
    other_type = "Indokolások Tára" if d["type"] == "Magyar Közlöny" else "Magyar Közlöny"
    idx = {}
    for o in db.all_done_issues("id,type,title,summary_json"):
        if o["type"] == other_type and o["summary_json"]:
            for i, t in enumerate(json.loads(o["summary_json"]).get("tetelek", [])):
                idx.setdefault(law_key(t.get("azonosito", "")), {
                    "issue_id": o["id"], "idx": i, "title": o["title"],
                    "cim": t.get("cim"), "leiras": t.get("leiras")})
    key = "indokolas" if d["type"] == "Magyar Közlöny" else "jogszabaly"
    for t in d["summary"].get("tetelek", []):
        k = law_key(t.get("azonosito", ""))
        if k and k in idx:
            t[key] = idx[k]


@app.get("/api/types")
def types():
    return [t for t in config.WATCH_TYPES if t not in config.INLINE_TYPES]


@app.post("/api/issues/{issue_id}/reprocess")
def reprocess(issue_id: int, x_admin_token: str | None = Header(None)):
    _admin(x_admin_token)
    if not db.get(issue_id):
        raise HTTPException(404, "Nincs ilyen szám")
    db.update(issue_id, status="pending", error=None)
    threading.Thread(target=worker.run_once, daemon=True).start()
    return {"status": "queued"}


@app.post("/api/check")
def check(x_admin_token: str | None = Header(None)):
    _admin(x_admin_token)
    threading.Thread(target=worker.run_once, daemon=True).start()
    return {"status": "started"}


@app.get("/api/status")
def status():
    job = scheduler.get_job("poll")
    return {
        "watch_types": config.WATCH_TYPES,
        "poll_minutes": config.POLL_MINUTES,
        "next_check": job.next_run_time.isoformat() if job and job.next_run_time else None,
        "ai_configured": bool(config.api_key()),
        "ntfy_topic": config.NTFY_TOPIC or None,
        "ntfy_server": config.NTFY_SERVER,
        "admin_protected": bool(config.ADMIN_TOKEN),
        "statements_enabled": config.STATEMENTS_ENABLED,
        "statement_sources": config.STATEMENT_PAGES + config.STATEMENT_FEEDS,
    }


# --- Ígéret-figyelő ---
class Promise(BaseModel):
    szoveg: str | None = None
    idezet: str | None = None
    hatarido: str | None = None
    allapot: str | None = None
    kezi_allapot: str | None = None
    kezi_megjegyzes: str | None = None
    kategoria: str | None = None
    tipus: str | None = None
    ki: str | None = None
    datum: str | None = None
    forras_url: str | None = None
    megjegyzes: str | None = None
    aktiv: int | None = None


@app.get("/api/promises")
def list_promises(allapot: str = "elfogadott"):
    if allapot not in ("elfogadott", "javasolt", "elvetett"):
        raise HTTPException(400, "Ismeretlen állapot")
    return pstatus.with_status(db.promises(allapot=allapot))


@app.get("/api/promises/{pid}")
def get_promise(pid: int):
    p = db.get_promise(pid)
    if not p:
        raise HTTPException(404, "Nincs ilyen ígéret")
    return pstatus.with_status([p])[0]


@app.post("/api/promises")
def create_promise(p: Promise, x_admin_token: str | None = Header(None)):
    _admin(x_admin_token)
    if not (p.szoveg or p.idezet or "").strip():
        raise HTTPException(400, "Add meg, mit ígértek.")
    data = p.model_dump(exclude_none=True)
    data.setdefault("szoveg", data.get("idezet"))
    data["idezet_ellenorizve"] = 0
    pid = db.add_promise(data)
    if data.get("forras_url") and config.api_key():
        threading.Thread(target=quotes.verify_promise, args=(pid,), daemon=True).start()
    return {"id": pid}


@app.put("/api/promises/{pid}")
def edit_promise(pid: int, p: Promise, x_admin_token: str | None = Header(None)):
    _admin(x_admin_token)
    data = p.model_dump(exclude_unset=True)
    if "kezi_allapot" in data and data["kezi_allapot"] not in (None, "", *pstatus.STATUSES):
        raise HTTPException(400, "Ismeretlen állapot")
    if data.get("kezi_allapot") == "":
        data["kezi_allapot"] = None
    if data.get("allapot") == "elfogadott":
        data.setdefault("aktiv", 1)
    if "idezet" in data or "forras_url" in data:
        data["idezet_ellenorizve"], data["idezet_hiba"] = 0, None
    db.update_promise(pid, data)
    return {"status": "ok"}


@app.post("/api/promises/{pid}/verify-quote")
def verify_quote(pid: int, x_admin_token: str | None = Header(None)):
    _admin(x_admin_token)
    return quotes.verify_promise(pid)


@app.get("/api/statements")
def list_statements(limit: int = 30):
    return db.statements(min(limit, 100))


@app.post("/api/statements/check")
def check_statements(x_admin_token: str | None = Header(None)):
    _admin(x_admin_token)
    threading.Thread(target=statements.run_once, daemon=True).start()
    return {"status": "started"}


# --- naptár ---
@app.get("/api/calendar")
def calendar(start: str | None = None, end: str | None = None, q: str = ""):
    return calendar_feed.entries(start, end, q.strip())


@app.get("/naptar.ics")
def calendar_ics(request: Request, fontos: int = 1):
    return Response(calendar_feed.ics(_base(request), fontos), media_type="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": 'inline; filename="kozlony-hatalyba.ics"'})


# --- megosztás ---
@app.get("/s/{kind}/{issue_id}")
@app.get("/s/{kind}/{issue_id}/{idx}")
def share_page(kind: str, issue_id: int, request: Request, idx: int | None = None):
    kind = {"k": "k", "t": "t", "h": "h"}.get(kind)
    if not kind or (kind == "k" and idx is not None):
        kind, idx = ("t", idx) if idx is not None else ("k", None)
    body, code = share.page(kind, issue_id, idx, _base(request))
    return HTMLResponse(body, status_code=code)


@app.get("/og/{kind}/{issue_id}.png")
@app.get("/og/{kind}/{issue_id}/{idx}.png")
def og_image(kind: str, issue_id: int, idx: int | None = None):
    path = share.image(kind, issue_id, idx)
    if not path:
        raise HTTPException(404, "Nincs előnézet")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


@app.delete("/api/promises/{pid}")
def remove_promise(pid: int, x_admin_token: str | None = Header(None)):
    _admin(x_admin_token)
    db.delete_promise(pid)
    return {"status": "ok"}


@app.get("/api/promise-hits")
def promise_hits(limit: int = 50):
    """Az összes talált ellentmondás/teljesítés, számonként, legújabb elöl."""
    out = []
    for r in db.issues_with_promise_hits(min(limit, 200)):
        d = db.row_to_dict(r)
        for i, h in enumerate((d["promise_check"] or {}).get("talalatok", [])):
            out.append({**h, "idx": i, "issue": {k: d[k] for k in ("id", "title", "pub_date")}})
    return out


@app.post("/api/promise-recheck")
def promise_recheck(issue_id: int | None = None, x_admin_token: str | None = Header(None)):
    _admin(x_admin_token)
    threading.Thread(target=worker.recheck_promises,
                     args=([issue_id] if issue_id else None,), daemon=True).start()
    return {"status": "started"}


class ApiKey(BaseModel):
    key: str


@app.post("/api/settings/api-key")
def set_api_key(body: ApiKey, x_admin_token: str | None = Header(None)):
    """Claude API-kulcs megadása a felületen. Az első beállításhoz nem kell admin token
    (ilyenkor még nincs kulcs); a meglévő kulcs cseréjéhez igen."""
    if config.api_key():
        _admin(x_admin_token)
    key = body.key.strip()
    if not re.fullmatch(r"sk-ant-[A-Za-z0-9_\-]{20,}", key):
        raise HTTPException(400, "Ez nem Claude API-kulcsnak tűnik (sk-ant- kezdetű kell legyen).")
    if config.ANTHROPIC_API_KEY:
        raise HTTPException(409, "A kulcs a szerver beállításaiban van megadva, ott módosítható.")
    config.save_api_key(key)
    db.reset_errors()  # minden korábban elakadt szám újrapróbálása az új kulccsal
    threading.Thread(target=_startup_jobs, daemon=True).start()
    return {"status": "ok"}


class Subscription(BaseModel):
    endpoint: str
    keys: dict
    expirationTime: float | None = None


@app.get("/api/push/key")
def push_key():
    return {"publicKey": push.public_key()}


@app.post("/api/push/subscribe")
def subscribe(sub: Subscription):
    db.add_subscription(sub.model_dump())
    return {"status": "ok"}


@app.post("/api/push/unsubscribe")
def unsubscribe(sub: Subscription):
    db.remove_subscription(sub.endpoint)
    return {"status": "ok"}


@app.post("/api/push/test")
def push_test():
    return push.send("Közlöny Figyelő", "Teszt értesítés – működnek az értesítések! ✅", "/")


# --- frontend ---
@app.get("/sw.js")
def sw():
    # a service workernek a gyökérből kell kiszolgálódnia
    return FileResponse(STATIC / "sw.js", media_type="application/javascript",
                        headers={"Cache-Control": "no-cache"})


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/", StaticFiles(directory=STATIC), name="static")
