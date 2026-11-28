import secrets
from datetime import date, datetime, timedelta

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