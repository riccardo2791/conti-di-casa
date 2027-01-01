# Changelog

Every version has its own image, so going back is a matter of changing the tag in `docker-compose.yml`, for example `ghcr.io/riccardo2791/conti-di-casa:2.4.0`. Versions before 2.4.0 are found under the code in brackets, for example `:sha-404c0f3`. Download a copy of the data first.

## v2.4.0 — 2027-01-01
- Working offline is on hold: the app goes back to how it was in 2.2.0. The work is kept in the `offline` branch
- The version in use is shown in *Budget > Data*
- Android app 1.2.0: same as 1.0.0, without "Use offline"

## v2.3.0 — 2026-12-31 (`sha-eb25d84`, withdrawn)
- Worked offline over HTTPS: the page opened from the copy on the device, and new entries were sent when the connection was back
- Android app 1.1.0: "Use offline" when the server could not be reached

## v2.2.0 — 2026-12-31 (`sha-404c0f3`)
- Android app: opens the page full screen and turns Tailscale on when it is needed
- Colours that also work on older browsers

## v2.1.0 — 2026-12-31 (`sha-6b859a5`)
- Expenses, deposits and one-offs can name the account: its balance follows by itself
- Fixed costs can name the account they are paid from
- Moves between accounts (withdrawals, top-ups)

## v2.0.0 — 2026-12-31 (`sha-abe1553`)
- Guided setup on first start: people and income, fixed costs, categories, accounts, access
- Everything from the setup can be edited later, including people, currency, first month and starting savings
- Users and passwords managed in the app; the `USERS` variable is now optional
- Interface in English and Italian, choice of currency
- Restore a copy, start over, write off a difference
- One-offs can also be extra income
- The yearly plan covers twelve months even when the ledger starts mid-year

## v1.1.0 — 2026-12-31 (`sha-d82c51c`)
- Optional access without passwords

## v1.0.0 — 2026-12-31 (`sha-14327c7`)
- First version: expenses, deposits, accounts, budgets and fixed costs
