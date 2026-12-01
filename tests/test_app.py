from datetime import timedelta

import mysql.connector
import pytest
from mysql.connector import errors

from app.slots import _label, _value
from config import Config


def test_home_page_loads(client):
    r = client.get("/")
    assert r.status_code == 200
    assert b"Book your doctor appointment online" in r.data
    assert b"NOT for emergencies" in r.data


def test_doctor_list_page_loads(client):
    r = client.get("/doctors")
    assert r.status_code == 200
    assert b"Find a Doctor" in r.data


@pytest.mark.parametrize("url, login_url", [
    ("/dashboard", "/login"),
    ("/doctor/dashboard", "/doctor/login"),
    ("/admin/dashboard", "/admin/login"),
])
def test_protected_pages_redirect_to_login(client, url, login_url):
    r = client.get(url)
    assert r.status_code == 302
    assert r.headers["Location"].endswith(login_url)


def test_post_without_csrf_token_is_rejected(client):
    r = client.post("/register", data={"name": "A"})
    assert r.status_code == 400


def test_register_validation_messages(app):
    app.config["WTF_CSRF_ENABLED"] = False
    client = app.test_client()
    r = client.post("/register", data={
        "name": "A", "email": "bad", "mobile": "123",
        "password": "abc", "confirm": "xyz"})
    assert r.status_code == 200
    assert b"valid email" in r.data
    assert b"10-digit mobile" in r.data
    assert b"at least 8 characters" in r.data
    assert b"do not match" in r.data


def test_time_helpers():
    assert _label(timedelta(hours=9, minutes=30)) == "9:30 AM"
    assert _label(timedelta(hours=13)) == "1:00 PM"
    assert _label(timedelta(minutes=5)) == "12:05 AM"
    assert _value(timedelta(hours=9, minutes=5)) == "09:05"


def _connect():
    return mysql.connector.connect(
        host=Config.DB_HOST, port=Config.DB_PORT, user=Config.DB_USER,
        password=Config.DB_PASSWORD, database=Config.DB_NAME)


def test_double_booking_is_blocked_by_the_database():
    conn = _connect()
    cur = conn.cursor()

    def clean_up():
        cur.execute("DELETE FROM appointments WHERE booking_id LIKE 'T-AAA%'")
        cur.execute("DELETE FROM doctors "
                    "WHERE email = 'pytest.doctor@example.test'")
        conn.commit()

    try:
        clean_up()                      # remove leftovers of an earlier run
        cur.execute("SELECT id FROM departments LIMIT 1")
        dep_id = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO doctors (department_id, name, email, password_hash, "
            "specialization, qualification) VALUES "
            "(%s, 'Dr Pytest', 'pytest.doctor@example.test', 'x', 'Test', "
            "'MBBS')", (dep_id,))
        doctor_id = cur.lastrowid
        conn.commit()

        sql = ("INSERT INTO appointments (booking_id, guest_name, "
               "guest_mobile, doctor_id, appointment_date, appointment_time) "
               "VALUES (%s, 'Guest', '9876543210', %s, '2030-01-01', "
               "'10:00:00')")

        cur.execute(sql, ("T-AAA1", doctor_id))
        conn.commit()

        # Same doctor, date and time: the database must refuse
        with pytest.raises(errors.IntegrityError) as excinfo:
            cur.execute(sql, ("T-AAA2", doctor_id))
        assert "uq_no_double_booking" in str(excinfo.value)
        conn.rollback()

        # After cancelling the first booking, the slot is free again
        cur.execute("UPDATE appointments SET status = 'cancelled' "
                    "WHERE booking_id = 'T-AAA1'")
        cur.execute(sql, ("T-AAA3", doctor_id))
        conn.commit()
    finally:
        conn.rollback()
        clean_up()
        cur.close()
        conn.close()