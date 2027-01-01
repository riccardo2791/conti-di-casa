"""Accounts: sign-in, sessions, new accounts, forgotten passwords.

An account is "new" (a name without a password: it is asked at the first sign-in), "pending" (waiting for someone
who is already in to confirm it) or "active". The very first account to be completed is active straight away.
Passwords and codes are never stored or sent by email: the database holds only what is needed to check them.
"""
import hashlib
import hmac
import os
import re
import secrets
import smtplib
import ssl
import threading
import time
from email.message import EmailMessage

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE UNIQUE, email TEXT COLLATE NOCASE UNIQUE, password TEXT,
  status TEXT NOT NULL DEFAULT 'new', created REAL);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user INTEGER NOT NULL REFERENCES users ON DELETE CASCADE, seen REAL NOT NULL);
CREATE TABLE IF NOT EXISTS codes(user INTEGER PRIMARY KEY REFERENCES users ON DELETE CASCADE, hash TEXT NOT NULL, expires REAL NOT NULL,
  tries INTEGER DEFAULT 0, sent REAL NOT NULL);
"""
SESSION_DAYS = 90
CODE_MINUTES = 15
MAX_PENDING = 5
SMTP = {k: os.environ.get("SMTP_" + k.upper(), "").strip() for k in ("host", "port", "user", "password", "from")}
FAILED, LOCK = {}, threading.Lock()


class UserError(ValueError):
    """An error to show to the user. The interface translates the text and fills in the parameters."""

    def __init__(self, text, **params):
        super().__init__(text)
        self.params = params


# ---------------------------------------------------------------- passwords
def hash_password(p):
    if not isinstance(p, str) or not 8 <= len(p) <= 200:
        raise UserError("The password needs at least 8 characters")
    salt = secrets.token_bytes(16)
    return salt.hex() + ":" + hashlib.scrypt(p.encode(), salt=salt, n=2**14, r=8, p=1).hex()


NOBODY = hash_password(secrets.token_hex(8))      # checked when the name does not exist, so that the answer takes the same time


def matches(p, stored):
    salt, h = (stored or NOBODY).split(":")
    same = hmac.compare_digest(hashlib.scrypt(str(p).encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex(), h)
    return same and bool(stored)


def slow_down(key, limit=10, minutes=15):
    """Too many wrong attempts on the same name: wait."""
    with LOCK:
        recent = [x for x in FAILED.get(key, []) if x > time.time() - minutes * 60]
        FAILED[key] = recent
        if len(FAILED) > 1000:
            FAILED.clear()
        if len(recent) >= limit:
            raise UserError("Too many attempts: try again in {n} minutes", n=minutes)


def failed(key):
    with LOCK:
        FAILED.setdefault(key, []).append(time.time())


# ---------------------------------------------------------------- accounts
def v_name(v):
    s = " ".join(str(v or "").split())[:40]
    if not s:
        raise UserError("Missing: {what}", what="Name")
    if ":" in s or "@" in s:
        raise UserError("A name cannot contain : or @")
    return s


def v_email(con, v, i=None):
    s = str(v or "").strip()
    if len(s) > 200 or not re.fullmatch(r"[^@\s<>,;:\"]+@[^@\s<>,;:\"]+\.[^@\s<>,;:\"]+", s) or not s.isascii():
        raise UserError("This email address is not valid")
    if con.execute("SELECT 1 FROM users WHERE email=? AND id IS NOT ?", (s, i)).fetchone():
        raise UserError("This email address is already in use")
    return s


def find(con, who):
    who = " ".join(str(who or "").split())
    return con.execute("SELECT * FROM users WHERE email=?" if "@" in who else "SELECT * FROM users WHERE name=?", (who,)).fetchone()


def anyone(con):
    return con.execute("SELECT 1 FROM users WHERE status='active'").fetchone() is not None


def add_names(con, names):
    """Accounts without a password for people who do not have one."""
    for n in names:
        con.execute("INSERT OR IGNORE INTO users(name,created) VALUES(?,?)", (n, time.time()))


def login(con, who, password):
    """The account if name and password are right. Raises otherwise."""
    key = str(who or "").strip().lower()
    slow_down(key)
    u = find(con, who)
    if u and u["status"] == "new":
        return u
    if not matches(password, u["password"] if u else None):
        failed(key)
        raise UserError("Wrong name or password")
    return u


def complete(con, i, email, password):
    """Email and password of an account that did not have them."""
    status = "pending" if anyone(con) else "active"
    con.execute("UPDATE users SET email=?,password=?,status=? WHERE id=?", (v_email(con, email, i), hash_password(password), status, i))
    return status


def register(con, name, email, password):
    name = v_name(name)
    u = find(con, name)
    if u and u["status"] != "new":
        raise UserError("There is already someone called {name}", name=name)
    if anyone(con) and con.execute("SELECT COUNT(*) FROM users WHERE status='pending'").fetchone()[0] >= MAX_PENDING:
        raise UserError("There are already too many requests waiting")
    i = u["id"] if u else con.execute("INSERT INTO users(name,created) VALUES(?,?)", (name, time.time())).lastrowid
    return i, complete(con, i, email, password)


def approve(con, i):
    if not con.execute("UPDATE users SET status='active' WHERE id=? AND status='pending'", (i,)).rowcount:
        raise UserError("Item not found: reload the page")


def refuse(con, i):
    """Removes a request. The name of someone in the budget goes back to waiting for its first sign-in."""
    u = con.execute("SELECT * FROM users WHERE id=? AND status<>'active'", (i,)).fetchone()
    if not u:
        raise UserError("Item not found: reload the page")
    if u["status"] == "pending" and con.execute("SELECT 1 FROM people WHERE name=? COLLATE NOCASE", (u["name"],)).fetchone():
        con.execute("UPDATE users SET status='new',email=NULL,password=NULL WHERE id=?", (i,))
    else:
        con.execute("DELETE FROM users WHERE id=?", (i,))


def change(con, u, b):
    """Own email and password: the current password is always needed."""
    key = u["name"].lower()
    slow_down(key)
    if not matches(b.get("current"), u["password"]):
        failed(key)
        raise UserError("The current password is wrong")
    con.execute("UPDATE users SET email=? WHERE id=?", (v_email(con, b.get("email"), u["id"]), u["id"]))
    if b.get("password"):
        con.execute("UPDATE users SET password=? WHERE id=?", (hash_password(b["password"]), u["id"]))
        con.execute("DELETE FROM sessions WHERE user=?", (u["id"],))
        return True
    return False


# ---------------------------------------------------------------- sessions
def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def open_session(con, i):
    token = secrets.token_urlsafe(32)
    con.execute("DELETE FROM sessions WHERE seen<?", (time.time() - SESSION_DAYS * 86400,))
    con.execute("INSERT INTO sessions VALUES(?,?,?)", (digest(token), i, time.time()))
    return token


def by_session(con, token):
    """(account, whether the session is worth renewing)"""
    r = con.execute("SELECT users.*,sessions.seen FROM sessions JOIN users ON users.id=sessions.user WHERE token=? AND seen>? AND status='active'",
                    (digest(token), time.time() - SESSION_DAYS * 86400)).fetchone()
    return (r, r["seen"] < time.time() - 86400) if r else (None, False)


# ---------------------------------------------------------------- forgotten password
MAIL = {
    "en": ("Your code for Conti di casa", "Hello {name},\n\nthis is the code to choose a new password:\n\n    {code}\n\n"
           "It is valid for {n} minutes. If you did not ask for it, ignore this message: your password has not changed.\n"),
    "it": ("Il tuo codice per Conti di casa", "Ciao {name},\n\nquesto è il codice per scegliere una nuova password:\n\n    {code}\n\n"
           "Vale {n} minuti. Se non l'hai chiesto tu, ignora questo messaggio: la tua password non è cambiata.\n"),
}
TEST = {"en": ("Test from Conti di casa", "Emails from your server work.\n"), "it": ("Prova da Conti di casa", "L'invio delle email dal tuo server funziona.\n")}


def mail_ready():
    return bool(SMTP["host"] and (SMTP["from"] or SMTP["user"]))


def send_mail(to, subject, text):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = SMTP["from"] or SMTP["user"], to, subject
    m.set_content(text)
    port, tls = int(SMTP["port"] or 587), ssl.create_default_context()
    with (smtplib.SMTP_SSL(SMTP["host"], port, timeout=20, context=tls) if port == 465 else smtplib.SMTP(SMTP["host"], port, timeout=20)) as s:
        if port != 465:
            s.starttls(context=tls)      # never send a password or a code in the clear
        if SMTP["user"]:
            s.login(SMTP["user"], SMTP["password"])
        s.send_message(m)


def new_code(con, i, minutes=CODE_MINUTES):
    code = "".join(secrets.choice("0123456789") for _ in range(8))
    con.execute("INSERT OR REPLACE INTO codes VALUES(?,?,?,0,?)", (i, digest(f"{i}:{code}"), time.time() + minutes * 60, time.time()))
    return code


def forgot(con, who, lang):
    """Sends a code. The answer is the same whether the account exists or not."""
    if not mail_ready():
        raise UserError("Email is not set up on this server")
    u = find(con, who)
    if not u or u["status"] != "active" or not u["email"]:
        return
    last = con.execute("SELECT sent FROM codes WHERE user=?", (u["id"],)).fetchone()
    if last and last["sent"] > time.time() - 60:
        return
    code = new_code(con, u["id"])
    subject, text = MAIL.get(lang, MAIL["en"])

    def work():
        try:
            send_mail(u["email"], subject, text.format(name=u["name"], code=code, n=CODE_MINUTES))
        except Exception as e:
            print("EMAIL ERROR", repr(e), flush=True)
    threading.Thread(target=work, daemon=True).start()


def reset(con, who, code, password):
    u = find(con, who)
    c = con.execute("SELECT * FROM codes WHERE user=?", (u["id"],)).fetchone() if u else None
    if not c or c["expires"] < time.time() or c["tries"] >= 5:
        raise UserError("The code is wrong or has expired")
    if not hmac.compare_digest(c["hash"], digest(f"{u['id']}:{re.sub(r'[^0-9]', '', str(code))}")):
        con.execute("UPDATE codes SET tries=tries+1 WHERE user=?", (u["id"],))
        con.commit()                     # the attempt counts even though the request fails
        raise UserError("The code is wrong or has expired")
    con.execute("UPDATE users SET password=? WHERE id=?", (hash_password(password), u["id"]))
    con.execute("DELETE FROM codes WHERE user=?", (u["id"],))
    con.execute("DELETE FROM sessions WHERE user=?", (u["id"],))
    with LOCK:
        FAILED.clear()
    return u["id"]
