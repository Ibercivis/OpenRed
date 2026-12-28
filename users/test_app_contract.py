"""What the Flutter app reads from this API, checked with the requests it sends.

A published build cannot be withdrawn or changed. So nothing here is removed or
renamed, and no field gets another meaning: a build on somebody's phone would
stop working. New fields and new routes are fine.
"""
from allauth.account.models import EmailAddress
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

PASSWORD = 'their-own-password-1'

#: The headers of the app's requests: its name, version and build number.
FROM_THE_APP = {
    'HTTP_X_CITSCI_APP': 'open_red/1.1.0+4',
    'HTTP_USER_AGENT': 'Dart/3.10 (dart:io)',
}


class TheMinimumBuild(TestCase):
    """`GET /api/minimum-app-build/`. `minimum_app_build.py` says what it is for."""

    def ask(self, **headers):
        return APIClient().get('/api/minimum-app-build/', **FROM_THE_APP, **headers)

    @override_settings(MINIMUM_APP_BUILD=7, APP_DOWNLOAD_URL='https://openred.test/app/')
    def test_it_answers_the_build_number_and_where_to_update(self):
        response = self.ask()

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['minimum_build'], 7)
        self.assertEqual(response.json()['download_url'], 'https://openred.test/app/')

    @override_settings(MINIMUM_APP_BUILD=0)
    def test_every_build_is_accepted_until_somebody_sets_a_minimum(self):
        self.assertEqual(self.ask().json()['minimum_build'], 0)

    @override_settings(APP_DOWNLOAD_URL='')
    def test_without_a_download_page_the_address_is_empty(self):
        """The app then shows the message to update without its button."""
        self.assertEqual(self.ask().json()['download_url'], '')

    def test_a_token_that_no_longer_exists_does_not_stop_it_answering(self):
        response = self.ask(HTTP_AUTHORIZATION='Token deleted-long-ago')

        self.assertEqual(response.status_code, 200, response.content)


class TheWaysIn(TestCase):
    """`GET /dj-rest-auth/sign-in-options/`, asked at the sign-in screen."""

    def ask(self, **headers):
        return APIClient().get('/dj-rest-auth/sign-in-options/', **FROM_THE_APP, **headers)

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=False)
    def test_false_keeps_the_password_google_and_sign_up(self):
        response = self.ask()

        self.assertEqual(response.status_code, 200, response.content)
        self.assertIs(response.json()['ibercivis_account_only'], False)

    def test_a_token_that_no_longer_exists_does_not_stop_it_answering(self):
        self.assertEqual(self.ask(HTTP_AUTHORIZATION='Token deleted-long-ago').status_code, 200)


class SigningIn(TestCase):
    def setUp(self):
        self.person = User.objects.create_user('someone', 'someone@openred.invalid', PASSWORD)
        EmailAddress.objects.create(
            user=self.person, email=self.person.email, verified=True, primary=True,
        )

    def who_am_i(self, token):
        return APIClient().get(
            '/dj-rest-auth/user/', HTTP_AUTHORIZATION=f'Token {token}', **FROM_THE_APP,
        )

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=False)
    def test_a_password_gets_a_token_that_answers_the_user_id(self):
        """The app keeps the tracks on the phone under this id."""
        signed_in = APIClient().post(
            '/dj-rest-auth/login/', {'email': self.person.email, 'password': PASSWORD},
            format='json', **FROM_THE_APP,
        )
        self.assertEqual(signed_in.status_code, 200, signed_in.content)

        profile = self.who_am_i(signed_in.json()['key']).json()

        self.assertEqual(profile.get('id') or profile.get('pk'), self.person.pk)

    def test_a_token_that_no_longer_exists_is_refused_with_401(self):
        """The app forgets its token on a 401 and on no other answer."""
        self.assertEqual(self.who_am_i('deleted-long-ago').status_code, 401)
