# CareWell Hospital – Hospital Appointment Booking System

## 1. Project Overview

CareWell Hospital is a web-based hospital appointment booking system developed using Python Flask and MySQL. It allows patients to search for doctors, view available appointment slots and book appointments online.

The system provides separate modules for patients, doctors and administrators to manage hospital appointment activities efficiently.

## 2. Technologies Used

- Python 3.11
- Flask
- MySQL
- HTML5
- CSS3
- JavaScript
- Git and GitHub
- Docker
- GitHub Actions
- Pytest

## 3. Main Features

### Patient Module
- Patient registration and login
- Search doctors by name and department
- View doctor profiles and availability
- Book appointments
- Guest appointment booking
- View, cancel and reschedule appointments
- Edit patient profile
- QR code appointment receipts
- Senior Mode interface

### Doctor Module
- Doctor login and dashboard
- View and manage appointments
- Accept or reject appointments
- Mark appointments as completed
- Manage working hours and leave dates
- Edit doctor profile and change password

### Admin Module
- Admin login and dashboard
- Manage doctors and departments
- View registered patients
- Enable or disable patient accounts
- View reports and statistics

### Security Features
- Password hashing
- Role-based access control
- Form validation
- CSRF protection
- Parameterized database queries
- Guest appointment verification

## 4. Installation and Setup

### Clone the repository

```bash
git clone https://github.com/namrathanagaraju97-debug/hospital-booking.git
cd hospital-booking
```

### Create and activate virtual environment

```bash
python -m venv venv
venv\Scripts\activate
```

### Install dependencies

```bash
pip install -r requirements.txt
```

For testing:

```bash
pip install -r requirements-dev.txt
```

### Configure MySQL

- Install and start MySQL.
- Create the `hospital_db` database.
- Configure database connection variables.
- Import the database structure from `schema.sql`.

Do not upload database passwords or `.env` files to GitHub.

### Run the application

```bash
python run.py
```

Open:

`http://127.0.0.1:5000`

## 5. Running Automated Tests

```bash
python -m pytest -v
```

The current local test result is 9 passed.

## 6. Docker

Build and run the application and MySQL database using:

```bash
docker compose up --build
```

## 7. Continuous Integration

GitHub Actions is configured to:
- Install project dependencies.
- Start a MySQL service.
- Load the database schema.
- Run automated tests.
- Build the Docker image.

## 8. Project Status

The main patient, doctor and administrator workflows have been implemented. Automated tests have passed locally. Docker execution, GitHub Actions verification, hosted database configuration and public deployment are pending verification.

## 9. Future Enhancements

- Hospital location and directions
- Voice-based doctor search
- Multilingual support
- Email appointment reminders
- Public cloud deployment

## 10. License

This project is developed for educational purposes.