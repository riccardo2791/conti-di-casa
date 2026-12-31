"""Conti di casa - bilancio familiare condiviso.

Server minimale: solo libreria standard di Python + SQLite.
Variabili d'ambiente:
  USERS      "riccardo:password1,lavinia:password2" = accesso con password
             "riccardo,lavinia" (solo nomi)         = nessuna password: entra chiunque raggiunga la porta
  HOSTS      facoltativa, solo senza password: altri nomi con cui apri l'app (es. "conti.miodominio.it")
  DATA_DIR   cartella del database (default /data)
  PORT       porta (default 8080)
"""
import base64
import datetime as dt
import hmac
import ipaddress
import json
import os
import re
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import importa
import xlsx
from calcoli import add_months, compute, quota, ym

DATA = Path(os.environ.get("DATA_DIR", "/data"))
DB_PATH = DATA / "conti.db"
STATIC = Path(__file__).parent / "static"
PORT = int(os.environ.get("PORT", "8080"))
USERS = {}
for pair in os.environ.get("USERS", "").split(","):
    if pair.strip():
        u, sep, p = pair.partition(":")
        USERS[u.strip()] = p.strip() if sep else None
OPEN = bool(USERS) and all(p is None for p in USERS.values())
HOSTS = {h.strip().lower() for h in os.environ.get("HOSTS", "").split(",") if h.strip()}
LOCAL = (".local", ".lan", ".home", ".internal", ".home.arpa", ".fritz.box", ".ts.net")
LOCK = threading.Lock()
KEEP_BACKUPS = 14
PUBLIC_FILES = {
    "/manifest.webmanifest": "application/manifest+json",
    "/icon.svg": "image/svg+xml",
    "/icon-192.png": "image/png",
    "/icon-512.png": "image/png",
    "/icon-maskable-512.png": "image/png",
    "/apple-touch-icon.png": "image/png",
    "/favicon-32.png": "image/png",
    "/favicon.ico": "image/png",
}
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS categories(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, pos INTEGER DEFAULT 0, opening INTEGER DEFAULT 0,
  core INTEGER DEFAULT 0, fund INTEGER DEFAULT 0, archived INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS budgets(cat INTEGER REFERENCES categories ON DELETE CASCADE, month TEXT, amount INTEGER, PRIMARY KEY(cat,month));
CREATE TABLE IF NOT EXISTS fixed(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, day INTEGER NOT NULL, invest INTEGER DEFAULT 0, pos INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS fixed_amounts(fixed INTEGER REFERENCES fixed ON DELETE CASCADE, month TEXT, amount INTEGER, PRIMARY KEY(fixed,month));
CREATE TABLE IF NOT EXISTS people(id INTEGER PRIMARY KEY, name TEXT NOT NULL, pos INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS terms(
  person INTEGER REFERENCES people ON DELETE CASCADE, month TEXT, salary INTEGER, months INTEGER, share REAL,
  vouchers INTEGER, step INTEGER, doubles TEXT DEFAULT '', quota INTEGER, PRIMARY KEY(person,month));
CREATE TABLE IF NOT EXISTS tx(
  id INTEGER PRIMARY KEY, date TEXT NOT NULL, cat INTEGER NOT NULL REFERENCES categories, amount INTEGER NOT NULL,
  note TEXT DEFAULT '', by_user TEXT DEFAULT '', at REAL);
CREATE TABLE IF NOT EXISTS deposits(
  id INTEGER PRIMARY KEY, date TEXT NOT NULL, person INTEGER NOT NULL REFERENCES people, amount INTEGER NOT NULL,
  note TEXT DEFAULT '', by_user TEXT DEFAULT '', at REAL);
CREATE TABLE IF NOT EXISTS extras(
  id INTEGER PRIMARY KEY, date TEXT NOT NULL, amount INTEGER NOT NULL, note TEXT DEFAULT '', by_user TEXT DEFAULT '', at REAL);
CREATE TABLE IF NOT EXISTS transfers(
  id INTEGER PRIMARY KEY, date TEXT NOT NULL, src INTEGER NOT NULL REFERENCES categories, dst INTEGER NOT NULL REFERENCES categories,
  amount INTEGER NOT NULL, note TEXT DEFAULT '', by_user TEXT DEFAULT '', at REAL);
CREATE TABLE IF NOT EXISTS accounts(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, balance INTEGER DEFAULT 0, note TEXT DEFAULT '',
  pos INTEGER DEFAULT 0, by_user TEXT DEFAULT '', at REAL);
CREATE INDEX IF NOT EXISTS tx_date ON tx(date);
"""


# ---------------------------------------------------------------- database
class DB:
    """Connessione che conferma se va tutto bene, annulla in caso di errore e si chiude sempre."""

    def __enter__(self):
        self.con = sqlite3.connect(DB_PATH, timeout=10)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA foreign_keys=ON")
        return self.con

    def __exit__(self, exc, *_):
        if exc:
            self.con.rollback()
        else:
            self.con.commit()
        self.con.close()


def init_db():
    DATA.mkdir(parents=True, exist_ok=True)
    with DB() as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(SCHEMA)


def today():
    return dt.date.today()


def backup(path):
    src, dst = sqlite3.connect(DB_PATH), sqlite3.connect(path)
    try:
        src.backup(dst)
        dst.execute("PRAGMA journal_mode=DELETE")
    finally:
        dst.close()
        src.close()


def daily_backup():
    """Una copia coerente al giorno in /data/backup, ultime 14: è quella giusta da dare a restic."""
    folder = DATA / "backup"
    while True:
        try:
            folder.mkdir(exist_ok=True)
            f = folder / f"conti-{today().isoformat()}.db"
            if not f.exists():
                tmp = f.with_suffix(".tmp")
                tmp.unlink(missing_ok=True)
                backup(tmp)
                tmp.rename(f)
                for old in sorted(folder.glob("conti-????-??-??.db"))[:-KEEP_BACKUPS]:
                    old.unlink()
        except Exception as e:
            print("ERRORE backup", repr(e), flush=True)
        time.sleep(3600)


# ---------------------------------------------------------------- validazione
def v_text(v, what="nome", required=True, n=80):
    s = " ".join(str(v or "").split())[:n]
    if required and not s:
        raise ValueError(f"manca: {what}")
    return s


def v_cents(v, what="importo", zero=True, neg=False):
    if isinstance(v, bool) or not isinstance(v, int) or abs(v) > 10**10:
        raise ValueError(f"{what} non valido")
    if (v < 0 and not neg) or (v == 0 and not zero):
        raise ValueError(f"{what}: serve un valore maggiore di zero" if not neg else f"{what}: non può essere zero")
    return v


def v_int(v, a, b, what):
    if isinstance(v, bool) or not isinstance(v, int) or not a <= v <= b:
        raise ValueError(f"{what}: serve un numero intero tra {a} e {b}")
    return v


def v_month(con, v):
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", str(v or "")):
        raise ValueError("mese non valido")
    return max(v, get(con, "start"))


def v_date(con, v):
    try:
        d = dt.date.fromisoformat(str(v or ""))
    except ValueError:
        raise ValueError("data non valida")
    start = get(con, "start")
    if ym(d) < start:
        raise ValueError(f"la data è prima dell'inizio del bilancio ({start[5:]}/{start[:4]})")
    if d > max(today(), dt.date.fromisoformat(start + "-01")):
        raise ValueError("la data è nel futuro")
    return d.isoformat()


def get(con, key, default=None):
    r = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default


def put(con, key, value):
    con.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))


def exists(con, table, i):
    if isinstance(i, bool) or not isinstance(i, int) or not con.execute(f"SELECT 1 FROM {table} WHERE id=?", (i,)).fetchone():
        raise LookupError("voce non trovata: aggiorna la pagina")
    return i


def set_from(con, table, key, i, month, amount):
    """Nuovo importo da un mese in poi: i mesi precedenti non cambiano."""
    con.execute(f"DELETE FROM {table} WHERE {key}=? AND month>=?", (i, month))
    con.execute(f"INSERT INTO {table} VALUES(?,?,?)", (i, month, amount))


def set_only(con, table, key, i, month, amount):
    """Importo diverso solo per un mese."""
    nxt = add_months(month, 1)
    after = con.execute(f"SELECT amount FROM {table} WHERE {key}=? AND month<=? ORDER BY month DESC LIMIT 1", (i, nxt)).fetchone()
    con.execute(f"INSERT OR REPLACE INTO {table} VALUES(?,?,?)", (i, nxt, after["amount"] if after else 0))
    con.execute(f"INSERT OR REPLACE INTO {table} VALUES(?,?,?)", (i, month, amount))


# ---------------------------------------------------------------- caricamento iniziale
def load(con, d):
    for t in ("tx", "deposits", "extras", "transfers", "budgets", "categories", "fixed_amounts", "fixed", "terms", "people",
              "accounts", "settings"):
        con.execute(f"DELETE FROM {t}")
    start = d["start"]
    put(con, "start", start)
    put(con, "savings", d["savings"])
    put(con, "bonus", d["bonus"])
    put(con, "goal", 20)
    ids = []
    for i, c in enumerate(d["categories"]):
        low = c["name"].lower()
        cur = con.execute("INSERT INTO categories(name,pos,opening,core,fund) VALUES(?,?,?,?,?)",
                          (c["name"], i, c["opening"], int(low.startswith(("ristorant", "alimentar"))), int("vacanz" in low)))
        ids.append(cur.lastrowid)
        con.execute("INSERT INTO budgets VALUES(?,?,?)", (cur.lastrowid, start, c["budget"]))
    for i, f in enumerate(d["fixed"]):
        fid = con.execute("INSERT INTO fixed(name,day,invest,pos) VALUES(?,?,?,?)", (f["name"], f["day"], int(f["invest"]), i)).lastrowid
        last = None
        for k, a in enumerate(f["amounts"]):
            if a != last:
                con.execute("INSERT INTO fixed_amounts VALUES(?,?,?)", (fid, add_months(start, k), a))
            last = a
    who = {}
    for i, p in enumerate(d["people"]):
        who[p["name"]] = pid = con.execute("INSERT INTO people(name,pos) VALUES(?,?)", (p["name"], i)).lastrowid
        con.execute("INSERT INTO terms VALUES(?,?,?,?,?,?,?,?,?)", (pid, start, p["salary"], p["months"], p["share"], p["vouchers"],
                    p["step"], p["doubles"], quota(p["salary"], p["share"], p["vouchers"], p["step"])))
    now = time.time()
    for i, a in enumerate(d["accounts"]):
        con.execute("INSERT INTO accounts(name,kind,balance,pos,by_user,at) VALUES(?,?,?,?,?,?)",
                    (" ".join(w.title() if len(w) > 3 and w.isupper() else w for w in a["name"].split()), a["kind"], a["balance"], i, "foglio", now))
    # nel foglio c'è solo il mese: il giorno 1 è un segnaposto, l'interfaccia li raggruppa per mese
    for t in d["tx"]:
        con.execute("INSERT INTO tx(date,cat,amount,note,by_user,at) VALUES(?,?,?,?,?,?)",
                    (t["month"] + "-01", ids[t["cat"]], t["amount"], t["note"][:120], "foglio", now))
    for t in d["deposits"]:
        con.execute("INSERT INTO deposits(date,person,amount,note,by_user,at) VALUES(?,?,?,?,?,?)",
                    (t["month"] + "-01", who[t["person"]], t["amount"], t["note"][:120], "foglio", now))
    for t in d["extras"]:
        con.execute("INSERT INTO extras(date,amount,note,by_user,at) VALUES(?,?,?,?,?)",
                    (t["month"] + "-01", t["amount"], t["note"][:120], "foglio", now))
    return {"categorie": len(ids), "spese": len(d["tx"]), "versamenti": len(d["deposits"]), "conti": len(d["accounts"])}


# ---------------------------------------------------------------- stato ed esportazione
def state(con, user, year=None):
    s = compute(con, today(), year)
    s.update({"me": user, "users": list(USERS), "open": OPEN})
    if s.get("empty"):
        return s
    a, b = f"{s['year']}-01-01", f"{s['year']}-12-31"
    for t in ("tx", "deposits", "extras", "transfers"):
        s[t] = [dict(r) for r in con.execute(f"SELECT * FROM {t} WHERE date BETWEEN ? AND ? ORDER BY date DESC,id DESC", (a, b))]
    s["notes"] = [dict(r) for r in con.execute("SELECT note,cat,COUNT(*) n FROM tx WHERE note<>'' GROUP BY lower(note),cat ORDER BY n DESC LIMIT 300")]
    return s


def export_xlsx(con, year):
    s = state(con, "", year)
    if s.get("empty"):
        raise ValueError("non c'è ancora niente da esportare")
    mesi = ["Gen", "Feb", "Mar", "Apr", "Mag", "Giu", "Lug", "Ago", "Set", "Ott", "Nov", "Dic"]
    name = {c["id"]: c["name"] for c in s["cats"]}
    who = {p["id"]: p["name"] for p in s["people"]}
    e = lambda x: round(x / 100, 2)
    d = lambda x: f"{x[8:]}/{x[5:7]}/{x[:4]}"
    head = ["Categoria"] + mesi + ["Totale"]
    line = lambda n, v: [n] + [e(x) for x in v] + [e(sum(v))]
    b = s["balance"]
    return xlsx.write([
        ("Riepilogo", [["Voce", "Importo"], ["Totale conti", e(b["money"])], ["Risparmio", e(b["savings"])], ["Saldo totale", e(b["total"])],
                       ["Saldo senza ricorrenti", e(b["after_fixed"])], ["Saldo ad oggi", e(b["today"])], ["Da quadrare", e(b["check"])]]
         + [[a["name"], e(a["balance"])] for a in s["accounts"]]),
        ("Spese", [["Data", "Categoria", "Importo", "Descrizione", "Inserita da"]]
         + [[d(t["date"]), name[t["cat"]], e(t["amount"]), t["note"], t["by_user"]] for t in s["tx"]]),
        ("Spese per mese", [head] + [line(c["name"], c["year"]["spent"]) for c in s["cats"]]
         + [line(f["name"], f["year"]["paid"]) for f in s["fixed"]]),
        ("Budget per mese", [head] + [line(c["name"], c["year"]["budget"]) for c in s["cats"]]
         + [line(f["name"], f["year"]["plan"]) for f in s["fixed"]]),
        ("Residuo a fine mese", [["Categoria"] + mesi] + [[c["name"]] + [e(x) for x in c["year"]["left"]] for c in s["cats"]]),
        ("Versamenti", [["Data", "Chi", "Importo", "Descrizione"]] + [[d(t["date"]), who[t["person"]], e(t["amount"]), t["note"]] for t in s["deposits"]]),
        ("Spese straordinarie", [["Data", "Importo", "Descrizione"]] + [[d(t["date"]), e(t["amount"]), t["note"]] for t in s["extras"]]),
        ("Spostamenti", [["Data", "Da", "A", "Importo", "Nota"]] + [[d(t["date"]), name[t["src"]], name[t["dst"]], e(t["amount"]), t["note"]] for t in s["transfers"]]),
    ])


# ---------------------------------------------------------------- modifiche
def clean_entry(con, kind, b):
    f = {"date": v_date(con, b.get("date")), "note": v_text(b.get("note"), "nota", False, 120)}
    f["amount"] = v_cents(b.get("amount"), zero=False, neg=kind != "transfers")   # negativo = rimborso
    if kind == "tx":
        f["cat"] = exists(con, "categories", b.get("cat"))
    elif kind == "deposits":
        f["person"] = exists(con, "people", b.get("person"))
    elif kind == "transfers":
        f["src"], f["dst"] = exists(con, "categories", b.get("src")), exists(con, "categories", b.get("dst"))
        if f["src"] == f["dst"]:
            raise ValueError("scegli due categorie diverse")
    return f


def save_entry(con, kind, i, b, user):
    f = clean_entry(con, kind, b)
    if i is None:
        f.update(by_user=user, at=time.time())
        q = f"INSERT INTO {kind}({','.join(f)}) VALUES({','.join('?' * len(f))})"
        return con.execute(q, tuple(f.values())).lastrowid
    exists(con, kind, i)
    con.execute(f"UPDATE {kind} SET {','.join(k + '=?' for k in f)} WHERE id=?", (*f.values(), i))
    return i


def next_pos(con, t):
    return con.execute(f"SELECT COALESCE(MAX(pos),-1)+1 n FROM {t}").fetchone()["n"]


def save_category(con, i, b):
    month = v_month(con, b.get("from") or ym(today()))
    vals = (v_text(b.get("name")), int(bool(b.get("core"))), int(bool(b.get("fund"))))
    budget = v_cents(b.get("budget"), "budget")
    if i is None:
        i = con.execute("INSERT INTO categories(name,core,fund,pos) VALUES(?,?,?,?)", (*vals, next_pos(con, "categories"))).lastrowid
        con.execute("INSERT INTO budgets VALUES(?,?,?)", (i, month, budget))
        return i
    exists(con, "categories", i)
    con.execute("UPDATE categories SET name=?,core=?,fund=?,archived=0 WHERE id=?", (*vals, i))
    if "opening" in b:
        con.execute("UPDATE categories SET opening=? WHERE id=?", (v_cents(b["opening"], "residuo iniziale", neg=True), i))
    now = con.execute("SELECT amount FROM budgets WHERE cat=? AND month<=? ORDER BY month DESC LIMIT 1", (i, month)).fetchone()
    if not now or now["amount"] != budget:
        set_from(con, "budgets", "cat", i, month, budget)
    return i


def save_fixed(con, i, b):
    month = v_month(con, b.get("from") or ym(today()))
    vals = (v_text(b.get("name")), v_int(b.get("day"), 1, 31, "giorno di addebito"), int(bool(b.get("invest"))))
    amount = v_cents(b.get("amount"))
    if i is None:
        i = con.execute("INSERT INTO fixed(name,day,invest,pos) VALUES(?,?,?,?)", (*vals, next_pos(con, "fixed"))).lastrowid
        con.execute("INSERT INTO fixed_amounts VALUES(?,?,?)", (i, month, amount))
        return i
    exists(con, "fixed", i)
    con.execute("UPDATE fixed SET name=?,day=?,invest=? WHERE id=?", (*vals, i))
    now = con.execute("SELECT amount FROM fixed_amounts WHERE fixed=? AND month<=? ORDER BY month DESC LIMIT 1", (i, month)).fetchone()
    if not now or now["amount"] != amount:
        (set_only if b.get("only") else set_from)(con, "fixed_amounts", "fixed", i, month, amount)
    return i


def save_person(con, i, b):
    month = v_month(con, b.get("from") or ym(today()))
    name = v_text(b.get("name"))
    salary, vouchers = v_cents(b.get("salary"), "stipendio"), v_cents(b.get("vouchers", 0), "buoni pasto")
    n, step = v_int(b.get("months"), 1, 20, "mensilità"), v_int(b.get("step", 10000), 0, 100000, "arrotondamento")
    share = b.get("share")
    if isinstance(share, bool) or not isinstance(share, (int, float)) or not 0 <= share <= 100:
        raise ValueError("percentuale: serve un numero tra 0 e 100")
    doubles = ",".join(str(x) for x in sorted({v_int(x, 1, 12, "mese doppio") for x in b.get("doubles", [])}))
    if i is None:
        i = con.execute("INSERT INTO people(name,pos) VALUES(?,?)", (name, next_pos(con, "people"))).lastrowid
    else:
        exists(con, "people", i)
        con.execute("UPDATE people SET name=? WHERE id=?", (name, i))
        con.execute("DELETE FROM terms WHERE person=? AND month>=?", (i, month))
    con.execute("INSERT INTO terms VALUES(?,?,?,?,?,?,?,?,?)",
                (i, month, salary, n, share, vouchers, step, doubles, max(0, quota(salary, share, vouchers, step))))
    return i


def save_account(con, i, b, user):
    kind = b.get("kind")
    if kind not in ("conto", "credito", "debito"):
        raise ValueError("tipo di conto non valido")
    vals = (v_text(b.get("name")), kind, v_cents(b.get("balance"), "saldo", neg=True), v_text(b.get("note"), "nota", False, 120), user, time.time())
    if i is None:
        return con.execute("INSERT INTO accounts(name,kind,balance,note,by_user,at,pos) VALUES(?,?,?,?,?,?,?)", (*vals, next_pos(con, "accounts"))).lastrowid
    con.execute("UPDATE accounts SET name=?,kind=?,balance=?,note=?,by_user=?,at=? WHERE id=?", (*vals, exists(con, "accounts", i)))
    return i


def delete(con, kind, i):
    exists(con, kind, i)
    if kind == "categories":
        used = sum(con.execute(q, (i,)).fetchone()[0] for q in ("SELECT COUNT(*) FROM tx WHERE cat=?",
                   "SELECT COUNT(*) FROM transfers WHERE src=?", "SELECT COUNT(*) FROM transfers WHERE dst=?"))
        opening = con.execute("SELECT opening FROM categories WHERE id=?", (i,)).fetchone()[0]
        old = con.execute("SELECT COUNT(*) FROM budgets WHERE cat=? AND month<? AND amount>0", (i, ym(today()))).fetchone()[0]
        if used or opening or old:   # ha una storia: si archivia, il residuo resta visibile
            con.execute("UPDATE categories SET archived=1,core=0 WHERE id=?", (i,))
            set_from(con, "budgets", "cat", i, max(ym(today()), get(con, "start")), 0)
            return "archiviata"
    if kind == "fixed":
        m = max(ym(today()), get(con, "start"))
        if con.execute("SELECT 1 FROM fixed_amounts WHERE fixed=? AND month<? AND amount>0", (i, m)).fetchone():
            set_from(con, "fixed_amounts", "fixed", i, m, 0)
            return "terminata"
    if kind == "people" and con.execute("SELECT 1 FROM deposits WHERE person=?", (i,)).fetchone():
        raise ValueError("ha dei versamenti registrati: non si può eliminare")
    con.execute(f"DELETE FROM {kind} WHERE id=?", (i,))
    return "eliminata"


# ---------------------------------------------------------------- http
def local_host(h):
    """Vero se l'indirizzo è di casa. Senza password blocca i siti esterni che si fingono il server (DNS rebinding)."""
    name = (urlsplit("//" + h).hostname or "").lower()
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return bool(name) and ("." not in name or name.endswith(LOCAL) or name in HOSTS)


class H(BaseHTTPRequestHandler):
    server_version = "conti"
    sys_version = ""
    timeout = 60

    def log_message(self, fmt, *args):
        print("%s %s" % (self.address_string(), fmt % args), flush=True)

    def user(self):
        if OPEN:
            u = unquote(self.headers.get("X-Utente", ""))
            return u if u in USERS else ""
        h = self.headers.get("Authorization", "")
        if h.startswith("Basic "):
            try:
                u, p = base64.b64decode(h[6:]).decode().split(":", 1)
            except Exception:
                return None
            if u in USERS and hmac.compare_digest(USERS[u].encode(), p.encode()):
                return u
            time.sleep(1)   # rallenta chi prova password a caso
        return None

    def send(self, code, obj=None, ctype="application/json", raw=None, cache=False, filename=None):
        data = raw if raw is not None else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "public, max-age=86400" if cache else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        if ctype.startswith("text/html"):
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    def raw_body(self, limit):
        n = int(self.headers.get("Content-Length") or 0)
        if n > limit:
            self.close_connection = True
            raise ValueError("richiesta troppo grande")
        return self.rfile.read(n)

    def body(self):
        b = json.loads(self.raw_body(100_000) or b"{}")
        if not isinstance(b, dict):
            raise ValueError("richiesta non valida")
        return b

    def route(self, method):
        url = urlsplit(self.path)
        path, q = url.path, {k: v[0] for k, v in parse_qs(url.query).items()}
        if path == "/healthz":
            with DB() as con:
                con.execute("SELECT 1 FROM settings LIMIT 1")
            return self.send(200, {"ok": True})
        # icone e manifest senza login: Android li scarica senza credenziali
        if method == "GET" and path in PUBLIC_FILES:
            f = STATIC / path.lstrip("/")
            return self.send(200, ctype=PUBLIC_FILES[path], raw=f.read_bytes(), cache=True)
        if OPEN and not local_host(self.headers.get("Host", "")):
            return self.send(403, {"error": "indirizzo non riconosciuto: aggiungilo alla variabile HOSTS"})
        user = self.user()
        if user is None:
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="Conti di casa", charset="UTF-8"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        # un altro sito aperto nel browser non può modificare i dati usando il login salvato
        origin = self.headers.get("Origin")
        if method != "GET" and (self.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none")
                                or origin and urlsplit(origin).netloc != self.headers.get("Host")):
            return self.send(403, {"error": "richiesta da un altro sito"})
        year = int(q["year"]) if q.get("year", "").isdigit() else None
        if method == "GET":
            if path in ("/", "/index.html"):
                return self.send(200, ctype="text/html; charset=utf-8", raw=(STATIC / "index.html").read_bytes())
            if path == "/api/state":
                with DB() as con:
                    return self.send(200, state(con, user, year))
            if path == "/api/export.xlsx":
                with DB() as con:
                    data = export_xlsx(con, year)
                return self.send(200, ctype=XLSX, raw=data, filename=f"conti-di-casa-{year or today().year}.xlsx")
            if path == "/api/backup":
                tmp = DATA / f".scarica-{threading.get_ident()}.db"
                try:
                    backup(tmp)
                    data = tmp.read_bytes()
                finally:
                    tmp.unlink(missing_ok=True)
                return self.send(200, ctype="application/octet-stream", raw=data, filename=f"conti-{today().isoformat()}.db")
            return self.send(404, {"error": "non trovato"})
        payload = None
        if method == "POST" and path == "/api/import":
            payload = importa.parse(self.raw_body(15_000_000))
        with LOCK, DB() as con:
            empty = get(con, "start") is None
            if payload:
                if not empty:
                    if q.get("replace") != "1":
                        raise ValueError("ci sono già dei dati: conferma la sostituzione")
                    (DATA / "backup").mkdir(exist_ok=True)
                    backup(DATA / "backup" / f"prima-importazione-{time.strftime('%Y%m%d-%H%M%S')}.db")
                return self.send_after(con, 200, {"ok": True, "imported": load(con, payload)})
            if empty:
                raise ValueError("prima importa il foglio")
            m = re.fullmatch(r"/api/(tx|deposits|extras|transfers|categories|fixed|people|accounts)(?:/(\d+))?", path)
            if m:
                kind, i = m.group(1), int(m.group(2)) if m.group(2) else None
                if method == "DELETE" and i:
                    return self.send_after(con, 200, {"ok": True, "result": delete(con, kind, i)})
                if (method, i is None) in (("POST", True), ("PUT", False)):
                    b = self.body()
                    if kind == "categories":
                        r = save_category(con, i, b)
                    elif kind == "fixed":
                        r = save_fixed(con, i, b)
                    elif kind == "people":
                        r = save_person(con, i, b)
                    elif kind == "accounts":
                        r = save_account(con, i, b, user)
                    else:
                        r = save_entry(con, kind, i, b, user)
                    return self.send_after(con, 200, {"ok": True, "id": r})
            if method == "PUT" and path == "/api/settings":
                b = self.body()
                if "bonus" in b:
                    put(con, "bonus", v_cents(b["bonus"], "bonus"))
                if "savings" in b:
                    put(con, "savings", v_cents(b["savings"], "risparmio iniziale", neg=True))
                if "goal" in b:
                    put(con, "goal", v_int(b["goal"], 0, 100, "obiettivo"))
                return self.send_after(con, 200, {"ok": True})
        return self.send(404, {"error": "non trovato"})

    def send_after(self, con, code, obj):
        """Conferma il salvataggio prima di rispondere, così "salvato" vuol dire salvato."""
        con.commit()
        return self.send(code, obj)

    def handle_method(self, method):
        try:
            self.route(method)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        except (ValueError, LookupError, sqlite3.IntegrityError) as e:
            self.send(400, {"error": str(e)})
        except Exception as e:
            print("ERRORE", repr(e), flush=True)
            self.send(500, {"error": "errore interno"})

    def do_GET(self): self.handle_method("GET")
    def do_POST(self): self.handle_method("POST")
    def do_PUT(self): self.handle_method("PUT")
    def do_DELETE(self): self.handle_method("DELETE")


if __name__ == "__main__":
    if not USERS or (not OPEN and any(p in (None, "", "cambiami") for p in USERS.values())):
        sys.exit("Imposta USERS: riccardo:password,lavinia:password (password vere, per tutti) oppure solo i nomi, riccardo,lavinia, per entrare senza password.")
    init_db()
    threading.Thread(target=daily_backup, daemon=True).start()
    print(f"Conti di casa in ascolto su :{PORT} - utenti: {', '.join(USERS)} - {'SENZA PASSWORD' if OPEN else 'con password'}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
