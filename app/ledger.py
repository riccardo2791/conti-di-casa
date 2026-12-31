"""All the maths, in cents. No network access: it only receives the database connection.

The identity the whole ledger rests on:
  accounts + credits - debts  =  savings + category leftovers
                                 + budget of the days still to come this month + fixed costs not charged yet
The difference between the two sides is "check": zero when every movement has been recorded.
"""
import calendar
import datetime as dt
from decimal import ROUND_HALF_UP, Decimal


def ym(d):
    return f"{d.year}-{d.month:02d}"


def add_months(m, n):
    y, k = int(m[:4]), int(m[5:]) - 1 + n
    return f"{y + k // 12}-{k % 12 + 1:02d}"


def months(a, b):
    out = []
    while a <= b:
        out.append(a)
        a = add_months(a, 1)
    return out


def days_in(m):
    return calendar.monthrange(int(m[:4]), int(m[5:]))[1]


def at(series, m, default=None):
    """Value in force in month m; series = [(first month, value)] in order."""
    val = default
    for start, v in series:
        if start > m:
            break
        val = v
    return val


def rnd(x):
    return int(Decimal(str(x)).quantize(Decimal(1), ROUND_HALF_UP))


def quota(salary, share, vouchers, step):
    """Monthly share for the joint account: salary x % - deduction, rounded to the step (cents)."""
    raw = Decimal(salary) * Decimal(str(share)) / 100 - vouchers
    return rnd(raw / step) * step if step else rnd(raw)


def rows(con, sql, *a):
    return [dict(r) for r in con.execute(sql, a)]


def account_balances(con, today, start):
    """Accounts with their current balance.

    The balance written by hand is an anchor: from that moment on it moves with every movement that names the account.
    Movements dated before the anchor, or recorded before it, are already part of the balance written by hand.
    """
    accounts = rows(con, "SELECT * FROM accounts ORDER BY pos,id")
    fixed = {f["id"]: f for f in rows(con, "SELECT * FROM fixed")}
    amounts, payers = {}, {}
    for r in con.execute("SELECT * FROM fixed_amounts ORDER BY month"):
        amounts.setdefault(r["fixed"], []).append((r["month"], r["amount"]))
    for r in con.execute("SELECT * FROM fixed_accounts ORDER BY month"):
        payers.setdefault(r["fixed"], []).append((r["month"], r["account"]))
    for a in accounts:
        checked = dt.date.fromtimestamp(a["at"]) if a["at"] else dt.date.min
        q = lambda table, col, sign: sign * con.execute(
            f"SELECT COALESCE(SUM(amount),0) FROM {table} WHERE {col}=? AND at>? AND date>=?",
            (a["id"], a["at"] or 0, checked.isoformat())).fetchone()[0]
        flow = q("tx", "account", -1) + q("deposits", "account", 1) + q("extras", "account", -1) + q("moves", "src", -1) + q("moves", "dst", 1)
        for i, series in payers.items():
            for m in months(max(start, ym(checked)) if a["at"] else start, ym(today)):
                day = dt.date(int(m[:4]), int(m[5:]), min(fixed[i]["day"], days_in(m)))
                if at(series, m) == a["id"] and checked < day <= today:
                    flow -= at(amounts.get(i, []), m, 0)
        a["checked"] = checked.isoformat()
        a["balance"] += -flow if a["kind"] == "debt" else flow      # spending with a debt account (a credit card) raises the debt
    return accounts


def compute(con, today, year=None):
    S = {r["key"]: r["value"] for r in con.execute("SELECT * FROM settings")}
    if "start" not in S:
        return {"empty": True, "real_today": today.isoformat()}
    start = S["start"]
    first = dt.date(int(start[:4]), int(start[5:]), 1)
    real_today, today = today, max(today, first)
    cur = ym(today)
    year = max(int(start[:4]), min(int(year or today.year), today.year + 1))

    cats = rows(con, "SELECT * FROM categories ORDER BY pos,id")
    fixed = rows(con, "SELECT * FROM fixed ORDER BY pos,id")
    people = rows(con, "SELECT * FROM people ORDER BY pos,id")
    for t, k, items in (("budgets", "cat", cats), ("fixed_amounts", "fixed", fixed)):
        ser = {}
        for r in con.execute(f"SELECT * FROM {t} ORDER BY month"):
            ser.setdefault(r[k], []).append((r["month"], r["amount"]))
        for i in items:
            i["series"] = ser.get(i["id"], [])
    terms = {}
    for r in rows(con, "SELECT * FROM terms ORDER BY month"):
        terms.setdefault(r["person"], []).append((r["month"], r))
    for p in people:
        p["series"] = terms.get(p["id"], [])

    spent, moved = {}, {}
    for r in con.execute("SELECT cat,substr(date,1,7) m,SUM(amount) a FROM tx GROUP BY 1,2"):
        spent[(r["cat"], r["m"])] = r["a"]
    for r in con.execute("SELECT src,dst,substr(date,1,7) m,SUM(amount) a FROM transfers GROUP BY 1,2,3"):
        moved[(r["src"], r["m"])] = moved.get((r["src"], r["m"]), 0) - r["a"]
        moved[(r["dst"], r["m"])] = moved.get((r["dst"], r["m"]), 0) + r["a"]
    paid_in = {}
    for r in con.execute("SELECT person,substr(date,1,7) m,SUM(amount) a FROM deposits GROUP BY 1,2"):
        paid_in[(r["person"], r["m"])] = r["a"]
    extra = {r["m"]: r["a"] for r in con.execute("SELECT substr(date,1,7) m,SUM(amount) a FROM extras GROUP BY 1")}

    def bud(c, m):
        return at(c["series"], m, 0)

    def fix(f, m):
        return at(f["series"], m, 0)

    def fixed_paid(f, m):
        """A fixed cost counts only from the day it is charged."""
        if m < cur:
            return fix(f, m)
        if m > cur or real_today < first or today.day < min(f["day"], days_in(m)):
            return 0
        return fix(f, m)

    past = months(start, cur)            # from the first month to the current one, included
    ymonths = [m for m in months(f"{year}-01", f"{year}-12")]
    frac = Decimal(today.day) / days_in(cur)

    # ---- categories
    out_cats, today_total, end_total = [], Decimal(0), 0
    for c in cats:
        carry = c["opening"] + sum(bud(c, m) - spent.get((c["id"], m), 0) + moved.get((c["id"], m), 0) for m in past[:-1])
        b, s, mv = bud(c, cur), spent.get((c["id"], cur), 0), moved.get((c["id"], cur), 0)
        now = Decimal(carry + mv - s) + b * frac
        end = carry + mv + b - s
        # series for the chosen year
        run = c["opening"] + sum(bud(c, m) - spent.get((c["id"], m), 0) + moved.get((c["id"], m), 0)
                                 for m in months(start, add_months(f"{year}-01", -1)))
        ser = {"opening": run, "budget": [], "spent": [], "moved": [], "left": []}
        for m in ymonths:
            on = m >= start
            bb = bud(c, m) if on else 0
            ss, mm = spent.get((c["id"], m), 0), moved.get((c["id"], m), 0)
            run += bb - ss + mm if on else 0
            ser["budget"].append(bb); ser["spent"].append(ss); ser["moved"].append(mm); ser["left"].append(run)
        today_total += now
        end_total += end
        daily = Decimal(sum(bud(c, m) for m in ymonths if m >= start)) / (366 if calendar.isleap(year) else 365)
        out_cats.append({"id": c["id"], "name": c["name"], "core": c["core"], "fund": c["fund"], "archived": c["archived"],
                         "opening0": c["opening"], "budget": b, "carry": carry + mv, "spent": s, "today": rnd(now), "end": end,
                         "days": rnd(now / daily) if daily else None, "year": ser,
                         "used": con.execute("SELECT COUNT(*) n FROM tx WHERE cat=?", (c["id"],)).fetchone()["n"]})

    cat_budget = lambda m: sum(bud(c, m) for c in cats)
    fix_total = lambda m: sum(fix(f, m) for f in fixed)
    b_cur = cat_budget(cur)
    unpaid = sum(fix(f, cur) - fixed_paid(f, cur) for f in fixed)

    # ---- savings: opening + deposits - budgets of every month started - one-off costs
    dep_all = sum(a for (p, m), a in paid_in.items() if m <= cur)
    savings = int(S.get("savings", 0)) + dep_all - sum(cat_budget(m) + fix_total(m) for m in past) \
        - sum(a for m, a in extra.items() if m <= cur)
    accounts = account_balances(con, real_today, start)
    money = sum(-a["balance"] if a["kind"] == "debt" else a["balance"] for a in accounts)
    total = money - savings
    now_balance = Decimal(total - unpaid) - b_cur * (1 - frac)
    balance = {"money": money, "savings": savings, "total": total, "unpaid": unpaid, "after_fixed": total - unpaid,
               "to_mature": rnd(b_cur * (1 - frac)), "today": rnd(now_balance), "residuals": rnd(today_total),
               "check": rnd(now_balance - today_total),
               "core": rnd(sum((Decimal(c["carry"] - c["spent"]) + c["budget"] * frac for c in out_cats if c["core"]), Decimal(0)))}

    # ---- people
    out_people = []
    for p in people:
        t = at(p["series"], cur) or (p["series"][0][1] if p["series"] else None)
        mm = []
        for m in ymonths:
            tm = at(p["series"], m)
            q = 0
            if tm and m >= start:
                q = tm["quota"] * (2 if str(int(m[5:])) in tm["doubles"].split(",") else 1)
            mm.append({"in": paid_in.get((p["id"], m), 0), "quota": q})
        out_people.append({"id": p["id"], "name": p["name"], "terms": t, "months": mm})

    # ---- fixed costs
    payer = {}
    for r in con.execute("SELECT * FROM fixed_accounts WHERE month<=? ORDER BY month", (cur,)):
        payer[r["fixed"]] = r["account"]
    out_fixed = [{"id": f["id"], "name": f["name"], "day": f["day"], "invest": f["invest"], "amount": fix(f, cur), "account": payer.get(f["id"]),
                  "paid": real_today >= first and today.day >= min(f["day"], days_in(cur)),
                  "year": {"plan": [fix(f, m) if m >= start else 0 for m in ymonths],
                           "paid": [fixed_paid(f, m) if m >= start else 0 for m in ymonths]}} for f in fixed]

    # ---- plan for the year (always 12 months, even if the ledger starts mid-year) and actuals
    bonus = int(S.get("bonus", 0))
    full = [max(m, start) for m in ymonths]
    plan = [cat_budget(m) + fix_total(m) for m in full]
    invest = sum(fix(f, m) for f in fixed if f["invest"] for m in full)
    earn = common = personal = 0
    ref = min(max(cur, f"{year}-01"), f"{year}-12")
    for p in people:
        t = at(p["series"], ref)
        if t:
            earn += t["salary"] * t["months"]
            common += t["quota"] * t["months"]
            personal += (t["salary"] - t["quota"]) * t["months"]
    margin = common + bonus - sum(plan)
    annual = {"plan_total": sum(plan), "invest": invest, "earn": earn, "common": common, "personal": personal,
              "bonus": bonus, "margin": margin, "saving": margin + invest,
              "saving_pct": round((margin + invest) / earn * 100, 2) if earn else 0,
              "saving_all_pct": round((margin + invest + personal) / earn * 100, 2) if earn else 0,
              "goal": float(S.get("goal", 20)), "opening_savings": int(S.get("savings", 0))}
    ein = sum(x["in"] for p in out_people for x in p["months"])
    espent = sum(sum(c["year"]["spent"]) for c in out_cats)
    efix = sum(sum(f["year"]["paid"]) for f in out_fixed if not f["invest"])
    einv = sum(sum(f["year"]["paid"]) for f in out_fixed if f["invest"])
    eext = sum(a for m, a in extra.items() if m[:4] == str(year))
    actual = {"in": ein, "spent": espent, "fixed": efix, "invest": einv, "extras": eext,
              "net": ein - espent - efix - eext, "net_pct": round((ein - espent - efix - eext) / ein * 100, 2) if ein else None}

    return {"today": today.isoformat(), "real_today": real_today.isoformat(), "start": start, "month": cur, "year": year,
            "years": list(range(int(start[:4]), today.year + 2)), "cats": out_cats, "fixed": out_fixed, "people": out_people,
            "accounts": accounts, "balance": balance, "annual": annual, "actual": actual,
            "day_frac": float(frac), "currency": S.get("currency", "EUR")}
