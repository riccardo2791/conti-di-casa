"""Tests with made-up data: python -m unittest discover -s tests"""
import base64
import datetime as dt
import io
import json
import os
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

os.environ.update(DATA_DIR=tempfile.mkdtemp())
APP = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP))
import server as S  # noqa: E402
import users as U  # noqa: E402

PLAN = {
    "start": "2030-01", "currency": "EUR", "goal": 20, "bonus": 0, "account": {"name": "Anna", "email": "anna@example.com", "password": "secret-anna"},
    "people": [{"name": "Anna", "salary": 200000, "months": 13, "share": 60, "vouchers": 2500, "step": 5000}],
    "categories": [{"name": "Groceries", "budget": 31000, "core": True, "opening": 5000}, {"name": "Holidays", "budget": 10000, "fund": True}],
    "fixed": [{"name": "Rent", "amount": 50000, "day": 31}, {"name": "Fund", "amount": 10000, "day": 5, "invest": True}],
    "accounts": [{"name": "Bank", "kind": "account", "balance": 105000}, {"name": "Card", "kind": "debt", "balance": 5000}],
}

MAIL = {"host": "smtp.example.com", "port": 587, "user": "home@example.com", "password": "mail-secret", "from": ""}


class Ledger(unittest.TestCase):
    day = dt.date(2030, 1, 10)

    @classmethod
    def setUpClass(cls):
        S.today = lambda: cls.day
        cls.tick = 0

        def now():      # the clock follows the pretend day
            cls.tick += 1
            return dt.datetime.combine(cls.day, dt.time(8)).timestamp() + cls.tick / 100
        S.now = now
        S.H.log_message = lambda *a: None
        S.init_db()
        cls.srv = S.ThreadingHTTPServer(("127.0.0.1", 0), S.H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        type(self).day = dt.date(2030, 1, 10)
        with S.DB() as c:
            S.wipe(c)
            c.execute("DELETE FROM users")
            c.execute("DELETE FROM server")
        U.FAILED.clear()
        self.cookie = None
        self.ok("/api/setup", "POST", PLAN)

    def call(self, path, method="GET", body=None, auth=None, **headers):
        if auth:
            headers["Authorization"] = "Basic " + base64.b64encode(auth.encode()).decode()
        elif self.cookie and "Cookie" not in headers:
            headers["Cookie"] = self.cookie
        data = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(f"http://127.0.0.1:{self.srv.server_port}{path}", method=method, headers=headers, data=data)
        try:
            with urllib.request.urlopen(r) as x:
                if x.headers.get("Set-Cookie"):
                    self.set_cookie = x.headers["Set-Cookie"]
                    if "Cookie" not in headers or headers["Cookie"] == self.cookie:
                        self.cookie = self.set_cookie.split(";")[0]
                return x.status, x.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def ok(self, *a, **k):
        code, data = self.call(*a, **k)
        self.assertEqual(code, 200, data)
        return json.loads(data)

    def state(self, year=""):
        return self.ok(f"/api/state?year={year}")

    def ids(self):
        s = self.state()
        return [c["id"] for c in s["cats"]], s

    def test_setup_reconciles(self):
        s = self.state()
        self.assertEqual(s["cats"][0]["today"], 5000 + 10000)          # 10 days out of 31
        self.assertEqual(s["annual"]["common"], 120000 * 13)           # 2000 x 60% - 25 = 1175, rounded to 1200
        self.assertEqual(s["people"][0]["terms"]["doubles"], "12")
        self.assertEqual(s["annual"]["opening_savings"], 100000 - 5000 + 10000)   # the fund of the 5th has already been paid
        self.assertEqual(s["balance"]["check"], 0)

    def test_setup_next_month(self):
        with S.DB() as c:
            S.wipe(c)
        self.ok("/api/setup", "POST", {**PLAN, "start": "2030-02", "fixed": [{"name": "Rent", "amount": 50000, "day": 1}]})
        self.assertEqual(self.state()["balance"]["check"], 0)
        type(self).day = dt.date(2030, 2, 1)                            # charged, balance not updated yet
        self.assertEqual(self.state()["balance"]["check"], 50000)

    def test_setup_is_all_or_nothing(self):
        with S.DB() as c:
            S.wipe(c)
        self.assertEqual(self.call("/api/tx", "POST", {})[0], 400)
        for bad in ({"people": []}, {"categories": []}, {"start": "2029-12"}, {"currency": "euro"}, {"accounts": [{"name": "x", "kind": "?", "balance": 0}]},
                    {"people": PLAN["people"] * 2}, {"goal": 101}, {"fixed": "x"}, {"fixed_account": 5}):
            self.assertEqual(self.call("/api/setup", "POST", {**PLAN, **bad})[0], 400, bad)
            self.assertTrue(self.state()["empty"], bad)

    def test_setup_cannot_overwrite(self):
        self.assertEqual(self.call("/api/setup", "POST", PLAN)[0], 400)

    def test_plan_covers_a_full_year_when_starting_mid_year(self):
        full = self.state()["annual"]["saving_pct"]
        with S.DB() as c:
            S.wipe(c)
        type(self).day = dt.date(2030, 9, 1)
        self.ok("/api/setup", "POST", {**PLAN, "start": "2030-09"})
        self.assertEqual(self.state()["annual"]["saving_pct"], full)

    def test_expense_and_reconciliation(self):
        (food, _), s = self.ids()
        self.ok("/api/tx", "POST", {"date": "2030-01-09", "cat": food, "amount": 1234})
        self.assertEqual(self.state()["balance"]["check"], 1234)       # recorded, balance not updated yet
        self.ok("/api/accounts/%d" % s["accounts"][0]["id"], "PUT", {"name": "Bank", "kind": "account", "balance": 105000 - 1234})
        self.assertEqual(self.state()["balance"]["check"], 0)

    def bank(self):
        return self.state()["accounts"][0]["balance"]

    def test_balances_follow_movements(self):
        (food, _), s = self.ids()
        bank, card = (a["id"] for a in s["accounts"])
        anna = s["people"][0]["id"]
        t = self.ok("/api/tx", "POST", {"date": "2030-01-10", "cat": food, "amount": 1000, "account": bank})["id"]
        self.ok("/api/tx", "POST", {"date": "2030-01-10", "cat": food, "amount": 300, "account": card})
        self.ok("/api/deposits", "POST", {"date": "2030-01-10", "person": anna, "amount": 5000, "account": bank})
        self.ok("/api/extras", "POST", {"date": "2030-01-10", "amount": -200, "account": bank})
        self.ok("/api/moves", "POST", {"date": "2030-01-10", "src": bank, "dst": card, "amount": 1300})
        s = self.state()
        self.assertEqual([a["balance"] for a in s["accounts"]], [105000 - 1000 + 5000 + 200 - 1300, 5000 + 300 - 1300])
        self.assertEqual(s["balance"]["check"], 0)
        self.ok(f"/api/tx/{t}", "PUT", {"date": "2030-01-10", "cat": food, "amount": 400, "account": bank})
        self.assertEqual(self.bank(), 105000 - 400 + 5000 + 200 - 1300)
        self.ok(f"/api/tx/{t}", "DELETE")
        self.assertEqual(self.bank(), 105000 + 5000 + 200 - 1300)
        self.assertEqual(self.state()["balance"]["check"], 0)
        self.assertEqual(self.call("/api/moves", "POST", {"date": "2030-01-10", "src": bank, "dst": bank, "amount": 1})[0], 400)
        self.assertEqual(self.call("/api/tx", "POST", {"date": "2030-01-10", "cat": food, "amount": 1, "account": 999})[0], 400)

    def test_checked_balance_is_the_reference(self):
        (food, _), s = self.ids()
        bank = s["accounts"][0]["id"]
        self.ok("/api/tx", "POST", {"date": "2030-01-10", "cat": food, "amount": 1000, "account": bank})
        type(self).day = dt.date(2030, 1, 15)
        self.ok(f"/api/accounts/{bank}", "PUT", {"name": "New name", "kind": "account", "balance": 104000})
        self.assertEqual(self.state()["accounts"][0]["checked"], "2030-01-10")      # renaming is not a check
        self.ok(f"/api/accounts/{bank}", "PUT", {"name": "New name", "kind": "account", "balance": 103000})
        self.assertEqual(self.state()["balance"]["check"], -1000)
        # the forgotten expense, dated before the check: the balance already includes it
        self.ok("/api/tx", "POST", {"date": "2030-01-12", "cat": food, "amount": 1000, "account": bank})
        self.assertEqual((self.bank(), self.state()["balance"]["check"]), (103000, 0))

    def test_fixed_costs_leave_their_account(self):
        s = self.state()
        bank, card = (a["id"] for a in s["accounts"])
        rent, fund = (f["id"] for f in s["fixed"])
        for i, n, d, a in ((rent, "Rent", 31, 50000), (fund, "Fund", 5, 10000)):
            self.ok(f"/api/fixed/{i}", "PUT", {"name": n, "day": d, "amount": a, "invest": n == "Fund", "account": bank})
        self.assertEqual(self.bank(), 105000)                          # the 5th was before the balance was written
        type(self).day = dt.date(2030, 2, 28)
        self.assertEqual(self.bank(), 105000 - 50000 * 2 - 10000)
        self.assertEqual(self.state()["balance"]["check"], 0)
        type(self).day = dt.date(2030, 3, 1)
        self.ok(f"/api/fixed/{rent}", "PUT", {"name": "Rent", "day": 31, "amount": 50000, "account": card})
        self.assertEqual(self.bank(), 105000 - 50000 * 2 - 10000)      # earlier months stay on the old account
        type(self).day = dt.date(2030, 3, 31)
        s = self.state()
        self.assertEqual([a["balance"] for a in s["accounts"]], [105000 - 50000 * 2 - 10000 * 2, 5000 + 50000])
        self.assertEqual(s["balance"]["check"], 0)

    def test_version_is_in_the_changelog(self):
        first = re.search(r"^## v(\S+)", (APP.parent / "CHANGELOG.md").read_text(), re.M).group(1)
        self.assertEqual((self.state()["version"], first), (S.VERSION, S.VERSION))

    def test_deleted_account(self):
        (food, _), s = self.ids()
        bank, card = (a["id"] for a in s["accounts"])
        self.ok("/api/moves", "POST", {"date": "2030-01-10", "src": bank, "dst": card, "amount": 100})
        self.ok("/api/tx", "POST", {"date": "2030-01-10", "cat": food, "amount": 1000, "account": card})
        self.ok(f"/api/accounts/{card}", "DELETE")
        self.assertEqual((self.bank(), len(self.state()["tx"])), (105000 - 100, 1))

    def test_write_off(self):
        (food, _), _ = self.ids()
        self.ok("/api/tx", "POST", {"date": "2030-01-09", "cat": food, "amount": 777})
        self.ok("/api/settings", "PUT", {"balance_now": True})
        self.assertEqual(self.state()["balance"]["check"], 0)

    def test_budget_change_keeps_the_past(self):
        type(self).day = dt.date(2030, 4, 30)
        (food, _), _ = self.ids()
        self.ok(f"/api/categories/{food}", "PUT", {"name": "Groceries", "budget": 40000, "from": "2030-03"})
        self.assertEqual(self.state()["cats"][0]["year"]["budget"], [31000] * 2 + [40000] * 10)

    def test_single_month_amount(self):
        f = self.state()["fixed"][0]["id"]
        self.ok(f"/api/fixed/{f}", "PUT", {"name": "Rent", "day": 31, "amount": 70000, "from": "2030-07", "only": True})
        self.assertEqual(self.state()["fixed"][0]["year"]["plan"], [50000] * 6 + [70000] + [50000] * 5)

    def test_day_31_in_short_months(self):
        type(self).day = dt.date(2030, 2, 28)
        self.assertTrue(self.state()["fixed"][0]["paid"])

    def test_new_year(self):
        (food, _), _ = self.ids()
        self.ok("/api/tx", "POST", {"date": "2030-01-05", "cat": food, "amount": 20000})
        dec = self.state(2030)["cats"][0]["year"]["left"][11]
        type(self).day = dt.date(2031, 1, 31)
        s = self.state()
        self.assertEqual((s["year"], s["cats"][0]["year"]["opening"], s["cats"][0]["today"]), (2031, dec, dec + 31000))

    def test_transfer_and_refund(self):
        (food, trip), s = self.ids()
        self.ok("/api/transfers", "POST", {"date": "2030-01-10", "src": food, "dst": trip, "amount": 3000})
        self.ok("/api/tx", "POST", {"date": "2030-01-10", "cat": food, "amount": -500})
        n = self.state()
        self.assertEqual(n["cats"][0]["today"], s["cats"][0]["today"] - 3000 + 500)
        self.assertEqual(n["cats"][1]["today"], s["cats"][1]["today"] + 3000)

    def test_archive_or_delete(self):
        (food, trip), _ = self.ids()
        self.ok("/api/tx", "POST", {"date": "2030-01-10", "cat": food, "amount": 500})
        self.assertEqual(self.ok(f"/api/categories/{food}", "DELETE")["result"], "archived")
        self.assertEqual(self.ok(f"/api/categories/{trip}", "DELETE")["result"], "deleted")
        s = self.state()
        self.assertEqual(([c["archived"] for c in s["cats"]], len(s["tx"])), ([1], 1))

    def test_people(self):
        anna = self.state()["people"][0]["id"]
        self.assertEqual(self.call(f"/api/people/{anna}", "DELETE")[0], 400)
        self.assertEqual(self.call("/api/people", "POST", {"name": "anna", "salary": 1})[0], 400)
        luca = self.ok("/api/people", "POST", {"name": "Luca", "salary": 100000, "months": 14, "share": 100})["id"]
        self.assertEqual(self.state()["annual"]["common"], 120000 * 13 + 100000 * 14)
        self.ok("/api/deposits", "POST", {"date": "2030-01-10", "person": luca, "amount": 100})
        self.assertEqual(self.call(f"/api/people/{luca}", "DELETE")[0], 400)
        self.ok(f"/api/people/{anna}", "DELETE")

    def test_move_start(self):
        (food, _), _ = self.ids()
        self.ok("/api/settings", "PUT", {"start": "2029-11"})
        s = self.state(2029)
        self.assertEqual(s["cats"][0]["year"]["budget"], [0] * 10 + [31000] * 2)
        self.ok("/api/tx", "POST", {"date": "2029-12-10", "cat": food, "amount": 500})
        self.assertEqual(self.call("/api/settings", "PUT", {"start": "2030-01"})[0], 400)
        self.ok("/api/settings", "PUT", {"start": "2029-12"})
        self.assertEqual(self.state(2029)["cats"][0]["year"]["budget"], [0] * 11 + [31000])

    def test_invalid_input(self):
        (food, _), _ = self.ids()
        good = {"date": "2030-01-10", "cat": food, "amount": 100}
        for bad in ({"amount": 0}, {"amount": 1.5}, {"amount": "10"}, {"cat": 999}, {"date": "2030-01-11"}, {"date": "2029-12-31"}, {"date": "x"}):
            self.assertEqual(self.call("/api/tx", "POST", {**good, **bad})[0], 400, bad)
        self.assertEqual(self.call("/api/tx", "POST", b"not json")[0], 400)
        self.assertEqual(self.state()["tx"], [])

    def guest(self, path, body=None, method="POST"):
        """A request without the session; returns (code, answer)."""
        code, data = self.call(path, method, body, Cookie="x=1")
        return code, json.loads(data)

    def test_sign_in(self):
        self.assertIn("HttpOnly", self.set_cookie)
        self.assertIn("SameSite=Strict", self.set_cookie)
        self.assertEqual(self.guest("/api/state", method="GET")[0], 401)
        for path in ("/api/export.xlsx", "/api/backup"):
            self.assertEqual(self.guest(path, method="GET")[0], 401)
        for path, body in (("/api/restore?replace=1", {}), ("/api/reset", {"confirm": True}), ("/api/setup", PLAN), ("/api/users/1", {})):
            self.assertEqual(self.guest(path, body)[0], 401, path)
        self.assertEqual(self.guest("/api/login", {"who": "anna", "password": "wrong"})[0], 400)
        for who in ("ANNA", "anna@example.com"):
            self.assertEqual(self.guest("/api/login", {"who": who, "password": "secret-anna"}), (200, {"ok": True}))
        for f in S.APP_FILES:
            self.assertEqual(self.call(f, Cookie="x=1")[0], 200, f)
        s = self.state()
        self.assertEqual((s["me"], s["email"]), ("Anna", "anna@example.com"))
        self.assertNotIn("password", json.dumps(s))
        self.ok("/api/logout", "POST", {})
        self.assertEqual(self.call("/api/state")[0], 401)
        self.assertEqual(self.ok("/api/state", auth="Anna:secret-anna")["me"], "Anna")        # scripts
        self.assertEqual(self.call("/api/state", auth="Anna:wrong")[0], 401)

    def test_too_many_attempts(self):
        for _ in range(10):
            self.guest("/api/login", {"who": "Anna", "password": "x"})
        code, a = self.guest("/api/login", {"who": "Anna", "password": "secret-anna"})
        self.assertEqual((code, a["error"][:17]), (400, "Too many attempts"))

    def test_first_sign_in_needs_confirmation(self):
        self.ok("/api/people", "POST", {"name": "Luca", "salary": 0})
        with S.DB() as c:
            U.add_names(c, ["Luca"])
        self.assertEqual(self.guest("/api/login", {"who": "luca", "password": ""})[1], {"ok": True, "first": True, "name": "Luca"})
        self.assertEqual(self.guest("/api/claim", {"name": "Anna", "email": "x@example.com", "password": "stolen-one"})[0], 400)
        self.assertEqual(self.guest("/api/claim", {"name": "Luca", "email": "luca@example.com", "password": "short"})[0], 400)
        luca = {"name": "Luca", "email": "luca@example.com", "password": "secret-luca"}
        self.assertEqual(self.guest("/api/claim", luca)[1], {"ok": True, "pending": True})
        self.assertEqual(self.guest("/api/claim", luca)[0], 400)
        sign = {"who": "Luca", "password": "secret-luca"}
        self.assertEqual(self.guest("/api/login", sign)[1], {"ok": True, "pending": True})
        self.assertEqual(self.call("/api/state", auth="Luca:secret-luca")[0], 401)
        i = next(u["id"] for u in self.state()["users"] if u["status"] == "pending")
        self.ok(f"/api/users/{i}", "DELETE")                            # refused: back to the first sign-in
        self.assertTrue(self.guest("/api/login", sign)[1]["first"])
        self.guest("/api/claim", luca)
        self.ok(f"/api/users/{i}", "PUT")
        self.assertEqual(self.ok("/api/state", auth="Luca:secret-luca")["me"], "Luca")
        self.assertEqual(self.call(f"/api/users/{i}", "DELETE")[0], 400)   # active accounts cannot be removed by others

    def test_register(self):
        new = {"name": "Sara", "email": "sara@example.com", "password": "secret-sara"}
        for bad in ({"name": "anna"}, {"name": "a:b"}, {"name": ""}, {"email": "sara"}, {"email": "a@b.c\nBcc: x@y.z"}, {"email": "anna@example.com"}, {"password": "1234567"}):
            self.assertEqual(self.guest("/api/register", {**new, **bad})[0], 400, bad)
        self.assertEqual(self.guest("/api/register", new)[1], {"ok": True, "pending": True})
        for n in range(6):
            code = self.guest("/api/register", {**new, "name": f"n{n}", "email": f"n{n}@example.com"})[0]
        self.assertEqual(code, 400)                                     # requests cannot pile up

    def test_forgotten_password(self):
        ask = {"who": "anna@example.com", "lang": "en"}
        self.assertEqual(self.guest("/api/forgot", ask)[0], 400)        # email not set up
        sent, old = [], U.send_mail
        self.ok("/api/admin/mail", "PUT", MAIL)
        U.send_mail = lambda smtp, *a: sent.append(a)
        try:
            self.assertEqual(self.guest("/api/forgot", {"who": "nobody", "lang": "en"}), self.guest("/api/forgot", ask))
            self.guest("/api/forgot", ask)
            for _ in range(50):
                if sent:
                    break
                threading.Event().wait(.02)
        finally:
            U.send_mail = old
        self.assertEqual([m[0] for m in sent], ["anna@example.com"])    # one email, even when asked twice
        self.assertNotIn("secret-anna", sent[0][2])
        code = re.search(r"\d{8}", sent[0][2]).group()
        reset = {"who": "Anna", "code": code, "password": "brand-new-one"}
        self.assertEqual(self.guest("/api/reset-password", {**reset, "password": "short"})[0], 400)
        self.assertEqual(self.guest("/api/reset-password", reset)[0], 200)
        self.assertEqual(self.guest("/api/reset-password", reset)[0], 400)   # a code works once
        self.assertEqual(self.call("/api/state")[0], 401)               # the other devices are signed out
        self.assertEqual(self.guest("/api/login", {"who": "Anna", "password": "secret-anna"})[0], 400)
        self.assertEqual(self.guest("/api/login", {"who": "Anna", "password": "brand-new-one"})[0], 200)

    def test_code_cannot_be_guessed(self):
        with S.DB() as c:
            code = U.new_code(c, U.find(c, "Anna")["id"])
        wrong = "00000000" if code != "00000000" else "11111111"
        for _ in range(5):
            self.assertEqual(self.guest("/api/reset-password", {"who": "Anna", "code": wrong, "password": "brand-new-one"})[0], 400)
        self.assertEqual(self.guest("/api/reset-password", {"who": "Anna", "code": code, "password": "brand-new-one"})[0], 400)

    def add_luca(self):
        with S.DB() as c:
            i, _ = U.register(c, "Luca", "luca@example.com", "secret-luca")
            U.approve(c, i)
        return i

    def test_administrator(self):
        s = self.state()
        anna = s["users"][0]["id"]
        self.assertTrue(s["admin"])
        luca = self.add_luca()
        self.assertFalse(self.ok("/api/state", auth="Luca:secret-luca")["admin"])
        for method, path, body in (("GET", "/api/admin/mail", None), ("PUT", "/api/admin/mail", MAIL), ("DELETE", "/api/admin/mail", None),
                                   ("POST", "/api/admin/mail-test", {}), ("PUT", f"/api/admin/users/{luca}", {"admin": True})):
            self.assertEqual(self.call(path, method, body, auth="Luca:secret-luca")[0], 403, path)
            self.assertEqual(self.call(path, method, body, Cookie="x=1")[0], 401, path)
        self.assertEqual(self.call(f"/api/admin/users/{anna}", "PUT", {"admin": False})[0], 400)      # the last one
        self.ok(f"/api/admin/users/{luca}", "PUT", {"admin": True})
        self.ok(f"/api/admin/users/{anna}", "PUT", {"admin": False})
        self.assertEqual(self.call("/api/admin/mail")[0], 403)
        self.ok("/api/admin/mail", auth="Luca:secret-luca")

    def test_upgrade_makes_the_first_account_administrator(self):
        self.add_luca()
        with S.DB() as c:
            c.execute("ALTER TABLE users DROP COLUMN admin")
        S.init_db()
        self.assertEqual([u["admin"] for u in self.state()["users"]], [True, False])

    def test_mail_settings(self):
        self.assertEqual(self.ok("/api/admin/mail")["host"], "")
        for bad in ({"host": ""}, {"host": "a b"}, {"host": "x\r\ny"}, {"port": 0}, {"port": "587"}, {"password": ""}, {"from": "me"}, {"user": "no-address"}):
            self.assertEqual(self.call("/api/admin/mail", "PUT", {**MAIL, **bad})[0], 400, bad)
        self.ok("/api/admin/mail", "PUT", MAIL)
        code, raw = self.call("/api/admin/mail")
        self.assertNotIn(b"mail-secret", raw)
        self.assertEqual(json.loads(raw), {"host": "smtp.example.com", "port": 587, "user": "home@example.com", "from": "home@example.com", "has_password": True, "source": "app"})
        self.assertTrue(self.state()["mail"])
        self.ok("/api/admin/mail", "PUT", {**MAIL, "password": "", "from": "other@example.com"})      # the password stays
        with S.DB() as c:
            self.assertEqual(U.mail_settings(c)["password"], "mail-secret")
        self.assertEqual(self.call("/api/admin/mail", "PUT", {**MAIL, "password": "", "host": "evil.example.com"})[0], 400)
        copy = self.call("/api/backup")[1]
        self.assertNotIn(b"mail-secret", copy)
        self.ok("/api/restore?replace=1", "POST", copy)
        self.ok("/api/reset", "POST", {"confirm": True})
        self.assertEqual((self.ok("/api/admin/mail")["has_password"], self.ok("/api/admin/mail")["host"]), (True, "smtp.example.com"))
        self.ok("/api/admin/mail", "PUT", {**MAIL, "host": "smtp.gmail.com", "password": "abcd efgh ijkl mnop"})
        with S.DB() as c:
            self.assertEqual(U.mail_settings(c)["password"], "abcdefghijklmnop")
        self.ok("/api/admin/mail", "DELETE")
        self.assertEqual(self.ok("/api/admin/mail")["host"], "")

    def test_own_account(self):
        self.assertEqual(self.call("/api/me", "PUT", {"email": "a@example.com", "current": "wrong"})[0], 400)
        other = self.cookie
        self.ok("/api/login", "POST", {"who": "Anna", "password": "secret-anna"})
        self.ok("/api/me", "PUT", {"email": "a@example.com", "current": "secret-anna", "password": "another-one"})
        self.assertEqual(self.state()["email"], "a@example.com")
        self.assertEqual(self.call("/api/state", Cookie=other)[0], 401)

    def test_upgrade_from_people_with_and_without_password(self):
        with S.DB() as c:
            c.execute("DELETE FROM users")
            c.execute("UPDATE people SET password=?", (U.hash_password("old-secret"),))
            S.put(c, "access", "open")
        S.init_db()                                                     # it was without passwords: first sign-in
        self.assertTrue(self.guest("/api/login", {"who": "Anna"})[1]["first"])
        self.assertEqual(self.guest("/api/state", method="GET")[0], 401)
        self.assertEqual(self.guest("/api/claim", {"name": "Anna", "email": "a@example.com", "password": "secret-anna"}), (200, {"ok": True}))
        with S.DB() as c:
            c.execute("DELETE FROM users")
            c.execute("UPDATE people SET password=?", (U.hash_password("old-secret"),))
            S.put(c, "access", "password")
        S.init_db()                                                     # it had passwords: they still work, the email is missing
        self.assertEqual(self.ok("/api/state", auth="Anna:old-secret")["email"], "")

    def test_other_sites(self):
        self.assertEqual(self.call("/api/settings", "PUT", {"goal": 1}, **{"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(self.call("/api/settings", "PUT", {"goal": 1}, Origin="http://other.example")[0], 403)
        self.ok("/api/settings", "PUT", {"goal": 20}, Origin=f"http://127.0.0.1:{self.srv.server_port}")
        self.assertEqual(self.call("/../server.py")[0], 404)
        with S.DB() as c:
            c.execute("DELETE FROM users")
        self.assertEqual(self.call("/api/state", Host="site.example")[0], 403)      # nobody has an account yet
        for h in ("192.168.1.5:8087", "server:8087", "server.home.ts.net:8444", "[::1]:80"):
            self.assertTrue(S.local_host(h), h)

    def test_copy_and_restore(self):
        (food, _), _ = self.ids()
        self.ok("/api/tx", "POST", {"date": "2030-01-10", "cat": food, "amount": 1250, "note": "Bread & <milk>"})
        copy = self.call("/api/backup")[1]
        for secret in (b"anna@example.com", b"scrypt", self.cookie.encode()):
            self.assertNotIn(secret, copy)
        self.assertEqual(self.call("/api/reset", "POST", {})[0], 400)
        self.ok("/api/reset", "POST", {"confirm": True})
        self.assertTrue(self.state()["empty"])
        self.assertEqual(self.call("/api/restore", "POST", b"not a database at all")[0], 400)
        self.ok("/api/restore", "POST", copy)                           # the session and the password are still good
        self.assertEqual(self.state()["tx"][0]["note"], "Bread & <milk>")
        self.assertEqual(self.call("/api/restore", "POST", copy)[0], 400)
        self.assertEqual(self.call("/api/restore?replace=1", "POST", b"SQLite format 3\0" + b"x" * 200)[0], 400)
        self.assertEqual(len(self.state()["tx"]), 1)
        for lang, sheet in (("en", "Expenses"), ("it", "Spese"), ("xx", "Expenses")):
            z = zipfile.ZipFile(io.BytesIO(self.call(f"/api/export.xlsx?year=2030&lang={lang}")[1]))
            self.assertIn(f'name="{sheet}"', z.read("xl/workbook.xml").decode())
        self.assertIn("Bread &amp; &lt;milk&gt;", z.read("xl/worksheets/sheet2.xml").decode())


class Translations(unittest.TestCase):
    def test_every_text_is_translated(self):
        js = (APP / "static" / "i18n.js").read_text()
        known = {json.loads(k) for k in re.findall(r'^("(?:[^"\\]|\\.)*"):', js, re.M)}
        used = set()
        for f in ("app.js", "setup.js", "login.js"):
            s = (APP / "static" / f).read_text()
            used |= {m.replace("\\'", "'") for m in re.findall(r"(?<![\w$.])t\('((?:[^'\\]|\\.)*)'", s)}
        py = (APP / "server.py").read_text() + (APP / "users.py").read_text()
        used |= set(re.findall(r'(?:UserError|self\.fail)\((?:\d+, )?"([^"]+)"', py)) | set(re.findall(r'(?:v_int|v_cents|v_text)\([^\n]*?, "([A-Z][^"]+)"', py))
        self.assertEqual(sorted(used - known), [])


if __name__ == "__main__":
    unittest.main()
