# Emergency Blood Coordination Network (EBCN)

Hospital-first blood coordination: inventory, Top-N geo search, atomic reservations, clinical release, family tracking, donor outreach and donation testing.

**Stack:** Python FastAPI + SQLAlchemy + PostgreSQL 16 · React + TypeScript + Vite

## Quick start

### 1. Database

```powershell
docker compose up -d        # PostgreSQL 16 on 127.0.0.1:5433
```

### 2. Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env      # DATABASE_URL already matches docker-compose.yml
python -m app.seed          # creates demo users; prints each password once
uvicorn app.main:app --reload --port 8000
```

API docs: http://127.0.0.1:8000/docs

Settings live in `backend/.env` (never committed). The assistant works without a key using a local fallback. Set `GEMINI_API_KEY`, `GROQ_API_KEY` or `OPENAI_API_KEY` to use a hosted model, and `AI_PROVIDER` to choose one (`auto`, `gemini`, `groq`, `openai` or `local`). If the provider fails, the local fallback answers.

Email notifications are only logged by default. Set `SMTP_HOST` and `SMTP_FROM`, plus `SMTP_USERNAME` and `SMTP_PASSWORD` if your server needs a login, to send real email after each change is saved.

### 3. Frontend

```powershell
cd frontend
npm install
npm run dev
```

App: http://127.0.0.1:5173

### 4. Tests

```powershell
cd backend
.\.venv\Scripts\python -m pytest tests -q
cd ..\frontend
npm run build
```

## Demo logins

Every demo account has its own random password. They are printed once by the seed and saved to `backend/demo_credentials.txt` (ignored by git, development only). To give the existing demo accounts new passwords, run `python -m app.reset_demo_passwords` from `backend`. New passwords for staff and donors need at least 10 characters with a letter and a digit.

| Email | Role |
|-------|------|
| priya@citycare.test | City Care blood bank officer (create requests) |
| rao@citycare.test | City Care medical officer (clinical release) |
| lab@citycare.test | City Care lab technician (collection and tests) |
| admin@citycare.test | City Care hospital admin |
| officer@harbor.test | Harbor officer (accept/reject offers) |
| doc@harbor.test | Harbor medical officer (clinical release) |
| admin@harbor.test | Harbor hospital admin |
| officer@metro.test | Metro officer (accept/reject offers) |
| doc@metro.test | Metro medical officer (clinical release) |
| admin@metro.test | Metro hospital admin |
| officer@eastside.test | Eastside officer (accept/reject offers) |
| doc@eastside.test | Eastside medical officer (clinical release) |
| admin@eastside.test | Eastside hospital admin |
| officer@northline.test | Northline officer (accept/reject offers) |
| doc@northline.test | Northline medical officer (clinical release) |
| admin@northline.test | Northline hospital admin |
| officer@lakeview.test | Lakeview officer (accept/reject offers) |
| doc@lakeview.test | Lakeview medical officer (clinical release) |
| admin@lakeview.test | Lakeview hospital admin |
| admin@ebcn.test | Platform admin |
| donor.ab@ebcn.test | Donor |

## Demo flow

1. Login as **Priya** → Requests → enter a critical AB+ RED_CELLS need (e.g. 6 units), review it and confirm.
2. Own City Care unit reserves when stock was confirmed inside the exclude window; nearby hospitals get offers.
3. Login as **Harbor** / **Metro** → Offers → Accept (select units) or Reject with a typed reason of at least 3 characters.
4. Back as Priya → Request detail shows Hospital responses + shortage.
5. When shortage is 0, the request is **Awaiting clinical release**. Login as the **requesting hospital medical officer** → Clinical release → Approve release. City Care uses Dr. Rao. The request then becomes **Released for dispatch**. Existing databases need `python -m alembic upgrade head` for these statuses.

### Family tracking

A staff member issues a tracking link from the request page. The family opens `/track/<token>` without logging in and sees read-only status. Staff can replace or revoke the link, and the platform admin can replace it by request code on the Admin page.

A family can also open `/track` and use a one-time code sent to the email on the request. Donors can sign in with a one-time code on the login page. With `OTP_DEMO_ECHO=true`, the API returns the demo code. Production SMS is still not built.

### Doctor note, substitution, lab technician, and emergency record

A family request can attach a PDF, JPEG or PNG doctor note while it is still pending verification. Staff of that hospital can open the file from the verify queue or the request page.

After an exact-group hospital search is finished, a blood bank officer or medical officer can allow compatible red-cell groups on a critical or urgent request. Exact stock is still preferred.

A lab technician can list inventory, check donors in, collect units and record tests. Screening, test clearance and clinical release stay with the medical officer. Login: `lab@citycare.test`.

When a critical request is still short after the hospital search, staff can record that the hospital started its own emergency protocol. The record does not authorise release in this app.

Existing databases need `python -m alembic upgrade head` for the new tables.

### Donor-second (planned / normal, needed_by ≥ 72h)

1. Create a **normal** request with `needed_by` several days out; let hospital search exhaust or call `POST /api/v1/requests/{id}/donor-outreach`.
2. Login as `donor.ab@ebcn.test` → accept invitation + book slot.
3. Officer collects → unit Quarantined; MO records tests + clearance → reserve to request.

Only donors within `donor_max_radius_km` (50 km by default) of the requesting hospital are invited. The platform admin can change this on the Admin page. Existing databases need `python -m alembic upgrade head` to add the column.

A donor deferred at screening is not invited again while the deferral lasts. A permanent deferral never ends; a temporary one lasts `temporary_deferral_days` (90 by default), which the platform admin can also change on the Admin page.

Invitations per missing unit, the weekly invitation limit, and the donor age, weight and donation-gap limits are also Network config settings. Existing databases need `python -m alembic upgrade head` for these columns.

Donation lab also lists other quarantined stock units for testing and clearance. A medical officer can reserve an available cleared unit from the request page. Own stock, offer accept and manual reserve all use the same stock-freshness window as nearby search. After a unit is received, the requesting hospital's blood bank officer or medical officer can record a failed crossmatch.

### Admin and audit

The platform admin onboards hospitals, creates each hospital's first admin from **Manage staff**, and edits every network setting on the Admin page. An active hospital can be suspended or deactivated; both release pre-dispatch holds. Activate restores a pending, suspended, or deactivated hospital. Request notes stay hidden from the platform admin. Hospital admins list their staff, edit roles, and deactivate or reactivate accounts. Admin changes and automatic expiries are written to the audit log, and hospital staff see the system events for their own hospital. Existing databases need `python -m alembic upgrade head` for the audit log's hospital column.

### Reservations and donor check-in

Staff can cancel a single reservation before clinical release, and the search for a replacement resumes. Donors can record their last donation date and withdraw consent, which closes their open invitations and booked appointments. Check-in stores weight, blood pressure, pulse and temperature for the medical officer, and an eligible screening needs a completed questionnaire. Existing databases need `python -m alembic upgrade head` for the check-in columns.

### PIN code data

`backend/app/rules/pincodes.csv` holds one approximate point per Indian PIN code. It is derived from the [All India Pincode Directory](https://www.data.gov.in/resource/all-india-pincode-directory-till-last-month) published by the Department of Posts on data.gov.in, with gaps filled from [GeoNames](https://www.geonames.org) postal code data (CC BY 4.0).
