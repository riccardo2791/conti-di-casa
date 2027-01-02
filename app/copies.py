"""Reading a copy of the ledger given by a user.

The file is never put in place of the database: values are checked one by one and written into the tables of this server.
Whatever else it holds (sessions, accounts, triggers, other tables) is ignored.
"""
import datetime as dt
import math
import re
import sqlite3

import exchange
import personal
import portfolio
from wealth import KINDS as WEALTH

MONTH = re.compile(r"(19[7-9]\d|20\d\d|21\d\d)-(0[1-9]|1[0-2])", re.ASCII)
KINDS = {"account": "account", "credit": "credit", "debt": "debt", "conto": "account", "credito": "credit", "debito": "debt"}
HASH = re.compile(r"[0-9a-f]{32}:[0-9a-f]{128}")
LIMIT = 10**13
# parents first, so that every row finds what it refers to
ORDER = ("settings", "categories", "fixed", "people", "accounts", "budgets", "fixed_amounts", "fixed_accounts", "terms",
         "tx", "deposits", "extras", "transfers", "moves")
NEEDED = set(ORDER) - {"fixed_accounts", "moves"}        # those two did not exist before v2.1
RANGES = {("fixed", "day"): (1, 31), ("terms", "months"): (1, 20), ("terms", "share"): (0, 100), ("terms", "step"): (0, 100000)}


class Bad(ValueError):
    pass


def need(ok):
    if not ok:
        raise Bad()


def text(v, n=500):
    need(isinstance(v, str) and len(v) <= n)
    return "".join(c for c in v if c.isprintable())


def month(v):
    need(isinstance(v, str) and MONTH.fullmatch(v))
    return v


def date(v):
    need(isinstance(v, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", v, re.ASCII) and MONTH.fullmatch(v[:7]))
    return dt.date.fromisoformat(v).isoformat()


def value(table, column, kind, v):
    """A value that is what its column says, or an error."""
    if v is None:
        return None
    if column == "month":
        return month(v)
    if column == "date":
        return date(v)
    if (table, column) == ("accounts", "kind"):
        need(isinstance(v, str) and v in KINDS)
        return KINDS[v]
    if (table, column) == ("people", "password"):
        need(isinstance(v, str) and HASH.fullmatch(v))
        return v
    if (table, column) == ("terms", "doubles"):
        need(isinstance(v, str) and re.fullmatch(r"(([1-9]|1[0-2])(,([1-9]|1[0-2]))*)?", v, re.ASCII))
        return v
    if kind == "TEXT":
        return text(v)
    need(not isinstance(v, bool) and isinstance(v, int if kind == "INTEGER" else (int, float)) and math.isfinite(v) and abs(v) <= LIMIT)
    low, high = RANGES.get((table, column), (-LIMIT, LIMIT))
    need(low <= v <= high and (column != "id" or v > 0))
    return v


def setting(key, v):
    """The settings this app knows. Anything else is left out."""
    v = text(v, 40)
    if key == "start":
        need(month(v) <= f"{dt.date.today().year + 10}-12")
    elif key == "currency":
        need(re.fullmatch(r"[A-Z]{3}", v))
    elif key == "goal":
        need(re.fullmatch(r"\d{1,3}(\.\d+)?", v, re.ASCII) and float(v) <= 100)
    elif key in ("bonus", "savings"):
        need(re.fullmatch(r"-?\d{1,13}", v, re.ASCII))
    elif key == "access":                                  # before v2.5
        need(v in ("password", "open"))
    else:
        return None
    return v


def columns(con, table):
    return {r[1]: r[2].upper() for r in con.execute(f"PRAGMA table_info({table})")}


def read(path):
    """{table: (columns, rows)} with the checked content of a copy."""
    src = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        src.execute("PRAGMA trusted_schema=OFF")
        made = {r[0]: str(r[1]).upper() for r in src.execute("SELECT name,sql FROM sqlite_master WHERE type='table'")}
        need(NEEDED <= set(made) and not any("VIRTUAL" in made[t].split("(")[0] for t in ORDER if t in made))
        need(src.execute("PRAGMA integrity_check").fetchone()[0] == "ok")
        found = {"version": src.execute("PRAGMA user_version").fetchone()[0]}
        for t in ORDER + ("users",):
            if t in made:
                names = list(columns(src, t))
                found[t] = names, src.execute(f"SELECT * FROM {t}").fetchall()
        if {"wealth", "wealth_values", "wealth_months"} <= set(made):
            src.row_factory = sqlite3.Row
            found["wealth"] = [[dict(r) for r in src.execute(f"SELECT * FROM {t}")] for t in ("wealth", "wealth_values", "wealth_months")]
            if {"holdings", "prices", "ops", "plans"} <= set(made):
                found["portfolio"] = {t: [dict(r) for r in src.execute(f"SELECT * FROM {t} ORDER BY rowid")] for t in ("holdings", "prices", "ops", "plans")}
            for t in ("recurring", "fixed_targets", "rates") + personal.TABLES:
                if t in made:
                    found[t] = [dict(r) for r in src.execute(f"SELECT * FROM {t}")]
        return found
    finally:
        src.close()


def has_accounts(found):
    """Somebody could sign in after restoring it."""
    names, rows = found.get("users", ([], []))
    people = [dict(zip(names, r)) for r in rows]
    return any(p.get("status") == "active" and p.get("password") for p in people)


def write(con, found, accounts):
    """Fills the empty tables of this server. The accounts are taken only by a server that has none."""
    for t in ORDER:
        names, rows = found.get(t, ([], []))
        mine = columns(con, t)
        use = [(i, n) for i, n in enumerate(names) if n in mine]
        for row in rows:
            if t == "settings":
                r = dict(zip(names, row))
                v = setting(text(r.get("key"), 40), r.get("value"))
                if v is not None:
                    con.execute("INSERT INTO settings VALUES(?,?)", (r["key"], v))
                continue
            con.execute(f"INSERT INTO {t}({','.join(n for _, n in use)}) VALUES({','.join('?' * len(use))})",
                        [value(t, n, mine[n], row[i]) for i, n in use])
    if accounts and "users" in found:
        names, rows = found["users"]
        for row in rows:
            r = dict(zip(names, row))
            status = r.get("status")
            need(status in ("new", "pending", "active"))
            email, password = r.get("email"), r.get("password")
            need(email is None or text(email, 200) == email)
            need(password is None or isinstance(password, str) and HASH.fullmatch(password))
            need(status == "new" or email and password or status == "active" and password)
            con.execute("INSERT INTO users(name,email,password,status,created,admin) VALUES(?,?,?,?,?,?)",
                        (text(r.get("name"), 40), email, password, status, value("users", "created", "REAL", r.get("created")), int(r.get("admin") == 1)))


def write_recurring(con, found):
    for r in found.get("recurring", []):
        need(date(r["next"]) >= "2000")
        con.execute("INSERT INTO recurring(src,dst,amount,note,day,every,next,by_user) VALUES(?,?,?,?,?,?,?,?)",
                    (number(r["src"]), number(r["dst"]), number(r["amount"]), text(r["note"] or ""), number(r["day"], 1, 31), number(r["every"], 1, 12), date(r["next"]), text(r["by_user"] or "", 40)))


def write_wealth(con, found, me, today):
    """Takes the shared items and, of the personal ones, only those of the account that is restoring the copy.

    What the others keep for themselves is neither read nor touched. An empty server (me = None) takes everything back.
    """
    if "wealth" not in found:
        return False                                       # a copy made before v2.7 says nothing about it
    rows, values, totals = found["wealth"]
    names = {}
    if "users" in found:
        cols, people = found["users"]
        names = {r["id"]: str(r["name"]).lower() for r in (dict(zip(cols, p)) for p in people)}
    here = {r["name"].lower(): r["id"] for r in con.execute("SELECT id,name FROM users")} if me is None else {me["name"].lower(): me["id"]}
    take = [(r, r["owner"] and here.get(names.get(r["owner"]))) for r in rows]
    take = [(r, owner) for r, owner in take if r["owner"] is None or owner]
    con.execute("DELETE FROM wealth WHERE owner IS NULL")
    whose = {u: here[n] for u, n in names.items() if n in here}
    replaced = me and (any(owner for _, owner in take) or any(whose.get(r["owner"]) for t in personal.TABLES for r in found.get(t, [])))
    if replaced:
        for t in personal.TABLES:
            con.execute(f"DELETE FROM {t} WHERE owner=?", (me["id"],))
    if me and any(owner for _, owner in take):
        con.execute("DELETE FROM wealth WHERE owner=?", (me["id"],))
    con.execute("DELETE FROM wealth_months")
    new = {}
    for r, owner in take:
        need(r["kind"] in WEALTH and (r["day"] is None or isinstance(r["day"], int) and 1 <= r["day"] <= 31))
        new[r["id"]] = con.execute("INSERT INTO wealth(owner,name,kind,day,until,emergency,note,pos,currency) VALUES(?,?,?,?,?,?,?,?,?)",
                                   (owner, text(r["name"], 80), r["kind"], r["day"], None if r["until"] is None else date(r["until"]),
                                    int(r["emergency"] == 1), text(r["note"] or ""), value("wealth", "pos", "INTEGER", r["pos"]), money(r.get("currency")) if r["kind"] == "investment" else None)).lastrowid
    full, kinds = {}, {r["id"]: r["kind"] for r, _ in take}
    for v in values:
        if v["item"] in new:
            amount, rate, payment = (value("wealth_values", k, t, v[k]) for k, t in (("amount", "INTEGER"), ("rate", "REAL"), ("payment", "INTEGER")))
            need(amount is not None and (amount >= 0 or kinds[v["item"]] == "account") and 0 <= rate <= 50 and payment >= 0 and date(v["date"]) <= today.isoformat())
            con.execute("INSERT INTO wealth_values(item,date,amount,rate,payment,at) VALUES(?,?,?,?,?,?)",
                        (new[v["item"]], date(v["date"]), amount, rate, payment, value("wealth_values", "at", "REAL", v.get("at"))))
            full[v["item"]] = full.get(v["item"]) or bool(payment)
    need(set(full) == set(new) and all(r["day"] or not full[r["id"]] for r, _ in take))      # every item has a value, and its day if it has instalments
    for m in totals:
        con.execute("INSERT INTO wealth_months(month,accounts,other) VALUES(?,?,?)",
                    (month(m["month"]), value("wealth_months", "accounts", "INTEGER", m["accounts"]), value("wealth_months", "other", "INTEGER", m.get("other", 0))))
    write_personal(con, found, whose, new, write_portfolio(con, found.get("portfolio"), new, today), today)
    for r in found.get("rates", []):
        if con.execute("SELECT 1 FROM wealth WHERE currency=? UNION SELECT 1 FROM holdings WHERE quoted=?", (money(r["currency"]),) * 2).fetchone():
            con.execute("INSERT OR REPLACE INTO rates VALUES(?,?,?,?)", (r["currency"], money(r["base"]), date(r["date"]), number(r["rate"], 1e-9, 1e9, True)))
    for r in found.get("fixed_targets", []):
        if r["item"] in new and con.execute("SELECT 1 FROM wealth WHERE id=? AND owner IS NULL AND kind='investment'", (new[r["item"]],)).fetchone():
            con.execute("INSERT INTO fixed_targets VALUES(?,?,?)", (number(r["fixed"]), new[r["item"]], month(r["next"])))
    return replaced


def money(v):
    need(v is None or isinstance(v, str) and exchange.CODE.fullmatch(v))
    return v


def number(v, low=1, high=LIMIT, real=False):
    need(not isinstance(v, bool) and isinstance(v, (int, float) if real else int) and math.isfinite(v) and low <= v <= high)
    return v


def write_portfolio(con, found, items, today):
    """What is inside the investment accounts that have been taken. Numbers are given again: theirs may belong to others here."""
    if not found:
        return {}
    new, made = {}, {}
    for h in found["holdings"]:
        if h["item"] in items:
            need(h["class"] in portfolio.CLASSES and re.fullmatch(r"[A-Z0-9.^=\-]{0,24}", h["symbol"] or "", re.ASCII) and re.fullmatch(r"([A-Z]{2}[A-Z0-9]{9}[0-9])?", h["isin"] or "", re.ASCII))
            new[h["id"]] = con.execute("INSERT INTO holdings(item,name,isin,symbol,class,per100,maturity,coupon,quoted) VALUES(?,?,?,?,?,?,?,?,?)",
                                       (items[h["item"]], text(h["name"], 80), h["isin"] or "", h["symbol"] or "", h["class"], int(h["per100"] == 1), None if h["maturity"] is None else date(h["maturity"]),
                                        None if h["coupon"] is None else number(h["coupon"], 0, 100, True), money(h.get("quoted")))).lastrowid
    for p in found["prices"]:
        if p["holding"] in new:
            con.execute("INSERT INTO prices VALUES(?,?,?)", (new[p["holding"]], date(p["date"]), number(p["price"], 1e-9, 1e9, True)))
    for o in found["ops"]:
        if o["item"] not in items:
            continue
        need(o["kind"] in portfolio.KINDS and (o["holding"] is None or o["holding"] in new) and date(o["date"]) <= today.isoformat())
        trade = o["kind"] in portfolio.TRADES
        need(not trade or o["holding"] is not None)
        extra = o.get("extra") if con.execute("SELECT 1 FROM extras WHERE id=?", (o.get("extra") if isinstance(o.get("extra"), int) else None,)).fetchone() else None
        made[o["id"]] = con.execute("INSERT INTO ops(item,holding,date,kind,units,price,amount,fee,tax,note,auto,at,extra,fx,home) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (items[o["item"]], new.get(o["holding"]), date(o["date"]), o["kind"], number(o["units"], 1e-6, 1e9, True) if trade else None, number(o["price"], 1e-9, 1e9, True) if trade else None,
                     number(o["amount"], 0), number(o["fee"], 0), number(o["tax"], 0), text(o["note"] or ""), int(o["auto"] == 1), number(o["at"], 0, LIMIT, True), extra,
                     None if o.get("fx") is None else number(o["fx"], 1e-9, 1e9, True), None if o.get("home") is None else number(o["home"], 0))).lastrowid
    for h in new.values():
        portfolio.check_units(con, h)
    for p in found["plans"]:
        if p["item"] in items:
            need(p["holding"] in new and isinstance(p["time"], str) and re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", p["time"], re.ASCII) and p["next"] >= "2000")
            con.execute("INSERT INTO plans(item,holding,amount,day,time,fee,whole,next) VALUES(?,?,?,?,?,?,?,?)",
                        (items[p["item"]], new[p["holding"]], number(p["amount"]), number(p["day"], 1, 31), p["time"], number(p["fee"], 0), int(p["whole"] == 1), month(p["next"])))
    return made


def write_personal(con, found, whose, items, ops, today):
    """The movements of one's own accounts. whose = {user in the copy: user here}, only for those who may be taken."""
    def one(table, i):
        return i is not None and con.execute(f"SELECT 1 FROM {table} WHERE id=?", (number(i),)).fetchone() is not None

    def own(i, owner):
        n = items.get(i)
        return n if n and con.execute("SELECT 1 FROM wealth WHERE id=? AND owner=?", (n, owner)).fetchone() else None
    labels = {}
    for r in found.get("own_labels", []):
        if r["owner"] in whose:
            labels[r["id"]] = whose[r["owner"]], con.execute("INSERT INTO own_labels(owner,name,archived) VALUES(?,?,?)", (whose[r["owner"]], text(r["name"], 40), int(r["archived"] == 1))).lastrowid
    used = set()
    for r in found.get("own_moves", []):
        owner = whose.get(r["owner"])
        if not owner:
            continue
        need(r["kind"] in personal.MOVES and date(r["date"]) <= today.isoformat())
        ties = []
        for table, k in (("deposits", "deposit"), ("tx", "tx")):            # the other half has to be there, with the same date and amount
            o = con.execute(f"SELECT date,ABS(amount) FROM {table} WHERE id=?", (number(r[k]),)).fetchone() if r[k] is not None else None
            good = o and tuple(o) == (r["date"], abs(r["amount"])) and (k, r[k]) not in used
            used.add((k, r[k]))
            ties.append(r[k] if good else None)
        label = labels.get(r["label"])
        con.execute("INSERT INTO own_moves(owner,date,kind,src,dst,amount,label,note,auto,at,deposit,tx,op_out,op_in) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (owner, r["date"], r["kind"], own(r["src"], owner), own(r["dst"], owner), number(r["amount"], -LIMIT), label[1] if label and label[0] == owner else None,
                     text(r["note"] or ""), int(r["auto"] == 1), number(r["at"], 0, LIMIT, True), *ties, ops.get(r["op_out"]), ops.get(r["op_in"])))
    for r in found.get("own_rules", []):
        owner = whose.get(r["owner"])
        if not owner:
            continue
        need(r["kind"] in ("in", "out", "transfer") and date(r["next"]) >= "2000")
        src, dst = own(r["src"], owner), own(r["dst"], owner)
        if (r["src"] and not src) or (r["dst"] and not dst) or any(r[k] is not None and not one(t, r[k]) for t, k in (("accounts", "box_src"), ("accounts", "box_dst"), ("people", "person"))):
            continue
        need(bool(src or r["box_src"]) == (r["kind"] != "in") and bool(dst or r["box_dst"]) == (r["kind"] != "out") and not (r["box_src"] and r["box_dst"]) and (r["person"] or not (r["box_src"] or r["box_dst"])))
        label = labels.get(r["label"])
        con.execute("INSERT INTO own_rules(owner,kind,src,dst,box_src,box_dst,person,amount,label,note,title,day,every,next) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (owner, r["kind"], src, dst, r["box_src"], r["box_dst"], r["person"], number(r["amount"], -LIMIT), label[1] if label and label[0] == owner else None,
                     text(r["note"] or ""), text(r["title"] or "", 40), number(r["day"], 1, 31), number(r["every"], 1, 12), r["next"]))
