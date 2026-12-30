# Lansarea pe server

Pașii, în ordine, de la firmă până la prima comandă reală. Ce e pe firmă se face după ce firma există.

## 1. Conturile, pe firmă

| Cont | Pentru ce | Ce îți trebuie |
|---|---|---|
| IONOS | serverul (VPS 2-4-120 sau mai mare, Ubuntu 24.04) și domeniul `chiquemagazine.com` | datele firmei |
| Stripe | plățile | datele firmei, contul bancar al firmei |
| Bookvault | tiparul și livrarea | datele firmei |
| Resend | emailurile (confirmări, livrare, avertismente) | domeniul confirmat prin DNS |
| OpenAI | textele și privitul pozelor | card al firmei, o limită lunară de cheltuieli |

Contabilul spune ce se pune la `PRINT_VAT_PERCENT` și `PRINT_COST_VAT_PERCENT` (în admin, la Printing → Set-up).

## 2. Serverul

1. La IONOS: VPS cu Ubuntu 24.04, fără aplicații preinstalate, centrul de date în Marea Britanie dacă se poate.
2. Firewall-ul IONOS: deschise doar 22, 80 și 443.
3. Pe server, o dată, 4 GB de swap (memorie de rezervă pe disc), din terminal:
   ```
   fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
   echo '/swapfile none swap sw 0 0' >> /etc/fstab
   ```
4. În Coolify (cel existent): Servers → New Server, cu IP-ul nou, utilizatorul `root` și cheia SSH a Coolify. Coolify instalează Docker singur.

## 3. DNS, la IONOS

| Nume | Tip | Valoare |
|---|---|---|
| `@` | A | IP-ul serverului |
| `www` | A | IP-ul serverului |
| `admin` | A | IP-ul serverului (adminul răspunde doar pe `admin.chiquemagazine.com`) |
| înregistrările date de Resend | MX / TXT | cum le arată Resend la Domains |
| `_dmarc` | TXT | `v=DMARC1; p=none;` |

## 4. Aplicația în Coolify

1. Project → New Resource → Private Repository (GitHub App), ramura `main`, **Build Pack: Dockerfile**, portul **8000**, pe serverul nou.
2. **Persistent Storage**: un volum montat la `/app/data`. Fără el, fiecare deploy șterge baza de date, pozele și comenzile.
3. **Domains**: `https://chiquemagazine.com`, `https://www.chiquemagazine.com` (www redirect: to non-www) și `https://admin.chiquemagazine.com`.
4. **Environment Variables** (lista completă și explicată e în `.env.example`):
   ```
   DEBUG=0
   LOCAL_FOLDERS=0
   BEHIND_PROXY=1
   PUBLIC_SITE_URL=https://chiquemagazine.com
   DJANGO_SECRET_KEY=<python -c "import secrets; print(secrets.token_urlsafe(50))">
   COOKIE_PREFIX=chique
   RESEND_API_KEY=...
   EMAIL_FROM=Chique Magazine <orders@chiquemagazine.com>
   OPENAI_API_KEY=...
   STRIPE_SECRET_KEY=<întâi cheia de test>
   STRIPE_WEBHOOK_SECRET=...
   BOOKVAULT_API_KEY=...
   BOOKVAULT_WEBHOOK_SECRETS=...
   PRINT_LIVE=0
   ```
5. Deploy. În jurnal trebuie să apară `Listening at: http://0.0.0.0:8000` și `Worker ready.`
6. Terminal → containerul aplicației: `python manage.py createsuperuser` (parola o scrii tu).
7. Webhook-uri: în Stripe `https://chiquemagazine.com/hooks/stripe/` (evenimentele din `.env.example`), în Bookvault `https://chiquemagazine.com/hooks/printer/`. Apoi `python manage.py check_bookvault` din terminal (nu comandă nimic).

## 5. Înainte de primul client

- O comandă cu cardul de test Stripe: plata, emailul de confirmare, comanda în admin.
- Admin → Printing → Set-up: tot ce lipsește e listat acolo.
- Backup: snapshot-uri la IONOS și o copie a volumului `/app/data` în afara serverului. Baza de date nu se copiază ca fișier cât timp site-ul merge (copia poate ieși stricată): întâi `sqlite3 <baza> ".backup <copia>"`, apoi se copiază copia.
- Redenumirea unui layout: numele vechi se trece în `editorial_templates/renamed.json`, altfel testele și pornirea o refuză.
- Abia la sfârșit: cheile Stripe live și `PRINT_LIVE=1`, apoi comutatorul SEO din admin, ca Google să găsească site-ul.

## Cum rulează pe server

`Dockerfile` pornește `deploy/start.sh`: întâi migrările, apoi coada de lucrări (`runworker`) și gunicorn, unul lângă altul. Dacă unul se oprește, containerul se oprește și Docker îl pornește din nou. Gunicorn are un singur proces cu 8 fire: fiecare proces ține în memorie ~1 GB de fonturi, șabloane și imagini. Aici, pe calculator, `compose.yaml` păstrează serverul Django, ca până acum.
