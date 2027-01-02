"""A made-up family to show the app around: DEMO=it or DEMO=en.

The demo lives in a temporary folder and never opens the data volume. Everything can be tried and changed; every night, or
with a button, it goes back to how it was. What reaches outside, and what concerns accounts and copies, is switched off.
"""
import datetime as dt
import math
import random

import market
import personal
import portfolio
import users
import wealth
from ledger import add_months, days_in, months, ym

MONTHS = 14
NAMES = ("Anna", "Marco")
CATALOG = [      # invented: symbol, ISIN, Italian and English name, class, price, growth in a year, swing, quoted on 100
    ("MONDO", "XX0000000018", "ETF Azionario Mondo (esempio)", "World Shares ETF (example)", "stocks", 92.0, .09, .035, 0),
    ("EUROPA", "XX0000000026", "ETF Azionario Europa (esempio)", "Europe Shares ETF (example)", "stocks", 61.0, .06, .045, 0),
    ("OBBLIG", "XX0000000034", "ETF Obbligazioni (esempio)", "Bonds ETF (example)", "bonds", 48.0, .02, .01, 0),
    ("ORO", "XX0000000042", "ETC Oro (esempio)", "Gold ETC (example)", "commodities", 75.0, .07, .05, 0),
    ("TITOLO34", "XX0000000059", "Titolo di Stato 3,5% 2034 (esempio)", "Government bond 3.5% 2034 (example)", "bonds", 98.5, .01, .015, 1)]
CLOSED = "/api/admin/", "/api/restore", "/api/me", "/api/users/"


def price(symbol, day):
    """The same day always has the same price."""
    s = next((c for c in CATALOG if c[0] == symbol), None)
    if not s:
        return None
    n = (day - dt.date(2026, 1, 1)).days
    return round(s[5] * (1 + s[6] * n / 365 + s[7] * (math.sin(n / 23) + .4 * math.sin(n / 5 + len(symbol)))), 2)


def switch_on(lang):
    """Prices come from here instead of the internet, and there is no email."""
    def latest(symbol, currency):
        p = price(symbol, dt.date.today())
        return (dt.date.today(), p) if p else None

    def price_at(symbol, when, currency):
        p = price(symbol, when.date()) if when <= dt.datetime.now() else None
        return (when.date(), p) if p else None

    def search(text, currency):
        found = [{"symbol": c[0], "isin": c[1], "name": c[2 if lang == "it" else 3], "market": "Demo", "class": c[4], "currency": currency, "price": price(c[0], dt.date.today()),
                  "usable": True, "per100": bool(c[8])} for c in CATALOG]
        return [f for f in found if text.lower() in (f["name"] + f["symbol"] + f["isin"]).lower()] or found

    def history(currency, base, since):
        days = [since + dt.timedelta(days=n) for n in range((dt.date.today() - since).days + 1)]
        return [(d, round(.9 * (1 + .05 * math.sin(d.toordinal() / 60 + len(currency + base))), 4)) for d in days]
    market.latest, market.price_at, market.search, market.history = latest, price_at, search, history
    users.ENV_MAIL.update(dict.fromkeys(users.ENV_MAIL, ""))


def fill(con, app, lang):
    """app = the server, whose functions check everything as if it had been typed in."""
    def say(it, en):
        return it if lang == "it" else en

    def on(m, day):
        return dt.date(int(m[:4]), int(m[5:]), min(day, days_in(m)))
    rnd, today = random.Random(7), app.today()
    now, this = ym(today), app.now()
    start = add_months(now, -MONTHS + 1)
    con.execute("DELETE FROM wealth")
    con.execute("DELETE FROM wealth_months")
    con.execute("DELETE FROM server")
    con.execute("DELETE FROM users")
    app.wipe(con)
    for k, v in (("start", start), ("currency", "EUR"), ("goal", 20), ("bonus", 120000), ("savings", 0)):
        app.put(con, k, v)
    who, people = [], []
    for i, n in enumerate(NAMES):
        people.append(app.save_person(con, None, {"name": n, "salary": (185000, 210000)[i], "months": 13, "share": 80, "from": start}))
        who.append(con.execute("INSERT INTO users(name,email,password,status,created,admin) VALUES(?,?,?,'active',?,?)",
                               (n, f"{n.lower()}@example.com", users.hash_password(users.secrets.token_hex(16)), this, int(i == 0))).lastrowid)

    def account(name, balance):
        return app.save_account(con, None, {"name": name, "kind": "account", "balance": balance}, NAMES[0])
    bank = account(say("Conto corrente", "Current account"), 684000)
    card = account(say("Carta prepagata", "Prepaid card"), 21500)
    cash = account(say("Contanti", "Cash"), 12000)
    account(say("Conto risparmio", "Savings account"), 950000)

    def category(it, en, budget, **more):
        return app.save_category(con, None, {"name": say(it, en), "budget": budget, "from": start, **more})
    food = category("Spesa e casa", "Food and home", 55000, core=True)
    fun = category("Tempo libero", "Free time", 20000, core=True)
    bills = category("Bollette", "Bills", 18000)
    repairs = category("Manutenzione", "Repairs", 12000)
    trips = category("Vacanze", "Holidays", 25000, fund=True)

    def fixed(it, en, amount, day, **more):
        return app.save_fixed(con, None, {"name": say(it, en), "amount": amount, "day": day, "account": bank, "from": start, **more})
    fixed("Mutuo", "Mortgage", 72000, 5)
    fixed("Internet e telefoni", "Internet and phones", 4800, 18)
    fixed("Assicurazioni", "Insurance", 6500, 15)
    fund = fixed("PAC", "Savings plan", 30000, 10, invest=True)

    def entry(kind, day, **f):
        if day <= today:
            app.save_entry(con, kind, None, {"date": day.isoformat(), **f}, rnd.choice(NAMES))
    shops = say(["Supermercato", "Mercato", "Farmacia", "Detersivi", "Panetteria"], ["Supermarket", "Market", "Pharmacy", "Cleaning", "Bakery"])
    fun_notes = say(["Pizza", "Cinema", "Libri", "Cena fuori", "Museo"], ["Pizza", "Cinema", "Books", "Dinner out", "Museum"])
    for m in months(start, now):
        for p, amount in enumerate((148000, 168000)):
            entry("deposits", on(m, 1), person=people[p], amount=amount, account=bank)
        for d in sorted(rnd.sample(range(1, 29), 8)):
            entry("tx", on(m, d), cat=food, amount=rnd.randint(2800, 9800), note=rnd.choice(shops), account=rnd.choice((bank, bank, card)))
        for d in sorted(rnd.sample(range(1, 29), 4)):
            entry("tx", on(m, d), cat=fun, amount=rnd.randint(1400, 7200), note=rnd.choice(fun_notes), account=rnd.choice((card, cash, bank)))
        entry("tx", on(m, 12), cat=bills, amount=rnd.randint(6500, 11000), note=say("Luce", "Electricity"), account=bank)
        entry("tx", on(m, 20), cat=bills, amount=rnd.randint(3000, 9500), note=say("Gas", "Gas"), account=bank)
        if rnd.random() < .4:
            entry("tx", on(m, 16), cat=repairs, amount=rnd.randint(4000, 19000), note=say("Idraulico", "Plumber"), account=bank)
        if m[5:] == "08":
            entry("tx", on(m, 9), cat=trips, amount=124000, note=say("Casa al mare", "House by the sea"), account=bank)
        entry("moves", on(m, 2), src=bank, dst=card, amount=10000, note=say("Ricarica carta", "Card top-up"))
    entry("extras", on(add_months(now, -3), 14), amount=42000, note=say("Gomme dell'auto", "Car tyres"), account=bank)
    entry("extras", on(add_months(now, -5), 22), amount=-31000, note=say("Rimborso fiscale", "Tax refund"), account=bank)
    entry("transfers", on(add_months(now, -2), 8), src=fun, dst=repairs, amount=5000, note=say("Serviva per l'idraulico", "Needed for the plumber"))
    app.save_recurring(con, None, {"src": bank, "dst": card, "amount": 10000, "note": say("Ricarica carta", "Card top-up"), "every": 1, "date": on(add_months(now, 1), 2).isoformat()}, NAMES[0])
    app.put(con, "savings", app.compute(con, today)["balance"]["check"])          # everything reconciles

    first, old = on(add_months(start, -1), 28), this - MONTHS * 31 * 86400

    def item(me, kind, it, en, amount, when=first, **f):
        v = {"date": when.isoformat(), "amount": amount, "rate": f.pop("rate", 0), "payment": f.pop("payment", 0)}
        return wealth.save(con, me, None, {"name": say(it, en), "kind": kind, "shared": me == 0, "day": None, "until": None, "emergency": 0, "note": "", **f}, v, old)
    shared, (anna, marco) = 0, who
    home = item(shared, "home", "Casa", "House", 24000000)
    con.execute("INSERT INTO wealth_values(item,date,amount,at) VALUES(?,?,?,?)", (home, on(add_months(now, -4), 10).isoformat(), 24500000, old))
    item(shared, "mortgage", "Mutuo", "Mortgage", 12850000, rate=2.6, payment=72000, day=5)
    item(shared, "deposit", "Conto deposito", "Time deposit", 800000, until=(today + dt.timedelta(days=200)).isoformat(), emergency=1)
    broker = item(shared, "investment", "Conto titoli", "Investment account", 45000)
    purse = item(anna, "account", "Conto di Anna", "Anna's account", 320000, emergency=1)
    pension = item(anna, "pension", "Fondo pensione", "Pension fund", 1720000)
    own_broker = item(anna, "investment", "Titoli di Anna", "Anna's investments", 60000)
    item(marco, "pension", "TFR", "Severance pay", 1540000)
    item(marco, "deposit", "Risparmi di Marco", "Marco's savings", 510000)
    # Anna's own movements
    nothing = dict.fromkeys(("src", "dst", "box_src", "box_dst", "person", "common", "label", "there"))
    tags = {en: personal.save_label(con, anna, None, say(it, en)) for it, en in (("Pranzi", "Lunches"), ("Vestiti", "Clothes"), ("Sport", "Sport"), ("Regali", "Presents"))}

    def own(kind, day, amount, note="", **f):
        if day <= today:
            personal.record(con, anna, NAMES[0], {**nothing, "kind": kind, "amount": amount, "note": note, "title": "", **f}, day.isoformat(), this)
    for m in months(start, now):
        own("in", on(m, 1), 37000, say("Stipendio, la mia parte", "Salary, my part"), dst=purse)
        for d in sorted(rnd.sample(range(1, 29), 5)):
            own("out", on(m, d), rnd.randint(700, 1600), src=purse, label=tags["Lunches"])
        own("out", on(m, 7), 4500, say("Piscina", "Swimming pool"), src=purse, label=tags["Sport"])
        if rnd.random() < .5:
            own("out", on(m, 17), rnd.randint(2500, 9000), src=purse, label=tags[rnd.choice(("Clothes", "Presents"))])
        own("transfer", on(m, 3), 8000, src=purse, dst=own_broker)
    for n, m in enumerate(months(start, now)):
        if n % 3 == 2:
            con.execute("INSERT INTO wealth_values(item,date,amount,at) VALUES(?,?,?,?)", (pension, on(m, 1).isoformat(), 1720000 + n * 13500, old))

    def security(where, symbol, **more):
        c = next(c for c in CATALOG if c[0] == symbol)
        i = con.execute("INSERT INTO holdings(item,name,isin,symbol,class,per100,maturity,coupon) VALUES(?,?,?,?,?,?,?,?)",
                        (where, c[2 if lang == "it" else 3], c[1], symbol, c[4], c[8], more.get("maturity"), more.get("coupon"))).lastrowid
        for m in months(add_months(start, -1), now):
            day = min(today, on(m, 31))
            portfolio.set_price(con, i, day.isoformat(), price(symbol, day))
        return i

    def trade(where, h, symbol, kind, day, units, **f):
        if day <= today:
            portfolio.save_op(con, where, None, {"holding": h, "date": day.isoformat(), "kind": kind, "units": units, "price": price(symbol, day), "amount": 0, "fee": 0, "tax": 0, "note": "", **f}, this)
    world, bond, gold = security(broker, "MONDO"), security(broker, "TITOLO34", maturity="2034-03-01", coupon=3.5), security(own_broker, "ORO")
    trade(broker, world, "MONDO", "opening", first, 64)
    trade(broker, bond, "TITOLO34", "opening", first, 4000)
    trade(own_broker, gold, "ORO", "opening", first, 30)
    con.execute("INSERT INTO fixed_targets VALUES(?,?,?)", (fund, broker, start))
    portfolio.run_transfers(con, today, this)
    for m in months(start, now):
        trade(broker, world, "MONDO", "buy", on(m, 12), math.floor(298 / price("MONDO", on(m, 12))), fee=150, auto=1)
        if m[5:] in ("03", "09") and on(m, 1) <= today:
            portfolio.save_op(con, broker, None, {"holding": bond, "date": on(m, 1).isoformat(), "kind": "income", "units": None, "price": None, "amount": 7000, "fee": 0, "tax": 875, "note": ""}, this)
    nxt = portfolio.first_month(12, today + dt.timedelta(days=1))
    con.execute("INSERT INTO plans(item,holding,amount,day,time,fee,whole,next) VALUES(?,?,30000,12,'15:00',150,1,?)", (broker, world, nxt))
    final = wealth.total(wealth.accounts(con, today))
    for n, m in enumerate(months(start, now)):
        con.execute("INSERT OR REPLACE INTO wealth_months(month,accounts,other) VALUES(?,?,0)", (m, round(final * (.62 + .38 * n / (MONTHS - 1)) + rnd.randint(-25000, 25000))))
    wealth.remember(con, today)
    return who
