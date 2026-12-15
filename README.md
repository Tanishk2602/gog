# Campus Connect — Smart Campus Incident Reporting & Response System

A Django-based campus safety and incident management portal where students and faculty can report campus issues (or trigger an Emergency Fast-Lane alert), track resolution timelines, scan room/lab QR codes, and submit feedback — while domain staff and admins manage, filter, map, and analyze incidents.

---

## Key Features

- **Password + Email OTP 2-Step Login**: Pre-verified college directory (`StudentRecord`) with custom `User` model (`enrollment_no` as `USERNAME_FIELD`), password check, and hashed 6-digit OTPs with 10-minute expiry, 60-second resend cooldown, and 5-attempt lockout.
- **Incident Reporting & Live Camera / QR Auto-Fill**:
  - Report incidents with category, location, description, optional accused person, and photo/PDF upload (`.jpg`, `.png`, `.pdf`, max 5 MB) or **live camera capture**.
  - **Room / Lab QR Scanner** auto-locks the room/lab location on both the Report and Emergency forms.
  - Auto-generates daily ticket IDs (`CMP-YYYYMMDD-XXXX`).
- **Auto-Routing, Priority Scoring & SLA Escalation**:
  - Automatically routes to the matching department, bumps priority for emergencies or safety keywords (`fire`, `injury`, `unconscious`, `threat`, `stuck`), and sets SLA deadlines (`critical`: 2 min, `high`: 24 hrs, `medium`: 3 days, `low`: 7 days).
  - `check_sla` management command escalates overdue open tickets and notifies admins.
- **Emergency Fast-Lane**:
  - Minimal 2-field emergency form alerting Security & Admin immediately, displayed in a red priority box with atomic claiming.
- **Domain-Specific Staff & Faculty Roles**:
  - Supports `faculty`, `electrician`, `plumber`, `cleaner`, `maintenance`, `security`, `committee`, and `admin` — filtering queues to each handler's domain.
  - Staff can set an **Expected Resolution Date** and **Reassurance Message** for students.
- **Sensitive Case Protection & Audit Logging**:
  - Harassment/sensitive cases are hidden at the queryset level from normal faculty/security, enforce conflict-of-interest exclusion (`accused`), redact status emails, and log identity views in `AccessLog`.
- **Feedback, Folium Map & Admin Analytics**:
  - Students can rate resolved tickets (1–5) or reopen them, and submit general platform feedback.
  - Admins get a **Folium** campus hotspot map, **Chart.js** analytics (department completion rates, status/priority breakdowns, 30-day trends), and anonymized CSV export.

---

## Tech Stack

- **Backend**: Python, Django, SQLite
- **Frontend**: Bootstrap 5, custom Editorial Neo-Bauhaus stylesheet (`static/css/theme.css`), Chart.js, `html5-qrcode`
- **Maps & Data**: Folium, Faker, `python-dotenv`, Pillow

---

## Quick Setup (Windows PowerShell)

```powershell
# 1. Create and activate virtual environment
python -m venv venv
.\venv\Scripts\Activate.ps1

# 2. Install dependencies
pip install -r requirements.txt

# 3. Create .env file (sample values for local dev)
@"
SECRET_KEY=your-secret-key-here
DEBUG=True
"@ | Out-File -Encoding utf8 .env

# 4. Run migrations and load initial categories & campus locations
python manage.py migrate
python manage.py loaddata initial_data

# 5. Seed demo users and 80 sample incidents
python manage.py seed_demo

# 6. Run tests and start server
python manage.py test
python manage.py runserver
```

Open `http://127.0.0.1:8000/accounts/login/`.

---

## Demo Accounts

| Role | Enrollment No | Password | Notes |
| :--- | :--- | :--- | :--- |
| **Admin** | `DEMO_ADM1` | `Admin@123` | Full dashboard, analytics, map, CSV export |
| **Faculty** | `DEMO_FAC1` | `Faculty@123` | Electrical domain + role/department switcher |
| **Student** | `DEMO_STU1` | `Student@123` | Report incidents, QR scan, feedback |

> **Note:** In local development (`DEBUG=True` with console email backend), the 6-digit login OTP is printed directly in the `runserver` terminal. To send real OTPs via Gmail, configure `EMAIL_BACKEND`, `EMAIL_HOST_USER`, and `EMAIL_HOST_PASSWORD` (Gmail App Password) in `.env`.
