"""Password hashing + credential encryption (stdlib only).

Encryption: stream cipher keyed by SECRET_KEY/ENCRYPTION_KEY using SHA-256 counter mode.
For production, swap with AES-GCM (cryptography) — interface stays the same.
"""
import hashlib, hmac, os, base64, secrets

def _key():
    return os.environ.get("ENCRYPTION_KEY") or os.environ.get("SECRET_KEY") or "dev-only-change-me"

def hash_password(pw: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000)
    return f"pbkdf2_sha256$200000${salt}${dk.hex()}"

def verify_password(pw: str, stored: str) -> bool:
    try:
        _, iters, salt, expected = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), int(iters))
        return hmac.compare_digest(dk.hex(), expected)
    except Exception:
        return False

def _keystream(n: int) -> bytes:
    out = b""
    counter = 0
    while len(out) < n:
        out += hashlib.sha256((_key() + ":" + str(counter)).encode()).digest()
        counter += 1
    return out[:n]

def encrypt_text(plain: str) -> str:
    if not plain:
        return ""
    data = plain.encode()
    ks = _keystream(len(data))
    ct = bytes(a ^ b for a, b in zip(data, ks))
    return base64.urlsafe_b64encode(ct).decode()

def decrypt_text(enc: str) -> str:
    if not enc:
        return ""
    ct = base64.urlsafe_b64decode(enc.encode())
    ks = _keystream(len(ct))
    return bytes(a ^ b for a, b in zip(ct, ks)).decode()

def mask_secret(s: str) -> str:
    if not s:
        return ""
    if len(s) <= 4:
        return "••••"
    return s[:2] + "••••" + s[-2:]
