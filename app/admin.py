import re
import time
from datetime import date, timedelta
from functools import wraps

from flask import (Blueprint, abort, flash, redirect, render_template,
                   request, session, url_for)
from mysql.connector import errors
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db
from .slots import _label as time_label

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

# Basic protection against password guessing: after 5 wrong tries from the
# same address, login is blocked for 5 minutes. (Kept in memory, so it
# resets when the server restarts.)
FAILED = {}
MAX_FAILS = 5
WINDOW_SECONDS = 300


def _too_many_failures(ip):
    now = time.time()
    FAILED[ip] = [t for t in FAILED.get(ip, []) if now - t < WINDOW_SECONDS]
    return len(FAILED[ip]) >= MAX_FAILS


def admin_required(view):
    """Only logged-in administrators may open the page."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if session.get("role") != "admin":
            flash("Please log in as an administrator to continue.", "warning")
            return redirect(url_for("admin.login"))
        return view(*args, **kwargs)
    return wrapped


@admin_bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        ip = request.remote_addr or "unknown"
        if _too_many_failures(ip):
            flash("Too many failed attempts. Please try again in 5 minutes.",
                  "danger")
            return render_template("admin_login.html")

        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        cur = get_db().cursor(dictionary=True)
        cur.execute("SELECT id, name, password_hash FROM admins "
                    "WHERE email = %s", (email,))
        admin = cur.fetchone()
        cur.close()

        if admin and check_password_hash(admin["password_hash"], password):
            FAILED.pop(ip, None)
            session.clear()
            session.permanent = True
            session["user_id"] = admin["id"]
            session["name"] = admin["name"]
            session["role"] = "admin"
            flash(f"Welcome, {admin['name']}!", "success")
            return redirect(url_for("admin.dashboard"))

        FAILED.setdefault(ip, []).append(time.time())
        flash("Incorrect email or password.", "danger")

    return render_template("admin_login.html")


@admin_bp.route("/dashboard")
@admin_required
def dashboard():
    cur = get_db().cursor(dictionary=True)
    cur.execute(
        "SELECT "
        "(SELECT COUNT(*) FROM patients) AS patients, "
        "(SELECT COUNT(*) FROM doctors WHERE is_active = 1) AS doctors, "
        "(SELECT COUNT(*) FROM departments) AS departments, "
        "(SELECT COUNT(*) FROM appointments WHERE appointment_date = %s "
        " AND status NOT IN ('cancelled', 'rejected')) AS today_count, "
        "(SELECT COUNT(*) FROM appointments WHERE status = 'pending' "
        " AND appointment_date >= %s) AS pending_count, "
        "(SELECT COUNT(*) FROM appointments) AS total",
        (date.today(), date.today()))
    stats = cur.fetchone()
    cur.close()
    return render_template("admin_dashboard.html", s=stats, today=date.today())

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _departments():
    cur = get_db().cursor(dictionary=True)
    cur.execute("SELECT id, name FROM departments ORDER BY name")
    rows = cur.fetchall()
    cur.close()
    return rows


def _read_doctor_form(f):
    """Read and check the doctor form. Returns (values, list_of_problems)."""
    v = {"name": f.get("name", "").strip(),
         "email": f.get("email", "").strip().lower(),
         "specialization": f.get("specialization", "").strip(),
         "qualification": f.get("qualification", "").strip(),
         "bio": f.get("bio", "").strip(),
         "department_id": None, "experience_years": None,
         "consultation_fee": None}
    problems = []
    try:
        v["department_id"] = int(f.get("department_id", ""))
        v["experience_years"] = int(f.get("experience_years", ""))
        v["consultation_fee"] = int(f.get("consultation_fee", ""))
    except ValueError:
        problems.append("Department, experience and fee are required "
                        "(experience and fee must be whole numbers).")

    if not 2 <= len(v["name"]) <= 100:
        problems.append("Please enter the doctor's full name.")
    if not EMAIL_RE.match(v["email"]):
        problems.append("Please enter a valid email address.")
    if not 2 <= len(v["specialization"]) <= 100:
        problems.append("Please enter the specialization.")
    if not 2 <= len(v["qualification"]) <= 150:
        problems.append("Please enter the qualification.")
    if (v["experience_years"] is not None
            and not 0 <= v["experience_years"] <= 70):
        problems.append("Experience must be between 0 and 70 years.")
    if (v["consultation_fee"] is not None
            and not 0 <= v["consultation_fee"] <= 10000):
        problems.append("Consultation fee must be between 0 and 10000.")
    if len(v["bio"]) > 1000:
        problems.append("The description can have at most 1000 characters.")
    return v, problems


@admin_bp.route("/doctors")
@admin_required
def doctors():
    cur = get_db().cursor(dictionary=True)
    cur.execute(
        "SELECT d.id, d.name, d.email, d.specialization, "
        "d.consultation_fee, d.is_active, dep.name AS department "
        "FROM doctors d JOIN departments dep ON dep.id = d.department_id "
        "ORDER BY d.name")
    rows = cur.fetchall()
    cur.close()
    return render_template("admin_doctors.html", doctors=rows)


@admin_bp.route("/doctors/new", methods=["GET", "POST"])
@admin_required
def new_doctor():
    deps = _departments()
    if request.method == "POST":
        v, problems = _read_doctor_form(request.form)
        password = request.form.get("password", "")
        if len(password) < 8:
            problems.append("The starting password must be at least 8 characters.")
        if (v["department_id"] is not None
                and v["department_id"] not in [d["id"] for d in deps]):
            problems.append("Please choose a department.")

        if problems:
            for p in problems:
                flash(p, "danger")
            return render_template("admin_doctor_form.html", d=request.form,
                                   departments=deps, mode="new")

        db = get_db()
        cur = db.cursor()
        try:
            cur.execute(
                "INSERT INTO doctors (department_id, name, email, "
                "password_hash, specialization, qualification, "
                "experience_years, consultation_fee, bio) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (v["department_id"], v["name"], v["email"],
                 generate_password_hash(password), v["specialization"],
                 v["qualification"], v["experience_years"],
                 v["consultation_fee"], v["bio"] or None))
            doctor_id = cur.lastrowid
            if request.form.get("default_hours"):
                for day in range(6):         # Monday to Saturday
                    cur.execute(
                        "INSERT INTO doctor_availability (doctor_id, "
                        "day_of_week, start_time, end_time, slot_minutes) "
                        "VALUES (%s, %s, '09:30:00', '13:00:00', 20)",
                        (doctor_id, day))
            db.commit()
        except errors.IntegrityError:
            db.rollback()
            cur.close()
            flash("A doctor with this email already exists.", "danger")
            return render_template("admin_doctor_form.html", d=request.form,
                                   departments=deps, mode="new")
        cur.close()
        flash(f"{v['name']} has been added.", "success")
        return redirect(url_for("admin.doctors"))

    return render_template("admin_doctor_form.html", d={}, departments=deps,
                           mode="new")


@admin_bp.route("/doctors/<int:doctor_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_doctor(doctor_id):
    db = get_db()
    cur = db.cursor(dictionary=True)
    cur.execute("SELECT id, department_id, name, email, specialization, "
                "qualification, experience_years, consultation_fee, bio "
                "FROM doctors WHERE id = %s", (doctor_id,))
    row = cur.fetchone()
    cur.close()
    if row is None:
        abort(404)

    deps = _departments()
    if request.method == "POST":
        v, problems = _read_doctor_form(request.form)
        new_password = request.form.get("password", "")
        if new_password and len(new_password) < 8:
            problems.append("The new password must be at least 8 characters.")
        if (v["department_id"] is not None
                and v["department_id"] not in [d["id"] for d in deps]):
            problems.append("Please choose a department.")

        if problems:
            for p in problems:
                flash(p, "danger")
            return render_template("admin_doctor_form.html", d=request.form,
                                   departments=deps, mode="edit",
                                   doctor_id=doctor_id)

        sql = ("UPDATE doctors SET department_id = %s, name = %s, "
               "email = %s, specialization = %s, qualification = %s, "
               "experience_years = %s, consultation_fee = %s, bio = %s")
        params = [v["department_id"], v["name"], v["email"],
                  v["specialization"], v["qualification"],
                  v["experience_years"], v["consultation_fee"],
                  v["bio"] or None]
        if new_password:
            sql += ", password_hash = %s"
            params.append(generate_password_hash(new_password))
        sql += " WHERE id = %s"
        params.append(doctor_id)

        cur = db.cursor()
        try:
            cur.execute(sql, params)
            db.commit()
        except errors.IntegrityError:
            db.rollback()
            cur.close()
            flash("Another doctor already uses this email.", "danger")
            return render_template("admin_doctor_form.html", d=request.form,
                                   departments=deps, mode="edit",
                                   doctor_id=doctor_id)
        cur.close()
        flash("Doctor details updated.", "success")
        return redirect(url_for("admin.doctors"))

    row["consultation_fee"] = int(row["consultation_fee"])
    return render_template("admin_doctor_form.html", d=row, departments=deps,
                           mode="edit", doctor_id=doctor_id)


@admin_bp.route("/doctors/<int:doctor_id>/toggle", methods=["POST"])
@admin_required
def toggle_doctor(doctor_id):
    db = get_db()
    cur = db.cursor()
    cur.execute("UPDATE doctors SET is_active = 1 - is_active WHERE id = %s",
                (doctor_id,))
    db.commit()
    cur.close()
    flash("The doctor's status has been changed.", "success")
    return redirect(url_for("admin.doctors"))


@admin_bp.route("/doctors/<int:doctor_id>/delete", methods=["POST"])
@admin_required
def delete_doctor(doctor_id):
    db = get_db()
    cur = db.cursor()
    cur.execute("SELECT COUNT(*) FROM appointments WHERE doctor_id = %s",
                (doctor_id,))
    if cur.fetchone()[0]:
        flash("This doctor has appointment records, so the profile cannot be "
              "deleted (the history must be kept). Deactivate the doctor "
              "instead.", "warning")
    else:
        cur.execute("DELETE FROM doctors WHERE id = %s", (doctor_id,))
        db.commit()
        flash("Doctor profile deleted.", "success")
    cur.close()
    return redirect(url_for("admin.doctors"))

@admin_bp.route("/departments", methods=["GET", "POST"])
@admin_required
def departments():
    db = get_db()

    if request.method == "POST":          # adding a new department
        name = request.form.get("name", "").strip()
        description = request.form.get("description", "").strip()[:255]
        if not 2 <= len(name) <= 100:
            flash("Please enter the department name (2 to 100 characters).",
                  "danger")
        else:
            cur = db.cursor()
            try:
                cur.execute("INSERT INTO departments (name, description) "
                            "VALUES (%s, %s)", (name, description or None))
                db.commit()
                flash(f"Department '{name}' added.", "success")
            except errors.IntegrityError:
                db.rollback()
                flash("A department with this name already exists.", "danger")
            cur.close()
        return redirect(url_for("admin.departments"))

    cur = db.cursor(dictionary=True)
    cur.execute(
        "SELECT dep.id, dep.name, dep.description, "
        "(SELECT COUNT(*) FROM doctors d WHERE d.department_id = dep.id) "
        "AS doctor_count FROM departments dep ORDER BY dep.name")
    rows = cur.fetchall()
    cur.close()
    return render_template("admin_departments.html", departments=rows)


@admin_bp.route("/departments/<int:dep_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_department(dep_id):
    db = get_db()
    cur = db.cursor(dictionary=True)
    cur.execute("SELECT id, name, description FROM departments WHERE id = %s",
                (dep_id,))
    dep = cur.fetchone()
    cur.close()
    if dep is None:
        abort(404)

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        description = request.form.get("description", "").strip()[:255]
        if not 2 <= len(name) <= 100:
            flash("Please enter the department name (2 to 100 characters).",
                  "danger")
            return render_template("admin_department_edit.html", dep=dep,
                                   form=request.form)
        cur = db.cursor()
        try:
            cur.execute("UPDATE departments SET name = %s, description = %s "
                        "WHERE id = %s", (name, description or None, dep_id))
            db.commit()
        except errors.IntegrityError:
            db.rollback()
            cur.close()
            flash("Another department already uses this name.", "danger")
            return render_template("admin_department_edit.html", dep=dep,
                                   form=request.form)
        cur.close()
        flash("Department updated.", "success")
        return redirect(url_for("admin.departments"))

    return render_template("admin_department_edit.html", dep=dep, form=dep)


@admin_bp.route("/departments/<int:dep_id>/delete", methods=["POST"])
@admin_required
def delete_department(dep_id):
    db = get_db()
    cur = db.cursor()
    cur.execute("SELECT COUNT(*) FROM doctors WHERE department_id = %s",
                (dep_id,))
    if cur.fetchone()[0]:
        flash("This department still has doctors. Move or remove them first.",
              "warning")
    else:
        cur.execute("DELETE FROM departments WHERE id = %s", (dep_id,))
        db.commit()
        flash("Department deleted.", "success")
    cur.close()
    return redirect(url_for("admin.departments"))

@admin_bp.route("/patients")
@admin_required
def patients():
    q = request.args.get("q", "").strip()[:100]
    sql = ("SELECT p.id, p.name, p.email, p.mobile, p.created_at, "
           "p.is_active, "
           "(SELECT COUNT(*) FROM appointments a WHERE a.patient_id = p.id) "
           "AS appt_count FROM patients p")
    params = []
    if q:
        sql += (" WHERE p.name LIKE %s OR p.email LIKE %s "
                "OR p.mobile LIKE %s")
        like = f"%{q}%"
        params = [like, like, like]
    sql += " ORDER BY p.created_at DESC"

    cur = get_db().cursor(dictionary=True)
    cur.execute(sql, params)
    rows = cur.fetchall()
    cur.close()
    return render_template("admin_patients.html", patients=rows, q=q)


@admin_bp.route("/patients/<int:patient_id>/toggle", methods=["POST"])
@admin_required
def toggle_patient(patient_id):
    db = get_db()
    cur = db.cursor()
    cur.execute("UPDATE patients SET is_active = 1 - is_active "
                "WHERE id = %s", (patient_id,))
    db.commit()
    cur.close()
    flash("The patient account status has been changed.", "success")
    return redirect(url_for("admin.patients"))

APPT_ACTIONS = {
    "approve": (("pending",), "confirmed", "Appointment {id} approved."),
    "reject": (("pending",), "rejected",
               "Appointment {id} rejected. The time slot is free again."),
    "cancel": (("pending", "confirmed"), "cancelled",
               "Appointment {id} cancelled. The time slot is free again."),
}
STATUSES = ("pending", "confirmed", "completed", "cancelled", "rejected")


@admin_bp.route("/appointments")
@admin_required
def appointments():
    status = request.args.get("status", "").strip()
    the_date = request.args.get("date", "").strip()
    q = request.args.get("q", "").strip()[:100]

    where, params = [], []
    if status in STATUSES:
        where.append("a.status = %s")
        params.append(status)
    else:
        status = ""
    if the_date:
        try:
            where.append("a.appointment_date = %s")
            params.append(date.fromisoformat(the_date))
        except ValueError:
            where.pop()
            the_date = ""
    if q:
        where.append("(a.booking_id LIKE %s "
                     "OR COALESCE(a.guest_name, p.name) LIKE %s "
                     "OR COALESCE(a.guest_mobile, p.mobile) LIKE %s)")
        like = f"%{q}%"
        params += [like, like, like]

    sql = ("SELECT a.booking_id, a.appointment_date, a.appointment_time, "
           "a.status, COALESCE(a.guest_name, p.name) AS patient_name, "
           "COALESCE(a.guest_mobile, p.mobile) AS patient_mobile, "
           "(a.patient_id IS NULL) AS is_guest, d.name AS doctor_name "
           "FROM appointments a "
           "JOIN doctors d ON d.id = a.doctor_id "
           "LEFT JOIN patients p ON p.id = a.patient_id")
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY a.appointment_date DESC, a.appointment_time DESC LIMIT 200"

    cur = get_db().cursor(dictionary=True)
    cur.execute(sql, params)
    rows = cur.fetchall()
    cur.close()
    for r in rows:
        r["time_label"] = time_label(r["appointment_time"])
    return render_template("admin_appointments.html", rows=rows,
                           statuses=STATUSES, status=status,
                           the_date=the_date, q=q)


@admin_bp.route("/appointments/<booking_id>/<action>", methods=["POST"])
@admin_required
def update_appointment(booking_id, action):
    if action not in APPT_ACTIONS:
        abort(404)
    from_statuses, to_status, message = APPT_ACTIONS[action]
    marks = ", ".join(["%s"] * len(from_statuses))

    db = get_db()
    cur = db.cursor()
    cur.execute("UPDATE appointments SET status = %s WHERE booking_id = %s "
                "AND status IN (" + marks + ")",
                [to_status, booking_id, *from_statuses])
    db.commit()
    changed = cur.rowcount
    cur.close()

    if changed == 1:
        flash(message.format(id=booking_id), "success")
    else:
        flash("That appointment could not be updated. It may have already "
              "changed.", "warning")
    return redirect(url_for("admin.appointments"))

def _q(cur, sql, params=()):
    cur.execute(sql, params)
    return cur.fetchall()


def _pretty(rows):
    """Make status labels look nice (pending -> Pending)."""
    for r in rows:
        r["label"] = r["label"].capitalize()
    return rows


@admin_bp.route("/reports")
@admin_required
def reports():
    today = date.today()
    try:
        day = date.fromisoformat(request.args.get("date", ""))
    except ValueError:
        day = today
    try:
        y, m = request.args.get("month", "").split("-")
        first = date(int(y), int(m), 1)
    except ValueError:
        first = today.replace(day=1)
    next_first = (first.replace(day=28) + timedelta(days=4)).replace(day=1)

    live = "a.status NOT IN ('cancelled', 'rejected')"
    in_month = "a.appointment_date >= %s AND a.appointment_date < %s"
    mp = (first, next_first)
    cur = get_db().cursor(dictionary=True)

    # ---- Daily report ----
    daily_status = _pretty(_q(
        cur, "SELECT a.status AS label, COUNT(*) AS n FROM appointments a "
             "WHERE a.appointment_date = %s GROUP BY a.status ORDER BY n DESC",
        (day,)))
    daily_doctors = _q(
        cur, "SELECT d.name AS label, COUNT(*) AS n FROM appointments a "
             "JOIN doctors d ON d.id = a.doctor_id "
             "WHERE a.appointment_date = %s AND " + live +
             " GROUP BY d.id, d.name ORDER BY n DESC", (day,))

    # ---- Monthly report ----
    month_status = _pretty(_q(
        cur, "SELECT a.status AS label, COUNT(*) AS n FROM appointments a "
             "WHERE " + in_month + " GROUP BY a.status ORDER BY n DESC", mp))
    days_raw = _q(
        cur, "SELECT a.appointment_date AS day, COUNT(*) AS n "
             "FROM appointments a WHERE " + in_month + " AND " + live +
             " GROUP BY a.appointment_date ORDER BY a.appointment_date", mp)
    month_days = [{"label": r["day"].strftime("%d %b (%a)"), "n": r["n"]}
                  for r in days_raw]
    month_doctors = _q(
        cur, "SELECT d.name AS label, COUNT(*) AS n FROM appointments a "
             "JOIN doctors d ON d.id = a.doctor_id WHERE " + in_month +
             " AND " + live + " GROUP BY d.id, d.name ORDER BY n DESC", mp)
    month_departments = _q(
        cur, "SELECT dep.name AS label, COUNT(*) AS n FROM appointments a "
             "JOIN doctors d ON d.id = a.doctor_id "
             "JOIN departments dep ON dep.id = d.department_id "
             "WHERE " + in_month + " AND " + live +
             " GROUP BY dep.id, dep.name ORDER BY n DESC", mp)

    # ---- Overall statistics ----
    overall_status = _pretty(_q(
        cur, "SELECT a.status AS label, COUNT(*) AS n FROM appointments a "
             "GROUP BY a.status ORDER BY n DESC"))
    totals = _q(cur, "SELECT COUNT(*) AS total, "
                     "SUM(a.patient_id IS NULL) AS guests "
                     "FROM appointments a")[0]
    top_doctors = _q(
        cur, "SELECT d.name AS label, COUNT(*) AS n FROM appointments a "
             "JOIN doctors d ON d.id = a.doctor_id WHERE " + live +
             " GROUP BY d.id, d.name ORDER BY n DESC LIMIT 5")
    cur.close()

    total = int(totals["total"] or 0)
    guests = int(totals["guests"] or 0)
    return render_template(
        "admin_reports.html", day=day, month=first,
        daily_status=daily_status, daily_doctors=daily_doctors,
        daily_total=sum(r["n"] for r in daily_status),
        month_status=month_status, month_days=month_days,
        month_doctors=month_doctors, month_departments=month_departments,
        month_total=sum(r["n"] for r in month_status),
        overall_status=overall_status, top_doctors=top_doctors,
        total=total, guests=guests, registered=total - guests)