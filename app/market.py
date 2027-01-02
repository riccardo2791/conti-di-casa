"""Prices of securities from the internet: the only connections the app opens by itself, besides emails.

Yahoo Finance has no official service: the addresses used here are those of its website, for personal use, and may change
or stop answering. Everything works without them too, with prices written by hand. Only the code of a security or of a currency is sent,
never how much of it there is or who owns it.
"""
import datetime as dt
import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import quote, urlencode

from users import UserError

BASE = os.environ.get("MARKET_URL", "https://query1.finance.yahoo.com").rstrip("/")
AGENT = "Mozilla/5.0 (compatible; conti-di-casa; +https://github.com/riccardo2791/conti-di-casa)"
SYMBOL = re.compile(r"[A-Z0-9.^=\-]{1,24}", re.ASCII)
GATE = threading.Semaphore(2)
TYPES = {"ETF": "stocks", "EQUITY": "stocks", "MUTUALFUND": "stocks", "BOND": "bonds"}


class Unavailable(UserError):
    pass


def ask(path, **q):
    try:
        with GATE, urllib.request.urlopen(urllib.request.Request(f"{BASE}{path}?{urlencode(q)}", headers={"User-Agent": AGENT}), timeout=12) as r:
            data = json.loads(r.read(3_000_000))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {}
        raise Unavailable("The price service is not answering: write the price by hand or try later")
    except (OSError, ValueError):
        raise Unavailable("The price service is not answering: write the price by hand or try later")
    return data if isinstance(data, dict) else {}


def chart(symbol, **q):
    """(description, [(time, price at the start, price at the end)])"""
    if not SYMBOL.fullmatch(symbol or ""):
        return {}, []
    try:
        r = (ask(f"/v8/finance/chart/{quote(symbol, safe='')}", includePrePost="false", **q).get("chart") or {}).get("result") or [{}]
        meta, times = r[0].get("meta") or {}, r[0].get("timestamp") or []
        lines = ((r[0].get("indicators") or {}).get("quote") or [{}])[0]
        opens, closes = lines.get("open") or [], lines.get("close") or []
        return meta, [(t, o if good(o) else c, c) for t, o, c in zip(times, opens, closes) if good(c)]
    except (TypeError, AttributeError, IndexError):
        raise Unavailable("The price service is not answering: write the price by hand or try later")


def good(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and 0 < x < 1e9


def unit(meta):
    """(currency, how many of these make one): London quotes in pence, Johannesburg and Tel Aviv in cents too."""
    c = str(meta.get("currency") or "")[:5]
    return {"GBp": ("GBP", 100), "GBX": ("GBP", 100), "ZAc": ("ZAR", 100), "ILA": ("ILS", 100)}.get(c, (c, 1))


def latest(symbol, currency):
    """(date, price) of the last exchange, or None."""
    meta, _ = chart(symbol, range="1d", interval="1d")
    p, t = meta.get("regularMarketPrice"), meta.get("regularMarketTime")
    c, n = unit(meta)
    if c != currency or not good(p) or not isinstance(t, int):
        return None
    return dt.date.fromtimestamp(t), round(p / n, 6)


def price_at(symbol, when, currency):
    """(date, price) of the first exchange from a moment on, or None if there has not been one yet."""
    start, now = int(when.timestamp()), int(time.time())
    recent = now - start < 50 * 86400            # exact times are kept for about two months, then only the price of the day
    day = int(dt.datetime.combine(when.date(), dt.time()).timestamp())
    meta, points = chart(symbol, period1=start - 900 if recent else day, period2=min(now, start + 7 * 86400) + 60, interval="15m" if recent else "1d")
    c, n = unit(meta)
    if meta and c != currency:
        return None
    for t, first, last in points:
        if recent and t >= start:
            return dt.date.fromtimestamp(t), round(first / n, 6)
        if not recent and t >= day:
            return dt.date.fromtimestamp(t), round(last / n, 6)
    return None


def history(currency, base, since):
    """[(date, rate)] day by day: how much one unit of a currency was worth in another."""
    start = int(dt.datetime.combine(since - dt.timedelta(days=6), dt.time()).timestamp())
    for pair, to, back in ((currency + base, base, False), (base + currency, currency, True)):
        meta, points = chart(pair + "=X", period1=start, period2=int(time.time()) + 60, interval="1d")
        if meta.get("currency") == to and points:
            return [(dt.date.fromtimestamp(t), round(1 / last if back else last, 8)) for t, _, last in points]
    return []


def search(text, currency):
    """Securities by ISIN, name or symbol, those in the currency of the account first."""
    found = {}
    isin = text.upper() if re.fullmatch(r"[A-Za-z]{2}[A-Za-z0-9]{9}[0-9]", text) else ""

    def look(q):
        for r in ask("/v1/finance/search", q=q, quotesCount=8, newsCount=0).get("quotes") or []:
            s = r.get("symbol") if isinstance(r, dict) else None
            if isinstance(s, str) and SYMBOL.fullmatch(s) and r.get("quoteType") in TYPES and len(found) < 12:
                found.setdefault(s, {"symbol": s, "name": str(r.get("longname") or r.get("shortname") or s)[:80], "market": str(r.get("exchDisp") or r.get("exchange") or "")[:40],
                                     "class": TYPES[r["quoteType"]], "isin": isin})

    def prices():
        for r in found.values():
            if "currency" not in r:
                meta, _ = chart(r["symbol"], range="1d", interval="1d")
                r["currency"], n = unit(meta)
                r["price"] = round(meta["regularMarketPrice"] / n, 6) if good(meta.get("regularMarketPrice")) else None

    look(text)
    prices()
    if isin and found and not any(r["currency"] == currency for r in found.values()):
        look(next(iter(found.values()))["name"])        # the code leads to one exchange only: the name also finds the others
        prices()
    for r in found.values():
        if re.search(r"bond|treasur|gov|aggregate|obblig|btp", r["name"], re.I):
            r["class"] = "bonds"
        elif re.search(r"\bgold|commodit|silver|\boro\b", r["name"], re.I):
            r["class"] = "commodities"
        elif re.search(r"money market|overnight|monetar", r["name"], re.I):
            r["class"] = "money"
        r["usable"] = bool(re.fullmatch(r"[A-Z]{3}", r["currency"]))
    return sorted((r for r in found.values() if r["price"]), key=lambda r: (not r["usable"], r["currency"] != currency))
