# Conti di casa

Bilancio familiare condiviso: spese per categoria, residuo giorno per giorno, spese fisse, versamenti, saldi dei conti e quota di risparmio. Sostituisce il foglio SALDO COMUNE con gli stessi calcoli.

- **Container minimale**: Python standard + SQLite, nessuna dipendenza esterna.
- **Installabile come app** sul telefono (Aggiungi a schermata Home).
- **Nessun dato nel repository**: budget, stipendi e saldi stanno solo nel volume del server. Non caricare qui il foglio Excel.

## Struttura

```
app/server.py          server HTTP + API + database
app/calcoli.py         tutti i calcoli del bilancio
app/importa.py         lettura del foglio SALDO COMUNE in .xlsx
app/xlsx.py            lettura e scrittura di file Excel
app/static/            interfaccia web
tests/                 prove automatiche dei calcoli e delle API
docker-compose.yml     stack per Portainer
.github/workflows/     prove e build dell'immagine su GitHub Container Registry
```

## Installazione con Portainer

1. Crea il repository `conti-di-casa` su GitHub e fai il push di questi file sul branch `main`.
   GitHub Actions costruisce `ghcr.io/riccardo2791/conti-di-casa:latest` (scheda *Actions*).
2. Se il pacchetto risulta privato, rendilo pubblico (GitHub > Packages > Package settings) oppure aggiungi in Portainer
   il registry `ghcr.io` con un token `read:packages`, come per il freezer.
3. In Portainer: *Stacks > Add stack*, incolla `docker-compose.yml` e nelle *Environment variables* imposta
   `CONTI_USERS` = `riccardo:password,lavinia:password` (senza virgole nelle password),
   oppure solo i nomi, `riccardo,lavinia`, per entrare senza password (vedi sotto).
4. Apri `http://IP-DEL-SERVER:8087` e carica il foglio: in Google Fogli *File > Scarica > Microsoft Excel (.xlsx)*.

Per aggiornare: push su `main`, poi in Portainer *Pull and redeploy* sullo stack.

### Senza GitHub Actions
Nel compose commenta `image:` e usa `build: .`, poi crea lo stack da *Repository* in Portainer puntando al repo.

## Senza password
Con `CONTI_USERS` = `riccardo,lavinia` non c'è login: ogni dispositivo chiede una volta chi lo usa e lo ricorda.
Chiunque sia collegato alla rete di casa (ospiti sul Wi-Fi compresi) o alla tailnet può vedere e modificare tutto.
Non usarlo se l'app è raggiungibile da internet. L'app risponde solo a indirizzi IP, nomi locali e `*.ts.net`;
per altri nomi aggiungi al compose la variabile `HOSTS`.

## Accesso da fuori casa
Solo con Tailscale, senza esporre nulla su internet:
```
sudo tailscale serve --bg --https=8444 http://localhost:8087
```
L'app è su `https://<nome-server>.<tailnet>.ts.net:8444`. Installala sul telefono da questo indirizzo: serve HTTPS.

## Come funzionano i conti

- **Residuo ad oggi** di una categoria = residuo precedente + budget dei mesi passati + budget del mese × giorni trascorsi / giorni del mese − speso.
- Le **spese fisse** contano dal giorno di addebito, da sole.
- **Risparmio** = iniziale + versamenti − budget di tutti i mesi iniziati − spese straordinarie.
- **Saldo ad oggi** = conti − risparmio − spese fisse ancora da addebitare − budget dei giorni che mancano.
- Se tutto è registrato e i saldi sono aggiornati, il saldo ad oggi è uguale alla somma dei residui. La differenza è **Da quadrare**.

I saldi dei conti non cambiano da soli quando aggiungi una spesa: si aggiornano a mano, come nel foglio, ed è questo che permette di accorgersi delle spese dimenticate.

## Backup
Ogni giorno l'app salva una copia coerente in `backup/conti-AAAA-MM-GG.db` dentro il volume `conti_data`
(`/var/lib/docker/volumes/<stack>_conti_data/_data/backup/`), ultime 14. Aggiungi quella cartella a restic.

Per ripristinare: ferma lo stack, sostituisci `conti.db` nel volume con la copia (rinominata `conti.db`), elimina
`conti.db-wal` e `conti.db-shm` se ci sono, controlla che il proprietario sia l'utente 1000, riavvia.

## API
Tutte con autenticazione Basic (senza password: intestazione `X-Utente: riccardo`). Importi in centesimi, date `AAAA-MM-GG`.

| Metodo | Percorso | Uso |
|---|---|---|
| GET | `/api/state?year=2027` | tutto: residui, saldi, movimenti dell'anno |
| POST | `/api/tx` `{"date","cat","amount","note"}` | aggiunge una spesa (negativa = rimborso) |
| POST | `/api/deposits` `{"date","person","amount","note"}` | aggiunge un versamento |
| POST | `/api/extras`, `/api/transfers` | spesa straordinaria, spostamento tra categorie |
| PUT / DELETE | `/api/<tipo>/<id>` | modifica / elimina |
| POST | `/api/import` | importa il foglio .xlsx (`?replace=1` per sostituire) |
| GET | `/api/export.xlsx?year=2027` | esporta in Excel |
| GET | `/api/backup` | copia del database |
| GET | `/healthz` | stato, senza login |

## Sviluppo locale
```
cd app && DATA_DIR=./data USERS=prova:prova1 python server.py
python -m unittest discover -s tests
```
