"""Drives the app on an emulator: address, page, sign-in, server off, Tailscale turned on. Run by the workflow."""
import atexit
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
OUT = os.path.join(ROOT, "android", "out", "shots")
APP = "io.github.riccardo2791.conti"
os.makedirs(OUT, exist_ok=True)
DATA = tempfile.mkdtemp()


def adb(*a):
    try:
        return subprocess.run(["adb", *a], capture_output=True, text=True, timeout=60).stdout
    except subprocess.TimeoutExpired:
        return ""


def server():
    p = subprocess.Popen([sys.executable, "server.py"], cwd=os.path.join(ROOT, "app"), env={**os.environ, "DATA_DIR": DATA, "PORT": "8087"},
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    atexit.register(p.kill)      # a server left running would keep the workflow waiting
    for _ in range(50):
        try:
            urllib.request.urlopen("http://127.0.0.1:8087/healthz")
            return p
        except OSError:
            time.sleep(.2)
    raise SystemExit("the server did not start")


def screen():
    adb("shell", "rm", "-f", "/sdcard/ui.xml")
    adb("shell", "uiautomator", "dump", "/sdcard/ui.xml")
    return adb("shell", "cat", "/sdcard/ui.xml")


def wait(text, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        x = screen()
        if "isn't responding" in x:
            tap("Wait", x)
        elif text in x:
            return x
        time.sleep(1)
    shot("failed")
    print("CRASHES", adb("logcat", "-b", "crash", "-d")[-3000:])
    raise SystemExit(f"not on screen: {text}\n{re.findall(r'text=.([^\"]+)', x)}")


def tap(text, x=None):
    x = x or wait(text)
    m = re.search(r'(?:text|content-desc)="%s"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"' % re.escape(text), x)
    if not m:
        raise SystemExit(f"cannot tap: {text}")
    a, b, c, d = map(int, m.groups())
    adb("shell", "input", "tap", str((a + c) // 2), str((b + d) // 2))


def shot(name):
    with open(os.path.join(OUT, name + ".png"), "wb") as f:
        f.write(subprocess.run(["adb", "exec-out", "screencap", "-p"], capture_output=True).stdout)


def start():
    adb("shell", "am", "start", "-n", f"{APP}/.MainActivity")


def step(s):
    print("OK", s, flush=True)


web = server()
month = time.strftime("%Y-%m")
urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8087/api/setup", method="POST", data=json.dumps({
    "start": month, "currency": "EUR", "goal": 20, "bonus": 0, "account": {"name": "Anna", "email": "anna@example.com", "password": "secret-anna"},
    "people": [{"name": "Anna", "salary": 200000}], "fixed": [], "accounts": [{"name": "Bank", "kind": "account", "balance": 100000}],
    "categories": [{"name": "Groceries", "budget": 40000, "core": True}, {"name": "Holidays", "budget": 10000, "fund": True}]}).encode()))

adb("shell", "settings", "put", "global", "hide_error_dialogs", "1")      # a slow launcher must not cover the app
time.sleep(20)
for apk in ("conti-test.apk", "faketailscale-test.apk"):
    print(adb("install", "-r", os.path.join(ROOT, "android", "out", apk)))
start()
wait("Where is your server?")
shot("1-address")
for _ in range(5):           # the first start is slow: write again if the keyboard was not ready
    if "Where is your server?" not in screen():      # the home screen of the emulator restarted and came to the front
        print("BACK TO THE APP", adb("logcat", "-b", "crash", "-d")[-3000:])
        start()
        wait("Where is your server?")
    tap("Address")
    time.sleep(3)
    adb("shell", "input", "text", "10.0.2.2:8087")
    time.sleep(1)
    if 'text="10.0.2.2:8087"' in screen():
        break
    adb("shell", "input", "keyevent", "MOVE_END", *["DEL"] * 20)
tap("Connect")
wait("Forgot your password?", 90)
shot("2-sign-in")
for field, text in (("Name or email", "anna"), ("Password", "secret-anna")):
    x = screen()
    boxes = re.findall(r'class="android.widget.EditText"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', x)
    a, b, c, d = map(int, boxes[0 if field == "Name or email" else 1])
    adb("shell", "input", "tap", str((a + c) // 2), str((b + d) // 2))
    time.sleep(2)
    adb("shell", "input", "text", text)
    time.sleep(1)
adb("shell", "input", "keyevent", "ENTER")
wait("Groceries", 90)
shot("3-page")
step("address, sign-in and page")

tap("Budget")
wait("Total per month")
adb("shell", "input", "keyevent", "BACK")
wait("Groceries")
step("back button")

web.kill(); web.wait()
adb("shell", "input", "keyevent", "HOME")
start()
wait("Tailscale is off")
shot("3-tailscale-off")
step("server not reachable")

adb("logcat", "-c")
tap("Turn on Tailscale")
time.sleep(4)
if "com.tailscale.ipn.CONNECT_VPN" not in adb("logcat", "-d", "-s", "FakeTailscale"):
    raise SystemExit("Tailscale did not receive the request")
web = server()          # Tailscale is up: the server can be reached
wait("Groceries", 40)
step("Tailscale turned on and page back by itself")

web.kill(); web.wait()
adb("shell", "input", "keyevent", "HOME")
start()
tap("Turn on Tailscale")
wait("It did not turn on by itself", 60)
shot("4-open-tailscale")
step("fallback when Tailscale does not react")

web = server()
adb("shell", "am", "force-stop", APP)
start()
wait("Groceries", 60)
step("still signed in at the next start")

tap("Budget")
wait("Total per month")
for _ in range(40):          # the page lists what is off screen too: scroll until it is really visible
    m = re.search(r'(?:text|content-desc)="Download a copy"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', screen())
    if m and 400 < int(m[2]) and int(m[4]) < 1800 and int(m[4]) - int(m[2]) > 40:
        break
    adb("shell", "input", "swipe", "300", "1300", "300", "800", "400")
    time.sleep(1)
tap("Download a copy")
for _ in range(20):
    files = adb("shell", "ls", "/sdcard/Download")
    if ".db" in files:
        break
    time.sleep(1)
else:
    shot("failed")
    raise SystemExit("no download: " + files)
step("download: " + files.strip())
shot("6-download")


def pin():
    time.sleep(3)
    adb("shell", "input", "text", "1234")
    time.sleep(1)
    adb("shell", "input", "keyevent", "ENTER")


def leave(seconds):
    adb("shell", "input", "keyevent", "HOME")
    time.sleep(seconds)


adb("shell", "locksettings", "set-pin", "1234")
leave(1)
start()
wait("Lock the app with your fingerprint?")
shot("7-offer")
tap("Turn on")
wait("Turn on the lock")
pin()
wait("Groceries")
step("lock turned on with the code of the phone")

leave(5)
start()
time.sleep(4)
if "Groceries" not in screen():
    shot("failed")
    raise SystemExit("locked again too early")
step("a few seconds away: no lock")

leave(65)
start()
wait("Unlock Conti di casa")
for _ in range(4):           # the first one may only close the keyboard of the code
    adb("shell", "input", "keyevent", "BACK")
    time.sleep(3)
    if "Conti di casa is locked" in screen():
        break
x = wait("Conti di casa is locked")
shot("8-locked")
if "Groceries" in x:
    raise SystemExit("the page can be read behind the lock")
tap("Unlock")
pin()
wait("Groceries")
step("more than a minute away: locked, then unlocked")

adb("shell", "am", "force-stop", APP)
start()
wait("Unlock Conti di casa")
pin()
wait("Groceries", 60)
step("locked at every new start")

adb("shell", "am", "start", "-n", f"{APP}/.MainActivity", "-a", f"{APP}.SETTINGS")
wait("The lock is on.")
shot("9-settings")
tap("Turn off the lock")
pin()
wait("The lock is off.")
tap("Change address")
wait("Where is your server?")
tap("Cancel")
wait("Groceries")
step("settings of the app")
adb("shell", "locksettings", "clear", "--old", "1234")


def api(path, body, cookie=""):
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    with urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8087" + path, data, {"Cookie": cookie}, method="POST")) as r:
        return json.loads(r.read()), (r.headers["Set-Cookie"] or "").split(";")[0]


def version():
    return re.search(r"versionName=(\S+)", adb("shell", "dumpsys", "package", APP))[1]


def notices():
    return adb("shell", "dumpsys", "notification", "--noredact")


was = version()
if "REQUEST_INSTALL_PACKAGES" in adb("shell", "dumpsys", "package", APP):
    raise SystemExit("Play Protect stops apps that can install others")
with open(os.path.join(ROOT, "android", "out", "newer-test.apk"), "rb") as f:
    newer = f.read()
cookie = api("/api/login", {"who": "Anna", "password": "secret-anna"})[1]
ticket = api("/api/admin/ticket", {"password": "secret-anna"}, cookie)[0]["ticket"]
print(api("/api/admin/app?t=" + ticket, newer, cookie)[0])
adb("shell", "pm", "grant", APP, "android.permission.POST_NOTIFICATIONS")
leave(2)
print(adb("shell", "cmd", "jobscheduler", "run", "-f", APP, "1"))
for _ in range(20):
    if "Version 9.9.9 is available" in notices():
        break
    time.sleep(1)
else:
    raise SystemExit("no notice of the new version")
adb("shell", "cmd", "statusbar", "expand-notifications")
time.sleep(2)
shot("10-notice")
tap("Version 9.9.9 is available")
step("new version: found with the app closed, and a notice")
wait("Later")
shot("11-update")
tap("Update")
wait("conti-di-casa-9.9.9.apk", 60)
time.sleep(5)                  # the message at the bottom goes away
shot("12-downloads")
if "conti-di-casa-9.9.9.apk" not in adb("shell", "ls", "/sdcard/Download"):
    raise SystemExit("the new version is not in Downloads")
tap("conti-di-casa-9.9.9.apk")
time.sleep(5)
if 'text="Settings"' in screen():        # Android: the file manager may not install apps yet
    tap("Settings")
    tap("Allow from this source")
    for _ in range(5):           # the settings page may miss the first one
        time.sleep(2)
        if "Allow from this source" not in screen():
            break
        adb("shell", "input", "keyevent", "BACK")
wait("Do you want to update this app?")
shot("13-confirm")
tap("Update")
for _ in range(60):
    if version() == "9.9.9":
        break
    time.sleep(1)
else:
    shot("failed")
    raise SystemExit("not updated: " + version())
time.sleep(3)
if "Conti di casa is up to date" not in notices():
    raise SystemExit("no notice after the update")
start()
x = wait("Groceries", 90)
if "is available" in x:
    raise SystemExit("offered again")
shot("14-updated")
step(f"updated from the app: {was} to {version()}, still signed in")
web.kill()
