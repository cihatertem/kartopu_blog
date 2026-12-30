from django.core import signing
from django.test import TestCase, override_settings

from newsletter.tokens import (
    DEFAULT_MAX_FORM_SUBMIT_SECONDS,
    DEFAULT_MIN_FORM_SUBMIT_SECONDS,
    FORM_TS_SALT,
    is_form_timestamp_valid,
    make_form_timestamp_token,
    make_token,
    parse_token,
)


class TokenTests(TestCase):
    def test_make_token(self):
        email = "test@example.com"
        action = "subscribe"
        token = make_token(email, action)

        self.assertIsInstance(token, str)
        self.assertTrue(len(token) > 0)

        payload = parse_token(token, max_age=3600)
        self.assertEqual(payload, {"email": email, "action": action})

    def test_parse_token_success(self):
        email = "test@example.com"
        action = "subscribe"
        token = make_token(email, action)

        payload = parse_token(token, max_age=3600)
        self.assertEqual(payload, {"email": email, "action": action})

    def test_parse_token_expired(self):
        email = "test@example.com"
        action = "subscribe"
        token = make_token(email, action)

        with self.assertRaises(signing.SignatureExpired):
            parse_token(token, max_age=-1)

    def test_parse_token_invalid_signature(self):
        email = "test@example.com"
        action = "subscribe"
        token = make_token(email, action)

        invalid_token = token[:-1] + ("a" if token[-1] != "a" else "b")

        with self.assertRaises(signing.BadSignature):
            parse_token(invalid_token, max_age=3600)


class FormTimestampTokenTests(TestCase):
    def test_valid_elapsed_time(self):
        base = 1_700_000_000.0
        token = make_form_timestamp_token(now=base)

        self.assertTrue(
            is_form_timestamp_valid(
                token, now=base + DEFAULT_MIN_FORM_SUBMIT_SECONDS
            )
        )
        self.assertTrue(is_form_timestamp_valid(token, now=base + 60.0))

    def test_too_fast_rejected(self):
        base = 1_700_000_000.0
        token = make_form_timestamp_token(now=base)

        self.assertFalse(is_form_timestamp_valid(token, now=base))
        self.assertFalse(is_form_timestamp_valid(token, now=base + 2.999))

    def test_expired_rejected(self):
        base = 1_700_000_000.0
        token = make_form_timestamp_token(now=base)

        self.assertFalse(
            is_form_timestamp_valid(
                token, now=base + DEFAULT_MAX_FORM_SUBMIT_SECONDS + 1
            )
        )

    def test_future_timestamp_rejected(self):
        base = 1_700_000_000.0
        token = make_form_timestamp_token(now=base)

        self.assertFalse(is_form_timestamp_valid(token, now=base - 5.0))

    def test_missing_or_empty_token_rejected(self):
        self.assertFalse(is_form_timestamp_valid(None))
        self.assertFalse(is_form_timestamp_valid(""))
        self.assertFalse(is_form_timestamp_valid(12345))  # type: ignore[arg-type]

    def test_tampered_signature_rejected(self):
        base = 1_700_000_000.0
        token = make_form_timestamp_token(now=base)
        invalid_token = token[:-1] + ("a" if token[-1] != "a" else "b")

        self.assertFalse(is_form_timestamp_valid(invalid_token, now=base + 10.0))

    def test_cross_salt_token_rejected(self):
        base = 1_700_000_000.0
        confirm_token = make_token("test@example.com", "subscribe")

        self.assertFalse(is_form_timestamp_valid(confirm_token, now=base + 10.0))

    def test_non_integer_payload_rejected(self):
        bad_token = signing.Signer(salt=FORM_TS_SALT).sign("not-a-timestamp")

        self.assertFalse(is_form_timestamp_valid(bad_token))

    @override_settings(
        NEWSLETTER_MIN_FORM_SUBMIT_SECONDS=10,
        NEWSLETTER_MAX_FORM_SUBMIT_SECONDS=30,
    )
    def test_settings_overrides_respected(self):
        base = 1_700_000_000.0
        token = make_form_timestamp_token(now=base)

        self.assertFalse(is_form_timestamp_valid(token, now=base + 5.0))
        self.assertTrue(is_form_timestamp_valid(token, now=base + 15.0))
        self.assertFalse(is_form_timestamp_valid(token, now=base + 31.0))
