
from flask import Flask, render_template, request, redirect, url_for, session, Response, send_file
import csv
import io
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.units import mm
from werkzeug.security import generate_password_hash, check_password_hash
from model import JobClassifier
import sqlite3
from datetime import datetime, timedelta
from functools import wraps

app = Flask(__name__)
app.secret_key = "jobshield_ai_secret_key"
app.permanent_session_lifetime = timedelta(days=7)

ADMIN_EMAIL = "admin@jobshield.local"
ADMIN_PASSWORD = "Admin@12345"


# ---------------- DATABASE ----------------

def get_db():
    return sqlite3.connect("jobs.db")


def init_db():
    conn = get_db()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role TEXT DEFAULT 'user'
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT,
            company TEXT,
            result TEXT,
            risk_score INTEGER,
            date TEXT,
            user_id INTEGER
        )
    """)

    user_columns = conn.execute("PRAGMA table_info(users)").fetchall()

    if "role" not in [column[1] for column in user_columns]:
        conn.execute("ALTER TABLE users ADD COLUMN role TEXT DEFAULT 'user'")

    history_columns = conn.execute("PRAGMA table_info(history)").fetchall()

    if "user_id" not in [column[1] for column in history_columns]:
        conn.execute("ALTER TABLE history ADD COLUMN user_id INTEGER")

    admin = conn.execute(
        "SELECT id FROM users WHERE email = ?", (ADMIN_EMAIL,)
    ).fetchone()

    if not admin:
        conn.execute("""
            INSERT INTO users (username, email, password, role)
            VALUES (?, ?, ?, ?)
        """, (
            "Admin",
            ADMIN_EMAIL,
            generate_password_hash(ADMIN_PASSWORD),
            "admin"
        ))

    conn.commit()
    conn.close()


init_db()


# ---------------- LOGIN PROTECTION ----------------

def login_required(route_function):
    @wraps(route_function)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return route_function(*args, **kwargs)
    return wrapper


# ---------------- ADMIN PROTECTION ----------------

def admin_required(route_function):
    @wraps(route_function)
    def wrapper(*args, **kwargs):
        if not session.get("is_admin"):
            return redirect(url_for("admin_login"))
        return route_function(*args, **kwargs)
    return wrapper


# ---------------- AI MODEL ----------------

ai_model = JobClassifier()
ai_model.train()


# ---------------- HOME ----------------

@app.route("/")
def home():
    return render_template(
        "index.html",
        username=session.get("username"),
        logged_in=("user_id" in session)
    )


# ---------------- DETECT JOB ----------------

@app.route("/detect")
@login_required
def detect():
    return render_template("detect.html")


# ---------------- PREDICT JOB ----------------

@app.route("/predict", methods=["POST"])
@login_required
def predict():

    title = request.form.get("title", "")
    company = request.form.get("company", "")
    location = request.form.get("location", "")
    salary = request.form.get("salary", "")
    website = request.form.get("website", "")
    description = request.form.get("description", "")

    job_text = (
        title + " " + company + " " + location + " " +
        salary + " " + website + " " + description
    )

    prediction = ai_model.predict(job_text)

    result = prediction["result"]
    risk_score = prediction["risk_score"]

    conn = get_db()

    conn.execute("""
        INSERT INTO history
        (title, company, result, risk_score, date, user_id)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (
        title,
        company,
        result,
        risk_score,
        datetime.now().strftime("%d-%m-%Y %H:%M"),
        session["user_id"]
    ))

    conn.commit()
    conn.close()

    return render_template(
        "result.html",
        result=result,
        risk_score=risk_score,
        reasons=prediction["reasons"],
        title=title,
        company=company,
        location=location,
        salary=salary,
        website=website
    )


# ---------------- CHATBOT ----------------

@app.route("/chatbot")
@login_required
def chatbot():
    return render_template("chatbot.html")


# ---------------- USER HISTORY ----------------

@app.route("/history")
@login_required
def history():

    conn = get_db()

    records = conn.execute("""
        SELECT * FROM history
        WHERE user_id = ?
        ORDER BY id DESC
    """, (session["user_id"],)).fetchall()

    conn.close()

    return render_template("history.html", history=records)


# ---------------- USER DASHBOARD ----------------

@app.route("/dashboard")
@login_required
def dashboard():

    conn = get_db()
    user_id = session["user_id"]

    total = conn.execute("""
        SELECT COUNT(*) FROM history WHERE user_id = ?
    """, (user_id,)).fetchone()[0]

    fake = conn.execute("""
        SELECT COUNT(*) FROM history
        WHERE result = 'Fake Job' AND user_id = ?
    """, (user_id,)).fetchone()[0]

    genuine = conn.execute("""
        SELECT COUNT(*) FROM history
        WHERE result = 'Genuine Job' AND user_id = ?
    """, (user_id,)).fetchone()[0]

    average = conn.execute("""
        SELECT AVG(risk_score) FROM history WHERE user_id = ?
    """, (user_id,)).fetchone()[0]

    conn.close()

    return render_template(
        "dashboard.html",
        total=total,
        fake=fake,
        genuine=genuine,
        average=round(average or 0)
    )


# ---------------- SIGNUP ----------------

@app.route("/signup", methods=["GET", "POST"])
def signup():

    if request.method == "POST":

        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        if not username or not email or not password:
            return "Please fill all fields."

        if len(password) < 6:
            return "Password must contain at least 6 characters."

        hashed_password = generate_password_hash(password)
        conn = get_db()

        try:
            conn.execute("""
                INSERT INTO users (username, email, password, role)
                VALUES (?, ?, ?, 'user')
            """, (username, email, hashed_password))

            conn.commit()
            conn.close()
            return redirect(url_for("login"))

        except sqlite3.IntegrityError:
            conn.close()
            return "Email already registered."

    return render_template("signup.html")


# ---------------- USER LOGIN ----------------

@app.route("/login", methods=["GET", "POST"])
def login():

    if "user_id" in session:
        return redirect(url_for("home"))

    if session.get("is_admin"):
        return redirect(url_for("admin_dashboard"))

    if request.method == "POST":

        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        conn = get_db()

        user = conn.execute("""
            SELECT * FROM users WHERE email = ?
        """, (email,)).fetchone()

        conn.close()

        if user and check_password_hash(user[3], password):

            session.clear()
            session.permanent = True

            if user[4] == "admin":
                session["is_admin"] = True
                session["username"] = user[1]
                return redirect(url_for("admin_dashboard"))

            session["user_id"] = user[0]
            session["username"] = user[1]

            return redirect(url_for("home"))

        return "Invalid email or password."

    response = app.make_response(render_template("login.html"))
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"

    return response


# ---------------- ADMIN LOGIN ----------------

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():

    if request.method == "POST":

        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        conn = get_db()

        admin = conn.execute("""
            SELECT * FROM users
            WHERE email = ? AND role = 'admin'
        """, (email,)).fetchone()

        conn.close()

        if admin and check_password_hash(admin[3], password):

            session.clear()
            session.permanent = True
            session["is_admin"] = True
            session["username"] = admin[1]

            return redirect(url_for("admin_dashboard"))

        return "Invalid admin email or password."

    return render_template("admin_login.html")


# ---------------- ADMIN DASHBOARD ----------------

@app.route("/admin")
@admin_required
def admin_dashboard():

    conn = get_db()

    total_users = conn.execute("""
        SELECT COUNT(*) FROM users WHERE role = 'user'
    """).fetchone()[0]

    total_jobs = conn.execute("""
        SELECT COUNT(*) FROM history
    """).fetchone()[0]

    fake_jobs = conn.execute("""
        SELECT COUNT(*) FROM history WHERE result = 'Fake Job'
    """).fetchone()[0]

    genuine_jobs = conn.execute("""
        SELECT COUNT(*) FROM history WHERE result = 'Genuine Job'
    """).fetchone()[0]

    records = conn.execute("""
        SELECT history.id, users.username, history.title,
               history.company, history.result,
               history.risk_score, history.date
        FROM history
        LEFT JOIN users ON history.user_id = users.id
        ORDER BY history.id DESC
    """).fetchall()

    conn.close()

    return render_template(
        "admin.html",
        total_users=total_users,
        total_jobs=total_jobs,
        fake_jobs=fake_jobs,
        genuine_jobs=genuine_jobs,
        records=records
    )


# ---------------- DOWNLOAD CSV REPORT ----------------

@app.route("/admin/export-csv")
@admin_required
def export_csv():

    conn = get_db()

    records = conn.execute("""
        SELECT history.id, users.username, history.title,
               history.company, history.result,
               history.risk_score, history.date
        FROM history
        LEFT JOIN users ON history.user_id = users.id
        ORDER BY history.id DESC
    """).fetchall()

    conn.close()

    output = io.StringIO()
    writer = csv.writer(output)

    writer.writerow([
        "ID", "Username", "Job Title", "Company",
        "Prediction", "Risk Score", "Date"
    ])

    writer.writerows(records)

    csv_data = "\ufeff" + output.getvalue()

    return Response(
        csv_data,
        mimetype="text/csv",
        headers={
            "Content-Disposition":
            "attachment; filename=JobShield_Detection_Report.csv"
        }
    )


# ---------------- DOWNLOAD PDF REPORT ----------------

@app.route("/admin/export-pdf")
@admin_required
def export_pdf():

    conn = get_db()

    records = conn.execute("""
        SELECT history.id, users.username, history.title,
               history.company, history.result,
               history.risk_score, history.date
        FROM history
        LEFT JOIN users ON history.user_id = users.id
        ORDER BY history.id DESC
    """).fetchall()

    conn.close()

    pdf_buffer = io.BytesIO()

    document = SimpleDocTemplate(
        pdf_buffer,
        pagesize=landscape(A4),
        rightMargin=12 * mm,
        leftMargin=12 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "ReportTitle",
        parent=styles["Title"],
        alignment=TA_CENTER,
        textColor=colors.HexColor("#087ea4"),
        fontSize=20,
        spaceAfter=15
    )

    cell_style = ParagraphStyle(
        "CellStyle",
        parent=styles["Normal"],
        fontSize=8,
        leading=10
    )

    elements = []

    elements.append(Paragraph("JobShield AI", title_style))
    elements.append(
        Paragraph("Job Detection Report", styles["Heading2"])
    )
    elements.append(
        Paragraph(
            "Generated on: " + datetime.now().strftime("%d-%m-%Y %H:%M"),
            styles["Normal"]
        )
    )
    elements.append(Spacer(1, 12))

    table_data = [[
        "ID",
        "Username",
        "Job Title",
        "Company",
        "Prediction",
        "Risk Score",
        "Date"
    ]]

    for record in records:
        table_data.append([
            Paragraph(str(value if value is not None else ""), cell_style)
            for value in record
        ])

    if len(table_data) == 1:
        table_data.append(["No records available", "", "", "", "", "", ""])

    report_table = Table(
        table_data,
        colWidths=[
            12 * mm,
            30 * mm,
            40 * mm,
            40 * mm,
            35 * mm,
            22 * mm,
            35 * mm
        ],
        repeatRows=1
    )

    report_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#14233d")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 0), (-1, 0), "CENTER"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [
            colors.white,
            colors.HexColor("#eaf2f8")
        ])
    ]))

    elements.append(report_table)

    document.build(elements)

    pdf_buffer.seek(0)

    return send_file(
        pdf_buffer,
        as_attachment=True,
        download_name="JobShield_Detection_Report.pdf",
        mimetype="application/pdf"
    )


# ---------------- DELETE USER ----------------

@app.route("/admin/delete-user/<int:user_id>", methods=["POST"])
@admin_required
def delete_user(user_id):

    conn = get_db()

    user = conn.execute("""
        SELECT id, role FROM users WHERE id = ?
    """, (user_id,)).fetchone()

    if user and user[1] == "user":

        conn.execute("""
            DELETE FROM history WHERE user_id = ?
        """, (user_id,))

        conn.execute("""
            DELETE FROM users WHERE id = ?
        """, (user_id,))

        conn.commit()

    conn.close()
    return redirect(url_for("admin_users"))


# ---------------- ADMIN USERS MANAGEMENT ----------------

@app.route("/admin/users")
@admin_required
def admin_users():

    search = request.args.get("search", "").strip()
    conn = get_db()

    users = conn.execute("""
        SELECT id, username, email, NULL
        FROM users
        WHERE role = 'user'
        AND (username LIKE ? OR email LIKE ?)
        ORDER BY id DESC
    """, (f"%{search}%", f"%{search}%")).fetchall()

    total_users = len(users)
    conn.close()

    return render_template(
        "users.html",
        users=users,
        total_users=total_users,
        search=search
    )


# ---------------- ADMIN DETECTION RECORDS ----------------

@app.route("/admin/records")
@admin_required
def admin_records():

    search = request.args.get("search", "").strip()
    conn = get_db()

    records = conn.execute("""
        SELECT history.id, users.username, history.title,
               history.company, history.result,
               history.risk_score, history.date
        FROM history
        LEFT JOIN users ON history.user_id = users.id
        WHERE history.title LIKE ? OR history.company LIKE ?
        ORDER BY history.id DESC
    """, (f"%{search}%", f"%{search}%")).fetchall()

    total_records = len(records)
    conn.close()

    return render_template(
        "admin_records.html",
        records=records,
        total_records=total_records,
        search=search
    )


# ---------------- DELETE DETECTION RECORD ----------------

@app.route("/admin/delete-record/<int:record_id>", methods=["POST"])
@admin_required
def delete_record(record_id):

    conn = get_db()

    conn.execute("""
        DELETE FROM history WHERE id = ?
    """, (record_id,))

    conn.commit()
    conn.close()

    return redirect(url_for("admin_records"))


# ---------------- ADMIN LOGOUT ----------------

@app.route("/admin/logout")
@admin_required
def admin_logout():
    session.clear()
    return redirect(url_for("admin_login"))


# ---------------- USER LOGOUT ----------------

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------------- RUN APPLICATION ----------------

if __name__ == "__main__":
    app.run(debug=True)
