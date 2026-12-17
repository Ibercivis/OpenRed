"""Each sign-in token says whether it went to a phone or a browser.

The password and Google sign-ins go by the request: the Flutter app's own
header, or the `User-Agent` every Flutter build sends. The Ibercivis sign-in
goes by the callback the code came back to. `users/authentication.py` says why.
"""
import responses
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from users.models import SignInToken
from users.test_ibercivis_account_only import GOOGLE_USERINFO, WITH_GOOGLE, a_person
from users.test_ibercivis_account_sign_in import (
    MOBILE_REDIRECT_URI, PASSWORD_SIGN_IN, REDIRECT_URI, SignInCase,
)

GOOGLE_SIGN_IN = '/dj-rest-auth/google/'

# What the Flutter app's requests carry, as `users/authentication.py` reads them.
APP_HEADER = {'HTTP_X_CITSCI_APP': 'openred/2.0.0+20'}
DART = {'HTTP_USER_AGENT': 'Dart/3.5 (dart:io)'}
A_BROWSER = {
    'HTTP_USER_AGENT': (
        'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) '
        'Chrome/131.0.0.0 Safari/537.36'
    ),
}

PHONE, BROWSER = SignInToken.Client.PHONE, SignInToken.Client.BROWSER


def client_of(response):
    return SignInToken.objects.get(key=response.json()['key']).client


class PasswordSignIn(TestCase):
    def setUp(self):
        self.person = a_person()

    def sign_in(self, **headers):
        response = APIClient().post(
            PASSWORD_SIGN_IN, {'email': self.person.email, 'password': 'their-own-password-1'},
            format='json', **headers,
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response

    def test_the_flutter_app_s_header_gets_a_phone_token(self):
        self.assertEqual(client_of(self.sign_in(**APP_HEADER, **A_BROWSER)), PHONE)

    def test_a_dart_user_agent_gets_a_phone_token(self):
        self.assertEqual(client_of(self.sign_in(**DART)), PHONE)

    def test_a_browser_gets_a_browser_token(self):
        self.assertEqual(client_of(self.sign_in(**A_BROWSER)), BROWSER)

    def test_a_request_that_says_nothing_gets_a_browser_token(self):
        self.assertEqual(client_of(self.sign_in()), BROWSER)


def google_answers(case):
    """Google, as far as a sign-in with an access token reaches it, for one test case."""
    google = responses.RequestsMock(assert_all_requests_are_fired=False)
    google.start()
    case.addCleanup(google.stop)
    case.addCleanup(google.reset)
    google.get(GOOGLE_USERINFO, json={
        'id': '1234567890', 'email': 'someone@openred.invalid', 'verified_email': True,
    })


def google_sign_in(**headers):
    return APIClient().post(GOOGLE_SIGN_IN, {'access_token': 'ya29.a-token'}, format='json', **headers)


@override_settings(SOCIALACCOUNT_PROVIDERS=WITH_GOOGLE)
class GoogleSignIn(TestCase):
    def setUp(self):
        google_answers(self)

    def sign_in(self, **headers):
        response = google_sign_in(**headers)
        self.assertEqual(response.status_code, 200, response.content)
        return response

    def test_the_flutter_app_s_header_gets_a_phone_token(self):
        self.assertEqual(client_of(self.sign_in(**APP_HEADER)), PHONE)

    def test_a_dart_user_agent_gets_a_phone_token(self):
        self.assertEqual(client_of(self.sign_in(**DART)), PHONE)

    def test_a_browser_gets_a_browser_token(self):
        self.assertEqual(client_of(self.sign_in(**A_BROWSER)), BROWSER)


@override_settings(IBERCIVIS_ACCOUNT_MOBILE_REDIRECT_URI=MOBILE_REDIRECT_URI)
class IbercivisAccountSignIn(SignInCase):
    def test_the_mobile_callback_gets_a_phone_token(self):
        self.assertEqual(client_of(self.sign_in(redirect_uri=MOBILE_REDIRECT_URI)), PHONE)

    def test_the_web_callback_gets_a_browser_token(self):
        self.assertEqual(client_of(self.sign_in(redirect_uri=REDIRECT_URI)), BROWSER)

    def test_a_sign_in_naming_no_callback_is_the_web_app_s(self):
        self.assertEqual(client_of(self.sign_in()), BROWSER)

    @override_settings(IBERCIVIS_ACCOUNT_REDIRECT_URIS=[
        REDIRECT_URI, MOBILE_REDIRECT_URI, 'http://staging.openred.test/auth/ibercivis/callback',
    ])
    def test_any_callback_but_the_mobile_app_s_gets_a_browser_token(self):
        # Another web front end added to the list is a browser too.
        response = self.sign_in(redirect_uri='http://staging.openred.test/auth/ibercivis/callback')

        self.assertEqual(client_of(response), BROWSER)
