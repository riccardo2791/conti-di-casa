"""Legge il foglio "SALDO COMUNE" esportato da Google Fogli in .xlsx.

Le posizioni sono cercate tramite le etichette, quindi righe o categorie aggiunte non danno problemi.
"""
from xlsx import read

MESI = ["GENNAIO", "FEBBRAIO", "MARZO", "APRILE", "MAGGIO", "GIUGNO", "LUGLIO",
        "AGOSTO", "SETTEMBRE", "OTTOBRE", "NOVEMBRE", "DICEMBRE"]


def cents(v):
    return int(round(float(v) * 100)) if isinstance(v, (int, float)) else 0


def txt(v):
    return str(v).strip() if v is not None else ""


def find(cells, label, col=None, after=0):
    for (r, c) in sorted(cells):
        if r > after and (col is None or c == col) and txt(cells[(r, c)]).upper() == label.upper():
            return r, c
    raise ValueError(f"non trovo «{label}» nel foglio: la struttura è diversa da quella prevista")


def parse(data):
    book = read(data)
    try:
        B, R, S = book["Budget"], book["Residuo&Liquidità"], book["Spese&Entrate"]
    except KeyError as e:
        raise ValueError(f"manca il foglio {e}: serve il file SALDO COMUNE")
    year = int(R[(find(R, "ANNO CORRENTE")[0], 4)])
    start = f"{year}-01"
    out = {"start": start, "categories": [], "fixed": [], "people": [], "accounts": [],
           "tx": [], "deposits": [], "extras": []}

    head = find(B, "GENNAIO", 3)[0]
    row = find(B, "BUDGET MENSILE", 2)[0] + 1
    while row < head and txt(B.get((row, 2))):
        out["categories"].append({"name": txt(B[(row, 2)]), "budget": cents(B.get((row, 3))), "opening": 0})
        row += 1
    names = [c["name"].upper() for c in out["categories"]]

    row = head + 1
    while txt(B.get((row, 2))) and txt(B[(row, 2)]).upper() != "COSTI FISSI":
        name = txt(B[(row, 2)])
        out["fixed"].append({"name": name, "day": int(B.get((row, 15), 1)), "invest": name.upper() == "PAC",
                             "amounts": [cents(B.get((row, 3 + i))) for i in range(12)]})
        row += 1

    prow = find(B, "STIPENDI")[0]
    for r in range(prow + 1, prow + 5):
        name = txt(B.get((r, 7)))
        if not name or name.upper() == "TOTALE":
            continue
        n = int(B.get((r, 9), 12))
        quota, adj = float(B.get((r, 12), 0)), float(B.get((r, 13), 0))
        step = 50 if abs(int(quota / 50 + .5) * 50 - adj) < .01 else 100
        out["people"].append({"name": name, "salary": cents(B.get((r, 8))), "months": n,
                              "share": round(float(B.get((r, 10), 1)) * 100, 2), "vouchers": cents(B.get((r, 11))),
                              "step": step * 100, "doubles": "6,12" if n >= 14 else "12" if n == 13 else ""})
    out["bonus"] = cents(B.get((find(B, "BONUS NIDO")[0], 12)))

    top = find(R, "SALDO", 2)[0]
    for r in (top + 1, top + 2):
        for lc, vc, kind in ((2, 3, "conto"), (4, 6, "conto"), (7, 9, "conto"), (10, 11, None)):
            name = txt(R.get((r, lc)))
            if name:
                k = kind or ("debito" if name.upper().startswith("DEBIT") else "credito")
                out["accounts"].append({"name": name, "kind": k, "balance": cents(R.get((r, vc)))})
    out["savings"] = cents(R.get((find(R, "RISPARMIO", 6)[0], 8)))
    row = find(R, "RESIDUI ANNO PRECEDENTE", 2)[0] + 1
    while txt(R.get((row, 2))):
        name = txt(R[(row, 2)]).upper()
        if name in names:
            out["categories"][names.index(name)]["opening"] = cents(R.get((row, 4)))
        row += 1

    after, blocks = 0, []
    while len(blocks) < 12:
        r, _ = find(S, "DESCRIZIONE", 3, after)
        blocks.append(r)
        after = r
    for mi, r0 in enumerate(blocks):
        end = find(S, "TOTALE", 3, r0)[0]
        for i in range(len(names)):
            for r in range(r0 + 1, end):
                a = cents(S.get((r, 4 + 3 * i)))
                if a:
                    out["tx"].append({"month": f"{year}-{mi + 1:02d}", "cat": i, "amount": a,
                                      "note": txt(S.get((r, 3 + 3 * i)))})
    mc = find(S, "GENNAIO", None, 1)[1]
    after = 0
    for p in out["people"]:
        r = find(S, "VERSAMENTI", mc, after)[0] + 2
        while not txt(S.get((r, mc - 1))).upper().startswith("TOTALE") and r < after + 200:
            for i in range(12):
                a = cents(S.get((r, mc + i)))
                if a:
                    out["deposits"].append({"month": f"{year}-{i + 1:02d}", "person": p["name"], "amount": a,
                                            "note": txt(S.get((r, mc - 1))) or "Altro"})
            r += 1
        after = r
    r = find(S, "SPESE CASA NUOVA", mc - 1)[0] + 3
    while txt(S.get((r, mc - 1))).upper() != "TOTALE" and r < 200:
        a = cents(S.get((r, mc)))
        if a:
            out["extras"].append({"month": start, "amount": a, "note": txt(S.get((r, mc - 1))) or "Spese casa nuova"})
        r += 1
    return out
