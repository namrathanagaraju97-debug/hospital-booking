import re
import secrets
import time
from datetime import date

from flask import (Blueprint, abort, flash, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db
from .slots import _label as time_label

guest_bp = Blueprint("guest", __name__)

MOBILE_RE = re.compile(r"^[6-9]\d{9}$")
OTP_VALID_SECONDS = 300        # a code works for 5 minutes
VERIFIED_SECONDS = 900         # after verifying, access lasts 15 minutes
MAX_OTP_TRIES = 5


def send_otp_sms(mobile, code):
    """Send the code by SMS. Returns True only if an SMS was really sent.
    No SMS provider is connected in this project, so it returns False and
    the page shows the code on screen in DEMO MODE. To go live, call your
    SMS provider's API here and return True."""
    print(f"[DEMO MODE] one-time code for {mobile}: {code}")
    return False


def _query_booking(booking_id, mobile=None):
    """Find a booking by ID (and optionally by mobile number)."""
    sql = (
        "SELECT a.id, a.booking_id, a.appointment_date, "
        "a.appointment_time, a.status, "
        "COALESCE(a.guest_name, p.name) AS patient_name, "
        "d.name AS doctor_name, d.specialization, dep.name AS department "
        "FROM appointments a "
        "JOIN doctors d ON d.id = a.doctor_id "
        "JOIN departments dep ON dep.id = d.department_id "
        "LEFT JOIN patients p ON p.id = a.patient_id "
        "WHERE a.booking_id = %s")
    params = [booking_id]
    if mobile is not None:
        sql += " AND COALESCE(a.guest_mobile, p.mobile) = %s"
        params.append(mobile)
    cur = get_db().cursor(dictionary=True)
    cur.execute(sql, params)
    row = cur.fetchone()
    cur.close()
    return row


def _verified_booking_id():
    """The booking this browser has proved it owns (or None)."""
    v = session.get("verified")
    if not v or time.time() > v["until"]:
        session.pop("verified", None)
        return None
    return v["booking_id"]


@guest_bp.route("/find-appointment", methods=["GET", "POST"])
def find_appointment():
    if request.method == "POST":
        booking_id = request.form.get("booking_id", "").strip().upper()
        mobile = request.form.get("mobile", "").strip()

        if not booking_id or not MOBILE_RE.match(mobile):
            flash("Please enter your booking ID and a valid 10-digit "
                  "mobile number.", "danger")
            return render_template("find_appointment.html",
                                   booking_id=booking_id, mobile=mobile)

        appt = _query_booking(booking_id, mobile)
        if appt is None:
            # Same message whether the ID or the mobile was wrong
            flash("We could not find a booking with those details. "
                  "Please check and try again.", "danger")
            return render_template("find_appointment.html",
                                   booking_id=booking_id, mobile=mobile)

        code = f"{secrets.randbelow(1000000):06d}"
        sent = send_otp_sms(mobile, code)
        # Only a hash of the code is kept in the session cookie
        session["otp"] = {"booking_id": appt["booking_id"],
                          "hash": generate_password_hash(code),
                          "expires": time.time() + OTP_VALID_SECONDS,
                          "tries": 0}
        session.pop("verified", None)
        if sent:
            flash("We have sent a 6-digit code to your mobile number.", "info")
        else:
            flash(f"DEMO MODE: no SMS service is connected, so your code "
                  f"is shown here: {code}", "warning")
        return redirect(url_for("guest.verify"))

    return render_template("find_appointment.html", booking_id="", mobile="")


@guest_bp.route("/find-appointment/verify", methods=["GET", "POST"])
def verify():
    otp = session.get("otp")
    if not otp:
        return redirect(url_for("guest.find_appointment"))
    if time.time() > otp["expires"]:
        session.pop("otp", None)
        flash("The code has expired. Please start again.", "warning")
        return redirect(url_for("guest.find_appointment"))

    if request.method == "POST":
        code = request.form.get("code", "").strip()
        if check_password_hash(otp["hash"], code):
            session.pop("otp", None)
            session["verified"] = {"booking_id": otp["booking_id"],
                                   "until": time.time() + VERIFIED_SECONDS}
            return redirect(url_for("guest.my_booking"))

        otp["tries"] += 1
        if otp["tries"] >= MAX_OTP_TRIES:
            session.pop("otp", None)
            flash("Too many wrong codes. Please start again.", "danger")
            return redirect(url_for("guest.find_appointment"))
        session["otp"] = otp            # save the new try count
        flash("That code is not correct. Please try again.", "danger")

    return render_template("verify_code.html")


@guest_bp.route("/my-booking")
def my_booking():
    booking_id = _verified_booking_id()
    if not booking_id:
        flash("Please verify your booking first.", "warning")
        return redirect(url_for("guest.find_appointment"))

    appt = _query_booking(booking_id)
    if appt is None:
        abort(404)
    appt["time_label"] = time_label(appt["appointment_time"])
    can_cancel = (appt["status"] in ("pending", "confirmed")
                  and appt["appointment_date"] >= date.today())
    return render_template("my_booking.html", a=appt, can_cancel=can_cancel)


@guest_bp.route("/my-booking/cancel", methods=["GET", "POST"])
def cancel_booking():
    booking_id = _verified_booking_id()
    if not booking_id:
        flash("Please verify your booking first.", "warning")
        return redirect(url_for("guest.find_appointment"))

    appt = _query_booking(booking_id)
    if appt is None:
        abort(404)
    if (appt["status"] not in ("pending", "confirmed")
            or appt["appointment_date"] < date.today()):
        flash("This appointment can no longer be cancelled.", "warning")
        return redirect(url_for("guest.my_booking"))

    if request.method == "POST":            # the guest pressed "Yes, cancel"
        db = get_db()
        cur = db.cursor()
        cur.execute("UPDATE appointments SET status = 'cancelled' "
                    "WHERE id = %s AND status IN ('pending', 'confirmed')",
                    (appt["id"],))
        db.commit()
        cur.close()
        flash(f"Appointment {booking_id} has been cancelled.", "success")
        return redirect(url_for("guest.my_booking"))

    appt["time_label"] = time_label(appt["appointment_time"])
    return render_template("cancel_confirm.html", a=appt,keep_url=url_for("guest.my_booking"))