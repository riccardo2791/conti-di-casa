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


def server(users=""):
    p = subprocess.Popen([sys.executable, "server.py"], cwd=os.path.join(ROOT, "app"), env={**os.environ, "DATA_DIR": DATA, "USERS": users, "PORT": "8087"},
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
    "start": month, "currency": "EUR", "goal": 20, "bonus": 0, "access": "open",
    "people": [{"name": "Anna", "salary": 200000}], "fixed": [], "accounts": [{"name": "Bank", "kind": "account", "balance": 100000}],
    "categories": [{"name": "Groceries", "budget": 40000, "core": True}, {"name": "Holidays", "budget": 10000, "fund": True}]}).encode()))

for apk in ("conti-test.apk", "faketailscale-test.apk"):
    print(adb("install", "-r", os.path.join(ROOT, "android", "out", apk)))
adb("reverse", "tcp:8087", "tcp:8087")      # the page works offline only on https or on the phone's own address
start()
wait("Where is your server?")
shot("1-address")
for _ in range(5):           # the first start is slow: write again if the keyboard was not ready
    tap("Address")
    time.sleep(3)
    adb("shell", "input", "text", "127.0.0.1:8087")
    time.sleep(1)
    if 'text="127.0.0.1:8087"' in screen():
        break
    adb("shell", "input", "keyevent", "MOVE_END", *["DEL"] * 20)
tap("Connect")
wait("Groceries", 90)
shot("2-page")
step("address and page")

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

tap("Use offline")
wait("You are offline", 40)
shot("4-offline")
tap("Add expense")
wait("New expense")
time.sleep(2)
adb("shell", "input", "text", "12.5")
time.sleep(1)
if "mInputShown=true" in adb("shell", "dumpsys", "input_method"):
    adb("shell", "input", "keyevent", "BACK")
time.sleep(1)
tap("Groceries")
tap("No account")
tap("Add")
wait("will be sent")
wait("€387.50")
shot("5-offline-expense")
tap("Connect")
wait("Tailscale is off")
step("offline: page opened, expense written, back to Tailscale")

adb("logcat", "-c")
tap("Turn on Tailscale")
time.sleep(4)
if "com.tailscale.ipn.CONNECT_VPN" not in adb("logcat", "-d", "-s", "FakeTailscale"):
    raise SystemExit("Tailscale did not receive the request")
web = server()          # Tailscale is up: the server can be reached
wait("€387.50", 40)
for _ in range(20):
    tx = json.load(urllib.request.urlopen("http://127.0.0.1:8087/api/state"))["tx"]
    if tx:
        break
    time.sleep(1)
if [x["amount"] for x in tx] != [1250]:
    raise SystemExit(f"offline expense not sent: {tx}")
step("Tailscale turned on, page back by itself, offline expense sent")

web.kill(); web.wait()
adb("shell", "input", "keyevent", "HOME")
start()
tap("Turn on Tailscale")
wait("It did not turn on by itself", 60)
shot("6-open-tailscale")
step("fallback when Tailscale does not react")

web = server("anna:secret1")
adb("shell", "am", "force-stop", APP)
start()
wait("Sign in")
shot("7-sign-in")
tap("Name")
adb("shell", "input", "text", "anna")
adb("shell", "input", "keyevent", "TAB")
adb("shell", "input", "text", "secret1")
adb("shell", "input", "keyevent", "BACK")      # hides the keyboard
time.sleep(1)
x = screen()
b = re.findall(r'text="Sign in"[^>]*class="android.widget.Button"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', x)
a = list(map(int, b[-1]))
adb("shell", "input", "tap", str((a[0] + a[2]) // 2), str((a[1] + a[3]) // 2))
wait("Groceries", 60)
adb("shell", "am", "force-stop", APP)
start()
wait("Groceries", 60)
step("sign-in, remembered at the next start")

tap("Budget")
wait("Total per month")
for _ in range(20):          # the page lists what is off screen too: scroll until it is really visible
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
shot("8-download")
web.kill()
