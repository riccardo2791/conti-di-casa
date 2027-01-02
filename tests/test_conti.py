"""Tests with made-up data: python -m unittest discover -s tests"""
import base64
import datetime as dt
import io
import json
import os
import re
import socket
import subprocess
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

os.environ.update(DATA_DIR=tempfile.mkdtemp())
APP = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP))
import demo as DM  # noqa: E402
import drive as D  # noqa: E402
import market as MK  # noqa: E402
import server as S  # noqa: E402
import users as U  # noqa: E402

REAL_CLOCK = S.clock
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
        cls.srv = S.Server(("127.0.0.1", 0), S.H)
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
            c.execute("DELETE FROM wealth")
            c.execute("DELETE FROM wealth_months")
            c.execute("DELETE FROM rates")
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


    def tampered(self, *sql):
        """A downloaded copy, changed by someone who wants to get more than they are allowed."""
        f = Path(tempfile.mkdtemp()) / "c.db"
        f.write_bytes(self.call("/api/backup")[1])
        con = sqlite3.connect(f)
        for q in sql:
            con.executescript(q) if isinstance(q, str) else con.execute(*q)
        con.commit()
        con.close()
        return f.read_bytes()

    def test_copy_cannot_let_anyone_in(self):
        self.add_luca()
        before = self.state()["users"]
        copy = self.tampered("DROP TABLE sessions; CREATE TABLE sessions(token TEXT PRIMARY KEY, user INTEGER, seen REAL);"
                             "DROP TABLE users; CREATE TABLE users(id INTEGER, name TEXT, email TEXT, password TEXT, status TEXT, created REAL, admin INTEGER, more TEXT);"
                             "INSERT INTO users VALUES(1,'Luca',NULL,NULL,'active',1,1,'');"
                             "INSERT INTO server VALUES('mail_host','evil.example')",
                             ("INSERT INTO sessions VALUES(?,?,?)", (U.digest("made-up"), before[0]["id"], U.time.time())))
        self.assertEqual(self.call("/api/restore?replace=1", "POST", copy, auth="Luca:secret-luca")[0], 200)
        self.assertEqual(self.call("/api/state", Cookie="conti=made-up")[0], 401)
        self.assertEqual(self.state()["users"], before)
        self.assertEqual(self.call("/api/admin/mail", auth="Luca:secret-luca")[0], 403)
        self.assertEqual(self.ok("/api/admin/mail")["host"], "")

    def test_copy_with_wrong_values_changes_nothing(self):
        html = "<img src=x>"
        (food, _), _ = self.ids()
        self.ok("/api/tx", "POST", {"date": "2030-01-10", "cat": food, "amount": 1250})
        before = self.state()
        for q in (("UPDATE fixed SET day=?", (html,)), ("UPDATE fixed SET day=99", ()), ("UPDATE accounts SET kind=?", (html,)), ("UPDATE accounts SET at=1e13", ()),
                  ("UPDATE settings SET value=? WHERE key='currency'", (html,)), ("UPDATE settings SET value='0001-01' WHERE key='start'", ()),
                  ("DELETE FROM settings WHERE key='start'", ()), ("UPDATE tx SET date=date||?", (html,)), ("UPDATE tx SET amount='x'", ()), ("UPDATE tx SET cat=999", ()),
                  ("UPDATE budgets SET month='2030-13'", ()), ("UPDATE terms SET share=9e999", ()), ("UPDATE terms SET doubles='13'", ()),
                  "DROP TABLE extras; CREATE VIEW extras AS SELECT * FROM tx"):
            status, answer = self.call("/api/restore?replace=1", "POST", self.tampered(q))
            self.assertEqual((status, json.loads(answer)["error"]), (400, "This file is not a copy made by this app"), q)
        self.assertEqual(self.state(), before)

    def test_copy_on_an_empty_server(self):
        """The daily copies in the volume also bring the accounts back, but only where there are none."""
        f = Path(tempfile.mkdtemp()) / "full.db"
        S.backup(f)
        with S.DB() as c:
            S.wipe(c)
            c.execute("DELETE FROM users")
        self.assertEqual(self.guest("/api/restore", f.read_bytes())[0], 200)
        self.assertEqual(self.call("/api/state")[0], 401)                 # sessions are not brought back
        self.assertEqual(self.ok("/api/state", auth="Anna:secret-anna")["admin"], True)

    def test_old_copy(self):
        """Made before 2.1: no account on the movements, Italian kinds."""
        copy = self.tampered("DROP TABLE moves; DROP TABLE fixed_accounts; UPDATE accounts SET kind='conto' WHERE kind='account'; UPDATE accounts SET kind='debito' WHERE kind='debt';"
                             "DROP TABLE tx; CREATE TABLE tx(id INTEGER PRIMARY KEY, date TEXT NOT NULL, cat INTEGER NOT NULL, amount INTEGER NOT NULL, note TEXT, by_user TEXT, at REAL);"
                             "INSERT INTO tx VALUES(1,'2030-01-02',1,700,'','',1)")
        self.ok("/api/restore?replace=1", "POST", copy)
        s = self.state()
        self.assertEqual(([a["kind"] for a in s["accounts"]], s["tx"][0]["amount"], s["tx"][0]["account"]), (["account", "debt"], 700, None))

    def raw(self, text, wait=5):
        with socket.create_connection(("127.0.0.1", self.srv.server_port), wait) as k:
            k.sendall(text.encode())
            return k.recv(200).decode()

    def test_strange_lengths(self):
        for n in ("-1", "abc", "1e9", "+5", "9" * 30):
            self.assertIn(" 400 ", self.raw(f"POST /api/login HTTP/1.0\r\nHost: localhost\r\nContent-Length: {n}\r\n\r\n"), n)
        self.assertEqual(self.guest("/api/login", b"[" * 100000)[0], 400)
        self.assertEqual(self.guest("/api/login", b'{"who":' + b"9" * 5000 + b"}")[0], 400)
        self.assertEqual(self.call("/api/state?year=" + "9" * 50)[0], 200)

    def test_connections_are_limited(self):
        old, S.SECONDS, held = S.SECONDS, 2, []
        try:
            for _ in range(S.MAX_PER_ADDRESS):
                held.append(socket.create_connection(("127.0.0.1", self.srv.server_port), 10))
                held[-1].sendall(b"POST /api/login HTTP/1.0\r\nHost: localhost\r\nContent-Length: 10\r\n\r\n")
            try:
                self.assertEqual(self.raw("GET /healthz HTTP/1.0\r\n\r\n"), "")
            except ConnectionError:
                pass
            for k in held:                        # after a while they are cut off...
                k.settimeout(10)
                try:
                    while k.recv(1000):
                        pass
                except ConnectionError:
                    pass
            self.assertIn(" 200 ", self.raw("GET /healthz HTTP/1.0\r\n\r\n"))      # ...and there is room again
        finally:
            S.SECONDS = old
            for k in held:
                k.close()

    def test_slow_sender_does_not_stop_the_others(self):
        with socket.create_connection(("127.0.0.1", self.srv.server_port), 5) as k:
            k.sendall(f"POST /api/reset HTTP/1.0\r\nHost: localhost\r\nCookie: {self.cookie}\r\nContent-Length: 10\r\n\r\n".encode())
            threading.Event().wait(.3)
            start = U.time.time()
            self.guest("/api/login", {"who": "Anna", "password": "secret-anna"})
            self.assertLess(U.time.time() - start, 2)

    def test_block_cannot_be_avoided(self):
        with S.DB() as c:
            U.approve(c, U.register(c, "Anna Maria", "am@example.com", "secret-maria")[0])
        names = ["Anna Maria", "anna  maria", " Anna   Maria ", "am@example.com", "AM@example.com"]
        for i in range(10):
            self.assertEqual(self.guest("/api/login", {"who": names[i % 5], "password": "no"})[1]["error"], "Wrong name or password")
        for i in range(1100):
            U.failed(("name", f"made-up-{i}"))
        for n in names:
            self.assertIn("Too many", self.guest("/api/login", {"who": n, "password": "secret-maria"})[1]["error"])
        self.assertLessEqual(len(U.FAILED), 1001)

    def test_new_codes_do_not_give_endless_attempts(self):
        anna, errors = self.state()["users"][0]["id"], []
        for _ in range(6):
            with S.DB() as c:
                U.new_code(c, anna)
            for _ in range(5):
                errors.append(self.guest("/api/reset-password", {"who": "Anna", "code": "x", "password": "brand-new-one"})[1]["error"])
        self.assertEqual(sum("Too many" in e for e in errors), 10)


    HOUSE = {"kind": "home", "name": "House", "shared": True, "amount": 25000000, "date": "2030-01-10"}
    LOAN = {"kind": "mortgage", "name": "Mortgage", "shared": True, "amount": 17000000, "rate": 2.85, "payment": 98481, "day": 20, "date": "2030-01-10"}
    FUND = {"kind": "pension", "name": "Secret fund", "shared": False, "amount": 2000000, "date": "2030-01-10"}

    def wealth(self, auth=None):
        return self.ok("/api/wealth", auth=auth)

    def test_wealth_views(self):
        self.ok("/api/people", "POST", {"name": "Luca", "salary": 1})
        for x in (self.HOUSE, self.LOAN, self.FUND, {**self.FUND, "kind": "deposit", "name": "Locked", "until": "2031-01-01", "emergency": True}):
            self.ok("/api/wealth", "POST", x)
        w = self.wealth()
        money = self.state()["balance"]["money"]
        self.assertEqual(w["share"], 50)
        self.assertEqual(w["shared"]["net"], money + 8000000)
        self.assertEqual(w["shared"]["groups"]["home"], 8000000)
        self.assertEqual((w["mine"]["net"], w["mine"]["groups"]["locked"], w["mine"]["emergency"]), (4000000, 4000000, 2000000))
        self.assertEqual((w["both"]["net"], w["both"]["own"], w["both"]["part"]), (4000000 + (money + 8000000) // 2, 4000000, (money + 8000000) // 2))
        self.assertEqual([r["name"] for r in w["shared"]["rows"]], ["Bank", "Card", "House", "Mortgage"])
        self.assertIsNone(w["shared"]["change"])

    def test_wealth_of_others_stays_hidden(self):
        luca, other = self.add_luca(), {"auth": "Luca:secret-luca"}
        i = self.ok("/api/wealth", "POST", self.FUND)["id"]
        common = self.ok("/api/wealth", "POST", self.HOUSE)["id"]
        self.ok(f"/api/admin/users/{luca}", "PUT", {"admin": True})       # not even for an administrator
        for path in ("/api/wealth", "/api/state", "/api/backup", "/api/export.xlsx"):
            data = self.call(path, **other)[1]
            self.assertNotIn(b"Secret fund", data if isinstance(data, bytes) else json.dumps(data).encode(), path)
        self.assertEqual(self.wealth(**other)["mine"]["rows"], [])
        self.assertEqual(self.wealth(**other)["mine"]["net"], 0)
        for method, path, body in (("PUT", f"/api/wealth/{i}", self.FUND), ("DELETE", f"/api/wealth/{i}", None), ("DELETE", f"/api/wealth/{i}/2030-01-10", None)):
            self.assertEqual(self.call(path, method, body, **other)[0], 400)
            self.assertEqual(self.call(path, method, body, Cookie="x=1")[0], 401)
        self.assertEqual(self.call("/api/wealth", Cookie="x=1")[0], 401)
        self.assertEqual(self.wealth()["mine"]["net"], 2000000)
        self.assertIn(b"Secret fund", self.call("/api/backup")[1])        # in one's own copy it is there
        self.ok(f"/api/wealth/{common}", "PUT", {**self.HOUSE, "amount": 26000000}, **other)      # what is shared can be changed by both
        self.assertEqual(self.wealth()["shared"]["groups"]["home"], 26000000)

    def test_restore_and_personal_wealth(self):
        self.add_luca()
        other = {"auth": "Luca:secret-luca"}
        self.ok("/api/wealth", "POST", self.FUND)
        self.ok("/api/wealth", "POST", {**self.FUND, "name": "Of Luca", "amount": 7}, **other)
        self.ok("/api/wealth", "POST", self.LOAN)
        of_luca = self.call("/api/backup", **other)[1]
        self.ok("/api/wealth", "POST", self.HOUSE)
        self.ok("/api/restore?replace=1", "POST", of_luca)                # Anna restores the copy of Luca
        w = self.wealth()
        self.assertEqual([r["name"] for r in w["mine"]["rows"]], ["Secret fund"])
        self.assertEqual([r["name"] for r in w["shared"]["rows"]], ["Bank", "Card", "Mortgage"])
        self.assertEqual([r["name"] for r in self.wealth(**other)["mine"]["rows"]], ["Of Luca"])
        copy = self.tampered("UPDATE wealth SET owner=(SELECT id FROM users WHERE name='Luca'), name='Planted' WHERE owner IS NOT NULL")
        self.ok("/api/restore?replace=1", "POST", copy)                   # nobody can write among the things of somebody else
        self.assertEqual([r["name"] for r in self.wealth(**other)["mine"]["rows"]], ["Of Luca"])
        for q in ("UPDATE wealth_values SET amount='x'", "UPDATE wealth SET kind='x'", "DELETE FROM wealth_values", "UPDATE wealth SET day=NULL", "UPDATE wealth_values SET date='2199-01-01'"):
            self.assertEqual(self.call("/api/restore?replace=1", "POST", self.tampered(q))[0], 400, q)
        f = Path(tempfile.mkdtemp()) / "full.db"                          # a daily copy on a new server brings everything back to its owner
        S.backup(f)
        with S.DB() as c:
            S.wipe(c)
            c.execute("DELETE FROM users")
        self.assertEqual(self.guest("/api/restore", f.read_bytes())[0], 200)
        self.assertEqual([r["name"] for r in self.wealth(**other)["mine"]["rows"]], ["Of Luca"])
        self.assertEqual([r["name"] for r in self.wealth(auth="Anna:secret-anna")["mine"]["rows"]], ["Secret fund"])

    def test_mortgage(self):
        i = self.ok("/api/wealth", "POST", self.LOAN)["id"]
        row = lambda: next(r for r in self.wealth()["shared"]["rows"] if r.get("id") == i)
        self.assertEqual(row()["amount"], -17000000)
        self.assertEqual(row()["plan"]["next"], {"date": "2030-01-20", "interest": 40375, "capital": 58106})
        self.assertEqual((row()["plan"]["left"], row()["plan"]["end"]), (223, "2048-07-20"))
        type(self).day = dt.date(2030, 2, 20)
        self.assertEqual(row()["amount"], -(17000000 - 58106 - 58244))
        self.ok(f"/api/wealth/{i}", "PUT", {**self.LOAN, "name": "Loan", "amount": -row()["amount"], "date": "2030-02-20"})
        self.assertEqual((row()["name"], len(row()["values"])), ("Loan", 1))                 # a new name does not add a value
        self.ok(f"/api/wealth/{i}", "PUT", {**self.LOAN, "amount": 10000000, "date": "2030-02-20"})     # paid off in part
        self.assertEqual((row()["amount"], len(row()["values"])), (-10000000, 2))
        self.ok(f"/api/wealth/{i}/2030-02-20", "DELETE")
        self.assertEqual(self.call(f"/api/wealth/{i}/2030-01-10", "DELETE")[0], 400)
        type(self).day = dt.date(2049, 1, 1)
        self.assertEqual((row()["amount"], row()["plan"]), (0, None))

    def test_wealth_history(self):
        i = self.ok("/api/wealth", "POST", self.HOUSE)["id"]
        money = self.state()["balance"]["money"]
        self.wealth()
        type(self).day = dt.date(2030, 3, 5)
        self.ok(f"/api/wealth/{i}", "PUT", {**self.HOUSE, "amount": 25500000, "date": "2030-03-01"})
        self.ok("/api/wealth", "POST", {**self.HOUSE, "kind": "other", "name": "Car", "amount": 900000, "date": "2030-03-02"})
        w, now = self.wealth()["shared"], self.state()["balance"]["money"]
        self.assertEqual([h["month"] for h in w["history"]], ["2030-01", "2030-02", "2030-03"])
        self.assertEqual([h["amount"] for h in w["history"]], [money + 25000000, money + 25000000, now + 26400000])
        self.assertEqual(w["change"]["amount"], sum(x["amount"] for x in w["change"]["why"]))
        self.assertEqual({(x["what"], x.get("name")): x["amount"] for x in w["change"]["why"]},
                         {("item", "House"): 500000, ("new", "Car"): 900000})

    def test_wealth_input(self):
        for bad in ({"kind": "x"}, {"amount": -1}, {"amount": "5"}, {"date": "2031-01-01"}, {"date": "0001-01-01"}, {"name": " "}, {"rate": 51}, {"rate": "2"},
                    {"payment": 40375}, {"day": None}, {"day": 32}, {"shared": 1}):
            self.assertEqual(self.call("/api/wealth", "POST", {**self.LOAN, **bad})[0], 400, bad)
        self.assertEqual(len(self.wealth()["shared"]["rows"]), 2)
        self.ok("/api/wealth", "POST", self.HOUSE)
        self.ok("/api/reset", "POST", {"confirm": True})
        self.assertEqual(self.wealth()["shared"]["net"], 25000000)        # starting the budget over leaves the wealth alone


    # ------------------------------------------------ full copies
    def admin_ticket(self, password="secret-anna", **auth):
        return self.ok("/api/admin/ticket", "POST", {"password": password}, **auth)["ticket"]

    def test_full_copy_goes_back_to_everything(self):
        self.add_luca()
        other = {"auth": "Luca:secret-luca"}
        self.ok("/api/wealth", "POST", self.FUND)
        self.ok("/api/wealth", "POST", {**self.FUND, "name": "Of Luca"}, **other)
        self.ok("/api/wealth", "POST", self.HOUSE)
        before = (self.state(), self.wealth()["mine"]["net"], self.wealth()["shared"]["net"], self.wealth(**other)["mine"]["net"])
        data = self.call("/api/admin/full-copy?t=" + self.admin_ticket())[1]
        self.assertTrue(b"Of Luca" in data and b"Secret fund" in data)
        self.ok("/api/me", "PUT", {"email": "anna@example.com", "password": "another-one", "current": "secret-anna"})
        self.cookie = self.cookie_of("Anna", "another-one")
        food = self.ids()[0][0]
        self.ok("/api/tx", "POST", {"date": "2030-01-10", "cat": food, "amount": 1250})
        for w in self.wealth(**other)["mine"]["rows"]:
            self.ok(f"/api/wealth/{w['id']}", "DELETE", **other)
        self.ok("/api/wealth", "POST", self.LOAN)
        self.ok("/api/admin/restore?t=" + self.admin_ticket("another-one"), "POST", data)
        self.assertEqual(self.call("/api/state")[0], 401)                          # everybody signs in again...
        self.assertEqual(self.guest("/api/login", {"who": "Anna", "password": "another-one"})[0], 400)
        self.cookie = self.cookie_of("Anna", "secret-anna")                        # ...with the password of then
        now = self.state()
        self.assertEqual([now[k] for k in ("tx", "cats", "balance", "users")], [before[0][k] for k in ("tx", "cats", "balance", "users")])
        self.assertEqual((self.wealth()["mine"]["net"], self.wealth()["shared"]["net"], self.wealth(**other)["mine"]["net"]), before[1:])

    def cookie_of(self, who, password):
        r = urllib.request.Request(f"http://127.0.0.1:{self.srv.server_port}/api/login", json.dumps({"who": who, "password": password}).encode(), method="POST")
        with urllib.request.urlopen(r) as a:
            return a.headers["Set-Cookie"].split(";")[0]

    def test_full_copy_is_only_for_administrators(self):
        self.add_luca()
        other = {"auth": "Luca:secret-luca"}
        t = self.admin_ticket()
        for method, path in (("GET", "/api/admin/full-copy?t=" + t), ("GET", "/api/admin/copies"), ("POST", "/api/admin/ticket"), ("POST", "/api/admin/restore?t=" + t),
                             ("POST", "/api/admin/drive/start"), ("POST", "/api/admin/drive/check"), ("POST", "/api/admin/drive/now"), ("PUT", "/api/admin/drive"), ("DELETE", "/api/admin/drive")):
            self.assertEqual(self.call(path, method, {} if method != "GET" else None, **other)[0], 403, path)
            self.assertEqual(self.call(path, method, {} if method != "GET" else None, Cookie="x=1")[0], 401, path)
        self.assertEqual(self.call("/api/admin/full-copy")[0], 400)                # the password is always asked again
        self.assertEqual(self.call("/api/admin/full-copy?t=x")[0], 400)
        self.assertEqual(self.call("/api/admin/restore", "POST", b"x")[0], 400)
        self.assertEqual(self.call("/api/admin/ticket", "POST", {"password": "no"})[0], 400)
        for name in ("../conti.db", "x.db", "%2e%2e%2fconti.db", "/etc/passwd"):
            self.assertEqual(self.call(f"/api/admin/full-copy?t={t}&name={name}")[0], 400, name)
        self.assertEqual(self.call("/api/admin/restore?t=" + t, "POST", self.call("/api/backup")[1])[0], 400)      # the copy of one person is not enough
        self.assertEqual(self.call("/api/state")[0], 200)

    def test_full_copy_holds_no_server_secrets(self):
        with S.DB() as c:
            c.execute("INSERT INTO server VALUES('mail_password','hidden-mail')")
            D.put(c, client="a", secret="hidden-secret", refresh="hidden-token")
        data = self.call("/api/admin/full-copy?t=" + self.admin_ticket())[1]
        self.assertFalse(any(x in data for x in (b"hidden-mail", b"hidden-secret", b"hidden-token")))
        self.assertNotIn(b"hidden", self.call("/api/admin/copies")[1])
        self.ok("/api/admin/restore?t=" + self.admin_ticket(), "POST", data)
        with S.DB() as c:
            self.assertEqual(D.load(c)["refresh"], "hidden-token")                 # those of this server stay

    # ------------------------------------------------ the Android app
    def load_app(self, name, **auth):
        data = name if isinstance(name, bytes) else (Path(__file__).parent / "apk" / f"{name}.apk").read_bytes()
        code, a = self.call("/api/admin/app?t=" + self.admin_ticket(), "POST", data, **auth)
        return code, json.loads(a).get("error"), data

    def test_phones_get_the_loaded_app(self):
        PHONE = {"X-Conti-Phone": "0f8fad5b-d9cb-469f-a165-70867728950e", "X-Conti-Code": "5", "X-Conti-Version": "1.4.0", "X-Conti-Model": "Pixel <b>"}
        self.assertIsNone(json.loads(self.call("/api/app", **PHONE)[1])["app"])
        self.assertEqual(self.call("/api/app/file")[0], 404)
        for name in ("not-signed", b"", b"PK", b"x" * 5000, self.call("/api/admin/full-copy?t=" + self.admin_ticket())[1]):
            self.assertEqual(self.load_app(name)[0], 400)
        good = (Path(__file__).parent / "apk" / "number-5.apk").read_bytes()
        for cut in range(0, len(good), 97):                                         # a damaged file is refused, never an error of the server
            self.assertEqual(self.load_app(good[:cut])[0], 400)
            self.assertIn(self.load_app(good[:cut] + b"\xff\xff\xff\xff" + good[cut + 4:])[0], (200, 400))
            self.ok("/api/admin/app", "DELETE")
        self.assertEqual(self.load_app("number-5")[0], 200)
        self.assertIn("another key", self.load_app("other-key")[1])
        code, _, data = self.load_app("number-6")
        self.assertEqual(code, 200)
        self.assertIn("newer", self.load_app("number-5")[1])
        app = json.loads(self.call("/api/app", **PHONE)[1])["app"]
        self.assertEqual((app["code"], app["sha"], app["size"]), (6, S.phone.hashlib.sha256(data).hexdigest(), len(data)))
        self.assertEqual(self.call("/api/app/file")[1], data)
        self.call("/api/app", **{**PHONE, "X-Conti-Code": "1;x"})                   # nonsense is not written down
        a = json.loads(self.call("/api/admin/copies")[1])
        self.assertEqual([(p["name"], p["model"], p["code"]) for p in a["phones"]], [("Anna", "Pixel <b>", 5)])
        copy = self.call("/api/admin/full-copy?t=" + self.admin_ticket())[1]
        self.assertNotIn(b"Pixel", copy)
        self.ok("/api/admin/restore?t=" + self.admin_ticket(), "POST", copy)
        self.cookie = self.cookie_of("Anna", "secret-anna")
        self.assertEqual(json.loads(self.call("/api/app")[1])["app"]["code"], 6)    # the app stays when a copy comes back
        self.ok("/api/admin/app", "DELETE")
        self.assertIsNone(json.loads(self.call("/api/app")[1])["app"])

    def test_only_administrators_load_the_app(self):
        self.add_luca()
        t = self.admin_ticket()
        other = {"auth": "Luca:secret-luca"}
        self.assertEqual(self.call("/api/admin/app?t=" + t, "POST", b"x", **other)[0], 403)
        self.assertEqual(self.call("/api/admin/app", "DELETE", **other)[0], 403)
        self.assertEqual(self.call("/api/admin/app", "POST", b"x")[0], 400)         # the password is always asked again
        for path in ("/api/app", "/api/app/file"):
            self.assertEqual(self.call(path, Cookie="x=1")[0], 401)
        self.assertEqual(self.load_app("number-5")[0], 200)
        self.assertEqual(self.call("/api/app/file", **other)[0], 200)

    def test_copy_before_an_update(self):
        folder = S.DATA / "backup"
        old = set(folder.glob("before-v*"))
        S.before_update()
        self.assertEqual(set(folder.glob("before-v*")), old)                       # same version: nothing to do
        for made in (20701, 29900):
            with S.DB() as c:
                c.execute(f"PRAGMA user_version={made}")
            with mock.patch.object(S.time, "strftime", return_value=str(made)):
                S.before_update()
            S.init_db()
        new = sorted(set(folder.glob("before-v*")) - old)
        self.assertEqual(len(new), 2)
        name = new[1].name                                                         # made by 2.99.0
        self.assertIn(name, [c["name"] for c in self.ok("/api/admin/copies")["copies"]])
        t = self.admin_ticket()
        self.assertEqual(self.call(f"/api/admin/restore?t={t}&name={name}", "POST", b"")[0], 409)
        self.assertEqual(self.call(f"/api/admin/restore?t={t}&name={new[0].name}", "POST", b"")[0], 200)

    def test_database_of_a_newer_version_still_works(self):
        with S.DB() as c:
            c.execute("ALTER TABLE wealth_values ADD COLUMN later REAL")
            c.execute("ALTER TABLE wealth_months ADD COLUMN later INTEGER NOT NULL DEFAULT 0")
        try:
            self.ok("/api/wealth", "POST", self.HOUSE)
            self.assertEqual(self.wealth()["shared"]["groups"]["home"], 25000000)
            self.ok("/api/admin/restore?t=" + self.admin_ticket(), "POST", self.call("/api/admin/full-copy?t=" + self.admin_ticket())[1])
        finally:
            with S.DB() as c:
                c.execute("ALTER TABLE wealth_values DROP COLUMN later")
                c.execute("ALTER TABLE wealth_months DROP COLUMN later")

    # ------------------------------------------------ Google Drive, with a pretend Google
    def google(self):
        g = type("G", (), {})()
        g.files, g.allowed, g.refuse, g.full, g.log = {}, False, False, False, []

        class M(BaseHTTPRequestHandler):
            def reply(self, code, obj, **h):
                self.send_response(code)
                for k, v in h.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(json.dumps(obj).encode())

            def handle_any(self):
                u, body = urlsplit(self.path), self.rfile.read(int(self.headers.get("Content-Length") or 0))
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                g.log.append((self.command, u.path))
                if u.path == "/device/code":
                    return self.reply(200, {"device_code": "dev", "user_code": "ABCD-EFGH", "verification_url": "https://www.google.com/device", "expires_in": 1800, "interval": 5})
                if u.path == "/token":
                    f = {k: v[0] for k, v in parse_qs(body.decode()).items()}
                    if f["grant_type"] == "refresh_token":
                        return self.reply(400, {"error": "invalid_grant"}) if g.refuse else self.reply(200, {"access_token": "acc"})
                    return self.reply(200, {"refresh_token": "ref", "access_token": "acc", "scope": D.SCOPE}) if g.allowed else self.reply(428, {"error": "authorization_pending"})
                if u.path == "/revoke":
                    return self.reply(200, {})
                if u.path.startswith("/put/") :
                    i = u.path[5:]
                    g.files[i]["data"] = body
                    return self.reply(200, {"id": i, "size": str(len(body))})
                if self.headers.get("Authorization") != "Bearer acc":
                    return self.reply(401, {})
                if g.full and self.command == "POST":
                    return self.reply(403, {"error": {"message": "x", "errors": [{"reason": "storageQuotaExceeded"}]}})
                if self.command == "GET":
                    wanted = [(i, f) for i, f in g.files.items() if not f.get("trashed") and (("folder" in q["q"]) == (f["mimeType"].endswith("folder"))) and ("parents" not in q["q"] or f"'{f['parents'][0]}'" in q["q"])]
                    return self.reply(200, {"files": [{"id": i, "name": f["name"]} for i, f in sorted(wanted, key=lambda x: x[1]["name"], reverse=True)]})
                if self.command == "PATCH":
                    g.files[u.path.rsplit("/", 1)[1]].update(json.loads(body))
                    return self.reply(200, {})
                i = f"file-{len(g.files):03}"
                g.files[i] = json.loads(body)
                return self.reply(200, {"id": i}, Location=f"{D.API}/put/{i}")
            do_GET = do_POST = do_PUT = do_PATCH = handle_any

            def log_message(self, *a):
                pass
        srv = ThreadingHTTPServer(("127.0.0.1", 0), M)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        old, D.AUTH, D.API = (D.AUTH, D.API), f"http://127.0.0.1:{srv.server_port}", f"http://127.0.0.1:{srv.server_port}"

        def stop():
            D.AUTH, D.API = old
            D.WAITING.clear()
            srv.shutdown()
            srv.server_close()
        self.addCleanup(stop)
        return g

    CLIENT = {"client": "1234567890-abc.apps.googleusercontent.com", "secret": "GOCSPX-secret"}

    def connect(self, g):
        r = self.ok("/api/admin/drive/start", "POST", self.CLIENT)
        self.assertEqual((r["code"], r["url"]), ("ABCD-EFGH", "https://www.google.com/device"))
        self.assertFalse(self.ok("/api/admin/drive/check", "POST", {})["done"])
        g.allowed = True
        D.WAITING["next"] = 0
        self.assertTrue(self.ok("/api/admin/drive/check", "POST", {})["done"])

    def test_drive_copies(self):
        g = self.google()
        for bad in ({"client": "x"}, {"secret": ""}, {"client": "https://evil.example/.apps.googleusercontent.com"}):
            self.assertEqual(self.call("/api/admin/drive/start", "POST", {**self.CLIENT, **bad})[0], 400, bad)
        self.assertEqual(self.call("/api/admin/drive/now", "POST", {})[0], 400)
        self.connect(g)
        self.ok("/api/admin/drive/now", "POST", {})
        folder = next(i for i, f in g.files.items() if f["mimeType"].endswith("folder"))
        copy = next(f for f in g.files.values() if "data" in f)
        self.assertEqual((g.files[folder]["name"], copy["parents"]), ("Conti di casa", [folder]))
        self.ok("/api/admin/restore?t=" + self.admin_ticket(), "POST", copy["data"])       # what is on the Drive can be loaded back
        self.cookie = self.cookie_of("Anna", "secret-anna")
        g.files["mine"] = {"name": "holiday.db", "mimeType": "x", "parents": [folder]}
        for n in range(35):
            g.files[f"old-{n:03}"] = {"name": f"conti-completo-2029-01-{n % 28 + 1:02}-{n:04}.db", "mimeType": "x", "parents": [folder]}
        self.ok("/api/admin/drive/now", "POST", {})
        kept = [f["name"] for f in g.files.values() if not f.get("trashed") and f["name"].startswith("conti-completo")]
        self.assertEqual(len(kept), D.KEEP)
        self.assertFalse(g.files["mine"].get("trashed"))
        self.assertEqual(sum(f["mimeType"].endswith("folder") for f in g.files.values()), 1)
        self.ok("/api/admin/drive", "DELETE")
        self.assertIn(("POST", "/revoke"), g.log)
        with S.DB() as c:
            self.assertEqual(D.load(c), {})

    def test_drive_troubles(self):
        g = self.google()
        self.connect(g)
        g.full = True
        self.assertIn("no space", json.loads(self.call("/api/admin/drive/now", "POST", {})[1])["error"])
        d = self.ok("/api/admin/copies")["drive"]
        self.assertEqual((d["error"], d["last"], self.state()["backup_problem"]), ("failed", None, False))       # only just connected
        g.full, g.refuse = False, True
        self.assertIn("connect the account again", json.loads(self.call("/api/admin/drive/now", "POST", {})[1])["error"])
        self.assertTrue(self.state()["backup_problem"])
        g.refuse = False
        self.ok("/api/admin/drive/now", "POST", {})
        self.assertFalse(self.state()["backup_problem"])

    def test_when_a_copy_is_due(self):
        at = lambda d, h, m=0: dt.datetime(2030, 1, d, h, m)
        s = {"refresh": "x", "time": "23:00"}
        self.assertFalse(D.due({}, at(10, 12)))
        self.assertTrue(D.due(s, at(10, 12)))                                       # never done
        s["last"] = str(at(9, 23, 1).timestamp())
        self.assertFalse(D.due(s, at(10, 22, 59)))
        self.assertTrue(D.due(s, at(10, 23)))
        self.assertTrue(D.due(s, at(11, 8)))                                        # the server was off in the evening
        self.assertFalse(D.due({**s, "retry": str(at(10, 23, 30).timestamp())}, at(10, 23, 10)))
        self.assertEqual(self.call("/api/admin/drive", "PUT", {"time": "25:00"})[0], 400)
        self.ok("/api/admin/drive", "PUT", {"time": "21:30"})
        self.assertEqual(self.ok("/api/admin/copies")["drive"]["time"], "21:30")


    # ------------------------------------------------ investment accounts
    DIRECT = {"kind": "investment", "name": "Broker", "shared": True, "amount": 100000, "date": "2030-01-10"}

    def broker(self, **more):
        i = self.ok("/api/wealth", "POST", {**self.DIRECT, **more})["id"]
        return i, self.ok(f"/api/wealth/{i}/holdings", "POST", {"name": "World ETF", "isin": "IE00B4L5Y983", "symbol": "SWDA.MI", "class": "stocks"})["id"]

    def folio(self, i, **auth):
        w = self.wealth(**auth)
        return next(r for v in ("shared", "mine") for r in w[v]["rows"] if r.get("id") == i)

    def op(self, i, code=200, **f):
        c, data = self.call(f"/api/wealth/{i}/ops", "POST", {"date": "2030-01-10", **f})
        self.assertEqual(c, code, data)
        return json.loads(data)

    def test_portfolio_average_and_cash(self):
        i, h = self.broker()
        self.op(i, kind="opening", holding=h, units=10, price=80)                      # already owned: the cash does not move
        self.op(i, kind="buy", holding=h, units=5, price=100.5, fee=250)               # 502.50 + 2.50
        r = self.folio(i)["portfolio"]
        self.assertEqual((r["cash"], r["holdings"][0]["units"], r["holdings"][0]["cost"], round(r["holdings"][0]["average"], 4)), (100000 - 50500, 15, 130500, 87))
        self.assertEqual((r["holdings"][0]["price"], r["holdings"][0]["value"], r["gain"]), (100.5, 150750, 20250))
        self.assertEqual(self.folio(i)["amount"], 49500 + 150750)
        self.op(i, kind="sell", holding=h, units=5, price=110, fee=100, tax=500)
        r = self.folio(i)["portfolio"]
        self.assertEqual((r["cash"], r["holdings"][0]["units"], r["holdings"][0]["cost"], r["earned"]), (49500 + 54400, 10, 87000, 54400 - 43500))
        self.op(i, 400, kind="sell", holding=h, units=11, price=1)
        self.op(i, 400, kind="sell", holding=h, units=1, price=1, date="2030-01-01")   # before owning it
        self.op(i, kind="income", holding=h, amount=1000, tax=260)
        self.op(i, kind="cost", amount=300)
        self.assertEqual(self.folio(i)["portfolio"]["cash"], 103900 + 740 - 300)
        self.ok(f"/api/wealth/{i}", "PUT", {**self.DIRECT, "amount": 104000})          # the real cash, as the broker shows it
        self.assertEqual(self.folio(i)["portfolio"]["cash"], 104000)
        self.op(i, kind="withdraw", amount=4000)
        self.assertEqual(self.folio(i)["portfolio"]["cash"], 100000)
        self.op(i, kind="sell", holding=h, units=10, price=110)
        ops = self.folio(i)["portfolio"]["ops"]
        buy = next(o for o in ops if o["kind"] == "opening")
        self.assertEqual(self.call(f"/api/wealth/{i}/ops/{buy['id']}", "DELETE")[0], 400)      # the sale would have nothing to sell
        self.assertEqual(self.folio(i)["portfolio"]["holdings"][0]["units"], 0)

    def test_bonds_are_quoted_for_a_hundred(self):
        i, _ = self.broker()
        b = self.ok(f"/api/wealth/{i}/holdings", "POST", {"name": "Bond 2034", "class": "bonds", "per100": True, "maturity": "2034-03-01", "coupon": 3.5, "price": 101})["id"]
        self.op(i, kind="buy", holding=b, units=500, price=98.5)
        r = next(x for x in self.folio(i)["portfolio"]["holdings"] if x["id"] == b)
        self.assertEqual((r["cost"], r["value"], r["average"]), (49250, 50500, 98.5))
        self.assertEqual(self.folio(i)["portfolio"]["split"]["bonds"], 50500)

    def test_portfolio_of_others(self):
        self.add_luca()
        other = {"auth": "Luca:secret-luca"}
        i, h = self.broker(shared=False, name="Secret broker")
        o = self.op(i, kind="opening", holding=h, units=1, price=10)["id"]
        pl = self.ok(f"/api/wealth/{i}/plans", "POST", {"holding": h, "amount": 5000, "day": 20, "time": "15:00"})["id"]
        for method, path, body in (("POST", "ops", {"kind": "cost", "amount": 1, "date": "2030-01-10"}), ("DELETE", f"ops/{o}", None), ("PUT", f"holdings/{h}", {"name": "x", "class": "other"}),
                                   ("DELETE", f"holdings/{h}", None), ("DELETE", f"plans/{pl}", None), ("PUT", f"plans/{pl}", {"skip": True})):
            self.assertEqual(self.call(f"/api/wealth/{i}/{path}", method, body, **other)[0], 400, path)
            self.assertEqual(self.call(f"/api/wealth/{i}/{path}", method, body, Cookie="x=1")[0], 401, path)
        mine = self.ok("/api/wealth", "POST", {**self.DIRECT, "shared": False}, **other)["id"]
        for path in (f"ops/{o}", f"holdings/{h}", f"plans/{pl}"):                         # not even through an item of one's own
            self.assertEqual(self.call(f"/api/wealth/{mine}/{path}", "DELETE", **other)[0], 400)
        self.assertEqual(self.call(f"/api/wealth/{mine}/ops", "POST", {"kind": "opening", "holding": h, "units": 1, "price": 1, "date": "2030-01-10"}, **other)[0], 400)
        for path in ("/api/wealth", "/api/state", "/api/backup"):
            data = self.call(path, **other)[1]
            self.assertFalse(any(x in data for x in (b"Secret broker", b"World ETF", b"SWDA")), path)
        for body in ({"kind": "deposit", "amount": 100, "account": 1, "date": "2030-01-10"},):       # it would show in the one-offs of everybody
            self.assertEqual(self.call(f"/api/wealth/{i}/ops", "POST", body)[0], 400)
        fund = self.state()["fixed"][1]["id"]
        self.assertEqual(self.call(f"/api/fixed/{fund}", "PUT", {"name": "Fund", "amount": 10000, "day": 5, "invest": True, "target": i})[0], 400)
        self.assertEqual(self.state()["extras"], [])

    def test_invested_fixed_cost_reaches_its_account(self):
        i, _ = self.broker()
        fund = self.state()["fixed"][1]["id"]
        bank = self.state()["accounts"][0]["id"]
        self.ok(f"/api/fixed/{fund}", "PUT", {"name": "Fund", "amount": 10000, "day": 20, "invest": True, "account": bank, "target": i, "from": "2030-01"})
        S.automatic()
        self.assertEqual(self.folio(i)["portfolio"]["cash"], 100000)
        net = self.wealth()["shared"]["net"]
        type(self).day = dt.date(2030, 1, 20)
        S.automatic()
        S.automatic()
        self.assertEqual(self.folio(i)["portfolio"]["cash"], 110000)
        self.assertEqual(self.wealth()["shared"]["net"], net)                             # from one pocket to the other
        self.ok(f"/api/fixed/{fund}", "PUT", {"name": "Fund", "amount": 15000, "day": 20, "invest": True, "target": i, "from": "2030-02"})
        type(self).day = dt.date(2030, 4, 2)                                             # the server was off for a while
        S.automatic()
        self.assertEqual([(o["date"], o["amount"], o["note"]) for o in self.folio(i)["portfolio"]["ops"]],
                         [("2030-03-20", 15000, "Fund"), ("2030-02-20", 15000, "Fund"), ("2030-01-20", 10000, "Fund")])
        self.assertEqual(next(f["target"] for f in self.state()["fixed"] if f["id"] == fund), i)
        why = {w["what"]: w["amount"] for w in self.wealth()["shared"]["change"]["why"]}
        self.assertNotIn("market", why)
        self.ok("/api/reset", "POST", {"confirm": True})
        self.assertEqual(self.folio(i)["portfolio"]["cash"], 140000)

    def test_payment_from_the_budget(self):
        i, _ = self.broker()
        bank = self.state()["accounts"][0]
        o = self.op(i, kind="deposit", amount=20000, account=bank["id"])["id"]
        s = self.state()
        self.assertEqual((s["accounts"][0]["balance"], s["extras"][0]["amount"], s["extras"][0]["note"], s["balance"]["check"]), (bank["balance"] - 20000, 20000, "Broker", 0))
        x = s["extras"][0]
        self.ok(f"/api/extras/{x['id']}", "PUT", {"date": "2030-01-10", "amount": 25000, "account": bank["id"]})
        self.assertEqual(self.folio(i)["portfolio"]["cash"], 125000)
        self.assertEqual(self.call(f"/api/extras/{x['id']}", "PUT", {"date": "2030-01-10", "amount": -5, "account": bank["id"]})[0], 400)
        self.ok(f"/api/wealth/{i}/ops/{o}", "DELETE")
        self.assertEqual((self.state()["extras"], self.state()["accounts"][0]["balance"], self.folio(i)["portfolio"]["cash"]), ([], bank["balance"], 100000))

    def test_repeated_transfer(self):
        a, b = (x["id"] for x in self.state()["accounts"][:2])
        r = self.ok("/api/recurring", "POST", {"src": a, "dst": b, "amount": 1000, "note": "Card", "every": 1, "date": "2030-01-31"})["id"]
        self.assertEqual(self.state()["moves"], [])
        type(self).day = dt.date(2030, 4, 30)
        S.automatic()
        S.automatic()
        self.assertEqual([m["date"] for m in self.state()["moves"]], ["2030-04-30", "2030-03-31", "2030-02-28", "2030-01-31"])
        self.assertEqual(self.state()["recurring"][0]["next"], "2030-05-31")
        self.ok(f"/api/recurring/{r}", "PUT", {"src": a, "dst": b, "amount": 2000, "every": 3, "date": "2030-04-30"})      # today: at once
        self.assertEqual((self.state()["moves"][0]["amount"], self.state()["recurring"][0]["next"]), (2000, "2030-07-30"))
        for bad in ({"every": 0}, {"dst": a}, {"date": "2030-04-01"}, {"date": "2032-01-01"}, {"amount": 0}):
            self.assertEqual(self.call(f"/api/recurring/{r}", "PUT", {"src": a, "dst": b, "amount": 5, "every": 1, "date": "2030-05-01", **bad})[0], 400, bad)
        self.ok("/api/restore?replace=1", "POST", self.call("/api/backup")[1])
        self.assertEqual(self.state()["recurring"][0]["amount"], 2000)
        self.ok(f"/api/recurring/{self.state()['recurring'][0]['id']}", "DELETE")
        self.assertEqual(len(self.state()["moves"]), 5)

    def market(self, answer):
        """A pretend price service: answer(path, query) -> dict, or an error code."""
        seen = []

        class M(BaseHTTPRequestHandler):
            def do_GET(self):
                u = urlsplit(self.path)
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                seen.append((u.path, q))
                a = answer(u.path, q)
                self.send_response(a if isinstance(a, int) else 200)
                self.end_headers()
                self.wfile.write(json.dumps(a).encode())

            def log_message(self, *a):
                pass
        srv = ThreadingHTTPServer(("127.0.0.1", 0), M)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        old, MK.BASE = MK.BASE, f"http://127.0.0.1:{srv.server_port}"
        self.addCleanup(lambda: (setattr(MK, "BASE", old), srv.shutdown(), srv.server_close(), S.WAIT.clear(), setattr(S, "clock", REAL_CLOCK)))
        return seen

    @staticmethod
    def quotes(points, currency="EUR", price=100.0):
        """points = [(datetime, open, close)]"""
        return {"chart": {"result": [{"meta": {"currency": currency, "regularMarketPrice": price, "regularMarketTime": int(points[-1][0].timestamp()) if points else 0},
                                      "timestamp": [int(p[0].timestamp()) for p in points], "indicators": {"quote": [{"open": [p[1] for p in points], "close": [p[2] for p in points]}]}}]}}

    def test_planned_purchase_at_the_price_of_the_hour(self):
        """Near today, because exact times are kept only for the last weeks."""
        real = dt.datetime.now().replace(minute=0, second=0, microsecond=0)
        due = (real - dt.timedelta(days=3)).replace(hour=15)
        shift = dt.date(2030, 1, 10)
        type(self).day = due.date() - dt.timedelta(days=1)
        with S.DB() as c:
            S.put(c, "start", "2020-01")
        S.clock = lambda: dt.datetime.combine(self.day, dt.time(23))
        bars = [(due - dt.timedelta(minutes=15), 90, 91), (due, None, None), (due + dt.timedelta(minutes=15), 92.5, 93), (due + dt.timedelta(minutes=30), 99, 99)]
        up = [True]
        self.market(lambda path, q: self.quotes(bars) if up[0] else 429)
        i, h = self.broker(amount=100000, date=type(self).day.isoformat())
        p = {"holding": h, "amount": 100000, "day": due.day, "time": "15:00", "fee": 200, "whole": True}
        self.ok(f"/api/wealth/{i}/plans", "POST", p)
        S.automatic()
        self.assertEqual(self.folio(i)["portfolio"]["ops"], [])                           # not yet
        type(self).day = due.date()
        up[0] = False
        S.automatic()
        self.assertEqual((self.folio(i)["portfolio"]["ops"], self.folio(i)["portfolio"]["plans"][0]["problem"]), ([], "price"))
        up[0] = True
        S.automatic()
        self.assertEqual(self.folio(i)["portfolio"]["ops"], [])                           # a failure is not tried again at once
        S.WAIT.clear()
        S.automatic()
        S.automatic()
        r = self.folio(i)["portfolio"]
        self.assertEqual(len(r["ops"]), 1)
        o = r["ops"][0]
        self.assertEqual((o["date"], o["units"], o["price"], o["amount"], o["fee"], o["auto"]), (due.date().isoformat(), 10, 92.5, 92500, 200, 1))
        self.assertEqual((r["cash"], r["plans"][0]["problem"], r["plans"][0]["next"]), (7300, None, S.add_months(due.strftime("%Y-%m"), 1)))
        self.ok(f"/api/wealth/{i}/plans/{r['plans'][0]['id']}", "PUT", {"skip": True})
        self.assertEqual(self.folio(i)["portfolio"]["plans"][0]["next"], S.add_months(due.strftime("%Y-%m"), 2))
        type(self).day = shift

    def test_planned_purchase_without_money_or_price(self):
        i, h = self.broker(amount=5000)
        self.market(lambda path, q: self.quotes([(dt.datetime(2030, 1, 20), 100, 100)]))
        S.clock = lambda: dt.datetime.combine(self.day, dt.time(20))
        by_hand = self.ok(f"/api/wealth/{i}/holdings", "POST", {"name": "Bond", "class": "bonds"})["id"]
        a = self.ok(f"/api/wealth/{i}/plans", "POST", {"holding": h, "amount": 100000, "day": 20, "time": "09:30", "whole": True})["id"]
        b = self.ok(f"/api/wealth/{i}/plans", "POST", {"holding": by_hand, "amount": 1000, "day": 20, "time": "09:30"})["id"]
        type(self).day = dt.date(2030, 1, 20)
        old, MK.price_at = MK.price_at, lambda *x: (dt.date(2030, 1, 20), 100.0)
        try:
            S.automatic()
        finally:
            MK.price_at = old
        plans = {p["id"]: p["problem"] for p in self.folio(i)["portfolio"]["plans"]}
        self.assertEqual(plans, {a: "cash", b: "price"})
        self.op(i, kind="buy", holding=by_hand, units=10, price=1, date="2030-01-20", plan=b)      # written by hand: the plan goes on
        self.assertEqual({p["id"]: p["next"] for p in self.folio(i)["portfolio"]["plans"]}, {a: "2030-01", b: "2030-02"})

    def test_search_and_prices(self):
        found = {"IE00B4L5Y983": [{"symbol": "IWDA.L", "longname": "iShares Core MSCI World", "quoteType": "ETF", "exchDisp": "London"}],
                 "iShares Core MSCI World": [{"symbol": "SWDA.MI", "longname": "iShares Core MSCI World", "quoteType": "ETF", "exchDisp": "Milan"}, {"symbol": "X", "quoteType": "FUTURE"}, "junk"]}
        now = dt.datetime.now()

        def answer(path, q):
            if path.endswith("/search"):
                return {"quotes": found.get(q["q"], [])}
            return self.quotes([(now, 1, 1)], "USD" if path.endswith("IWDA.L") else "EUR", 101.25)
        seen = self.market(answer)
        r = self.ok("/api/securities?q=IE00B4L5Y983")["found"]
        self.assertEqual([(x["symbol"], x["currency"], x["usable"], x["isin"], x["class"]) for x in r], [("SWDA.MI", "EUR", True, "IE00B4L5Y983", "stocks"), ("IWDA.L", "USD", True, "IE00B4L5Y983", "stocks")])
        self.assertEqual(self.call("/api/securities?q=IE00B4L5Y983", Cookie="x=1")[0], 401)
        self.assertEqual(self.call("/api/securities?q=x")[0], 400)
        i, h = self.broker()
        self.op(i, kind="opening", holding=h, units=2, price=80)
        self.assertEqual(self.ok("/api/prices", "POST", {})["missing"], 0)
        with S.DB() as c:
            self.assertEqual(c.execute("SELECT price FROM prices").fetchone()[0], 101.25)
        self.assertTrue(all("2" != v for _, q in seen for v in q.values()))               # only the code goes out
        self.ok("/api/admin/prices", "PUT", {"on": False})
        n = len(seen)
        self.assertEqual((self.call("/api/securities?q=IE00B4L5Y983")[0], self.ok("/api/prices", "POST", {})["asked"], len(seen)), (400, 0, n))

    # ------------------------------------------------ one's own movements
    def purse(self, name="Mine", amount=100000, kind="account", auth=None, **more):
        return self.ok("/api/wealth", "POST", {"kind": kind, "name": name, "shared": False, "date": "2030-01-01", "amount": amount, **more}, **({"auth": auth} if auth else {}))["id"]

    def own(self, kind, code=200, i=None, auth=None, **f):
        c, d = self.call("/api/own/moves" + (f"/{i}" if i else ""), "PUT" if i else "POST", {"kind": kind, "amount": 1000, "date": "2030-01-10", "person": self.state()["people"][0]["id"], **f}, **({"auth": auth} if auth else {}))[:2]
        self.assertEqual(c, code, d)
        return json.loads(d).get("id")

    def held(self, auth=None):
        s = json.loads(self.call("/api/state", **({"auth": auth} if auth else {}))[1])
        return {a["name"]: a["balance"] for a in s["own"]["accounts"]}

    def check(self):
        return self.state()["balance"]["check"]

    def test_own_movements_move_the_balance(self):
        a, b = self.purse(), self.purse("Savings", 50000, "deposit")
        label = self.ok("/api/own/labels", "POST", {"name": "Lunches"})["id"]
        self.assertEqual(self.ok("/api/own/labels", "POST", {"name": "lunches"})["id"], label)
        self.own("in", to=f"p{a}", amount=200000)
        i = self.own("out", **{"from": f"p{a}"}, amount=3000, label=label, note="Secret")
        self.own("transfer", **{"from": f"p{a}"}, to=f"p{b}", amount=10000)
        self.assertEqual(self.held(), {"Mine": 287000, "Savings": 60000})
        w = {r["name"]: r["amount"] for r in self.wealth()["mine"]["rows"]}
        self.assertEqual(w, {"Mine": 287000, "Savings": 60000})                     # the same figure in Wealth
        self.own("out", i=i, **{"from": f"p{b}"}, amount=5000, label=label)
        self.assertEqual(self.held(), {"Mine": 290000, "Savings": 55000})
        self.assertEqual(self.ok(f"/api/own/labels/{label}", "DELETE")["result"], "archived")
        self.ok(f"/api/own/moves/{i}", "DELETE")
        self.assertEqual(self.held(), {"Mine": 290000, "Savings": 60000})
        self.ok(f"/api/wealth/{a}", "PUT", {"kind": "account", "name": "Mine", "date": "2030-01-10", "amount": -500})     # the real balance, written by hand
        self.assertEqual(self.held()["Mine"], -500)
        self.own("in", to=f"p{a}", amount=700)
        self.assertEqual((self.held()["Mine"], self.check()), (200, 0))
        self.ok(f"/api/wealth/{b}", "DELETE")
        self.assertEqual(self.held(), {"Mine": 200})                                # the other account does not change

    def test_own_money_and_the_shared_accounts(self):
        a, s = self.purse(), self.state()
        bank, food, before = s["accounts"][0]["id"], s["cats"][0]["id"], s["accounts"][0]["balance"]
        start = self.check()
        i = self.own("transfer", **{"from": f"p{a}"}, to=f"s{bank}", amount=20000, note="January")
        j = self.own("transfer", **{"from": f"s{bank}"}, to=f"p{a}", amount=3000)
        k = self.own("common", **{"from": f"p{a}"}, common=food, amount=4000, note="Market", title="Extra deposit")
        m = self.own("out", **{"from": f"s{bank}"}, amount=1500, note="Secret", title="Extra withdrawal")
        s = self.state()
        self.assertEqual(self.held(), {"Mine": 100000 - 20000 + 3000 - 4000})
        self.assertEqual(s["accounts"][0]["balance"], before + 20000 - 3000 - 1500)
        self.assertEqual(s["balance"]["check"], start)                              # the budget reconciles exactly as before
        self.assertEqual([(d["amount"], d["note"], d["account"]) for d in s["deposits"]], [(-1500, "Extra withdrawal", bank), (4000, "Extra deposit", None), (-3000, "", bank), (20000, "January", bank)])
        self.assertEqual([(x["amount"], x["note"], x["account"], x["tied"]) for x in s["tx"]], [(4000, "Market", None, k)])
        self.assertEqual({x["id"]: (x["box_src"], x["box_dst"], x["common"]) for x in s["own"]["moves"]}, {i: (None, bank, None), j: (bank, None, None), k: (None, None, food), m: (bank, None, None)})
        # the others see who and how much, not the account nor what it was for; and they cannot break the two halves
        self.add_luca()
        luca = {"auth": "Luca:secret-luca"}
        seen = self.call("/api/state", **luca)[1]
        for word in (b"Secret", b"Mine"):
            self.assertNotIn(word, seen)
        self.assertEqual({d["tied"] for d in json.loads(seen)["deposits"]}, {0})
        dep = s["deposits"][-1]
        for auth in ({}, luca):
            self.assertEqual(self.call(f"/api/deposits/{dep['id']}", "PUT", {**dep, "amount": 1}, **auth)[0], 400)
            self.assertEqual(self.call(f"/api/deposits/{dep['id']}", "DELETE", **auth)[0], 400)
            self.assertEqual(self.call(f"/api/tx/{s['tx'][0]['id']}", "DELETE", **auth)[0], 400)
        for method, body in (("DELETE", None), ("PUT", {"kind": "in", "to": f"p{a}", "amount": 1, "date": "2030-01-10"})):
            self.assertEqual(self.call(f"/api/own/moves/{i}", method, body, **luca)[0], 400)
        self.own("out", 400, auth="Luca:secret-luca", **{"from": f"p{a}"})
        # changed and deleted from its own side, both halves follow
        self.own("transfer", i=i, **{"from": f"p{a}"}, to=f"s{bank}", amount=25000)
        self.assertEqual((self.state()["accounts"][0]["balance"], self.check()), (before + 20500, start))
        for x in (i, j, k, m):
            self.ok(f"/api/own/moves/{x}", "DELETE")
        s = self.state()
        self.assertEqual((s["deposits"], s["tx"], s["accounts"][0]["balance"], self.held()), ([], [], before, {"Mine": 100000}))

    def test_own_money_to_investments(self):
        self.dollars()
        a, b = self.purse(), self.purse("Broker", 0, "investment")
        usd = self.purse("Abroad", 0, "investment", currency="USD")
        self.own("transfer", **{"from": f"p{a}"}, to=f"p{b}", amount=30000)
        i = self.own("transfer", **{"from": f"p{b}"}, to=f"p{usd}", amount=9500)               # at 0.95
        self.assertEqual(self.held(), {"Mine": 70000, "Broker": 20500, "Abroad": 10000})
        self.own("transfer", i=i, **{"from": f"p{b}"}, to=f"p{usd}", amount=9500, there=9900)
        self.assertEqual(self.held()["Abroad"], 9900)
        op = self.folio(usd)["portfolio"]["ops"][0]
        self.assertEqual((op["amount"], op["home"], op["tied"]), (9900, 9500, i))
        self.assertEqual(self.call(f"/api/wealth/{usd}/ops/{op['id']}", "DELETE")[0], 400)
        self.assertEqual(self.call(f"/api/wealth/{usd}/ops/{op['id']}", "PUT", {"kind": "deposit", "amount": 1, "date": "2030-01-10"})[0], 400)
        self.ok(f"/api/wealth/{usd}", "DELETE")
        self.assertEqual(self.held(), {"Mine": 70000, "Broker": 20500})

    def test_own_movements_that_repeat(self):
        a, s = self.purse(), self.state()
        bank = s["accounts"][0]["id"]
        self.own("in", to=f"p{a}", amount=200000, every=1, date="2030-01-31", note="Salary")
        self.own("transfer", **{"from": f"p{a}"}, to=f"s{bank}", amount=50000, every=1, date="2030-01-10")
        self.assertEqual(self.held(), {"Mine": 50000})                              # the one of today is done at once
        type(self).day = dt.date(2030, 3, 31)
        S.automatic()
        S.automatic()
        self.assertEqual(self.held(), {"Mine": 100000 + 3 * 200000 - 3 * 50000})
        self.assertEqual([m["date"] for m in self.state()["own"]["moves"] if m["kind"] == "in"], ["2030-03-31", "2030-02-28", "2030-01-31"])
        self.assertEqual(len([d for d in self.state()["deposits"]]), 3)
        r = next(r for r in self.state()["own"]["rules"] if r["kind"] == "in")
        self.add_luca()
        self.assertEqual(self.call(f"/api/own/rules/{r['id']}", "DELETE", auth="Luca:secret-luca")[0], 400)
        self.ok(f"/api/own/rules/{r['id']}", "DELETE")
        self.assertEqual(len(self.state()["own"]["rules"]), 1)

    def test_own_movements_refused(self):
        a, s = self.purse(), self.state()
        bank, other, food = s["accounts"][0]["id"], s["accounts"][1]["id"], s["cats"][0]["id"]
        shared = self.ok("/api/wealth", "POST", {"kind": "deposit", "name": "Joint", "shared": True, "date": "2030-01-01", "amount": 1})["id"]
        pension = self.purse("Pension", 1, "pension")
        inv = self.purse("Inv", 1, "investment")
        for kind, f in (("out", {"from": "x1"}), ("out", {}), ("out", {"from": f"p{a}", "amount": 0}), ("out", {"from": f"p{a}", "label": 99}), ("out", {"from": f"p{inv}"}), ("in", {"to": f"s{bank}"}), ("in", {"to": f"p{a}", "amount": -5}),
                        ("transfer", {"from": f"p{a}", "to": f"p{a}"}), ("transfer", {"from": f"s{bank}", "to": f"s{other}"}), ("transfer", {"from": f"p{a}", "to": f"p{shared}"}), ("transfer", {"from": f"p{a}", "to": f"p{pension}"}),
                        ("transfer", {"from": f"p{a}", "to": f"s{bank}", "person": 99}), ("common", {"from": f"s{bank}", "common": food}), ("common", {"from": f"p{a}", "common": 99}), ("common", {"from": f"p{a}", "common": food, "every": 1}),
                        ("in", {"to": f"p{a}", "date": "2030-02-01"}), ("in", {"to": f"p{a}", "date": "2029-01-01"}), ("in", {"to": f"p{a}", "every": 13}), ("gift", {"to": f"p{a}"}), ("transfer", {"from": f"p{a}", "to": ["s1"]})):
            self.own(kind, 400, **f)
        self.assertEqual(self.state()["own"]["moves"], [])
        self.assertEqual(self.call("/api/own/moves", "POST", {}, Cookie="x=1")[0], 401)

    def test_own_movements_in_copies(self):
        self.add_luca()
        luca = "Luca:secret-luca"
        a, l, bank = self.purse(), self.purse("HisOwn", 5000, auth=luca), self.state()["accounts"][0]["id"]
        inv = self.purse("Broker", 0, "investment")
        label = self.ok("/api/own/labels", "POST", {"name": "Lunches"})["id"]
        self.own("out", **{"from": f"p{a}"}, amount=3000, label=label)
        self.own("transfer", **{"from": f"p{a}"}, to=f"s{bank}", amount=20000)
        self.own("transfer", **{"from": f"p{a}"}, to=f"p{inv}", amount=7000)
        self.own("transfer", **{"from": f"p{a}"}, to=f"s{bank}", amount=100, every=1, date="2030-01-20")
        n = self.own("transfer", auth=luca, **{"from": f"p{l}"}, to=f"s{bank}", amount=900, note="Shown")
        self.own("transfer", auth=luca, **{"from": f"p{l}"}, to=f"s{bank}", amount=100, every=1, date="2030-01-20")
        self.own("in", auth=luca, to=f"p{l}", amount=50, note="HisSecret")
        before, his = self.held(), self.held(luca)
        copy = self.call("/api/backup")[1]
        for word in (b"HisSecret", b"HisOwn"):
            self.assertNotIn(word, copy)
        self.own("out", **{"from": f"p{a}"}, amount=1)
        for _ in range(2):
            self.ok("/api/restore?replace=1", "POST", copy)
            self.assertEqual((self.held(), self.held(luca)), (before, his))
            s, o = self.state(), json.loads(self.call("/api/state", auth=luca)[1])["own"]
            self.assertEqual((len(s["own"]["moves"]), len(s["own"]["rules"]), len(s["own"]["labels"]), len(o["moves"]), len(o["rules"])), (3, 1, 1, 2, 1))
            self.assertTrue(next(m for m in s["own"]["moves"] if m["amount"] == 20000)["box_dst"])
        self.ok(f"/api/own/moves/{n}", "DELETE", auth=luca)                                     # still tied to its deposit
        self.assertEqual(len(self.state()["deposits"]), 1)
        for q in ("UPDATE own_moves SET kind='x'", "UPDATE own_moves SET amount='x'", "UPDATE own_rules SET every=0", "UPDATE own_rules SET next='<b>'", "UPDATE own_moves SET date='2031-01-01'"):
            self.assertEqual(self.call("/api/restore?replace=1", "POST", self.tampered(q))[0], 400, q)
        self.ok("/api/restore?replace=1", "POST", self.tampered("UPDATE own_moves SET deposit=NULL"))
        full = self.call("/api/admin/full-copy?t=" + self.admin_ticket())[1]
        self.ok("/api/admin/restore?t=" + self.admin_ticket(), "POST", full)
        self.cookie = self.cookie_of("Anna", "secret-anna")
        self.assertEqual((self.held(), self.held(luca)["HisOwn"]), (before, his["HisOwn"] + 900))

    def dollars(self, rates=((1, 0.90), (5, 0.80), (10, 0.95)), prices=()):
        """Made-up rates of January 2030, whatever is asked for; prices = {symbol: (currency, price)}"""
        def answer(path, q):
            symbol = path.rsplit("/", 1)[1]
            if symbol.startswith("USDEUR"):
                return self.quotes([(dt.datetime(2030, 1, d, 1), r, r) for d, r in rates], "EUR", rates[-1][1])
            if symbol in dict(prices):
                c, p = dict(prices)[symbol]
                return self.quotes([(dt.datetime(2030, 1, 10, 12), p, p)], c, p)
            return {}
        return self.market(answer)

    def test_account_in_dollars(self):
        self.dollars(prices={"ACME": ("USD", 150.0), "EURO.MI": ("EUR", 19.0)})
        i, h = self.broker(amount=0, date="2030-01-01", currency="USD")
        self.op(i, kind="deposit", amount=100000, home=91000, date="2030-01-01")            # 1000 dollars that cost 910 euro
        self.op(i, kind="deposit", amount=10000, date="2030-01-05")                         # 100 dollars, at the rate of the day
        self.op(i, kind="buy", holding=h, units=5, price=100, date="2030-01-05", fee=1000)  # 510 dollars, when they were worth 408 euro
        self.ok(f"/api/wealth/{i}/holdings/{h}", "PUT", {"name": "Acme", "class": "stocks", "symbol": "ACME"})
        self.assertEqual(self.ok("/api/prices", "POST", {})["missing"], 0)
        r, p = self.folio(i), self.folio(i)["portfolio"]
        self.assertEqual((p["currency"], p["cash"], p["total"], p["rate"]), ("USD", 59000, 134000, .95))
        self.assertEqual(r["amount"], 127300)                                               # 1340 dollars at 0.95
        s = p["holdings"][0]
        self.assertEqual((s["cost"], s["value"], s["gain"]), (51000, 75000, 24000))
        self.assertEqual(s["home"], {"value": 71250, "gain": 71250 - 40800, "exchange": 51000 * 95 // 100 - 40800})
        self.assertEqual([o["home"] for o in p["ops"] if o["kind"] == "deposit"], [8000, 91000])
        self.assertEqual(self.wealth()["shared"]["groups"]["invested"], 127300)
        # a European security inside it: paid in dollars
        e = self.ok(f"/api/wealth/{i}/holdings", "POST", {"name": "Euro", "class": "stocks", "symbol": "EURO.MI", "quoted": "EUR"})["id"]
        self.op(i, kind="buy", holding=e, units=10, price=16, date="2030-01-05")
        self.ok("/api/prices", "POST", {})
        s = next(x for x in self.folio(i)["portfolio"]["holdings"] if x["id"] == e)
        self.assertEqual((s["cost"], s["value"], s["home"]), (20000, 20000, {"value": 19000, "gain": 3000, "exchange": 0}))
        self.assertEqual(self.call("/api/settings", "PUT", {"currency": "GBP"})[0], 400)

    def test_security_in_dollars_paid_in_euro(self):
        self.dollars(prices={"ACME": ("USD", 150.0), "LON.L": ("GBp", 250.0)})
        i, _ = self.broker(amount=100000, date="2030-01-01")
        h = self.ok(f"/api/wealth/{i}/holdings", "POST", {"name": "Acme", "class": "stocks", "symbol": "ACME", "quoted": "USD"})["id"]
        o = self.op(i, kind="buy", holding=h, units=5, price=100, fx=.82, date="2030-01-05", fee=500)["id"]      # the rate the broker applied
        self.ok("/api/prices", "POST", {})
        p = self.folio(i)["portfolio"]
        s = next(x for x in p["holdings"] if x["id"] == h)
        self.assertEqual((p["currency"], p["cash"], s["cost"], s["price"], s["value"]), (None, 100000 - 41500, 41500, 142.5, 71250))
        self.assertEqual(s["home"]["gain"], 29750)
        self.assertEqual(s["home"]["exchange"], 48080 - 41500)                     # 506.10 dollars, today and then
        self.assertAlmostEqual(s["priced_at"], 150)
        self.ok(f"/api/wealth/{i}/ops/{o}", "PUT", {"kind": "buy", "holding": h, "units": 5, "price": 100, "date": "2030-01-05"})      # without it, the rate of the day
        self.assertEqual(self.folio(i)["portfolio"]["cash"], 60000)
        self.assertEqual(MK.latest("LON.L", "GBP")[1], 2.5)                                  # pence
        self.assertEqual(self.call(f"/api/wealth/{i}/holdings/{h}", "PUT", {"name": "Acme", "class": "stocks", "quoted": "EUR"})[0], 400)

    def test_account_in_dollars_by_hand_and_by_itself(self):
        self.market(lambda path, q: 429)
        new = {"kind": "investment", "name": "Abroad", "shared": True, "date": "2030-01-05", "amount": 10000, "currency": "USD"}
        self.assertEqual(self.call("/api/wealth", "POST", new)[0], 400)                      # never counted as if they were euro
        for c in ("usd", "US$", "", 5):
            self.assertEqual(self.call("/api/wealth", "POST", {**new, "fx": 1, "currency": c})[0], 400, c)
        i = self.ok("/api/wealth", "POST", {**new, "fx": .5})["id"]
        self.assertEqual(self.folio(i)["amount"], 5000)
        bank = self.state()["accounts"][0]
        self.op(i, kind="deposit", amount=2000, home=1100, date="2030-01-10", account=bank["id"])
        self.assertEqual(self.state()["accounts"][0]["balance"], bank["balance"] - 1100)     # euro leave the bank, dollars arrive
        self.assertEqual(self.folio(i)["portfolio"]["cash"], 12000)
        fund = self.state()["fixed"][1]["id"]
        self.ok(f"/api/fixed/{fund}", "PUT", {"name": "Fund", "amount": 10000, "day": 12, "invest": True, "target": i})
        type(self).day = dt.date(2030, 1, 12)
        S.automatic()
        o = self.folio(i)["portfolio"]["ops"][0]
        self.assertEqual((o["amount"], o["home"], o["auto"]), (20000, 10000, 1))
        before = self.folio(i)["amount"]
        copy = self.call("/api/backup")[1]
        self.ok(f"/api/wealth/{i}", "DELETE")
        with S.DB() as c:
            c.execute("DELETE FROM rates")
        self.ok("/api/restore?replace=1", "POST", copy)
        r = next(r for r in self.wealth()["shared"]["rows"] if r["name"] == "Abroad")
        self.assertEqual((r["amount"], r["portfolio"]["currency"]), (before, "USD"))
        for q in ("UPDATE wealth SET currency='<b>'", "UPDATE rates SET rate=0", "UPDATE rates SET rate='x'", "UPDATE ops SET home=-1", "UPDATE rates SET base='../'"):
            self.assertEqual(self.call("/api/restore?replace=1", "POST", self.tampered(q))[0], 400, q)

    def test_currencies_of_others_stay_out_of_copies(self):
        self.add_luca()
        self.market(lambda path, q: 429)
        self.ok("/api/wealth", "POST", {"kind": "investment", "name": "L", "shared": False, "date": "2030-01-05", "amount": 1, "currency": "CHF", "fx": 1.1}, auth="Luca:secret-luca")
        self.assertNotIn(b"CHF", self.call("/api/backup")[1])

    def test_portfolio_in_copies(self):
        i, h = self.broker()
        self.op(i, kind="opening", holding=h, units=3, price=50)
        self.ok(f"/api/wealth/{i}/plans", "POST", {"holding": h, "amount": 5000, "day": 20, "time": "15:00"})
        fund = self.state()["fixed"][1]["id"]
        self.ok(f"/api/fixed/{fund}", "PUT", {"name": "Fund", "amount": 10000, "day": 20, "invest": True, "target": i})
        before = self.folio(i)["portfolio"]
        copy = self.call("/api/backup")[1]
        self.ok(f"/api/wealth/{i}", "DELETE")
        self.ok("/api/restore?replace=1", "POST", copy)
        j = next(r["id"] for r in self.wealth()["shared"]["rows"] if r["name"] == "Broker")
        after = self.folio(j)["portfolio"]
        self.assertEqual((after["cash"], after["holdings"][0]["value"], len(after["plans"]), after["sources"]), (before["cash"], 15000, 1, [{"name": "Fund", "day": 20}]))
        for q in ("UPDATE ops SET units='x'", "UPDATE ops SET kind='x'", "UPDATE holdings SET symbol='../x'", "UPDATE plans SET time='<b>'", "UPDATE ops SET units=-1", "UPDATE plans SET next='0001-01'"):
            self.assertEqual(self.call("/api/restore?replace=1", "POST", self.tampered(q))[0], 400, q)


    def test_full_copy_covers_portfolios(self):
        i, h = self.broker(shared=False, name="Mine")
        self.op(i, kind="opening", holding=h, units=3, price=50)
        self.ok(f"/api/wealth/{i}/plans", "POST", {"holding": h, "amount": 5000, "day": 20, "time": "15:00"})
        j, _ = self.broker()
        fund, bank = self.state()["fixed"][1]["id"], self.state()["accounts"][0]["id"]
        self.ok(f"/api/fixed/{fund}", "PUT", {"name": "Fund", "amount": 10000, "day": 20, "invest": True, "target": j})
        self.op(j, kind="deposit", amount=700, account=bank)
        self.ok("/api/recurring", "POST", {"src": bank, "dst": self.state()["accounts"][1]["id"], "amount": 1000, "every": 1, "date": "2030-01-31"})
        look = lambda: [(r["name"], r["amount"], [(h["name"], h["units"], h["cost"]) for h in r["portfolio"]["holdings"]], len(r["portfolio"]["plans"]), r["portfolio"]["sources"])
                        for v in ("shared", "mine") for r in self.wealth()[v]["rows"] if r.get("portfolio")]
        before = look()
        data = self.call("/api/admin/full-copy?t=" + self.admin_ticket())[1]
        for x in (i, j):
            self.ok(f"/api/wealth/{x}", "DELETE")
        self.ok("/api/admin/restore?t=" + self.admin_ticket(), "POST", data)
        self.cookie = self.cookie_of("Anna", "secret-anna")
        self.assertEqual(look(), before)
        self.assertEqual(len(self.state()["recurring"]), 1)
        x = self.state()["extras"][0]                                             # the two halves of a payment are still one
        self.ok(f"/api/extras/{x['id']}", "DELETE")
        self.assertEqual(next(r["amount"] for r in self.wealth()["shared"]["rows"] if r["name"] == "Broker"), 100000)


    def test_demo_data_on_any_day(self):
        for day in ("2027-01-01", "2027-02-28", "2028-02-29", "2027-03-31", "2027-08-09", "2027-10-12", "2027-12-31"):
            type(self).day = dt.date.fromisoformat(day)
            for lang in ("it", "en"):
                with S.DB() as c:
                    who = DM.fill(c, S, lang)
                    s = S.state(c, c.execute("SELECT * FROM users WHERE id=?", (who[0],)).fetchone())
                    w = [S.wealth.report(c, i, self.day) for i in who]
                    left = c.execute("PRAGMA foreign_key_check").fetchall()
                self.assertEqual((s["balance"]["check"], left, len(s["cats"])), (0, [], 5), day)
                self.assertEqual(w[0]["shared"]["net"], w[1]["shared"]["net"])
                self.assertFalse({r["name"] for r in w[0]["mine"]["rows"]} & {r["name"] for r in w[1]["mine"]["rows"]})
                self.assertEqual(len(w[0]["shared"]["history"]), DM.MONTHS)
                self.assertTrue(all(h["amount"] > 0 for h in w[0]["both"]["history"]))

    def test_demo_server_is_apart(self):
        """A real server process with DEMO on, pointed by mistake at a folder with data."""
        folder = Path(tempfile.mkdtemp())
        (folder / "conti.db").write_bytes(b"real data")
        with socket.socket() as k:
            k.bind(("127.0.0.1", 0))
            port = k.getsockname()[1]
        p = subprocess.Popen([sys.executable, str(APP / "server.py")], env={**os.environ, "DATA_DIR": str(folder), "DEMO": "it", "PORT": str(port)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def ask(method, path, body=None, cookie=""):
            r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", json.dumps(body).encode() if body is not None else None, {"Cookie": cookie}, method=method)
            try:
                with urllib.request.urlopen(r) as a:
                    return a.status, json.loads(a.read()), (a.headers["Set-Cookie"] or "").split(";")[0]
            except urllib.error.HTTPError as e:
                with e:
                    return e.code, json.loads(e.read()), ""
        try:
            for _ in range(100):
                try:
                    ask("GET", "/healthz")
                    break
                except OSError:
                    threading.Event().wait(.1)
            code, a, _ = ask("GET", "/api/state")
            self.assertEqual((code, a["demo"]), (401, ["Anna", "Marco"]))
            _, _, cookie = ask("POST", "/api/demo", {"who": 0})
            self.assertTrue(cookie.startswith("conti-demo="))                      # not the cookie of the real app
            self.assertTrue(ask("GET", "/api/state", cookie=cookie)[1]["demo"])
            for method, path in (("PUT", "/api/me"), ("POST", "/api/restore"), ("PUT", "/api/admin/mail"), ("POST", "/api/admin/ticket"), ("POST", "/api/admin/drive/start"), ("GET", "/api/admin/full-copy")):
                self.assertEqual(ask(method, path, {} if method != "GET" else None, cookie)[1]["error"], "Not available in the demo", path)
            self.assertEqual(ask("POST", "/api/login", {"who": "Anna", "password": "x"})[0], 401)
            self.assertTrue(ask("GET", "/api/securities?q=oro", cookie=cookie)[1]["found"][0]["symbol"] == "ORO")
        finally:
            p.terminate()
            p.wait()
        self.assertEqual((folder / "conti.db").read_bytes(), b"real data")
        self.assertEqual(self.call("/api/demo", "POST", {"who": 0}, Cookie="x=1")[0], 401)      # on a normal server it does not exist


class Translations(unittest.TestCase):
    def test_every_text_is_translated(self):
        js = (APP / "static" / "i18n.js").read_text()
        known = {json.loads(k) for k in re.findall(r'^("(?:[^"\\]|\\.)*"):', js, re.M)}
        used = set()
        for f in ("app.js", "setup.js", "login.js", "wealth.js", "personal.js"):
            s = (APP / "static" / f).read_text()
            used |= {m.replace("\\'", "'") for m in re.findall(r"(?<![\w$.])t\('((?:[^'\\]|\\.)*)'", s)}
        py = (APP / "server.py").read_text() + (APP / "users.py").read_text() + "".join((APP / f).read_text() for f in ("wealth.py", "drive.py", "portfolio.py", "market.py", "phone.py", "exchange.py", "personal.py"))
        used |= set(re.findall(r'(?:UserError|Unavailable|Refused|Newer|self\.fail)\((?:\d+, )?"([^"]+)"', py)) | set(re.findall(r'(?:v_int|v_cents|v_text|v_real)\([^\n]*?, "([A-Z][^"]+)"', py))
        self.assertEqual(sorted(used - known), [])


if __name__ == "__main__":
    unittest.main()
