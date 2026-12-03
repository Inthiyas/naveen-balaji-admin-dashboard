# Naveen Balaji Institution — Student Management System

A beginner-friendly Django website with a polished responsive interface, animated dashboard, admin login, student and course management, admissions, payment history, and printable receipts. Student/course/admission/payment data is stored in **local MongoDB** through PyMongo.

## Important database choice

Django's built-in ORM is designed for relational databases. MongoDB is not an official drop-in backend for Django's ORM. This project therefore uses **PyMongo directly** for MongoDB collections and does not use SQLite or a cloud database. Django's signed-cookie sessions avoid requiring a relational database for session storage. The administrator is configured using environment variables and a Django password hash, not a database user table. Django's relational database setting points to its dummy backend so the app cannot silently create or use SQLite tables.

This is a solid learning starter, but before public production deployment, add rate limiting/login throttling, audit logging, backups, stronger role management, and a reviewed deployment configuration. Signed-cookie sessions are signed, not encrypted; this project stores only a small authentication flag and username in the session.

## 1. Requirements

- Windows 10/11
- Python 3.11 or 3.12 recommended
- Visual Studio Code
- MongoDB Community Server running locally

## 2. Open in VS Code

1. Extract `Naveen_Balaji_Institution.zip`.
2. Open VS Code → **File → Open Folder** → select `Naveen_Balaji_Institution`.
3. Open **Terminal → New Terminal**.

## 3. Create and activate a virtual environment (PowerShell)

```powershell
py --version
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

If PowerShell blocks activation, run this once in that terminal and activate again:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

If `py` is not recognised, install Python from https://www.python.org/downloads/ and select **Add Python to PATH** during installation.

## 4. Install and start local MongoDB

1. Install **MongoDB Community Server** for Windows from https://www.mongodb.com/try/download/community.
2. In the installer, choose to install MongoDB as a Windows Service if offered.
3. Start the **MongoDB Server** service from Windows Services, or use an administrator terminal:

```powershell
net start MongoDB
```

If MongoDB was installed without a Windows service, start `mongod` using the configuration and data directory you selected during installation. Keep MongoDB bound to localhost for this local learning project; do not expose it publicly.

MongoDB creates the database and collections automatically on the first insert. The configured database name is `institution_management`.

## 5. Configure environment and admin password

Copy the example environment file:

```powershell
Copy-Item .env.example .env
```

Generate a secure Django password hash. Replace `Your-Strong-Password-Here` with a password you choose; run this in the activated virtual environment:

```powershell
python -c "from django.contrib.auth.hashers import make_password; print(make_password('Your-Strong-Password-Here'))"
```

Copy the printed hash into `.env` after `ADMIN_PASSWORD_HASH=`. Set `ADMIN_USERNAME=admin` (or your chosen username). Do not put the plain-text password in `.env`; store only the generated hash. Replace `DJANGO_SECRET_KEY` with a long random secret. One way to generate one:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Paste the result after `DJANGO_SECRET_KEY=` in `.env`. Keep `.env` private; it is ignored by Git.

## 6. Test MongoDB connectivity

With MongoDB running and `.env` configured:

```powershell
python -c "from core.db import get_db; print(get_db().name); print(get_db().client.admin.command('ping'))"
```

Expected output includes `institution_management` and `ok: 1`. If it fails, check that the MongoDB service is running and `MONGODB_URI=mongodb://127.0.0.1:27017/` is correct.

## 7. Start the website

```powershell
python manage.py check
python manage.py runserver
```

Open http://127.0.0.1:8000/ in your browser. It redirects to the login page if you are not authenticated. Sign in with the username and password you configured in `.env`.

## 7b. Demo data (optional)

```powershell
python manage.py seed_demo          # adds 5 demo courses, 28 students and their payments
python manage.py seed_demo --clear  # removes ONLY the demo records (tagged demo=true)
```

## Features

- **Dashboard:** KPIs with collection rate, a 12-month collection trend, collected vs pending, enrolment by course, a list of students to follow up on fees, and recent activity.
- **Students:** search by name, ID, email, phone or city; filter by course, status, fee status (paid, partly paid, not paid) and admission date; paging; CSV export; profile with a fee ring, timeline and admissions; printable ID card.
- **Courses:** capacity (seat limit enforced), instructor and schedule; a course page with its class roster and revenue; deleting a course is blocked while students are linked to it.
- **Admissions:** created automatically when a student is added, and again when a student changes course. You can filter by status and change the status from the list.
- **Payments:** dropdowns that show each student's balance, the form fills in the amount due, checks against overpayment and future dates, readable receipt numbers (`RCPT-2026-00001`), filters by method and date, CSV export.
- **Reports:** a course revenue map (course → students → payments), payment methods, monthly collections and students by city.
- **Activity log:** an audit trail of every change and sign-in.
- **Security:** login lockout after 5 failed attempts in 15 minutes, "Keep me signed in" (14 days), sign-out by POST only, CSRF on every form, safe search, and protection against formula injection in CSV files.

## Data model (MongoDB)

All database access lives in `core/models.py` (`Course`, `Student`, `Admission`, `Payment`, `Analytics`, `Activity`, `LoginGuard`). `core/db.py` creates unique indexes and `$jsonSchema` validators on startup. IDs come from an atomic `counters` collection (`NBI-2026-0001`, `CRS-001`, `ADM-2026-0001`).

```
Course 1──* Student 1──* Admission
                   1──* Payment   (ledger; balance = fee − sum(payments))
```

`.prettierignore` excludes `templates/`. Prettier was splitting `{% %}` tags across lines, which broke several pages.

## 8. Recommended first setup

1. Sign in.
2. Open **Courses → Add course** and create at least one course.
3. Open **Students → Add student** and use the exact course ID displayed on the Courses page.
4. Record admissions under **Admissions**.
5. Record payments under **Payments**.
6. Use the dashboard charts and print a receipt from payment history.

The course ID and student ID are generated automatically. The admission form expects an existing student ID and course ID, so create the course and student first.

## Collections

- `courses`: course catalogue and fee settings
- `students`: contact details, course, admission date, fee and status
- `admissions`: admission number, student/course references and admission fee snapshot
- `payments`: append-only individual payment transactions

Each payment is stored as a separate document. Pending balance is calculated from the course fee minus payment transactions. If you record an initial amount while adding a student, the app creates an initial payment transaction too.

## Troubleshooting

- **MongoDB connection refused:** start MongoDB; confirm the local URI and port 27017.
- **Login always fails:** ensure `.env` exists, `ADMIN_PASSWORD_HASH` contains the entire generated hash, and restart `runserver` after changing `.env`.
- **No courses in student form:** add a course first, then enter its exact Course ID.
- **PowerShell activation blocked:** use the process-scoped execution-policy command above.
- **Port already in use:** run `python manage.py runserver 8001` and visit `http://127.0.0.1:8001/`.
- **Static styles missing:** ensure `static/css/style.css` exists and restart the development server.

## Security notes

- CSRF tokens are enabled for POST forms.
- Passwords are checked against Django's password-hash format; never store plaintext passwords.
- Admin routes require a signed session.
- Cookie sessions are set `HttpOnly` and `SameSite=Lax`; HTTPS-only cookies activate when `DJANGO_DEBUG=False`.
- This project is intended for local development. Before production, use HTTPS, set `DJANGO_DEBUG=False`, configure `DJANGO_ALLOWED_HOSTS`, use a secret from a secure secret manager, enable login throttling, review data retention and privacy, and create automated MongoDB backups.
