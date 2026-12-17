"""A browser's token ends 10 hours after the sign-in, a phone's after 30 days
without use. `users/authentication.py` holds both rules.

The clock is moved by patching `timezone.now`, which the authentication reads.
A field default captured `timezone.now` at import and does not see the patch,
so a case that signs in afresh ages the old token instead of moving the clock.
"""
from datetime import timedelta
from unittest import mock

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from users.authentication import SignInTokenAuthentication
from users.models import IbercivisAccountSignOut, SignInToken
from users.test_ibercivis_account_only import PASSWORD, WITH_GOOGLE, a_person
from users.test_ibercivis_account_sign_in import PASSWORD_SIGN_IN, REDIRECT_URI, WHO_AM_I, SignInCase
from users.test_sign_in_token_client import google_answers, google_sign_in

BROWSER_LIFETIME = timedelta(hours=10)
PHONE_IDLE_LIFETIME = timedelta(days=30)
A_SECOND = timedelta(seconds=1)


def at(moment):
    return mock.patch('django.utils.timezone.now', return_value=moment)


def who_am_i(key):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Token {key}')
    return client.get(WHO_AM_I)


class TokenLifetimeCase(TestCase):
    def setUp(self):
        self.user = a_person()
        self.signed_in_at = timezone.now()

    def a_token(self, client):
        return SignInToken.objects.create(
            user=self.user, client=client, created=self.signed_in_at, last_used=self.signed_in_at,
        )

    def assert_refused_and_gone(self, response, token):
        # The answer a token nobody issued gets, which Flutter builds already installed read.
        self.assertEqual(response.status_code, 401, response.content)
        self.assertEqual(response.json(), who_am_i('0' * 40).json())
        self.assertFalse(SignInToken.objects.filter(pk=token.pk).exists())


class ABrowserToken(TokenLifetimeCase):
    def test_ten_hours_and_a_second_after_the_sign_in_it_is_refused_and_deleted(self):
        token = self.a_token(SignInToken.Client.BROWSER)
        IbercivisAccountSignOut.objects.create(token=token, url='http://ibercivis.test/logout')

        with at(self.signed_in_at + BROWSER_LIFETIME + A_SECOND):
            response = who_am_i(token.key)

        self.assert_refused_and_gone(response, token)
        self.assertFalse(IbercivisAccountSignOut.objects.exists())

    def test_under_ten_hours_after_the_sign_in_it_authenticates(self):
        token = self.a_token(SignInToken.Client.BROWSER)

        with at(self.signed_in_at + BROWSER_LIFETIME - A_SECOND):
            self.assertEqual(who_am_i(token.key).status_code, 200)

    def test_using_it_does_not_extend_it(self):
        token = self.a_token(SignInToken.Client.BROWSER)
        for hour in range(10):
            with at(self.signed_in_at + timedelta(hours=hour)):
                self.assertEqual(who_am_i(token.key).status_code, 200)

        with at(self.signed_in_at + BROWSER_LIFETIME + A_SECOND):
            self.assert_refused_and_gone(who_am_i(token.key), token)


class APhoneToken(TokenLifetimeCase):
    def test_thirty_days_and_a_second_unused_it_is_refused_and_deleted(self):
        token = self.a_token(SignInToken.Client.PHONE)

        with at(self.signed_in_at + PHONE_IDLE_LIFETIME + A_SECOND):
            response = who_am_i(token.key)

        self.assert_refused_and_gone(response, token)

    def test_used_every_day_for_sixty_days_it_still_authenticates(self):
        token = self.a_token(SignInToken.Client.PHONE)

        for day in range(1, 61):
            with at(self.signed_in_at + timedelta(days=day)):
                self.assertEqual(who_am_i(token.key).status_code, 200, f'day {day}')

    def test_a_day_of_requests_writes_its_use_once(self):
        token = self.a_token(SignInToken.Client.PHONE)
        next_day = self.signed_in_at + timedelta(days=1)

        with at(self.signed_in_at + timedelta(hours=23)):
            who_am_i(token.key)
        token.refresh_from_db()
        self.assertEqual(token.last_used, self.signed_in_at)

        for hour in range(0, 24, 3):
            with at(next_day + timedelta(hours=hour)):
                self.assertEqual(who_am_i(token.key).status_code, 200)
        token.refresh_from_db()
        self.assertEqual(token.last_used, next_day)

    def test_a_request_that_read_the_token_before_another_renewed_it_writes_nothing(self):
        # The app opens after a day away and sends its requests in parallel: each reads the old
        # `last_used`, and the first to write renews it for the rest.
        stale = self.a_token(SignInToken.Client.PHONE)
        renewed_at = self.signed_in_at + timedelta(days=1, minutes=1)
        SignInToken.objects.filter(pk=stale.pk).update(last_used=renewed_at)

        lookup = 'rest_framework.authentication.TokenAuthentication.authenticate_credentials'
        with mock.patch(lookup, return_value=(self.user, stale)), \
                at(self.signed_in_at + timedelta(days=1)):
            SignInTokenAuthentication().authenticate_credentials(stale.key)

        stale.refresh_from_db()
        self.assertEqual(stale.last_used, renewed_at)


class SigningInAgainAfterExpiry(TokenLifetimeCase):
    """Whichever way somebody signs in again, the new token authenticates."""

    def setUp(self):
        super().setUp()
        self.signed_in_at = timezone.now() - BROWSER_LIFETIME - A_SECOND
        self.expired = self.a_token(SignInToken.Client.BROWSER)

    def assert_the_new_token_authenticates(self, response):
        self.assertEqual(response.status_code, 200, response.content)
        key = response.json()['key']
        self.assertNotEqual(key, self.expired.key)
        self.assertEqual(who_am_i(key).status_code, 200)

    def test_with_the_password(self):
        self.assertEqual(who_am_i(self.expired.key).status_code, 401)
        self.assert_the_new_token_authenticates(APIClient().post(
            PASSWORD_SIGN_IN, {'email': self.user.email, 'password': PASSWORD}, format='json',
        ))

    def test_with_google(self):
        google_answers(self)
        self.assertEqual(who_am_i(self.expired.key).status_code, 401)
        with self.settings(SOCIALACCOUNT_PROVIDERS=WITH_GOOGLE):
            self.assert_the_new_token_authenticates(google_sign_in())


class SigningInAgainWithAnIbercivisAccountAfterExpiry(SignInCase):
    def test_the_new_token_authenticates(self):
        first = self.sign_in(redirect_uri=REDIRECT_URI).json()['key']
        SignInToken.objects.filter(key=first).update(
            created=timezone.now() - BROWSER_LIFETIME - A_SECOND,
        )
        self.assertEqual(who_am_i(first).status_code, 401)

        response = self.sign_in(redirect_uri=REDIRECT_URI)

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(who_am_i(response.json()['key']).status_code, 200)


class SigningInClearsAwayExpiredTokens(TokenLifetimeCase):
    """A sign-in deletes its account's expired tokens, with their
    `IbercivisAccountSignOut`. `create_sign_in_token` says why."""

    def token(self, client, created, last_used=None, user=None):
        return SignInToken.objects.create(
            user=user or self.user, client=client, created=created, last_used=last_used or created,
        )

    def test_the_account_s_expired_tokens_go_and_its_live_ones_stay(self):
        now = timezone.now()
        browser, phone = SignInToken.Client.BROWSER, SignInToken.Client.PHONE
        abandoned_browser = self.token(browser, now - BROWSER_LIFETIME - A_SECOND)
        IbercivisAccountSignOut.objects.create(token=abandoned_browser, url='http://ibercivis.test/logout')
        live_browser = self.token(browser, now - timedelta(hours=1))
        self.token(phone, now - PHONE_IDLE_LIFETIME - A_SECOND)  # a phone nobody used again
        # Signed in long ago and used today: a phone's lifetime counts from its last use.
        in_use_phone = self.token(phone, now - PHONE_IDLE_LIFETIME - A_SECOND, last_used=now)
        theirs = self.token(
            browser, now - BROWSER_LIFETIME - A_SECOND, user=a_person('steward@openred.invalid'),
        )

        response = APIClient().post(
            PASSWORD_SIGN_IN, {'email': self.user.email, 'password': PASSWORD}, format='json',
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            set(SignInToken.objects.values_list('key', flat=True)),
            {live_browser.key, in_use_phone.key, response.json()['key'], theirs.key},
        )
        self.assertFalse(IbercivisAccountSignOut.objects.exists())
