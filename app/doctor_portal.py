from datetime import date,datetime,timedelta
from functools import wraps

from flask import (Blueprint, abort, flash, redirect, render_template, request,
                   session, url_for)
from mysql.connector import errors
from werkzeug.security import check_password_hash,generate_password_hash

from .db import get_db
from .doctors import DAYS
from .slots import _label as time_label

doctor_bp = Blueprint("doctor_portal", __name__, url_prefix="/doctor")


def doctor_required(view):
    """Only logged-in doctors may open the page (role-based access)."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if session.get("role") != "doctor":
            flash("Please log in as a doctor to continue.", "warning")
            return redirect(url_for("doctor_portal.login"))
        return view(*args, **kwargs)
    return wrapped


@doctor_bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        cur = get_db().cursor(dictionary=True)
        cur.execute("SELECT id, name, password_hash, is_active "
                    "FROM doctors WHERE email = %s", (email,))
        doc = cur.fetchone()
        cur.close()

        if (doc and doc["is_active"]
                and check_password_hash(doc["password_hash"], password)):
            session.clear()
            session.permanent = True
            session["user_id"] = doc["id"]
            session["name"] = doc["name"]
            session["role"] = "doctor"
            flash(f"Welcome, {doc['name']}!", "success")
            return redirect(url_for("doctor_portal.dashboard"))

        flash("Incorrect email or password.", "danger")

    return render_template("doctor_login.html")


def _appointments(doctor_id, where_sql, params):
    """This doctor's appointments. Only the patient details a doctor needs
    (name, mobile, reason) are read. where_sql is written by us, never by
    the user; the values go in params."""
    cur = get_db().cursor(dictionary=True)
    cur.execute(
        "SELECT a.booking_id, a.appointment_date, a.appointment_time, "
        "a.status, a.reason, "
        "COALESCE(a.guest_name, p.name) AS patient_name, "
        "COALESCE(a.guest_mobile, p.mobile) AS patient_mobile "
        "FROM appointments a LEFT JOIN patients p ON p.id = a.patient_id "
        "WHERE a.doctor_id = %s AND " + where_sql +
        " ORDER BY a.appointment_date, a.appointment_time",
        [doctor_id] + params)
    rows = cur.fetchall()
    cur.close()
    for r in rows:
        r["time_label"] = time_label(r["appointment_time"])
    return rows


@doctor_bp.route("/dashboard")
@doctor_required
def dashboard():
    today = date.today()
    todays = _appointments(
        session["user_id"],
        "a.appointment_date = %s "
        "AND a.status IN ('pending', 'confirmed', 'completed')", [today])
    upcoming = _appointments(
        session["user_id"],
        "a.appointment_date > %s AND a.status IN ('pending', 'confirmed')",
        [today])
    return render_template("doctor_dashboard.html", todays=todays,
                           upcoming=upcoming, today=today)

# action name -> (status it must have now, new status, success message)
ACTIONS = {
    "accept": ("pending", "confirmed", "Appointment {id} confirmed."),
    "reject": ("pending", "rejected",
               "Appointment {id} rejected. The time slot is free again."),
    "complete": ("confirmed", "completed",
                 "Appointment {id} marked as completed."),
}


@doctor_bp.route("/appointments/<booking_id>/<action>", methods=["POST"])
@doctor_required
def update_appointment(booking_id, action):
    if action not in ACTIONS:
        abort(404)
    from_status, to_status, message = ACTIONS[action]

    # Only THIS doctor's appointment, and only from the expected status
    sql = ("UPDATE appointments SET status = %s "
           "WHERE booking_id = %s AND doctor_id = %s AND status = %s")
    params = [to_status, booking_id, session["user_id"], from_status]
    if action == "complete":            # not before the appointment day
        sql += " AND appointment_date <= %s"
        params.append(date.today())

    db = get_db()
    cur = db.cursor()
    cur.execute(sql, params)
    db.commit()
    changed = cur.rowcount
    cur.close()

    if changed == 1:
        flash(message.format(id=booking_id), "success")
    else:
        flash("That appointment could not be updated. It may have already "
              "changed, or the appointment day has not arrived yet.", "warning")
    return redirect(url_for("doctor_portal.dashboard"))

SLOT_CHOICES = [10, 15, 20, 30, 45, 60]
SCHEDULE = "doctor_portal.schedule"


@doctor_bp.route("/schedule")
@doctor_required
def schedule():
    cur = get_db().cursor(dictionary=True)
    cur.execute("SELECT id, day_of_week, start_time, end_time, slot_minutes "
                "FROM doctor_availability WHERE doctor_id = %s "
                "ORDER BY day_of_week, start_time", (session["user_id"],))
    windows = cur.fetchall()
    for w in windows:
        w["day_name"] = DAYS[w["day_of_week"]][1]
        w["start_label"] = time_label(w["start_time"])
        w["end_label"] = time_label(w["end_time"])

    cur.execute("SELECT id, leave_date, reason FROM doctor_leaves "
                "WHERE doctor_id = %s AND leave_date >= %s "
                "ORDER BY leave_date", (session["user_id"], date.today()))
    leaves = cur.fetchall()
    cur.close()
    return render_template("doctor_schedule.html", windows=windows,
                           leaves=leaves, days=DAYS,
                           slot_choices=SLOT_CHOICES, today=date.today())


@doctor_bp.route("/schedule/hours/add", methods=["POST"])
@doctor_required
def add_hours():
    try:
        day = int(request.form.get("day", ""))
        start = datetime.strptime(request.form.get("start", ""), "%H:%M")
        end = datetime.strptime(request.form.get("end", ""), "%H:%M")
        slot = int(request.form.get("slot", ""))
    except ValueError:
        flash("Please fill in all the fields correctly.", "danger")
        return redirect(url_for(SCHEDULE))

    if day not in range(7) or slot not in SLOT_CHOICES:
        flash("Please fill in all the fields correctly.", "danger")
        return redirect(url_for(SCHEDULE))
    if end <= start:
        flash("The end time must be after the start time.", "danger")
        return redirect(url_for(SCHEDULE))
    if end - start < timedelta(minutes=slot):
        flash("That working period is shorter than one appointment slot.",
              "danger")
        return redirect(url_for(SCHEDULE))

    s, e = start.strftime("%H:%M:%S"), end.strftime("%H:%M:%S")
    db = get_db()
    cur = db.cursor()
    # Does it overlap another period on the same day?
    cur.execute("SELECT COUNT(*) FROM doctor_availability "
                "WHERE doctor_id = %s AND day_of_week = %s "
                "AND start_time < %s AND end_time > %s",
                (session["user_id"], day, e, s))
    if cur.fetchone()[0]:
        cur.close()
        flash("That time overlaps another working period on the same day.",
              "danger")
        return redirect(url_for(SCHEDULE))

    cur.execute("INSERT INTO doctor_availability "
                "(doctor_id, day_of_week, start_time, end_time, slot_minutes) "
                "VALUES (%s, %s, %s, %s, %s)",
                (session["user_id"], day, s, e, slot))
    db.commit()
    cur.close()
    flash("Working hours added.", "success")
    return redirect(url_for(SCHEDULE))


@doctor_bp.route("/schedule/hours/<int:window_id>/delete", methods=["POST"])
@doctor_required
def delete_hours(window_id):
    db = get_db()
    cur = db.cursor()
    cur.execute("DELETE FROM doctor_availability "
                "WHERE id = %s AND doctor_id = %s",
                (window_id, session["user_id"]))
    db.commit()
    cur.close()
    flash("Working hours removed. Appointments already booked are not "
          "cancelled; handle them from your dashboard.", "success")
    return redirect(url_for(SCHEDULE))


@doctor_bp.route("/schedule/leave/add", methods=["POST"])
@doctor_required
def add_leave():
    try:
        the_date = date.fromisoformat(request.form.get("leave_date", ""))
    except ValueError:
        flash("Please choose a valid date.", "danger")
        return redirect(url_for(SCHEDULE))
    if the_date < date.today():
        flash("Please choose today or a future date.", "danger")
        return redirect(url_for(SCHEDULE))
    reason = request.form.get("reason", "").strip()[:150]

    db = get_db()
    cur = db.cursor()
    try:
        cur.execute("INSERT INTO doctor_leaves (doctor_id, leave_date, reason) "
                    "VALUES (%s, %s, %s)",
                    (session["user_id"], the_date, reason or None))
        db.commit()
    except errors.IntegrityError:
        db.rollback()
        cur.close()
        flash("That date is already blocked.", "warning")
        return redirect(url_for(SCHEDULE))

    # Tell the doctor about bookings that already exist on that date
    cur.execute("SELECT COUNT(*) FROM appointments WHERE doctor_id = %s "
                "AND appointment_date = %s "
                "AND status IN ('pending', 'confirmed')",
                (session["user_id"], the_date))
    existing = cur.fetchone()[0]
    cur.close()

    flash(f"{the_date.strftime('%d %B %Y')} is now blocked. New bookings "
          "are not possible on this date.", "success")
    if existing:
        flash(f"Note: {existing} appointment(s) already exist on that date. "
              "Please reject them from your dashboard.", "warning")
    return redirect(url_for(SCHEDULE))


@doctor_bp.route("/schedule/leave/<int:leave_id>/delete", methods=["POST"])
@doctor_required
def delete_leave(leave_id):
    db = get_db()
    cur = db.cursor()
    cur.execute("DELETE FROM doctor_leaves WHERE id = %s AND doctor_id = %s",
                (leave_id, session["user_id"]))
    db.commit()
    cur.close()
    flash("Leave date removed. Patients can book that day again.", "success")
    return redirect(url_for(SCHEDULE))

@doctor_bp.route("/profile", methods=["GET", "POST"])
@doctor_required
def profile():
    db = get_db()

    if request.method == "POST":
        f = request.form
        name = f.get("name", "").strip()
        specialization = f.get("specialization", "").strip()
        qualification = f.get("qualification", "").strip()
        bio = f.get("bio", "").strip()

        problems = []
        try:
            experience = int(f.get("experience_years", ""))
            fee = int(f.get("consultation_fee", ""))
        except ValueError:
            experience = fee = None
            problems.append("Experience and fee must be whole numbers.")

        if not 2 <= len(name) <= 100:
            problems.append("Please enter your full name.")
        if not 2 <= len(specialization) <= 100:
            problems.append("Please enter your specialization.")
        if not 2 <= len(qualification) <= 150:
            problems.append("Please enter your qualification.")
        if experience is not None and not 0 <= experience <= 70:
            problems.append("Experience must be between 0 and 70 years.")
        if fee is not None and not 0 <= fee <= 10000:
            problems.append("Consultation fee must be between 0 and 10000.")
        if len(bio) > 1000:
            problems.append("The description can have at most 1000 characters.")

        if problems:
            for p in problems:
                flash(p, "danger")
            cur = db.cursor(dictionary=True)
            cur.execute("SELECT email FROM doctors WHERE id = %s",
                        (session["user_id"],))
            email = cur.fetchone()["email"]
            cur.close()
            shown = dict(f)
            shown["email"] = email
            return render_template("doctor_profile_edit.html", d=shown)

        cur = db.cursor()
        cur.execute(
            "UPDATE doctors SET name = %s, specialization = %s, "
            "qualification = %s, experience_years = %s, "
            "consultation_fee = %s, bio = %s WHERE id = %s",
            (name, specialization, qualification, experience, fee,
             bio or None, session["user_id"]))
        db.commit()
        cur.close()
        session["name"] = name
        flash("Profile updated.", "success")
        return redirect(url_for("doctor_portal.profile"))

    cur = db.cursor(dictionary=True)
    cur.execute("SELECT name, email, specialization, qualification, "
                "experience_years, consultation_fee, bio "
                "FROM doctors WHERE id = %s", (session["user_id"],))
    row = cur.fetchone()
    cur.close()
    row["consultation_fee"] = int(row["consultation_fee"])
    return render_template("doctor_profile_edit.html", d=row)


@doctor_bp.route("/password", methods=["POST"])
@doctor_required
def change_password():
    current = request.form.get("current", "")
    new = request.form.get("new", "")
    confirm = request.form.get("confirm", "")

    db = get_db()
    cur = db.cursor()
    cur.execute("SELECT password_hash FROM doctors WHERE id = %s",
                (session["user_id"],))
    stored = cur.fetchone()[0]

    if not check_password_hash(stored, current):
        flash("Your current password is not correct.", "danger")
    elif len(new) < 8:
        flash("The new password must be at least 8 characters.", "danger")
    elif new != confirm:
        flash("The new passwords do not match.", "danger")
    else:
        cur.execute("UPDATE doctors SET password_hash = %s WHERE id = %s",
                    (generate_password_hash(new), session["user_id"]))
        db.commit()
        flash("Password changed.", "success")
    cur.close()
    return redirect(url_for("doctor_portal.profile"))