"""The movements of each person's own accounts: income, expenses and transfers, also to and from the shared accounts.

Everything here belongs to one account (owner) and only that account ever receives it. The accounts themselves are the
personal items of Wealth: the value written by hand is the starting point, and the movements recorded after it move it.
When a movement touches the budget or the cash of an investment account, its other half is written there and tied to it:
  - a transfer to a shared account is a deposit, one from a shared account a deposit with a minus
  - a shared expense paid from one's own pocket is an expense without an account, plus a deposit without an account
  - a personal expense paid by a shared account is a deposit with a minus
so the budget always reconciles, and the others see who paid in or took out, but not from which account.
"""

import exchange
import portfolio
from ledger import add_months
from users import UserError

SCHEMA = """
CREATE TABLE IF NOT EXISTS own_labels(
  id INTEGER PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users ON DELETE CASCADE, name TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS own_moves(
  id INTEGER PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users ON DELETE CASCADE, date TEXT NOT NULL, kind TEXT NOT NULL,
  src INTEGER REFERENCES wealth ON DELETE SET NULL, dst INTEGER REFERENCES wealth ON DELETE SET NULL, amount INTEGER NOT NULL,
  label INTEGER REFERENCES own_labels ON DELETE SET NULL, note TEXT DEFAULT '', auto INTEGER NOT NULL DEFAULT 0, at REAL NOT NULL,
  deposit INTEGER REFERENCES deposits ON DELETE SET NULL, tx INTEGER REFERENCES tx ON DELETE SET NULL,
  op_out INTEGER REFERENCES ops ON DELETE SET NULL, op_in INTEGER REFERENCES ops ON DELETE SET NULL);
CREATE TABLE IF NOT EXISTS own_rules(
  id INTEGER PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users ON DELETE CASCADE, kind TEXT NOT NULL,
  src INTEGER REFERENCES wealth ON DELETE CASCADE, dst INTEGER REFERENCES wealth ON DELETE CASCADE,
  box_src INTEGER REFERENCES accounts ON DELETE CASCADE, box_dst INTEGER REFERENCES accounts ON DELETE CASCADE, person INTEGER REFERENCES people ON DELETE CASCADE,
  amount INTEGER NOT NULL, label INTEGER REFERENCES own_labels ON DELETE SET NULL, note TEXT DEFAULT '', title TEXT DEFAULT '',
  day INTEGER NOT NULL, every INTEGER NOT NULL, next TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS own_moves_date ON own_moves(owner,date);
"""
TABLES = ("own_moves", "own_rules", "own_labels")
MOVES = ("in", "out", "common", "transfer")
ACCOUNTS = ("account", "deposit", "investment")       # the items of Wealth that money can move through
LINKS = ("deposit", "tx", "op_out", "op_in")


def mine(con, table, me, i):
    r = con.execute(f"SELECT * FROM {table} WHERE id=? AND owner=?", (i, me)).fetchone()
    if not r:
        raise UserError("Item not found: reload the page")
    return r


def free(con, column, i):
    """Stops a change to one half of a movement: it is made on the movement itself, by its owner, and reaches both."""
    if con.execute("SELECT 1 FROM own_moves WHERE " + ("? IN (op_out,op_in)" if column == "op" else f"{column}=?"), (i,)).fetchone():
        raise UserError("This comes from a personal account: who recorded it can change it, in Movements, Personal")


# ---------------------------------------------------------------- balances
def flows(con, item):
    """[(date, when it was recorded, amount)] of an account that is not an investment: those keep their own movements."""
    return [(r["date"], r["at"], r["amount"]) for r in con.execute(
        "SELECT date,at,-amount amount FROM own_moves WHERE src=? UNION ALL SELECT date,at,amount FROM own_moves WHERE dst=?", (item, item))]


def moved(found, values, when):
    """What the movements have added by a date to the value written by hand that holds on that date."""
    base = next((v for v in reversed(values) if v["date"] <= when), None)
    return sum(a for d, at, a in found if base["date"] <= d <= when and at > (base["at"] or 0)) if base else 0


# ---------------------------------------------------------------- changes
def record(con, owner, name, f, date, at, i=None, auto=0):
    """Writes a movement and its other halves. f: kind, src and dst (own), box_src and box_dst (shared), person, common
    (category of the budget), amount, there (in the currency of the investment account), label, note, title."""
    old = mine(con, "own_moves", owner, i) if i else None
    if old:
        con.execute("UPDATE own_moves SET deposit=NULL,tx=NULL,op_out=NULL,op_in=NULL WHERE id=?", (i,))
        for table, k in (("deposits", "deposit"), ("tx", "tx"), ("ops", "op_out"), ("ops", "op_in")):
            con.execute(f"DELETE FROM {table} WHERE id=?", (old[k],))
        at = old["at"]                     # recorded when it was: a balance checked later already includes it
    link = dict.fromkeys(LINKS)
    if f["kind"] == "common":
        link["tx"] = con.execute("INSERT INTO tx(date,cat,amount,note,by_user,at,account) VALUES(?,?,?,?,?,?,NULL)", (date, f["common"], f["amount"], f["note"], name, at)).lastrowid
    if f["kind"] == "common" or f["box_src"] or f["box_dst"]:
        said = f["note"] if f["kind"] == "transfer" else ""          # what a personal expense was for stays personal
        link["deposit"] = con.execute("INSERT INTO deposits(date,person,amount,note,by_user,at,account) VALUES(?,?,?,?,?,?,?)",
                                      (date, f["person"], -f["amount"] if f["box_src"] else f["amount"], said or f["title"], name, at, f["box_src"] or f["box_dst"])).lastrowid
    there = f.get("there")
    for side, kind, k in (("dst", "deposit", "op_in"), ("src", "withdraw", "op_out")):
        w = f[side] and con.execute("SELECT kind,currency FROM wealth WHERE id=?", (f[side],)).fetchone()
        if w and w["kind"] == "investment":
            amount = f["amount"]
            if w["currency"]:
                amount, there = there or max(1, round(amount * exchange.factor(con, None, w["currency"], date))), None
            link[k] = portfolio.save_op(con, f[side], None, {"holding": None, "date": date, "kind": kind, "units": None, "price": None, "amount": amount, "fee": 0, "tax": 0,
                                                             "note": f["note"], "home": f["amount"] if w["currency"] else None, "auto": auto}, at)
    vals = (date, f["kind"], f["src"], f["dst"], f["amount"], f["label"], f["note"], auto, at, *link.values())
    if old:
        con.execute(f"UPDATE own_moves SET date=?,kind=?,src=?,dst=?,amount=?,label=?,note=?,auto=?,at=?,{','.join(k + '=?' for k in LINKS)} WHERE id=?", (*vals, i))
        return i
    return con.execute(f"INSERT INTO own_moves(date,kind,src,dst,amount,label,note,auto,at,{','.join(LINKS)},owner) VALUES({','.join('?' * (len(vals) + 1))})", (*vals, owner)).lastrowid


def delete(con, me, i):
    r = mine(con, "own_moves", me, i)
    con.execute("DELETE FROM own_moves WHERE id=?", (i,))
    for table, k in (("deposits", "deposit"), ("tx", "tx"), ("ops", "op_out"), ("ops", "op_in")):
        con.execute(f"DELETE FROM {table} WHERE id=?", (r[k],))


RULE = ("kind", "src", "dst", "box_src", "box_dst", "person", "amount", "label", "note", "title")


def save_rule(con, me, i, f, every, date):
    day = int(date[8:])
    if i:
        old = mine(con, "own_rules", me, i)
        day = old["day"] if old["next"] == date else day          # the 31st stays the 31st after February
        con.execute(f"UPDATE own_rules SET {','.join(k + '=?' for k in RULE)},day=?,every=?,next=? WHERE id=?", (*(f[k] for k in RULE), day, every, date, i))
        return i
    return con.execute(f"INSERT INTO own_rules({','.join(RULE)},day,every,next,owner) VALUES({','.join('?' * (len(RULE) + 4))})", (*(f[k] for k in RULE), day, every, date, me)).lastrowid


def run(con, today, now):
    """Records the movements that repeat and are due."""
    for r in con.execute("SELECT own_rules.*,users.name who FROM own_rules JOIN users ON users.id=owner").fetchall():
        nxt = r["next"]
        while nxt <= today.isoformat():
            record(con, r["owner"], r["who"], {**dict(r), "common": None}, nxt, now, auto=1)
            nxt = portfolio.on_day(add_months(nxt[:7], r["every"]), r["day"]).isoformat()
        con.execute("UPDATE own_rules SET next=? WHERE id=?", (nxt, r["id"]))


def save_label(con, me, i, name):
    same = con.execute("SELECT id FROM own_labels WHERE owner=? AND lower(name)=lower(?) AND id IS NOT ?", (me, name, i)).fetchone()
    if same and i:
        raise UserError("There is already a label with this name")
    if same:
        con.execute("UPDATE own_labels SET archived=0 WHERE id=?", (same["id"],))
        return same["id"]
    if i:
        mine(con, "own_labels", me, i)
        con.execute("UPDATE own_labels SET name=?,archived=0 WHERE id=?", (name, i))
        return i
    return con.execute("INSERT INTO own_labels(owner,name) VALUES(?,?)", (me, name)).lastrowid


def delete_label(con, me, i):
    mine(con, "own_labels", me, i)
    if con.execute("SELECT 1 FROM own_moves WHERE label=?", (i,)).fetchone():
        con.execute("UPDATE own_labels SET archived=1 WHERE id=?", (i,))
        return "archived"
    con.execute("DELETE FROM own_labels WHERE id=?", (i,))
    return "deleted"


# ---------------------------------------------------------------- reading
def state(con, me, name, year, today):
    """What the pages need for one person: accounts, movements of a year, rules, labels."""
    accounts = []
    for w in con.execute(f"SELECT * FROM wealth WHERE owner=? AND kind IN {ACCOUNTS} ORDER BY pos,id", (me,)).fetchall():
        w = dict(w)
        w["values"] = [dict(v) for v in con.execute("SELECT date,amount,at FROM wealth_values WHERE item=? ORDER BY date", (w["id"],))]
        last = next((v for v in reversed(w["values"]) if v["date"] <= today.isoformat()), None)
        if w["kind"] == "investment":
            balance = portfolio.cash_at(portfolio.load(con, w), today.isoformat()) or 0
        else:
            balance = (last["amount"] if last else 0) + moved(flows(con, w["id"]), w["values"], today.isoformat())
        accounts.append({"id": w["id"], "name": w["name"], "kind": w["kind"], "balance": balance, "currency": w["currency"] if w["currency"] != exchange.base(con) else None,
                         "rate": exchange.at(exchange.series(con, w["currency"])), "checked": last["date"] if last else None})
    moves = [dict(r) for r in con.execute("""SELECT m.id,m.date,m.kind,m.src,m.dst,m.amount,m.label,m.note,m.auto,m.deposit,m.tx,d.person,
        CASE WHEN m.kind='out' OR m.kind='transfer' AND d.amount<0 THEN d.account END box_src, CASE WHEN m.kind='transfer' AND d.amount>0 THEN d.account END box_dst,
        tx.cat common, i.amount there_in, o.amount there_out
        FROM own_moves m LEFT JOIN deposits d ON d.id=m.deposit LEFT JOIN tx ON tx.id=m.tx LEFT JOIN ops i ON i.id=m.op_in LEFT JOIN ops o ON o.id=m.op_out
        WHERE m.owner=? AND m.date BETWEEN ? AND ? ORDER BY m.date DESC,m.id DESC""", (me, f"{year}-01-01", f"{year}-12-31"))]
    person = con.execute("SELECT id FROM people WHERE lower(name)=lower(?)", (name,)).fetchone()
    return {"accounts": accounts, "moves": moves, "person": person["id"] if person else None,
            "rules": [dict(r) for r in con.execute("SELECT * FROM own_rules WHERE owner=? ORDER BY next,id", (me,))],
            "labels": [dict(r) for r in con.execute("SELECT id,name,archived FROM own_labels WHERE owner=? ORDER BY lower(name)", (me,))],
            "notes": [r["note"] for r in con.execute("SELECT note FROM own_moves WHERE owner=? AND note<>'' GROUP BY lower(note) ORDER BY COUNT(*) DESC LIMIT 150", (me,))]}


def tie(con, me, entries, column):
    """Marks the deposits and expenses that are half of a personal movement, and which ones are one's own."""
    ties = {r[column]: r for r in con.execute(f"SELECT {column},id,owner FROM own_moves WHERE {column} IS NOT NULL")}
    for x in entries:
        r = ties.get(x["id"])
        if r:
            x["tied"] = r["id"] if r["owner"] == me else 0


# ---------------------------------------------------------------- copies
def keep_only(con, me):
    for t in TABLES:
        con.execute(f"DELETE FROM {t} WHERE owner IS NOT ?", (me,))


def set_aside(con):
    """Before the budget is replaced by a copy: a copy of one person says nothing about the movements of the others."""
    halves = {}
    for t, k in (("deposits", "deposit"), ("tx", "tx")):
        halves[k] = {r["id"]: (r["date"], r["amount"]) for r in con.execute(f"SELECT id,date,amount FROM {t} WHERE id IN (SELECT {k} FROM own_moves)")}
    names = {t: {r["id"]: r["name"] for r in con.execute(f"SELECT id,name FROM {t}")} for t in ("people", "accounts")}
    return [dict(r) for r in con.execute("SELECT * FROM own_moves")], [dict(r) for r in con.execute("SELECT * FROM own_rules")], halves, names


def put_back(con, kept, skip):
    """Ties them again to the same deposits and expenses, if the copy has them, and keeps the rules that still make sense."""
    moves, rules, halves, names = kept
    moves, rules = ([r for r in rows if r["owner"] != skip] for rows in (moves, rules))      # his own came with the copy
    for m in moves:
        for t, k in (("deposits", "deposit"), ("tx", "tx")):
            r = m[k] and con.execute(f"SELECT date,amount FROM {t} WHERE id=?", (m[k],)).fetchone()
            if r and tuple(r) == halves[k].get(m[k]) and not con.execute(f"SELECT 1 FROM own_moves WHERE {k}=?", (m[k],)).fetchone():
                con.execute(f"UPDATE own_moves SET {k}=? WHERE id=? AND owner=? AND {k} IS NULL", (m[k], m["id"], m["owner"]))
    here = {t: {r["id"]: r["name"] for r in con.execute(f"SELECT id,name FROM {t}")} for t in names}
    for r in rules:
        same = all(r[k] is None or here[t].get(r[k]) == names[t].get(r[k]) for t, k in (("people", "person"), ("accounts", "box_src"), ("accounts", "box_dst")))
        there = all(r[k] is None or con.execute("SELECT 1 FROM wealth WHERE id=?", (r[k],)).fetchone() for k in ("src", "dst"))
        if same and there and con.execute("SELECT 1 FROM users WHERE id=?", (r["owner"],)).fetchone() and not con.execute("SELECT 1 FROM own_rules WHERE id=?", (r["id"],)).fetchone():
            con.execute(f"INSERT INTO own_rules({','.join(r)}) VALUES({','.join('?' * len(r))})", tuple(r.values()))
