"""What the Flutter app reads when it signs in with an Ibercivis account.

`test_app_contract.py` says why nothing here is removed or renamed.
"""
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from users.test_app_contract import FROM_THE_APP
from users.test_ibercivis_account_only import a_person
from users.test_ibercivis_account_sign_in import (
    CLIENT_ID, ISSUER, SAYS, SignInCase,
)

#: The callback the app has compiled in and posts with every code. Written out,
#: because no setting can change it in a published build. It is the value
#: `IBERCIVIS_ACCOUNT_MOBILE_REDIRECT_URI` needs in production.
THE_APPS_CALLBACK = 'es.ibercivis.openred:/oauth2redirect'

CONFIGURED = {
    'IBERCIVIS_ACCOUNT_ISSUER': ISSUER,
    'IBERCIVIS_ACCOUNT_CLIENT_ID': CLIENT_ID,
    'IBERCIVIS_ACCOUNT_MOBILE_REDIRECT_URI': THE_APPS_CALLBACK,
}


class WhereTheAppSignsIn(TestCase):
    """`app_sign_in` in the sign-in options: the service the app opens in the
    browser. The app has no copy of it, so its address can still change after
    the app is published."""

    def options(self):
        return APIClient().get('/dj-rest-auth/sign-in-options/', **FROM_THE_APP).json()

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=False, **CONFIGURED)
    def test_it_is_answered_before_the_other_ways_in_close(self):
        """The people who test the sign-in ask for it from the app's hidden gesture."""
        options = self.options()

        self.assertIs(options['ibercivis_account_only'], False)
        self.assertEqual(options['app_sign_in']['issuer'], ISSUER)
        self.assertEqual(options['app_sign_in']['client_id'], CLIENT_ID)

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=True, **CONFIGURED)
    def test_it_is_answered_when_it_is_the_only_way_in(self):
        options = self.options()

        self.assertIs(options['ibercivis_account_only'], True)
        self.assertEqual(options['app_sign_in']['issuer'], ISSUER)
        self.assertEqual(options['app_sign_in']['client_id'], CLIENT_ID)

    @override_settings(**{**CONFIGURED, 'IBERCIVIS_ACCOUNT_ISSUER': ''})
    def test_it_is_null_without_the_service(self):
        self.assertIsNone(self.options()['app_sign_in'])

    @override_settings(**{**CONFIGURED, 'IBERCIVIS_ACCOUNT_MOBILE_REDIRECT_URI': ''})
    def test_it_is_null_when_this_api_refuses_the_app_s_callback(self):
        self.assertIsNone(self.options()['app_sign_in'])


@override_settings(
    IBERCIVIS_ACCOUNT_MOBILE_REDIRECT_URI=THE_APPS_CALLBACK,
    IBERCIVIS_ACCOUNT_REDIRECT_URIS=[THE_APPS_CALLBACK],
)
class RedeemingTheAppsCode(SignInCase):
    def setUp(self):
        super().setUp()
        self.app = APIClient(**FROM_THE_APP)

    def test_a_newcomer_gets_a_token(self):
        response = self.sign_in(redirect_uri=THE_APPS_CALLBACK)

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.me(response.json()['key'])['email'], SAYS['email'])

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=True)
    def test_an_address_with_an_account_gets_an_offer_and_accepting_it_a_token(self):
        person = a_person(SAYS['email'])
        offered = self.sign_in(redirect_uri=THE_APPS_CALLBACK)
        self.assertEqual(offered.status_code, 202, offered.content)
        self.assertEqual(offered.json()['email'], person.email)

        # The version the app has compiled in, written out so that a change of the setting fails here.
        accepted = self.app.post('/dj-rest-auth/ibercivis/link/', {
            'link_ticket': offered.json()['link_ticket'], 'wording': '2026-12-placeholder',
        }, format='json')

        self.assertEqual(accepted.status_code, 200, accepted.content)
        self.assertEqual(self.me(accepted.json()['key'])['email'], person.email)

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=True)
    def test_a_newcomer_is_asked_first_and_accepting_gets_a_token(self):
        offered = self.sign_in(redirect_uri=THE_APPS_CALLBACK)
        self.assertEqual(offered.status_code, 202, offered.content)
        self.assertEqual(offered.json()['email'], SAYS['email'])

        # The version the app has compiled in, as above.
        accepted = self.app.post('/dj-rest-auth/ibercivis/new-account/', {
            'new_account_ticket': offered.json()['new_account_ticket'],
            'wording': '2026-12-new-account-placeholder',
        }, format='json')

        self.assertEqual(accepted.status_code, 200, accepted.content)
        self.assertEqual(self.me(accepted.json()['key'])['email'], SAYS['email'])

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=False)
    def test_before_the_other_ways_in_close_that_address_is_refused_under_email(self):
        a_person(SAYS['email'])

        response = self.sign_in(redirect_uri=THE_APPS_CALLBACK)

        self.assertEqual(response.status_code, 400)
        self.assertIn('email', response.json())
