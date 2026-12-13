# Basaveshwara Khanavali – Inventory, Accounts & Basava assistant

A mobile-friendly web app for the restaurant:

- **Dashboard** – today's and this month's collection, expenses, profit, supplier dues, labour paid, wages owed, last 6 months, spend by category, items to reorder
- **Collection** – daily Cash, UPI, Card, Online orders and plates sold
- **Purchases** – groceries and other expenses with Cash / UPI / Credit (pay later) and "Mark paid"
- **Stock** – opening, purchased (automatic), used, in stock, reorder alerts
- **Labour** – workers with daily wage, daily attendance and payments, and the balance owed to each person
- **Ask Basava** – tap the mic and speak (English, Kannada, Hindi), type, or send a bill photo. Basava reads back what it understood, asks "Is it correct? Shall I add it?" and listens for "yes" / "no" before saving.

## Your own database (Supabase)

1. Create a free project at https://supabase.com (choose the Mumbai region).
2. Open **Project Settings → Database → Connection string → URI** and pick **Session pooler**. Copy it and put your database password in it.
3. Put it in `.env` as `DATABASE_URL=...`. The app creates its tables by itself on first start.

You can see and export all your data any time in Supabase's **Table Editor**.
Without `DATABASE_URL` the app uses a local SQLite file in `data/` instead.

## Run with Docker

```bash
cp .env.example .env      # then edit .env
docker compose up -d --build
```

Open `http://localhost:8000` (or `http://<server-ip>:8000`). Login: the APP_USERNAME / APP_PASSWORD from `.env`.

Voice needs Chrome and an **https** address (any hosting service below gives you one).

## Run without Docker

```bash
pip install -r requirements.txt
export $(grep -v '^#' .env | xargs) && python app.py
```

## Put it online

Deploy this repo on Render, Railway or a small VPS (Docker). Add the values from `.env.example` as environment variables there.
Because the data is in Supabase, the server itself can be restarted or replaced without losing anything.

## Cost notes

Basava uses the Anthropic API, which is billed per use (each message or bill photo is a small charge). Supabase and Render have free plans.
