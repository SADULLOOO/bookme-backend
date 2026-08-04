import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile, status

# <project root>/uploads — sits next to app/, alembic/, etc. Not proper
# object storage, but there's none configured for this project yet, and
# local disk is a real, working choice for a self-hosted single-server
# deployment (same tier this app runs at today).
UPLOAD_ROOT = Path(__file__).resolve().parent.parent.parent / "uploads"
CV_DIR = UPLOAD_ROOT / "cvs"
CV_DIR.mkdir(parents=True, exist_ok=True)

MAX_CV_SIZE_BYTES = 5 * 1024 * 1024  # 5MB
PDF_MAGIC = b"%PDF-"


async def save_cv_upload(file: UploadFile) -> str:
    """Validates and stores an applicant's CV as a real PDF file — not free
    text, so "Senior" can't just be typed by anyone (see the CV-must-be-a-
    real-file requirement). Returns the public URL path to store on the
    application row."""
    if file.content_type != "application/pdf":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="CV must be a PDF file")

    contents = await file.read()
    if len(contents) > MAX_CV_SIZE_BYTES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="CV file is too large (max 5MB)")
    if not contents.startswith(PDF_MAGIC):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="That file isn't a valid PDF")

    filename = f"{uuid.uuid4()}.pdf"
    (CV_DIR / filename).write_bytes(contents)
    return f"/files/cvs/{filename}"
