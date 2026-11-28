"""Auth: sessions, RBAC helpers."""
import secrets
from datetime import datetime, timedelta, timezone
from .db import get_conn, now_iso, new_uuid
from .crypto import verify_password

SESSION_DAYS = 7

def login(email, password):
    conn = get_conn()
    try:
        u = conn.execute("SELECT * FROM users WHERE email=? AND is_active=1", (email.strip().lower(),)).fetchone()
        if not u or not verify_password(password, u["password_hash"]):
            return None
        token = secrets.token_urlsafe(32)
        exp = (datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)).isoformat()
        conn.execute("INSERT INTO sessions(token,user_id,created_at,expires_at) VALUES(?,?,?,?)",
                     (token, u["id"], now_iso(), exp))
        conn.commit()
        return {"token": token, "user": {"id": u["id"], "email": u["email"], "full_name": u["full_name"], "role": u["role"], "candidate_id": u["candidate_id"]}}
    finally:
        conn.close()

def user_from_token(token):
    if not token:
        return None
    conn = get_conn()
    try:
        s = conn.execute("SELECT * FROM sessions WHERE token=?", (token,)).fetchone()
        if not s:
            return None
        if s["expires_at"] < now_iso():
            conn.execute("DELETE FROM sessions WHERE token=?", (token,))
            conn.commit()
            return None
        u = conn.execute("SELECT id,email,full_name,role,candidate_id FROM users WHERE id=?", (s["user_id"],)).fetchone()
        return dict(u) if u else None
    finally:
        conn.close()

def logout(token):
    conn = get_conn()
    try:
        conn.execute("DELETE FROM sessions WHERE token=?", (token,))
        conn.commit()
    finally:
        conn.close()

def require_role(user, *roles):
    return user is not None and user["role"] in roles

def can_access_candidate(user, candidate_db_id):
    if not user:
        return False
    if user["role"] == "admin":
        return True
    return user.get("candidate_id") == candidate_db_id
