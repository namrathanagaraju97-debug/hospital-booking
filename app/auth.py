import re
from datetime import date
from functools import wraps

from flask import (Blueprint, flash, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db
from .slots import _label as time_label

auth_bp = Blueprint("auth", __name__)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MOBILE_RE = re.compile(r"^[6-9]\d{9}$")   # Indian 10-digit mobile number

def login_required(role):
    """Only allow users with the given role ('patient', 'doctor' or 'admin')."""
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if session.get("role") != role:
                flash("Please log in to continue.", "warning")
                return redirect(url_for("auth.login"))

            if role == "patient":      # has the admin disabled this account?
                cur = get_db().cursor()
                cur.execute("SELECT is_active FROM patients WHERE id = %s",
                            (session.get("user_id"),))
                row = cur.fetchone()
                cur.close()
                if row is None or not row[0]:
                    session.clear()
                    flash("Your account has been disabled. Please contact "
                          "the hospital.", "danger")
                    return redirect(url_for("auth.login"))

            return view(*args, **kwargs)
        return wrapped
    return decorator

@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        mobile = request.form.get("mobile", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm", "")

        errors = []
        if len(name) < 2 or len(name) > 100:
            errors.append("Please enter your full name.")
        if not EMAIL_RE.match(email):
            errors.append("Please enter a valid email address.")
        if not MOBILE_RE.match(mobile):
            errors.append("Enter a valid 10-digit mobile number.")
        if len(password) < 8:
            errors.append("Password must be at least 8 characters.")
        if password != confirm:
            errors.append("Passwords do not match.")

        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template("register.html", name=name,
                                   email=email, mobile=mobile)

        db = get_db()
        cur = db.cursor()
        cur.execute("SELECT id FROM patients WHERE email = %s", (email,))
        if cur.fetchone():
            cur.close()
            flash("This email is already registered. Please log in.", "danger")
            return render_template("register.html", name=name,
                                   email=email, mobile=mobile)

        cur.execute(
            "INSERT INTO patients (name, email, mobile, password_hash) "
            "VALUES (%s, %s, %s, %s)",
            (name, email, mobile, generate_password_hash(password)),
        )
        db.commit()
        cur.close()
        flash("Registration successful! Please log in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("register.html")


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        cur = get_db().cursor(dictionary=True)
        cur.execute(
            "SELECT id, name, password_hash, is_active "
            "FROM patients WHERE email = %s", (email,))
        user = cur.fetchone()
        cur.close()

        if (user and user["is_active"]
                and check_password_hash(user["password_hash"], password)):
            session.clear()
            session.permanent = True
            session["user_id"] = user["id"]
            session["name"] = user["name"]
            session["role"] = "patient"
            flash(f"Welcome, {user['name']}!", "success")
            return redirect(url_for("auth.dashboard"))

        flash("Incorrect email or password.", "danger")

    return render_template("login.html")


@auth_bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("main.index"))


@auth_bp.route("/dashboard")
@login_required("patient")
def dashboard():
    cur = get_db().cursor(dictionary=True)
    cur.execute(
        "SELECT a.booking_id, a.appointment_date, a.appointment_time, "
        "a.status, d.name AS doctor_name, d.specialization, "
        "dep.name AS department "
        "FROM appointments a "
        "JOIN doctors d ON d.id = a.doctor_id "
        "JOIN departments dep ON dep.id = d.department_id "
        "WHERE a.patient_id = %s "
        "ORDER BY a.appointment_date, a.appointment_time",
        (session["user_id"],))
    rows = cur.fetchall()
    cur.close()

    today = date.today()
    upcoming, history = [], []
    for r in rows:
        r["time_label"] = time_label(r["appointment_time"])
        if (r["appointment_date"] >= today
                and r["status"] in ("pending", "confirmed")):
            upcoming.append(r)
        else:
            history.append(r)
    history.reverse()          # newest first

    return render_template("dashboard.html", upcoming=upcoming, history=history)
@auth_bp.route("/profile", methods=["GET", "POST"])
@login_required("patient")
def profile():
    db = get_db()
    cur = db.cursor(dictionary=True)

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        mobile = request.form.get("mobile", "").strip()
        dob = request.form.get("date_of_birth", "").strip() or None
        gender = request.form.get("gender", "").strip() or None
        language = request.form.get("language", "en").strip()

        errors = []

        if len(name) < 2 or len(name) > 100:
            errors.append("Please enter a valid full name.")

        if not MOBILE_RE.match(mobile):
            errors.append("Enter a valid 10-digit mobile number.")

        if gender not in ("male", "female", "other", None):
            errors.append("Please select a valid gender.")

        if language not in ("en", "kn", "hi"):
            errors.append("Please select a valid language.")

        if dob:
            try:
                date.fromisoformat(dob)
            except ValueError:
                errors.append("Please enter a valid date of birth.")

        if errors:
            for error in errors:
                flash(error, "danger")
        else:
            cur.execute(
                "UPDATE patients SET name=%s, mobile=%s, "
                "date_of_birth=%s, gender=%s, language=%s "
                "WHERE id=%s",
                (name, mobile, dob, gender, language, session["user_id"])
            )
            db.commit()
            session["name"] = name
            flash("Your profile has been updated successfully.", "success")
            cur.close()
            return redirect(url_for("auth.profile"))

    cur.execute(
        "SELECT name, email, mobile, date_of_birth, gender, language "
        "FROM patients WHERE id=%s",
        (session["user_id"],)
    )
    patient = cur.fetchone()
    cur.close()

    return render_template("profile.html", patient=patient)
