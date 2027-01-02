"""Exchange rates. An investment account can be in another currency, and so can the exchange where a security is quoted.

Amounts stay in the currency of their account and are converted only to be added to the rest, at the rate of each day.
A rate says how much one unit of a currency is worth in the currency of the budget.
"""
import bisect
import datetime as dt
import re

import market
from users import UserError

SCHEMA = """
CREATE TABLE IF NOT EXISTS rates(currency TEXT NOT NULL, base TEXT NOT NULL, date TEXT NOT NULL, rate REAL NOT NULL, PRIMARY KEY(currency,base,date));
"""
CODE = re.compile(r"[A-Z]{3}", re.ASCII)


def base(con):
    r = con.execute("SELECT value FROM settings WHERE key='currency'").fetchone()
    return r[0] if r else "EUR"


def code(v):
    if not isinstance(v, str) or not CODE.fullmatch(v):
        raise UserError("Invalid currency")
    return v


def series(con, currency):
    """Every known rate in order of date; None for the currency of the budget."""
    b = base(con)
    if not currency or currency == b:
        return None
    rows = con.execute("SELECT date,rate FROM rates WHERE currency=? AND base=? ORDER BY date", (currency, b)).fetchall()
    return [r[0] for r in rows], [r[1] for r in rows]


def at(s, when="9999"):
    """The rate of a day, or the last one before it; the first one known for the days before that."""
    if not s or not s[0]:
        return 1.0
    return s[1][max(0, bisect.bisect_right(s[0], when) - 1)]


def factor(con, one, other, when):
    """How much one unit of a currency is worth in another (None = the one of the budget)."""
    return 1.0 if one == other else at(series(con, one), when) / at(series(con, other), when)


def known(con, currency):
    s = series(con, currency)
    return s is None or bool(s[0])


def put(con, currency, date, rate):
    con.execute("INSERT OR REPLACE INTO rates VALUES(?,?,?,?)", (currency, base(con), date, rate))


def used(con):
    """{currency: first day it is needed from}"""
    found = {}
    for c, d in con.execute("""SELECT currency,MIN(d) FROM (
        SELECT w.currency,v.date d FROM wealth w JOIN wealth_values v ON v.item=w.id UNION ALL SELECT w.currency,o.date FROM wealth w JOIN ops o ON o.item=w.id
        UNION ALL SELECT h.quoted,o.date FROM holdings h JOIN ops o ON o.holding=h.id UNION ALL SELECT quoted,'9999' FROM holdings) WHERE currency IS NOT NULL GROUP BY currency"""):
        found[c] = d
    return found


def missing(con, wanted, today):
    """[(currency, first day to ask for)] for {currency: first day needed}: nothing when everything is already here up to today."""
    todo = []
    for c, d in wanted.items():
        s = series(con, c)
        if s is None:
            continue
        d = min(d, today.isoformat())
        if not s[0] or s[0][0] > d:
            todo.append((c, dt.date.fromisoformat(d)))
        elif s[0][-1] < today.isoformat():
            todo.append((c, dt.date.fromisoformat(s[0][-1])))
    return todo


def ask(todo, b):
    """Goes to the internet, so never while the data are locked. What does not answer is left out."""
    found = []
    for c, since in todo:
        try:
            got = market.history(c, b, since)
        except UserError:
            continue
        if got and got[0][0] > since:                 # weekends and holidays: the first rate also holds for the days before
            got.insert(0, (since, got[0][1]))
        found += [(c, d.isoformat(), r) for d, r in got]
    return found


def store(con, found, b):
    if base(con) == b:
        for c, d, r in found:
            put(con, c, d, r)
