"""Full copies on Google Drive, once a day.

The sign-in is the one Google offers to devices without a browser: the app shows a code, which is typed on google.com from
any phone. Nothing has to reach this server from outside, so neither HTTPS nor a public address is needed.
The permission asked for (drive.file) only covers the files made by this app: it cannot see the rest of the Drive.
"""
import datetime as dt
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import quote, urlencode, urlsplit

from users import UserError

AUTH = os.environ.get("GOOGLE_AUTH_URL", "https://oauth2.googleapis.com").rstrip("/")
API = os.environ.get("GOOGLE_API_URL", "https://www.googleapis.com").rstrip("/")
SCOPE = "https://www.googleapis.com/auth/drive.file"
FOLDER, KEEP = "Conti di casa", 30
NAME = re.compile(r"conti-completo-[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]{4}\.db")
WAITING = {}                # the sign-in being completed
ONE = threading.Lock()      # one upload at a time


class Refused(UserError):
    """Google does not accept the saved sign-in any more: only connecting again helps."""


def call(method, url, data=None, token=None, kind="application/json", timeout=30, raw=False):
    """(status, answer, headers). Errors of Google are returned, those of the network raised."""
    h = {"Content-Type": kind} if data is not None else {}
    if token:
        h["Authorization"] = "Bearer " + token
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, h, method=method), timeout=timeout) as r:
            status, body, headers = r.status, r.read(1_000_000), r.headers
    except urllib.error.HTTPError as e:
        status, body, headers = e.code, e.read(100_000), e.headers
    except OSError:
        raise UserError("Google cannot be reached: check the internet connection of the server")
    try:
        answer = json.loads(body or b"{}")
    except ValueError:
        answer = {}
    return status, answer if isinstance(answer, dict) else {}, headers


def form(path, **fields):
    return call("POST", AUTH + path, urlencode(fields).encode(), kind="application/x-www-form-urlencoded")


# ---------------------------------------------------------------- settings
def load(con):
    return {r["key"][6:]: r["value"] for r in con.execute("SELECT * FROM server WHERE key LIKE 'drive\\_%' ESCAPE '\\'")}


def put(con, **values):
    for k, v in values.items():
        if v is None:
            con.execute("DELETE FROM server WHERE key=?", ("drive_" + k,))
        else:
            con.execute("INSERT OR REPLACE INTO server(key,value) VALUES(?,?)", ("drive_" + k, str(v)))


def show(con):
    """For the administration page: the secrets never leave the server."""
    s = load(con)
    return {"on": bool(s.get("refresh")), "client": s.get("client", ""), "time": s.get("time", "23:00"), "keep": KEEP, "folder": FOLDER,
            "last": float(s["last"]) if s.get("last") else None, "error": s.get("error"), "since": float(s["since"]) if s.get("since") else None}


def problem(con):
    """Something the administrator should know: no copy has succeeded for more than a day and a half."""
    s = load(con)
    return bool(s.get("refresh") and s.get("error") and (s["error"] == "refused" or time.time() - float(s.get("last") or s.get("since") or 0) > 36 * 3600))


def save_time(con, v):
    if not isinstance(v, str) or not re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", v):
        raise UserError("Invalid time")
    put(con, time=v)


# ---------------------------------------------------------------- sign-in
def start(client, secret):
    client, secret = str(client or "").strip(), str(secret or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{10,200}\.apps\.googleusercontent\.com", client):
        raise UserError("The client ID ends with .apps.googleusercontent.com: copy it from Google Cloud")
    if not re.fullmatch(r"[\x21-\x7e]{6,200}", secret):
        raise UserError("Write the client secret too")
    status, a, _ = form("/device/code", client_id=client, scope=SCOPE)
    if status != 200 or not a.get("device_code") or not a.get("user_code"):
        raise UserError("Google did not accept the client: check the ID and that its type, TVs and limited input devices")
    url = str(a.get("verification_url") or a.get("verification_uri") or "")
    WAITING.clear()
    WAITING.update(client=client, secret=secret, device=str(a["device_code"]), every=max(5, int(a.get("interval") or 5)), next=0, end=time.time() + int(a.get("expires_in") or 1800))
    return {"code": str(a["user_code"])[:40], "url": url if urlsplit(url).scheme == "https" and (urlsplit(url).hostname or "").endswith("google.com") else "https://www.google.com/device",
            "every": WAITING["every"]}


def check():
    """Has the code been typed? Returns the secrets to save, or None while waiting."""
    w = dict(WAITING)
    if not w or w["end"] < time.time():
        WAITING.clear()
        raise UserError("The code has expired: start again")
    if time.time() < w["next"]:
        return None
    WAITING["next"] = time.time() + w["every"] - 1
    status, a, _ = form("/token", client_id=w["client"], client_secret=w["secret"], device_code=w["device"], grant_type="urn:ietf:params:oauth:grant-type:device_code")
    if status == 200 and a.get("refresh_token"):
        WAITING.clear()
        if SCOPE not in str(a.get("scope") or SCOPE).split():
            raise UserError("The permission for Google Drive was not given: start again and accept it")
        return {"client": w["client"], "secret": w["secret"], "refresh": a["refresh_token"]}
    if a.get("error") == "authorization_pending":
        return None
    if a.get("error") == "slow_down":
        WAITING.update(every=w["every"] + 5, next=time.time() + w["every"] + 5)
        return None
    WAITING.clear()
    if a.get("error") == "access_denied":
        raise UserError("The permission for Google Drive was not given: start again and accept it")
    raise UserError("Google did not accept the client: check the ID and the secret")


def revoke(refresh):
    try:
        form("/revoke", token=refresh)
    except UserError:
        pass


# ---------------------------------------------------------------- copies
def token(s):
    status, a, _ = form("/token", client_id=s["client"], client_secret=s["secret"], refresh_token=s["refresh"], grant_type="refresh_token")
    if status == 200 and a.get("access_token"):
        return a["access_token"]
    if a.get("error") in ("invalid_grant", "invalid_client", "unauthorized_client", "deleted_client"):
        raise Refused("Google access has expired or was removed: connect the account again")
    raise UserError("Google refused the copy: {why}", why=str(a.get("error") or status)[:100])


def expect(r):
    status, a, headers = r
    if status not in (200, 201):
        e = a.get("error") if isinstance(a.get("error"), dict) else {}
        reason = next((x.get("reason") for x in e.get("errors") or [] if isinstance(x, dict)), "")
        if reason == "storageQuotaExceeded":
            raise UserError("There is no space left on Google Drive")
        if reason == "accessNotConfigured":
            raise UserError("Google Drive API is not enabled in your Google Cloud project")
        raise UserError("Google refused the copy: {why}", why=str(e.get("message") or status)[:200])
    return a, headers


def files(tok, q):
    a, _ = expect(call("GET", f"{API}/drive/v3/files?{urlencode({'q': q, 'orderBy': 'name desc', 'pageSize': 200, 'fields': 'files(id,name,size)'})}", token=tok))
    return [f for f in a.get("files") or [] if isinstance(f, dict) and re.fullmatch(r"[\w-]{5,200}", str(f.get("id")))]


def folder(tok, known):
    found = files(tok, f"mimeType='application/vnd.google-apps.folder' and trashed=false and name='{FOLDER}'")
    if any(f["id"] == known for f in found):
        return known
    if found:
        return found[0]["id"]
    a, _ = expect(call("POST", f"{API}/drive/v3/files?fields=id", json.dumps({"name": FOLDER, "mimeType": "application/vnd.google-apps.folder"}).encode(), tok))
    return a["id"]


def upload(s, data, name):
    """Sends a copy and puts the ones beyond the last thirty in the bin of the Drive. Returns the folder."""
    with ONE:
        tok = token(s)
        where = folder(tok, s.get("folder"))
        _, headers = expect(call("POST", f"{API}/upload/drive/v3/files?uploadType=resumable&fields=id,size", json.dumps({"name": name, "parents": [where], "mimeType": "application/octet-stream"}).encode(), tok))
        to = headers.get("Location") or ""
        if urlsplit(to).netloc != urlsplit(API).netloc:
            raise UserError("Google refused the copy: {why}", why="Location")
        a, _ = expect(call("PUT", to, data, tok, "application/octet-stream", 240))
        if str(a.get("size")) != str(len(data)):
            raise UserError("Google refused the copy: {why}", why="size")
        for f in [f for f in files(tok, f"'{where}' in parents and trashed=false") if NAME.fullmatch(str(f.get("name")))][KEEP:]:
            call("PATCH", f"{API}/drive/v3/files/{quote(f['id'])}", b'{"trashed":true}', tok)
        return where


def due(s, clock):
    """True if the last evening that has gone by has no copy yet. After a failure it waits half an hour."""
    if not s.get("refresh") or float(s.get("retry") or 0) > clock.timestamp():
        return False
    at = dt.datetime.combine(clock.date(), dt.time.fromisoformat(s.get("time", "23:00")))
    if at > clock:
        at -= dt.timedelta(days=1)
    return float(s.get("last") or 0) < at.timestamp()
