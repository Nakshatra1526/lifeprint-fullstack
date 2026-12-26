import os, re, json, hmac, hashlib, secrets, sqlite3, time
from pathlib import Path
from typing import Optional
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

from fastapi import FastAPI, HTTPException, Depends, Header
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
APP_SECRET = os.getenv("APP_SECRET", "local-development-secret-change-me")
if APP_SECRET == "local-development-secret-change-me" and os.getenv("RENDER"):
    raise RuntimeError("Set APP_SECRET in the production environment.")

app = FastAPI(title="LIFEPRINT API", version="1.0.0",
              description="Responsibility-triggered life protection discovery demo")

def db():
    # SQLite is used for local development. PostgreSQL is supported in production.
    if DATABASE_URL.startswith("postgres://"):
        url = DATABASE_URL.replace("postgres://", "postgresql://", 1)
    else:
        url = DATABASE_URL
    if url.startswith("postgresql://"):
        import psycopg
        conn = psycopg.connect(url)
        conn.row_factory = psycopg.rows.dict_row
        return conn, True
    conn = sqlite3.connect(DATA_DIR / "lifeprint.db")
    conn.row_factory = sqlite3.Row
    return conn, False

def execute(conn, pg, sql, params=()):
    if pg:
        # Convert SQLite-style placeholders for psycopg.
        sql = sql.replace("?", "%s")
    return conn.execute(sql, params)

def init_db():
    conn, pg = db()
    if pg:
        statements = [
          """CREATE TABLE IF NOT EXISTS users (
             id SERIAL PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
             password_hash TEXT NOT NULL, created_at BIGINT NOT NULL)""",
          """CREATE TABLE IF NOT EXISTS profiles (
             user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
             age INTEGER, occupation TEXT, monthly_income REAL, currency TEXT DEFAULT 'INR',
             updated_at BIGINT NOT NULL)""",
          """CREATE TABLE IF NOT EXISTS milestones (
             id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
             title TEXT NOT NULL, target_year INTEGER, notes TEXT DEFAULT '')""",
          """CREATE TABLE IF NOT EXISTS responsibilities (
             id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
             title TEXT NOT NULL, amount REAL DEFAULT 0, kind TEXT DEFAULT 'commitment',
             dependants INTEGER DEFAULT 0, notes TEXT DEFAULT '')""",
          """CREATE TABLE IF NOT EXISTS passports (
             user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
             payload TEXT NOT NULL, updated_at BIGINT NOT NULL)"""
        ]
    else:
        statements = [
          """CREATE TABLE IF NOT EXISTS users (
             id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
             password_hash TEXT NOT NULL, created_at INTEGER NOT NULL)""",
          """CREATE TABLE IF NOT EXISTS profiles (
             user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
             age INTEGER, occupation TEXT, monthly_income REAL, currency TEXT DEFAULT 'INR',
             updated_at INTEGER NOT NULL)""",
          """CREATE TABLE IF NOT EXISTS milestones (
             id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
             title TEXT NOT NULL, target_year INTEGER, notes TEXT DEFAULT '')""",
          """CREATE TABLE IF NOT EXISTS responsibilities (
             id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
             title TEXT NOT NULL, amount REAL DEFAULT 0, kind TEXT DEFAULT 'commitment',
             dependants INTEGER DEFAULT 0, notes TEXT DEFAULT '')""",
          """CREATE TABLE IF NOT EXISTS passports (
             user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
             payload TEXT NOT NULL, updated_at INTEGER NOT NULL)"""
        ]
    for s in statements: conn.execute(s)
    conn.commit()
    conn.close()

@app.on_event("startup")
def startup():
    init_db()

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 240000)
    return salt.hex() + "$" + digest.hex()

def verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, digest_hex = stored.split("$", 1)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), 240000)
        return hmac.compare_digest(digest.hex(), digest_hex)
    except Exception:
        return False

def make_token(user_id: int) -> str:
    payload = f"{user_id}.{int(time.time()) + 60*60*24*7}"
    sig = hmac.new(APP_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return payload + "." + sig

def current_user(authorization: Optional[str] = Header(default=None)):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Please log in to continue.")
    token = authorization.split(" ", 1)[1]
    try:
        uid, expiry, sig = token.split(".", 2)
        payload = uid + "." + expiry
        expected = hmac.new(APP_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected) or int(expiry) < int(time.time()):
            raise ValueError()
        return int(uid)
    except Exception:
        raise HTTPException(401, "Your session has expired. Please log in again.")

class AuthIn(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=80)
    email: str
    password: str = Field(min_length=8, max_length=128)

class ProfileIn(BaseModel):
    age: Optional[int] = Field(default=None, ge=18, le=100)
    occupation: str = Field(default="", max_length=100)
    monthly_income: Optional[float] = Field(default=None, ge=0, le=100000000)
    currency: str = Field(default="INR", max_length=5)

class MilestoneIn(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    target_year: Optional[int] = Field(default=None, ge=2026, le=2100)
    notes: str = Field(default="", max_length=500)

class ResponsibilityIn(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    amount: float = Field(default=0, ge=0, le=1000000000)
    kind: str = Field(default="commitment", max_length=30)
    dependants: int = Field(default=0, ge=0, le=50)
    notes: str = Field(default="", max_length=500)

class SimulateIn(BaseModel):
    monthly_support: float = Field(ge=0, le=100000000)
    years: int = Field(ge=1, le=60)
    outstanding_liabilities: float = Field(default=0, ge=0, le=1000000000)
    existing_cover: float = Field(default=0, ge=0, le=1000000000)

class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=1500)

def rows(conn, pg, sql, params=()):
    return [dict(r) for r in execute(conn, pg, sql, params).fetchall()]

def user_record(uid):
    conn, pg = db()
    r = execute(conn, pg, "SELECT id,name,email,created_at FROM users WHERE id=?", (uid,)).fetchone()
    conn.close()
    if not r: raise HTTPException(404, "Account not found.")
    return dict(r)

@app.get("/api/health")
def health():
    return {"status":"ok","service":"LIFEPRINT","database":"postgresql" if DATABASE_URL.startswith(("postgres://","postgresql://")) else "sqlite"}

@app.post("/api/auth/register")
def register(body: AuthIn):
    if not body.name: raise HTTPException(422, "Name is required.")
    email = body.email.strip().lower()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise HTTPException(422, "Enter a valid email address.")
    conn, pg = db()
    try:
        cur = execute(conn, pg, "INSERT INTO users(name,email,password_hash,created_at) VALUES(?,?,?,?)" + (" RETURNING id" if pg else ""),
                      (body.name.strip(), email, hash_password(body.password), int(time.time())))
        uid = cur.fetchone()["id"] if pg else cur.lastrowid
        execute(conn, pg, "INSERT INTO profiles(user_id,updated_at) VALUES(?,?)", (uid, int(time.time())))
        conn.commit()
    except Exception:
        conn.rollback()
        raise HTTPException(409, "An account with this email may already exist.")
    finally: conn.close()
    return {"token":make_token(uid),"user":user_record(uid)}

@app.post("/api/auth/login")
def login(body: AuthIn):
    email = body.email.strip().lower()
    conn, pg = db()
    r = execute(conn, pg, "SELECT * FROM users WHERE email=?", (email,)).fetchone()
    conn.close()
    if not r or not verify_password(body.password, r["password_hash"]):
        raise HTTPException(401, "Email or password is incorrect.")
    return {"token":make_token(r["id"]),"user":user_record(r["id"])}

@app.get("/api/me")
def me(uid: int = Depends(current_user)):
    return user_record(uid)

@app.get("/api/dashboard")
def dashboard(uid: int = Depends(current_user)):
    conn, pg = db()
    p = execute(conn, pg, "SELECT * FROM profiles WHERE user_id=?", (uid,)).fetchone()
    ms = rows(conn, pg, "SELECT * FROM milestones WHERE user_id=? ORDER BY target_year,id", (uid,))
    rs = rows(conn, pg, "SELECT * FROM responsibilities WHERE user_id=? ORDER BY id DESC", (uid,))
    passport = execute(conn, pg, "SELECT payload,updated_at FROM passports WHERE user_id=?", (uid,)).fetchone()
    conn.close()
    return {"profile":dict(p) if p else {}, "milestones":ms, "responsibilities":rs,
            "passport":json.loads(passport["payload"]) if passport else None}

@app.put("/api/profile")
def update_profile(body: ProfileIn, uid: int = Depends(current_user)):
    conn, pg = db()
    execute(conn, pg, """UPDATE profiles SET age=?,occupation=?,monthly_income=?,currency=?,updated_at=? WHERE user_id=?""",
            (body.age,body.occupation,body.monthly_income,body.currency,int(time.time()),uid))
    conn.commit(); conn.close()
    return {"ok":True,"profile":body.model_dump()}

@app.post("/api/milestones")
def add_milestone(body: MilestoneIn, uid: int = Depends(current_user)):
    conn, pg = db()
    cur = execute(conn, pg, "INSERT INTO milestones(user_id,title,target_year,notes) VALUES(?,?,?,?)" + (" RETURNING id" if pg else ""),
                  (uid,body.title,body.target_year,body.notes))
    mid = cur.fetchone()["id"] if pg else cur.lastrowid
    conn.commit(); conn.close()
    return {"id":mid, **body.model_dump()}

@app.delete("/api/milestones/{mid}")
def delete_milestone(mid: int, uid: int = Depends(current_user)):
    conn, pg = db()
    cur = execute(conn, pg, "DELETE FROM milestones WHERE id=? AND user_id=?", (mid,uid))
    conn.commit(); count = cur.rowcount; conn.close()
    if not count: raise HTTPException(404,"Milestone not found.")
    return {"ok":True}

@app.post("/api/responsibilities")
def add_responsibility(body: ResponsibilityIn, uid: int = Depends(current_user)):
    conn, pg = db()
    cur = execute(conn, pg, """INSERT INTO responsibilities(user_id,title,amount,kind,dependants,notes)
                                VALUES(?,?,?,?,?,?)""" + (" RETURNING id" if pg else ""),
                  (uid,body.title,body.amount,body.kind,body.dependants,body.notes))
    rid = cur.fetchone()["id"] if pg else cur.lastrowid
    conn.commit(); conn.close()
    return {"id":rid, **body.model_dump()}

@app.delete("/api/responsibilities/{rid}")
def delete_responsibility(rid: int, uid: int = Depends(current_user)):
    conn, pg = db()
    cur = execute(conn, pg, "DELETE FROM responsibilities WHERE id=? AND user_id=?", (rid,uid))
    conn.commit(); count = cur.rowcount; conn.close()
    if not count: raise HTTPException(404,"Responsibility not found.")
    return {"ok":True}

@app.post("/api/simulator")
def simulator(body: SimulateIn, uid: int = Depends(current_user)):
    support = body.monthly_support * 12 * body.years
    total = support + body.outstanding_liabilities
    gap = max(0, total - body.existing_cover)
    return {"annual_support":body.monthly_support*12, "support_horizon":support,
            "liabilities":body.outstanding_liabilities, "illustrative_total_need":total,
            "existing_cover":body.existing_cover, "illustrative_gap":gap,
            "assumptions":["Monthly support remains constant for the selected period.",
                           "No inflation, investment returns, taxes or discounting are included.",
                           "This is an educational arithmetic illustration, not an insurance recommendation."]}

@app.post("/api/passport")
def build_passport(uid: int = Depends(current_user)):
    conn, pg = db()
    user = execute(conn, pg, "SELECT name FROM users WHERE id=?", (uid,)).fetchone()
    profile = execute(conn, pg, "SELECT * FROM profiles WHERE user_id=?", (uid,)).fetchone()
    milestones = rows(conn, pg, "SELECT title,target_year FROM milestones WHERE user_id=? ORDER BY target_year", (uid,))
    responsibilities = rows(conn, pg, "SELECT title,amount,kind,dependants FROM responsibilities WHERE user_id=?", (uid,))
    passport = {"name":user["name"],"generated_at":int(time.time()),
                "profile":dict(profile) if profile else {},
                "life_milestones":milestones,"declared_responsibilities":responsibilities,
                "review_prompts":["Check whether your existing life cover reflects your current responsibilities.",
                                  "Review major changes in dependants, liabilities or income.",
                                  "Discuss individual suitability with an authorised life-insurance professional."],
                "disclaimer":"This passport is based only on information you entered. It is educational, not a policy, quote, underwriting decision or personalised financial recommendation."}
    execute(conn, pg, """INSERT INTO passports(user_id,payload,updated_at) VALUES(?,?,?)
                         ON CONFLICT(user_id) DO UPDATE SET payload=excluded.payload,updated_at=excluded.updated_at""",
            (uid,json.dumps(passport),int(time.time())))
    conn.commit(); conn.close()
    return passport

def fallback_answer(message):
    m = message.lower()
    if any(w in m for w in ["term", "life insurance", "cover", "protection"]):
        return ("Life insurance is designed to provide a benefit to nominated beneficiaries if the insured person dies during the policy term, subject to policy terms. "
                "Start by listing people who depend on you, major liabilities and any existing cover. Compare policy wording and exclusions, and speak with an authorised adviser before deciding.")
    if any(w in m for w in ["responsib", "depend", "loan", "milestone"]):
        return ("A change in dependants, a new loan, or a major family commitment can be a useful prompt to review protection. "
                "LIFEPRINT records what you declare; it does not determine whether you need a policy.")
    if any(w in m for w in ["passport", "summary"]):
        return ("Your Protection Passport summarises the milestones and responsibilities you entered, plus review prompts. "
                "Generate it from the Passport screen after saving your details.")
    return ("I can explain life-insurance concepts, help organise declared responsibilities, and explain the simulator assumptions. "
            "I cannot predict mortality, quote premiums, underwrite, guarantee outcomes or replace an authorised adviser.")

@app.post("/api/lumi")
def lumi(body: ChatIn, uid: int = Depends(current_user)):
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return {"reply":fallback_answer(body.message),"mode":"demo_fallback",
                "notice":"No AI API key is configured. This is a rule-based educational fallback."}
    model = os.getenv("OPENAI_MODEL","gpt-4o-mini")
    system = ("You are Lumi, LIFEPRINT's educational life-insurance explainer. "
              "Use plain language. Do not provide personalised financial advice, recommend a specific policy, "
              "predict death, set premiums, underwrite, or guarantee outcomes. Explain uncertainty and encourage "
              "consulting an authorised life-insurance professional. Do not request sensitive identity or bank data.")
    payload = json.dumps({"model":model,"messages":[{"role":"system","content":system},
                          {"role":"user","content":body.message}],"temperature":0.4,"max_tokens":350}).encode()
    req = Request("https://api.openai.com/v1/chat/completions", data=payload,
                  headers={"Authorization":"Bearer "+api_key,"Content-Type":"application/json"})
    try:
        with urlopen(req, timeout=20) as response:
            data = json.loads(response.read().decode())
        reply = data["choices"][0]["message"]["content"]
        return {"reply":reply,"mode":"ai"}
    except Exception:
        return {"reply":fallback_answer(body.message),"mode":"demo_fallback",
                "notice":"AI service was unavailable; showing the educational fallback response."}

@app.get("/")
def home():
    return FileResponse(ROOT / "app" / "static" / "index.html")

app.mount("/static", StaticFiles(directory=ROOT / "app" / "static"), name="static")
