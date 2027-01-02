"""What is inside an investment account: cash, securities, movements, and purchases that repeat by themselves.

Cash works like the accounts of the budget: the amount written by hand is the reference, and the movements recorded after
that, from that date on, change it. Units and average price always come from the movements.
Amounts and prices are in the currency of the account. ops.home is what a payment was worth in the currency of the budget;
holdings.quoted is the currency of the exchange, when it is another one, and ops.fx the rate at which a trade was converted.
Every function takes items that wealth.find() has already checked to belong to who is asking.
"""
import datetime as dt
import math

import exchange
from ledger import add_months, at, days_in, ym
from users import UserError

SCHEMA = """
CREATE TABLE IF NOT EXISTS holdings(
  id INTEGER PRIMARY KEY, item INTEGER NOT NULL REFERENCES wealth ON DELETE CASCADE, name TEXT NOT NULL, isin TEXT DEFAULT '', symbol TEXT DEFAULT '',
  class TEXT NOT NULL, per100 INTEGER NOT NULL DEFAULT 0, maturity TEXT, coupon REAL, quoted TEXT);
CREATE TABLE IF NOT EXISTS prices(
  holding INTEGER NOT NULL REFERENCES holdings ON DELETE CASCADE, date TEXT NOT NULL, price REAL NOT NULL, PRIMARY KEY(holding,date));
CREATE TABLE IF NOT EXISTS ops(
  id INTEGER PRIMARY KEY, item INTEGER NOT NULL REFERENCES wealth ON DELETE CASCADE, holding INTEGER REFERENCES holdings ON DELETE CASCADE,
  date TEXT NOT NULL, kind TEXT NOT NULL, units REAL, price REAL, amount INTEGER NOT NULL, fee INTEGER NOT NULL DEFAULT 0, tax INTEGER NOT NULL DEFAULT 0,
  note TEXT DEFAULT '', auto INTEGER NOT NULL DEFAULT 0, extra INTEGER REFERENCES extras ON DELETE CASCADE, at REAL NOT NULL,
  fx REAL, home INTEGER);
CREATE TABLE IF NOT EXISTS plans(
  id INTEGER PRIMARY KEY, item INTEGER NOT NULL REFERENCES wealth ON DELETE CASCADE, holding INTEGER NOT NULL REFERENCES holdings ON DELETE CASCADE,
  amount INTEGER NOT NULL, day INTEGER NOT NULL, time TEXT NOT NULL, fee INTEGER NOT NULL DEFAULT 0, whole INTEGER NOT NULL DEFAULT 1, next TEXT NOT NULL, problem TEXT);
CREATE TABLE IF NOT EXISTS recurring(
  id INTEGER PRIMARY KEY, src INTEGER NOT NULL REFERENCES accounts ON DELETE CASCADE, dst INTEGER NOT NULL REFERENCES accounts ON DELETE CASCADE,
  amount INTEGER NOT NULL, note TEXT DEFAULT '', day INTEGER NOT NULL, every INTEGER NOT NULL DEFAULT 1, next TEXT NOT NULL, by_user TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS fixed_targets(
  fixed INTEGER PRIMARY KEY REFERENCES fixed ON DELETE CASCADE, item INTEGER NOT NULL REFERENCES wealth ON DELETE CASCADE, next TEXT NOT NULL);
"""
CLASSES = ("stocks", "bonds", "commodities", "money", "other")
TRADES = ("buy", "sell", "opening")
KINDS = TRADES + ("deposit", "withdraw", "income", "cost")


# ---------------------------------------------------------------- maths
def gross(units, price, per100):
    """Price times units, in cents. Bonds are quoted for 100 of nominal value."""
    return math.floor(units * price * (1 if per100 else 100) + 0.5 + 1e-7)


def effect(o):
    """What a movement does to the cash."""
    a, costs = o["amount"], o["fee"] + o["tax"]
    return {"buy": -a - costs, "sell": a - costs, "income": a - costs, "deposit": a, "withdraw": -a, "cost": -a}.get(o["kind"], 0)


def cash_at(w, when):
    """Cash on a date, or None before the first amount written by hand."""
    base = None
    for v in w["values"]:
        if v["date"] <= when:
            base = v
    if base is None:
        return None
    return base["amount"] + sum(effect(o) for o in w["ops"] if base["date"] <= o["date"] <= when and o["at"] > (base["at"] or 0))


def position(ops, when="9999", weight=lambda o: 1):
    """Units, what they cost (fees included) and what has been earned by selling."""
    units, cost, earned = 0.0, 0, 0
    for o in ops:
        if o["date"] > when or o["kind"] not in TRADES:
            continue
        if o["kind"] == "sell":
            share = 1 if o["units"] >= units - 1e-6 else o["units"] / units
            out = round(cost * share)
            earned += o["amount"] - o["fee"] - o["tax"] - out
            units, cost = (0.0, 0) if share == 1 else (units - o["units"], cost - out)
        else:
            units, cost = units + o["units"], cost + round((o["amount"] + o["fee"] + o["tax"]) * weight(o))
    return round(units, 6), cost, earned


def price_on(h, when="9999"):
    """(date, price) known on a date: the last one written or downloaded, else the last purchase or sale."""
    best = None
    for o in h["ops"]:
        if o["kind"] in ("buy", "sell") and o["date"] <= when and (best is None or o["date"] >= best[0]):
            best = (o["date"], o["price"])
    for p in h["prices"]:
        if p["date"] <= when and (best is None or p["date"] >= best[0]):
            best = (p["date"], p["price"])
    return best


def worth(h, when):
    units, cost, _ = position(h["ops"], when)
    if not units:
        return 0
    p = price_on(h, when)
    return gross(units, p[1], h["per100"]) if p else cost


def value_at(w, when):
    cash = cash_at(w, when)
    return None if cash is None else cash + sum(worth(h, when) for h in w["holdings"])


def paid_in(w, since):
    """Money and securities that came from outside after a date: not a gain."""
    return sum({"deposit": 1, "withdraw": -1, "opening": 1}.get(o["kind"], 0) * at_home(w, o) for o in w["ops"] if o["date"] > since)


def at_home(w, o):
    """A movement in the currency of the budget."""
    return o["home"] if o.get("home") else round(o["amount"] * exchange.at(w["fx"], o["date"]))


# ---------------------------------------------------------------- reading
def load(con, w):
    w["fx"] = exchange.series(con, w.get("currency"))
    w["ops"] = [dict(r) for r in con.execute("SELECT * FROM ops WHERE item=? ORDER BY date,id", (w["id"],))]
    w["holdings"] = [dict(r) for r in con.execute("SELECT * FROM holdings WHERE item=? ORDER BY id", (w["id"],))]
    for h in w["holdings"]:
        h["fx"] = exchange.series(con, h["quoted"] or w.get("currency"))
        h["ops"] = [o for o in w["ops"] if o["holding"] == h["id"]]
        h["prices"] = [dict(r) for r in con.execute("SELECT date,price FROM prices WHERE holding=? ORDER BY date", (h["id"],))]
    return w


def describe(con, w, today):
    """What the page of the portfolio shows."""
    now, cash, rows = today.isoformat(), cash_at(w, today.isoformat()) or 0, []
    mine = exchange.at(w["fx"], now)
    for h in w["holdings"]:
        units, cost, earned = position(h["ops"], now)
        p, value = price_on(h, now), worth(h, now)
        income = sum(o["amount"] - o["fee"] - o["tax"] for o in h["ops"] if o["kind"] == "income")
        theirs, home = exchange.at(h["fx"], now), None
        if w["fx"] or h["quoted"]:                     # in the currency of the budget, and how much of it comes from the exchange rate
            paid = position(h["ops"], now, lambda o: exchange.at(w["fx"], o["date"]))[1]
            quoted = position(h["ops"], now, lambda o: 1 / (o["fx"] or 1))[1]
            worth_now = round(value * mine)
            home = {"value": worth_now, "gain": worth_now - paid, "exchange": round(quoted * theirs) - paid if h["fx"] else 0}
        rows.append({k: h[k] for k in ("id", "name", "isin", "symbol", "class", "per100", "maturity", "coupon", "quoted")} | {"rate": theirs / mine, "home": home, "priced_at": p and p[1] * exchange.at(w["fx"], p[0]) / exchange.at(h["fx"], p[0]),
            "units": units, "cost": cost, "value": value, "gain": value - cost, "earned": earned, "income": income, "used": bool(h["ops"]),
            "average": cost / units / (1 if h["per100"] else 100) if units else None, "price": p and p[1], "priced": p and p[0]})
    split = {c: sum(r["value"] for r in rows if r["class"] == c) for c in CLASSES}
    ties = {r[k]: r["id"] for r in con.execute("SELECT id,op_out,op_in FROM own_moves WHERE op_out IS NOT NULL OR op_in IS NOT NULL") for k in ("op_out", "op_in") if r[k]}
    return {"currency": w.get("currency") if w["fx"] else None, "rate": mine, "rated": w["fx"] and (w["fx"][0] or [None])[-1], "total": cash + sum(r["value"] for r in rows),
            "cash": cash, "holdings": rows, "split": split, "cost": sum(r["cost"] for r in rows), "gain": sum(r["gain"] for r in rows),
            "earned": sum(r["earned"] for r in rows), "income": sum(effect(o) for o in w["ops"] if o["kind"] == "income"),
            "ops": [{k: o[k] for k in ("id", "holding", "date", "kind", "units", "price", "amount", "fee", "tax", "note", "auto", "extra", "fx", "home")} | {"tied": ties.get(o["id"])} for o in reversed(w["ops"])],
            "plans": [dict(r) | {"when": moment(r).isoformat(timespec="minutes")} for r in con.execute("SELECT * FROM plans WHERE item=? ORDER BY id", (w["id"],))],
            "sources": [dict(r) for r in con.execute("SELECT fixed.name,fixed.day FROM fixed_targets JOIN fixed ON fixed.id=fixed WHERE item=?", (w["id"],))]}


# ---------------------------------------------------------------- changes
def holding(con, item, i):
    h = con.execute("SELECT * FROM holdings WHERE id=? AND item=?", (i if isinstance(i, int) and not isinstance(i, bool) else None, item)).fetchone()
    if not h:
        raise UserError("Item not found: reload the page")
    return h


def child(con, table, item, i):
    r = con.execute(f"SELECT * FROM {table} WHERE id=? AND item=?", (i, item)).fetchone()
    if not r:
        raise UserError("Item not found: reload the page")
    return r


def check_units(con, h):
    """Nobody can sell what they do not have, whatever the order in which movements are written."""
    units = 0.0
    for o in con.execute("SELECT kind,units FROM ops WHERE holding=? AND kind IN ('buy','sell','opening') ORDER BY date,id", (h,)):
        units += -o["units"] if o["kind"] == "sell" else o["units"]
        if units < -1e-6:
            raise UserError("On that date you do not have that many units to sell")


def save_op(con, item, i, f, now):
    """f = the columns of a movement, already checked."""
    if f["holding"] is not None:
        f["per100"] = holding(con, item, f["holding"])["per100"]
        if f["kind"] in TRADES:
            f["price"] = round(f["price"] * (f.get("fx") or 1), 6)
            f["amount"] = gross(f["units"], f["price"], f["per100"])
            if not 0 < f["amount"] <= 10**11:
                raise UserError("{what}: not a valid amount", what="Amount")
    vals = [f[k] for k in ("holding", "date", "kind", "units", "price", "amount", "fee", "tax", "note")] + [f.get("fx"), f.get("home")]
    old = child(con, "ops", item, i) if i else None
    if i:
        con.execute("UPDATE ops SET holding=?,date=?,kind=?,units=?,price=?,amount=?,fee=?,tax=?,note=?,fx=?,home=?,auto=0 WHERE id=?", (*vals, i))
    else:
        i = con.execute("INSERT INTO ops(holding,date,kind,units,price,amount,fee,tax,note,fx,home,item,at,auto) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (*vals, item, now, int(f.get("auto", 0)))).lastrowid
    for h in {f["holding"], old["holding"] if old else None} - {None}:
        check_units(con, h)
    return i


def delete_op(con, item, i):
    o = child(con, "ops", item, i)
    con.execute("DELETE FROM ops WHERE id=?", (i,))
    if o["extra"]:
        con.execute("DELETE FROM extras WHERE id=?", (o["extra"],))
    if o["holding"]:
        check_units(con, o["holding"])


def set_price(con, h, date, price):
    con.execute("INSERT OR REPLACE INTO prices VALUES(?,?,?)", (h, date, price))


# ---------------------------------------------------------------- what happens by itself
def on_day(month, day):
    return dt.date(int(month[:4]), int(month[5:]), min(day, days_in(month)))


def moment(p):
    """When a purchase is due."""
    return dt.datetime.combine(on_day(p["next"], p["day"]), dt.time.fromisoformat(p["time"]))


def first_month(day, today):
    """The first month whose day has not gone by yet: today still counts."""
    return ym(today) if on_day(ym(today), day) >= today else add_months(ym(today), 1)


def run_transfers(con, today, now):
    """Transfers that repeat, and investments among the fixed costs that reach their account. No connection needed."""
    for r in con.execute("SELECT * FROM recurring").fetchall():
        nxt = r["next"]
        while nxt <= today.isoformat():
            con.execute("INSERT INTO moves(date,src,dst,amount,note,by_user,at) VALUES(?,?,?,?,?,?,?)", (nxt, r["src"], r["dst"], r["amount"], r["note"], r["by_user"], now))
            nxt = on_day(add_months(nxt[:7], r["every"]), r["day"]).isoformat()
        con.execute("UPDATE recurring SET next=? WHERE id=?", (nxt, r["id"]))
    for r in con.execute("SELECT fixed_targets.*,fixed.day,fixed.name,currency FROM fixed_targets JOIN fixed ON fixed.id=fixed JOIN wealth ON wealth.id=item").fetchall():
        nxt = r["next"]
        series = [(a["month"], a["amount"]) for a in con.execute("SELECT month,amount FROM fixed_amounts WHERE fixed=? ORDER BY month", (r["fixed"],))]
        while on_day(nxt, r["day"]) <= today:
            amount = at(series, nxt, 0)
            if amount:
                date = on_day(nxt, r["day"]).isoformat()
                there = max(1, round(amount * exchange.factor(con, None, r["currency"], date)))
                con.execute("INSERT INTO ops(item,date,kind,amount,note,auto,at,home) VALUES(?,?,'deposit',?,?,1,?,?)", (r["item"], date, there, r["name"], now, amount if r["currency"] else None))
            nxt = add_months(nxt, 1)
        con.execute("UPDATE fixed_targets SET next=? WHERE fixed=?", (nxt, r["fixed"]))


def set_target(con, fixed, item, today):
    """Where an investment among the fixed costs ends up: only shared accounts, because everybody sees the fixed costs."""
    old = con.execute("SELECT item FROM fixed_targets WHERE fixed=?", (fixed,)).fetchone()
    if item is None:
        con.execute("DELETE FROM fixed_targets WHERE fixed=?", (fixed,))
    elif not old or old["item"] != item:
        if isinstance(item, bool) or not isinstance(item, int) or not con.execute("SELECT 1 FROM wealth WHERE id=? AND owner IS NULL AND kind='investment'", (item,)).fetchone():
            raise UserError("Item not found: reload the page")
        day = con.execute("SELECT day FROM fixed WHERE id=?", (fixed,)).fetchone()["day"]
        con.execute("INSERT OR REPLACE INTO fixed_targets VALUES(?,?,?)", (fixed, item, first_month(day, today)))


def due(con, clock):
    """Purchases whose moment has come."""
    found = con.execute("SELECT plans.*,symbol,per100,quoted,currency FROM plans JOIN holdings ON holdings.id=holding JOIN wealth ON wealth.id=plans.item ORDER BY next,plans.id").fetchall()
    return [dict(p) for p in found if moment(p) <= clock]


def buy(con, p, quote, now, today):
    """Records a purchase at the price found. The plan stays where it is, with the reason, when it cannot be done."""
    if not con.execute("SELECT 1 FROM plans WHERE id=? AND next=?", (p["id"], p["next"])).fetchone():
        return False                                       # changed or already done meanwhile
    date, seen = quote
    fx = exchange.factor(con, p["quoted"], p["currency"], date.isoformat()) if p["quoted"] else None
    price = seen * (fx or 1)
    w = load(con, {"id": p["item"], "currency": p["currency"], "values": [dict(r) for r in con.execute("SELECT * FROM wealth_values WHERE item=? ORDER BY date", (p["item"],))]})
    money = min(p["amount"], cash_at(w, max(today, date).isoformat()) or 0) - p["fee"]
    units = max(0, money) / (price * (1 if p["per100"] else 100))
    units = math.floor(units + 1e-9) if p["whole"] else math.floor(units * 10000 + 1e-6) / 10000
    if units <= 0:
        con.execute("UPDATE plans SET problem='cash' WHERE id=?", (p["id"],))
        return False
    save_op(con, p["item"], None, {"holding": p["holding"], "date": date.isoformat(), "kind": "buy", "units": units, "price": seen, "fx": fx, "amount": 0,
                                   "fee": p["fee"], "tax": 0, "note": "", "auto": 1}, now)
    move_on(con, p)
    return True


def move_on(con, p):
    con.execute("UPDATE plans SET next=?,problem=NULL WHERE id=?", (add_months(p["next"], 1), p["id"]))


def held(con, me=None, everyone=False):
    """Securities with a symbol: [(holding, symbol, currency of the exchange)]"""
    rows = con.execute("SELECT holdings.id,symbol,COALESCE(quoted,currency) c FROM holdings JOIN wealth ON wealth.id=item WHERE symbol<>'' AND (? OR owner IS NULL OR owner=?)", (int(everyone), me))
    return [(r["id"], r["symbol"], r["c"] or exchange.base(con)) for r in rows]
