import mysql.connector
from werkzeug.security import generate_password_hash

from config import Config

# (department, name, email, specialization, qualification, experience, fee, bio)
DOCTORS = [
    ("General Medicine", "Dr. Anitha Rao", "anitha.rao@carewell.test",
     "General Physician", "MBBS, MD (General Medicine)", 12, 300,
     "Treats fever, infections, diabetes and blood pressure."),
    ("General Medicine", "Dr. Suresh Kumar", "suresh.kumar@carewell.test",
     "Family Medicine", "MBBS, DNB (Family Medicine)", 8, 250,
     "Family doctor for patients of all ages."),
    ("Cardiology", "Dr. Meera Nair", "meera.nair@carewell.test",
     "Cardiologist", "MBBS, MD, DM (Cardiology)", 15, 800,
     "Heart disease, blood pressure and ECG reports."),
    ("Orthopedics", "Dr. Ravi Shetty", "ravi.shetty@carewell.test",
     "Orthopedic Surgeon", "MBBS, MS (Orthopedics)", 10, 600,
     "Bone fractures, joint pain and sports injuries."),
    ("Pediatrics", "Dr. Kavya Hegde", "kavya.hegde@carewell.test",
     "Child Specialist", "MBBS, MD (Pediatrics)", 9, 400,
     "Child health, vaccination and growth."),
    ("Gynecology", "Dr. Lakshmi Iyer", "lakshmi.iyer@carewell.test",
     "Gynecologist", "MBBS, MS (Obstetrics and Gynecology)", 14, 700,
     "Women's health and pregnancy care."),
    ("Dermatology", "Dr. Arjun Patil", "arjun.patil@carewell.test",
     "Skin Specialist", "MBBS, MD (Dermatology)", 7, 500,
     "Skin, hair and nail problems."),
    ("ENT", "Dr. Farhan Sheikh", "farhan.sheikh@carewell.test",
     "ENT Specialist", "MBBS, MS (ENT)", 11, 450,
     "Ear, nose and throat problems."),
]


def main():
    conn = mysql.connector.connect(
        host=Config.DB_HOST, port=Config.DB_PORT, user=Config.DB_USER,
        password=Config.DB_PASSWORD, database=Config.DB_NAME)
    cur = conn.cursor()

    pw_hash = generate_password_hash("Doctor@123")   # sample doctor password
    added = 0

    for i, (dept, name, email, spec, qual, exp, fee, bio) in enumerate(DOCTORS):
        cur.execute("SELECT id FROM doctors WHERE email = %s", (email,))
        if cur.fetchone():
            continue                                  # already added earlier

        cur.execute("SELECT id FROM departments WHERE name = %s", (dept,))
        row = cur.fetchone()
        if not row:
            print("Department missing:", dept)
            continue

        cur.execute(
            "INSERT INTO doctors (department_id, name, email, password_hash, "
            "specialization, qualification, experience_years, consultation_fee, bio) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (row[0], name, email, pw_hash, spec, qual, exp, fee, bio))
        doctor_id = cur.lastrowid

        # Morning hours Monday to Saturday (0 = Monday ... 5 = Saturday)
        for day in range(0, 6):
            cur.execute(
                "INSERT INTO doctor_availability "
                "(doctor_id, day_of_week, start_time, end_time, slot_minutes) "
                "VALUES (%s, %s, %s, %s, %s)",
                (doctor_id, day, "09:30:00", "13:00:00", 20))

        # Some doctors also sit in the evening Monday to Friday
        if i % 2 == 0:
            for day in range(0, 5):
                cur.execute(
                    "INSERT INTO doctor_availability "
                    "(doctor_id, day_of_week, start_time, end_time, slot_minutes) "
                    "VALUES (%s, %s, %s, %s, %s)",
                    (doctor_id, day, "16:00:00", "18:00:00", 20))
        added += 1

    conn.commit()
    cur.execute("SELECT COUNT(*) FROM doctors")
    total = cur.fetchone()[0]
    print(f"Added {added} new doctors. Total doctors in database: {total}")
    cur.close()
    conn.close()


if __name__ == "__main__":
    main()