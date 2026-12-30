import time

from django.conf import settings
from django.core import signing


TOKEN_SALT = "newsletter"
FORM_TS_SALT = "newsletter-form-ts"
DEFAULT_MIN_FORM_SUBMIT_SECONDS = 3
DEFAULT_MAX_FORM_SUBMIT_SECONDS = 60 * 60 * 24


def make_token(email: str, action: str) -> str:
    payload = {"email": email, "action": action}
    return signing.dumps(payload, salt=TOKEN_SALT)


def parse_token(token: str, max_age: int):
    return signing.loads(token, salt=TOKEN_SALT, max_age=max_age)


def make_form_timestamp_token(now: float | None = None) -> str:
    timestamp_ms = int((time.time() if now is None else now) * 1000)
    return signing.Signer(salt=FORM_TS_SALT).sign(str(timestamp_ms))


def is_form_timestamp_valid(
    token: str | None,
    *,
    min_age: float | None = None,
    max_age: float | None = None,
    now: float | None = None,
) -> bool:
    if not token or not isinstance(token, str):
        return False

    min_seconds = (
        min_age
        if min_age is not None
        else getattr(
            settings,
            "NEWSLETTER_MIN_FORM_SUBMIT_SECONDS",
            DEFAULT_MIN_FORM_SUBMIT_SECONDS,
        )
    )
    max_seconds = (
        max_age
        if max_age is not None
        else getattr(
            settings,
            "NEWSLETTER_MAX_FORM_SUBMIT_SECONDS",
            DEFAULT_MAX_FORM_SUBMIT_SECONDS,
        )
    )

    try:
        raw_timestamp_ms = signing.Signer(salt=FORM_TS_SALT).unsign(token)
        issued_at = int(raw_timestamp_ms) / 1000.0
    except (signing.BadSignature, ValueError):
        return False

    elapsed = (time.time() if now is None else now) - issued_at
    return min_seconds <= elapsed <= max_seconds
