"""Végponttól végpontig teszt mintaadatokkal (hálózat és AI nélkül)."""
import io
import json
import os
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ["ANTHROPIC_API_KEY"] = "test"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from reportlab.pdfgen import canvas  # noqa: E402

from app import db, feed, pdftext, promises, push, summarizer, worker  # noqa: E402

RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom" xmlns:mag="https://magyarkozlony.hu/rss">
<channel><title>Magyar Közlöny</title><link>https://magyarkozlony.hu</link>
{items}
</channel></rss>"""

ITEM = """<item><title>{type} 2026. évi {n}. szám</title>
<link>https://magyarkozlony.hu/dokumentumok/h{n}/megtekintes</link>
<description><![CDATA[]]></description>
<guid isPermaLink="true">https://magyarkozlony.hu/dokumentumok/h{type_slug}{n}/megtekintes</guid>
<pubDate>{date} +0100</pubDate>
<enclosure url="https://magyarkozlony.hu/hivatalos-lapok/X{n}/dokumentumok/h{n}/letoltes" length="1000" type="application/pdf"/>
<mag:year>2026</mag:year><mag:serial>{n}</mag:serial><mag:type>{type}</mag:type></item>"""


def rss(*specs):
    items = "".join(ITEM.format(type=t, type_slug=t[:3], n=n, date=d) for t, n, d in specs)
    return RSS.format(items=items).encode()


def make_pdf(pages=3) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for p in range(pages):
        c.drawString(72, 750, f"MAGYAR KOZLONY 2026. evi 187. szam - {p + 1}. oldal")
        for i in range(20):
            c.drawString(72, 720 - i * 14, f"A Kormany 512/2026. (XII. 4.) Korm. rendelete {i} - szabalyozas szovege.")
        c.showPage()
    c.save()
    return buf.getvalue()


FAKE_SUMMARY = {
    "cimsor": "Új kormányrendelet a lakhatási támogatásról.",
    "osszefoglalo": "A szám egy kormányrendeletet tartalmaz.",
    "fontos": ["Bővül a támogatás köre."],
    "tetelek": [{"tipus": "kormányrendelet", "azonosito": "512/2026. (XII. 4.) Korm. rendelet",
                 "cim": "A lakhatási támogatásról", "leiras": "Módosítja a feltételeket.", "fontossag": 3}],
    "cimkek": ["lakhatás"],
}


@pytest.fixture
def env(monkeypatch):
    state = {"feed": b"", "calls": [], "pushes": []}
    monkeypatch.setattr(feed, "fetch", lambda: feed.parse(state["feed"]))
    monkeypatch.setattr(pdftext, "download", lambda url: make_pdf())

    def fake_call(tool, text, max_tokens=8000, system=None):
        state["calls"].append(tool["name"])
        if tool["name"] == "jeloltek":
            # a 0. tétel és a "megszorítás" ígéret (az első kezdő ígéret)
            pid = next(p["id"] for p in db.promises() if p["szoveg"].startswith("Nem lesznek"))
            return {"parok": [{"tetel": 0, "igeret": pid}, {"tetel": 99, "igeret": pid}]}
        if tool["name"] == "osszevetes":
            state["verify_prompt"] = text
            pid = next(p["id"] for p in db.promises() if p["szoveg"].startswith("Nem lesznek"))
            return {"talalatok": [
                {"tetel": 0, "igeret": pid, "viszony": "ellentmond", "bizonyossag": "közepes",
                 "indoklas": "Az ígéret szerint nem lesz megszorítás, a rendelet csökkenti a támogatást.",
                 "idezet": "a támogatás összege csökken"},
                {"tetel": 0, "igeret": 9999, "viszony": "teljesít", "indoklas": "x", "bizonyossag": "magas"}]}
        if tool["name"] == "kozlony_tetelek":
            return {"tetelek": FAKE_SUMMARY["tetelek"]}
        out = dict(FAKE_SUMMARY)
        if tool["name"] == "kozlony_osszefoglalo" and "tetelek" not in tool["input_schema"]["required"]:
            out.pop("tetelek")
        return out

    monkeypatch.setattr(summarizer, "_call", fake_call)
    monkeypatch.setattr(push, "send", lambda t, b, url="/": state["pushes"].append((t, b, url)) or {})
    import app.main as main_mod
    monkeypatch.setattr(main_mod, "_startup_jobs", worker.run_once)  # háttérben futó extrák nélkül
    with db.conn() as c:
        c.executescript("DROP TABLE IF EXISTS issues; DROP TABLE IF EXISTS subscriptions;"
                        "DROP TABLE IF EXISTS promises;")
    db.init()
    promises.seed_if_empty()
    return state


def test_feed_parse():
    items = feed.parse(rss(("Magyar Közlöny", 187, "Fri, 04 Dec 2026 18:39:52")))
    assert items[0]["type"] == "Magyar Közlöny"
    assert items[0]["serial"] == 187 and items[0]["year"] == 2026
    assert items[0]["pdf_url"].endswith("/letoltes")
    assert items[0]["pub_date"].startswith("2026-12-04T18:39")


def test_first_run_backfills_without_notifying_then_notifies_new(env, monkeypatch):
    monkeypatch.setattr(worker.config, "WATCH_TYPES", ["Magyar Közlöny"])
    env["feed"] = rss(
        ("Magyar Közlöny", 187, "Fri, 04 Dec 2026 18:39:52"),
        ("Indokolások Tára", 103, "Fri, 04 Dec 2026 11:18:19"),
        ("Magyar Közlöny", 186, "Thu, 03 Dec 2026 18:00:00"),
        ("Magyar Közlöny", 185, "Wed, 02 Dec 2026 18:00:00"),
        ("Magyar Közlöny", 184, "Tue, 01 Dec 2026 18:00:00"),
    )
    r = worker.run_once()
    assert r == {"status": "ok", "new": 4, "processed": 3}  # csak MK, 3 backfill
    assert env["pushes"] == []  # első futáskor nincs értesítés
    done = [dict(x) for x in db.list_issues()]
    assert [d["serial"] for d in done] == [187, 186, 185]
    assert all(d["status"] == "done" and d["pages"] == 3 for d in done)

    # új szám jelenik meg -> feldolgozás + értesítés
    env["feed"] = rss(("Magyar Közlöny", 188, "Sat, 05 Dec 2026 09:00:00")) + b""
    r = worker.run_once()
    assert r["new"] == 1 and r["processed"] == 1
    assert len(env["pushes"]) == 1
    title, body, url = env["pushes"][0]
    assert title == "Magyar Közlöny 2026. évi 188. szám"
    assert body.startswith("⚠️ Lehetséges ellentmondás 1 kormányzati ígérettel")
    assert FAKE_SUMMARY["cimsor"] in body and url.startswith("/#/kozlony/")
    assert "• 512/2026. (XII. 4.) Korm. rendelet – A lakhatási támogatásról" in body

    # ismételt futás: semmi új, nincs dupla értesítés
    worker.run_once()
    assert len(env["pushes"]) == 1


def test_long_issue_uses_map_reduce(env, monkeypatch):
    monkeypatch.setattr(summarizer.config, "CHUNK_CHARS", 2000)
    monkeypatch.setattr(pdftext, "download", lambda url: make_pdf(pages=6))
    env["feed"] = rss(("Magyar Közlöny", 190, "Mon, 07 Dec 2026 18:00:00"))
    worker.run_once()
    assert env["calls"].count("kozlony_tetelek") >= 2
    assert [c for c in env["calls"] if c.startswith("kozlony")][-1] == "kozlony_osszefoglalo"
    it = db.row_to_dict(db.list_issues()[0])
    assert len(it["summary"]["tetelek"]) == 1  # duplikátumok összevonva


def test_error_is_recorded(env, monkeypatch):
    def boom(url):
        raise RuntimeError("letöltési hiba")
    monkeypatch.setattr(pdftext, "download", boom)
    env["feed"] = rss(("Magyar Közlöny", 191, "Mon, 07 Dec 2026 18:00:00"))
    worker.run_once()
    it = dict(db.list_issues()[0])
    assert it["status"] == "error" and "letöltési hiba" in it["error"]


def test_chunk_keeps_pages_intact():
    text = "\n\n".join(f"[{i}. oldal]\n" + "x" * 500 for i in range(1, 11))
    parts = summarizer.chunk(text, 1200)
    assert "".join(parts).count("oldal]") == 10
    assert all(p.startswith("[") for p in parts)


def test_api(env):
    from app.main import app
    env["feed"] = rss(("Magyar Közlöny", 187, "Fri, 04 Dec 2026 18:39:52"))
    import time
    with TestClient(app) as client:
        # az indításkori háttérellenőrzés befejezésének megvárása
        for _ in range(50):
            lst = client.get("/api/issues").json()
            if lst and lst[0]["status"] == "done":
                break
            time.sleep(0.1)
        assert lst and lst[0]["summary"]["cimsor"]
        one = client.get(f"/api/issues/{lst[0]['id']}").json()
        assert one["title"].startswith("Magyar Közlöny")
        assert client.get("/api/issues?q=lakhatás").json()
        assert client.get("/api/issues?q=nincsilyen").json() == []
        assert len(client.get("/api/push/key").json()["publicKey"]) > 80
        sub = {"endpoint": "https://push.example/abc", "keys": {"p256dh": "x", "auth": "y"}}
        assert client.post("/api/push/subscribe", json=sub).status_code == 200
        assert db.subscriptions()[0]["endpoint"] == sub["endpoint"]
        assert client.get("/").status_code == 200
        assert client.get("/sw.js").headers["content-type"].startswith("application/javascript")
        assert client.get("/manifest.webmanifest").status_code == 200
        assert client.get("/app.js").status_code == 200
        assert client.get("/api/status").json()["ai_configured"] is True


def test_notification_body_truncates():
    items = [{"azonosito": f"{i}/2026. Korm. határozat", "cim": "x" * 80} for i in range(100)]
    body = worker.notification_body({"cimsor": "Cím", "tetelek": items})
    assert len(body) < 2000 and body.startswith("Cím\n• 0/2026") and "és még" in body


def test_promise_check_stored_and_filtered(env):
    env["feed"] = rss(("Magyar Közlöny", 192, "Mon, 07 Dec 2026 18:00:00"))
    worker.run_once()
    it = db.row_to_dict(db.list_issues()[0])
    hits = it["promise_check"]["talalatok"]
    assert len(hits) == 1  # érvénytelen ígéret-azonosító kiszűrve
    h = hits[0]
    assert h["viszony"] == "ellentmond" and h["igeret"]["szoveg"] == "Nem lesznek megszorítások."
    assert h["tetel"]["azonosito"].startswith("512/2026.")
    assert "<eredeti_szoveg>" in env["verify_prompt"]
    assert env["calls"][-2:] == ["jeloltek", "osszevetes"]


def test_snippet_skips_table_of_contents():
    text = ("[1. oldal]\nTartalomjegyzék\n512/2026. (XII. 4.) Korm. rendelet A lakhatásról 7801\n\n"
            "[2. oldal]\nA Kormány 512/2026. (XII.4.) Korm. rendelete a lakhatásról. 1. § A támogatás összege csökken.")
    sn = promises.snippet(text, {"azonosito": "512/2026. (XII. 4.) Korm. rendelet"})
    assert "1. § A támogatás összege csökken" in sn and "Korm. rendelete" in sn
    law = "Tartalom: 2026. évi XC. törvény ...\n\n2026. évi XC. törvény a családokról 1. § szöveg"
    assert "1. § szöveg" in promises.snippet(law, {"azonosito": "2026. évi XC. törvény"})
    assert promises.snippet(text, {"azonosito": "777/2026. (XII. 9.) Korm. rendelet"}) == ""


def test_no_promises_no_ai_calls(env):
    for p in db.promises():
        db.update_promise(p["id"], {"aktiv": 0})
    res = promises.check("x", FAKE_SUMMARY, "szöveg")
    assert res["talalatok"] == [] and "jeloltek" not in env["calls"]


def test_promise_api(env):
    from app.main import app
    env["feed"] = rss(("Magyar Közlöny", 193, "Tue, 08 Dec 2026 18:00:00"))
    with TestClient(app) as client:
        assert len(client.get("/api/promises").json()) == len(promises.SEED)
        r = client.post("/api/promises", json={"szoveg": "Nem emeljük az áfát.", "ki": "Teszt", "kategoria": "adózás"})
        pid = r.json()["id"]
        assert client.post("/api/promises", json={"szoveg": "  "}).status_code == 400
        assert client.put(f"/api/promises/{pid}", json={"aktiv": 0}).status_code == 200
        assert [p for p in client.get("/api/promises").json() if p["id"] == pid][0]["aktiv"] == 0
        assert client.delete(f"/api/promises/{pid}").status_code == 200
        import time
        for _ in range(50):
            hits = client.get("/api/promise-hits").json()
            if hits:
                break
            time.sleep(0.1)
        assert hits and hits[0]["issue"]["title"].startswith("Magyar Közlöny")


# ---------- v3: szó szerinti idézetek, nyilatkozatok, állapot, naptár, megosztás ----------
from app import calendar_feed, quotes, share, statements, status, webtext  # noqa: E402

ARTICLE = """<html><head><meta property="og:title" content="Döntött a kormány">
<meta property="article:published_time" content="2026-12-02T10:00:00Z"></head><body><nav>Menü</nav>
<article><h1>Döntött a kormány</h1><p>A kormány jövőre létrehozza a Magyar New Deal Országfejlesztési Alapot,
amelynek első pályázatai 2027 tavaszán nyílnak meg.</p><p>A kabinet emellett áttekintette a hulladékgazdálkodási díjakat.</p>
<p>Nem lesznek megszorítások – mondta a szóvivő.</p></article><footer>Lábléc</footer></body></html>"""


def test_webtext_parse_and_verbatim():
    page = webtext.parse(ARTICLE)
    assert page["title"] == "Döntött a kormány" and page["published"].startswith("2026-12-02")
    assert "Menü" not in page["text"] and "Lábléc" not in page["text"]
    assert webtext.contains_verbatim(page["text"], "A kormány jövőre létrehozza a Magyar New Deal Országfejlesztési Alapot, amelynek első pályázatai 2027 tavaszán nyílnak meg.")
    assert webtext.contains_verbatim(page["text"], "„Nem lesznek megszorítások – mondta a szóvivő.”")
    assert not webtext.contains_verbatim(page["text"], "A kormány jövőre létrehozza az Országfejlesztési Alapot.")


def test_verify_promise_accepts_only_verbatim(env, monkeypatch):
    monkeypatch.setattr(webtext, "fetch", lambda url: webtext.parse(ARTICLE))
    answers = iter([
        {"talalt": True, "idezet": "Nem lesznek megszorítások."},           # betű szerint szerepel
        {"talalt": True, "idezet": "Semmiféle megszorítás nem lesz."},      # kitalált -> elutasítva
    ])
    monkeypatch.setattr(summarizer, "_call", lambda *a, **k: next(answers))
    p1 = db.add_promise({"szoveg": "Nincs megszorítás", "forras_url": "https://x/1"})
    p2 = db.add_promise({"szoveg": "Nincs megszorítás", "forras_url": "https://x/2"})
    assert quotes.verify_promise(p1)["ok"] is True
    assert db.get_promise(p1)["idezet_ellenorizve"] == 1
    r = quotes.verify_promise(p2)
    assert r["ok"] is False and "nem egyezik" in r["hiba"]
    assert db.get_promise(p2)["idezet_ellenorizve"] == 0


def test_statements_create_verified_suggestions(env, monkeypatch):
    home = '<html><body><a href="/hirek/dontott-a-kormany">x</a><a href="/hirek/dontott-a-kormany#a">dup</a><a href="/kormanyzat">k</a></body></html>'
    monkeypatch.setattr(webtext, "fetch", lambda url: webtext.parse(home if url.endswith(".hu/") else ARTICLE))
    monkeypatch.setattr(summarizer, "_call", lambda *a, **k: {"vallalasok": [
        {"idezet": "A kormány jövőre létrehozza a Magyar New Deal Országfejlesztési Alapot, amelynek első pályázatai 2027 tavaszán nyílnak meg.",
         "szoveg": "Országfejlesztési alap 2027-ben", "kategoria": "gazdaság", "hatarido": "2027-04-30"},
        {"idezet": "A kormány ingyenessé teszi a tömegközlekedést.", "szoveg": "Ingyenes BKV", "kategoria": "közlekedés"},
    ]})
    monkeypatch.setattr(statements.config, "STATEMENT_PAGES", ["https://kormany.hu/"])
    monkeypatch.setattr(statements.config, "STATEMENT_FEEDS", [])
    r = statements.run_once()
    assert r["new_articles"] == 1 and r["new_suggestions"] == 1   # a nem szó szerinti kiesett
    s = db.promises(allapot="javasolt")
    assert len(s) == 1 and s[0]["idezet_ellenorizve"] == 1 and s[0]["aktiv"] == 0
    assert s[0]["hatarido"] == "2027-04-30" and s[0]["forras_url"] == "https://kormany.hu/hirek/dontott-a-kormany"
    assert not any(p["szoveg"] == "Országfejlesztési alap 2027-ben" for p in db.promises(active_only=True))
    # ismételt futás: nincs duplikátum
    assert statements.run_once()["new_articles"] == 0


def test_status_rules():
    from datetime import date
    P = {"id": 1}
    ev = lambda v, b="közepes": {"viszony": v, "bizonyossag": b}
    assert status.compute(P, []) == "nincs még intézkedés"
    assert status.compute({**P, "hatarido": "2026-01-01"}, [], date(2026, 6, 1)) == "határidő lejárt"
    assert status.compute(P, [ev("teljesít")]) == "teljesült"
    assert status.compute(P, [ev("részben teljesít")]) == "részben teljesült"
    assert status.compute(P, [ev("ellentmond")]) == "ellentmondás"
    assert status.compute(P, [ev("teljesít"), ev("ellentmond")]) == "vegyes"
    assert status.compute(P, [ev("teljesít"), ev("ellentmond", "alacsony")]) == "teljesült"
    assert status.compute({**P, "kezi_allapot": "teljesült"}, [ev("ellentmond")]) == "teljesült"


def test_calendar_and_ics(env):
    env["feed"] = rss(("Magyar Közlöny", 194, "Tue, 08 Dec 2026 18:00:00"))
    s = dict(FAKE_SUMMARY, tetelek=[dict(FAKE_SUMMARY["tetelek"][0], hatalyba_datum="2026-12-09"),
                                     dict(FAKE_SUMMARY["tetelek"][0], azonosito="X", hatalyba_datum="rossz")])
    worker.run_once()
    iid = db.list_issues()[0]["id"]
    db.update(iid, summary_json=json.dumps(s, ensure_ascii=False))
    e = calendar_feed.entries()
    assert len(e) == 1 and e[0]["datum"] == "2026-12-09"
    ics = calendar_feed.ics("https://k.hu")
    assert "BEGIN:VEVENT" in ics and "DTSTART;VALUE=DATE:20261209" in ics and "\r\n" in ics
    assert all(len(l.encode()) <= 75 for l in ics.split("\r\n"))


def test_share_page_and_images(env):
    env["feed"] = rss(("Magyar Közlöny", 195, "Tue, 08 Dec 2026 18:00:00"))
    worker.run_once()
    iid = db.list_issues()[0]["id"]
    html, code = share.page("t", iid, 0, "https://k.hu")
    assert code == 200 and 'og:image" content="https://k.hu/og/t/' in html and "/#/kozlony/" in html
    for kind, idx in (("k", None), ("t", 0), ("h", 0)):
        p = share.image(kind, iid, idx)
        assert p and p.stat().st_size > 5000
    assert share.image("t", iid, 99) is None


def test_law_key_matches_indokolas():
    from app.main import law_key
    assert law_key("512/2026. (XII. 4.) Korm. rendelet") == law_key("A Kormány 512/2026. (XII.4.) Korm. rendelete")
    assert law_key("2026. évi XC. törvény") == law_key("2026. évi XC.  törvény")
    assert law_key("34/2026. (XII. 4.) AM rendelet") != law_key("34/2026. (XII. 4.) BM rendelet")


def test_explanations_inline_not_in_list(env):
    from app.main import issue as issue_api, issues as issues_api, types as types_api
    env["feed"] = rss(("Magyar Közlöny", 196, "Tue, 08 Dec 2026 18:00:00"))
    worker.run_once()
    mk = db.list_issues()[0]["id"]
    db.add_issue({"guid": "it1", "title": "Indokolások Tára 2026. évi 104. szám", "type": "Indokolások Tára",
                  "year": 2026, "serial": 104, "pub_date": "2026-12-08T10:00:00+01:00"}, status="done", notify=False)
    with db.conn() as c:
        it = c.execute("SELECT id FROM issues WHERE guid='it1'").fetchone()[0]
    db.update(it, summary_json=json.dumps({"cimsor": "x", "tetelek": [{"azonosito": "A Kormány 512/2026. (XII.4.) Korm. rendelete",
              "cim": "Indoklás", "leiras": "Mert a határidő túl rövid volt."}]}, ensure_ascii=False))
    assert [i["type"] for i in issues_api()] == ["Magyar Közlöny"]          # nincs külön a listán
    assert "Indokolások Tára" not in types_api()
    assert issues_api(type="Indokolások Tára")[0]["id"] == it              # célzottan elérhető
    law = issue_api(mk)["summary"]["tetelek"][0]
    assert law["indokolas"]["leiras"] == "Mert a határidő túl rövid volt."
    back = issue_api(it)["summary"]["tetelek"][0]
    assert back["jogszabaly"]["issue_id"] == mk
    assert "Indokolások Tára" not in worker.config.NOTIFY_TYPES


def test_api_key_from_ui(env, monkeypatch):
    from app import config
    from app.main import app
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "")
    config.API_KEY_FILE.unlink(missing_ok=True)
    monkeypatch.setattr(config, "ADMIN_TOKEN", "titok")
    with TestClient(app) as client:
        assert client.get("/api/status").json()["ai_configured"] is False
        assert client.post("/api/settings/api-key", json={"key": "nem-kulcs"}).status_code == 400
        good = "sk-ant-api03-" + "a" * 40
        assert client.post("/api/settings/api-key", json={"key": good}).status_code == 200  # első: token nélkül
        assert config.api_key() == good and oct(config.API_KEY_FILE.stat().st_mode)[-3:] == "600"
        assert client.get("/api/status").json()["ai_configured"] is True
        # csere már csak admin tokennel
        assert client.post("/api/settings/api-key", json={"key": good + "b"}).status_code == 401
        assert client.post("/api/settings/api-key", json={"key": good + "b"}, headers={"X-Admin-Token": "titok"}).status_code == 200
    config.API_KEY_FILE.unlink(missing_ok=True)


def test_errors_retried_after_api_key(env, monkeypatch):
    from app import config
    env["feed"] = rss(("Magyar Közlöny", 197, "Tue, 08 Dec 2026 18:00:00"))
    worker.check_feed()
    iid = db.list_issues()[0]["id"]
    db.update(iid, status="error", error="Nincs megadva a Claude API-kulcs (a felületen: 🔔 → Claude API-kulcs).")
    db.add_issue({"guid": "x2", "title": "Más hiba", "type": "Magyar Közlöny", "pub_date": "2026-12-01"}, status="error")
    assert db.reset_errors(contains="API-kulcs") == 1
    assert dict(db.get(iid))["status"] == "pending"
    worker.run_once()
    assert dict(db.get(iid))["status"] == "done"


class _Block:
    def __init__(self, type, **kw):
        self.type = type
        self.__dict__.update(kw)


class _FakeClient:
    """A valódi Anthropic klienst utánozza: tool_choice-ot nem fogad el."""
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []
        self.messages = self

    def create(self, **kw):
        assert "tool_choice" not in kw, "a modell nem támogatja a kényszerített tool_choice-ot"
        self.calls.append(kw)
        return type("Msg", (), {"content": self.replies.pop(0)})()


def test_call_without_forced_tool_choice(monkeypatch):
    tool = {"name": "t", "input_schema": {"type": "object"}}
    # 1) rendes eszközhívás
    fc = _FakeClient([[_Block("text", text="Rendben."), _Block("tool_use", name="t", input={"a": 1})]])
    monkeypatch.setattr(summarizer, "_client", lambda: fc)
    assert summarizer._call(tool, "x") == {"a": 1}
    assert "KIZÁRÓLAG" in fc.calls[0]["system"]
    # 2) szövegben adott JSON
    fc = _FakeClient([[_Block("text", text='Íme: {"b": 2}')]])
    monkeypatch.setattr(summarizer, "_client", lambda: fc)
    assert summarizer._call(tool, "x") == {"b": 2}
    # 3) első válasz használhatatlan -> újrakérés
    fc = _FakeClient([[_Block("text", text="nem tudom")], [_Block("tool_use", name="t", input={"c": 3})]])
    monkeypatch.setattr(summarizer, "_client", lambda: fc)
    assert summarizer._call(tool, "x") == {"c": 3} and len(fc.calls) == 2
