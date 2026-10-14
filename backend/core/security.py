import base64
import hashlib
import hmac
import os
import re
from datetime import datetime, timedelta, timezone


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=3, maxmem=64*1024*1024)
    return "scrypt$32768$8$3$" + base64.urlsafe_b64encode(salt).decode() + "$" + base64.urlsafe_b64encode(digest).decode()


def verify_password(password: str, encoded: str) -> bool:
    try:
        if not isinstance(encoded, str) or len(encoded) > 512 or len(password.encode()) > 1024:
            return False
        scheme, n, r, p, salt_raw, digest_raw = encoded.split("$")
        # Bounded parameters prevent corrupted DB values from allocating arbitrary
        # memory. Legacy hashes remain readable, new hashes use the stronger set.
        if scheme != "scrypt" or (n, r, p) not in {("32768", "8", "3"), ("16384", "8", "1")}:
            return False
        salt = base64.urlsafe_b64decode(salt_raw.encode())
        expected = base64.urlsafe_b64decode(digest_raw.encode())
        if len(salt) != 16 or len(expected) != 64:
            return False
        actual = hashlib.scrypt(password.encode(), salt=salt, n=int(n), r=int(r), p=int(p), maxmem=64*1024*1024)
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")


def valid_token(token: str | None) -> bool:
    return isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9_-]{43}", token) is not None


def expiry(days: int) -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=days)
