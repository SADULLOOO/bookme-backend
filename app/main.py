from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.core.config import settings
from app.core.rate_limit import limiter
from app.core.scheduler import start_scheduler, stop_scheduler
from app.routers import (
    ai,
    analytics,
    applications,
    auth,
    bookings,
    branches,
    chat,
    members,
    notifications,
    organizations,
    phone_share,
    platform,
    public,
    reviews,
    schedule,
    services,
    staff,
    uploads,
    waitlist,
    webhooks,
)
from app.services.upload_service import UPLOAD_ROOT


@asynccontextmanager
async def lifespan(app: FastAPI):
    start_scheduler()
    yield
    stop_scheduler()


app = FastAPI(title="BookMe API", version="0.1.0", lifespan=lifespan)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serves uploaded CVs (and anything else placed under uploads/) — local disk
# storage, since no object storage is configured for this project yet.
# Mounted at /files, NOT /uploads — the uploads router below owns
# POST /uploads/cv, and a StaticFiles mount only ever answers GET/HEAD, so
# sharing the /uploads prefix would swallow that POST as a 405.
app.mount("/files", StaticFiles(directory=UPLOAD_ROOT), name="uploads")

app.include_router(auth.router)
app.include_router(organizations.router)
app.include_router(branches.router)
app.include_router(services.router)
app.include_router(staff.router)
app.include_router(schedule.router)
app.include_router(bookings.router)
app.include_router(bookings.my_bookings_router)
app.include_router(members.router)
app.include_router(public.router)
app.include_router(waitlist.router)
app.include_router(analytics.router)
app.include_router(ai.router)
app.include_router(webhooks.router)
app.include_router(reviews.router)
app.include_router(chat.router)
app.include_router(platform.router)
app.include_router(notifications.router)
app.include_router(phone_share.org_router)
app.include_router(phone_share.router)
app.include_router(applications.router)
app.include_router(uploads.router)


@app.get("/health")
async def health():
    return {"status": "ok"}
