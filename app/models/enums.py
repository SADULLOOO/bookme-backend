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


class NotificationKind(str, enum.Enum):
    """In-app notification-center event types — distinct from NotificationEvent,
    which tracks outbound email delivery, not what shows in a user's bell."""

    BOOKING_CREATED = "booking_created"
    BOOKING_CONFIRMED = "booking_confirmed"
    BOOKING_CANCELLED = "booking_cancelled"
    BOOKING_COMPLETED = "booking_completed"
    NEW_MESSAGE = "new_message"
    WAITLIST_AVAILABLE = "waitlist_available"
    REVIEW_RECEIVED = "review_received"
    ROLE_CHANGED = "role_changed"
    STAFF_INVITED = "staff_invited"
    PHONE_SHARE_REQUESTED = "phone_share_requested"
    PHONE_SHARE_RESPONDED = "phone_share_responded"
    STAFF_APPLICATION_RECEIVED = "staff_application_received"
    STAFF_APPLICATION_APPROVED = "staff_application_approved"
    STAFF_APPLICATION_REJECTED = "staff_application_rejected"
    BUSINESS_APPLICATION_RECEIVED = "business_application_received"
    BUSINESS_APPLICATION_APPROVED = "business_application_approved"
    BUSINESS_APPLICATION_REJECTED = "business_application_rejected"
    STAFF_HIRED_PLATFORM_NOTICE = "staff_hired_platform_notice"


class PhoneShareStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    DECLINED = "declined"


class ApplicationStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
