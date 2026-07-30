import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password, verify_password
from app.models.enums import OtpPurpose
from app.models.otp import OtpCode
from app.models.user import User

MAX_ATTEMPTS = 5


def _generate_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


async def issue_otp(db: AsyncSession, user: User, purpose: OtpPurpose, expire_minutes: int) -> str:
    result = await db.execute(
        select(OtpCode).where(
            OtpCode.user_id == user.id,
            OtpCode.purpose == purpose,
            OtpCode.consumed_at.is_(None),
        )
    )
    now = datetime.now(timezone.utc)
    for old in result.scalars():
        old.consumed_at = now

    code = _generate_code()
    db.add(
        OtpCode(
            user_id=user.id,
            purpose=purpose,
            code_hash=hash_password(code),
            expires_at=now + timedelta(minutes=expire_minutes),
        )
    )
    await db.commit()
    return code


async def verify_otp(db: AsyncSession, user: User, purpose: OtpPurpose, code: str) -> None:
    result = await db.execute(
        select(OtpCode)
        .where(
            OtpCode.user_id == user.id,
            OtpCode.purpose == purpose,
            OtpCode.consumed_at.is_(None),
        )
        .order_by(OtpCode.created_at.desc())
    )
    otp = result.scalars().first()

    if otp is None or otp.expires_at < datetime.now(timezone.utc):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Incorrect or expired code")

    if otp.attempts >= MAX_ATTEMPTS:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Too many incorrect attempts")

    if not verify_password(code, otp.code_hash):
        otp.attempts += 1
        await db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Incorrect or expired code")

    otp.consumed_at = datetime.now(timezone.utc)
    await db.commit()
