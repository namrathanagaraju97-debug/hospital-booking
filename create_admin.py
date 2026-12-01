import getpass
import re

import mysql.connector
from werkzeug.security import generate_password_hash

from config import Config

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def main():
    print("Create an administrator account")
    name = input("Admin name: ").strip()
    email = input("Admin email: ").strip().lower()
    password = getpass.getpass("Password (at least 10 characters): ")
    confirm = getpass.getpass("Confirm password: ")

    if len(name) < 2:
        print("Please enter a name.")
        return
    if not EMAIL_RE.match(email):
        print("That email address is not valid.")
        return
    if len(password) < 10:
        print("The password must be at least 10 characters.")
        return
    if password != confirm:
        print("The passwords do not match.")
        return

    conn = mysql.connector.connect(
        host=Config.DB_HOST, port=Config.DB_PORT, user=Config.DB_USER,
        password=Config.DB_PASSWORD, database=Config.DB_NAME)
    cur = conn.cursor()
    cur.execute("SELECT id FROM admins WHERE email = %s", (email,))
    if cur.fetchone():
        print("An admin with this email already exists.")
    else:
        cur.execute("INSERT INTO admins (name, email, password_hash) "
                    "VALUES (%s, %s, %s)",
                    (name, email, generate_password_hash(password)))
        conn.commit()
        print("Admin account created. You can now log in at /admin/login")
    cur.close()
    conn.close()


if __name__ == "__main__":
    main()