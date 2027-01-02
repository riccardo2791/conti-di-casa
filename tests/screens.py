"""Uses the app in a real browser, as a person would: every page, every window, and the main things to do.

Needs Playwright:  pip install playwright && playwright install chromium
Run with:          python3 tests/screens.py [folder for the screenshots]
It makes its own data in a temporary folder, with made-up prices, and connects to nothing outside.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

APP = Path(__file__).resolve().parents[1] / "app"
SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else None
PORT = 8953
URL = f"http://127.0.0.1:{PORT}"
LEAVE = re.compile("Sign out|Esci|Export|Esporta|Download|Scarica|Load a full|Carica una|Restore|Ripristina|Update the prices|Aggiorna i prezzi|Open |Apri ")
problems = []


class Prices(BaseHTTPRequestHandler):
    def do_GET(self):
        now = int(time.time())
        c, p = ("USD", 120.0) if "ACME" in self.path else ("EUR", 0.9) if "USDEUR" in self.path else ("EUR", 110.0)
        a = {"quotes": [{"symbol": "WRLD.MI", "longname": "World ETF", "quoteType": "ETF", "exchDisp": "Milan"},
                         {"symbol": "ACME", "longname": "Acme Inc", "quoteType": "EQUITY", "exchDisp": "New York"}]} if "search" in self.path else \
            {"chart": {"result": [{"meta": {"currency": c, "regularMarketPrice": p, "regularMarketTime": now}, "timestamp": [now], "indicators": {"quote": [{"open": [p], "close": [p]}]}}]}}
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(a).encode())

    def log_message(self, *a):
        pass


def check(ok, what):
    print("ok  " if ok else "FAIL", what, flush=True)
    if not ok:
        problems.append(what)


def setup():
    start = time.strftime("%Y-%m")
    body = {"start": start, "currency": "EUR", "goal": 20, "bonus": 0, "account": {"name": "Anna", "email": "anna@example.com", "password": "secret-anna"},
            "people": [{"name": "Anna", "salary": 200000}, {"name": "Luca", "salary": 180000}],
            "categories": [{"name": "Food", "budget": 60000, "core": True}, {"name": "Holidays", "budget": 20000, "fund": True}],
            "fixed": [{"name": "Rent", "amount": 70000, "day": 1}, {"name": "Fund", "amount": 10000, "day": 28, "invest": True}],
            "accounts": [{"name": "Bank", "kind": "account", "balance": 500000}, {"name": "Card", "kind": "account", "balance": 10000}], "fixed_account": 0}
    urllib.request.urlopen(urllib.request.Request(URL + "/api/setup", json.dumps(body).encode(), {"Content-Type": "application/json"}))


def visit(g, lang):
    def shown(where):
        text = g.inner_text("body")
        bad = re.search(r"undefined|NaN|\[object|Invalid Date|\{\w+\}", text)
        if bad:
            check(False, f"{lang}, {where}: '{bad.group()}' on the screen")
        if g.evaluate("document.documentElement.scrollWidth>innerWidth+1"):
            check(False, f"{lang}, {where}: wider than the phone")

    def picture(name):
        if SHOTS:
            SHOTS.mkdir(exist_ok=True)
            g.screenshot(path=SHOTS / f"{lang}-{name}.png", full_page=True)

    def fill(**f):
        for k, v in f.items():
            e = g.locator(f'#dlg [name="{k}"]')
            if e.first.get_attribute("type") == "radio":
                g.evaluate("([k,v])=>document.querySelector(`#dlg [name='${k}'][value='${v}']`).click()", [k, v])
            elif e.evaluate("e=>e.tagName") == "SELECT":
                e.select_option(v)
            else:
                e.fill(v)

    def save(what):
        g.click("#dlg .main")
        g.wait_for_timeout(500)
        err = g.locator("#dlg .err")
        still = g.evaluate("document.querySelector('#dlg').open") and err.count() and err.first.inner_text()
        check(not still, f"{lang}, {what}{': ' + still if still else ''}")
        if still:
            g.keyboard.press("Escape")

    state = lambda: g.evaluate("api('/api/state')")
    tab = lambda v: (g.click(f'#nav [data-v="{v}"]'), g.wait_for_timeout(250))
    wealth = lambda: (tab("accounts"), g.click('[data-w="on"]'), g.wait_for_timeout(600))

    g.goto(URL)
    g.fill("[name=who]", "Anna")
    g.fill("[name=password]", "secret-anna")
    picture("sign-in")
    g.click("button.main")
    g.wait_for_selector("#nav [data-v=today]")
    g.wait_for_timeout(400)
    before = state()

    g.click("#add")
    fill(amount="12,50", cat=str(before["cats"][0]["id"]), account=str(before["accounts"][0]["id"]))
    save("an expense")
    now = state()
    check(now["accounts"][0]["balance"] == before["accounts"][0]["balance"] - 1250 and now["balance"]["check"] == 0, f"{lang}, the expense leaves the account and everything reconciles")
    tab("movements")
    g.click("[data-seg=deposits]")
    g.click("#add")
    fill(amount="100", account=str(before["accounts"][0]["id"]))
    save("a deposit")
    g.click("[data-seg=moves]")
    g.click("#add")
    fill(amount="50", src=str(before["accounts"][0]["id"]), dst=str(before["accounts"][1]["id"]), every="1")
    save("a move that repeats")
    later = state()
    check([a["balance"] for a in later["accounts"]] == [now["accounts"][0]["balance"] + 10000 - 5000, now["accounts"][1]["balance"] + 5000] and later["recurring"], f"{lang}, deposit and move change the balances")

    def item(kind, **f):
        wealth()
        g.click("#add")
        fill(kind=kind, whose="shared")
        g.click("#dlg .main")
        g.wait_for_selector("#dlg [name=amount]")
        fill(**f)
        save(f"wealth: {kind}")
    item("home", amount="200000")
    item("mortgage", amount="100000", payment="500", rate="2,5", day="15")
    item("investment", amount="1000", name=f"Broker {lang}")
    g.click("#add")
    g.fill("#q", "IE00B4L5Y983")
    g.click("[data-find]")
    g.click('#hits [data-i="0"]')
    save("a security found by ISIN")
    g.wait_for_selector("#dlg [data-o=buy]")
    g.click("#dlg [data-o=buy]")
    fill(units="5", price="100")
    save("a purchase")
    g.click("[data-w=newplan]")
    fill(amount="100", day="28", time="15:00")
    save("an automatic purchase")
    folio = next(r for r in g.evaluate("api('/api/wealth')")["shared"]["rows"] if r["name"] == f"Broker {lang}")
    check((folio["portfolio"]["cash"], folio["amount"]) == (50000, 50000 + 55000), f"{lang}, cash and securities add up")

    def add(text, n, **f):
        g.click("#add")
        g.fill("#q", text)
        g.click("[data-find]")
        g.click(f'#hits [data-i="{n}"]')
        save("a security")
        g.wait_for_selector("#dlg [data-o=buy]")
        picture("holding")
        g.click("#dlg [data-o=buy]")
        fill(**f)
        picture("buy")
        save("a purchase")
    add("Acme", 1, units="2", price="100", fx="0,8")                # dollars paid with the euro of the account
    folio = next(r for r in g.evaluate("api('/api/wealth')")["shared"]["rows"] if r["name"] == f"Broker {lang}")["portfolio"]
    acme = next(h for h in folio["holdings"] if h["name"] == "Acme Inc")
    check((folio["cash"], acme["cost"], acme["value"], acme["home"]["gain"], acme["home"]["exchange"]) == (34000, 16000, 21600, 5600, 2000), f"{lang}, a security in dollars in an account in euro")
    item("investment", amount="0", name=f"Dollars {lang}", currency="USD")
    g.click('[data-k="deposit"]')
    fill(amount="1000", home="950")
    picture("deposit")
    save("a payment in two currencies")
    add("Acme", 0, units="5", price="100")
    picture("portfolio-dollars")
    shown("portfolio in dollars")
    folio = next(r for r in g.evaluate("api('/api/wealth')")["shared"]["rows"] if r["name"] == f"Dollars {lang}")
    check((folio["portfolio"]["currency"], folio["portfolio"]["cash"], folio["portfolio"]["total"], folio["amount"]) == ("USD", 50000, 110000, 99000), f"{lang}, an account in dollars counts in euro")

    # one's own accounts
    own = lambda: (tab("movements"), g.click('[data-o="on"]'), g.wait_for_timeout(200))
    own()
    if lang.startswith("en"):
        picture("own-empty")
    g.click("#add" if g.locator("#add").inner_text() in ("Add account", "Aggiungi conto") else '[data-o="off"]')
    if not g.evaluate("document.querySelector('#dlg').open"):
        wealth()
        g.click("#add")
        fill(kind="account", whose="mine")
        g.click("#dlg .main")
        g.wait_for_timeout(300)
    fill(amount="1000", name=f"Purse {lang}")
    save("a personal account")
    figure = lambda: next(a["balance"] for a in g.evaluate("api('/api/state')")["own"]["accounts"] if a["name"] == f"Purse {lang}")
    purse, bank = (next(a["id"] for a in w if a["name"] == n) for w, n in ((state()["own"]["accounts"], f"Purse {lang}"), (state()["accounts"], "Bank")))
    own()
    g.click('[data-o="seg"][data-k="out"]')
    g.click("#add")
    fill(amount="12,50" if lang == "it-IT" else "12.50", fresh=f"Lunches {lang}", note="Pizza", **{"from": f"p{purse}"})
    picture("own-expense")
    save("a personal expense with a new label")
    g.click('[data-o="seg"][data-k="in"]')
    g.click("#add")
    fill(amount="300", to=f"p{purse}")
    save("a salary")
    g.click('[data-o="seg"][data-k="transfer"]')
    g.click("#add")
    fill(amount="200", to=f"s{bank}", every="1", **{"from": f"p{purse}"})
    picture("own-transfer")
    save("a transfer to the shared account that repeats")
    g.click('[data-o="off"]')
    g.click("[data-seg=tx]")
    g.click("#add")
    food = next(c["id"] for c in state()["cats"] if c["name"] == "Food")
    fill(amount="40", cat=str(food), account=f"p{purse}", note="Own pocket")
    picture("expense-own-pocket")
    save("a shared expense paid with one's own money")
    check((figure(), state()["balance"]["check"]) == (100000 - 1250 + 30000 - 20000 - 4000, 0), f"{lang}, personal and shared balances agree")
    g.click('button.row:has-text("Own pocket")')
    check(g.locator("#dlg .opts input[name=account]:checked").get_attribute("value") == f"p{purse}", f"{lang}, its window opens with the personal account")
    fill(amount="50")
    save("the same expense, changed")
    g.click("[data-seg=deposits]")
    picture("deposits-tied")
    g.click("#add")
    fill(amount="60", account=str(bank), **{"from": f"p{purse}"})
    save("a deposit that leaves a personal account")
    check((figure(), state()["balance"]["check"]) == (97750, 0), f"{lang}, the deposit moves both")

    tab("budget")
    g.click("[data-go=admin]")
    with g.expect_file_chooser() as c:
        g.click("[data-act=apk]")
    c.value.set_files(Path(__file__).parent / "apk" / "number-5.apk")
    g.wait_for_selector("#dlg[open] input[type=password]")
    g.fill("#dlg input[type=password]", "secret-anna")
    save("a new version of the app")
    g.evaluate("""fetch('/api/app',{headers:{'X-Conti-Phone':'0f8fad5b-d9cb-469f-a165-70867728950e','X-Conti-Code':'4','X-Conti-Version':'1.3.0','X-Conti-Model':'Pixel 8'}})""")

    places = {"today": lambda: tab("today"), "trends": lambda: (tab("trends"), g.click('[data-o="off"]')), "own trends": lambda: (tab("trends"), g.click('[data-o="on"]')),
              **{f"own {s}": lambda s=s: (own(), g.click(f'[data-o="seg"][data-k="{s}"]')) for s in ("out", "in", "transfer")},
              "budget": lambda: tab("budget"), "accounts": lambda: (wealth(), g.click('[data-w="off"]')),
              "administration": lambda: (tab("budget"), g.click("[data-go=admin]"), g.wait_for_timeout(500)),
              **{f"movements {s}": lambda s=s: (tab("movements"), g.click('[data-o="off"]'), g.click(f"[data-seg={s}]")) for s in ("tx", "deposits", "extras", "transfers", "moves")},
              **{f"wealth {s}": lambda s=s: (wealth(), g.click(f'[data-k="{s}"]')) for s in ("shared", "mine", "both")},
              "portfolio in dollars": lambda: (wealth(), g.click('[data-k="shared"]'), g.click(f'button.row:has-text("Dollars {lang}")')),
              "portfolio": lambda: (wealth(), g.click('[data-k="shared"]'), g.click(f'button.row:has-text("Broker {lang}")'))}
    windows = 0
    for name, go in places.items():                 # every page, and every window that opens from it
        go()
        g.wait_for_timeout(200)
        shown(name)
        picture(name.replace(" ", "-"))
        for i in range(g.locator("#view button, #add").count()):
            b = g.locator("#view button, #add").nth(i)
            if not b.is_visible() or LEAVE.search(b.inner_text()) or b.get_attribute("data-go") or b.get_attribute("data-seg") or b.get_attribute("data-k") in ("shared", "mine", "both"):
                continue
            if b.get_attribute("data-w") in ("on", "off", "back", "skip", "prices", "scope") or b.get_attribute("data-o") in ("on", "off", "seg", "acc", "see"):
                continue
            b.evaluate("b=>b.click()")
            g.wait_for_timeout(60)
            if g.evaluate("document.querySelector('#dlg').open"):
                windows += 1
                shown(f"{name}, window '{g.inner_text('#dlg h2')}'")
                g.evaluate("document.querySelector('#dlg').close()")
            else:
                go()
                g.wait_for_timeout(100)
    check(windows > 40, f"{lang}, {len(places)} pages and {windows} windows opened")


def demo(b):
    """Every page of the demo, as both people."""
    port = PORT + 1
    srv = subprocess.Popen([sys.executable, str(APP / "server.py")], env={**os.environ, "DEMO": "it", "PORT": str(port)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(2)
        g = b.new_page(locale="it-IT", viewport={"width": 390, "height": 844}, device_scale_factor=2)
        g.set_default_timeout(8000)
        g.on("pageerror", lambda e: check(False, f"demo, error in the page: {e}"))

        def picture(name):
            if SHOTS:
                g.screenshot(path=SHOTS / f"demo-{name}.png", full_page=True)
        seen = []
        for who in (0, 1):
            g.context.clear_cookies()
            g.goto(f"http://127.0.0.1:{port}")
            g.wait_for_selector("[data-enter]")
            picture("door")
            g.click(f'[data-enter="{who}"]')
            for v in ("today", "movements", "trends", "budget", "accounts"):
                g.click(f'#nav [data-v="{v}"]')
                g.wait_for_timeout(250)
                if who == 0:
                    picture(v)
            g.click('[data-w="on"]')
            g.wait_for_selector('[data-k="mine"]')
            if who == 0:
                picture("wealth")
            g.click('[data-k="mine"]')
            g.wait_for_timeout(200)
            seen.append(g.inner_text("#view"))
        check("TFR" in seen[1] and "TFR" not in seen[0], "demo, each person sees only their own items")
        check("Demo" in g.inner_text("#demo"), "demo, the notice is always there")
        g.evaluate("api('/api/reset','POST',{confirm:true}).then(load)")
        g.wait_for_timeout(500)
        time.sleep(4)
        g.click("[data-demo]")
        g.wait_for_timeout(1200)
        check(g.evaluate("S.cats.length") == 5, "demo, it goes back to the first data")
    finally:
        srv.terminate()
        srv.wait()


def main():
    prices = ThreadingHTTPServer(("127.0.0.1", 0), Prices)
    threading.Thread(target=prices.serve_forever, daemon=True).start()
    data = tempfile.mkdtemp()
    log = open(Path(data) / "log", "w+")
    srv = subprocess.Popen([sys.executable, str(APP / "server.py")], env={**os.environ, "DATA_DIR": data, "PORT": str(PORT), "MARKET_URL": f"http://127.0.0.1:{prices.server_port}"}, stdout=log, stderr=log)
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(URL + "/healthz")
                break
            except OSError:
                time.sleep(.2)
        with sync_playwright() as p:
            b = p.chromium.launch()
            g = b.new_page(locale="en-GB", viewport={"width": 390, "height": 844})
            g.goto(URL)
            g.wait_for_timeout(600)
            check(len(g.inner_text("body")) > 50, "the guided setup opens on an empty server")
            setup()
            for lang, dark in (("en-GB", False), ("it-IT", True)):
                c = b.new_context(locale=lang, viewport={"width": 390, "height": 844}, color_scheme="dark" if dark else "light")
                g = c.new_page()
                g.set_default_timeout(8000)
                g.on("pageerror", lambda e: check(False, f"error in the page: {e}"))
                g.on("console", lambda m: m.type == "error" and "401" not in m.text and check(False, f"error in the console: {m.text}"))
                try:
                    visit(g, lang)
                except Exception as e:
                    check(False, f"{lang}: stopped at {str(e)[:500]}")
                    if SHOTS:
                        g.screenshot(path=SHOTS / "stopped.png")
            try:
                demo(b)
            except Exception as e:
                check(False, f"demo: stopped at {str(e)[:500]}")
            b.close()
    finally:
        srv.terminate()
        srv.wait()
    log.seek(0)
    for line in log:
        if "ERROR" in line:
            check(False, "in the log of the server: " + line.strip())
    print(f"\n{len(problems)} problems" if problems else "\nEverything works")
    sys.exit(bool(problems))


if __name__ == "__main__":
    main()
