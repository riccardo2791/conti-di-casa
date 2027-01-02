"""What you own and what you owe: house and mortgage, savings accounts, investments, pension funds.

An item is shared (owner NULL) or belongs to one account, and then only that account ever receives it: every query here
takes the account making the request. The accounts of the budget are always shared.
Values are written by hand with their date. A debt with an instalment goes down by itself month after month.
"""
import datetime as dt

import exchange
import personal
import portfolio
from ledger import account_balances, add_months, days_in, months, ym
from users import UserError

SCHEMA = """
CREATE TABLE IF NOT EXISTS wealth(
  id INTEGER PRIMARY KEY, owner INTEGER REFERENCES users ON DELETE CASCADE, name TEXT NOT NULL, kind TEXT NOT NULL,
  day INTEGER, until TEXT, emergency INTEGER NOT NULL DEFAULT 0, note TEXT DEFAULT '', pos INTEGER DEFAULT 0, currency TEXT);
CREATE TABLE IF NOT EXISTS wealth_values(
  item INTEGER NOT NULL REFERENCES wealth ON DELETE CASCADE, date TEXT NOT NULL, amount INTEGER NOT NULL,
  rate REAL NOT NULL DEFAULT 0, payment INTEGER NOT NULL DEFAULT 0, at REAL, PRIMARY KEY(item,date));
CREATE TABLE IF NOT EXISTS wealth_months(month TEXT PRIMARY KEY, accounts INTEGER NOT NULL, other INTEGER NOT NULL DEFAULT 0);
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


def worth(w, when):
    """Value of any item on a date, in the currency of the budget."""
    if w["kind"] != "investment":
        v = value_at(w["values"], w["day"], when)
        return v if v is None or not w.get("flows") else v + personal.moved(w["flows"], w["values"], when.isoformat())
    v = portfolio.value_at(w, when.isoformat())
    return v if v is None else round(v * exchange.at(w["fx"], when.isoformat()))


def plan(left, rate, payment, day, when):
    """When a debt ends and how much interest is still to be paid."""
    if not payment or not left:
        return None
    interest = n = 0
    first, years = None, [[when.year, left]]
    for d in instalments(when, day):
        i = round(left * rate / 1200)
        first = first or {"date": d.isoformat(), "interest": i, "capital": min(payment - i, left)}
        interest += i
        left = after(left, rate, payment)
        n += 1
        if d.year != years[-1][0]:
            years.append([d.year, left])
        years[-1][1] = left
        if not left or n >= 1200:
            return {"end": d.isoformat(), "left": n, "interest": interest, "next": first, "years": years}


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
    accs = accounts(con, today)
    con.execute("INSERT OR REPLACE INTO wealth_months(month,accounts,other) VALUES(?,?,?)", (ym(today), total(accs), total(a for a in accs if a["kind"] != "account")))


def items(con, me):
    found = [dict(r) for r in con.execute(f"SELECT * FROM wealth WHERE {MINE} ORDER BY pos,id", (me,))]
    for w in found:
        w["values"] = [dict(r) for r in con.execute("SELECT date,amount,rate,payment,at FROM wealth_values WHERE item=? ORDER BY date", (w["id"],))]
        if w["kind"] == "investment":
            portfolio.load(con, w)
        elif w["owner"]:
            w["flows"] = personal.flows(con, w["id"])
    return found


def share(con):
    """How much of the shared wealth counts as one's own: equal parts among the people of the budget."""
    return round(100 / max(1, con.execute("SELECT COUNT(*) FROM people").fetchone()[0]))


def group(w, when):
    return "locked" if w["kind"] == "deposit" and (w["until"] or "") > when.isoformat() else KINDS[w["kind"]][0]


def report(con, me, today):
    """The three views: shared, own, and own plus one's part of what is shared."""
    accs, mine, pct = accounts(con, today), items(con, me), share(con)
    seen = {r["month"]: (r["accounts"], r["other"]) for r in con.execute("SELECT * FROM wealth_months ORDER BY month")}
    now, last = ym(today), add_months(ym(today), -1)
    before = month_end(last, today)
    seen[now] = total(accs), total(a for a in accs if a["kind"] != "account")

    def money(m):                      # of a month without a figure, the last one known
        known = [x for x in seen if x <= m]
        return seen[max(known)] if known else (0, 0)

    def rows(shared):
        out = []
        if shared:
            for a in accs:
                out.append({"account": a["id"], "name": a["name"], "kind": a["kind"], "group": "available" if a["kind"] == "account" else "other", "shared": True,
                            "amount": -a["balance"] if a["kind"] == "debt" else a["balance"]})
        for w in mine:
            if (w["owner"] is None) != shared:
                continue
            sign = KINDS[w["kind"]][1]
            v, old = worth(w, today) or 0, worth(w, before)
            terms = w["values"][-1]
            out.append({"id": w["id"], "name": w["name"], "kind": w["kind"], "group": group(w, today), "shared": shared, "amount": sign * v,
                        "before": None if old is None else sign * old, "emergency": bool(w["emergency"]), "until": w["until"], "day": w["day"],
                        "note": w["note"], "rate": terms["rate"], "payment": terms["payment"], "dated": max([terms["date"]] + [d for d, _, _ in w.get("flows") or []]),
                        "plan": plan(v, terms["rate"], terms["payment"], w["day"], today), "values": w["values"],
                        "paid": portfolio.paid_in(w, before.isoformat()) if w["kind"] == "investment" else None,
                        "portfolio": portfolio.describe(con, w, today) if w["kind"] == "investment" else None})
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
            g = dict.fromkeys(GROUPS, 0)
            if common:
                everything, other = money(m)
                g["available"], g["other"] = part(everything - other, common), part(other, common)
            for w in mine:
                p = dict(parts).get(w["owner"] is None)
                v = worth(w, d) if p else None
                if v:
                    g[group(w, d)] += part(KINDS[w["kind"]][1] * v, p)
            history.append({"month": m, "amount": sum(g.values()), "groups": g})
        history[-1] = {"month": now, "amount": net, "groups": {x: sum(r["amount"] for r in lines if r["group"] == x) for x in GROUPS}}
        change = None
        if len(history) > 1:
            why = []
            if common:
                why.append({"what": "accounts", "amount": part(seen[now][0], common) - part(money(last)[0], common)})
            for r in lines:
                if r.get("portfolio") and r["before"] is not None:       # what was put in is not a gain
                    paid = part(r["paid"], common if r["shared"] else 100)
                    why.append({"what": "paid", "name": r["name"], "amount": paid})
                    why.append({"what": "market", "name": r["name"], "amount": r["amount"] - r["before"] - paid})
                elif "id" in r:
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


def save(con, me, i, f, v, now):
    """f = name, kind, day, until, emergency, note (and shared for a new item); v = date, amount, rate, payment."""
    if v["payment"] and v["payment"] <= round(v["amount"] * v["rate"] / 1200):
        raise UserError("The instalment does not even cover the interest: check rate and amount")
    if i is None:
        pos = con.execute("SELECT COALESCE(MAX(pos),-1)+1 FROM wealth").fetchone()[0]
        i = con.execute("INSERT INTO wealth(owner,name,kind,day,until,emergency,note,pos,currency) VALUES(?,?,?,?,?,?,?,?,?)",
                        (None if f["shared"] else me, f["name"], f["kind"], f["day"], f["until"], f["emergency"], f["note"], pos, f.get("currency"))).lastrowid
    else:
        find(con, me, i)
        values = [dict(r) for r in con.execute("SELECT * FROM wealth_values WHERE item=? ORDER BY date", (i,))]
        was = con.execute("SELECT * FROM wealth WHERE id=?", (i,)).fetchone()
        day = was["day"]
        if (was["kind"] == "investment") != (f["kind"] == "investment"):
            raise UserError("Invalid request")
        con.execute("UPDATE wealth SET name=?,kind=?,day=?,until=?,emergency=?,note=? WHERE id=?",
                    (f["name"], f["kind"], f["day"], f["until"], f["emergency"], f["note"], i))
        past = [x for x in values if x["date"] <= v["date"]]
        if past and was["kind"] == "investment":
            if portfolio.cash_at(portfolio.load(con, {"id": i, "values": values}), v["date"]) == v["amount"]:
                return i
        elif past and (past[-1]["rate"], past[-1]["payment"]) == (v["rate"], v["payment"]) \
                and worth({"kind": was["kind"], "values": past, "day": day, "flows": personal.flows(con, i)}, dt.date.fromisoformat(v["date"])) == v["amount"] and day == f["day"]:
            return i                    # only the description has changed: the value keeps its date
    con.execute("INSERT OR REPLACE INTO wealth_values(item,date,amount,rate,payment,at) VALUES(?,?,?,?,?,?)", (i, v["date"], v["amount"], v["rate"], v["payment"], now))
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
    personal.keep_only(con, me)
    others = "(SELECT id FROM wealth WHERE owner IS NOT NULL AND owner IS NOT ?)"
    con.execute(f"DELETE FROM prices WHERE holding IN (SELECT id FROM holdings WHERE item IN {others})", (me,))
    for t in ("wealth_values", "ops", "plans", "holdings", "fixed_targets"):
        con.execute(f"DELETE FROM {t} WHERE item IN {others}", (me,))
    con.execute("DELETE FROM wealth WHERE owner IS NOT NULL AND owner IS NOT ?", (me,))
    con.execute("DELETE FROM rates WHERE currency NOT IN (SELECT currency FROM wealth WHERE currency IS NOT NULL UNION SELECT quoted FROM holdings WHERE quoted IS NOT NULL)")
