"""Conti di casa - a shared household budget.

Minimal server: Python standard library + SQLite.
Environment variables:
  USERS     optional. "anna:password1,luca:password2" = sign-in managed here, not in the app
                      "anna,luca" (names only)        = no password: anyone who reaches the port gets in
                      empty                           = chosen during setup and editable in the app
  HOSTS     optional, only without passwords: extra host names the app is opened with ("budget.example.com")
  DATA_DIR  database folder (default /data)
  PORT      port (default 8080)
"""
import base64
import datetime as dt
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from export import export_xlsx
from ledger import account_balances, add_months, compute, days_in, quota, ym

DATA = Path(os.environ.get("DATA_DIR", "/data"))
DB_PATH = DATA / "conti.db"
STATIC = Path(__file__).parent / "static"
PORT = int(os.environ.get("PORT", "8080"))
USERS = {}
for pair in os.environ.get("USERS", "").split(","):
    if pair.strip():
        u, sep, p = pair.partition(":")
        USERS[u.strip()] = p.strip() if sep else None
HOSTS = {h.strip().lower() for h in os.environ.get("HOSTS", "").split(",") if h.strip()}
LOCAL = (".local", ".lan", ".home", ".internal", ".home.arpa", ".fritz.box", ".ts.net")
LOCK = threading.Lock()
KEEP_BACKUPS = 14
# The interface holds no data, so it is served without sign-in: the browser keeps a copy of it to open the app offline.
CODE_FILES = {
    "/index.html": "text/html; charset=utf-8",
    "/style.css": "text/css; charset=utf-8",
    "/i18n.js": "text/javascript; charset=utf-8",
    "/setup.js": "text/javascript; charset=utf-8",
    "/offline.js": "text/javascript; charset=utf-8",
    "/app.js": "text/javascript; charset=utf-8",
    "/sw.js": "text/javascript; charset=utf-8",
}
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
CSP = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS categories(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, pos INTEGER DEFAULT 0, opening INTEGER DEFAULT 0,
  core INTEGER DEFAULT 0, fund INTEGER DEFAULT 0, archived INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS budgets(cat INTEGER REFERENCES categories ON DELETE CASCADE, month TEXT, amount INTEGER, PRIMARY KEY(cat,month));
CREATE TABLE IF NOT EXISTS fixed(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, day INTEGER NOT NULL, invest INTEGER DEFAULT 0, pos INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS fixed_amounts(fixed INTEGER REFERENCES fixed ON DELETE CASCADE, month TEXT, amount INTEGER, PRIMARY KEY(fixed,month));
CREATE TABLE IF NOT EXISTS people(id INTEGER PRIMARY KEY, name TEXT NOT NULL, pos INTEGER DEFAULT 0, password TEXT);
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
CREATE TABLE IF NOT EXISTS fixed_accounts(fixed INTEGER REFERENCES fixed ON DELETE CASCADE, month TEXT, account INTEGER REFERENCES accounts ON DELETE SET NULL, PRIMARY KEY(fixed,month));
CREATE TABLE IF NOT EXISTS moves(
  id INTEGER PRIMARY KEY, date TEXT NOT NULL, src INTEGER REFERENCES accounts ON DELETE SET NULL, dst INTEGER REFERENCES accounts ON DELETE SET NULL,
  amount INTEGER NOT NULL, note TEXT DEFAULT '', by_user TEXT DEFAULT '', at REAL);
CREATE TABLE IF NOT EXISTS received(uid TEXT PRIMARY KEY, id INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS tx_date ON tx(date);
"""
CORE_TABLES = ("tx", "deposits", "extras", "transfers", "budgets", "categories", "fixed_amounts", "fixed", "terms", "people", "accounts", "settings")
TABLES = ("received", "moves", "fixed_accounts") + CORE_TABLES


class UserError(ValueError):
    """An error to show to the user. The interface translates the text and fills in the parameters."""

    def __init__(self, text, **params):
        super().__init__(text)
        self.params = params


# ---------------------------------------------------------------- database
class DB:
    """A connection that commits on success, rolls back on error and is always closed."""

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
        # databases created before v2
        if "password" not in {r["name"] for r in con.execute("PRAGMA table_info(people)")}:
            con.execute("ALTER TABLE people ADD COLUMN password TEXT")
        # before v2.1
        for table in ("tx", "deposits", "extras"):
            if "account" not in {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}:
                con.execute(f"ALTER TABLE {table} ADD COLUMN account INTEGER REFERENCES accounts ON DELETE SET NULL")
        for old, new in (("conto", "account"), ("credito", "credit"), ("debito", "debt")):
            con.execute("UPDATE accounts SET kind=? WHERE kind=?", (new, old))
        # before v2.3
        if get(con, "start") and not get(con, "ledger"):
            put(con, "ledger", secrets.token_hex(8))


def today():
    return dt.date.today()


def now():
    return time.time()


def backup(path):
    src, dst = sqlite3.connect(DB_PATH), sqlite3.connect(path)
    try:
        src.backup(dst)
        dst.execute("PRAGMA journal_mode=DELETE")
    finally:
        dst.close()
        src.close()


def safety_copy(reason):
    folder = DATA / "backup"
    folder.mkdir(exist_ok=True)
    backup(folder / f"{reason}-{time.strftime('%Y%m%d-%H%M%S')}.db")


def daily_backup():
    """One consistent copy a day in /data/backup, last 14 kept: the right thing to feed to a backup tool."""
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
            print("BACKUP ERROR", repr(e), flush=True)
        time.sleep(3600)


def restore(data):
    """Replaces the whole database with a copy downloaded from the app."""
    tmp = DATA / f".restore-{threading.get_ident()}.db"
    try:
        tmp.write_bytes(data)
        src = sqlite3.connect(tmp)
        try:
            kinds = {r[0]: r[1] for r in src.execute("SELECT name,type FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")}
            ok = src.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and set(CORE_TABLES) <= set(kinds) \
                and not {"trigger", "view"} & set(kinds.values()) and src.execute("SELECT 1 FROM settings WHERE key='start'").fetchone()
            if not ok:
                raise UserError("This file is not a copy made by this app")
            safety_copy("before-restore")
            dst = sqlite3.connect(DB_PATH, timeout=10)
            try:
                src.backup(dst)
            finally:
                dst.close()
        except sqlite3.DatabaseError:
            raise UserError("This file is not a copy made by this app")
        finally:
            src.close()
    finally:
        tmp.unlink(missing_ok=True)
    init_db()


# ---------------------------------------------------------------- validation
def v_text(v, what="Name", required=True, n=80):
    s = " ".join(str(v or "").split())[:n]
    if required and not s:
        raise UserError("Missing: {what}", what=what)
    return s


def v_cents(v, what="Amount", zero=True, neg=False):
    if isinstance(v, bool) or not isinstance(v, int) or abs(v) > 10**11:
        raise UserError("{what}: not a valid amount", what=what)
    if (v < 0 and not neg) or (v == 0 and not zero):
        raise UserError("{what}: it must be greater than zero" if not neg else "{what}: it cannot be zero", what=what)
    return v


def v_int(v, a, b, what):
    if isinstance(v, bool) or not isinstance(v, int) or not a <= v <= b:
        raise UserError("{what}: a whole number between {a} and {b} is needed", what=what, a=a, b=b)
    return v


def v_share(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 100:
        raise UserError("{what}: a number between {a} and {b} is needed", what="Share in %", a=0, b=100)
    return v


def v_list(v, n=60):
    if not isinstance(v, list) or len(v) > n or not all(isinstance(x, dict) for x in v):
        raise UserError("Invalid request")
    return v


def is_month(v):
    return bool(re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", str(v or "")))


def v_month(con, v):
    if not is_month(v):
        raise UserError("Invalid month")
    return max(v, get(con, "start"))


def v_date(con, v):
    try:
        d = dt.date.fromisoformat(str(v or ""))
    except ValueError:
        raise UserError("Invalid date")
    start = get(con, "start")
    if ym(d) < start:
        raise UserError("The date is before the ledger starts ({month})", month=start)
    if d > max(today(), dt.date.fromisoformat(start + "-01")):
        raise UserError("The date is in the future")
    return d.isoformat()


def v_currency(v):
    if not re.fullmatch(r"[A-Z]{3}", str(v or "")):
        raise UserError("Invalid currency")
    return v


def get(con, key, default=None):
    r = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default


def put(con, key, value):
    con.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))


def exists(con, table, i):
    if isinstance(i, bool) or not isinstance(i, int) or not con.execute(f"SELECT 1 FROM {table} WHERE id=?", (i,)).fetchone():
        raise UserError("Item not found: reload the page")
    return i


def v_account(con, i):
    """The account a movement goes through, or None when it must not touch any balance."""
    return None if i is None else exists(con, "accounts", i)


def next_pos(con, t):
    return con.execute(f"SELECT COALESCE(MAX(pos),-1)+1 n FROM {t}").fetchone()["n"]


# ---------------------------------------------------------------- access
VERIFIED = {}


def hash_password(p):
    if not isinstance(p, str) or not 6 <= len(p) <= 200:
        raise UserError("The password needs at least 6 characters")
    salt = secrets.token_bytes(16)
    return salt.hex() + ":" + hashlib.scrypt(p.encode(), salt=salt, n=2**14, r=8, p=1).hex()


def check_password(p, stored):
    key = hashlib.sha256(p.encode()).digest(), stored      # scrypt is slow on purpose: once per password is enough
    if key not in VERIFIED:
        salt, h = stored.split(":")
        ok = hmac.compare_digest(hashlib.scrypt(p.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex(), h)
        if not ok:
            return False
        if len(VERIFIED) > 100:
            VERIFIED.clear()
        VERIFIED[key] = True
    return True


def access(con):
    """(mode, {name: secret}, managed_by_environment); mode is "open" or "password"."""
    if USERS:
        return ("open" if all(p is None for p in USERS.values()) else "password"), USERS, True
    people = {r["name"]: r["password"] for r in con.execute("SELECT name,password FROM people ORDER BY pos,id")}
    return (get(con, "access", "open")), people, False


def set_access(con, b):
    if USERS:
        raise UserError("Access is managed by the USERS variable on the server")
    if b.get("mode") not in ("open", "password"):
        raise UserError("Invalid request")
    given = b.get("passwords") or {}
    for r in con.execute("SELECT id,name,password FROM people").fetchall():
        new = given.get(str(r["id"]))
        if new:
            con.execute("UPDATE people SET password=? WHERE id=?", (hash_password(new), r["id"]))
        elif b["mode"] == "password" and not r["password"]:
            raise UserError("Missing password: {name}", name=r["name"])
    put(con, "access", b["mode"])


def local_host(h):
    """True for a home address. Without passwords this stops outside sites posing as this server (DNS rebinding)."""
    name = (urlsplit("//" + h).hostname or "").lower()
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return bool(name) and ("." not in name or name.endswith(LOCAL) or name in HOSTS)


# ---------------------------------------------------------------- first setup
def wipe(con):
    for t in TABLES:
        con.execute(f"DELETE FROM {t}")


def setup(con, b):
    """Creates the ledger from the guided setup."""
    start = b.get("start")
    month = ym(today())
    if not is_month(start) or not month <= start <= add_months(month, 1):
        raise UserError("Invalid month")
    people, cats, fixed, accounts = (v_list(b.get(k)) for k in ("people", "categories", "fixed", "accounts"))
    if not people:
        raise UserError("Add at least one person")
    if not cats:
        raise UserError("Add at least one category")
    wipe(con)
    put(con, "ledger", secrets.token_hex(8))
    put(con, "start", start)
    put(con, "currency", v_currency(b.get("currency")))
    put(con, "goal", v_int(b.get("goal"), 0, 100, "Savings goal in %"))
    put(con, "bonus", v_cents(b.get("bonus", 0), "Other income per year"))
    openings = charged = money = 0
    for c in cats:
        i = save_category(con, None, {**c, "from": start})
        o = v_cents(c.get("opening", 0), "Already set aside", neg=True)
        con.execute("UPDATE categories SET opening=? WHERE id=?", (o, i))
        openings += o
    boxes = []
    for a in accounts:
        boxes.append(save_account(con, None, a, ""))
        money += -a["balance"] if a["kind"] == "debt" else a["balance"]
    payer = b.get("fixed_account")
    payer = boxes[v_int(payer, 0, len(boxes) - 1, "Paid from")] if payer is not None and boxes else None
    for f in fixed:
        save_fixed(con, None, {**f, "from": start, "account": payer})
        if start == month and today().day >= min(f["day"], days_in(month)):
            charged += f["amount"]
    ids = [save_person(con, None, {**p, "from": start}) for p in people]
    # everything not set aside for a category is savings; what has already been charged this month has already left the accounts
    put(con, "savings", money - openings + charged)
    if not USERS:
        mode = b.get("access", "open")
        set_access(con, {"mode": mode, "passwords": {str(i): p.get("password") for i, p in zip(ids, people)} if mode == "password" else {}})


def move_start(con, start):
    """Changes the first month of the ledger, keeping the amounts in force."""
    if not is_month(start) or start > add_months(ym(today()), 1) or start < add_months(ym(today()), -120):
        raise UserError("Invalid month")
    first = con.execute("SELECT MIN(d) m FROM (SELECT MIN(date) d FROM tx UNION ALL SELECT MIN(date) FROM deposits "
                        "UNION ALL SELECT MIN(date) FROM extras UNION ALL SELECT MIN(date) FROM transfers UNION ALL SELECT MIN(date) FROM moves)").fetchone()["m"]
    if first and start > first[:7]:
        raise UserError("There are movements before that month")
    for table, key in (("budgets", "cat"), ("fixed_amounts", "fixed"), ("terms", "person")):
        for i in [r[0] for r in con.execute(f"SELECT DISTINCT {key} FROM {table}")]:
            row = con.execute(f"SELECT MAX(month) FROM {table} WHERE {key}=? AND month<=?", (i, start)).fetchone()[0] \
                or con.execute(f"SELECT MIN(month) FROM {table} WHERE {key}=?", (i,)).fetchone()[0]
            con.execute(f"DELETE FROM {table} WHERE {key}=? AND month<?", (i, row))
            con.execute(f"UPDATE {table} SET month=? WHERE {key}=? AND month=?", (start, i, row))
    put(con, "start", start)


def save_settings(con, b):
    if "start" in b and b["start"] != get(con, "start"):
        move_start(con, b["start"])
    if "currency" in b:
        put(con, "currency", v_currency(b["currency"]))
    if "bonus" in b:
        put(con, "bonus", v_cents(b["bonus"], "Other income per year"))
    if "savings" in b:
        put(con, "savings", v_cents(b["savings"], "Starting savings", neg=True))
    if "goal" in b:
        put(con, "goal", v_int(b["goal"], 0, 100, "Savings goal in %"))
    if b.get("balance_now") is True:      # absorbs the current difference into the starting savings
        put(con, "savings", int(get(con, "savings", 0)) + compute(con, today())["balance"]["check"])


# ---------------------------------------------------------------- state
def state(con, user, year=None):
    s = compute(con, today(), year)
    mode, names, managed = access(con)
    s.update({"me": user, "users": list(names), "access": mode, "managed": managed, "ledger": get(con, "ledger")})
    if s.get("empty"):
        return s
    a, b = f"{s['year']}-01-01", f"{s['year']}-12-31"
    for t in ("tx", "deposits", "extras", "transfers", "moves"):
        s[t] = [dict(r) for r in con.execute(f"SELECT * FROM {t} WHERE date BETWEEN ? AND ? ORDER BY date DESC,id DESC", (a, b))]
    s["notes"] = [dict(r) for r in con.execute("SELECT note,cat,COUNT(*) n FROM tx WHERE note<>'' GROUP BY lower(note),cat ORDER BY n DESC LIMIT 300")]
    return s


# ---------------------------------------------------------------- changes
def set_from(con, table, key, i, month, amount):
    """New amount from a month onwards: earlier months do not change."""
    con.execute(f"DELETE FROM {table} WHERE {key}=? AND month>=?", (i, month))
    con.execute(f"INSERT INTO {table} VALUES(?,?,?)", (i, month, amount))


def set_only(con, table, key, i, month, amount):
    """Different amount for a single month."""
    nxt = add_months(month, 1)
    after = con.execute(f"SELECT amount FROM {table} WHERE {key}=? AND month<=? ORDER BY month DESC LIMIT 1", (i, nxt)).fetchone()
    con.execute(f"INSERT OR REPLACE INTO {table} VALUES(?,?,?)", (i, nxt, after["amount"] if after else 0))
    con.execute(f"INSERT OR REPLACE INTO {table} VALUES(?,?,?)", (i, month, amount))


def clean_entry(con, kind, b):
    f = {"date": v_date(con, b.get("date")), "note": v_text(b.get("note"), "Note", False, 120)}
    f["amount"] = v_cents(b.get("amount"), zero=False, neg=kind not in ("transfers", "moves"))   # negative = refund
    if kind != "transfers" and kind != "moves":
        f["account"] = v_account(con, b.get("account"))
    if kind == "tx":
        f["cat"] = exists(con, "categories", b.get("cat"))
    elif kind == "deposits":
        f["person"] = exists(con, "people", b.get("person"))
    elif kind == "transfers":
        f["src"], f["dst"] = exists(con, "categories", b.get("src")), exists(con, "categories", b.get("dst"))
        if f["src"] == f["dst"]:
            raise UserError("Choose two different categories")
    elif kind == "moves":
        f["src"], f["dst"] = exists(con, "accounts", b.get("src")), exists(con, "accounts", b.get("dst"))
        if f["src"] == f["dst"]:
            raise UserError("Choose two different accounts")
    return f


def save_entry(con, kind, i, b, user):
    uid = v_text(b.get("uid"), "uid", False, 64) if i is None else ""
    if uid:
        # the same entry can arrive twice, when the answer to the first attempt got lost on the way
        seen = con.execute("SELECT id FROM received WHERE uid=?", (uid,)).fetchone()
        if seen:
            return seen["id"]
        if b.get("ledger") and b["ledger"] != get(con, "ledger"):
            raise UserError("It belongs to a budget that has since been replaced")
    f = clean_entry(con, kind, b)
    if i is None:
        # an entry written offline counts from when it was written, not from when it arrived:
        # a balance checked in between already includes it
        written = b.get("written")
        written = written if isinstance(written, (int, float)) and not isinstance(written, bool) and written > 0 else now()
        f.update(by_user=user, at=min(written, now()))
        q = f"INSERT INTO {kind}({','.join(f)}) VALUES({','.join('?' * len(f))})"
        new = con.execute(q, tuple(f.values())).lastrowid
        if uid:
            con.execute("INSERT INTO received VALUES(?,?)", (uid, new))
        return new
    exists(con, kind, i)
    con.execute(f"UPDATE {kind} SET {','.join(k + '=?' for k in f)} WHERE id=?", (*f.values(), i))
    return i


def save_category(con, i, b):
    month = v_month(con, b.get("from") or ym(today()))
    vals = (v_text(b.get("name")), int(bool(b.get("core"))), int(bool(b.get("fund"))))
    budget = v_cents(b.get("budget"), "Budget")
    if i is None:
        i = con.execute("INSERT INTO categories(name,core,fund,pos) VALUES(?,?,?,?)", (*vals, next_pos(con, "categories"))).lastrowid
        con.execute("INSERT INTO budgets VALUES(?,?,?)", (i, month, budget))
        return i
    exists(con, "categories", i)
    con.execute("UPDATE categories SET name=?,core=?,fund=?,archived=0 WHERE id=?", (*vals, i))
    if "opening" in b:
        con.execute("UPDATE categories SET opening=? WHERE id=?", (v_cents(b["opening"], "Already set aside", neg=True), i))
    now = con.execute("SELECT amount FROM budgets WHERE cat=? AND month<=? ORDER BY month DESC LIMIT 1", (i, month)).fetchone()
    if not now or now["amount"] != budget:
        set_from(con, "budgets", "cat", i, month, budget)
    return i


def save_fixed(con, i, b):
    month = v_month(con, b.get("from") or ym(today()))
    vals = (v_text(b.get("name")), v_int(b.get("day"), 1, 31, "Day it is charged"), int(bool(b.get("invest"))))
    amount = v_cents(b.get("amount"))
    if i is None:
        i = con.execute("INSERT INTO fixed(name,day,invest,pos) VALUES(?,?,?,?)", (*vals, next_pos(con, "fixed"))).lastrowid
        con.execute("INSERT INTO fixed_amounts VALUES(?,?,?)", (i, month, amount))
        con.execute("INSERT INTO fixed_accounts VALUES(?,?,?)", (i, month, v_account(con, b.get("account"))))
        return i
    exists(con, "fixed", i)
    if "account" in b:
        account = v_account(con, b["account"])
        old = con.execute("SELECT account FROM fixed_accounts WHERE fixed=? AND month<=? ORDER BY month DESC LIMIT 1", (i, month)).fetchone()
        if (old["account"] if old else None) != account:
            set_from(con, "fixed_accounts", "fixed", i, month, account)
    con.execute("UPDATE fixed SET name=?,day=?,invest=? WHERE id=?", (*vals, i))
    now = con.execute("SELECT amount FROM fixed_amounts WHERE fixed=? AND month<=? ORDER BY month DESC LIMIT 1", (i, month)).fetchone()
    if not now or now["amount"] != amount:
        (set_only if b.get("only") else set_from)(con, "fixed_amounts", "fixed", i, month, amount)
    return i


def save_person(con, i, b):
    month = v_month(con, b.get("from") or ym(today()))
    name = v_text(b.get("name"), n=40)
    if ":" in name:
        raise UserError("A name cannot contain a colon")
    if any(r["name"].lower() == name.lower() and r["id"] != i for r in con.execute("SELECT id,name FROM people")):
        raise UserError("There is already someone called {name}", name=name)
    salary, vouchers = v_cents(b.get("salary"), "Net monthly salary"), v_cents(b.get("vouchers", 0), "Deduction")
    n, step = v_int(b.get("months", 12), 1, 20, "Salaries per year"), v_int(b.get("step", 0), 0, 100000, "Rounding")
    share = v_share(b.get("share", 100))
    doubles = b.get("doubles")
    if not isinstance(doubles, list):
        doubles = [12] if n == 13 else [6, 12] if n == 14 else []
    doubles = ",".join(str(x) for x in sorted({v_int(x, 1, 12, "Months with a double salary") for x in doubles}))
    if i is None:
        i = con.execute("INSERT INTO people(name,pos) VALUES(?,?)", (name, next_pos(con, "people"))).lastrowid
        if not USERS and get(con, "access") == "password":
            con.execute("UPDATE people SET password=? WHERE id=?", (hash_password(b.get("password") or ""), i))
    else:
        exists(con, "people", i)
        con.execute("UPDATE people SET name=? WHERE id=?", (name, i))
        con.execute("DELETE FROM terms WHERE person=? AND month>=?", (i, month))
    con.execute("INSERT INTO terms VALUES(?,?,?,?,?,?,?,?,?)",
                (i, month, salary, n, share, vouchers, step, doubles, max(0, quota(salary, share, vouchers, step))))
    return i


def save_account(con, i, b, user):
    kind = b.get("kind")
    if kind not in ("account", "credit", "debt"):
        raise UserError("Invalid request")
    vals = [v_text(b.get("name")), kind, v_cents(b.get("balance"), "Balance", neg=True), v_text(b.get("note"), "Note", False, 120), user, now()]
    if i is None:
        return con.execute("INSERT INTO accounts(name,kind,balance,note,by_user,at,pos) VALUES(?,?,?,?,?,?,?)", (*vals, next_pos(con, "accounts"))).lastrowid
    exists(con, "accounts", i)
    old = next(a for a in account_balances(con, today(), get(con, "start")) if a["id"] == i)
    if (old["balance"], old["kind"]) == (vals[2], kind) and (old["name"], old["note"]) != (vals[0], vals[3]):
        con.execute("UPDATE accounts SET name=?,note=? WHERE id=?", (vals[0], vals[3], i))      # just a new name: the balance keeps moving
        return i
    con.execute("UPDATE accounts SET name=?,kind=?,balance=?,note=?,by_user=?,at=? WHERE id=?", (*vals, i))
    return i


def delete(con, kind, i):
    exists(con, kind, i)
    if kind == "categories":
        used = sum(con.execute(q, (i,)).fetchone()[0] for q in ("SELECT COUNT(*) FROM tx WHERE cat=?",
                   "SELECT COUNT(*) FROM transfers WHERE src=?", "SELECT COUNT(*) FROM transfers WHERE dst=?"))
        opening = con.execute("SELECT opening FROM categories WHERE id=?", (i,)).fetchone()[0]
        old = con.execute("SELECT COUNT(*) FROM budgets WHERE cat=? AND month<? AND amount>0", (i, ym(today()))).fetchone()[0]
        if used or opening or old:   # it has a history: archive it, its leftover stays visible
            con.execute("UPDATE categories SET archived=1,core=0 WHERE id=?", (i,))
            set_from(con, "budgets", "cat", i, max(ym(today()), get(con, "start")), 0)
            return "archived"
    if kind == "fixed":
        m = max(ym(today()), get(con, "start"))
        if con.execute("SELECT 1 FROM fixed_amounts WHERE fixed=? AND month<? AND amount>0", (i, m)).fetchone():
            set_from(con, "fixed_amounts", "fixed", i, m, 0)
            return "ended"
    if kind == "people":
        if con.execute("SELECT 1 FROM deposits WHERE person=?", (i,)).fetchone():
            raise UserError("This person has deposits: set the salary to zero instead")
        if con.execute("SELECT COUNT(*) FROM people").fetchone()[0] == 1:
            raise UserError("Add at least one person")
    con.execute(f"DELETE FROM {kind} WHERE id=?", (i,))
    return "deleted"


# ---------------------------------------------------------------- http
class H(BaseHTTPRequestHandler):
    server_version = "conti"
    sys_version = ""
    timeout = 60

    def log_message(self, fmt, *args):
        print("%s %s" % (self.address_string(), fmt % args), flush=True)

    def user(self, mode, names):
        """Name of who is asking, "" if unknown without passwords, None if the sign-in is wrong."""
        if mode == "open":
            u = unquote(self.headers.get("X-User", ""))
            return u if u in names else ""
        h = self.headers.get("Authorization", "")
        if h.startswith("Basic "):
            try:
                u, p = base64.b64decode(h[6:]).decode().split(":", 1)
            except Exception:
                return None
            match = next((n for n in names if n.lower() == u.strip().lower()), None)
            if match and names[match]:
                if hmac.compare_digest(names[match].encode(), p.encode()) if USERS else check_password(p, names[match]):
                    return match
            time.sleep(1)   # slows down password guessing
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
            self.send_header("Content-Security-Policy", CSP)
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    def fail(self, code, text, **params):
        self.send(code, {"error": text, "params": params})

    def raw_body(self, limit):
        n = int(self.headers.get("Content-Length") or 0)
        if n > limit:
            self.close_connection = True
            raise UserError("The file is too large")
        return self.rfile.read(n)

    def body(self):
        try:
            b = json.loads(self.raw_body(200_000) or b"{}")
        except json.JSONDecodeError:
            b = None
        if not isinstance(b, dict):
            raise UserError("Invalid request")
        return b

    def route(self, method):
        url = urlsplit(self.path)
        path, q = url.path, {k: v[0] for k, v in parse_qs(url.query).items()}
        with DB() as con:
            mode, names, _ = access(con)
        if path == "/healthz":
            return self.send(200, {"ok": True})
        # icons and manifest without sign-in: Android downloads them without credentials
        if method == "GET" and path in CODE_FILES:
            return self.send(200, ctype=CODE_FILES[path], raw=(STATIC / path.lstrip("/")).read_bytes())
        if method == "GET" and path in PUBLIC_FILES:
            f = STATIC / path.lstrip("/")
            return self.send(200, ctype=PUBLIC_FILES[path], raw=f.read_bytes(), cache=True)
        if mode == "open" and not local_host(self.headers.get("Host", "")):
            return self.fail(403, "Unknown address: add it to the HOSTS variable")
        user = self.user(mode, names)
        if user is None:
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="Conti di casa", charset="UTF-8"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        # another site open in the browser cannot change data using the saved sign-in
        origin = self.headers.get("Origin")
        if method != "GET" and (self.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none")
                                or origin and urlsplit(origin).netloc != self.headers.get("Host")):
            return self.fail(403, "Request from another site")
        year = int(q["year"]) if q.get("year", "").isdigit() else None
        if method == "GET":
            return self.route_get(path, q, year, user)
        if method == "POST" and path == "/api/restore":
            data = self.raw_body(100_000_000)
            with LOCK:
                with DB() as con:
                    if get(con, "start") and q.get("replace") != "1":
                        raise UserError("There is already a ledger: confirm to replace it")
                restore(data)
            return self.send(200, {"ok": True})
        with LOCK, DB() as con:
            ready = get(con, "start") is not None
            if method == "POST" and path == "/api/setup":
                if ready:
                    raise UserError("There is already a ledger: confirm to replace it")
                setup(con, self.body())
                return self.done(con)
            if not ready:
                raise UserError("Complete the setup first")
            if method == "POST" and path == "/api/reset":
                if self.body().get("confirm") is not True:
                    raise UserError("Invalid request")
                safety_copy("before-reset")
                wipe(con)
                return self.done(con)
            if method == "PUT" and path == "/api/settings":
                save_settings(con, self.body())
                return self.done(con)
            if method == "PUT" and path == "/api/access":
                set_access(con, self.body())
                return self.done(con)
            m = re.fullmatch(r"/api/(tx|deposits|extras|transfers|moves|categories|fixed|people|accounts)(?:/(\d+))?", path)
            if m:
                kind, i = m.group(1), int(m.group(2)) if m.group(2) else None
                if method == "DELETE" and i:
                    return self.done(con, result=delete(con, kind, i))
                if (method, i is None) in (("POST", True), ("PUT", False)):
                    b = self.body()
                    if kind in ("categories", "fixed", "people"):
                        r = {"categories": save_category, "fixed": save_fixed, "people": save_person}[kind](con, i, b)
                    elif kind == "accounts":
                        r = save_account(con, i, b, user)
                    else:
                        r = save_entry(con, kind, i, b, user)
                    return self.done(con, id=r)
        return self.fail(404, "Not found")

    def route_get(self, path, q, year, user):
        if path == "/":
            return self.send(200, ctype=CODE_FILES["/index.html"], raw=(STATIC / "index.html").read_bytes())
        if path == "/api/state":
            with DB() as con:
                return self.send(200, state(con, user, year))
        if path == "/api/export.xlsx":
            with DB() as con:
                s = state(con, user, year)
            if s.get("empty"):
                raise UserError("Complete the setup first")
            return self.send(200, ctype=XLSX, raw=export_xlsx(s, q.get("lang")), filename=f"conti-di-casa-{s['year']}.xlsx")
        if path == "/api/backup":
            tmp = DATA / f".download-{threading.get_ident()}.db"
            try:
                backup(tmp)
                data = tmp.read_bytes()
            finally:
                tmp.unlink(missing_ok=True)
            return self.send(200, ctype="application/octet-stream", raw=data, filename=f"conti-{today().isoformat()}.db")
        return self.fail(404, "Not found")

    def done(self, con, **extra):
        """Commits before answering, so that "saved" means saved."""
        con.commit()
        return self.send(200, {"ok": True, **extra})

    def handle_method(self, method):
        try:
            self.route(method)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        except UserError as e:
            self.fail(400, str(e), **e.params)
        except Exception as e:
            print("ERROR", repr(e), flush=True)
            self.fail(500, "Internal error")

    def do_GET(self): self.handle_method("GET")
    def do_POST(self): self.handle_method("POST")
    def do_PUT(self): self.handle_method("PUT")
    def do_DELETE(self): self.handle_method("DELETE")


if __name__ == "__main__":
    secrets_ = list(USERS.values())
    if USERS and any(p is not None for p in secrets_) and any(p in (None, "", "changeme") for p in secrets_):
        sys.exit("USERS: give everyone a real password (anna:secret1,luca:secret2), write names only (anna,luca) for no password, "
                 "or leave it empty to choose during setup.")
    init_db()
    threading.Thread(target=daily_backup, daemon=True).start()
    print(f"Conti di casa listening on :{PORT}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
