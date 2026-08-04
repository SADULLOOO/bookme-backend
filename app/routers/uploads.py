from fastapi import APIRouter, File, Request, UploadFile

from app.core.rate_limit import limiter
from app.schemas.upload import UploadOut
from app.services import upload_service

router = APIRouter(prefix="/uploads", tags=["uploads"])


@router.post("/cv", response_model=UploadOut)
@limiter.limit("10/hour")
async def upload_cv(request: Request, file: UploadFile = File(...)):
    # Deliberately no auth dependency — this is used from the registration
    # wizard, before an account exists yet, exactly like OTP-gated endpoints
    # elsewhere in this router set. Nothing sensitive is exposed: the
    # response is just a URL to a file that only becomes meaningful once
    # attached to a submitted application. Rate-limited since it's the one
    # unauthenticated write in this API surface.
    url = await upload_service.save_cv_upload(file)
    return UploadOut(url=url)
