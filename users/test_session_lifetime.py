"""A Django session is signed out 10 hours after signing in, as a browser's
sign-in token is. The rule is in `users/session_lifetime.py`.

The clock is moved by patching `timezone.now`, which the session store reads
for its own expiry too, so these cases see what a browser would.

Where a case saves the session on every request, it is because every save is
the moment Django counts the session's expiry from again. Without the saves the
store would expire the session by itself, and the case would not need the rule.
"""
from datetime import timedelta
from unittest import mock

from django.contrib.sessions.middleware import SessionMiddleware
from django.http import HttpResponse
from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone

from users.session_lifetime import SIGNED_IN_AT, SessionLifetimeMiddleware
from users.test_ibercivis_account_only import PASSWORD, WITH_GOOGLE, a_person
from users.test_ibercivis_account_sign_in import WHO_AM_I
from users.test_sign_in_token_client import GOOGLE_SIGN_IN, google_answers

ADMIN = '/admin/'
ADMIN_SIGN_IN = '/admin/login/'

TEN_HOURS = timedelta(hours=10)
NEARLY_TEN_HOURS = TEN_HOURS - timedelta(minutes=1)


class Clock:
    def __init__(self, case):
        self.now = timezone.now()
        patcher = mock.patch('django.utils.timezone.now', side_effect=lambda: self.now)
        patcher.start()
        case.addCleanup(patcher.stop)

    def tick(self, delta):
        self.now += delta


class AnAdminSession(TestCase):
    def setUp(self):
        # The address Google answers with in `google_answers`.
        self.staff = a_person('someone@openred.invalid', is_staff=True, is_superuser=True)
        self.clock = Clock(self)

    def sign_in(self):
        response = self.client.post(
            ADMIN_SIGN_IN, {'username': self.staff.username, 'password': PASSWORD, 'next': ADMIN},
        )
        self.assertRedirects(response, ADMIN)

    def assert_signed_in(self):
        self.assertEqual(self.client.get(ADMIN).status_code, 200)

    def assert_signed_out(self):
        self.assertRedirects(self.client.get(ADMIN), f'{ADMIN_SIGN_IN}?next={ADMIN}')

    def test_a_minute_short_of_ten_hours_it_is_still_signed_in(self):
        self.sign_in()
        self.clock.tick(NEARLY_TEN_HOURS)

        self.assert_signed_in()

    def test_ten_hours_after_signing_in_it_is_signed_out(self):
        self.sign_in()
        self.clock.tick(TEN_HOURS)

        self.assert_signed_out()

    @override_settings(SESSION_SAVE_EVERY_REQUEST=True)
    def test_requests_that_save_the_session_do_not_make_it_last_longer(self):
        self.sign_in()
        for _ in range(9):
            self.clock.tick(timedelta(hours=1))
            self.assert_signed_in()
        self.clock.tick(timedelta(hours=1))

        self.assert_signed_out()

    def test_a_session_signed_in_before_this_rule_ends_ten_hours_after_its_next_request(self):
        # As it was saved then: Django's default of two weeks, and no note of when it was
        # signed in. `force_login` goes round the middleware.
        with override_settings(SESSION_COOKIE_AGE=60 * 60 * 24 * 14):
            self.client.force_login(self.staff)
        self.assertNotIn(SIGNED_IN_AT, self.client.session)

        self.clock.tick(timedelta(days=3))
        self.assert_signed_in()
        self.clock.tick(TEN_HOURS)

        self.assert_signed_out()

    @override_settings(SESSION_SAVE_EVERY_REQUEST=True, SOCIALACCOUNT_PROVIDERS=WITH_GOOGLE)
    def test_the_session_a_google_sign_in_opens_ends_at_ten_hours_too(self):
        # allauth signs the account in to Django whatever dj-rest-auth's SESSION_LOGIN says.
        google_answers(self)
        response = self.client.post(
            GOOGLE_SIGN_IN, {'access_token': 'ya29.a-token'}, content_type='application/json',
        )
        self.assertEqual(response.status_code, 200, response.content)
        for _ in range(9):
            self.clock.tick(timedelta(hours=1))
            self.assert_signed_in()
        self.clock.tick(timedelta(hours=1))

        self.assert_signed_out()


class ARequestWithoutASession(TestCase):
    """The rule reads a session only where one exists, so on its own it marks no
    answer as varying with its cookies.

    Tested on the middleware itself: with `ENABLE_SESSION_AUTH` on, DRF's
    `SessionAuthentication` reads the session of every API request anyway.
    """

    def test_it_does_not_read_the_session_of_a_request_without_a_session_cookie(self):
        request = RequestFactory().get(WHO_AM_I)
        SessionMiddleware(lambda request: HttpResponse()).process_request(request)

        SessionLifetimeMiddleware(lambda request: HttpResponse())(request)

        self.assertFalse(request.session.accessed)
