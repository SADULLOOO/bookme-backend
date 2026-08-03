import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.core.rate_limit import limiter
from app.core.security import create_access_token, create_refresh_token, decode_token
from app.models.enums import OtpPurpose
from app.models.user import User
from app.schemas.auth import (
    EmailChangeConfirmRequest,
    EmailChangeRequest,
    EmailConfirmRequest,
    ForgotPasswordRequest,
    LoginRequest,
    RefreshRequest,
    ResendConfirmationRequest,
    ResetPasswordRequest,
    TokenResponse,
    VerifyResetCodeRequest,
    VerifyResetCodeResponse,
)
from app.schemas.user import UserCreate, UserOut, UserUpdate
from app.services import application_service, auth_service, otp_service
from app.services.email_service import send_confirmation_email, send_email_change_email, send_password_reset_email

router = APIRouter(prefix="/auth", tags=["auth"])


def _issue_tokens(user: User) -> TokenResponse:
    return TokenResponse(
        access_token=create_access_token(user.id), refresh_token=create_refresh_token(user.id, user.token_version)
    )


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
@limiter.limit("5/hour")
async def register(
    request: Request, data: UserCreate, background_tasks: BackgroundTasks, db: AsyncSession = Depends(get_db)
):
    user = await auth_service.register_user(db, data)
    if data.staff_application is not None:
        await application_service.create_staff_application(db, user, data.staff_application)
    elif data.business_application is not None:
        await application_service.create_business_application(db, user, data.business_application)
    code = await otp_service.issue_otp(
        db, user, OtpPurpose.EMAIL_CONFIRM, settings.email_confirm_code_expire_minutes
    )
    background_tasks.add_task(send_confirmation_email, user.email, user.full_name, code)
    return user


@router.post("/login", response_model=TokenResponse)
@limiter.limit("10/minute")
async def login(request: Request, data: LoginRequest, db: AsyncSession = Depends(get_db)):
    user = await auth_service.authenticate_user(db, data.email, data.password)
    return _issue_tokens(user)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(data: RefreshRequest, db: AsyncSession = Depends(get_db)):
    try:
        payload = decode_token(data.refresh_token)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token")

    if payload.get("type") != "refresh":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token type")

    user = await db.get(User, uuid.UUID(payload["sub"]))
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive")

    if payload.get("ver") != user.token_version:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="This session has been logged out")

    return _issue_tokens(user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    await auth_service.logout(db, current_user)


@router.get("/me", response_model=UserOut)
async def me(current_user: User = Depends(get_current_user)):
    return current_user


@router.patch("/me", response_model=UserOut)
async def update_me(
    data: UserUpdate, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    return await auth_service.update_profile(db, current_user, data)


@router.post("/change-email/request", status_code=status.HTTP_202_ACCEPTED)
@limiter.limit("3/minute")
async def request_email_change(
    request: Request,
    data: EmailChangeRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    code = await auth_service.request_email_change(db, current_user, data.new_email)
    background_tasks.add_task(send_email_change_email, data.new_email, current_user.full_name, code)
    return {"detail": "A confirmation code has been sent to the new email address."}


@router.post("/change-email/confirm", response_model=UserOut)
@limiter.limit("10/minute")
async def confirm_email_change(
    request: Request,
    data: EmailChangeConfirmRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await auth_service.confirm_email_change(db, current_user, data.code)


@router.post("/confirm-email", response_model=UserOut)
@limiter.limit("10/minute")
async def confirm_email_endpoint(request: Request, data: EmailConfirmRequest, db: AsyncSession = Depends(get_db)):
    return await auth_service.confirm_email(db, data.email, data.code)


@router.post("/resend-confirmation", status_code=status.HTTP_202_ACCEPTED)
@limiter.limit("3/minute")
async def resend_confirmation(
    request: Request,
    data: ResendConfirmationRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    user = await auth_service.get_user_by_email(db, data.email)
    if user is not None and not user.is_email_verified:
        code = await otp_service.issue_otp(
            db, user, OtpPurpose.EMAIL_CONFIRM, settings.email_confirm_code_expire_minutes
        )
        background_tasks.add_task(send_confirmation_email, user.email, user.full_name, code)
    return {"detail": "If the account exists and is unverified, a confirmation code has been sent."}


@router.post("/forgot-password", status_code=status.HTTP_202_ACCEPTED)
@limiter.limit("5/minute")
async def forgot_password(
    request: Request,
    data: ForgotPasswordRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    user = await auth_service.get_user_by_email(db, data.email)
    if user is not None:
        code = await otp_service.issue_otp(
            db, user, OtpPurpose.PASSWORD_RESET, settings.password_reset_code_expire_minutes
        )
        background_tasks.add_task(send_password_reset_email, user.email, user.full_name, code)
    return {"detail": "If the account exists, a password reset code has been sent."}


@router.post("/verify-reset-code", response_model=VerifyResetCodeResponse)
@limiter.limit("10/minute")
async def verify_reset_code_endpoint(
    request: Request, data: VerifyResetCodeRequest, db: AsyncSession = Depends(get_db)
):
    reset_token = await auth_service.verify_reset_code(db, data.email, data.code)
    return VerifyResetCodeResponse(reset_token=reset_token)


@router.post("/reset-password", response_model=UserOut)
@limiter.limit("5/minute")
async def reset_password_endpoint(request: Request, data: ResetPasswordRequest, db: AsyncSession = Depends(get_db)):
    return await auth_service.reset_password(db, data.reset_token, data.new_password)
