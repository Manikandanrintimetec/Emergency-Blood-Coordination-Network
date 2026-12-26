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

Settings live in `backend/.env` (never committed). The assistant works without a key using a local fallback; set `GROQ_API_KEY` to use Groq.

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
| admin@citycare.test | City Care hospital admin |
| officer@harbor.test | Harbor officer (accept/reject offers) |
| officer@metro.test | Metro officer (accept/reject offers) |
| admin@ebcn.test | Platform admin |
| donor.ab@ebcn.test | Donor |

## Demo flow

1. Login as **Priya** → Requests → create critical AB+ RED_CELLS need (e.g. 6 units).
2. Own City Care unit reserves; nearby hospitals get offers.
3. Login as **Harbor** / **Metro** → Offers → Accept (select units) or Reject.
4. Back as Priya → Request detail shows Hospital responses + shortage.
5. When shortage is 0, login as **Dr. Rao** → open request → Approve clinical release.

### Family tracking

A staff member issues a tracking link from the request page. The family opens `/track/<token>` without logging in and sees read-only status. Staff can replace or revoke the link.

### Donor-second (planned / normal, needed_by ≥ 72h)

1. Create a **normal** request with `needed_by` several days out; let hospital search exhaust or call `POST /api/v1/requests/{id}/donor-outreach`.
2. Login as `donor.ab@ebcn.test` → accept invitation + book slot.
3. Officer collects → unit Quarantined; MO records tests + clearance → reserve to request.
