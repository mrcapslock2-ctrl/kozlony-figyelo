"""Egyszerű SQLite tároló."""
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

from . import config

_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS issues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guid TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    type TEXT,
    year INTEGER,
    serial INTEGER,
    pub_date TEXT,
    view_url TEXT,
    pdf_url TEXT,
    pages INTEGER,
    status TEXT NOT NULL DEFAULT 'pending',   -- pending | processing | done | error | skipped
    error TEXT,
    summary_json TEXT,
    notify INTEGER NOT NULL DEFAULT 1,
    notified INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_issues_pub ON issues(pub_date DESC);
CREATE TABLE IF NOT EXISTS promises (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    szoveg TEXT NOT NULL,                 -- az ígéret / kijelentés
    kategoria TEXT,                       -- pl. adózás, családtámogatás
    tipus TEXT NOT NULL DEFAULT 'ígéret', -- ígéret | nyilatkozat
    ki TEXT,                              -- ki mondta (pl. Magyar Péter, Tisza-program)
    datum TEXT,                           -- mikor hangzott el
    forras_url TEXT,
    megjegyzes TEXT,
    aktiv INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS statements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT UNIQUE NOT NULL,
    title TEXT,
    source TEXT,
    published TEXT,
    status TEXT NOT NULL DEFAULT 'pending',  -- pending | done | error
    error TEXT,
    found INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS subscriptions (
    endpoint TEXT PRIMARY KEY,
    data TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def conn():
    with _lock:
        c = sqlite3.connect(config.DB_PATH)
        c.row_factory = sqlite3.Row
        try:
            yield c
            c.commit()
        finally:
            c.close()


def init():
    with conn() as c:
        c.executescript(SCHEMA)
        # régebbi adatbázisok bővítése
        cols = {r[1] for r in c.execute("PRAGMA table_info(issues)")}
        for col in ("fulltext TEXT", "promise_json TEXT"):
            if col.split()[0] not in cols:
                c.execute(f"ALTER TABLE issues ADD COLUMN {col}")
        pcols = {r[1] for r in c.execute("PRAGMA table_info(promises)")}
        for col in PROMISE_EXTRA_COLS:
            if col.split()[0] not in pcols:
                c.execute(f"ALTER TABLE promises ADD COLUMN {col}")
        # félbemaradt feldolgozások újrapróbálása indításkor
        c.execute("UPDATE issues SET status='pending' WHERE status='processing'")


def is_empty() -> bool:
    with conn() as c:
        return c.execute("SELECT COUNT(*) FROM issues").fetchone()[0] == 0


def known_guids() -> set[str]:
    with conn() as c:
        return {r[0] for r in c.execute("SELECT guid FROM issues")}


def add_issue(item: dict, status: str = "pending", notify: bool = True):
    with conn() as c:
        c.execute(
            """INSERT OR IGNORE INTO issues
               (guid,title,type,year,serial,pub_date,view_url,pdf_url,status,notify,created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (item["guid"], item["title"], item.get("type"), item.get("year"),
             item.get("serial"), item.get("pub_date"), item.get("view_url"),
             item.get("pdf_url"), status, 1 if notify else 0, now()),
        )


def reset_errors(contains: str | None = None) -> int:
    """Hibás állapotú számok újra sorba állítása (pl. ha közben megadták az API-kulcsot)."""
    sql = "UPDATE issues SET status='pending', error=NULL WHERE status='error'"
    args: tuple = ()
    if contains:
        sql += " AND error LIKE ?"
        args = (f"%{contains}%",)
    with conn() as c:
        return c.execute(sql, args).rowcount


def pending() -> list[sqlite3.Row]:
    with conn() as c:
        return c.execute(
            "SELECT * FROM issues WHERE status='pending' ORDER BY pub_date ASC"
        ).fetchall()


def update(issue_id: int, **fields):
    if not fields:
        return
    cols = ", ".join(f"{k}=?" for k in fields)
    with conn() as c:
        c.execute(f"UPDATE issues SET {cols} WHERE id=?", (*fields.values(), issue_id))


def get(issue_id: int):
    with conn() as c:
        return c.execute("SELECT * FROM issues WHERE id=?", (issue_id,)).fetchone()


LIST_COLS = ("id,guid,title,type,year,serial,pub_date,view_url,pdf_url,pages,status,error,"
             "summary_json,promise_json,notify,notified,created_at")


def list_issues(limit: int = 50, offset: int = 0, q: str = "", type_: str = "", exclude: list | None = None):
    sql = f"SELECT {LIST_COLS} FROM issues WHERE status != 'skipped'"
    args: list = []
    if type_:
        sql += " AND type=?"
        args.append(type_)
    elif exclude:
        sql += f" AND (type IS NULL OR type NOT IN ({','.join('?' * len(exclude))}))"
        args += list(exclude)
    if q:
        sql += " AND (title LIKE ? OR summary_json LIKE ?)"
        args += [f"%{q}%", f"%{q}%"]
    sql += " ORDER BY pub_date DESC, id DESC LIMIT ? OFFSET ?"
    args += [limit, offset]
    with conn() as c:
        return c.execute(sql, args).fetchall()


def row_to_dict(r) -> dict:
    d = dict(r)
    d.pop("fulltext", None)
    d["summary"] = json.loads(d.pop("summary_json")) if d.get("summary_json") else None
    pj = d.pop("promise_json", None)
    d["promise_check"] = json.loads(pj) if pj else None
    return d


def issues_with_promise_hits(limit: int = 100):
    with conn() as c:
        return c.execute(
            f"SELECT {LIST_COLS} FROM issues WHERE promise_json IS NOT NULL "
            "AND promise_json NOT LIKE '%\"talalatok\": []%' ORDER BY pub_date DESC LIMIT ?",
            (limit,),
        ).fetchall()


# --- ígéretek ---
PROMISE_EXTRA_COLS = (
    "idezet TEXT",                                   # szó szerinti idézet
    "idezet_ellenorizve INTEGER NOT NULL DEFAULT 0", # 1 = betű szerint megtalálható a forrásban
    "idezet_hiba TEXT",
    "hatarido TEXT",                                 # vállalt határidő (ÉÉÉÉ-HH-NN), ha van
    "allapot TEXT NOT NULL DEFAULT 'elfogadott'",    # javasolt | elfogadott | elvetett
    "kezi_allapot TEXT",                             # kézi felülbírálás
    "kezi_megjegyzes TEXT",
    "statement_id INTEGER",
)
PROMISE_FIELDS = ("szoveg", "kategoria", "tipus", "ki", "datum", "forras_url", "megjegyzes", "aktiv",
                  "idezet", "idezet_ellenorizve", "idezet_hiba", "hatarido", "allapot",
                  "kezi_allapot", "kezi_megjegyzes", "statement_id")


def promises(active_only: bool = False, allapot: str | None = "elfogadott") -> list[dict]:
    where = []
    if active_only:
        where.append("aktiv=1")
    if allapot:
        where.append(f"allapot='{allapot}'")
    sql = "SELECT * FROM promises" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY kategoria, id"
    with conn() as c:
        return [dict(r) for r in c.execute(sql)]


def get_promise(pid: int) -> dict | None:
    with conn() as c:
        r = c.execute("SELECT * FROM promises WHERE id=?", (pid,)).fetchone()
        return dict(r) if r else None


# --- nyilatkozatok (kormany.hu stb.) ---
def known_statement_urls() -> set[str]:
    with conn() as c:
        return {r[0] for r in c.execute("SELECT url FROM statements")}


def add_statement(st: dict):
    with conn() as c:
        c.execute("INSERT OR IGNORE INTO statements(url,title,source,published,created_at) VALUES (?,?,?,?,?)",
                  (st["url"], st.get("title"), st.get("source"), st.get("published"), now()))


def pending_statements(limit: int = 20) -> list[dict]:
    with conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM statements WHERE status='pending' ORDER BY id LIMIT ?", (limit,))]


def update_statement(sid: int, **fields):
    with conn() as c:
        c.execute(f"UPDATE statements SET {', '.join(f'{k}=?' for k in fields)} WHERE id=?",
                  (*fields.values(), sid))


def statements(limit: int = 50) -> list[dict]:
    with conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM statements ORDER BY published DESC, id DESC LIMIT ?", (limit,))]


def all_done_issues(fields: str = LIST_COLS) -> list:
    with conn() as c:
        return c.execute(f"SELECT {fields} FROM issues WHERE status='done' ORDER BY pub_date DESC").fetchall()


def add_promise(p: dict) -> int:
    data = {k: p.get(k) for k in PROMISE_FIELDS if p.get(k) is not None}
    data.setdefault("aktiv", 1)
    cols = ",".join(data) + ",created_at"
    with conn() as c:
        cur = c.execute(f"INSERT INTO promises ({cols}) VALUES ({','.join('?' * (len(data) + 1))})",
                        (*data.values(), now()))
        return cur.lastrowid


def update_promise(pid: int, p: dict):
    data = {k: p[k] for k in PROMISE_FIELDS if k in p}
    if data:
        with conn() as c:
            c.execute(f"UPDATE promises SET {', '.join(f'{k}=?' for k in data)} WHERE id=?",
                      (*data.values(), pid))


def delete_promise(pid: int):
    with conn() as c:
        c.execute("DELETE FROM promises WHERE id=?", (pid,))


def promises_empty() -> bool:
    with conn() as c:
        return c.execute("SELECT COUNT(*) FROM promises").fetchone()[0] == 0


# --- push feliratkozások ---
def add_subscription(sub: dict):
    with conn() as c:
        c.execute(
            "INSERT OR REPLACE INTO subscriptions(endpoint,data,created_at) VALUES (?,?,?)",
            (sub["endpoint"], json.dumps(sub), now()),
        )


def remove_subscription(endpoint: str):
    with conn() as c:
        c.execute("DELETE FROM subscriptions WHERE endpoint=?", (endpoint,))


def subscriptions() -> list[dict]:
    with conn() as c:
        return [json.loads(r[0]) for r in c.execute("SELECT data FROM subscriptions")]
