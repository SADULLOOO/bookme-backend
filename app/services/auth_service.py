import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_password_reset_session_token, decode_token, hash_password, verify_password
from app.models.enums import OtpPurpose
from app.models.user import User
from app.schemas.user import UserCreate
from app.services import otp_service


async def get_user_by_email(db: AsyncSession, email: str) -> User | None:
    result = await db.execute(select(User).where(User.email == email))
    return result.scalar_one_or_none()


async def register_user(db: AsyncSession, data: UserCreate) -> User:
    if await get_user_by_email(db, data.email) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")

    user = User(
        email=data.email,
        password_hash=hash_password(data.password),
        full_name=data.full_name,
        phone=data.phone,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def authenticate_user(db: AsyncSession, email: str, password: str) -> User:
    user = await get_user_by_email(db, email)
    if user is None or not verify_password(password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is deactivated")
    return user


async def confirm_email(db: AsyncSession, email: str, code: str) -> User:
    user = await get_user_by_email(db, email)
    if user is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Incorrect or expired code")

    await otp_service.verify_otp(db, user, OtpPurpose.EMAIL_CONFIRM, code)

    user.is_email_verified = True
    await db.commit()
    await db.refresh(user)
    return user


async def verify_reset_code(db: AsyncSession, email: str, code: str) -> str:
    user = await get_user_by_email(db, email)
    if user is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Incorrect or expired code")

    await otp_service.verify_otp(db, user, OtpPurpose.PASSWORD_RESET, code)

    return create_password_reset_session_token(user.id, user.password_hash)


async def reset_password(db: AsyncSession, reset_token: str, new_password: str) -> User:
    try:
        payload = decode_token(reset_token)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired reset session")

    if payload.get("type") != "password_reset_session":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid token type")

    user = await db.get(User, uuid.UUID(payload["sub"]))
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if payload.get("pwd_fp") != user.password_hash[-16:]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="This reset session has already been used"
        )

    user.password_hash = hash_password(new_password)
    await db.commit()
    await db.refresh(user)
    return user
