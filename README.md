# Basaveshwara Khanavali – Inventory & Accounts

A simple, mobile-friendly web app for the restaurant:

- **Dashboard** – today's collection, this month's collection, expenses and profit, supplier dues, last 6 months, spend by category, items to reorder
- **Collection** – daily entry of Cash, UPI, Card, Online orders and plates sold
- **Purchases** – groceries and other expenses (salary, rent, electricity…), with Cash / UPI / Credit (pay later)
- **Inventory** – stock per item; purchases are added automatically, low items are flagged

Data is stored in a single SQLite file (`data/khanavali.db`), so no separate database server is needed.

## Run with Docker (recommended)

1. Install Docker and Docker Compose.
2. Login is set in `docker-compose.yml` (`APP_USERNAME` / `APP_PASSWORD`, currently Sidda / Sidda). Change `SECRET_KEY` to any long random text.
3. Run:

   ```bash
   docker compose up -d --build
   ```

4. Open `http://localhost:8000` (or `http://<server-ip>:8000` from your phone on the same network).

Your data stays in the `data/` folder next to `docker-compose.yml`. Back it up by copying `data/khanavali.db`.

## Run without Docker

```bash
pip install -r requirements.txt
APP_USERNAME=Sidda APP_PASSWORD=Sidda python app.py
```

## Put it online (public link)

Deploy this repo on any host that runs Docker, for example a small VPS (DigitalOcean, AWS Lightsail, Hostinger VPS) or Render / Railway.
On hosts with temporary disks, attach a persistent volume at `/app/data` so entries are not lost on restart.
Set `APP_USERNAME`, `APP_PASSWORD` and `SECRET_KEY` as environment variables there.
