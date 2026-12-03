import re
import secrets
import base64
from io import BytesIO
from datetime import date, datetime, timedelta

import qrcode

from flask import (Blueprint, abort, flash, redirect, render_template,request, session, url_for)
from mysql.connector import errors

from .auth import login_required
from .db import get_db
from .slots import MAX_DAYS_AHEAD, _label as time_label, get_slots

booking_bp = Blueprint("booking", __name__)

# Letters and digits without look-alikes (no 0/O, 1/I) so IDs are easy to read
ID_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def new_booking_id():
    return "CW-" + "".join(secrets.choice(ID_CHARS) for _ in range(6))


@booking_bp.route("/book", methods=["POST"])
@login_required("patient")
def book():
    # 1. Read and validate what the form sent
    try:
        doctor_id = int(request.form.get("doctor_id", ""))
        the_date = date.fromisoformat(request.form.get("date", ""))
        hhmm = request.form.get("time", "")
        datetime.strptime(hhmm, "%H:%M")
    except ValueError:
        flash("Invalid booking request. Please try again.", "danger")
        return redirect(url_for("doctors.doctor_list"))

    back = url_for("doctors.doctor_profile", doctor_id=doctor_id,
                   date=the_date.isoformat())
    db = get_db()

    # 2. Is this really a free slot right now? (checks leave, past times, bookings)
    slots, _ = get_slots(db, doctor_id, the_date)
    if not any(s["value"] == hhmm and not s["booked"] for s in slots):
        flash("Sorry, that time slot is not available. Please choose another.",
              "danger")
        return redirect(back)

    # 3. Save the booking. Autocommit is off, so INSERT + commit is one
    #    transaction. If anything fails we roll back and nothing is saved.
    for _attempt in range(3):
        booking_id = new_booking_id()
        cur = db.cursor()
        try:
            cur.execute(
                "INSERT INTO appointments (booking_id, patient_id, doctor_id, "
                "appointment_date, appointment_time, status) "
                "VALUES (%s, %s, %s, %s, %s, 'pending')",
                (booking_id, session["user_id"], doctor_id, the_date,
                 hhmm + ":00"))
            db.commit()
        except errors.IntegrityError as e:
            db.rollback()
            cur.close()
            if "uq_no_double_booking" in str(e):
                # The database refused a duplicate: someone else got there first
                flash("Sorry, this slot was just booked by someone else. "
                      "Please choose another time.", "danger")
                return redirect(back)
            continue            # booking ID clash (very rare): try a new ID
        except errors.Error:
            db.rollback()
            cur.close()
            flash("We could not save your booking. Please try again.", "danger")
            return redirect(back)

        cur.close()
        flash(f"Appointment booked! Your booking ID is {booking_id}. "
              "It is waiting for the doctor's confirmation.", "success")
        return redirect(url_for("auth.dashboard"))

    flash("We could not save your booking. Please try again.", "danger")
    return redirect(back)

def _get_own_appointment(booking_id):
    """Find an appointment, but ONLY if it belongs to the logged-in patient."""
    cur = get_db().cursor(dictionary=True)
    cur.execute(
        "SELECT a.id, a.doctor_id, a.booking_id, a.appointment_date, a.appointment_time, "
        "a.status, d.name AS doctor_name, d.specialization "
        "FROM appointments a JOIN doctors d ON d.id = a.doctor_id "
        "WHERE a.booking_id = %s AND a.patient_id = %s",
        (booking_id, session["user_id"]))
    row = cur.fetchone()
    cur.close()
    return row


@booking_bp.route("/cancel/<booking_id>", methods=["GET", "POST"])
@login_required("patient")
def cancel(booking_id):
    appt = _get_own_appointment(booking_id)
    if appt is None:
        abort(404)      # not found, or it belongs to someone else

    if (appt["status"] not in ("pending", "confirmed")
            or appt["appointment_date"] < date.today()):
        flash("This appointment can no longer be cancelled.", "warning")
        return redirect(url_for("auth.dashboard"))

    if request.method == "POST":          # the patient pressed "Yes, cancel"
        db = get_db()
        cur = db.cursor()
        cur.execute(
            "UPDATE appointments SET status = 'cancelled' "
            "WHERE id = %s AND patient_id = %s "
            "AND status IN ('pending', 'confirmed')",
            (appt["id"], session["user_id"]))
        db.commit()
        cur.close()
        flash(f"Appointment {booking_id} has been cancelled.", "success")
        return redirect(url_for("auth.dashboard"))

    appt["time_label"] = time_label(appt["appointment_time"])
    return render_template("cancel_confirm.html", a=appt)

@booking_bp.route("/reschedule/<booking_id>", methods=["GET", "POST"])
@login_required("patient")
def reschedule(booking_id):
    appt = _get_own_appointment(booking_id)
    if appt is None:
        abort(404)          # not found, or it belongs to someone else

    if (appt["status"] not in ("pending", "confirmed")
            or appt["appointment_date"] < date.today()):
        flash("This appointment can no longer be rescheduled.", "warning")
        return redirect(url_for("auth.dashboard"))

    if request.method == "POST":
        try:
            the_date = date.fromisoformat(request.form.get("date", ""))
            hhmm = request.form.get("time", "")
            when = datetime.strptime(hhmm, "%H:%M")
        except ValueError:
            flash("Invalid request. Please try again.", "danger")
            return redirect(url_for("booking.reschedule",
                                    booking_id=booking_id))

        retry = url_for("booking.reschedule", booking_id=booking_id,
                        date=the_date.isoformat())
        db = get_db()

        # Is the new slot really free right now?
        slots, _ = get_slots(db, appt["doctor_id"], the_date)
        if not any(s["value"] == hhmm and not s["booked"] for s in slots):
            flash("Sorry, that time slot is not available. "
                  "Please choose another.", "danger")
            return redirect(retry)

        # One UPDATE = one transaction. The old slot is freed and the new one
        # taken together. The unique key blocks it if someone else got there.
        cur = db.cursor()
        try:
            cur.execute(
                "UPDATE appointments SET appointment_date = %s, "
                "appointment_time = %s, status = 'pending' "
                "WHERE id = %s AND patient_id = %s "
                "AND status IN ('pending', 'confirmed')",
                (the_date, hhmm + ":00", appt["id"], session["user_id"]))
            db.commit()
        except errors.IntegrityError:
            db.rollback()
            cur.close()
            flash("Sorry, this slot was just booked by someone else. "
                  "Please choose another time.", "danger")
            return redirect(retry)
        except errors.Error:
            db.rollback()
            cur.close()
            flash("We could not reschedule. Please try again.", "danger")
            return redirect(retry)
        cur.close()

        nice = when.strftime("%I:%M %p").lstrip("0")
        flash(f"Appointment {booking_id} moved to "
              f"{the_date.strftime('%d %B %Y')} at {nice}. "
              "It is waiting for the doctor's confirmation.", "success")
        return redirect(url_for("auth.dashboard"))

    # GET: show the page, with slots if a date was chosen
    chosen = request.args.get("date", "").strip()
    slots, slot_message = [], ""
    if chosen:
        try:
            slots, slot_message = get_slots(
                get_db(), appt["doctor_id"], date.fromisoformat(chosen))
        except ValueError:
            slot_message = "Please choose a valid date."

    appt["time_label"] = time_label(appt["appointment_time"])
    today = date.today()
    return render_template(
        "reschedule.html", a=appt, slots=slots, slot_message=slot_message,
        chosen=chosen, min_date=today.isoformat(),
        max_date=(today + timedelta(days=MAX_DAYS_AHEAD)).isoformat())

MOBILE_RE = re.compile(r"^[6-9]\d{9}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _slot_is_free(db, doctor_id, the_date, hhmm):
    slots, _ = get_slots(db, doctor_id, the_date)
    return any(s["value"] == hhmm and not s["booked"] for s in slots)


def _insert_guest_appointment(db, doctor_id, the_date, hhmm,
                              name, mobile, email, reason):
    """Save a guest booking. Returns (booking_id, None) on success or
    (None, error_message) if it failed."""
    for _attempt in range(3):
        booking_id = new_booking_id()
        cur = db.cursor()
        try:
            cur.execute(
                "INSERT INTO appointments (booking_id, patient_id, "
                "guest_name, guest_mobile, guest_email, doctor_id, "
                "appointment_date, appointment_time, reason, status) "
                "VALUES (%s, NULL, %s, %s, %s, %s, %s, %s, %s, 'pending')",
                (booking_id, name, mobile, email or None, doctor_id,
                 the_date, hhmm + ":00", reason or None))
            db.commit()
        except errors.IntegrityError as e:
            db.rollback()
            cur.close()
            if "uq_no_double_booking" in str(e):
                return None, ("Sorry, this slot was just booked by someone "
                              "else. Please choose another time.")
            continue            # booking ID clash (very rare): new ID
        except errors.Error:
            db.rollback()
            cur.close()
            return None, "We could not save your booking. Please try again."
        cur.close()
        return booking_id, None
    return None, "We could not save your booking. Please try again."


@booking_bp.route("/guest/book", methods=["GET", "POST"])
def guest_book():
    if session.get("role"):          # logged-in users use the normal booking
        flash("You are logged in. Please book from the doctor's page.", "info")
        return redirect(url_for("doctors.doctor_list"))

    source = request.form if request.method == "POST" else request.args
    try:
        doctor_id = int(source.get("doctor_id", ""))
        the_date = date.fromisoformat(source.get("date", ""))
        hhmm = source.get("time", "")
        when = datetime.strptime(hhmm, "%H:%M")
    except ValueError:
        flash("Invalid booking request. Please choose a slot again.", "danger")
        return redirect(url_for("doctors.doctor_list"))

    db = get_db()
    cur = db.cursor(dictionary=True)
    cur.execute("SELECT id, name, specialization FROM doctors "
                "WHERE id = %s AND is_active = 1", (doctor_id,))
    doctor = cur.fetchone()
    cur.close()
    if doctor is None:
        abort(404)

    back = url_for("doctors.doctor_profile", doctor_id=doctor_id,
                   date=the_date.isoformat())
    if not _slot_is_free(db, doctor_id, the_date, hhmm):
        flash("Sorry, that time slot is not available. "
              "Please choose another.", "danger")
        return redirect(back)

    page = dict(doctor=doctor, the_date=the_date, hhmm=hhmm, back=back,
                when_label=when.strftime("%I:%M %p").lstrip("0"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        mobile = request.form.get("mobile", "").strip()
        email = request.form.get("email", "").strip().lower()
        reason = request.form.get("reason", "").strip()[:255]

        problems = []
        if len(name) < 2 or len(name) > 100:
            problems.append("Please enter the patient's full name.")
        if not MOBILE_RE.match(mobile):
            problems.append("Enter a valid 10-digit mobile number.")
        if email and not EMAIL_RE.match(email):
            problems.append("Please enter a valid email address or leave it empty.")
        if problems:
            for p in problems:
                flash(p, "danger")
            return render_template("guest_book.html", form=request.form, **page)

        booking_id, error = _insert_guest_appointment(
            db, doctor_id, the_date, hhmm, name, mobile, email, reason)
        if error:
            flash(error, "danger")
            return redirect(back)

        session["last_booking"] = booking_id      # lets this browser see it
        return redirect(url_for("booking.confirmation"))

    return render_template("guest_book.html", form={}, **page)


@booking_bp.route("/booking/confirmation")
def confirmation():
    """Shows the booking this browser has just made (and nothing else)."""
    booking_id = session.get("last_booking")
    if not booking_id:
        flash("No recent booking to show.", "info")
        return redirect(url_for("main.index"))

    cur = get_db().cursor(dictionary=True)
    cur.execute(
        "SELECT a.booking_id, a.appointment_date, a.appointment_time, "
        "a.status, a.guest_name, d.name AS doctor_name, "
        "d.specialization, dep.name AS department "
        "FROM appointments a "
        "JOIN doctors d ON d.id = a.doctor_id "
        "JOIN departments dep ON dep.id = d.department_id "
        "WHERE a.booking_id = %s", (booking_id,))
    row = cur.fetchone()
    cur.close()
    if row is None:
        return redirect(url_for("main.index"))

    row["time_label"] = time_label(row["appointment_time"])
    return render_template("confirmation.html", a=row)
@booking_bp.route("/receipt/<booking_id>")
@login_required("patient")
def receipt(booking_id):
    cur = get_db().cursor(dictionary=True)

    cur.execute(
        "SELECT a.booking_id, a.appointment_date, a.appointment_time, "
        "a.status, p.name AS patient_name, d.name AS doctor_name, "
        "d.specialization, dep.name AS department "
        "FROM appointments a "
        "JOIN patients p ON p.id = a.patient_id "
        "JOIN doctors d ON d.id = a.doctor_id "
        "JOIN departments dep ON dep.id = d.department_id "
        "WHERE a.booking_id = %s AND a.patient_id = %s",
        (booking_id, session["user_id"])
    )

    appointment = cur.fetchone()
    cur.close()

    if appointment is None:
        abort(404)

    appointment["time_label"] = time_label(
        appointment["appointment_time"]
    )

    # QR contains only the booking ID, not personal information.
    qr = qrcode.make(
        f"CareWell Hospital Appointment: {appointment['booking_id']}"
    )

    buffer = BytesIO()
    qr.save(buffer, format="PNG")

    qr_image = base64.b64encode(
        buffer.getvalue()
    ).decode("utf-8")

    return render_template(
        "receipt.html",
        a=appointment,
        qr_image=qr_image
    )