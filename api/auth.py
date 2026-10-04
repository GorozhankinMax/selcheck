import hashlib, hmac, json, os, time, base64
from urllib.parse import parse_qsl
from fastapi import HTTPException, Request
from sqlalchemy import select
from api.db.models import User


def verify_init_data(raw, token, clock=None):
    pairs = parse_qsl(raw, keep_blank_values=True, strict_parsing=True)
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate auth fields")
    data = dict(pairs)
    received = data.pop("hash", "")
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not received or not hmac.compare_digest(received, expected):
        raise ValueError("Bad Telegram signature")
    age = (clock or time.time()) - int(data["auth_date"])
    if age < -30 or age > 300:
        raise ValueError("Expired Telegram data")
    user = json.loads(data["user"])
    if not isinstance(user.get("id"), int):
        raise ValueError("Bad Telegram identity")
    return user


def signing_key():
    key = os.getenv("SESSION_SECRET", "")
    if len(key) < 32:
        raise RuntimeError("SESSION_SECRET must have at least 32 characters")
    return key.encode()


def issue(user):
    value = base64.urlsafe_b64encode(
        json.dumps({"sub": user.id, "exp": int(time.time()) + 43200}).encode()
    ).decode()
    return (
        value
        + "."
        + hmac.new(signing_key(), value.encode(), hashlib.sha256).hexdigest()
    )


def current(request, db):
    token = request.headers.get("authorization", "").removeprefix("Bearer ")
    try:
        value, sig = token.split(".")
        if not hmac.compare_digest(
            sig, hmac.new(signing_key(), value.encode(), hashlib.sha256).hexdigest()
        ):
            raise ValueError()
        payload = json.loads(base64.urlsafe_b64decode(value))
        user = db.get(User, payload["sub"])
        if payload["exp"] < time.time() or not user or not user.active:
            raise ValueError()
        return user
    except (ValueError, KeyError, TypeError):
        raise HTTPException(401, "Откройте SelCheck заново через Telegram")
