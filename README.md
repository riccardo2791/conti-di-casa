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
- **Tiny**: Python standard library and SQLite, no external dependencies, no tracking, no outside connections.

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
| `USERS` | Optional. Empty: access is chosen in the setup and edited in the app. `anna:secret1,luca:secret2`: sign-in managed here. `anna,luca`: names only, no password |
| `HOSTS` | Optional, only without passwords: other host names you open the app with, separated by commas |

## Access and security

Without passwords, anyone on your network can see and change everything, and the app only answers on IP addresses, local names and `*.ts.net`. With passwords, each person signs in with their name.

**Do not expose it directly to the internet.** From outside, use a VPN. With Tailscale:

```
sudo tailscale serve --bg --https=8444 http://localhost:8087
```

The app is then at `https://<server>.<tailnet>.ts.net:8444`. Installing it on the phone needs HTTPS, so do it from this address.

Forgot the password? Set `USERS` (for example `anna:temporary1`) and restart: it takes over from the passwords kept in the app. You can keep it that way.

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

Amounts are in cents, dates are `YYYY-MM-DD`. With passwords use Basic authentication; without, an optional `X-User: Anna` header says who is writing.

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
app/xlsx.py       minimal .xlsx writer
app/static/       interface: app.js, setup.js (guided setup), i18n.js (translations)
tests/            automatic tests
```

To add a language, copy the Italian block in `app/static/i18n.js` and translate the values.
