from datetime import date, datetime, timedelta

MAX_DAYS_AHEAD = 30


def _label(td):
    """9:30 AM style text from a MySQL TIME value."""
    total = int(td.total_seconds())
    h, m = total // 3600, (total % 3600) // 60
    return f"{h % 12 or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"


def _value(td):
    """09:30 style text, used later when booking."""
    total = int(td.total_seconds())
    return f"{total // 3600:02d}:{(total % 3600) // 60:02d}"


def get_slots(db, doctor_id, the_date):
    """Return (list_of_slots, message) for one doctor on one date."""
    today = date.today()
    if the_date < today or the_date > today + timedelta(days=MAX_DAYS_AHEAD):
        return [], f"Please choose a date within the next {MAX_DAYS_AHEAD} days."

    cur = db.cursor(dictionary=True)

    # 1. Is the doctor on leave that day?
    cur.execute("SELECT 1 AS x FROM doctor_leaves "
                "WHERE doctor_id = %s AND leave_date = %s",
                (doctor_id, the_date))
    if cur.fetchone():
        cur.close()
        return [], "The doctor is on leave on this date."

    # 2. Working hours for that weekday (0 = Monday)
    cur.execute("SELECT start_time, end_time, slot_minutes "
                "FROM doctor_availability "
                "WHERE doctor_id = %s AND day_of_week = %s "
                "ORDER BY start_time", (doctor_id, the_date.weekday()))
    windows = cur.fetchall()
    if not windows:
        cur.close()
        return [], "The doctor does not see patients on this day."

    # 3. Slots that are already taken (cancelled/rejected ones are free again)
    cur.execute("SELECT appointment_time FROM appointments "
                "WHERE doctor_id = %s AND appointment_date = %s "
                "AND status NOT IN ('cancelled', 'rejected')",
                (doctor_id, the_date))
    booked = {r["appointment_time"] for r in cur.fetchall()}
    cur.close()

    # 4. If the date is today, hide times that have already passed
    now_td = None
    if the_date == today:
        n = datetime.now()
        now_td = timedelta(hours=n.hour, minutes=n.minute)

    # 5. Cut each working window into slots
    slots = []
    for w in windows:
        step = timedelta(minutes=w["slot_minutes"])
        t = w["start_time"]
        while t + step <= w["end_time"]:
            if now_td is None or t > now_td:
                slots.append({"value": _value(t), "label": _label(t),
                              "booked": t in booked})
            t += step
    return slots, ""