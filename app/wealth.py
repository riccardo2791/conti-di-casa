"""What you own and what you owe: house and mortgage, savings accounts, investments, pension funds.

An item is shared (owner NULL) or belongs to one account, and then only that account ever receives it: every query here
takes the account making the request. The accounts of the budget are always shared.
Values are written by hand with their date. A debt with an instalment goes down by itself month after month.
"""
import datetime as dt

from ledger import account_balances, add_months, days_in, months, ym
from users import UserError

SCHEMA = """
CREATE TABLE IF NOT EXISTS wealth(
  id INTEGER PRIMARY KEY, owner INTEGER REFERENCES users ON DELETE CASCADE, name TEXT NOT NULL, kind TEXT NOT NULL,
  day INTEGER, until TEXT, emergency INTEGER NOT NULL DEFAULT 0, note TEXT DEFAULT '', pos INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS wealth_values(
  item INTEGER NOT NULL REFERENCES wealth ON DELETE CASCADE, date TEXT NOT NULL, amount INTEGER NOT NULL,
  rate REAL NOT NULL DEFAULT 0, payment INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(item,date));
CREATE TABLE IF NOT EXISTS wealth_months(month TEXT PRIMARY KEY, accounts INTEGER NOT NULL);
"""
# kind: (group, sign)
KINDS = {"account": ("available", 1), "deposit": ("available", 1), "investment": ("invested", 1), "pension": ("locked", 1),
         "home": ("home", 1), "mortgage": ("home", -1), "other": ("other", 1), "debt": ("other", -1)}
GROUPS = ("available", "invested", "locked", "home", "other")
MINE = "(owner IS NULL OR owner=?)"


# ---------------------------------------------------------------- maths
def after(amount, rate, payment):
    """What is left of a debt after one instalment."""
    return max(0, amount + round(amount * rate / 1200) - payment)


def instalments(start, day):
    """The dates of the instalments after a date."""
    m = ym(start)
    while True:
        d = dt.date(int(m[:4]), int(m[5:]), min(day, days_in(m)))
        if d > start:
            yield d
        m = add_months(m, 1)


def value_at(values, day, when):
    """Value on a date, or None before the first one. values = [{date, amount, rate, payment}] in order of date."""
    now = None
    for v in values:
        if v["date"] <= when.isoformat():
            now = v
    if now is None:
        return None
    left = now["amount"]
    if now["payment"]:
        for d in instalments(dt.date.fromisoformat(now["date"]), day):
            if d > when or not left:
                break
            left = after(left, now["rate"], now["payment"])
    return left


def plan(left, rate, payment, day, when):
    """When a debt ends and how much interest is still to be paid."""
    if not payment or not left:
        return None
    interest = n = 0
    first = None
    for d in instalments(when, day):
        i = round(left * rate / 1200)
        first = first or {"date": d.isoformat(), "interest": i, "capital": min(payment - i, left)}
        interest += i
        left = after(left, rate, payment)
        n += 1
        if not left or n >= 1200:
            return {"end": d.isoformat(), "left": n, "interest": interest, "next": first}


def month_end(m, today):
    return min(today, dt.date(int(m[:4]), int(m[5:]), days_in(m)))


def part(amount, share):
    """A share of an amount, rounded half away from zero."""
    r = (abs(amount) * share * 2 + 100) // 200
    return r if amount >= 0 else -r


# ---------------------------------------------------------------- reading
def accounts(con, today):
    start = con.execute("SELECT value FROM settings WHERE key='start'").fetchone()
    return account_balances(con, today, start["value"]) if start else []


def total(accs):
    return sum(-a["balance"] if a["kind"] == "debt" else a["balance"] for a in accs)


def remember(con, today):
    """The total of the budget accounts is written down for every month: their past balances cannot be worked out later."""
    con.execute("INSERT OR REPLACE INTO wealth_months(month,accounts) VALUES(?,?)", (ym(today), total(accounts(con, today))))


def items(con, me):
    found = [dict(r) for r in con.execute(f"SELECT * FROM wealth WHERE {MINE} ORDER BY pos,id", (me,))]
    for w in found:
        w["values"] = [dict(r) for r in con.execute("SELECT date,amount,rate,payment FROM wealth_values WHERE item=? ORDER BY date", (w["id"],))]
    return found


def share(con):
    """How much of the shared wealth counts as one's own: equal parts among the people of the budget."""
    return round(100 / max(1, con.execute("SELECT COUNT(*) FROM people").fetchone()[0]))


def report(con, me, today):
    """The three views: shared, own, and own plus one's part of what is shared."""
    accs, mine, pct = accounts(con, today), items(con, me), share(con)
    seen = {r["month"]: r["accounts"] for r in con.execute("SELECT * FROM wealth_months ORDER BY month")}
    now, last = ym(today), add_months(ym(today), -1)
    before = month_end(last, today)
    seen[now] = total(accs)

    def money(m):                      # of a month without a figure, the last one known
        known = [x for x in seen if x <= m]
        return seen[max(known)] if known else None

    def rows(shared):
        out = []
        if shared:
            for a in accs:
                group = "available" if a["kind"] == "account" else "other"
                out.append({"account": a["id"], "name": a["name"], "kind": a["kind"], "group": group, "shared": True,
                            "amount": -a["balance"] if a["kind"] == "debt" else a["balance"]})
        for w in mine:
            if (w["owner"] is None) != shared:
                continue
            group, sign = KINDS[w["kind"]]
            if w["kind"] == "deposit" and (w["until"] or "") > today.isoformat():
                group = "locked"
            v, old = value_at(w["values"], w["day"], today) or 0, value_at(w["values"], w["day"], before)
            terms = w["values"][-1]
            out.append({"id": w["id"], "name": w["name"], "kind": w["kind"], "group": group, "shared": shared, "amount": sign * v,
                        "before": None if old is None else sign * old, "emergency": bool(w["emergency"]), "until": w["until"], "day": w["day"],
                        "note": w["note"], "rate": terms["rate"], "payment": terms["payment"], "dated": terms["date"],
                        "plan": plan(v, terms["rate"], terms["payment"], w["day"], today), "values": w["values"]})
        return out

    def view(parts):
        """parts = [(shared?, share in %)]"""
        lines = [{**r, "amount": part(r["amount"], p), "whole": r["amount"], "before": None if r.get("before") is None else part(r["before"], p)}
                 for shared, p in parts for r in rows(shared)]
        common = next((p for shared, p in parts if shared), None)
        net = sum(r["amount"] for r in lines)
        firsts = [w["values"][0]["date"][:7] for w in mine if w["owner"] is not None]
        start = min(seen) if common else min(firsts, default=now)        # shared history starts when the accounts began to be written down
        history = []
        for m in months(max(start, add_months(now, -119)), now):
            d = month_end(m, today)
            x = part(money(m) or 0, common) if common else 0
            for w in mine:
                p = dict(parts).get(w["owner"] is None)
                v = value_at(w["values"], w["day"], d) if p else None
                x += part(KINDS[w["kind"]][1] * v, p) if v else 0
            history.append({"month": m, "amount": x})
        history[-1]["amount"] = net
        change = None
        if len(history) > 1:
            why = []
            if common:
                why.append({"what": "accounts", "amount": part(seen[now], common) - part(money(last), common)})
            for r in lines:
                if "id" in r:
                    why.append({"what": "new" if r["before"] is None else "item", "name": r["name"], "kind": r["kind"],
                                "amount": r["amount"] - (r["before"] or 0)})
            change = {"since": last, "amount": net - history[-2]["amount"], "why": [w for w in why if w["amount"]]}
        return {"net": net, "rows": lines, "groups": {g: sum(r["amount"] for r in lines if r["group"] == g) for g in GROUPS},
                "emergency": sum(r["amount"] for r in lines if r.get("emergency")), "history": history, "change": change}

    shared, own = view([(True, 100)]), view([(False, 100)])
    both = view([(False, 100), (True, pct)])
    both["own"], both["part"] = own["net"], both["net"] - own["net"]
    return {"share": pct, "month": now, "today": today.isoformat(), "shared": shared, "mine": own, "both": both}


# ---------------------------------------------------------------- changes
def find(con, me, i):
    """An item this account may touch. Somebody else's simply does not exist."""
    w = con.execute(f"SELECT * FROM wealth WHERE id=? AND {MINE}", (i, me)).fetchone()
    if not w:
        raise UserError("Item not found: reload the page")
    return w


def save(con, me, i, f, v):
    """f = name, kind, day, until, emergency, note (and shared for a new item); v = date, amount, rate, payment."""
    if v["payment"] and v["payment"] <= round(v["amount"] * v["rate"] / 1200):
        raise UserError("The instalment does not even cover the interest: check rate and amount")
    if i is None:
        pos = con.execute("SELECT COALESCE(MAX(pos),-1)+1 FROM wealth").fetchone()[0]
        i = con.execute("INSERT INTO wealth(owner,name,kind,day,until,emergency,note,pos) VALUES(?,?,?,?,?,?,?,?)",
                        (None if f["shared"] else me, f["name"], f["kind"], f["day"], f["until"], f["emergency"], f["note"], pos)).lastrowid
    else:
        find(con, me, i)
        values = [dict(r) for r in con.execute("SELECT * FROM wealth_values WHERE item=? ORDER BY date", (i,))]
        day = con.execute("SELECT day FROM wealth WHERE id=?", (i,)).fetchone()["day"]
        con.execute("UPDATE wealth SET name=?,kind=?,day=?,until=?,emergency=?,note=? WHERE id=?",
                    (f["name"], f["kind"], f["day"], f["until"], f["emergency"], f["note"], i))
        past = [x for x in values if x["date"] <= v["date"]]
        if past and (past[-1]["rate"], past[-1]["payment"]) == (v["rate"], v["payment"]) \
                and value_at(past, day, dt.date.fromisoformat(v["date"])) == v["amount"] and day == f["day"]:
            return i                    # only the description has changed: the value keeps its date
    con.execute("INSERT OR REPLACE INTO wealth_values(item,date,amount,rate,payment) VALUES(?,?,?,?,?)", (i, v["date"], v["amount"], v["rate"], v["payment"]))
    return i


def delete(con, me, i):
    find(con, me, i)
    con.execute("DELETE FROM wealth WHERE id=?", (i,))


def delete_value(con, me, i, date):
    find(con, me, i)
    if con.execute("SELECT COUNT(*) FROM wealth_values WHERE item=?", (i,)).fetchone()[0] < 2:
        raise UserError("It is the only value: delete the item instead")
    if not con.execute("DELETE FROM wealth_values WHERE item=? AND date=?", (i, date)).rowcount:
        raise UserError("Item not found: reload the page")


def keep_only(con, me):
    """For a copy to download: what belongs to the others is taken out."""
    con.execute("DELETE FROM wealth_values WHERE item IN (SELECT id FROM wealth WHERE owner IS NOT NULL AND owner IS NOT ?)", (me,))
    con.execute("DELETE FROM wealth WHERE owner IS NOT NULL AND owner IS NOT ?", (me,))
