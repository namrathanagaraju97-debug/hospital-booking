# CareWell Hospital – Hospital Appointment Booking System

A web-based hospital appointment booking system developed using Python Flask and MySQL.

## About the Project

CareWell Hospital helps patients find doctors, view available appointment slots and book appointments online. Doctors can manage their appointments and schedules, while administrators can manage hospital information.

## Technologies Used

- Python
- Flask
- MySQL
- HTML
- CSS
- JavaScript
- Bootstrap (if used in the project)
- Git and GitHub
- Docker
- GitHub Actions

## Main Features

### Patient Module
- Patient registration and login
- Search doctors by name and department
- View doctor profiles and availability
- Book appointments
- Guest appointment booking
- View, cancel and reschedule appointments

### Doctor Module
- Doctor login
- Doctor dashboard
- View appointments
- Accept or reject appointments
- Mark appointments as completed
- Manage working hours and leave dates
- Edit doctor profile and change password

### Admin Module
- Admin login and dashboard
- Manage doctors
- Manage departments
- View registered patients
- Enable or disable patient accounts
- Reports and statistics

### Security
- Password hashing
- Role-based access control
- Form validation
- CSRF protection
- SQL injection protection
- XSS protection
- Guest appointment verification

## Project Structure

```text
hospital-booking/
├── app/
│   ├── templates/
│   ├── static/
│   ├── auth.py
│   ├── booking.py
│   ├── doctors.py
│   ├── doctor_portal.py
│   ├── admin.py
│   └── ...
├── tests/
├── run.py
├── requirements.txt
├── requirements-dev.txt
├── Dockerfile
├── docker-compose.yml
└── README.md
```

## Installation and Setup

### 1. Clone the repository

```bash
git clone https://github.com/namrathanagaraju97-debug/hospital-booking.git
cd hospital-booking
```

### 2. Create a virtual environment

```bash
python -m venv venv
```

Activate it on Windows:

```bash
venv\Scripts\activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

For development and testing:

```bash
pip install -r requirements-dev.txt
```

### 4. Configure the database

- Install and start MySQL.
- Create the `hospital_db` database.
- Configure the database connection using your local environment variables.
- Import the project's database schema.
- Follow the database setup instructions in the project configuration.

Never commit your `.env` file or database passwords to GitHub.

### 5. Run the application

```bash
python run.py
```

Open the application in your browser:

```text
http://127.0.0.1:5000
```

## Running Tests

```bash
python -m pytest -v
```

## Docker

To build and start the application using Docker Compose:

```bash
docker compose up --build
```

## Continuous Integration

The project includes a GitHub Actions workflow to run automated tests and build the Docker image.

## Future Enhancements

- Senior-friendly interface
- Patient profile editing
- Appointment receipts with QR codes
- Hospital location and directions
- Voice-based doctor search
- English, Kannada and Hindi language support
- Email appointment reminders
- Cloud deployment

## Project Status

The core patient, doctor and admin workflows have been developed. Additional features and deployment are in progress.

## Author

CareWell Hospital Appointment Booking System

## License

This project is developed for educational purposes.