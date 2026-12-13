"""Basaveshwara Khanavali - inventory, daily collection and expense tracker."""
import os
import sqlite3
from datetime import date, timedelta
from functools import wraps

from flask import (Flask, flash, g, redirect, render_template, request,
                   session, url_for)

DB_PATH = os.environ.get("DB_PATH", os.path.join(os.path.dirname(__file__), "data", "khanavali.db"))
APP_USERNAME = os.environ.get("APP_USERNAME", "")
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key")

EXPENSE_ITEMS = ["Staff salary", "Rent", "Electricity", "Water", "Repairs", "Other"]
PAYMENT_MODES = ["Cash", "UPI", "Credit (pay later)"]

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

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, category TEXT NOT NULL,
    unit TEXT NOT NULL, opening REAL DEFAULT 0, used REAL DEFAULT 0, reorder REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS collections (
    id INTEGER PRIMARY KEY, day TEXT NOT NULL, cash REAL DEFAULT 0, upi REAL DEFAULT 0,
    card REAL DEFAULT 0, online REAL DEFAULT 0, plates INTEGER DEFAULT 0, notes TEXT);
CREATE TABLE IF NOT EXISTS purchases (
    id INTEGER PRIMARY KEY, day TEXT NOT NULL, item TEXT NOT NULL, qty REAL NOT NULL,
    rate REAL NOT NULL, payment TEXT NOT NULL, supplier TEXT, notes TEXT);
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    db.executescript(SCHEMA)
    if db.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0:
        db.executemany("INSERT INTO items (name, category, unit, reorder) VALUES (?,?,?,?)", DEFAULT_ITEMS)
    db.commit()
    db.close()


def num(value, default=0.0):
    try:
        return float(value) if value not in (None, "") else default
    except ValueError:
        return default


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if APP_PASSWORD and not session.get("ok"):
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


@app.context_processor
def inject_flags():
    return {"config_password": bool(APP_PASSWORD)}


@app.template_filter("rs")
def rupees(value):
    return "₹{:,.0f}".format(value or 0)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if (request.form.get("password") == APP_PASSWORD
                and request.form.get("username", "").strip().lower() == APP_USERNAME.lower()):
            session["ok"] = True
            return redirect(request.args.get("next") or url_for("dashboard"))
        flash("Wrong username or password")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


def stock_rows(db):
    return db.execute("""
        SELECT i.*, COALESCE(p.bought, 0) AS bought,
               i.opening + COALESCE(p.bought, 0) - i.used AS in_stock
        FROM items i
        LEFT JOIN (SELECT item, SUM(qty) AS bought FROM purchases GROUP BY item) p ON p.item = i.name
        ORDER BY i.category, i.name""").fetchall()


@app.route("/")
@login_required
def dashboard():
    db = get_db()
    today = date.today()
    month_start = today.replace(day=1)
    sum_col = "SUM(cash+upi+card+online)"

    def total(sql, *args):
        return db.execute(sql, args).fetchone()[0] or 0

    today_coll = total(f"SELECT {sum_col} FROM collections WHERE day=?", today.isoformat())
    month_coll = total(f"SELECT {sum_col} FROM collections WHERE day>=?", month_start.isoformat())
    month_exp = total("SELECT SUM(qty*rate) FROM purchases WHERE day>=?", month_start.isoformat())
    dues = total("SELECT SUM(qty*rate) FROM purchases WHERE payment='Credit (pay later)'")

    months = []
    start = month_start
    for _ in range(6):
        nxt = (start + timedelta(days=32)).replace(day=1)
        c = total(f"SELECT {sum_col} FROM collections WHERE day>=? AND day<?", start.isoformat(), nxt.isoformat())
        e = total("SELECT SUM(qty*rate) FROM purchases WHERE day>=? AND day<?", start.isoformat(), nxt.isoformat())
        months.append({"label": start.strftime("%b %Y"), "coll": c, "exp": e, "profit": c - e})
        start = (start - timedelta(days=1)).replace(day=1)
    months.reverse()

    categories = db.execute("""
        SELECT COALESCE(i.category, 'Other expense') AS category, SUM(p.qty*p.rate) AS amount
        FROM purchases p LEFT JOIN items i ON i.name = p.item
        WHERE p.day >= ? GROUP BY 1 ORDER BY amount DESC""", (month_start.isoformat(),)).fetchall()

    low = [r for r in stock_rows(db) if r["in_stock"] <= r["reorder"]]
    max_bar = max([m["coll"] for m in months] + [m["exp"] for m in months] + [1])
    return render_template("dashboard.html", today_coll=today_coll, month_coll=month_coll,
                           month_exp=month_exp, profit=month_coll - month_exp, dues=dues,
                           months=months, categories=categories, low=low, max_bar=max_bar)


@app.route("/collection", methods=["GET", "POST"])
@login_required
def collection():
    db = get_db()
    if request.method == "POST":
        f = request.form
        db.execute("INSERT INTO collections (day, cash, upi, card, online, plates, notes) VALUES (?,?,?,?,?,?,?)",
                   (f.get("day") or date.today().isoformat(), num(f.get("cash")), num(f.get("upi")),
                    num(f.get("card")), num(f.get("online")), int(num(f.get("plates"))), f.get("notes", "")))
        db.commit()
        flash("Collection saved")
        return redirect(url_for("collection"))
    rows = db.execute("SELECT *, cash+upi+card+online AS total FROM collections ORDER BY day DESC, id DESC LIMIT 200").fetchall()
    return render_template("collection.html", rows=rows, today=date.today().isoformat())


@app.route("/purchases", methods=["GET", "POST"])
@login_required
def purchases():
    db = get_db()
    if request.method == "POST":
        f = request.form
        if num(f.get("qty")) <= 0 or num(f.get("rate")) < 0 or not f.get("item"):
            flash("Please enter item, quantity and rate")
        else:
            db.execute("INSERT INTO purchases (day, item, qty, rate, payment, supplier, notes) VALUES (?,?,?,?,?,?,?)",
                       (f.get("day") or date.today().isoformat(), f["item"], num(f.get("qty")), num(f.get("rate")),
                        f.get("payment", "Cash"), f.get("supplier", ""), f.get("notes", "")))
            db.commit()
            flash("Purchase saved")
        return redirect(url_for("purchases"))
    rows = db.execute("""SELECT p.*, p.qty*p.rate AS amount, COALESCE(i.category, 'Other expense') AS category,
                         COALESCE(i.unit, '') AS unit FROM purchases p LEFT JOIN items i ON i.name = p.item
                         ORDER BY p.day DESC, p.id DESC LIMIT 200""").fetchall()
    items = [r["name"] for r in db.execute("SELECT name FROM items ORDER BY name")]
    return render_template("purchases.html", rows=rows, items=items, expenses=EXPENSE_ITEMS,
                           modes=PAYMENT_MODES, today=date.today().isoformat())


@app.route("/purchases/<int:pid>/paid", methods=["POST"])
@login_required
def mark_paid(pid):
    db = get_db()
    db.execute("UPDATE purchases SET payment='Cash' WHERE id=? AND payment='Credit (pay later)'", (pid,))
    db.commit()
    return redirect(url_for("purchases"))


@app.route("/inventory", methods=["GET", "POST"])
@login_required
def inventory():
    db = get_db()
    if request.method == "POST":
        f = request.form
        if f.get("action") == "add" and f.get("name"):
            db.execute("INSERT OR IGNORE INTO items (name, category, unit, opening, reorder) VALUES (?,?,?,?,?)",
                       (f["name"].strip(), f.get("category") or "Other", f.get("unit") or "kg",
                        num(f.get("opening")), num(f.get("reorder"))))
            flash("Item added")
        elif f.get("action") == "update":
            db.execute("UPDATE items SET opening=?, used=?, reorder=? WHERE id=?",
                       (num(f.get("opening")), num(f.get("used")), num(f.get("reorder")), int(f["id"])))
            flash("Stock updated")
        db.commit()
        return redirect(url_for("inventory"))
    return render_template("inventory.html", rows=stock_rows(db))


# ---------------------------------------------------------------- bill scanner
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
BILL_MODEL = os.environ.get("BILL_MODEL", "claude-sonnet-5-5")

BILL_PROMPT = """You read purchase bills for an Indian restaurant (khanavali). Bills may be printed or
handwritten, in English, Kannada or Hindi. Extract every purchased line item.

Known inventory items (use exactly one of these names when the bill item clearly matches,
e.g. "Akki" -> "Rice", "Togari bele" -> "Toor dal", "Jola hittu" -> "Jowar flour"):
{items}

Reply with ONLY a JSON object, no other text:
{{"date": "YYYY-MM-DD or null", "supplier": "name or null",
  "items": [{{"item": "name", "qty": number, "unit": "kg|litre|pcs|...", "rate": number_per_unit,
              "category": "one of: Grains & flour, Dal & pulses, Oil & ghee, Dairy, Vegetables, Spices & masala, Gas, Packing, Other"}}]}}
If only a line total is printed, set rate = total / qty. Use null for anything you cannot read."""


def call_claude_vision(image_b64, media_type, item_names):
    """Send a bill photo to Claude and return the parsed JSON dict."""
    import json
    import urllib.request
    body = {
        "model": BILL_MODEL,
        "max_tokens": 2000,
        "messages": [{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": image_b64}},
            {"type": "text", "text": BILL_PROMPT.format(items=", ".join(item_names))},
        ]}],
    }
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages", data=json.dumps(body).encode(),
        headers={"x-api-key": ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01",
                 "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=90) as resp:
        data = json.loads(resp.read())
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    start, end = text.find("{"), text.rfind("}")
    return json.loads(text[start:end + 1])


@app.route("/api/scan-bill", methods=["POST"])
@login_required
def scan_bill():
    import base64
    if not ANTHROPIC_API_KEY:
        return {"error": "Bill scanning is not set up. Add ANTHROPIC_API_KEY on the server."}, 400
    photo = request.files.get("photo")
    if not photo:
        return {"error": "No photo received"}, 400
    raw = photo.read()
    if len(raw) > 5 * 1024 * 1024:
        return {"error": "Photo too large (max 5 MB)"}, 400
    media_type = photo.mimetype if photo.mimetype in ("image/jpeg", "image/png", "image/webp") else "image/jpeg"
    names = [r["name"] for r in get_db().execute("SELECT name FROM items ORDER BY name")]
    try:
        result = call_claude_vision(base64.b64encode(raw).decode(), media_type, names)
    except Exception as exc:  # network / parse errors
        return {"error": f"Could not read the bill: {exc}"}, 502
    clean = []
    for it in result.get("items") or []:
        if not it.get("item"):
            continue
        clean.append({"item": str(it["item"]).strip(), "qty": num(it.get("qty"), 1) or 1,
                      "unit": it.get("unit") or "", "rate": num(it.get("rate")),
                      "category": it.get("category") or "Other", "known": it["item"] in names})
    return {"date": result.get("date") or date.today().isoformat(),
            "supplier": result.get("supplier") or "", "items": clean}


@app.route("/api/save-bill", methods=["POST"])
@login_required
def save_bill():
    data = request.get_json(silent=True) or {}
    day = data.get("date") or date.today().isoformat()
    supplier = data.get("supplier") or ""
    payment = data.get("payment") if data.get("payment") in PAYMENT_MODES else "Cash"
    db = get_db()
    saved = 0
    for it in data.get("items") or []:
        name, qty, rate = (it.get("item") or "").strip(), num(it.get("qty")), num(it.get("rate"))
        if not name or qty <= 0:
            continue
        category = it.get("category") or "Other"
        if name not in EXPENSE_ITEMS:  # new stock items are added to inventory automatically
            db.execute("INSERT OR IGNORE INTO items (name, category, unit, reorder) VALUES (?,?,?,0)",
                       (name, category, it.get("unit") or "pcs"))
        db.execute("INSERT INTO purchases (day, item, qty, rate, payment, supplier, notes) VALUES (?,?,?,?,?,?,?)",
                   (day, name, qty, rate, payment, supplier, "From bill photo"))
        saved += 1
    db.commit()
    return {"saved": saved}


@app.route("/delete/<kind>/<int:rid>", methods=["POST"])
@login_required
def delete(kind, rid):
    table = {"collection": "collections", "purchase": "purchases"}.get(kind)
    if table:
        db = get_db()
        db.execute(f"DELETE FROM {table} WHERE id=?", (rid,))
        db.commit()
        flash("Entry deleted")
    return redirect(request.referrer or url_for("dashboard"))


init_db()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)), debug=False)
