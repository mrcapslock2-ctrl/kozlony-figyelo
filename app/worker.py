"""A figyelő folyamat: feed ellenőrzés -> PDF -> AI összefoglaló -> értesítés."""
import json
import logging
import threading

from . import config, db, feed, pdftext, promises, push, summarizer

log = logging.getLogger(__name__)
_run_lock = threading.Lock()


def check_feed() -> int:
    """Új tételek felvétele az adatbázisba. Visszaadja az új számok darabszámát."""
    items = [i for i in feed.fetch() if i["type"] in config.WATCH_TYPES and i["guid"]]
    first_run = db.is_empty()
    known = db.known_guids()
    new = [i for i in items if i["guid"] not in known]
    # a feed legújabbal kezdődik
    new.sort(key=lambda i: i.get("pub_date") or "", reverse=True)
    for idx, item in enumerate(new):
        if first_run:
            # első indulás: csak a legutóbbi néhányat dolgozzuk fel, értesítés nélkül
            status = "pending" if idx < config.INITIAL_BACKFILL else "skipped"
            db.add_issue(item, status=status, notify=False)
        else:
            db.add_issue(item)
    if new:
        log.info("%d új tétel a feedben (első futás: %s)", len(new), first_run)
    return len(new)


def notification_body(summary: dict, check: dict | None = None, limit: int = 1800) -> str:
    """(Ellentmondás-jelzés) + címsor + pontokba szedett tartalomjegyzék."""
    lines = []
    contra = promises.contradictions(check)
    if contra:
        lines.append(f"⚠️ Lehetséges ellentmondás {len(contra)} kormányzati ígérettel:")
        for h in contra[:3]:
            lines.append(f"  ✗ {h['igeret']['szoveg'][:90]} ↔ {h['tetel']['azonosito']}")
    lines.append(summary.get("cimsor", "").strip())
    items = summary.get("tetelek", [])
    for n, t in enumerate(items):
        line = f"• {t.get('azonosito', '').strip()} – {t.get('cim', '').strip()}"
        rest = len(items) - n
        if sum(len(x) + 1 for x in lines) + len(line) > limit:
            lines.append(f"… és még {rest} tétel")
            break
        lines.append(line)
    return "\n".join(x for x in lines if x)


def process(issue) -> None:
    iid = issue["id"]
    db.update(iid, status="processing", error=None)
    try:
        if not issue["pdf_url"]:
            raise RuntimeError("A feed nem tartalmazott PDF linket.")
        text, pages = pdftext.extract(pdftext.download(issue["pdf_url"]))
        if len(text) < 200:
            raise RuntimeError("A PDF-ből nem sikerült szöveget kinyerni.")
        summary = summarizer.summarize(issue["title"], text, issue["pub_date"], issue["type"])
        db.update(iid, status="done", pages=pages, fulltext=text,
                  summary_json=json.dumps(summary, ensure_ascii=False))
        log.info("Feldolgozva: %s (%d oldal)", issue["title"], pages)
    except Exception as e:
        log.exception("Hiba a feldolgozás közben: %s", issue["title"])
        db.update(iid, status="error", error=str(e)[:500])
        return

    check = None
    if issue["type"] in config.PROMISE_CHECK_TYPES:
        check = run_promise_check(iid, issue["title"], summary, text)

    if issue["notify"] and not issue["notified"] and issue["type"] in config.NOTIFY_TYPES:
        push.send(issue["title"], notification_body(summary, check), url=f"/#/kozlony/{iid}")
        db.update(iid, notified=1)


def run_promise_check(iid: int, title: str, summary: dict, text: str) -> dict | None:
    """Ígéret-összevetés; hiba esetén sem állítja meg a feldolgozást."""
    try:
        check = promises.check(title, summary, text)
    except Exception as e:
        log.exception("Ígéret-összevetési hiba: %s", title)
        check = {"talalatok": [], "hiba": str(e)[:300]}
    db.update(iid, promise_json=json.dumps(check, ensure_ascii=False))
    return check


def recheck_promises(issue_ids: list[int] | None = None) -> int:
    """Ígéret-összevetés újrafuttatása (pl. ha bővült az ígéretlista)."""
    with _run_lock:
        rows = [db.get(i) for i in issue_ids] if issue_ids else [
            db.get(r["id"]) for r in db.list_issues(limit=100) if r["status"] == "done"]
        n = 0
        for r in rows:
            if r and r["status"] == "done" and r["summary_json"] and r["type"] in config.PROMISE_CHECK_TYPES:
                run_promise_check(r["id"], r["title"], json.loads(r["summary_json"]), r["fulltext"] or "")
                n += 1
        return n


def run_once() -> dict:
    """Egy teljes kör. Párhuzamos futást nem enged."""
    if not _run_lock.acquire(blocking=False):
        return {"status": "busy"}
    try:
        new = check_feed()
        todo = db.pending()
        for issue in todo:
            process(issue)
        return {"status": "ok", "new": new, "processed": len(todo)}
    except Exception as e:
        log.exception("Ellenőrzési hiba")
        return {"status": "error", "error": str(e)}
    finally:
        _run_lock.release()
