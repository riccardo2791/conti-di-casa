"""The Android app handed out by the server: an administrator loads the file, the phones find it and ask to update.

The file is read here to refuse what is not this app, or is older, or is signed with another key. What really protects the
phones is Android itself, which only replaces an app with one signed with the same key.
"""
import hashlib
import io
import re
import struct
import time
import zipfile
import zlib

from users import UserError

PACKAGE = "io.github.riccardo2791.conti"
NAME = "app.apk"
SCHEMA = """
CREATE TABLE IF NOT EXISTS phones(
  id TEXT PRIMARY KEY, user INTEGER NOT NULL REFERENCES users ON DELETE CASCADE, model TEXT NOT NULL, code INTEGER NOT NULL, version TEXT NOT NULL, seen REAL NOT NULL);
"""


def strings(b, at):
    """The table of texts of a binary manifest."""
    _, head, _, n, _, flags, start, _ = struct.unpack_from("<HHIIIIII", b, at)
    out = []
    for i in range(min(n, 5000)):
        p = at + start + struct.unpack_from("<I", b, at + head + 4 * i)[0]
        if flags & 256:
            for _ in range(2):                         # length in characters, then in bytes
                size = b[p]
                p += 1
                if size & 128:
                    size = (size & 127) << 8 | b[p]
                    p += 1
            out.append(b[p:p + size].decode("utf-8", "replace"))
        else:
            size = struct.unpack_from("<H", b, p)[0]
            out.append(b[p + 2:p + 2 + 2 * size].decode("utf-16-le", "replace"))
    return out


def manifest(b):
    """(package, number, version) from the binary AndroidManifest.xml."""
    texts, ids, at = [], (), 8
    while at + 8 <= len(b):
        kind, head, size = struct.unpack_from("<HHI", b, at)
        if size < 8:
            break
        if kind == 0x0001:
            texts = strings(b, at)
        elif kind == 0x0180:
            ids = struct.unpack_from(f"<{(size - head) // 4}I", b, at + head)
        elif kind == 0x0102:                           # the first element is <manifest>
            first, width, n = struct.unpack_from("<HHH", b, at + head + 8)
            found = {}
            for i in range(n):
                _, name, raw, _, _, _, data = struct.unpack_from("<iiiHBBi", b, at + head + first + width * i)
                key = ids[name] if name < len(ids) else texts[name]
                found[key] = data if key == 0x0101021B else texts[raw] if raw >= 0 else None
            return found.get("package"), found.get(0x0101021B), found.get(0x0101021C)
        at += size
    raise ValueError("no manifest")


def certificate(b):
    """SHA-256 of the certificate in the signing block (scheme v3 or v2), which sits right before the list of the zip."""
    end = b.rindex(b"PK\x05\x06")
    at = struct.unpack_from("<I", b, end + 16)[0]
    if b[at - 16:at] != b"APK Sig Block 42":
        return None
    size = struct.unpack_from("<Q", b, at - 24)[0]
    p, blocks = at - size, {}
    while p < at - 24:
        n, kind = struct.unpack_from("<QI", b, p)
        blocks[kind] = b[p + 12:p + 8 + n]
        p += 8 + n
    block = blocks.get(0xF05368C0) or blocks.get(0x7109871A)
    if not block:
        return None

    def part(x, i=0):                                  # the i-th piece of a list of pieces preceded by their length
        for _ in range(i):
            x = x[4 + struct.unpack_from("<I", x)[0]:]
        return x[4:4 + struct.unpack_from("<I", x)[0]]
    signed = part(part(part(block)))                   # signers > first signer > signed data
    return hashlib.sha256(part(part(signed, 1))).hexdigest()


def read(data):
    """{version, code, cert, sha, size} of a file, or an error that says what is wrong."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            info = z.getinfo("AndroidManifest.xml")
            if info.file_size > 1_000_000:
                raise ValueError("size")
            package, code, version = manifest(z.read(info))
            z.getinfo("classes.dex")
        cert = certificate(data)
    except (zipfile.BadZipFile, zlib.error, KeyError, ValueError, IndexError, struct.error, OverflowError, NotImplementedError, RuntimeError, EOFError):
        raise UserError("This file is not an Android app")
    if package != PACKAGE or not isinstance(code, int) or not re.fullmatch(r"[0-9]+(\.[0-9]+){1,3}", str(version), re.ASCII):
        raise UserError("This is another app, not Conti di casa")
    if not cert:
        raise UserError("This file is not signed: phones would refuse it")
    return {"version": version, "code": code, "cert": cert, "sha": hashlib.sha256(data).hexdigest(), "size": len(data)}


def current(con):
    """What the server is handing out, or None."""
    s = {r["key"][4:]: r["value"] for r in con.execute("SELECT * FROM server WHERE key LIKE 'app\\_%' ESCAPE '\\'")}
    return {**s, "code": int(s["code"]), "size": int(s["size"]), "at": float(s["at"])} if s.get("code") else None


def save(con, folder, data):
    new, old = read(data), current(con)
    if old and new["cert"] != old["cert"]:
        raise UserError("This file is signed with another key: phones would refuse it")
    if old and new["code"] < old["code"]:
        raise UserError("Version {v} is already here, and it is newer", v=old["version"])
    tmp = folder / (NAME + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(folder / NAME)
    for k, v in {**new, "at": time.time()}.items():
        con.execute("INSERT OR REPLACE INTO server(key,value) VALUES(?,?)", ("app_" + k, str(v)))
    return new


def remove(con, folder):
    con.execute("DELETE FROM server WHERE key LIKE 'app\\_%' ESCAPE '\\'")
    (folder / NAME).unlink(missing_ok=True)


def seen(con, user, headers):
    """Notes which version a phone has: the app says so every time it looks for a newer one."""
    who, code, version = (str(headers.get("X-Conti-" + k) or "") for k in ("Phone", "Code", "Version"))
    model = "".join(c for c in str(headers.get("X-Conti-Model") or "") if c.isprintable())[:40] or "Android"
    if not (re.fullmatch(r"[0-9a-f-]{16,40}", who) and re.fullmatch(r"[0-9]{1,9}", code) and re.fullmatch(r"[0-9.]{1,20}", version)):
        return
    con.execute("INSERT OR REPLACE INTO phones(id,user,model,code,version,seen) VALUES(?,?,?,?,?,?)", (who, user, model, int(code), version, time.time()))
    con.execute("DELETE FROM phones WHERE seen<? OR user=? AND id NOT IN (SELECT id FROM phones WHERE user=? ORDER BY seen DESC LIMIT 10)", (time.time() - 180 * 86400, user, user))


def phones(con):
    return [dict(r) for r in con.execute("SELECT users.name,model,version,code,phones.seen FROM phones JOIN users ON users.id=user ORDER BY users.id,phones.seen DESC")]
