---
name: review-first-pr
description: Reviews the first pull request of the Emergency Blood Coordination Network (PostgreSQL configuration and JWT login). Checks scope, secrets, database settings, password hashing, JWT and role checks, and tests, then reports findings by severity. Use when reviewing the first PR, branch feature/initial-setup, or the "Add PostgreSQL configuration and JWT login" change.
disable-model-invocation: true
---

# Review the first PR

The first PR must contain **only** PostgreSQL configuration and JWT login. Anything else is out of scope and should be flagged.

## Workflow

```
Review progress:
- [ ] 1. Get the diff
- [ ] 2. Check scope
- [ ] 3. Check secrets
- [ ] 4. Review database configuration
- [ ] 5. Review passwords and JWT
- [ ] 6. Run the tests
- [ ] 7. Write the report
```

### 1. Get the diff

Run from the repository root:

```bash
git diff --stat dev...HEAD
git diff dev...HEAD
```

If reviewing a pull request on GitHub, use its base (`dev`) and compare branch instead.

### 2. Check scope

Expected files (about 28):
- Root: `.gitignore`, `docker-compose.yml`
- `backend/.env.example`, `backend/requirements.txt`
- `backend/app/`: `main.py`, `core/` (config, deps, enums, security), `db/` (base, session), `models/`, `schemas/` (auth, common), `services/config_service.py`, `api/v1/` (auth, router)
- `backend/tests/`: `conftest.py`, `test_auth.py`, `test_passwords.py`

Flag as **out of scope** (Critical if it is code, Suggestion if it is a doc):
- `frontend/`, other routers (requests, inventory, donors, offers, transfers, share, ai, audit, notifications), jobs or scheduler, Groq or assistant code, seed scripts, `smoke_test.py`, the `.docx`, PDFs
- `README.md` changes unrelated to setup

`router.py` must register only `auth`. `main.py` must not start a scheduler.

### 3. Check secrets

Must never be in the diff:
- `backend/.env`, `backend/demo_credentials.txt`, `*.db`, `.venv/`, `node_modules/`, `__pycache__/`
- API keys (search for `gsk_`, `sk-`, `GROQ`), real tokens, a hardcoded bcrypt hash

```bash
git diff dev...HEAD | rg -i "gsk_|sk-|groq|\$2b\$|BEGIN .*PRIVATE"
git diff --name-only dev...HEAD | rg "\.env$|demo_credentials|\.db$"
```

`.env.example` may only contain placeholders. `JWT_SECRET` there must be an obvious placeholder, and `.gitignore` must ignore `.env`, `demo_credentials.txt` and `*.db`.

### 4. Review database configuration

- `core/config.py`: settings come from `.env` through pydantic-settings; the default `database_url` matches `docker-compose.yml` (user, password, port 5433, database name); `.env.example` has the same values.
- `db/session.py`: one engine, `SessionLocal`, and a `get_db` dependency that always closes the session.
- `docker-compose.yml`: PostgreSQL 16, port mapping, healthcheck, named volume.
- `main.py`: tables are created on startup with `Base.metadata.create_all`; `/health` exists; CORS origins come from settings.
- Models: no model logic that belongs to later features; foreign keys and unique constraints look right (email unique, one role per `UserRole` row).

### 5. Review passwords and JWT

Passwords (`core/security.py`):
- bcrypt through passlib; salt is random per hash (the same password gives different hashes)
- strength rule: at least 10 characters, one letter, one digit
- `verify_password` compares with the stored hash and never with plain text
- no shared or hardcoded password anywhere in code, SQL or tests

JWT:
- token carries user id and roles, and has an expiry (`ACCESS_TOKEN_EXPIRE_MINUTES`)
- signed with `JWT_SECRET` and `JWT_ALGORITHM` from settings, never literals
- `decode_token` rejects bad or expired tokens with 401
- `get_current_user` loads the user from the database, rejects missing or inactive users, and does not trust roles from the token alone
- `require_roles(...)` returns 403 for a user without a listed role
- `/auth/login` gives the same 401 for an unknown email and a wrong password (no user enumeration), and does not log or return the password or hash
- `/auth/me` requires a valid token

### 6. Run the tests

```bash
cd backend
.venv\Scripts\python -m pytest -q tests
```

All tests must pass on a clean checkout of the branch. Tests must cover: login success with roles, another user's password rejected, old shared password rejected, `/auth/me` with no token, bad token and missing user, salted hashes, weak password rejected.

If PostgreSQL is available, also check the connection:

```bash
docker compose up -d
cd backend && .venv\Scripts\python -m uvicorn app.main:app --port 8000
# open http://127.0.0.1:8000/health and /docs
```

### 7. Write the report

Use this template:

```markdown
## Review: first PR (PostgreSQL configuration and JWT login)

**Verdict:** Approve / Approve with suggestions / Changes requested

### Scope
- In scope: ...
- Out of scope: ... (or "none")

### Findings
- 🔴 **Critical** (must fix): `path:line` - problem and fix
- 🟡 **Suggestion**: `path:line` - problem and fix
- 🟢 **Nice to have**: ...

### Checks
- [ ] Scope limited to database configuration and JWT login
- [ ] No secrets or generated files
- [ ] Database settings match docker-compose and .env.example
- [ ] bcrypt with random salt, strength rule enforced
- [ ] JWT expiry, signature settings and role checks correct
- [ ] Tests pass (N passed)
```

Severity guide:
- 🔴 Critical: secrets committed, shared or hardcoded password, auth bypass, wrong role check, code outside the agreed scope, failing tests
- 🟡 Suggestion: missing test for an edge case, weak default, unclear naming, config mismatch between files
- 🟢 Nice to have: style, docs, small refactors

Keep each finding short and point to the exact file and line. Do not push, merge or edit the branch unless the user asks.
