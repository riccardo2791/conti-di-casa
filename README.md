# Conti di casa

A shared household budget that runs on your own server. Set a monthly budget for each category, record expenses from your phone, and see every day how much is really left.

| Today | Setup | Trends |
|---|---|---|
| ![Today](docs/today.png) | ![Setup](docs/setup.png) | ![Trends](docs/trends.png) |

- **Guided setup**: income, fixed costs, categories and accounts, in about ten minutes. Everything can be changed later.
- **Day by day**: budgets mature a little every day, so you know today whether you are ahead or behind.
- **Several people**: each contributes a share of their salary, with 13 or 14 salaries a year if needed.
- **It reconciles**: the app compares the money in your accounts with what you recorded and tells you when something is missing.
- **Changes over time**: a new budget, rent or salary applies from the month you choose and leaves the past alone. Leftovers carry over from year to year.
- **English and Italian**, any currency with cents, light and dark. Installs on the phone like an app.
- **Tiny**: Python standard library and SQLite, no external dependencies, no tracking. It connects to the internet only for emails and, if you use them, for the copies on Google Drive and the prices of securities.

## Install

```yaml
services:
  conti:
    image: ghcr.io/riccardo2791/conti-di-casa:latest
    container_name: conti
    restart: unless-stopped
    ports:
      - "8087:8080"
    environment:
      TZ: Europe/Rome
    volumes:
      - conti_data:/data

volumes:
  conti_data:
```

Run `docker compose up -d` (or paste it into a Portainer stack) and open `http://SERVER-IP:8087`: the setup starts by itself. The [docker-compose.yml](docker-compose.yml) in this repository also locks the container down a little more.

Until the setup is complete, anyone who reaches the page can carry it out: do it right after installing.

### Variables

| Variable | Meaning |
|---|---|
| `TZ` | Time zone, used to decide what day it is |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | Optional. Email settings, for those who prefer variables to the Administration page. What is written in the app comes first |
| `HOSTS` | Optional. Other host names, separated by commas, that the app may be opened with before the first account exists |

## Wealth

*Wealth > Total wealth* adds up what you own and takes away what you owe: house and mortgage, savings deposits, investments, pension funds, and the accounts of the budget, which are already there. Values are written by hand, each with its date; a mortgage goes down by itself every month.

Every item is **shared** or **personal**. The *Combined* view adds your part of what is shared, in equal parts among the people of the budget (50% for two). Personal items are sent only to their owner: not to the other accounts, and not in the copies they download. They are part of the full copies, though, which only administrators can download. Whoever manages the server can also read the database file and create a password code for any account.

## Copies and going back

An administrator finds these in *Budget > Administration*. The password is asked again every time.

- **Full copy.** Downloads one file with everything of everybody: budget, wealth, personal items of each user, accounts and scrambled passwords. Loading it puts everything back as it was, accounts included.
- **Copies on the server.** One a day for 14 days, one before every restore, and one the first time a new version opens the data. They can be downloaded or restored from the same page.
- **Google Drive.** Every evening a full copy goes to a folder of your Drive; the last 30 are kept.

**Going back to an older version:** write its number in place of `latest` in the image name and redeploy, then restore the copy made before the update. This works from 2.8.1 on.

**Connecting Google Drive** needs neither HTTPS nor a public address:

1. On [console.cloud.google.com](https://console.cloud.google.com) create a project and enable *Google Drive API*.
2. Fill in the consent screen as an external app and publish it, so that it is *In production*: in *Testing* access expires after 7 days.
3. Create an OAuth client of type *TVs and limited input devices*.
4. Write its ID and secret in the app, then type the code it shows on google.com/device.

The app asks only for `drive.file`: it can see just the files it makes. Full copies are not encrypted: whoever can open that Drive can read them.

**Personal movements.** *Movements* and *Trends* have a shared and a personal part. In yours, which nobody else receives, you record income, expenses with free labels and no budget, and transfers between your accounts, to the cash of your investments, and to or from the shared accounts. They can repeat by themselves, and they move the balance of the accounts you keep in *Wealth > Personal*. In the shared part a transfer appears as a deposit or a withdrawal of yours, a shared expense paid with your own money as an extra deposit, and a personal expense paid by a shared account as an extra withdrawal: amount, date and person, but not your account nor what it was for.

**Investment accounts** show cash, securities, average purchase price and gains. Securities can be looked up by ISIN, name or symbol, or written by hand. An investment among the fixed costs can reach an account by itself, and an automatic purchase then buys a security every month at the market price of the day and time you choose: correct it if your broker shows a different one. Nothing is really bought: the app only keeps the record.

**Prices** come from Yahoo Finance, an unofficial source for personal use that may stop answering. The server sends only the codes of securities and currencies. The administrator can switch this off in *Budget > Administration*; everything then works with prices written by hand. Exchange rates come from the same place.

**Other currencies.** An investment account can be kept in another currency: its cash, securities and movements stay in it, and wealth shows them converted at the rate of each day. A security quoted in another currency can go into any account: each trade keeps the rate that was applied, the one of the day or the one your broker shows. The gain then says how much comes from the security and how much from the exchange rate.

## Demo

To show the app around without showing your own numbers, run a second container with `DEMO=it` or `DEMO=en`: [docker-compose.demo.yml](docker-compose.demo.yml) is ready to use. It holds a made-up family with more than a year of movements, wealth and investments. Whoever opens it comes in with a button, as one of two people, and can try everything.

It has no volume: the data live in memory and go back to the start every night, or with a button. Emails, Google Drive, prices from the internet, accounts and full copies are switched off. Even if `DEMO` were set by mistake on the real container, the real data would not be opened.

## Updating the Android app

Once version 1.5.1 is on the phones, the next ones arrive by themselves. An administrator loads the new file in *Budget > Administration > Android app*. The server refuses files that are not this app, are older, or are signed with another key. Phones look for a new version when the app is opened, and about once a day in the background if they can reach the server: they show a notice, save the file in Downloads and open that folder, where it is tapped to install it. The same page shows which version every phone has.

The app does not install the file by itself, because Play Protect blocks unknown apps that can install others. The first time Android asks to let the file manager install apps. It only accepts an update signed with the same key as the installed app.

## Access and security

Everyone has an account with a name, an email and a password. The setup creates the first one; the other people of the budget choose email and password at their first sign-in, and anyone can ask for an account from the sign-in page. In both cases **someone who is already in has to confirm them**, from *Today* or *Budget*.

Passwords are stored only as a scrypt hash, so nobody can read them or send them by email. A device stays signed in for 90 days after its last use. Downloaded copies contain no passwords, email addresses, sessions or server settings.

**Administrator.** The first account to be completed is the administrator and sees *Budget > Administration*, where it can appoint others. From the server: `docker exec conti python server.py make-admin anna`.

**Forgotten password.** Once the administrator has set up emails in *Administration*, the app sends a code, valid for 15 minutes, to choose a new one. With Gmail the server is `smtp.gmail.com`, the port `587`, and the password an [app password](https://support.google.com/accounts/answer/185833). The mail password has to be stored as it is in the database, because it is needed to send: it is never shown again and is left out of downloaded copies, but it is in the daily copies on the server.

Without email, create the code on the server:

```
docker exec conti python server.py reset-code anna
```

**Without HTTPS.** The app works over plain `http://`, but passwords and the sign-in then travel unencrypted on your network. If you use Tailscale, open the app at the server's Tailscale address (`http://100.x.y.z:8087`) even at home: the connection is then encrypted by Tailscale. Browsers also send the sign-in cookie to other services on the same address, even on other ports: a host name of its own avoids that.

**Limits.** Ten wrong passwords block an account for 15 minutes, requests are cut off after 30 seconds, and there can be 120 connections at a time, 60 from the same address. Restoring a copy checks every value and never touches the accounts.

**Updates.** The image is rebuilt every Monday with the latest fixes of Python and Alpine, and checked for known vulnerabilities: pull it again from time to time.

**Do not expose it directly to the internet.** From outside, use a VPN. With Tailscale:

```
sudo tailscale serve --bg --https=8444 http://localhost:8087
```

The app is then at `https://<server>.<tailnet>.ts.net:8444`. Installing it on the phone needs HTTPS, so do it from this address.

## Android app

The `android/` folder holds a small app that opens the page full screen. It asks for the server address once, remembers the sign-in, and when the server cannot be reached because Tailscale is off it offers to turn it on. Budgets and features live on the server, so the app rarely needs updating. It needs Android 10 or later.

The app can be locked with a fingerprint, a face or the code of the phone. It offers this once after the sign-in, and then asks when it is opened or after a minute away. Keeping the icon pressed and choosing *Settings* turns the lock on or off and changes the server address. The lock protects an unlocked phone in the wrong hands; the password is still what protects the server.

The *Build Android app* workflow builds it and tries it on an emulator. To install it, it has to be signed with a key of your own: add the secrets `ANDROID_KEYSTORE_BASE64` and `ANDROID_KEYSTORE_PASSWORD` and the workflow produces `conti.apk`, or build it yourself:

```
KEYSTORE=key.p12 KEYSTORE_PASSWORD=... sh android/build.sh
```

## Backups

Once a day the app writes a consistent copy to `backup/conti-YYYY-MM-DD.db` in the volume and keeps the last 14: that folder is what your backup tool should pick up. You can also download a copy from *Budget > Data*, and restore it from the same place or from the first page of the setup.

## How the figures work

- **Left as of today** in a category = earlier leftover + budgets of past months + this month's budget × days gone / days in the month − spent.
- **Fixed costs** count by themselves from the day they are charged.
- **Savings** = starting savings + deposits − budgets of all the months started − one-offs.
- **Balance as of today** = accounts − savings − fixed costs still to be charged − budget of the days left.
- When everything is recorded, the balance as of today equals the sum of what is left in the categories. The difference is what is **to reconcile**.

Each movement can name the account it goes through, and fixed costs the account they are paid from: the balance follows by itself. Now and then, open an account and write the real balance: from that moment on it is the new reference, and if it differs from the expected one a movement is missing. Movements dated before the last check do not change the balance, because they are already part of it.

## API

Amounts are in cents, dates are `YYYY-MM-DD`. Use Basic authentication with the name and password of an active account.

| Method | Path | Use |
|---|---|---|
| GET | `/api/state?year=2030` | everything: leftovers, balances, movements of the year |
| POST | `/api/tx` `{"date","cat","amount","note","account"}` | add an expense (negative = refund); `account` is optional |
| POST | `/api/deposits` `{"date","person","amount","note","account"}` | add a deposit |
| POST | `/api/extras`, `/api/transfers`, `/api/moves` | one-off, transfer between categories, move between accounts |
| POST | `/api/categories`, `/api/fixed`, `/api/people`, `/api/accounts` | add to the plan |
| PUT, DELETE | `/api/<kind>/<id>` | edit, delete |
| GET | `/api/export.xlsx?year=2030&lang=en` | Excel export |
| GET | `/api/backup` | copy of the database |
| GET | `/healthz` | health check, no sign-in |

## Development

```
cd app && DATA_DIR=./data python server.py
python -m unittest discover -s tests
```

```
app/server.py     HTTP server, API, database
app/ledger.py     all the maths
app/export.py     Excel export
app/wealth.py     shared and personal wealth
app/drive.py      copies on Google Drive
app/portfolio.py  what is inside the investment accounts, and what repeats by itself
app/market.py     prices of securities and exchange rates from the internet
app/exchange.py   amounts in other currencies
app/personal.py   the movements of each person's own accounts
app/demo.py       the made-up family of the demo
app/phone.py      the Android app handed out to the phones
app/copies.py     reading a downloaded copy
app/xlsx.py       minimal .xlsx writer
app/users.py      accounts, sessions, forgotten passwords
app/static/       interface: app.js, login.js, setup.js (guided setup), i18n.js (translations)
tests/            automatic tests
android/          Android app, without Gradle or libraries
```

To add a language, copy the Italian block in `app/static/i18n.js` and translate the values.
