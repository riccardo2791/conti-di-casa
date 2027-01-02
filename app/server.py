"""Conti di casa - a shared household budget.

Minimal server: Python standard library + SQLite.
Environment variables:
  HOSTS     optional: other host names the app is opened with before the first account exists ("budget.example.com")
  SMTP_HOST, SMTP_PORT (587), SMTP_USER, SMTP_PASSWORD, SMTP_FROM   optional: email, if it is not set up in the app
  DATA_DIR  database folder (default /data)
  PORT      port (default 8080)
"""
import base64
import datetime as dt
import ipaddress
import json
import math
import os
import re
import secrets
import socket
import sqlite3
import sys
import tempfile
import threading
import time
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import copies
import demo
import drive
import exchange
import market
import personal
import phone
import portfolio
import users
import wealth
from export import export_xlsx
from ledger import account_balances, add_months, compute, days_in, quota, ym
from users import UserError

DEMO = {"1": "en"}.get(os.environ.get("DEMO", "").strip().lower(), os.environ.get("DEMO", "").strip().lower())      # it or en: made-up data, see demo.py
DATA = Path(tempfile.mkdtemp(prefix="conti-demo-") if DEMO else os.environ.get("DATA_DIR", "/data"))      # a demo never opens the real data
COOKIE = "conti-demo" if DEMO else "conti"           # browsers share cookies between ports of the same address
DB_PATH = DATA / "conti.db"
STATIC = Path(__file__).parent / "static"
PORT = int(os.environ.get("PORT", "8080"))
HOSTS = {h.strip().lower() for h in os.environ.get("HOSTS", "").split(",") if h.strip()}
LOCAL = (".local", ".lan", ".home", ".internal", ".home.arpa", ".fritz.box", ".ts.net")
LOCK = threading.Lock()
KEEP_BACKUPS = 14
KEEP_SAFETY = 10
MAX_COPY = 20_000_000        # bytes of a copy to restore
MAX_CONNECTIONS, MAX_PER_ADDRESS = 120, 60
SECONDS = 30                 # a request that takes longer is cut off
PUBLIC_FILES = {
    "/sw.js": "text/javascript; charset=utf-8",      # switches off the offline copy of version 2.3.0
    "/manifest.webmanifest": "application/manifest+json",
    "/icon.svg": "image/svg+xml",
    "/icon-192.png": "image/png",
    "/icon-512.png": "image/png",
    "/icon-maskable-512.png": "image/png",
    "/apple-touch-icon.png": "image/png",
    "/favicon-32.png": "image/png",
    "/favicon.ico": "image/png",
}
APP_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/i18n.js": ("i18n.js", "text/javascript; charset=utf-8"),
    "/login.js": ("login.js", "text/javascript; charset=utf-8"),
    "/wealth.js": ("wealth.js", "text/javascript; charset=utf-8"),
    "/personal.js": ("personal.js", "text/javascript; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/setup.js": ("setup.js", "text/javascript; charset=utf-8"),
}
VERSION = "2.13.0"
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
CREATE INDEX IF NOT EXISTS tx_date ON tx(date);
"""
CORE_TABLES = ("tx", "deposits", "extras", "transfers", "budgets", "categories", "fixed_amounts", "fixed", "terms", "people", "accounts", "settings")
TABLES = ("recurring", "fixed_targets", "moves", "fixed_accounts") + CORE_TABLES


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


def number(version):
    """2.8.1 -> 20801: written in the database, to know which version made it."""
    a, b, c = (int(x) for x in version.split("."))
    return a * 10000 + b * 100 + c


def before_update():
    """The first time a version opens a database made by another, newer or older, it keeps a copy as it was."""
    if not DB_PATH.exists():
        return
    with DB() as con:
        made = con.execute("PRAGMA user_version").fetchone()[0]
        used = con.execute("SELECT 1 FROM sqlite_master WHERE name='settings'").fetchone()
    if used and made != number(VERSION):
        safety_copy(f"before-v{VERSION}")


def init_db():
    DATA.mkdir(parents=True, exist_ok=True)
    with DB() as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(SCHEMA)
        con.executescript(users.SCHEMA)
        con.executescript(wealth.SCHEMA)
        con.executescript(portfolio.SCHEMA)
        con.executescript(phone.SCHEMA)
        con.executescript(exchange.SCHEMA)
        con.executescript(personal.SCHEMA)
        # before v2.8 and v2.12
        for table, column in (("wealth_values", "at REAL"), ("wealth_months", "other INTEGER NOT NULL DEFAULT 0"), ("wealth", "currency TEXT"),
                              ("holdings", "quoted TEXT"), ("ops", "fx REAL"), ("ops", "home INTEGER")):
            if column.split()[0] not in {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
        # databases created before v2
        if "password" not in {r["name"] for r in con.execute("PRAGMA table_info(people)")}:
            con.execute("ALTER TABLE people ADD COLUMN password TEXT")
        # before v2.1
        for table in ("tx", "deposits", "extras"):
            if "account" not in {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}:
                con.execute(f"ALTER TABLE {table} ADD COLUMN account INTEGER REFERENCES accounts ON DELETE SET NULL")
        for old, new in (("conto", "account"), ("credito", "credit"), ("debito", "debt")):
            con.execute("UPDATE accounts SET kind=? WHERE kind=?", (new, old))
        # before v2.5: one account for each person, with the password they already had
        if not con.execute("SELECT 1 FROM users").fetchone():
            locked = get(con, "access") == "password"
            for p in con.execute("SELECT name,password FROM people ORDER BY pos,id").fetchall():
                users.add_names(con, [p["name"]])
                if locked and p["password"]:
                    con.execute("UPDATE users SET password=?,status='active' WHERE name=?", (p["password"], p["name"]))
        con.execute("UPDATE people SET password=NULL")
        # before v2.6
        if "admin" not in {r["name"] for r in con.execute("PRAGMA table_info(users)")}:
            con.execute("ALTER TABLE users ADD COLUMN admin INTEGER NOT NULL DEFAULT 0")
        users.ensure_admin(con)
        con.execute(f"PRAGMA user_version={number(VERSION)}")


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


class Newer(UserError):
    pass


FILLED = [0.0]


def fill_demo(con):
    demo.fill(con, sys.modules[__name__], DEMO)
    con.commit()
    FILLED[0] = time.time()


def demo_keeper():
    """Back to the first data every night, or when somebody has filled it up."""
    day = today()
    while True:
        time.sleep(60)
        try:
            if today() != day or DB_PATH.stat().st_size > 20_000_000:
                with LOCK, DB() as con:
                    fill_demo(con)
                    con.execute("VACUUM")
                day = today()
        except Exception as e:
            print("DEMO ERROR", repr(e), flush=True)


def safety_copy(reason):
    if DEMO:
        return
    folder = DATA / "backup"
    folder.mkdir(exist_ok=True)
    backup(folder / f"{reason}-{time.strftime('%Y%m%d-%H%M%S')}.db")
    for old in sorted(folder.glob(f"{reason}-*.db"))[:-KEEP_SAFETY]:
        old.unlink()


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
            with LOCK, DB() as con:
                wealth.remember(con, today())
        except Exception as e:
            print("BACKUP ERROR", repr(e), flush=True)
        time.sleep(3600)


def clock():
    return dt.datetime.now()


def online(con):
    """Prices from the internet can be switched off by the administrator."""
    return not con.execute("SELECT 1 FROM server WHERE key='market_off'").fetchone()


WAIT = {}        # what has just failed is not tried again for an hour


def automatic():
    """What is due: repeated transfers, investments that reach their account, purchases at the price of the moment."""
    with LOCK, DB() as con:
        if get(con, "start") is None:
            return
        portfolio.run_transfers(con, today(), now())
        personal.run(con, today(), now())
        plans, base, web = portfolio.due(con, clock()), exchange.base(con), online(con)
    for p in plans:
        key = (p["id"], p["next"])
        if WAIT.get(key, 0) > time.time():
            continue
        quote, failed = None, not (p["symbol"] and web)
        if not failed:
            try:
                quote = market.price_at(p["symbol"], portfolio.moment(p), p["quoted"] or p["currency"] or base)
                failed = quote is None and clock() - portfolio.moment(p) > dt.timedelta(days=5)      # until then the exchange may be closed
            except UserError:
                failed = True
        with LOCK, DB() as con:
            if quote:
                if not portfolio.buy(con, p, quote, now(), today()):
                    WAIT[key] = time.time() + 3600
            elif failed:
                con.execute("UPDATE plans SET problem='price' WHERE id=? AND next=?", (p["id"], p["next"]))
                WAIT[key] = time.time() + 3600


def fetch_rates(wanted=None):
    """The exchange rates still missing for {currency: first day needed}, or for everything in use."""
    with DB() as con:
        if not online(con):
            return
        base, todo = exchange.base(con), exchange.missing(con, exchange.used(con) if wanted is None else wanted, today())
    found = exchange.ask(todo, base)
    if found:
        with LOCK, DB() as con:
            exchange.store(con, found, base)


def rates_wanted(user, path, b):
    """{currency: day} that a change to an investment account is about to need: asked for before the data are locked."""
    day = b.get("date") if isinstance(b.get("date"), str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", b["date"]) else today().isoformat()
    wanted = {c: day for c in (b.get("currency"), b.get("quoted")) if isinstance(c, str) and exchange.CODE.fullmatch(c)}
    m = re.fullmatch(r"/api/wealth/([0-9]{1,12})(?:/.*)?", path)
    if m:
        with DB() as con:
            w = con.execute(f"SELECT currency FROM wealth WHERE id=? AND {wealth.MINE}", (int(m.group(1)), user["id"])).fetchone()
            if w:
                wanted.update({c: day for c in (w["currency"], *(r["quoted"] for r in con.execute("SELECT quoted FROM holdings WHERE item=?", (int(m.group(1)),)))) if c})
            have = {c: exchange.series(con, c) for c in wanted}
        wanted = {c: d for c, d in wanted.items() if have[c] is not None and (not have[c][0] or have[c][0][0] > d)}      # a later update is for the scheduler
    return wanted


def refresh_prices(securities):
    """securities = [(holding, symbol, currency)]. Returns how many could not be updated."""
    found, missing = {}, 0
    for symbol, currency in sorted({x[1:] for x in securities}):
        try:
            found[symbol, currency] = market.latest(symbol, currency)
        except UserError:
            found[symbol, currency] = None
    with LOCK, DB() as con:
        for h, symbol, currency in securities:
            if not found[symbol, currency]:
                missing += 1
                continue
            w = con.execute("SELECT quoted,currency FROM holdings JOIN wealth ON wealth.id=item WHERE holdings.id=?", (h,)).fetchone()
            if w:
                day, price = found[symbol, currency]
                portfolio.set_price(con, h, day.isoformat(), round(price * (exchange.factor(con, w["quoted"], w["currency"], day.isoformat()) if w["quoted"] else 1), 6))
    return missing


def scheduler():
    """Every five minutes what is due, every six hours the prices."""
    prices = 0
    while True:
        try:
            automatic()
            if time.time() - prices > 6 * 3600:
                with DB() as con:
                    todo = portfolio.held(con, everyone=True) if online(con) else []
                fetch_rates()
                refresh_prices(todo)
                prices = time.time()
        except Exception as e:
            print("SCHEDULER ERROR", repr(e), flush=True)
        time.sleep(300)


def copy_to_download(path, me):
    """A copy without anything that lets someone in (passwords, emails, sessions, server settings) and without what the
    other accounts keep for themselves."""
    backup(path)
    con = sqlite3.connect(path)
    try:
        wealth.keep_only(con, me)
        con.commit()
        con.executescript("DELETE FROM sessions; DELETE FROM codes; DELETE FROM phones; DELETE FROM server; UPDATE users SET email=NULL,password=NULL,status='new',admin=0;")
        con.commit()
        con.execute("VACUUM")
    finally:
        con.close()


def full_copy():
    """Everything of everybody, accounts and passwords (scrambled) included: only for administrators.

    Sessions, codes and the settings of the server (email password, Google access) stay out: they are not needed to go back.
    """
    path = DATA / f".full-{threading.get_ident()}.db"
    try:
        backup(path)
        con = sqlite3.connect(path)
        try:
            con.executescript("DELETE FROM sessions; DELETE FROM codes; DELETE FROM phones; DELETE FROM server;")
            con.commit()
            con.execute("VACUUM")
        finally:
            con.close()
        return path.read_bytes()
    finally:
        path.unlink(missing_ok=True)


def copy_to_drive():
    """One copy on Google Drive now. The outcome is written down, good or bad."""
    with DB() as con:
        s = drive.load(con)
    if not s.get("refresh"):
        raise UserError("Google Drive is not connected")
    try:
        where = drive.upload(s, full_copy(), f"conti-completo-{clock().strftime('%Y-%m-%d-%H%M')}.db")
    except Exception as e:
        with LOCK, DB() as con:
            if drive.load(con).get("refresh") == s["refresh"]:
                drive.put(con, error="refused" if isinstance(e, drive.Refused) else "failed", retry=clock().timestamp() + 1800)
        raise
    with LOCK, DB() as con:
        if drive.load(con).get("refresh") == s["refresh"]:          # not disconnected meanwhile
            drive.put(con, last=clock().timestamp(), folder=where, error=None, retry=None)


def evening_copy():
    while True:
        try:
            with DB() as con:
                todo = drive.due(drive.load(con), clock())
            if todo:
                copy_to_drive()
        except Exception as e:
            print("DRIVE ERROR", repr(e), flush=True)
        time.sleep(60)


TICKETS = {}        # given after writing the password again: {ticket: (account, end)}


def ticket(con, user, password):
    """Full copies hold the data of everybody: an open phone is not enough to take them."""
    key = ("user", user["id"])
    users.slow_down(key)
    if not users.matches(password, con.execute("SELECT password FROM users WHERE id=?", (user["id"],)).fetchone()["password"]):
        users.failed(key)
        raise UserError("The password is wrong")
    for t in [t for t, (_, end) in TICKETS.items() if end < time.time()]:
        del TICKETS[t]
    t = secrets.token_urlsafe(24)
    TICKETS[t] = user["id"], time.time() + 300
    return t


def check_ticket(user, t):
    who, end = TICKETS.get(t or "", (None, 0))
    if who != user["id"] or end < time.time():
        raise UserError("Write your password again")


def server_copies():
    """The copies kept on the server, newest first."""
    found = []
    for f in (DATA / "backup").glob("*.db"):
        if re.fullmatch(r"[A-Za-z0-9._-]+", f.name):
            st = f.stat()
            found.append({"name": f.name, "size": st.st_size, "at": st.st_mtime})
    return sorted(found, key=lambda f: -f["at"])


def server_copy(name):
    if name not in {f["name"] for f in server_copies()}:
        raise UserError("This copy is no longer there: reload the page")
    return (DATA / "backup" / name).read_bytes()


def restore(data, me=None, full=False, newer=False):
    """Replaces the budget with a copy downloaded from the app. The accounts of this server stay as they are.

    full: a complete copy takes the place of everything, accounts included, whatever version made it.
    """
    tmp = DATA / f".restore-{threading.get_ident()}.db"
    try:
        tmp.write_bytes(data)
        found = copies.read(tmp)
        if full and not copies.has_accounts(found):
            raise UserError("This is not a full copy: it has no accounts with a password")
        if full and found["version"] > number(VERSION) and not newer:
            raise Newer("This copy was made by a newer version")
        safety_copy("before-restore")
        with DB() as con:
            con.execute("BEGIN IMMEDIATE")
            con.execute("PRAGMA defer_foreign_keys=ON")
            fresh = full or not users.anyone(con)
            kept = None if fresh else personal.set_aside(con)
            wipe(con)
            if full:
                con.execute("DELETE FROM wealth")
                con.execute("DELETE FROM wealth_months")
            if fresh:
                con.execute("DELETE FROM users")
            copies.write(con, found, fresh)
            copies.write_recurring(con, found)
            replaced = copies.write_wealth(con, found, None if fresh else me, today())
            if kept:
                personal.put_back(con, kept, me["id"] if replaced else None)
            if get(con, "start") is None:
                raise copies.Bad()
            json.dumps([state(con, None), wealth.report(con, me["id"] if me else None, today())])             # a copy that cannot be shown is not accepted
            con.commit()                             # here, so that a broken reference is caught too
    except UserError:
        raise
    except (sqlite3.Error, ValueError, TypeError, AttributeError, KeyError, IndexError, ArithmeticError, StopIteration):
        raise UserError("This file is not a copy made by this app")
    finally:
        tmp.unlink(missing_ok=True)
    init_db()


# ---------------------------------------------------------------- validation
def v_text(v, what="Name", required=True, n=80):
    s = "".join(c for c in " ".join(str(v or "").split()) if c.isprintable())[:n]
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
def local_host(h):
    """True for a home address. While there are no accounts this stops outside sites posing as this server (DNS rebinding)."""
    name = (urlsplit("//" + h).hostname or "").lower()
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return bool(name) and ("." not in name or name.endswith(LOCAL) or name in HOSTS)


# ---------------------------------------------------------------- first setup
def wipe(con):
    """Empties the budget. Accounts are not part of it, and the wealth keeps its movements."""
    con.execute("UPDATE ops SET extra=NULL")
    for t in TABLES:
        con.execute(f"DELETE FROM {t}")


def setup(con, b):
    """Creates the ledger from the guided setup. Returns the account created for who is doing it, if there was none."""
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
    for p in people:
        save_person(con, None, {**p, "from": start})
    # everything not set aside for a category is savings; what has already been charged this month has already left the accounts
    put(con, "savings", money - openings + charged)
    names = [r["name"] for r in con.execute("SELECT name FROM people")]
    me = None
    if not users.anyone(con):
        a = b.get("account")
        if not isinstance(a, dict):
            raise UserError("Invalid request")
        con.execute("DELETE FROM users")
        me, _ = users.register(con, a.get("name"), a.get("email"), a.get("password"))
    users.add_names(con, names)
    return me


def move_start(con, start):
    """Changes the first month of the ledger, keeping the amounts in force."""
    if not is_month(start) or start > add_months(ym(today()), 1) or start < add_months(ym(today()), -120):
        raise UserError("Invalid month")
    first = con.execute("SELECT MIN(d) m FROM (SELECT MIN(date) d FROM tx UNION ALL SELECT MIN(date) FROM deposits "
                        "UNION ALL SELECT MIN(date) FROM own_moves UNION ALL SELECT MIN(date) FROM extras UNION ALL SELECT MIN(date) FROM transfers UNION ALL SELECT MIN(date) FROM moves)").fetchone()["m"]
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
        if v_currency(b["currency"]) != exchange.base(con) and exchange.used(con):
            raise UserError("The currency cannot change: there are investments in other currencies")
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
    s.update({"me": user["name"] if user else "", "email": user["email"] or "" if user else "", "mail": users.mail_ready(con), "admin": bool(user and user["admin"]), "backup_problem": bool(user and user["admin"] and drive.problem(con)), "version": VERSION, "demo": bool(DEMO),
              "users": [{"id": u["id"], "name": u["name"], "status": u["status"], "admin": bool(u["admin"]), "email": u["email"] if u["status"] == "pending" else None}
                        for u in con.execute("SELECT * FROM users ORDER BY id")] if user else []})
    if s.get("empty"):
        return s
    a, b = f"{s['year']}-01-01", f"{s['year']}-12-31"
    for t in ("tx", "deposits", "extras", "transfers", "moves"):
        s[t] = [dict(r) for r in con.execute(f"SELECT * FROM {t} WHERE date BETWEEN ? AND ? ORDER BY date DESC,id DESC", (a, b))]
    personal.tie(con, user and user["id"], s["tx"], "tx")
    personal.tie(con, user and user["id"], s["deposits"], "deposit")
    s["own"] = personal.state(con, user["id"], user["name"], s["year"], today()) if user else None
    s["recurring"] = [dict(r) for r in con.execute("SELECT * FROM recurring ORDER BY next,id")]
    s["targets"] = [dict(r) for r in con.execute("SELECT id,name,currency FROM wealth WHERE owner IS NULL AND kind='investment' ORDER BY pos,id")]
    goes = {r["fixed"]: r["item"] for r in con.execute("SELECT fixed,item FROM fixed_targets")}
    for f in s["fixed"]:
        f["target"] = goes.get(f["id"])
    s["online"] = online(con)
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
    f = clean_entry(con, kind, b)
    if i is None:
        f.update(by_user=user, at=now())
        q = f"INSERT INTO {kind}({','.join(f)}) VALUES({','.join('?' * len(f))})"
        return con.execute(q, tuple(f.values())).lastrowid
    exists(con, kind, i)
    if kind in HALVES:
        personal.free(con, HALVES[kind], i)
    con.execute(f"UPDATE {kind} SET {','.join(k + '=?' for k in f)} WHERE id=?", (*f.values(), i))
    if kind == "extras":         # the other half of a payment into an investment account
        o = con.execute("SELECT id,kind FROM ops WHERE extra=?", (i,)).fetchone()
        if o and (f["amount"] > 0) != (o["kind"] == "deposit"):
            raise UserError("This one-off is a payment to or from an investment account: change it there")
        if o:
            con.execute("UPDATE ops SET date=?,amount=? WHERE id=?", (f["date"], abs(f["amount"]), o["id"]))
    return i


HALVES = {"deposits": "deposit", "tx": "tx"}


def side(con, user, v, cash=True):
    """(own account, shared account): "p12" is an item of one's own wealth, "s3" an account of the budget."""
    m = re.fullmatch(r"([ps])([0-9]{1,12})", v if isinstance(v, str) else "", re.ASCII)
    if not m:
        raise UserError("Missing: {what}", what="Account")
    i = int(m.group(2))
    if m.group(1) == "s":
        return None, exists(con, "accounts", i)
    w = wealth.find(con, user["id"], i)
    if w["owner"] is None or w["kind"] not in personal.ACCOUNTS or not cash and w["kind"] == "investment":
        raise UserError("Invalid request")
    return i, None


def save_personal(con, user, what, i, b):
    """A movement of one's own accounts, once (moves) or repeated (rules)."""
    me, kind = user["id"], b.get("kind")
    if what == "labels":
        return personal.save_label(con, me, i, v_text(b.get("name"), n=40))
    if kind not in personal.MOVES:
        raise UserError("Invalid request")
    f = dict.fromkeys(("src", "dst", "box_src", "box_dst", "person", "common", "label", "there"))
    f.update(kind=kind, amount=v_cents(b.get("amount"), zero=False, neg=kind in ("out", "common")), note=v_text(b.get("note"), "Note", False, 120), title=v_text(b.get("title"), "Note", False, 40))
    if kind != "in":
        f["src"], f["box_src"] = side(con, user, b.get("from"), cash=kind == "transfer")
    if kind in ("in", "transfer"):
        f["dst"], f["box_dst"] = side(con, user, b.get("to"), cash=kind == "transfer")
    if kind in ("in", "common") and (f["box_src"] or f["box_dst"]):
        raise UserError("Invalid request")
    if f["box_src"] and f["box_dst"]:
        raise UserError("Between two shared accounts use Movements, Shared")
    if f["src"] and f["src"] == f["dst"]:
        raise UserError("Choose two different accounts")
    if kind == "common":
        f["common"] = exists(con, "categories", b.get("common"))
    if kind == "common" or f["box_src"] or f["box_dst"]:
        f["person"] = exists(con, "people", b.get("person"))
    if kind == "out" and b.get("label") is not None:
        f["label"] = personal.mine(con, "own_labels", me, b["label"] if isinstance(b["label"], int) else 0)["id"]
    if b.get("there"):
        f["there"] = v_cents(b["there"], zero=False)
    every = v_int(b.get("every") or 0, 0, 12, "Repeats every")
    if what == "moves" and (i or not every):
        return personal.record(con, me, user["name"], f, v_date(con, b.get("date")), now(), i)
    if kind == "common" or not every:
        raise UserError("Invalid request")
    date = clean_day(b.get("date"), ahead=366)
    if date < max(get(con, "start") + "-01", (today() if i else today() - dt.timedelta(days=31)).isoformat()):
        raise UserError("The next date cannot be in the past")
    personal.save_rule(con, me, i, f, every, date)
    personal.run(con, today(), now())
    return None


def save_recurring(con, i, b, user):
    """A transfer between accounts that repeats: the first time on its date, then every so many months."""
    src, dst = exists(con, "accounts", b.get("src")), exists(con, "accounts", b.get("dst"))
    if src == dst:
        raise UserError("Choose two different accounts")
    amount, note = v_cents(b.get("amount"), zero=False), v_text(b.get("note"), "Note", False, 120)
    every = v_int(b.get("every"), 1, 12, "Repeats every")
    date = clean_day(b.get("date"), ahead=366)
    if date < max(get(con, "start") + "-01", (today() if i else today() - dt.timedelta(days=31)).isoformat()):
        raise UserError("The next date cannot be in the past")
    vals = (src, dst, amount, note, int(date[8:]), every, date)
    if i is None:
        i = con.execute("INSERT INTO recurring(src,dst,amount,note,day,every,next,by_user) VALUES(?,?,?,?,?,?,?,?)", (*vals, user)).lastrowid
    else:
        old = con.execute("SELECT * FROM recurring WHERE id=?", (exists(con, "recurring", i),)).fetchone()
        vals = (*vals[:4], old["day"] if old["next"] == date else vals[4], *vals[5:])       # the 31st stays the 31st after February
        con.execute("UPDATE recurring SET src=?,dst=?,amount=?,note=?,day=?,every=?,next=? WHERE id=?", (*vals, i))
    portfolio.run_transfers(con, today(), now())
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
        if vals[2] and b.get("target") is not None:
            portfolio.set_target(con, i, b["target"], today())
        return i
    exists(con, "fixed", i)
    if "account" in b:
        account = v_account(con, b["account"])
        old = con.execute("SELECT account FROM fixed_accounts WHERE fixed=? AND month<=? ORDER BY month DESC LIMIT 1", (i, month)).fetchone()
        if (old["account"] if old else None) != account:
            set_from(con, "fixed_accounts", "fixed", i, month, account)
    con.execute("UPDATE fixed SET name=?,day=?,invest=? WHERE id=?", (*vals, i))
    if "target" in b or not vals[2]:
        portfolio.set_target(con, i, b.get("target") if vals[2] else None, today())
    now = con.execute("SELECT amount FROM fixed_amounts WHERE fixed=? AND month<=? ORDER BY month DESC LIMIT 1", (i, month)).fetchone()
    if not now or now["amount"] != amount:
        (set_only if b.get("only") else set_from)(con, "fixed_amounts", "fixed", i, month, amount)
    return i


def clean_day(v, ahead=0, far=False):
    try:
        d = dt.date.fromisoformat(str(v or ""))
    except ValueError:
        raise UserError("Invalid date")
    if not 1970 <= d.year <= 2199:
        raise UserError("Invalid date")
    if d > today() + dt.timedelta(days=ahead) and not far:
        raise UserError("The date is in the future" if not ahead else "The date is too far ahead")
    return d.isoformat()


def save_person(con, i, b):
    month = v_month(con, b.get("from") or ym(today()))
    name = v_text(b.get("name"), n=40)
    if ":" in name or "@" in name:
        raise UserError("A name cannot contain : or @")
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


def clean_wealth(b):
    kind = b.get("kind")
    if kind not in wealth.KINDS or not isinstance(b.get("shared", False), bool):
        raise UserError("Invalid request")
    rate, payment = b.get("rate") or 0, v_cents(b.get("payment") or 0, "Instalment")
    if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not 0 <= rate <= 50:
        raise UserError("{what}: a number between {a} and {b} is needed", what="Interest rate in %", a=0, b=50)
    if kind not in ("mortgage", "debt"):
        rate = payment = 0
    fields = {"name": v_text(b.get("name")), "kind": kind, "shared": b.get("shared", False), "emergency": int(bool(b.get("emergency")) and kind in ("account", "deposit", "investment")),
              "day": v_int(b.get("day"), 1, 31, "Day it is charged") if payment else None,
              "until": clean_day(b["until"], far=True) if kind == "deposit" and b.get("until") else None, "note": v_text(b.get("note"), "Note", False, 120)}
    return fields, {"date": clean_day(b.get("date")), "amount": v_cents(b.get("amount"), "Value", neg=kind == "account"), "rate": rate, "payment": payment}


def save_wealth(con, user, i, b):
    f, v = clean_wealth(b)
    was = wealth.find(con, user["id"], i) if i else None
    f["currency"] = was["currency"] if was else exchange.code(b["currency"]) if f["kind"] == "investment" and b.get("currency") not in (None, exchange.base(con)) else None
    if f["currency"] and b.get("fx"):
        exchange.put(con, f["currency"], v["date"], v_real(b["fx"], "Exchange rate", 10**6))
    if not exchange.known(con, f["currency"]):
        raise UserError("The exchange rate is not available: write it by hand")
    return wealth.save(con, user["id"], i, f, v, now())


def v_real(v, what, top=10**9):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 < v <= top:
        raise UserError("{what}: it must be greater than zero", what=what)
    return round(float(v), 6)


def change_portfolio(con, method, item, what, i, b, user):
    """Everything inside an investment account. wealth.find() stops whoever may not touch it."""
    w = wealth.find(con, user["id"], item)
    if w["kind"] != "investment":
        raise UserError("Invalid request")
    if i and what == "ops":
        personal.free(con, "op", i)
    if method == "DELETE" and i:
        if what == "ops":
            return portfolio.delete_op(con, item, i)
        portfolio.child(con, what, item, i)
        con.execute(f"DELETE FROM {what} WHERE id=?", (i,))
        return None
    if what == "holdings":
        kind, symbol, isin = b.get("class"), str(b.get("symbol") or "").strip().upper(), str(b.get("isin") or "").strip().upper()
        if kind not in portfolio.CLASSES or symbol and not market.SYMBOL.fullmatch(symbol):
            raise UserError("Invalid request")
        if isin and not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", isin):
            raise UserError("The ISIN code has two letters and ten characters, for example IE00B4L5Y983")
        coupon = b.get("coupon") or None
        vals = [v_text(b.get("name")), isin, symbol, kind, int(bool(b.get("per100"))), clean_day(b["maturity"], far=True) if b.get("maturity") else None,
                v_real(coupon, "Coupon in %", 100) if coupon else None]
        own = w["currency"] or exchange.base(con)
        old = portfolio.child(con, "holdings", item, i) if i else None
        quoted = (exchange.code(b["quoted"]) if b["quoted"] != own else None) if b.get("quoted") else old and old["quoted"]
        if not exchange.known(con, quoted):
            raise UserError("The exchange rate is not available: try later")
        vals.append(quoted)
        if i is None:
            i = con.execute("INSERT INTO holdings(name,isin,symbol,class,per100,maturity,coupon,quoted,item) VALUES(?,?,?,?,?,?,?,?,?)", (*vals, item)).lastrowid
        else:
            if (old["per100"], old["quoted"]) != (vals[4], quoted) and con.execute("SELECT 1 FROM ops WHERE holding=? AND kind IN ('buy','sell','opening')", (i,)).fetchone():
                raise UserError("How it is quoted cannot change once there are movements: delete the security and add it again")
            con.execute("UPDATE holdings SET name=?,isin=?,symbol=?,class=?,per100=?,maturity=?,coupon=?,quoted=? WHERE id=?", (*vals, i))
        if b.get("price"):
            portfolio.set_price(con, i, today().isoformat(), round(v_real(b["price"], "Price") * (exchange.factor(con, quoted, w["currency"], today().isoformat()) if quoted else 1), 6))
        return i
    if what == "ops":
        kind = b.get("kind")
        if kind not in portfolio.KINDS:
            raise UserError("Invalid request")
        trade = kind in portfolio.TRADES
        f = {"kind": kind, "date": clean_day(b.get("date")), "holding": b.get("holding") if trade or kind == "income" else None, "note": v_text(b.get("note"), "Note", False, 120),
             "units": v_real(b.get("units"), "Units") if trade else None, "price": v_real(b.get("price"), "Price") if trade else None,
             "amount": 0 if trade else v_cents(b.get("amount"), zero=False), "fee": v_cents(b.get("fee") or 0, "Costs") if trade or kind == "income" else 0,
             "tax": v_cents(b.get("tax") or 0, "Taxes") if kind in ("sell", "income") else 0}
        if trade and f["holding"] is None:
            raise UserError("Choose a security")
        if trade:
            quoted = portfolio.holding(con, item, f["holding"])["quoted"]
            f["fx"] = (v_real(b["fx"], "Exchange rate", 10**6) if b.get("fx") else round(exchange.factor(con, quoted, w["currency"], f["date"]), 6)) if quoted else None
        elif w["currency"] and kind in ("deposit", "withdraw"):
            f["home"] = v_cents(b["home"], zero=False) if b.get("home") else max(1, round(f["amount"] * exchange.factor(con, w["currency"], None, f["date"])))
        old = portfolio.child(con, "ops", item, i) if i else None
        if old and old["extra"] and kind != old["kind"]:
            raise UserError("Invalid request")
        new = portfolio.save_op(con, item, i, f, now())
        box = b.get("account")
        if kind in ("deposit", "withdraw") and (box is not None or old and old["extra"]):        # the money comes from, or goes to, the budget
            if w["owner"] is not None:
                raise UserError("Only shared investment accounts can be paid from the budget")
            x = {"date": v_date(con, f["date"]), "amount": (f.get("home") or f["amount"]) * (1 if kind == "deposit" else -1)}
            if old and old["extra"]:
                con.execute("UPDATE extras SET date=?,amount=? WHERE id=?", (x["date"], x["amount"], old["extra"]))
            elif not old:
                e = con.execute("INSERT INTO extras(date,amount,note,by_user,at,account) VALUES(?,?,?,?,?,?)",
                                (x["date"], x["amount"], w["name"], user["name"], now(), v_account(con, box))).lastrowid
                con.execute("UPDATE ops SET extra=? WHERE id=?", (e, new))
        if b.get("plan") and not i:                          # a planned purchase written by hand
            portfolio.move_on(con, portfolio.child(con, "plans", item, b["plan"]))
        return new
    if i and b.get("skip") is True:
        return portfolio.move_on(con, portfolio.child(con, "plans", item, i))
    hour = str(b.get("time") or "")
    if not re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", hour):
        raise UserError("Invalid time")
    day = v_int(b.get("day"), 1, 31, "Day of the purchase")
    vals = (portfolio.holding(con, item, b.get("holding"))["id"], v_cents(b.get("amount"), zero=False), day, hour, v_cents(b.get("fee") or 0, "Costs"), int(bool(b.get("whole"))))
    nxt = portfolio.first_month(day, today())
    if nxt == ym(today()) and portfolio.on_day(nxt, day) == today() and hour <= clock().strftime("%H:%M"):
        nxt = add_months(nxt, 1)
    if i is None:
        return con.execute("INSERT INTO plans(holding,amount,day,time,fee,whole,next,item) VALUES(?,?,?,?,?,?,?,?)", (*vals, nxt, item)).lastrowid
    old = portfolio.child(con, "plans", item, i)
    con.execute("UPDATE plans SET holding=?,amount=?,day=?,time=?,fee=?,whole=?,next=?,problem=NULL WHERE id=?",
                (*vals, old["next"] if (old["day"], old["time"]) == (day, hour) else nxt, i))
    return i


def delete(con, kind, i):
    exists(con, kind, i)
    if kind in HALVES:
        personal.free(con, HALVES[kind], i)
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
        line = "%s %s" % (self.address_string(), fmt % args)
        print("".join(c if c.isprintable() else f"\\x{ord(c):02x}" for c in line), flush=True)

    cookie = None

    def user(self, con):
        """The account making the request, or None."""
        try:
            token = SimpleCookie(self.headers.get("Cookie", "")).get(COOKIE)
        except CookieError:
            token = None
        if token:
            u, renew = users.by_session(con, token.value)
            if u:
                if renew:
                    con.execute("UPDATE sessions SET seen=? WHERE token=?", (time.time(), users.digest(token.value)))
                    self.set_cookie(token.value)
                return u
        h = self.headers.get("Authorization", "")       # for scripts that use the API
        if h.startswith("Basic "):
            try:
                name, password = base64.b64decode(h[6:]).decode().split(":", 1)
                u = users.login(con, name, password)
            except ValueError:
                return None
            return u if u["status"] == "active" else None
        return None

    def set_cookie(self, token):
        secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
        age = users.SESSION_DAYS * 86400 if token else 0
        self.cookie = f"{COOKIE}={token}; Path=/; Max-Age={age}; HttpOnly; SameSite=Strict{secure}"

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
        if self.cookie:
            self.send_header("Set-Cookie", self.cookie)
            self.cookie = None
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    def fail(self, code, text, **params):
        self.send(code, {"error": text, "params": params})

    def raw_body(self, limit):
        n = (self.headers.get("Content-Length") or "0").strip()
        if not re.fullmatch(r"[0-9]{1,12}", n):          # a negative number would read without end
            raise UserError("Invalid request")
        if int(n) > limit:
            raise UserError("The file is too large")
        data = self.rfile.read(int(n))
        if len(data) < int(n):
            raise UserError("Invalid request")
        return data

    def body(self):
        try:
            b = json.loads(self.raw_body(200_000) or b"{}")
        except UserError:
            raise
        except (ValueError, RecursionError):
            b = None
        if not isinstance(b, dict):
            raise UserError("Invalid request")
        return b

    def route(self, method):
        url = urlsplit(self.path)
        path, q = url.path, {k: v[0] for k, v in parse_qs(url.query).items()}
        if path == "/healthz":
            return self.send(200, {"ok": True})
        # icons and manifest without sign-in: Android downloads them without credentials
        if method == "GET" and path in PUBLIC_FILES:
            f = STATIC / path.lstrip("/")
            return self.send(200, ctype=PUBLIC_FILES[path], raw=f.read_bytes(), cache=path != "/sw.js")
        if method == "GET" and path in APP_FILES:      # the interface holds no data
            name, ctype = APP_FILES[path]
            return self.send(200, ctype=ctype, raw=(STATIC / name).read_bytes())
        # another site open in the browser cannot change data using the saved sign-in
        origin = self.headers.get("Origin")
        if method != "GET" and (self.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none")
                                or origin and urlsplit(origin).netloc != self.headers.get("Host")):
            return self.fail(403, "Request from another site")
        door = method == "POST" and (path == "/api/demo" if DEMO else path in ("/api/login", "/api/claim", "/api/register", "/api/forgot", "/api/reset-password"))
        entry = self.body() if door else None            # read before taking the lock: a slow sender must not stop the others
        with LOCK, DB() as con:
            claimed, ready = users.anyone(con), get(con, "start") is not None
            if not claimed and not local_host(self.headers.get("Host", "")):
                return self.fail(403, "Unknown address: add it to the HOSTS variable")
            user = self.user(con)
            if door:
                return self.door(con, path, entry)
            first = not claimed and not ready            # an empty server: whoever arrives sets it up
            if user is None and not (first and path in ("/api/state", "/api/setup", "/api/restore")):
                return self.send(401, {"error": "Sign in", "params": {}, "mail": users.mail_ready(con), **({"demo": list(demo.NAMES)} if DEMO else {})})
        year = int(q["year"]) if re.fullmatch(r"[0-9]{4}", q.get("year", "")) else None
        if DEMO and (method != "GET" and path.startswith(demo.CLOSED) or path == "/api/admin/full-copy"):
            return self.fail(400, "Not available in the demo")
        if method == "GET":
            return self.route_get(path, q, year, user)
        if path.startswith("/api/admin/"):
            if not user["admin"]:
                return self.fail(403, "Only an administrator can do this")
            return self.administration(method, path, user, q)
        if method == "POST" and path == "/api/restore":
            self.server.allow(self.connection, 300)          # a slow phone may need a while
            data = self.raw_body(MAX_COPY)
            with LOCK:
                with DB() as con:
                    if get(con, "start") and q.get("replace") != "1":
                        raise UserError("There is already a ledger: confirm to replace it")
                restore(data, user)
            return self.send(200, {"ok": True})
        if (method, path) == ("POST", "/api/prices"):
            self.server.allow(self.connection, 200)
            with DB() as con:
                todo = portfolio.held(con, user["id"]) if online(con) else []
            fetch_rates()
            return self.send(200, {"ok": True, "missing": refresh_prices(todo), "asked": len(todo)})
        b = self.body()                                  # before the lock, as above
        if ready and method in ("POST", "PUT") and path.startswith("/api/wealth"):
            wanted = rates_wanted(user, path, b)
            if wanted:
                self.server.allow(self.connection, 120)
                fetch_rates(wanted)
        with LOCK, DB() as con:
            if method == "POST" and path == "/api/setup":
                if ready:
                    raise UserError("There is already a ledger: confirm to replace it")
                me = setup(con, b)
                if me:
                    self.set_cookie(users.open_session(con, me))
                return self.done(con)
            if method == "POST" and path == "/api/logout":
                if b.get("everywhere"):
                    con.execute("DELETE FROM sessions WHERE user=?", (user["id"],))
                else:
                    token = SimpleCookie(self.headers.get("Cookie", "")).get(COOKIE)
                    con.execute("DELETE FROM sessions WHERE token=?", (users.digest(token.value if token else ""),))
                self.set_cookie("")
                return self.done(con)
            if method == "PUT" and path == "/api/me":
                if users.change(con, user, b):
                    self.set_cookie(users.open_session(con, user["id"]))
                return self.done(con)
            m = re.fullmatch(r"/api/users/(\d+)", path)
            if m and method in ("PUT", "DELETE"):
                (users.approve if method == "PUT" else users.refuse)(con, int(m.group(1)))
                return self.done(con)
            if not ready:
                raise UserError("Complete the setup first")
            if method == "POST" and path == "/api/reset":
                if b.get("confirm") is not True:
                    raise UserError("Invalid request")
                safety_copy("before-reset")
                wipe(con)
                return self.done(con)
            m = re.fullmatch(r"/api/wealth/([0-9]{1,12})/(ops|holdings|plans)(?:/([0-9]{1,12}))?", path)
            if m and (method, m.group(3) is None) in (("POST", True), ("PUT", False), ("DELETE", False)):
                return self.done(con, id=change_portfolio(con, method, int(m.group(1)), m.group(2), m.group(3) and int(m.group(3)), b, user))
            m = re.fullmatch(r"/api/wealth(?:/([0-9]{1,12})(?:/([0-9]{4}-[0-9]{2}-[0-9]{2}))?)?", path)
            if m:
                i, day = m.group(1) and int(m.group(1)), m.group(2)
                if method == "DELETE" and i:
                    wealth.delete_value(con, user["id"], i, day) if day else wealth.delete(con, user["id"], i)
                    return self.done(con)
                if not day and (method, i is None) in (("POST", True), ("PUT", False)):
                    return self.done(con, id=save_wealth(con, user, i, b))
            if method == "PUT" and path == "/api/settings":
                save_settings(con, b)
                return self.done(con)
            m = re.fullmatch(r"/api/own/(moves|rules|labels)(?:/([0-9]{1,12}))?", path)
            if m and (method, m.group(2) is None) in (("POST", True), ("PUT", False), ("DELETE", False)) and (method, m.group(1)) != ("POST", "rules"):
                what, i = m.group(1), m.group(2) and int(m.group(2))
                if method != "DELETE":
                    return self.done(con, id=save_personal(con, user, what, i, b))
                if what == "rules":
                    personal.mine(con, "own_rules", user["id"], i)
                    con.execute("DELETE FROM own_rules WHERE id=?", (i,))
                    return self.done(con)
                return self.done(con, result=(personal.delete if what == "moves" else personal.delete_label)(con, user["id"], i))
            m = re.fullmatch(r"/api/recurring(?:/([0-9]{1,12}))?", path)
            if m and (method, m.group(1) is None) in (("POST", True), ("PUT", False), ("DELETE", False)):
                i = m.group(1) and int(m.group(1))
                if method == "DELETE":
                    con.execute("DELETE FROM recurring WHERE id=?", (exists(con, "recurring", i),))
                    return self.done(con)
                return self.done(con, id=save_recurring(con, i, b, user["name"]))
            m = re.fullmatch(r"/api/(tx|deposits|extras|transfers|moves|categories|fixed|people|accounts)(?:/(\d+))?", path)
            if m:
                kind, i = m.group(1), int(m.group(2)) if m.group(2) else None
                if method == "DELETE" and i:
                    return self.done(con, result=delete(con, kind, i))
                if (method, i is None) in (("POST", True), ("PUT", False)):
                    if kind in ("categories", "fixed", "people"):
                        r = {"categories": save_category, "fixed": save_fixed, "people": save_person}[kind](con, i, b)
                    elif kind == "accounts":
                        r = save_account(con, i, b, user["name"])
                    else:
                        r = save_entry(con, kind, i, b, user["name"])
                    return self.done(con, id=r)
        return self.fail(404, "Not found")

    def door(self, con, path, b):
        """What can be done without being signed in."""
        def enter(i):
            self.set_cookie(users.open_session(con, i))
            return self.done(con)

        if path == "/api/demo":
            if b.get("fresh") is True and time.time() - FILLED[0] > 5:
                fill_demo(con)
            return enter(users.find(con, demo.NAMES[1 if b.get("who") == 1 else 0])["id"])
        if path == "/api/login":
            u = users.login(con, b.get("who"), b.get("password"))
            if u["status"] == "active":
                return enter(u["id"])
            return self.done(con, **({"first": True, "name": u["name"]} if u["status"] == "new" else {"pending": True}))
        if path == "/api/claim":
            u = users.find(con, b.get("name"))
            if not u or u["status"] != "new":
                raise UserError("Item not found: reload the page")
            status = users.complete(con, u["id"], b.get("email"), b.get("password"))
            return enter(u["id"]) if status == "active" else self.done(con, pending=True)
        if path == "/api/register":
            i, status = users.register(con, b.get("name"), b.get("email"), b.get("password"))
            return enter(i) if status == "active" else self.done(con, pending=True)
        if path == "/api/forgot":
            users.forgot(con, b.get("who"), b.get("lang"))
            return self.done(con)
        return enter(users.reset(con, b.get("who"), b.get("code"), b.get("password")))

    def administration(self, method, path, user, q):
        if (method, path) == ("POST", "/api/admin/restore"):
            check_ticket(user, q.get("t"))
            self.server.allow(self.connection, 300)
            data = self.raw_body(MAX_COPY)
            if q.get("name"):
                data = server_copy(q["name"])
            with LOCK:
                restore(data, user, full=True, newer=q.get("newer") == "1")
            TICKETS.clear()
            return self.send(200, {"ok": True})
        if (method, path) == ("POST", "/api/admin/app"):
            check_ticket(user, q.get("t"))
            self.server.allow(self.connection, 300)
            data = self.raw_body(MAX_COPY)
            with LOCK, DB() as con:
                return self.done(con, version=phone.save(con, DATA, data)["version"])
        b = self.body()
        if method == "POST" and path.startswith("/api/admin/drive/"):       # these talk to Google: not while holding the lock
            self.server.allow(self.connection, 300)
            if path.endswith("/start"):
                with DB() as con:
                    old = drive.load(con)
                secret = b.get("secret") or (old.get("secret") if b.get("client") == old.get("client") else "")
                return self.send(200, drive.start(b.get("client"), secret))
            if path.endswith("/check"):
                got = drive.check()
                if got:
                    with LOCK, DB() as con:
                        drive.put(con, **got, last=None, error=None, retry=None, folder=None, since=clock().timestamp())
                return self.send(200, {"ok": True, "done": bool(got)})
            if path.endswith("/now"):
                copy_to_drive()
                return self.send(200, {"ok": True})
        if (method, path) == ("DELETE", "/api/admin/drive"):
            with LOCK, DB() as con:
                old = drive.load(con).get("refresh")
                drive.put(con, **dict.fromkeys(drive.load(con)))
            if old:
                drive.revoke(old)
            return self.send(200, {"ok": True})
        if (method, path) == ("POST", "/api/admin/mail-test"):       # sending takes time: not while holding the lock
            with DB() as con:
                ready, smtp = users.mail_ready(con), users.mail_settings(con)
            if not ready:
                raise UserError("Email is not set up on this server")
            if not user["email"]:
                raise UserError("Add your email")
            self.server.allow(self.connection, 120)
            try:
                users.send_mail(smtp, user["email"], *users.TEST.get(b.get("lang"), users.TEST["en"]))
            except Exception as e:
                print("EMAIL ERROR", repr(e), flush=True)
                raise users.why(e)
            return self.send(200, {"ok": True})
        with LOCK, DB() as con:
            if path == "/api/admin/mail" and method in ("PUT", "DELETE"):
                users.save_mail(con, b) if method == "PUT" else users.forget_mail(con)
                return self.done(con)
            if (method, path) == ("DELETE", "/api/admin/app"):
                phone.remove(con, DATA)
                return self.done(con)
            if (method, path) == ("PUT", "/api/admin/drive"):
                drive.save_time(con, b.get("time"))
                return self.done(con)
            if (method, path) == ("POST", "/api/admin/ticket"):
                return self.send(200, {"ticket": ticket(con, user, b.get("password"))})
            if (method, path) == ("PUT", "/api/admin/prices"):
                con.execute("DELETE FROM server WHERE key='market_off'")
                if b.get("on") is not True:
                    con.execute("INSERT INTO server VALUES('market_off','1')")
                return self.done(con)
            m = re.fullmatch(r"/api/admin/users/(\d+)", path)
            if m and method == "PUT":
                users.set_admin(con, int(m.group(1)), b.get("admin") is True)
                return self.done(con)
        return self.fail(404, "Not found")

    def route_get(self, path, q, year, user):
        if path == "/api/state":
            with DB() as con:
                return self.send(200, state(con, user, year))
        if path == "/api/app":                               # asked by the Android app, which says what it is in the headers
            with LOCK, DB() as con:
                phone.seen(con, user["id"], self.headers)
                a = phone.current(con)
                return self.done(con, app={k: a[k] for k in ("version", "code", "sha", "size")} if a and (DATA / phone.NAME).exists() else None)
        if path == "/api/app/file":
            with LOCK, DB() as con:
                if not (phone.current(con) and (DATA / phone.NAME).exists()):
                    return self.fail(404, "Not found")
            self.server.allow(self.connection, 300)
            return self.send(200, ctype="application/vnd.android.package-archive", raw=(DATA / phone.NAME).read_bytes(), filename="conti-di-casa.apk")
        if path == "/api/securities":
            text = " ".join(q.get("q", "").split())[:60]
            with DB() as con:
                currency, web = exchange.base(con), online(con)
                if re.fullmatch(r"[0-9]{1,12}", q.get("item", "")):
                    currency = wealth.find(con, user["id"], int(q["item"]))["currency"] or currency
            if not web:
                raise UserError("Prices from the internet are switched off")
            if len(text) < 2:
                raise UserError("Write an ISIN code, a name or a symbol")
            self.server.allow(self.connection, 150)
            return self.send(200, {"found": market.search(text, currency)})
        if path == "/api/wealth":
            with LOCK, DB() as con:
                wealth.remember(con, today())
                return self.send(200, wealth.report(con, user["id"], today()))
        if path.startswith("/api/admin/") and not user["admin"]:
            return self.fail(403, "Only an administrator can do this")
        if path == "/api/admin/mail":
            with DB() as con:
                return self.send(200, users.show_mail(con))
        if path == "/api/admin/copies":
            with DB() as con:
                return self.send(200, {"drive": drive.show(con), "copies": server_copies(), "app": phone.current(con), "phones": phone.phones(con)})
        if path == "/api/admin/full-copy":
            check_ticket(user, q.get("t"))
            self.server.allow(self.connection, 300)
            data = server_copy(q["name"]) if q.get("name") else full_copy()
            return self.send(200, ctype="application/octet-stream", raw=data, filename=q.get("name") or f"conti-completo-{clock().strftime('%Y-%m-%d-%H%M')}.db")
        if path == "/api/export.xlsx":
            with DB() as con:
                s = state(con, user, year)
            if s.get("empty"):
                raise UserError("Complete the setup first")
            return self.send(200, ctype=XLSX, raw=export_xlsx(s, q.get("lang")), filename=f"conti-di-casa-{s['year']}.xlsx")
        if path == "/api/backup":
            tmp = DATA / f".download-{threading.get_ident()}.db"
            try:
                copy_to_download(tmp, user["id"])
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
            self.fail(409 if isinstance(e, Newer) else 400, str(e), **e.params)
        except Exception as e:
            print("ERROR", repr(e), flush=True)
            self.fail(500, "Internal error")

    def do_GET(self): self.handle_method("GET")
    def do_POST(self): self.handle_method("POST")
    def do_PUT(self): self.handle_method("PUT")
    def do_DELETE(self): self.handle_method("DELETE")


class Server(ThreadingHTTPServer):
    """Limits how many connections there are and how long they last, so that nobody can use up the server."""
    request_queue_size = 64

    def __init__(self, *args):
        self.open, self.guard = {}, threading.Lock()       # connection: (address, when it is cut off)
        super().__init__(*args)

    def verify_request(self, request, client_address):
        with self.guard:
            same = sum(a == client_address[0] for a, _ in self.open.values())
            if len(self.open) >= MAX_CONNECTIONS or same >= MAX_PER_ADDRESS:
                return False
            self.open[request] = client_address[0], time.monotonic() + SECONDS
        return True

    def allow(self, request, seconds):
        with self.guard:
            if request in self.open:
                self.open[request] = self.open[request][0], time.monotonic() + seconds

    def shutdown_request(self, request):
        with self.guard:
            self.open.pop(request, None)
        super().shutdown_request(request)

    def service_actions(self):
        """Called twice a second."""
        with self.guard:
            for request in [r for r, (_, end) in self.open.items() if end < time.monotonic()]:
                try:
                    request.shutdown(socket.SHUT_RDWR)      # its thread wakes up and closes it
                except OSError:
                    pass

    def handle_error(self, request, client_address):
        e = sys.exc_info()[1]
        if not isinstance(e, OSError):                      # someone who hangs up is not an error
            print("CONNECTION ERROR", repr(e), flush=True)


if __name__ == "__main__":
    if DEMO not in ("", "it", "en"):
        sys.exit("DEMO must be it or en.")
    before_update()
    init_db()
    if len(sys.argv) == 3 and sys.argv[1] == "reset-code":      # docker exec conti python server.py reset-code NAME
        with DB() as db:
            account = users.find(db, sys.argv[2])
            if not account or account["status"] != "active":
                sys.exit("No active account with this name or email.")
            print(f"Code for {account['name']}, valid for 60 minutes: {users.new_code(db, account['id'], 60)}")
        sys.exit()
    if len(sys.argv) == 3 and sys.argv[1] == "make-admin":      # docker exec conti python server.py make-admin NAME
        with DB() as db:
            account = users.find(db, sys.argv[2])
            if not account or account["status"] != "active":
                sys.exit("No active account with this name or email.")
            users.set_admin(db, account["id"], True)
            print(f"{account['name']} is now an administrator.")
        sys.exit()
    if DEMO:
        demo.switch_on(DEMO)
        with LOCK, DB() as db:
            fill_demo(db)
        threading.Thread(target=demo_keeper, daemon=True).start()
    else:
        threading.Thread(target=daily_backup, daemon=True).start()
        threading.Thread(target=evening_copy, daemon=True).start()
    threading.Thread(target=scheduler, daemon=True).start()
    print(f"Conti di casa {VERSION} listening on :{PORT}", flush=True)
    Server(("0.0.0.0", PORT), H).serve_forever()
