"""Signing out after signing in with an Ibercivis account, through
`POST /dj-rest-auth/logout/`; the flow is described in LOCAL-DEV.md.

The sign-in is the one `test_ibercivis_account_sign_in.py` makes, against the
same stand-in for the service.
"""
import json
from urllib.parse import parse_qs, urlsplit

import responses
from allauth.account.models import EmailAddress
from django.contrib.auth.models import User
from rest_framework.test import APIClient

from users.models import IbercivisAccountSignOut, SignInToken
from users.test_ibercivis_account_sign_in import (
    DISCOVERY, END_SESSION_ENDPOINT, MOBILE_REDIRECT_URI, PASSWORD_SIGN_IN, SignInCase, an_id_token,
)

SIGN_OUT = '/dj-rest-auth/logout/'

# The web app's address, as the service holds it: the origin of the callback, no trailing slash.
WEB_APP = 'http://openred.test'


class SignOutCase(SignInCase):
    def client_with(self, key):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f'Token {key}')
        return client

    def sign_out(self, key):
        return self.client_with(key).post(SIGN_OUT, format='json')

    def signed_in(self, id_token=None, **posted):
        response = self.sign_in(id_token, **posted)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()['key']

    def id_token_hint(self, response):
        return parse_qs(urlsplit(response.json()['ibercivis_sign_out_url']).query)['id_token_hint']


class SigningOutOfTheWebApp(SignOutCase):
    def test_the_answer_names_the_service_s_sign_out_with_the_id_token_and_the_web_app(self):
        id_token = an_id_token()
        key = self.signed_in(id_token)

        response = self.sign_out(key)

        self.assertEqual(response.status_code, 200, response.content)
        url = urlsplit(response.json()['ibercivis_sign_out_url'])
        self.assertEqual(f'{url.scheme}://{url.netloc}{url.path}', END_SESSION_ENDPOINT)
        self.assertEqual(parse_qs(url.query), {
            'id_token_hint': [id_token],
            'post_logout_redirect_uri': [WEB_APP],
        })

    def test_the_token_is_deleted_without_a_word_to_the_service(self):
        key = self.signed_in()
        calls_before = len(self.service.calls)

        self.sign_out(key)

        self.assertFalse(SignInToken.objects.filter(key=key).exists())
        self.assertFalse(IbercivisAccountSignOut.objects.exists())
        self.assertEqual(len(self.service.calls), calls_before)

    def test_each_web_sign_in_signs_out_with_its_own_id_token(self):
        at_the_library = an_id_token(sid='the-library-s-session')
        at_home = an_id_token(sid='the-home-session')
        library, home = self.signed_in(at_the_library), self.signed_in(at_home)

        self.assertEqual(self.id_token_hint(self.sign_out(library)), [at_the_library])
        self.assertEqual(self.id_token_hint(self.sign_out(home)), [at_home])

    def test_a_mobile_sign_in_leaves_the_web_sign_in_s_id_token_alone(self):
        browser = an_id_token(sid='the-browser-s-session')
        phone = an_id_token(sid='the-phone-s-session')
        key = self.signed_in(browser)
        self.signed_in(phone, redirect_uri=MOBILE_REDIRECT_URI)

        self.assertEqual(self.id_token_hint(self.sign_out(key)), [browser])


class SigningOutWithNothingToEndAtTheService(SignOutCase):
    """The answer every sign-out got before: the token deleted, and no address."""

    def assert_signed_out_as_before(self, key):
        response = self.sign_out(key)

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(list(response.json()), ['detail'])
        self.assertFalse(SignInToken.objects.filter(key=key).exists())

    def test_an_account_that_signs_in_with_a_password(self):
        veteran = User.objects.create_user('veteran', 'veteran@openred.invalid', 'a-password')
        EmailAddress.objects.create(user=veteran, email=veteran.email, verified=True, primary=True)
        response = APIClient().post(
            PASSWORD_SIGN_IN, {'email': 'veteran@openred.invalid', 'password': 'a-password'}, format='json',
        )
        self.assertEqual(response.status_code, 200, response.content)

        self.assert_signed_out_as_before(response.json()['key'])

    def test_the_mobile_app_s_sign_in(self):
        phone = self.signed_in(redirect_uri=MOBILE_REDIRECT_URI)

        self.assert_signed_out_as_before(phone)

    def test_another_token_of_an_account_that_signed_out_of_its_ibercivis_sign_in(self):
        # Signed out, then back in with a password: the address went with the first token.
        self.sign_out(self.signed_in())

        self.assert_signed_out_as_before(SignInToken.objects.create(user=User.objects.get()).key)


class AServiceThatAnnouncesNoSignOut(SignOutCase):
    def the_service_answers(self, id_token):
        super().the_service_answers(id_token)
        [discovery] = [answer for answer in self.service.registered() if answer.url == DISCOVERY]
        announced = json.loads(discovery.body)
        del announced['end_session_endpoint']
        self.service.replace(responses.GET, DISCOVERY, json=announced)

    def test_the_sign_in_works_and_the_sign_out_names_nothing(self):
        response = self.sign_out(self.signed_in())

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(list(response.json()), ['detail'])
