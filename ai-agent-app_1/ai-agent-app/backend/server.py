"""
Backend server for the AI Desktop Agent platform.

Responsibilities:
- User accounts (simple email+password, JWT sessions)
- Each user can register one or more "desktop agents" (devices)
- Desktop agent connects via WebSocket and streams task status/events
- Mobile PWA connects via WebSocket (same user) and receives those events live
- Push notifications sent to mobile when a task completes/fails (Web Push)
- Users can send commands/tasks from mobile -> backend -> desktop agent

Run:
    pip install -r requirements.txt
    uvicorn server:app --host 0.0.0.0 --port 8000 --reload

Notes:
- This uses an in-memory SQLite DB for simplicity. Swap DATABASE_URL for Postgres in production.
- For real push notifications you need VAPID keys (see generate_vapid_keys.py) and HTTPS.
"""

import os
from dotenv import load_dotenv
load_dotenv()

import json
import uuid
import datetime
from typing import Dict, List, Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Depends, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from passlib.context import CryptContext
from jose import jwt, JWTError
from sqlalchemy import create_engine, Column, String, DateTime, Text
from sqlalchemy.orm import declarative_base, sessionmaker, Session

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
SECRET_KEY = os.environ.get("APP_SECRET_KEY", "change-me-in-production")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_HOURS = 24 * 7
DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./agent_app.db")

VAPID_PUBLIC_KEY = os.environ.get("VAPID_PUBLIC_KEY", "")
VAPID_PRIVATE_KEY = os.environ.get("VAPID_PRIVATE_KEY", "")
VAPID_CLAIMS = {"sub": "mailto:you@example.com"}

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# ---------------------------------------------------------------------------
# DB setup
# ---------------------------------------------------------------------------
Base = declarative_base()
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False} if "sqlite" in DATABASE_URL else {})
SessionLocal = sessionmaker(bind=engine)


class User(Base):
    __tablename__ = "users"
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    email = Column(String, unique=True, index=True)
    hashed_password = Column(String)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class PushSubscription(Base):
    __tablename__ = "push_subscriptions"
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, index=True)
    subscription_json = Column(Text)  # raw browser PushSubscription object


class TaskEvent(Base):
    __tablename__ = "task_events"
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, index=True)
    task_id = Column(String, index=True)
    event_type = Column(String)  # started | step | screenshot | done | error
    payload = Column(Text)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


Base.metadata.create_all(engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------
def hash_password(p: str) -> str:
    return pwd_context.hash(p)


def verify_password(p: str, hashed: str) -> bool:
    return pwd_context.verify(p, hashed)


def create_access_token(user_id: str) -> str:
    expire = datetime.datetime.utcnow() + datetime.timedelta(hours=ACCESS_TOKEN_EXPIRE_HOURS)
    return jwt.encode({"sub": user_id, "exp": expire}, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> Optional[str]:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload.get("sub")
    except JWTError:
        return None


# ---------------------------------------------------------------------------
# Connection manager — routes events between desktop agents and mobile clients
# per user_id
# ---------------------------------------------------------------------------
class ConnectionManager:
    def __init__(self):
        # user_id -> list of websockets (could be 1 desktop + N mobile clients)
        self.connections: Dict[str, List[WebSocket]] = {}

    async def connect(self, user_id: str, ws: WebSocket):
        await ws.accept()
        self.connections.setdefault(user_id, []).append(ws)

    def disconnect(self, user_id: str, ws: WebSocket):
        if user_id in self.connections and ws in self.connections[user_id]:
            self.connections[user_id].remove(ws)

    async def broadcast_to_user(self, user_id: str, message: dict, exclude: Optional[WebSocket] = None):
        for ws in self.connections.get(user_id, []):
            if ws is exclude:
                continue
            try:
                await ws.send_json(message)
            except Exception:
                pass


manager = ConnectionManager()

# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------
app = FastAPI(title="AI Desktop Agent Platform")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # tighten in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ----- Schemas -----
class SignupRequest(BaseModel):
    email: str
    password: str


class LoginRequest(BaseModel):
    email: str
    password: str


class TaskRequest(BaseModel):
    instruction: str  # plain-English task for the agent, e.g. "Open Excel and total column B"


class PushSubRequest(BaseModel):
    subscription: dict


# ----- Auth endpoints -----
@app.post("/auth/signup")
def signup(req: SignupRequest, db: Session = Depends(get_db)):
    if db.query(User).filter_by(email=req.email).first():
        raise HTTPException(400, "Email already registered")
    user = User(email=req.email, hashed_password=hash_password(req.password))
    db.add(user)
    db.commit()
    token = create_access_token(user.id)
    return {"token": token, "user_id": user.id}


@app.post("/auth/login")
def login(req: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter_by(email=req.email).first()
    if not user or not verify_password(req.password, user.hashed_password):
        raise HTTPException(401, "Invalid credentials")
    token = create_access_token(user.id)
    return {"token": token, "user_id": user.id}


def current_user_id(token: str) -> str:
    user_id = decode_token(token)
    if not user_id:
        raise HTTPException(401, "Invalid or expired token")
    return user_id


# ----- Push notification subscription -----
@app.post("/push/subscribe")
def push_subscribe(req: PushSubRequest, token: str, db: Session = Depends(get_db)):
    user_id = current_user_id(token)
    sub = PushSubscription(user_id=user_id, subscription_json=json.dumps(req.subscription))
    db.add(sub)
    db.commit()
    return {"ok": True}


def send_push_to_user(user_id: str, title: str, body: str, db: Session):
    """Send a Web Push notification to all of the user's subscribed devices."""
    try:
        from pywebpush import webpush, WebPushException
    except ImportError:
        return  # pywebpush not installed; skip silently
    if not VAPID_PRIVATE_KEY:
        return
    subs = db.query(PushSubscription).filter_by(user_id=user_id).all()
    for sub in subs:
        try:
            webpush(
                subscription_info=json.loads(sub.subscription_json),
                data=json.dumps({"title": title, "body": body}),
                vapid_private_key=VAPID_PRIVATE_KEY,
                vapid_claims=VAPID_CLAIMS,
            )
        except Exception:
            pass


# ----- Task submission (from mobile -> desktop agent) -----
@app.post("/tasks")
async def create_task(req: TaskRequest, token: str, db: Session = Depends(get_db)):
    user_id = current_user_id(token)
    task_id = str(uuid.uuid4())
    event = TaskEvent(user_id=user_id, task_id=task_id, event_type="started",
                       payload=json.dumps({"instruction": req.instruction}))
    db.add(event)
    db.commit()
    # Push to the desktop agent's websocket so it starts working immediately
    await manager.broadcast_to_user(user_id, {
        "type": "new_task",
        "task_id": task_id,
        "instruction": req.instruction,
    })
    return {"task_id": task_id}


@app.get("/tasks/{task_id}/events")
def get_task_events(task_id: str, token: str, db: Session = Depends(get_db)):
    user_id = current_user_id(token)
    events = db.query(TaskEvent).filter_by(user_id=user_id, task_id=task_id).order_by(TaskEvent.created_at).all()
    return [{"type": e.event_type, "payload": json.loads(e.payload), "at": e.created_at.isoformat()} for e in events]


class RespondRequest(BaseModel):
    answer: str


@app.post("/tasks/{task_id}/respond")
async def respond_to_task(task_id: str, req: RespondRequest, token: str, db: Session = Depends(get_db)):
    """Called when the desktop agent asked a clarifying question (ask_user) and
    the human answers from their phone. Resumes the task on the desktop agent."""
    user_id = current_user_id(token)
    event = TaskEvent(user_id=user_id, task_id=task_id, event_type="user_response",
                       payload=json.dumps({"answer": req.answer}))
    db.add(event)
    db.commit()
    await manager.broadcast_to_user(user_id, {
        "type": "resume_task",
        "task_id": task_id,
        "answer": req.answer,
    })
    return {"ok": True}


# ----- WebSocket: both desktop agent and mobile PWA connect here -----
@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket, token: str, role: str = "mobile"):
    """
    role = "desktop" -> the desktop agent connecting to receive tasks and report status
    role = "mobile"  -> the phone/PWA connecting to receive live status updates
    """
    user_id = decode_token(token)
    if not user_id:
        await ws.close(code=4401)
        return

    await manager.connect(user_id, ws)
    db = SessionLocal()
    try:
        while True:
            data = await ws.receive_json()
            # Desktop agent reports progress -> store + relay to mobile clients
            if role == "desktop":
                event = TaskEvent(
                    user_id=user_id,
                    task_id=data.get("task_id", "unknown"),
                    event_type=data.get("type", "step"),
                    payload=json.dumps(data),
                )
                db.add(event)
                db.commit()

                # forward live to any connected mobile clients
                await manager.broadcast_to_user(user_id, data, exclude=ws)

                # push notification on completion/error even if phone app is closed
                if data.get("type") in ("done", "error"):
                    title = "Task finished" if data.get("type") == "done" else "Task failed"
                    send_push_to_user(user_id, title, data.get("message", ""), db)

            # Mobile sends a quick command (e.g. "stop", "pause") -> relay to desktop
            elif role == "mobile":
                await manager.broadcast_to_user(user_id, data, exclude=ws)

    except WebSocketDisconnect:
        manager.disconnect(user_id, ws)
    finally:
        db.close()


@app.get("/")
def health():
    return {"status": "ok"}
