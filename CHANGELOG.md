# Changelog

Every version has its own image, so going back is a matter of changing the tag in `docker-compose.yml`, for example `ghcr.io/riccardo2791/conti-di-casa:2.4.0`. Versions before 2.4.0 are found under the code in brackets, for example `:sha-404c0f3`. Download a copy of the data first.

## v2.13.0 — 2027-01-02
- Movements and Trends have two parts, *Shared* and *Personal*; only you receive what is in yours
- Personal income, expenses with free labels, and transfers between your accounts, to the cash of your investments, and to or from the shared accounts; all of them can repeat by themselves
- The balance of your personal accounts moves with their movements
- A shared expense paid with your own money counts as an extra deposit, a personal expense paid by a shared account as an extra withdrawal
- Personal statistics: income and expenses month by month, and how much goes into each label

## v2.12.0 — 2027-01-02 (`2.12.0`)
- Investment accounts can be in another currency: cash, securities and movements stay in it, and wealth shows them converted every day
- Securities quoted in another currency can be added to any account, with the rate applied to each trade
- The gain in the currency of the budget shows how much comes from the securities and how much from the exchange rate
- Payments into an account in another currency keep both amounts

## v2.11.0 — 2027-01-02 (`2.11.0`)
- New versions of the Android app can be loaded in *Administration*: the phones find them and ask to update (from app 1.5.0 on)
- *Administration* shows which version every phone has
- Android app 1.5.0: tells when a new version is on the server, also with the app closed, and installs it (withdrawn: blocked by Play Protect)
- Android app 1.5.1: the new version is saved in Downloads and opened from there, without the permission to install apps

## v2.10.0 — 2027-01-02 (`2.10.0`)
- Demo: a second container with a made-up family, to show the app around without showing one's own data (`DEMO=it` or `DEMO=en`, see `docker-compose.demo.yml`)

## v2.9.1 — 2027-01-02 (`2.9.1`)
- Inside *Wealth* the two parts are now called *Shared cash* and *Total wealth*

## v2.9.0 — 2027-01-02 (`2.9.0`)
- Investment accounts show what is inside: cash, securities, average purchase price, gains, coupons and dividends
- Securities can be looked up by ISIN, name or symbol, with their prices; everything can also be written by hand
- Automatic purchases: every month, on a day and at a time, at the market price of that moment
- An investment among the fixed costs can reach the cash of an investment account by itself
- Moves between accounts can repeat by themselves
- New pictures: what the wealth is made of, its history by group, how much of the house is paid for, the mortgage year by year
- The server connects to Yahoo Finance when securities are used; the administrator can switch it off
- Full copies, Google Drive and going back cover all of this too
- Every version is now tried in a real browser, screen by screen, before it is published

## v2.8.1 — 2027-01-02 (`2.8.1`)
Takes the place of 2.8.0, withdrawn: investment accounts, automatic purchases and repeated moves will come back in 2.9.
- Administrators can download a full copy of everything, accounts and personal items of every user included, and load it back
- The copies kept on the server can be downloaded and restored from the app
- Every evening a full copy can go to Google Drive
- The first time a version opens data made by another, a copy is kept before anything changes: it is how to go back

## v2.7.1 — 2027-01-01 (`2.7.1`)
- The *Accounts* section is now called *Wealth*, with *Accounts* and *Everything* inside

## v2.7.0 — 2027-01-01 (`2.7.0`)
- Wealth, in *Accounts*: house, mortgage, savings deposits, investments, pension funds and other items, next to the accounts of the budget
- Three views: shared, personal and combined, where what is shared counts in equal parts (50% for two people)
- Personal items reach only their owner: they are left out of the pages, the exports and the copies downloaded by the others
- A mortgage or loan goes down by itself every month, with its last instalment and the interest still to be paid
- Month by month history, and what made it change

## v2.6.1 — 2027-01-01 (`2.6.1`)
Security fixes: updating is recommended.
- Restoring a copy reads its values one by one: a file changed on purpose can no longer let anyone in as somebody else, nor break the ledger
- Requests with an impossible length are refused instead of filling up the memory
- The block after ten wrong passwords can no longer be avoided with made-up names or extra spaces; a limit on wrong codes too
- Limits to connections, to how long a request lasts and to the size of a copy (20 MB); a slow sender no longer stops the others
- Control characters no longer reach the log
- `docker-compose.yml`: limits to memory and processes
- The image is rebuilt every Monday and checked for known vulnerabilities
- The last 10 safety copies of each kind are kept

## v2.6.0 — 2027-01-01 (`2.6.0`)
- Administration page, only for administrators: email settings, with a test, and who is an administrator
- The first account to be completed is the administrator; on existing servers, the first one in the list
- The `SMTP_` variables still work, but are no longer needed

## v2.5.0 — 2027-01-01 (`2.5.0`)
- Everyone signs in with their own account, on a page of the app: name or email and password
- People already in the budget choose email and password at their first sign-in
- New accounts can be requested from the sign-in page; someone already in confirms them
- Forgotten password: a code by email (needs the `SMTP_` variables) or created on the server
- Signing out, also from all devices at once; ten wrong attempts block a name for 15 minutes
- Downloaded copies no longer contain passwords, and restoring one leaves the accounts alone
- The `USERS` variable is no longer used
- Android app 1.3.0: downloads work with the new sign-in

## v2.4.0 — 2027-01-01 (`2.4.0`)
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
