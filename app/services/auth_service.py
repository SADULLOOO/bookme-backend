import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import create_password_reset_session_token, decode_token, hash_password, verify_password
from app.models.enums import OtpPurpose
from app.models.user import User
from app.schemas.user import UserCreate, UserUpdate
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
    if user.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account no longer exists")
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


async def update_profile(db: AsyncSession, user: User, data: UserUpdate) -> User:
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(user, field, value)
    await db.commit()
    await db.refresh(user)
    return user


async def logout(db: AsyncSession, user: User) -> None:
    # No server-side token store, so revocation is "bump the version everyone's
    # refresh token was stamped with" — this logs the user out on every device,
    # not just the current session.
    user.token_version += 1
    await db.commit()


async def request_email_change(db: AsyncSession, user: User, new_email: str) -> str:
    if new_email == user.email:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This is already your email")
    if await get_user_by_email(db, new_email) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")

    user.pending_email = new_email
    await db.commit()
    return await otp_service.issue_otp(db, user, OtpPurpose.EMAIL_CHANGE, settings.email_change_code_expire_minutes)


async def confirm_email_change(db: AsyncSession, user: User, code: str) -> User:
    if user.pending_email is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No email change is pending")

    await otp_service.verify_otp(db, user, OtpPurpose.EMAIL_CHANGE, code)

    if await get_user_by_email(db, user.pending_email) is not None:
        user.pending_email = None
        await db.commit()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")

    user.email = user.pending_email
    user.pending_email = None
    await db.commit()
    await db.refresh(user)
    return user
