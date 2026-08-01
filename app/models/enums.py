import enum


class MembershipRole(str, enum.Enum):
    OWNER = "owner"
    ADMIN = "admin"
    STAFF = "staff"
    CLIENT = "client"


class BookingStatus(str, enum.Enum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    NO_SHOW = "no_show"


class ScheduleExceptionType(str, enum.Enum):
    DAY_OFF = "day_off"
    VACATION = "vacation"
    HOLIDAY = "holiday"
    CUSTOM_HOURS = "custom_hours"


class NotificationChannel(str, enum.Enum):
    EMAIL = "email"
    SMS = "sms"
    PUSH = "push"


class NotificationEvent(str, enum.Enum):
    BOOKING_CREATED = "booking_created"
    BOOKING_REMINDER = "booking_reminder"
    BOOKING_REMINDER_EARLY = "booking_reminder_early"
    BOOKING_CANCELLED = "booking_cancelled"
    EMAIL_CONFIRMATION = "email_confirmation"
    PASSWORD_RESET = "password_reset"
    WAITLIST_AVAILABLE = "waitlist_available"


class NotificationStatus(str, enum.Enum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"


class OtpPurpose(str, enum.Enum):
    EMAIL_CONFIRM = "email_confirm"
    PASSWORD_RESET = "password_reset"
    EMAIL_CHANGE = "email_change"


class WaitlistStatus(str, enum.Enum):
    WAITING = "waiting"
    NOTIFIED = "notified"
    CONVERTED = "converted"
    CANCELLED = "cancelled"


class DepositStatus(str, enum.Enum):
    NOT_REQUIRED = "not_required"
    PENDING = "pending"
    PAID = "paid"
    FAILED = "failed"
    REFUNDED = "refunded"
