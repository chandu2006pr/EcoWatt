import os
import sqlite3
import random
from datetime import datetime, timedelta
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify, g, send_file
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "database.db")

app = Flask(__name__)
app.secret_key = os.environ.get("ECOWATT_SECRET_KEY", "ecowatt-dev-secret-change-in-production")
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('admin', 'user')),
            monthly_goal_kwh REAL DEFAULT 300,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS energy_usage (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            consumption REAL NOT NULL,
            date TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS devices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            device_name TEXT NOT NULL,
            device_type TEXT NOT NULL DEFAULT 'Appliance',
            status TEXT NOT NULL DEFAULT 'online' CHECK(status IN ('online', 'offline')),
            power_watts REAL NOT NULL DEFAULT 100,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            report_name TEXT NOT NULL,
            report_type TEXT NOT NULL DEFAULT 'Monthly Summary',
            generated_date TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            alert_message TEXT NOT NULL,
            alert_type TEXT NOT NULL DEFAULT 'info' CHECK(alert_type IN ('info', 'warning', 'critical')),
            user_id INTEGER,
            is_read INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS contact_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL,
            subject TEXT NOT NULL,
            message TEXT NOT NULL,
            is_read INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            admin_id INTEGER,
            action TEXT NOT NULL,
            details TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (admin_id) REFERENCES users(id) ON DELETE SET NULL
        );
        """
    )
    db.commit()

    # Seed only if empty
    existing = db.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
    if existing == 0:
        seed_data(db)
    db.close()


def seed_data(db):
    users = [
        ("Admin User", "admin@ecowatt.io", generate_password_hash("Admin@123"), "admin", 400),
        ("Priya Sharma", "priya@example.com", generate_password_hash("User@123"), "user", 320),
        ("Rahul Verma", "rahul@example.com", generate_password_hash("User@123"), "user", 280),
        ("Sarah Chen", "sarah@example.com", generate_password_hash("User@123"), "user", 350),
    ]
    cur = db.cursor()
    cur.executemany(
        "INSERT INTO users (full_name, email, password_hash, role, monthly_goal_kwh) VALUES (?, ?, ?, ?, ?)",
        users,
    )
    db.commit()

    user_ids = [row["id"] for row in cur.execute("SELECT id FROM users WHERE role = 'user'").fetchall()]

    device_templates = [
        ("Living Room AC", "Air Conditioner", 1500),
        ("Refrigerator", "Kitchen Appliance", 200),
        ("Washing Machine", "Laundry", 500),
        ("Smart TV", "Entertainment", 120),
        ("Water Heater", "Utility", 2000),
        ("LED Lighting", "Lighting", 60),
    ]

    for uid in user_ids:
        # Devices
        for name, dtype, watts in device_templates:
            status = "online" if random.random() > 0.2 else "offline"
            cur.execute(
                "INSERT INTO devices (user_id, device_name, device_type, status, power_watts) VALUES (?, ?, ?, ?, ?)",
                (uid, name, dtype, status, watts),
            )

        # 60 days of energy usage history
        today = datetime.now()
        for i in range(60, 0, -1):
            date = (today - timedelta(days=i)).strftime("%Y-%m-%d")
            base = random.uniform(7.5, 14.5)
            # weekend bump
            if (today - timedelta(days=i)).weekday() >= 5:
                base *= 1.15
            cur.execute(
                "INSERT INTO energy_usage (user_id, consumption, date) VALUES (?, ?, ?)",
                (uid, round(base, 2), date),
            )

        # Reports
        cur.execute(
            "INSERT INTO reports (user_id, report_name, report_type, generated_date) VALUES (?, ?, ?, ?)",
            (uid, f"Monthly Report - {today.strftime('%B %Y')}", "Monthly Summary", today.strftime("%Y-%m-%d")),
        )

    # Alerts
    alerts = [
        (None, "Scheduled maintenance on energy servers this weekend.", "info"),
        (None, "New energy-saving tips available in your dashboard.", "info"),
        (user_ids[0] if user_ids else None, "High energy usage detected during evening hours.", "warning"),
        (user_ids[1] if len(user_ids) > 1 else None, "Air conditioner is consuming 40% more than average.", "critical"),
    ]
    cur.executemany(
        "INSERT INTO alerts (user_id, alert_message, alert_type) VALUES (?, ?, ?)",
        alerts,
    )
    db.commit()


# ---------------------------------------------------------------------------
# Auth decorators
# ---------------------------------------------------------------------------

def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        if session.get("role") != "admin":
            return render_template("errors/403.html"), 403
        return f(*args, **kwargs)
    return wrapper


def current_user():
    if "user_id" not in session:
        return None
    db = get_db()
    return db.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()


@app.context_processor
def inject_user():
    return {"current_user": current_user()}


# ---------------------------------------------------------------------------
# Public pages
# ---------------------------------------------------------------------------

@app.route("/")
def home():
    db = get_db()
    stats = {
        "users": db.execute("SELECT COUNT(*) AS c FROM users WHERE role = 'user'").fetchone()["c"],
        "devices": db.execute("SELECT COUNT(*) AS c FROM devices").fetchone()["c"],
        "energy_saved": 48250,
        "efficiency": 94,
    }
    return render_template("home.html", stats=stats)


@app.route("/about")
def about():
    return render_template("about.html")


@app.route("/features")
def features():
    return render_template("features.html")


@app.route("/contact", methods=["GET", "POST"])
def contact():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        subject = request.form.get("subject", "").strip()
        message = request.form.get("message", "").strip()

        if not all([name, email, subject, message]):
            flash("Please fill in all fields.", "danger")
            return redirect(url_for("contact"))

        db = get_db()
        db.execute(
            "INSERT INTO contact_messages (name, email, subject, message) VALUES (?, ?, ?, ?)",
            (name, email, subject, message),
        )
        db.commit()
        flash("Your message has been sent. We'll get back to you shortly.", "success")
        return redirect(url_for("contact"))

    return render_template("contact.html")


# ---------------------------------------------------------------------------
# Auth: single login for both roles, separate signup
# ---------------------------------------------------------------------------

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()

        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Invalid email or password.", "danger")
            return redirect(url_for("login"))

        session.clear()
        session["user_id"] = user["id"]
        session["role"] = user["role"]
        session["full_name"] = user["full_name"]

        if user["role"] == "admin":
            return redirect(url_for("admin_dashboard"))
        return redirect(url_for("dashboard"))

    return render_template("login.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not all([full_name, email, password, confirm_password]):
            flash("Please fill in all fields.", "danger")
            return redirect(url_for("signup"))

        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return redirect(url_for("signup"))

        if len(password) < 8:
            flash("Password must be at least 8 characters.", "danger")
            return redirect(url_for("signup"))

        db = get_db()
        existing = db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if existing:
            flash("An account with this email already exists.", "danger")
            return redirect(url_for("signup"))

        password_hash = generate_password_hash(password)  # scrypt by default in modern Werkzeug
        cur = db.execute(
            "INSERT INTO users (full_name, email, password_hash, role) VALUES (?, ?, ?, 'user')",
            (full_name, email, password_hash),
        )
        db.commit()

        session.clear()
        session["user_id"] = cur.lastrowid
        session["role"] = "user"
        session["full_name"] = full_name

        flash("Account created successfully. Welcome to EcoWatt.", "success")
        return redirect(url_for("dashboard"))

    return render_template("signup.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("home"))


# ---------------------------------------------------------------------------
# User pages
# ---------------------------------------------------------------------------

@app.route("/dashboard")
@login_required
def dashboard():
    if session.get("role") == "admin":
        return redirect(url_for("admin_dashboard"))

    db = get_db()
    uid = session["user_id"]

    today = datetime.now().strftime("%Y-%m-%d")
    week_ago = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
    month_ago = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")

    daily = db.execute(
        "SELECT consumption FROM energy_usage WHERE user_id = ? AND date = ?", (uid, today)
    ).fetchone()
    daily_kwh = daily["consumption"] if daily else round(random.uniform(8, 13), 2)

    weekly_kwh = db.execute(
        "SELECT SUM(consumption) AS total FROM energy_usage WHERE user_id = ? AND date >= ?", (uid, week_ago)
    ).fetchone()["total"] or 0

    monthly_kwh = db.execute(
        "SELECT SUM(consumption) AS total FROM energy_usage WHERE user_id = ? AND date >= ?", (uid, month_ago)
    ).fetchone()["total"] or 0

    rate_per_kwh = 0.14  # $/kWh
    monthly_cost = round(monthly_kwh * rate_per_kwh, 2)

    user = current_user()
    goal = user["monthly_goal_kwh"] or 300
    progress_pct = min(round((monthly_kwh / goal) * 100, 1), 150) if goal else 0
    energy_saved_kwh = max(round(goal - monthly_kwh, 1), 0)
    carbon_footprint_kg = round(monthly_kwh * 0.417, 1)  # avg grid emission factor

    devices = db.execute("SELECT * FROM devices WHERE user_id = ? ORDER BY status DESC", (uid,)).fetchall()

    recent_usage = db.execute(
        "SELECT date, consumption FROM energy_usage WHERE user_id = ? ORDER BY date DESC LIMIT 14", (uid,)
    ).fetchall()
    chart_labels = [r["date"] for r in reversed(recent_usage)]
    chart_values = [r["consumption"] for r in reversed(recent_usage)]

    tips = generate_recommendations(devices, monthly_kwh, goal)

    alerts = db.execute(
        "SELECT * FROM alerts WHERE user_id = ? OR user_id IS NULL ORDER BY created_at DESC LIMIT 5", (uid,)
    ).fetchall()

    return render_template(
        "dashboard.html",
        daily_kwh=daily_kwh,
        weekly_kwh=round(weekly_kwh, 1),
        monthly_kwh=round(monthly_kwh, 1),
        monthly_cost=monthly_cost,
        energy_saved_kwh=energy_saved_kwh,
        carbon_footprint_kg=carbon_footprint_kg,
        goal=goal,
        progress_pct=progress_pct,
        devices=devices,
        chart_labels=chart_labels,
        chart_values=chart_values,
        tips=tips,
        alerts=alerts,
    )


def generate_recommendations(devices, monthly_kwh, goal):
    """Rule-based recommendation engine — deterministic, not a live model."""
    tips = []
    high_power_devices = [d for d in devices if d["power_watts"] >= 1000 and d["status"] == "online"]
    for d in high_power_devices:
        tips.append(f"Your {d['device_name']} is a high-draw device — consider a programmable schedule to cut peak usage.")

    if monthly_kwh > goal:
        overage_pct = round(((monthly_kwh - goal) / goal) * 100, 1)
        tips.append(f"You're tracking {overage_pct}% over your monthly goal. Shifting laundry and AC use off-peak can help close the gap.")
    else:
        tips.append("You're on pace to hit your monthly goal — nice work.")

    tips.append("Switching remaining incandescent or CFL bulbs to LED typically cuts lighting draw by 75%.")
    tips.append("High energy usage is common during evening hours (6–10 PM) — staggering appliance use reduces peak load.")
    return tips[:5]


@app.route("/analytics")
@login_required
def analytics():
    db = get_db()
    uid = session["user_id"]

    rows = db.execute(
        "SELECT date, consumption FROM energy_usage WHERE user_id = ? ORDER BY date ASC", (uid,)
    ).fetchall()

    labels = [r["date"] for r in rows]
    values = [r["consumption"] for r in rows]

    avg_daily = round(sum(values) / len(values), 2) if values else 0
    peak_day = max(rows, key=lambda r: r["consumption"]) if rows else None
    lowest_day = min(rows, key=lambda r: r["consumption"]) if rows else None

    # Weekly aggregation for bar chart
    weekly_totals = {}
    for r in rows:
        d = datetime.strptime(r["date"], "%Y-%m-%d")
        week_key = f"Week {d.isocalendar()[1]}"
        weekly_totals[week_key] = weekly_totals.get(week_key, 0) + r["consumption"]
    weekly_labels = list(weekly_totals.keys())[-8:]
    weekly_values = [round(weekly_totals[k], 1) for k in weekly_labels]

    return render_template(
        "analytics.html",
        labels=labels,
        values=values,
        avg_daily=avg_daily,
        peak_day=peak_day,
        lowest_day=lowest_day,
        weekly_labels=weekly_labels,
        weekly_values=weekly_values,
    )


@app.route("/bill-predictor", methods=["GET", "POST"])
@login_required
def bill_predictor():
    db = get_db()
    uid = session["user_id"]
    rate_per_kwh = 0.14

    month_ago = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
    rows = db.execute(
        "SELECT consumption FROM energy_usage WHERE user_id = ? AND date >= ? ORDER BY date ASC", (uid, month_ago)
    ).fetchall()
    values = [r["consumption"] for r in rows]

    predicted_kwh = None
    predicted_cost = None
    trend = "stable"

    if len(values) >= 7:
        # Simple linear trend on last 30 days, projected forward 30 days
        n = len(values)
        x_mean = (n - 1) / 2
        y_mean = sum(values) / n
        numerator = sum((i - x_mean) * (v - y_mean) for i, v in enumerate(values))
        denominator = sum((i - x_mean) ** 2 for i in range(n)) or 1
        slope = numerator / denominator
        intercept = y_mean - slope * x_mean

        projected_daily = [intercept + slope * (n + i) for i in range(30)]
        projected_daily = [max(v, 0) for v in projected_daily]
        predicted_kwh = round(sum(projected_daily), 1)
        predicted_cost = round(predicted_kwh * rate_per_kwh, 2)

        if slope > 0.05:
            trend = "rising"
        elif slope < -0.05:
            trend = "falling"

    return render_template(
        "bill_predictor.html",
        predicted_kwh=predicted_kwh,
        predicted_cost=predicted_cost,
        trend=trend,
        rate_per_kwh=rate_per_kwh,
        history_count=len(values),
    )


@app.route("/devices")
@login_required
def devices():
    db = get_db()
    uid = session["user_id"]
    device_list = db.execute("SELECT * FROM devices WHERE user_id = ? ORDER BY device_name", (uid,)).fetchall()
    return render_template("devices.html", devices=device_list)


@app.route("/devices/toggle/<int:device_id>", methods=["POST"])
@login_required
def toggle_device(device_id):
    db = get_db()
    uid = session["user_id"]
    device = db.execute("SELECT * FROM devices WHERE id = ? AND user_id = ?", (device_id, uid)).fetchone()
    if device is None:
        return jsonify({"error": "Device not found"}), 404

    new_status = "offline" if device["status"] == "online" else "online"
    db.execute("UPDATE devices SET status = ? WHERE id = ?", (new_status, device_id))
    db.commit()
    return jsonify({"id": device_id, "status": new_status})


@app.route("/reports")
@login_required
def reports():
    db = get_db()
    uid = session["user_id"]
    report_list = db.execute(
        "SELECT * FROM reports WHERE user_id = ? ORDER BY generated_date DESC", (uid,)
    ).fetchall()
    return render_template("reports.html", reports=report_list)


@app.route("/reports/generate", methods=["POST"])
@login_required
def generate_report():
    db = get_db()
    uid = session["user_id"]
    report_type = request.form.get("report_type", "Monthly Summary")
    name = f"{report_type} - {datetime.now().strftime('%B %d, %Y')}"
    db.execute(
        "INSERT INTO reports (user_id, report_name, report_type) VALUES (?, ?, ?)",
        (uid, name, report_type),
    )
    db.commit()
    flash("Report generated successfully.", "success")
    return redirect(url_for("reports"))


@app.route("/reports/download/<int:report_id>")
@login_required
def download_report(report_id):
    db = get_db()
    uid = session["user_id"]
    report = db.execute("SELECT * FROM reports WHERE id = ? AND user_id = ?", (report_id, uid)).fetchone()
    if report is None:
        return render_template("errors/404.html"), 404

    content = (
        f"EcoWatt Energy Report\n"
        f"======================\n\n"
        f"Report: {report['report_name']}\n"
        f"Type: {report['report_type']}\n"
        f"Generated: {report['generated_date']}\n\n"
        f"This is a plain-text export. PDF export can be wired to a rendering service.\n"
    )
    out_path = f"/tmp/report_{report_id}.txt"
    with open(out_path, "w") as f:
        f.write(content)
    return send_file(out_path, as_attachment=True, download_name=f"{report['report_name']}.txt")


@app.route("/energy-tips")
@login_required
def energy_tips():
    db = get_db()
    uid = session["user_id"]
    devices_list = db.execute("SELECT * FROM devices WHERE user_id = ?", (uid,)).fetchall()
    month_ago = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
    monthly_kwh = db.execute(
        "SELECT SUM(consumption) AS total FROM energy_usage WHERE user_id = ? AND date >= ?", (uid, month_ago)
    ).fetchone()["total"] or 0
    user = current_user()
    tips = generate_recommendations(devices_list, monthly_kwh, user["monthly_goal_kwh"] or 300)
    return render_template("energy_tips.html", tips=tips)


@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    db = get_db()
    uid = session["user_id"]

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        monthly_goal = request.form.get("monthly_goal_kwh", "").strip()
        new_password = request.form.get("new_password", "").strip()

        if full_name:
            db.execute("UPDATE users SET full_name = ? WHERE id = ?", (full_name, uid))
            session["full_name"] = full_name

        if monthly_goal:
            try:
                db.execute("UPDATE users SET monthly_goal_kwh = ? WHERE id = ?", (float(monthly_goal), uid))
            except ValueError:
                flash("Monthly goal must be a number.", "danger")

        if new_password:
            if len(new_password) < 8:
                flash("New password must be at least 8 characters.", "danger")
            else:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(new_password), uid),
                )

        db.commit()
        flash("Profile updated.", "success")
        return redirect(url_for("profile"))

    user = current_user()
    return render_template("profile.html", user=user)


# ---------------------------------------------------------------------------
# Admin pages
# ---------------------------------------------------------------------------

@app.route("/admin")
@admin_required
def admin_dashboard():
    db = get_db()
    total_users = db.execute("SELECT COUNT(*) AS c FROM users WHERE role = 'user'").fetchone()["c"]
    total_devices = db.execute("SELECT COUNT(*) AS c FROM devices").fetchone()["c"]
    total_energy = db.execute("SELECT SUM(consumption) AS s FROM energy_usage").fetchone()["s"] or 0
    active_alerts = db.execute("SELECT COUNT(*) AS c FROM alerts WHERE is_read = 0").fetchone()["c"]

    top_consumers = db.execute(
        """
        SELECT u.full_name, u.email, SUM(e.consumption) AS total
        FROM users u JOIN energy_usage e ON u.id = e.user_id
        WHERE u.role = 'user'
        GROUP BY u.id ORDER BY total DESC LIMIT 5
        """
    ).fetchall()

    recent_activity = db.execute(
        "SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT 8"
    ).fetchall()

    return render_template(
        "admin/dashboard.html",
        total_users=total_users,
        total_devices=total_devices,
        total_energy=round(total_energy, 1),
        monthly_savings=round(total_energy * 0.14 * 0.12, 2),
        active_alerts=active_alerts,
        top_consumers=top_consumers,
        recent_activity=recent_activity,
    )


@app.route("/admin/users")
@admin_required
def admin_users():
    db = get_db()
    search = request.args.get("q", "").strip()
    if search:
        users = db.execute(
            "SELECT * FROM users WHERE full_name LIKE ? OR email LIKE ? ORDER BY created_at DESC",
            (f"%{search}%", f"%{search}%"),
        ).fetchall()
    else:
        users = db.execute("SELECT * FROM users ORDER BY created_at DESC").fetchall()
    return render_template("admin/users.html", users=users, search=search)


@app.route("/admin/users/add", methods=["POST"])
@admin_required
def admin_add_user():
    db = get_db()
    full_name = request.form.get("full_name", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    role = request.form.get("role", "user")

    if not all([full_name, email, password]) or role not in ("user", "admin"):
        flash("Invalid user data.", "danger")
        return redirect(url_for("admin_users"))

    existing = db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
    if existing:
        flash("Email already exists.", "danger")
        return redirect(url_for("admin_users"))

    db.execute(
        "INSERT INTO users (full_name, email, password_hash, role) VALUES (?, ?, ?, ?)",
        (full_name, email, generate_password_hash(password), role),
    )
    db.execute(
        "INSERT INTO audit_logs (admin_id, action, details) VALUES (?, ?, ?)",
        (session["user_id"], "CREATE_USER", f"Created user {email}"),
    )
    db.commit()
    flash("User created.", "success")
    return redirect(url_for("admin_users"))


@app.route("/admin/users/edit/<int:user_id>", methods=["POST"])
@admin_required
def admin_edit_user(user_id):
    db = get_db()
    full_name = request.form.get("full_name", "").strip()
    role = request.form.get("role", "user")

    db.execute("UPDATE users SET full_name = ?, role = ? WHERE id = ?", (full_name, role, user_id))
    db.execute(
        "INSERT INTO audit_logs (admin_id, action, details) VALUES (?, ?, ?)",
        (session["user_id"], "EDIT_USER", f"Edited user id {user_id}"),
    )
    db.commit()
    flash("User updated.", "success")
    return redirect(url_for("admin_users"))


@app.route("/admin/users/delete/<int:user_id>", methods=["POST"])
@admin_required
def admin_delete_user(user_id):
    db = get_db()
    if user_id == session["user_id"]:
        flash("You cannot delete your own account.", "danger")
        return redirect(url_for("admin_users"))

    db.execute("DELETE FROM users WHERE id = ?", (user_id,))
    db.execute(
        "INSERT INTO audit_logs (admin_id, action, details) VALUES (?, ?, ?)",
        (session["user_id"], "DELETE_USER", f"Deleted user id {user_id}"),
    )
    db.commit()
    flash("User deleted.", "success")
    return redirect(url_for("admin_users"))


@app.route("/admin/devices")
@admin_required
def admin_devices():
    db = get_db()
    device_list = db.execute(
        """
        SELECT d.*, u.full_name, u.email FROM devices d
        JOIN users u ON d.user_id = u.id
        ORDER BY d.status DESC
        """
    ).fetchall()
    return render_template("admin/devices.html", devices=device_list)


@app.route("/admin/energy")
@admin_required
def admin_energy():
    db = get_db()
    daily_totals = db.execute(
        """
        SELECT date, SUM(consumption) AS total FROM energy_usage
        GROUP BY date ORDER BY date DESC LIMIT 30
        """
    ).fetchall()
    labels = [r["date"] for r in reversed(daily_totals)]
    values = [round(r["total"], 1) for r in reversed(daily_totals)]

    by_user = db.execute(
        """
        SELECT u.full_name, SUM(e.consumption) AS total
        FROM energy_usage e JOIN users u ON e.user_id = u.id
        GROUP BY u.id ORDER BY total DESC
        """
    ).fetchall()

    return render_template("admin/energy.html", labels=labels, values=values, by_user=by_user)


@app.route("/admin/reports")
@admin_required
def admin_reports():
    db = get_db()
    report_list = db.execute(
        """
        SELECT r.*, u.full_name, u.email FROM reports r
        JOIN users u ON r.user_id = u.id
        ORDER BY r.generated_date DESC
        """
    ).fetchall()
    return render_template("admin/reports.html", reports=report_list)


@app.route("/admin/alerts")
@admin_required
def admin_alerts():
    db = get_db()
    alert_list = db.execute(
        """
        SELECT a.*, u.full_name FROM alerts a
        LEFT JOIN users u ON a.user_id = u.id
        ORDER BY a.created_at DESC
        """
    ).fetchall()
    return render_template("admin/alerts.html", alerts=alert_list)


@app.route("/admin/alerts/add", methods=["POST"])
@admin_required
def admin_add_alert():
    db = get_db()
    message = request.form.get("alert_message", "").strip()
    alert_type = request.form.get("alert_type", "info")
    if message:
        db.execute(
            "INSERT INTO alerts (alert_message, alert_type) VALUES (?, ?)",
            (message, alert_type),
        )
        db.commit()
        flash("Alert broadcast to all users.", "success")
    return redirect(url_for("admin_alerts"))


@app.route("/admin/alerts/resolve/<int:alert_id>", methods=["POST"])
@admin_required
def admin_resolve_alert(alert_id):
    db = get_db()
    db.execute("UPDATE alerts SET is_read = 1 WHERE id = ?", (alert_id,))
    db.commit()
    return redirect(url_for("admin_alerts"))


@app.route("/admin/messages")
@admin_required
def admin_messages():
    db = get_db()
    messages = db.execute("SELECT * FROM contact_messages ORDER BY created_at DESC").fetchall()
    return render_template("admin/messages.html", messages=messages)


@app.route("/admin/messages/read/<int:msg_id>", methods=["POST"])
@admin_required
def admin_mark_read(msg_id):
    db = get_db()
    db.execute("UPDATE contact_messages SET is_read = 1 WHERE id = ?", (msg_id,))
    db.commit()
    return redirect(url_for("admin_messages"))


@app.route("/admin/messages/delete/<int:msg_id>", methods=["POST"])
@admin_required
def admin_delete_message(msg_id):
    db = get_db()
    db.execute("DELETE FROM contact_messages WHERE id = ?", (msg_id,))
    db.commit()
    flash("Message deleted.", "success")
    return redirect(url_for("admin_messages"))


@app.route("/admin/settings", methods=["GET", "POST"])
@admin_required
def admin_settings():
    if request.method == "POST":
        flash("Settings saved.", "success")
        return redirect(url_for("admin_settings"))
    return render_template("admin/settings.html")


# ---------------------------------------------------------------------------
# Error handlers
# ---------------------------------------------------------------------------

@app.errorhandler(403)
def forbidden(e):
    return render_template("errors/403.html"), 403


@app.errorhandler(404)
def not_found(e):
    return render_template("errors/404.html"), 404


@app.errorhandler(500)
def server_error(e):
    return render_template("errors/500.html"), 500


if __name__ == "__main__":
    init_db()
    app.run(debug=True, host="0.0.0.0", port=5000)
