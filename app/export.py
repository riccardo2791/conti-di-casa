"""Excel export of one year. Sheet names and headers follow the language of the interface."""
import xlsx

WORDS = {"it": {
    "Summary": "Riepilogo", "Item": "Voce", "Amount": "Importo", "Total in accounts": "Totale conti", "Savings": "Risparmio",
    "Total balance": "Saldo totale", "Balance after fixed costs": "Saldo senza ricorrenti", "Balance as of today": "Saldo ad oggi",
    "To reconcile": "Da quadrare", "Expenses": "Spese", "Date": "Data", "Category": "Categoria", "Note": "Descrizione",
    "Added by": "Inserita da", "Spent by month": "Spese per mese", "Budget by month": "Budget per mese",
    "Left at month end": "Residuo a fine mese", "Total": "Totale", "Deposits": "Versamenti", "Who": "Chi",
    "One-offs": "Extra", "Account": "Conto", "Between accounts": "Tra conti", "Transfers": "Spostamenti", "From": "Da", "To": "A"}}


def export_xlsx(s, lang=None):
    words = WORDS.get(lang, {})
    t = lambda k: words.get(k, k)
    name = {c["id"]: c["name"] for c in s["cats"]}
    who = {p["id"]: p["name"] for p in s["people"]}
    box = {a["id"]: a["name"] for a in s["accounts"]}
    e = lambda x: round(x / 100, 2)
    months = [f"{s['year']}-{m:02d}" for m in range(1, 13)]
    head = [t("Category")] + months + [t("Total")]
    line = lambda n, v: [n] + [e(x) for x in v] + [e(sum(v))]
    b = s["balance"]
    return xlsx.write([
        (t("Summary"), [[t("Item"), t("Amount")], [t("Total in accounts"), e(b["money"])], [t("Savings"), e(b["savings"])],
                        [t("Total balance"), e(b["total"])], [t("Balance after fixed costs"), e(b["after_fixed"])],
                        [t("Balance as of today"), e(b["today"])], [t("To reconcile"), e(b["check"])]]
         + [[a["name"], e(-a["balance"] if a["kind"] == "debt" else a["balance"])] for a in s["accounts"]]),
        (t("Expenses"), [[t("Date"), t("Category"), t("Amount"), t("Note"), t("Added by"), t("Account")]]
         + [[x["date"], name[x["cat"]], e(x["amount"]), x["note"], x["by_user"], box.get(x["account"], "")] for x in s["tx"]]),
        (t("Spent by month"), [head] + [line(c["name"], c["year"]["spent"]) for c in s["cats"]]
         + [line(f["name"], f["year"]["paid"]) for f in s["fixed"]]),
        (t("Budget by month"), [head] + [line(c["name"], c["year"]["budget"]) for c in s["cats"]]
         + [line(f["name"], f["year"]["plan"]) for f in s["fixed"]]),
        (t("Left at month end"), [head[:-1]] + [[c["name"]] + [e(x) for x in c["year"]["left"]] for c in s["cats"]]),
        (t("Deposits"), [[t("Date"), t("Who"), t("Amount"), t("Note"), t("Account")]] + [[x["date"], who[x["person"]], e(x["amount"]), x["note"], box.get(x["account"], "")] for x in s["deposits"]]),
        (t("One-offs"), [[t("Date"), t("Amount"), t("Note"), t("Account")]] + [[x["date"], e(x["amount"]), x["note"], box.get(x["account"], "")] for x in s["extras"]]),
        (t("Transfers"), [[t("Date"), t("From"), t("To"), t("Amount"), t("Note")]]
         + [[x["date"], name[x["src"]], name[x["dst"]], e(x["amount"]), x["note"]] for x in s["transfers"]]),
        (t("Between accounts"), [[t("Date"), t("From"), t("To"), t("Amount"), t("Note")]]
         + [[x["date"], box.get(x["src"], ""), box.get(x["dst"], ""), e(x["amount"]), x["note"]] for x in s["moves"]]),
    ])
