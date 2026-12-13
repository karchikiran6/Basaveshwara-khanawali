"""Basaveshwara Khanavali - inventory, collection, expenses, labour and the Basava assistant.

Database: set DATABASE_URL to a PostgreSQL URL (e.g. Supabase) to use your own database.
Without it, a local SQLite file (data/khanavali.db) is used.
"""
import base64
import json
import os
import sqlite3
import urllib.error
import urllib.request
from datetime import date, timedelta
from functools import wraps

from flask import (Flask, flash, g, redirect, render_template, request,
                   session, url_for)

DATABASE_URL = os.environ.get("DATABASE_URL", "")
IS_PG = DATABASE_URL.startswith(("postgres://", "postgresql://"))
DB_PATH = os.environ.get("DB_PATH", os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "khanavali.db"))
APP_USERNAME = os.environ.get("APP_USERNAME", "")
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
AI_MODEL = os.environ.get("AI_MODEL", "claude-sonnet-5-5")

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key")

EXPENSE_ITEMS = ["Staff salary", "Rent", "Electricity", "Water", "Repairs", "Other"]
PAYMENT_MODES = ["Cash", "UPI", "Credit (pay later)"]
CATEGORIES = ["Grains & flour", "Dal & pulses", "Oil & ghee", "Dairy", "Vegetables",
              "Spices & masala", "Gas", "Packing", "Other"]
DEFAULT_ITEMS = [
    ("Jowar flour", "Grains & flour", "kg", 10), ("Wheat flour", "Grains & flour", "kg", 5),
    ("Rice", "Grains & flour", "kg", 25), ("Toor dal", "Dal & pulses", "kg", 5),
    ("Green gram (hesaru)", "Dal & pulses", "kg", 2), ("Groundnut", "Dal & pulses", "kg", 2),
    ("Sunflower oil", "Oil & ghee", "litre", 10), ("Groundnut oil", "Oil & ghee", "litre", 5),
    ("Ghee", "Oil & ghee", "kg", 1), ("Curd", "Dairy", "litre", 5), ("Milk", "Dairy", "litre", 5),
    ("Onion", "Vegetables", "kg", 10), ("Tomato", "Vegetables", "kg", 5),
    ("Brinjal", "Vegetables", "kg", 3), ("Green chilli", "Vegetables", "kg", 1),
    ("Mixed vegetables", "Vegetables", "kg", 5), ("Red chilli powder", "Spices & masala", "kg", 1),
    ("Salt", "Spices & masala", "kg", 2), ("Sugar", "Spices & masala", "kg", 3),
    ("Tea powder", "Spices & masala", "kg", 0.5), ("Gas cylinder", "Gas", "pcs", 1),
    ("Parcel covers", "Packing", "pcs", 100), ("Banana leaves", "Packing", "pcs", 50),
]

_ID = "SERIAL PRIMARY KEY" if IS_PG else "INTEGER PRIMARY KEY AUTOINCREMENT"
_NUM = "DOUBLE PRECISION" if IS_PG else "REAL"
SCHEMA = [
    f"""CREATE TABLE IF NOT EXISTS items (id {_ID}, name TEXT UNIQUE NOT NULL, category TEXT NOT NULL,
        unit TEXT NOT NULL, opening {_NUM} DEFAULT 0, used {_NUM} DEFAULT 0, reorder {_NUM} DEFAULT 0)""",
    f"""CREATE TABLE IF NOT EXISTS collections (id {_ID}, day TEXT NOT NULL, cash {_NUM} DEFAULT 0,
        upi {_NUM} DEFAULT 0, card {_NUM} DEFAULT 0, online {_NUM} DEFAULT 0, plates INTEGER DEFAULT 0, notes TEXT)""",
    f"""CREATE TABLE IF NOT EXISTS purchases (id {_ID}, day TEXT NOT NULL, item TEXT NOT NULL,
        qty {_NUM} NOT NULL, rate {_NUM} NOT NULL, payment TEXT NOT NULL, supplier TEXT, notes TEXT)""",
    f"""CREATE TABLE IF NOT EXISTS workers (id {_ID}, name TEXT NOT NULL, role TEXT, wage {_NUM} DEFAULT 0,
        phone TEXT)""",
    f"""CREATE TABLE IF NOT EXISTS wages (id {_ID}, day TEXT NOT NULL, worker_id INTEGER NOT NULL,
        present {_NUM} DEFAULT 0, wage {_NUM} DEFAULT 0, paid {_NUM} DEFAULT 0, note TEXT)""",
]


# ------------------------------------------------------------------ database
def _connect():
    if IS_PG:
        import psycopg2
        import psycopg2.extras
        url = DATABASE_URL
        if "sslmode=" not in url:
            url += ("&" if "?" in url else "?") + "sslmode=require"
        conn = psycopg2.connect(url, cursor_factory=psycopg2.extras.RealDictCursor)
        return conn
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = lambda cur, row: {d[0]: row[i] for i, d in enumerate(cur.description)}
    return conn


def get_db():
    if "db" not in g:
        g.db = _connect()
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def _sql(sql):
    return sql.replace("?", "%s") if IS_PG else sql


def q(sql, args=(), one=False, conn=None):
    cur = (conn or get_db()).cursor()
    cur.execute(_sql(sql), tuple(args))
    rows = cur.fetchall()
    cur.close()
    return (rows[0] if rows else None) if one else rows


def x(sql, args=(), conn=None, commit=True):
    conn = conn or get_db()
    cur = conn.cursor()
    cur.execute(_sql(sql), tuple(args))
    cur.close()
    if commit:
        conn.commit()


def val(sql, args=()):
    row = q(sql, args, one=True)
    v = list(row.values())[0] if row else None
    return float(v or 0)


def add_item_if_missing(name, category, unit, opening=0.0, reorder=0.0, conn=None):
    tail = " ON CONFLICT (name) DO NOTHING" if IS_PG else ""
    verb = "INSERT" if IS_PG else "INSERT OR IGNORE"
    x(f"{verb} INTO items (name, category, unit, opening, used, reorder) VALUES (?,?,?,?,0,?){tail}",
      (name, category, unit, opening, reorder), conn=conn, commit=False)


def init_db():
    conn = _connect()
    for stmt in SCHEMA:
        x(stmt, conn=conn, commit=False)
    conn.commit()
    if not q("SELECT COUNT(*) AS n FROM items", conn=conn)[0]["n"]:
        for name, cat, unit, reorder in DEFAULT_ITEMS:
            add_item_if_missing(name, cat, unit, 0, reorder, conn=conn)
        conn.commit()
    conn.close()


# ------------------------------------------------------------------ helpers
def num(value, default=0.0):
    try:
        return float(value) if value not in (None, "") else default
    except (TypeError, ValueError):
        return default


def today():
    return date.today().isoformat()


def month_bounds(d=None):
    d = d or date.today()
    start = d.replace(day=1)
    nxt = (start + timedelta(days=32)).replace(day=1)
    return start.isoformat(), nxt.isoformat()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if APP_PASSWORD and not session.get("ok"):
            if request.path.startswith("/api/"):
                return {"error": "Please log in again"}, 401
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


@app.context_processor
def inject_flags():
    return {"config_password": bool(APP_PASSWORD), "ai_on": bool(ANTHROPIC_API_KEY)}


@app.template_filter("rs")
def rupees(value):
    return "₹{:,.0f}".format(float(value or 0))


@app.template_filter("n")
def short_num(value):
    return "{:g}".format(round(float(value or 0), 2))


def stock_rows():
    return q("""
        SELECT i.*, COALESCE(p.bought, 0) AS bought,
               i.opening + COALESCE(p.bought, 0) - i.used AS in_stock
        FROM items i
        LEFT JOIN (SELECT item, SUM(qty) AS bought FROM purchases GROUP BY item) p ON p.item = i.name
        ORDER BY i.category, i.name""")


def worker_rows():
    m0, m1 = month_bounds()
    return q("""
        SELECT w.*,
          COALESCE((SELECT SUM(present*wage) FROM wages WHERE worker_id=w.id), 0) AS earned,
          COALESCE((SELECT SUM(paid) FROM wages WHERE worker_id=w.id), 0) AS paid_total,
          COALESCE((SELECT SUM(present) FROM wages WHERE worker_id=w.id AND day>=? AND day<?), 0) AS m_days,
          COALESCE((SELECT SUM(paid) FROM wages WHERE worker_id=w.id AND day>=? AND day<?), 0) AS m_paid
        FROM workers w ORDER BY w.name""", (m0, m1, m0, m1))


def summary():
    m0, m1 = month_bounds()
    coll = "SUM(cash+upi+card+online)"
    s = {
        "today": val(f"SELECT {coll} FROM collections WHERE day=?", (today(),)),
        "month_coll": val(f"SELECT {coll} FROM collections WHERE day>=? AND day<?", (m0, m1)),
        "month_buy": val("SELECT SUM(qty*rate) FROM purchases WHERE day>=? AND day<?", (m0, m1)),
        "labour": val("SELECT SUM(paid) FROM wages WHERE day>=? AND day<?", (m0, m1)),
        "dues": val("SELECT SUM(qty*rate) FROM purchases WHERE payment='Credit (pay later)'"),
    }
    s["month_exp"] = s["month_buy"] + s["labour"]
    s["profit"] = s["month_coll"] - s["month_exp"]
    workers = worker_rows()
    s["owe"] = sum(max(0.0, float(w["earned"]) - float(w["paid_total"])) for w in workers)
    s["low"] = [r for r in stock_rows() if float(r["in_stock"]) <= float(r["reorder"])]
    s["workers"] = workers
    return s


# ------------------------------------------------------------------ auth
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if (request.form.get("password") == APP_PASSWORD
                and request.form.get("username", "").strip().lower() == APP_USERNAME.lower()):
            session["ok"] = True
            nxt = request.args.get("next") or ""
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("dashboard"))
        flash("Wrong username or password")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ------------------------------------------------------------------ pages
@app.route("/")
@login_required
def dashboard():
    s = summary()
    months = []
    start = date.today().replace(day=1)
    for _ in range(6):
        m0, m1 = month_bounds(start)
        c = val("SELECT SUM(cash+upi+card+online) FROM collections WHERE day>=? AND day<?", (m0, m1))
        e = (val("SELECT SUM(qty*rate) FROM purchases WHERE day>=? AND day<?", (m0, m1))
             + val("SELECT SUM(paid) FROM wages WHERE day>=? AND day<?", (m0, m1)))
        months.append({"label": start.strftime("%b %Y"), "coll": c, "exp": e, "profit": c - e})
        start = (start - timedelta(days=1)).replace(day=1)
    months.reverse()
    m0, m1 = month_bounds()
    categories = q("""
        SELECT COALESCE(i.category, 'Other expense') AS category, SUM(p.qty*p.rate) AS amount
        FROM purchases p LEFT JOIN items i ON i.name = p.item
        WHERE p.day >= ? AND p.day < ? GROUP BY COALESCE(i.category, 'Other expense') ORDER BY amount DESC""", (m0, m1))
    categories = [dict(c) for c in categories]
    if s["labour"]:
        categories.append({"category": "Labour wages", "amount": s["labour"]})
        categories.sort(key=lambda c: -float(c["amount"]))
    max_bar = max([m["coll"] for m in months] + [m["exp"] for m in months] + [1])
    return render_template("dashboard.html", s=s, months=months, categories=categories, max_bar=max_bar)


@app.route("/collection", methods=["GET", "POST"])
@login_required
def collection():
    if request.method == "POST":
        save_sale(request.form)
        get_db().commit()
        flash("Collection saved")
        return redirect(url_for("collection"))
    rows = q("SELECT c.*, cash+upi+card+online AS total FROM collections c ORDER BY day DESC, id DESC LIMIT 200")
    return render_template("collection.html", rows=rows, today=today())


@app.route("/purchases", methods=["GET", "POST"])
@login_required
def purchases():
    if request.method == "POST":
        f = request.form
        if num(f.get("qty")) <= 0 or not f.get("item"):
            flash("Please enter item, quantity and rate")
        else:
            save_buy(f)
            get_db().commit()
            flash("Purchase saved")
        return redirect(url_for("purchases"))
    rows = q("""SELECT p.*, p.qty*p.rate AS amount, COALESCE(i.category, 'Other expense') AS category,
                COALESCE(i.unit, '') AS unit FROM purchases p LEFT JOIN items i ON i.name = p.item
                ORDER BY p.day DESC, p.id DESC LIMIT 200""")
    items = [r["name"] for r in q("SELECT name FROM items ORDER BY name")]
    return render_template("purchases.html", rows=rows, items=items, expenses=EXPENSE_ITEMS,
                           modes=PAYMENT_MODES, today=today())


@app.route("/purchases/<int:pid>/paid", methods=["POST"])
@login_required
def mark_paid(pid):
    x("UPDATE purchases SET payment='Cash' WHERE id=? AND payment='Credit (pay later)'", (pid,))
    return redirect(url_for("purchases"))


@app.route("/inventory", methods=["GET", "POST"])
@login_required
def inventory():
    if request.method == "POST":
        f = request.form
        if f.get("action") == "add" and f.get("name"):
            add_item_if_missing(f["name"].strip(), f.get("category") or "Other", f.get("unit") or "kg",
                                num(f.get("opening")), num(f.get("reorder")))
            get_db().commit()
            flash("Item added")
        elif f.get("action") == "update":
            x("UPDATE items SET opening=?, used=?, reorder=? WHERE id=?",
              (num(f.get("opening")), num(f.get("used")), num(f.get("reorder")), int(f["id"])))
            flash("Stock updated")
        return redirect(url_for("inventory"))
    return render_template("inventory.html", rows=stock_rows(), categories=CATEGORIES)


@app.route("/labour", methods=["GET", "POST"])
@login_required
def labour():
    if request.method == "POST":
        f = request.form
        action = f.get("action")
        if action == "worker" and f.get("name"):
            x("INSERT INTO workers (name, role, wage, phone) VALUES (?,?,?,?)",
              (f["name"].strip(), f.get("role", ""), num(f.get("wage")), f.get("phone", "")))
            flash("Worker added")
        elif action == "wage":
            if save_wage(f):
                get_db().commit()
                flash("Saved")
            else:
                flash("Choose a worker first")
        elif action == "setwage":
            x("UPDATE workers SET wage=? WHERE id=?", (num(f.get("wage")), int(f["id"])))
            flash("Wage updated")
        return redirect(url_for("labour"))
    entries = q("""SELECT g.*, w.name, g.present*g.wage AS earned FROM wages g
                   LEFT JOIN workers w ON w.id = g.worker_id ORDER BY g.day DESC, g.id DESC LIMIT 200""")
    return render_template("labour.html", workers=worker_rows(), entries=entries, today=today())


@app.route("/delete/<kind>/<int:rid>", methods=["POST"])
@login_required
def delete(kind, rid):
    table = {"collection": "collections", "purchase": "purchases", "wage": "wages"}.get(kind)
    if table:
        x(f"DELETE FROM {table} WHERE id=?", (rid,))
        flash("Entry deleted")
    ref = request.referrer or ""
    return redirect(ref if ref.startswith(request.host_url) else url_for("dashboard"))


# ------------------------------------------------------------------ saving (shared by forms and Basava)
def save_sale(d):
    x("INSERT INTO collections (day, cash, upi, card, online, plates, notes) VALUES (?,?,?,?,?,?,?)",
      (d.get("day") or today(), num(d.get("cash")), num(d.get("upi")), num(d.get("card")),
       num(d.get("online")), int(num(d.get("plates"))), d.get("notes") or ""), commit=False)


def save_buy(d):
    name = (d.get("item") or "").strip()
    if not name or num(d.get("qty")) <= 0:
        return False
    known = q("SELECT name FROM items WHERE LOWER(name)=LOWER(?)", (name,), one=True)
    if known:
        name = known["name"]
    elif name not in EXPENSE_ITEMS:
        cat = d.get("category") if d.get("category") in CATEGORIES else "Other"
        add_item_if_missing(name, cat, d.get("unit") or "pcs")
    payment = d.get("payment") if d.get("payment") in PAYMENT_MODES else "Cash"
    x("INSERT INTO purchases (day, item, qty, rate, payment, supplier, notes) VALUES (?,?,?,?,?,?,?)",
      (d.get("day") or today(), name, num(d.get("qty")), num(d.get("rate")), payment,
       d.get("supplier") or "", d.get("notes") or ""), commit=False)
    return True


def save_wage(d):
    worker = None
    if str(d.get("worker_id") or "").isdigit():
        worker = q("SELECT * FROM workers WHERE id=?", (int(d["worker_id"]),), one=True)
    if not worker and d.get("worker"):
        worker = q("SELECT * FROM workers WHERE LOWER(name)=LOWER(?)", (str(d["worker"]).strip(),), one=True)
    if not worker:
        return False
    x("INSERT INTO wages (day, worker_id, present, wage, paid, note) VALUES (?,?,?,?,?,?)",
      (d.get("day") or today(), worker["id"], num(d.get("present")), float(worker["wage"] or 0),
       num(d.get("paid")), d.get("note") or ""), commit=False)
    return True


# ------------------------------------------------------------------ Basava assistant
RULES = """You are Basava, the friendly assistant inside the accounts app of Basaveshwara Khanavali,
a North Karnataka meals restaurant in India. Amounts are in rupees.
The owner sends a photo of a purchase bill (printed or handwritten; English, Kannada or Hindi) and/or a message.
Turn what they give into entries, or answer their question from the data below. Never invent amounts.
Match grocery names to the stock item names where they clearly mean the same thing (Akki=Rice, Togari bele=Toor dal,
Jola hittu=Jowar flour, Eerulli=Onion, Hesaru=Green gram). For a bill, if only a line total is printed, rate = total / qty.
Labour payments go in "wages" (present: 1 full day, 0.5 half day, 0 absent or payment only), never in "buys".
Reply with ONLY a JSON object:
{"reply": "short friendly answer in the user's language (1-3 sentences)",
 "sales": [{"day": "YYYY-MM-DD", "cash": 0, "upi": 0, "card": 0, "online": 0, "plates": 0, "notes": ""}],
 "buys": [{"day": "YYYY-MM-DD", "item": "name", "qty": 0, "unit": "kg", "rate": 0, "category": "CATS",
           "payment": "Cash|UPI|Credit (pay later)", "supplier": ""}],
 "wages": [{"day": "YYYY-MM-DD", "worker": "exact worker name from the list", "present": 1, "paid": 0, "note": ""}]}
Use empty arrays when there is nothing to add. Dates default to today. Payment is Cash unless they say credit/udhaari/baaki or UPI.
""".replace("CATS", "|".join(CATEGORIES))


def data_context():
    s = summary()
    recent = q("SELECT day, cash+upi+card+online AS total, plates FROM collections ORDER BY day DESC, id DESC LIMIT 10")
    lines = [f"Today is {today()}.",
             f"This month: collection {s['month_coll']:.0f}, expenses {s['month_exp']:.0f} "
             f"(purchases {s['month_buy']:.0f}, labour {s['labour']:.0f}), profit {s['profit']:.0f}.",
             f"Today's collection {s['today']:.0f}. Supplier credit dues {s['dues']:.0f}. Wages owed {s['owe']:.0f}.",
             "Recent collections: " + ("; ".join(f"{r['day']}: {float(r['total']):.0f} ({r['plates']} plates)" for r in recent) or "none"),
             "Stock items: " + "; ".join(f"{r['name']} [{r['category']}, {r['unit']}] in stock {float(r['in_stock']):g}, reorder at {float(r['reorder']):g}"
                                          for r in stock_rows()),
             "Expense types (not stock): " + ", ".join(EXPENSE_ITEMS),
             "Workers: " + ("; ".join(f"{w['name']} ({w['role'] or '-'}, {float(w['wage']):g}/day, owed {float(w['earned']) - float(w['paid_total']):.0f})"
                                     for w in s["workers"]) or "none")]
    return "\n".join(lines)


def ask_claude(prompt, image_b64=None, media_type="image/jpeg"):
    content = []
    if image_b64:
        content.append({"type": "image", "source": {"type": "base64", "media_type": media_type, "data": image_b64}})
    content.append({"type": "text", "text": prompt})
    body = {"model": AI_MODEL, "max_tokens": 2000, "messages": [{"role": "user", "content": content}]}
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages", data=json.dumps(body).encode(),
        headers={"x-api-key": ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=90) as resp:
        data = json.loads(resp.read())
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    start, end = text.find("{"), text.rfind("}")
    return json.loads(text[start:end + 1])


@app.route("/api/chat", methods=["POST"])
@login_required
def api_chat():
    if not ANTHROPIC_API_KEY:
        return {"error": "Basava is not set up yet: add ANTHROPIC_API_KEY on the server."}, 400
    message = (request.form.get("message") or "").strip()
    photo = request.files.get("photo")
    image_b64, media_type = None, "image/jpeg"
    if photo:
        raw = photo.read()
        if len(raw) > 5 * 1024 * 1024:
            return {"error": "Photo too large (max 5 MB)"}, 400
        image_b64 = base64.b64encode(raw).decode()
        if photo.mimetype in ("image/png", "image/webp"):
            media_type = photo.mimetype
    if not message and not image_b64:
        return {"error": "Say or type something, or add a photo"}, 400
    prompt = f"{RULES}\nDATA:\n{data_context()}\n\nUSER MESSAGE: {message or '(photo of a bill - add its items as purchases)'}"
    try:
        out = ask_claude(prompt, image_b64, media_type)
    except urllib.error.HTTPError as exc:
        return {"error": f"Basava could not answer (API error {exc.code})."}, 502
    except Exception:
        return {"error": "Sorry, I couldn't read that. Try a clearer photo or say it again."}, 502
    lists = {k: [v for v in (out.get(k) or []) if isinstance(v, dict)] for k in ("sales", "buys", "wages")}
    return {"reply": str(out.get("reply") or ""), **lists,
            "workers": [w["name"] for w in worker_rows()]}


@app.route("/api/save", methods=["POST"])
@login_required
def api_save():
    data = request.get_json(silent=True) or {}
    n = 0
    for s in data.get("sales") or []:
        save_sale(s)
        n += 1
    for b in data.get("buys") or []:
        n += 1 if save_buy(b) else 0
    for w in data.get("wages") or []:
        n += 1 if save_wage(w) else 0
    get_db().commit()
    return {"saved": n}


init_db()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)), debug=False)
