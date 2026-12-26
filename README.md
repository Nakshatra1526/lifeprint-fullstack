# LIFEPRINT — Full-stack prototype

A full-stack educational prototype for the SBI Life IdeationX 3.0 concept:
**LIFEPRINT — Your Life Changes. Your Protection Should Evolve.**

## What's included
- Responsive web frontend served by FastAPI
- User registration and login
- Password hashing (PBKDF2-HMAC-SHA256) and signed 7-day bearer sessions
- Profile, life milestone and responsibility APIs
- Backend What-If Simulator
- Generated Protection Passport saved in the database
- Lumi educational assistant: optional OpenAI API integration, with a clearly disclosed rule-based fallback
- SQLite for local development; PostgreSQL support for deployment
- Render Blueprint (`render.yaml`)

## Run locally
Requires Python 3.11+.

```bash
python -m venv .venv
# macOS/Linux
source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1

pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000

The app works without an AI key. To enable actual Lumi model responses, set `OPENAI_API_KEY` in the environment on the server. Never put an API key in `index.html` or any browser-side JavaScript. `OPENAI_MODEL` defaults to `gpt-4o-mini` and can be changed to a model available to your API account.

## Deploy on Render
1. Create a GitHub repository and upload the contents of this folder to its root (the `app` folder, `requirements.txt`, `render.yaml`, etc. must be at the repository root).
2. In Render, choose **New → Blueprint** and connect the repository. Alternatively create a Python Web Service using the commands below.
3. If using the Blueprint, set `DATABASE_URL` to a PostgreSQL connection string in the service environment. Set `OPENAI_API_KEY` only if you want AI-powered Lumi.
4. Deploy. Render will use `render.yaml`; the service listens on `$PORT`.
5. Open the service URL. Health check: `/api/health`.

### Manual Render Web Service settings
- Runtime: Python
- Build command: `pip install -r requirements.txt`
- Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- Health check path: `/api/health`

### Database persistence
SQLite is convenient for local testing, but the filesystem of a typical hosted free web service may be ephemeral. For a deployed demo, use a PostgreSQL database and set `DATABASE_URL` to its **internal** connection URL where available. Do not assume the free web service includes a persistent disk or database.

## API overview
- `GET /api/health`
- `POST /api/auth/register`
- `POST /api/auth/login`
- `GET /api/me`
- `GET /api/dashboard`
- `PUT /api/profile`
- `POST /api/milestones` / `DELETE /api/milestones/{id}`
- `POST /api/responsibilities` / `DELETE /api/responsibilities/{id}`
- `POST /api/simulator`
- `POST /api/passport`
- `POST /api/lumi`

Interactive API documentation: `/docs`

## Important limitations before any real launch
This is a competition/demo starter, not a production insurance platform or a security/compliance audit. Before handling real users or sensitive data, add HTTPS-only deployment checks, email verification, password reset, rate limiting, CSRF/origin controls as appropriate, stronger session management/revocation, audit logging, backups, database migrations, monitoring, privacy/consent workflows, retention/deletion controls, security testing, and legal/compliance review. The demo intentionally does not collect government IDs, bank details, medical records, policy documents or payment information.

LIFEPRINT does not predict mortality, calculate premiums, underwrite, guarantee financial outcomes, issue policies or provide a personalised insurance recommendation. Any actual suitability assessment must follow approved insurer processes and authorised representatives.
