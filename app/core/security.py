import uuid
from datetime import datetime, timedelta, timezone

from jose import JWTError, jwt
from passlib.context import CryptContext

from app.core.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    return pwd_context.verify(plain_password, password_hash)


def _create_token(
    subject: uuid.UUID, token_type: str, expires_delta: timedelta, extra_claims: dict | None = None
) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(subject),
        "type": token_type,
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
    }
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def create_access_token(user_id: uuid.UUID) -> str:
    return _create_token(user_id, "access", timedelta(minutes=settings.access_token_expire_minutes))


def create_refresh_token(user_id: uuid.UUID, token_version: int) -> str:
    # Embedding the user's current token_version makes logout effective: bumping
    # it server-side (see auth_service) makes every refresh token issued before
    # that point fail the "ver" check on /auth/refresh, with no token store needed.
    return _create_token(
        user_id, "refresh", timedelta(days=settings.refresh_token_expire_days), extra_claims={"ver": token_version}
    )


def create_password_reset_session_token(user_id: uuid.UUID, password_hash: str) -> str:
    # Issued only after the user proves control of their inbox via a verified OTP code.
    # Embedding a fingerprint of the current password hash makes the token single-use:
    # once the password changes, old reset session tokens stop matching.
    return _create_token(
        user_id,
        "password_reset_session",
        timedelta(minutes=settings.password_reset_session_expire_minutes),
        extra_claims={"pwd_fp": password_hash[-16:]},
    )


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    except JWTError as exc:
        raise ValueError("Invalid or expired token") from exc
