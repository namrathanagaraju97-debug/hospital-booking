from datetime import date, timedelta

from flask import Blueprint, abort, render_template, request

from .db import get_db
from .slots import MAX_DAYS_AHEAD, get_slots

doctors_bp = Blueprint("doctors", __name__)

DAYS = [("0", "Monday"), ("1", "Tuesday"), ("2", "Wednesday"),
        ("3", "Thursday"), ("4", "Friday"), ("5", "Saturday"),
        ("6", "Sunday")]


@doctors_bp.route("/doctors")
def doctor_list():
    # Read what the visitor typed in the search form (all optional)
    q = request.args.get("q", "").strip()[:100]
    dept = request.args.get("department", "").strip()
    max_fee = request.args.get("max_fee", "").strip()
    avail = request.args.get("avail", "").strip()

    where = ["d.is_active = 1"]
    params = []

    if q:  # search by name, specialization, department or description
        where.append("(d.name LIKE %s OR d.specialization LIKE %s "
                     "OR dep.name LIKE %s OR d.bio LIKE %s)")
        like = f"%{q}%"
        params += [like, like, like, like]

    if dept.isdigit():
        where.append("d.department_id = %s")
        params.append(int(dept))

    if max_fee.isdigit():
        where.append("d.consultation_fee <= %s")
        params.append(int(max_fee))

    if avail == "today":
        today = date.today()
        where.append("EXISTS (SELECT 1 FROM doctor_availability da "
                     "WHERE da.doctor_id = d.id AND da.day_of_week = %s)")
        params.append(today.weekday())
        where.append("NOT EXISTS (SELECT 1 FROM doctor_leaves dl "
                     "WHERE dl.doctor_id = d.id AND dl.leave_date = %s)")
        params.append(today)
    elif avail in [d[0] for d in DAYS]:
        where.append("EXISTS (SELECT 1 FROM doctor_availability da "
                     "WHERE da.doctor_id = d.id AND da.day_of_week = %s)")
        params.append(int(avail))

    sql = (
        "SELECT d.id, d.name, d.specialization, d.qualification, "
        "d.experience_years, d.consultation_fee, dep.name AS department "
        "FROM doctors d JOIN departments dep ON dep.id = d.department_id "
        "WHERE " + " AND ".join(where) + " ORDER BY d.name"
    )

    cur = get_db().cursor(dictionary=True)
    cur.execute(sql, params)          # values go in params: safe from SQL injection
    doctors = cur.fetchall()
    cur.execute("SELECT id, name FROM departments ORDER BY name")
    departments = cur.fetchall()
    cur.close()

    return render_template(
        "doctors.html", doctors=doctors, departments=departments, days=DAYS,
        q=q, dept=dept, max_fee=max_fee, avail=avail)

def fmt_time(td):
    """Turn a MySQL TIME value into text like 9:30 AM."""
    total = int(td.total_seconds())
    hours, minutes = total // 3600, (total % 3600) // 60
    suffix = "AM" if hours < 12 else "PM"
    return f"{hours % 12 or 12}:{minutes:02d} {suffix}"


@doctors_bp.route("/doctors/<int:doctor_id>")
def doctor_profile(doctor_id):
    cur = get_db().cursor(dictionary=True)
    cur.execute(
        "SELECT d.id, d.name, d.specialization, d.qualification, "
        "d.experience_years, d.consultation_fee, d.bio, "
        "dep.name AS department "
        "FROM doctors d JOIN departments dep ON dep.id = d.department_id "
        "WHERE d.id = %s AND d.is_active = 1", (doctor_id,))
    doctor = cur.fetchone()
    if doctor is None:
        cur.close()
        abort(404)

    cur.execute(
        "SELECT day_of_week, start_time, end_time FROM doctor_availability "
        "WHERE doctor_id = %s ORDER BY day_of_week, start_time", (doctor_id,))
    rows = cur.fetchall()
    cur.close()

    by_day = {}
    for r in rows:
        by_day.setdefault(r["day_of_week"], []).append(
            f"{fmt_time(r['start_time'])} - {fmt_time(r['end_time'])}")

    # One entry per weekday: (day name, list of timings, empty = closed)
    week = [(label, by_day.get(int(num), [])) for num, label in DAYS]
    # Time slots for a date the visitor picked (optional)
    chosen = request.args.get("date", "").strip()
    slots, slot_message = [], ""
    if chosen:
        try:
            slots, slot_message = get_slots(
                get_db(), doctor_id, date.fromisoformat(chosen))
        except ValueError:
            slot_message = "Please choose a valid date."

    today = date.today()
    return render_template(
        "doctor_profile.html", doctor=doctor, week=week,
        slots=slots, slot_message=slot_message, chosen=chosen,
        min_date=today.isoformat(),
        max_date=(today + timedelta(days=MAX_DAYS_AHEAD)).isoformat())