"""Prove con dati inventati: python -m unittest discover -s tests"""
import base64
import datetime as dt
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

os.environ.update(DATA_DIR=tempfile.mkdtemp(), USERS="anna:pw")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
import server as S  # noqa: E402
import xlsx  # noqa: E402

BASE = {
    "start": "2030-01", "savings": 100000, "bonus": 0,
    "categories": [{"name": "Alimentari", "budget": 31000, "opening": 5000}, {"name": "Vacanze", "budget": 10000, "opening": 0}],
    "fixed": [{"name": "Affitto", "day": 31, "invest": False, "amounts": [50000] * 12},
              {"name": "PAC", "day": 5, "invest": True, "amounts": [10000] * 12}],
    "people": [{"name": "Anna", "salary": 200000, "months": 13, "share": 60, "vouchers": 2500, "step": 5000, "doubles": "12"}],
    "accounts": [{"name": "BANCA", "kind": "conto", "balance": 105000}], "tx": [], "deposits": [], "extras": [],
}


class Calcoli(unittest.TestCase):
    day = dt.date(2030, 1, 10)

    @classmethod
    def setUpClass(cls):
        S.today = lambda: cls.day
        S.init_db()
        cls.srv = S.ThreadingHTTPServer(("127.0.0.1", 0), S.H)
        S.H.log_message = lambda *a: None
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        type(self).day = dt.date(2030, 1, 10)
        with S.DB() as c:
            S.load(c, BASE)

    def call(self, path, method="GET", body=None, auth="anna:pw", **headers):
        if auth:
            headers["Authorization"] = "Basic " + base64.b64encode(auth.encode()).decode()
        r = urllib.request.Request(f"http://127.0.0.1:{self.srv.server_port}{path}", method=method, headers=headers,
                                   data=json.dumps(body).encode() if body is not None else None)
        try:
            with urllib.request.urlopen(r) as x:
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

    def test_residuo_e_quadratura(self):
        (food, _), s = self.ids()
        self.assertEqual(s["cats"][0]["today"], 5000 + 10000)          # 10 giorni su 31
        self.assertEqual(s["annual"]["common"], 120000 * 13)           # 2000 x 60% - 25 = 1175, arrotondato a 1200
        # soldi previsti: risparmio 1000 + residuo 50 - PAC già addebitato 100 = 950
        self.assertEqual(s["balance"]["check"], 10000)
        self.ok("/api/accounts/%d" % s["accounts"][0]["id"], "PUT", {"name": "Banca", "kind": "conto", "balance": 95000})
        self.assertEqual(self.state()["balance"]["check"], 0)
        self.ok("/api/tx", "POST", {"date": "2030-01-09", "cat": food, "amount": 1234})
        self.assertEqual(self.state()["balance"]["check"], 1234)       # spesa registrata, saldo non ancora aggiornato

    def test_cambio_budget_non_tocca_il_passato(self):
        type(self).day = dt.date(2030, 4, 30)
        (food, _), _ = self.ids()
        self.ok(f"/api/categories/{food}", "PUT", {"name": "Alimentari", "budget": 40000, "from": "2030-03"})
        b = self.state()["cats"][0]["year"]["budget"]
        self.assertEqual(b, [31000] * 2 + [40000] * 10)

    def test_importo_di_un_solo_mese(self):
        f = self.state()["fixed"][0]["id"]
        self.ok(f"/api/fixed/{f}", "PUT", {"name": "Affitto", "day": 31, "amount": 70000, "from": "2030-07", "only": True})
        self.assertEqual(self.state()["fixed"][0]["year"]["plan"], [50000] * 6 + [70000] + [50000] * 5)

    def test_addebito_il_31_nei_mesi_corti(self):
        type(self).day = dt.date(2030, 2, 28)
        self.assertTrue(self.state()["fixed"][0]["paid"])

    def test_anno_nuovo(self):
        (food, trip), _ = self.ids()
        self.ok("/api/tx", "POST", {"date": "2030-01-05", "cat": food, "amount": 20000})
        dec = self.state(2030)["cats"][0]["year"]["left"][11]
        type(self).day = dt.date(2031, 1, 31)
        s = self.state()
        self.assertEqual(s["year"], 2031)
        self.assertEqual(s["cats"][0]["year"]["opening"], dec)
        self.assertEqual(s["cats"][0]["today"], dec + 31000)
        self.assertEqual(s["fixed"][0]["year"]["plan"], [50000] * 12)

    def test_spostamento_e_rimborso(self):
        (food, trip), s = self.ids()
        self.ok("/api/transfers", "POST", {"date": "2030-01-10", "src": food, "dst": trip, "amount": 3000})
        self.ok("/api/tx", "POST", {"date": "2030-01-10", "cat": food, "amount": -500})
        n = self.state()
        self.assertEqual(n["cats"][0]["today"], s["cats"][0]["today"] - 3000 + 500)
        self.assertEqual(n["cats"][1]["today"], s["cats"][1]["today"] + 3000)

    def test_archivia_o_elimina(self):
        (food, trip), _ = self.ids()
        self.ok("/api/tx", "POST", {"date": "2030-01-10", "cat": food, "amount": 500})
        self.assertEqual(self.ok(f"/api/categories/{food}", "DELETE")["result"], "archiviata")
        self.assertEqual(self.ok(f"/api/categories/{trip}", "DELETE")["result"], "eliminata")
        s = self.state()
        self.assertEqual([c["archived"] for c in s["cats"]], [1])
        self.assertEqual(len(s["tx"]), 1)

    def test_input_non_validi(self):
        (food, _), _ = self.ids()
        good = {"date": "2030-01-10", "cat": food, "amount": 100}
        for bad in ({"amount": 0}, {"amount": 1.5}, {"amount": "10"}, {"cat": 999}, {"date": "2030-01-11"}, {"date": "2029-12-31"}, {"date": "x"}):
            self.assertEqual(self.call("/api/tx", "POST", {**good, **bad})[0], 400, bad)
        self.assertEqual(self.state()["tx"], [])

    def test_accesso(self):
        self.assertEqual(self.call("/api/state", auth=None)[0], 401)
        self.assertEqual(self.call("/api/state", auth="anna:no")[0], 401)
        self.assertEqual(self.call("/healthz", auth=None)[0], 200)
        self.assertEqual(self.call("/api/settings", "PUT", {"goal": 1}, **{"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(self.call("/../server.py")[0], 404)

    def test_origine_diversa(self):
        self.assertEqual(self.call("/api/settings", "PUT", {"goal": 1}, Origin="http://altro.example")[0], 403)
        self.ok("/api/settings", "PUT", {"goal": 20}, Origin=f"http://127.0.0.1:{self.srv.server_port}")

    def test_senza_password(self):
        old = S.USERS, S.OPEN
        S.USERS, S.OPEN = {"anna": None}, True
        try:
            self.assertEqual(self.ok("/api/state", auth=None)["me"], "")
            self.assertEqual(self.ok("/api/state", auth=None, **{"X-Utente": "anna"})["me"], "anna")
            self.assertEqual(self.ok("/api/state", auth=None, **{"X-Utente": "altro"})["me"], "")
            self.assertEqual(self.call("/api/state", auth=None, Host="sito.example")[0], 403)
            for h in ("192.168.1.5:8087", "server:8087", "server.casa.ts.net:8444", "[::1]:80"):
                self.assertTrue(S.local_host(h), h)
        finally:
            S.USERS, S.OPEN = old

    def test_file(self):
        (food, _), _ = self.ids()
        self.ok("/api/tx", "POST", {"date": "2030-01-10", "cat": food, "amount": 1250, "note": "Pane & <latte>"})
        book = xlsx.read(self.call("/api/export.xlsx?year=2030")[1])
        self.assertEqual(book["Spese"][(2, 3)], 12.5)
        self.assertEqual(book["Spese"][(2, 4)], "Pane & <latte>")
        self.assertTrue(self.call("/api/backup")[1].startswith(b"SQLite format 3"))
        self.assertEqual(self.call("/api/import?replace=1", "POST", {"a": 1})[0], 400)
        self.assertEqual(len(self.state()["tx"]), 1)                   # un file sbagliato non cancella nulla


if __name__ == "__main__":
    unittest.main()
