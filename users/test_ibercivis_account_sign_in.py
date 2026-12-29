"""Signing in with an Ibercivis account, through `POST /dj-rest-auth/ibercivis/`;
the flow is described in LOCAL-DEV.md.

No case talks to the network. The three answers the sign-in service has to give
for this -- its discovery document, its token endpoint and its signing keys --
are registered with `responses`, which intercepts what allauth's requests
session sends; the ID tokens are signed with a key made for the test run. An
address nobody registered raises rather than leaving the machine, which is what
asserts `userinfo` is never asked for.
"""
import base64
import json
import time
from unittest import mock
from urllib.parse import parse_qsl

import jwt
import responses
from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from users.account_link import _cipher
from users.models import IbercivisAccountSignOut, SignInToken

ISSUER = 'http://ibercivis.test/realms/citsci'
CLIENT_ID = 'openred'
REDIRECT_URI = 'http://openred.test/auth/ibercivis/callback'
MOBILE_REDIRECT_URI = 'es.ibercivis.openred.test:/oauth2redirect'
DISCOVERY = f'{ISSUER}/.well-known/openid-configuration'
TOKEN_ENDPOINT = f'{ISSUER}/protocol/openid-connect/token'
JWKS_URI = f'{ISSUER}/protocol/openid-connect/certs'
END_SESSION_ENDPOINT = f'{ISSUER}/protocol/openid-connect/logout'
USERINFO = f'{ISSUER}/protocol/openid-connect/userinfo'

SIGN_IN = '/dj-rest-auth/ibercivis/'
WHO_AM_I = '/dj-rest-auth/user/'
PASSWORD_SIGN_IN = '/dj-rest-auth/login/'

IBERCIVIS_ACCOUNT = {
    'openid_connect': {
        'SCOPE': ['openid', 'email'],
        'APPS': [{
            'provider_id': 'ibercivis',
            'name': 'Ibercivis',
            'client_id': CLIENT_ID,
            'secret': 'not-a-secret',
            'settings': {'server_url': ISSUER},
        }],
    },
}

# What the service says in an ID token about somebody who has just signed in.
# The identifier is the only thing it promises never changes, and nothing in it
# says how the person proved who they are: a Google account, an ORCID, a
# password.
IBERCIVIS_ACCOUNT_ID = '3d7ba8aa-1f1e-4b0e-9a3f-1d2c3b4a5e6f@ibercivis.es'
SAYS = {
    'sub': IBERCIVIS_ACCOUNT_ID,
    'voperson_id': IBERCIVIS_ACCOUNT_ID,
    'email': 'arrival@openred.invalid',
    'email_verified': True,
    'acr': '1',
}

# Passed as the ID token to say the token endpoint answers without one at all.
NO_ID_TOKEN = ''

SIGNING_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
A_KEY_THE_SERVICE_NEVER_HAD = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def an_id_token(key=SIGNING_KEY, **claims):
    now = int(time.time())
    body = {'iss': ISSUER, 'aud': CLIENT_ID, 'iat': now, 'exp': now + 300, **SAYS, **claims}
    # A claim passed as None is left out of the token, which is how the service
    # omits one it has nothing to say about.
    body = {name: value for name, value in body.items() if value is not None}
    return jwt.encode(body, key, algorithm='RS256', headers={'kid': 'the-key'})


def the_published_key():
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(SIGNING_KEY.public_key()))
    return {**jwk, 'kid': 'the-key', 'use': 'sig', 'alg': 'RS256'}


def basic_auth(header):
    """The client id and secret out of an `Authorization: Basic` header."""
    kind, encoded = header.split(' ', 1)
    assert kind == 'Basic', header
    name, _, secret = base64.b64decode(encoded).decode().partition(':')
    return name, secret


@override_settings(
    SOCIALACCOUNT_PROVIDERS=IBERCIVIS_ACCOUNT,
    IBERCIVIS_ACCOUNT_REDIRECT_URI=REDIRECT_URI,
    IBERCIVIS_ACCOUNT_MOBILE_REDIRECT_URI=MOBILE_REDIRECT_URI,
    IBERCIVIS_ACCOUNT_REDIRECT_URIS=[REDIRECT_URI, MOBILE_REDIRECT_URI],
)
class SignInCase(TestCase):
    def setUp(self):
        super().setUp()
        # `assert_all_requests_are_fired` is off because a refused sign-in stops
        # before it reaches the service, and that is the point of those cases.
        self.service = responses.RequestsMock(assert_all_requests_are_fired=False)
        self.service.start()
        self.addCleanup(self.service.stop)
        self.addCleanup(self.service.reset)

    def sign_in(self, id_token=None, **posted):
        self.the_service_answers(an_id_token() if id_token is None else id_token or None)
        body = {'code': 'an-authorization-code', 'code_verifier': 'the-verifier', **posted}
        body = {name: value for name, value in body.items() if value is not None}
        return APIClient().post(SIGN_IN, body, format='json')

    def the_service_answers(self, id_token):
        self.service.get(DISCOVERY, json={
            'issuer': ISSUER,
            'authorization_endpoint': f'{ISSUER}/protocol/openid-connect/auth',
            'token_endpoint': TOKEN_ENDPOINT,
            'userinfo_endpoint': USERINFO,
            'jwks_uri': JWKS_URI,
            'end_session_endpoint': END_SESSION_ENDPOINT,
            'token_endpoint_auth_methods_supported': ['client_secret_basic', 'client_secret_post'],
        })
        self.service.get(JWKS_URI, json={'keys': [the_published_key()]})
        answer = {'access_token': 'an-access-token', 'token_type': 'Bearer', 'expires_in': 300}
        if id_token is not None:
            answer['id_token'] = id_token
        self.service.post(TOKEN_ENDPOINT, json=answer)

    @property
    def asked_for(self):
        return [call.request.url for call in self.service.calls]

    @property
    def token_requests(self):
        """What was posted to the token endpoint, each body as a dict."""
        return [
            dict(parse_qsl(call.request.body))
            for call in self.service.calls if call.request.url == TOKEN_ENDPOINT
        ]

    @property
    def credentials_sent(self):
        """The client id and secret the token requests authenticated with."""
        return [
            basic_auth(call.request.headers['Authorization'])
            for call in self.service.calls if call.request.url == TOKEN_ENDPOINT
        ]

    def me(self, key):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f'Token {key}')
        return client.get(WHO_AM_I).json()


class RedeemingTheCode(SignInCase):
    def test_a_valid_code_answers_with_the_token_a_password_sign_in_answers_with(self):
        response = self.sign_in()

        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn('key', response.json())

        self.assertEqual(self.me(response.json()['key'])['email'], SAYS['email'])

    def test_the_token_request_carries_the_verifier_and_the_pinned_callback(self):
        self.sign_in(code_verifier='what-the-browser-kept')

        [sent] = self.token_requests
        self.assertEqual(sent['code'], 'an-authorization-code')
        self.assertEqual(sent['code_verifier'], 'what-the-browser-kept')
        self.assertEqual(sent['redirect_uri'], REDIRECT_URI)
        # The client authenticates with HTTP Basic, which is what the service
        # announces first in `token_endpoint_auth_methods_supported` and what
        # allauth picks from it. The secret is therefore not in the body.
        [credentials] = self.credentials_sent
        self.assertEqual(credentials, (CLIENT_ID, 'not-a-secret'))
        self.assertNotIn('client_secret', sent)

    def test_a_sign_in_naming_no_callback_is_taken_to_have_used_the_web_app_s(self):
        self.sign_in()

        [sent] = self.token_requests
        self.assertEqual(sent['redirect_uri'], REDIRECT_URI)

    def test_a_sign_in_naming_the_mobile_callback_is_redeemed_against_it(self):
        response = self.sign_in(redirect_uri=MOBILE_REDIRECT_URI)

        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn('key', response.json())
        [sent] = self.token_requests
        self.assertEqual(sent['redirect_uri'], MOBILE_REDIRECT_URI)
        self.assertEqual(sent['code_verifier'], 'the-verifier')

    def test_a_callback_outside_the_list_is_refused_before_the_code_is_redeemed(self):
        response = self.sign_in(redirect_uri='http://elsewhere.test/callback')

        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn('redirect_uri', response.json())
        self.assertEqual(self.token_requests, [])
        self.assertFalse(User.objects.exists())

    def test_the_callback_redeemed_against_is_the_one_that_was_checked(self):
        # Whitespace around a listed address: the field does not trim, so there
        # is no pair of values -- one checked against the list and another sent
        # to the service.
        response = self.sign_in(redirect_uri=f' {MOBILE_REDIRECT_URI} ')

        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn('redirect_uri', response.json())
        self.assertEqual(self.token_requests, [])

    @override_settings(IBERCIVIS_ACCOUNT_REDIRECT_URIS=[REDIRECT_URI])
    def test_the_mobile_callback_is_refused_where_no_mobile_app_is_served(self):
        response = self.sign_in(redirect_uri=MOBILE_REDIRECT_URI)

        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(self.token_requests, [])

    def test_dj_rest_auth_s_own_callback_field_names_nothing(self):
        # `callback_url` is where dj-rest-auth reads a callback from in its own
        # views. Here it comes from `redirect_uri` and the list in settings, so
        # this one is inert.
        self.sign_in(callback_url='http://elsewhere.test/')

        [sent] = self.token_requests
        self.assertEqual(sent['redirect_uri'], REDIRECT_URI)

    def test_the_identity_comes_from_the_token_and_userinfo_is_never_asked(self):
        self.sign_in()

        self.assertNotIn(USERINFO, self.asked_for)
        self.assertIn(JWKS_URI, self.asked_for)


class RefusingTheIdToken(SignInCase):
    """Every refusal leaves no account behind, and no token."""

    def assert_refused(self, response):
        self.assertEqual(response.status_code, 400, response.content)
        self.assertNotIn('key', response.json())
        # No account at all, rather than none at that address: an arrival
        # carrying no address would otherwise pass an assertion about one.
        self.assertFalse(User.objects.exists())
        self.assertFalse(SocialAccount.objects.exists())

    def test_a_token_signed_by_another_key_is_refused(self):
        self.assert_refused(self.sign_in(an_id_token(key=A_KEY_THE_SERVICE_NEVER_HAD)))

    def test_a_token_issued_to_another_application_is_refused(self):
        self.assert_refused(self.sign_in(an_id_token(aud='lostatnight')))

    def test_a_token_from_another_issuer_is_refused(self):
        self.assert_refused(self.sign_in(an_id_token(iss='http://impostor.test/realms/citsci')))

    def test_an_expired_token_is_refused(self):
        an_hour_ago = int(time.time()) - 3600
        self.assert_refused(self.sign_in(an_id_token(iat=an_hour_ago - 300, exp=an_hour_ago)))

    def test_a_token_carrying_no_address_is_refused(self):
        # The service can hold somebody who has no address, and this
        # application's accounts have one. Without the refusal the sign-in
        # answered 200 and left an account whose address was the empty string.
        self.assert_refused(self.sign_in(an_id_token(email=None)))

    def test_a_token_carrying_no_identifier_is_refused(self):
        # Nothing to key the account by. allauth reads `sub` without checking,
        # so the refusal is what keeps this a 400 rather than a 500.
        self.assert_refused(self.sign_in(an_id_token(sub=None)))

    def test_a_refusal_says_in_the_log_what_the_answer_does_not(self):
        # The answer is the same 400 whatever failed, so this is where an
        # operator finds out which.
        with self.assertLogs('users.ibercivis_account', 'WARNING') as logged:
            self.assert_refused(self.sign_in(an_id_token(iss='http://impostor.test/realms/citsci')))

        self.assertIn('Invalid id_token', '\n'.join(logged.output))

    def test_the_log_carries_neither_the_code_nor_the_verifier(self):
        with self.assertLogs('users.ibercivis_account', 'WARNING') as logged:
            self.sign_in(an_id_token(key=A_KEY_THE_SERVICE_NEVER_HAD))

        said = '\n'.join(logged.output)
        self.assertNotIn('an-authorization-code', said)
        self.assertNotIn('the-verifier', said)

    def test_an_answer_with_no_id_token_in_it_is_refused(self):
        # What a client not registered for the `openid` scope gets back, and what
        # something that is not this service might answer. There is nothing to
        # check, so there is nothing to accept.
        self.assert_refused(self.sign_in(id_token=NO_ID_TOKEN))


class RefusingTheRequest(SignInCase):
    def test_an_access_token_instead_of_a_code_is_refused(self):
        response = self.sign_in(code=None, access_token='a-token-from-somewhere-else')

        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn('code', response.json())
        self.assertEqual(self.token_requests, [])

    def test_a_code_without_its_verifier_is_refused(self):
        response = self.sign_in(code_verifier=None)

        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn('code_verifier', response.json())
        self.assertEqual(self.token_requests, [])

    @override_settings(SOCIALACCOUNT_PROVIDERS={})
    def test_without_an_ibercivis_account_configured_the_address_does_not_exist(self):
        self.assertEqual(self.sign_in().status_code, 404)


class TheAccountItCreates(SignInCase):
    def arrival(self, id_token=None):
        response = self.sign_in(id_token)
        self.assertEqual(response.status_code, 200, response.content)
        return User.objects.get(email=SAYS['email'])

    def test_it_has_no_password_and_no_privileges(self):
        user = self.arrival()

        self.assertFalse(user.has_usable_password())
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

    def test_it_is_named_from_the_address(self):
        # Not 'user': the service sends no given name, which is the first of the
        # candidates allauth offers for the username.
        self.assertEqual(self.arrival().username, 'arrival')

    def test_it_is_keyed_by_the_identifier(self):
        user = self.arrival()

        [account] = SocialAccount.objects.filter(user=user)
        self.assertEqual((account.provider, account.uid), ('ibercivis', IBERCIVIS_ACCOUNT_ID))

    def test_it_stores_nothing_about_how_the_person_signed_in_there(self):
        # Claims a mapper on the service could add tomorrow. What is stored is
        # what this API names, not whatever the ID token happens to carry.
        user = self.arrival(an_id_token(identity_provider='google', amr=['google'], name='Arrival'))

        [account] = SocialAccount.objects.filter(user=user)
        self.assertEqual(account.extra_data, {
            'sub': IBERCIVIS_ACCOUNT_ID,
            'voperson_id': IBERCIVIS_ACCOUNT_ID,
            'email': SAYS['email'],
            'email_verified': True,
        })

    def test_the_second_sign_in_lands_on_the_same_account_whatever_the_address_says(self):
        first = self.sign_in().json()['key']
        second = self.sign_in(an_id_token(email='renamed@openred.invalid')).json()['key']

        self.assertEqual(SignInToken.objects.get(key=first).user, SignInToken.objects.get(key=second).user)
        self.assertEqual(User.objects.count(), 1)


@override_settings(IBERCIVIS_ACCOUNT_ONLY=False)
class AnAddressAlreadyInUse(SignInCase):
    """Somebody who already signs in here with a password, arriving with the same address,
    while `IBERCIVIS_ACCOUNT_ONLY` is off, so linking is off.

    They get no second account, and nothing connects the two. The Google sign-in
    this project has always had does connect them, and keeps doing it:
    users/adapters.py carries the reason the two answers differ.
    """

    def setUp(self):
        super().setUp()
        self.veteran = User.objects.create_user('veteran', SAYS['email'], 'the-password-they-had')
        EmailAddress.objects.create(user=self.veteran, email=SAYS['email'], verified=True, primary=True)

    def test_it_is_refused_with_a_reason_the_web_app_can_show(self):
        response = self.sign_in()

        self.assertEqual(response.status_code, 400, response.content)
        self.assertNotIn('key', response.json())
        # Under `email`, which nothing posted here carries. The module says why
        # that field and not another.
        self.assertEqual(list(response.json()), ['email'])

    def test_it_creates_nothing_and_connects_nothing(self):
        self.sign_in()

        self.assertEqual(list(User.objects.values_list('username', flat=True)), ['veteran'])
        self.assertFalse(SocialAccount.objects.exists())

    def test_it_says_nothing_in_the_log(self):
        # The only refusal that is nobody's fault, and the only one holding an
        # address somebody owns. The others are logged; this one is not.
        with self.assertNoLogs('users.ibercivis_account', 'WARNING'):
            self.sign_in()

    def test_the_existing_account_still_signs_in_with_its_password(self):
        self.sign_in()

        response = APIClient().post(
            PASSWORD_SIGN_IN,
            {'email': SAYS['email'], 'password': 'the-password-they-had'}, format='json',
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(SignInToken.objects.get(key=response.json()['key']).user, self.veteran)


LINK = '/dj-rest-auth/ibercivis/link/'

# Stands in for `IBERCIVIS_ACCOUNT_LINK_WORDING`, which these tests set.
WORDING = '2026-12-placeholder'


@override_settings(IBERCIVIS_ACCOUNT_ONLY=True, IBERCIVIS_ACCOUNT_LINK_WORDING=WORDING)
class LinkingAnAccountThatAlreadyHoldsTheAddress(SignInCase):
    """Somebody who already has an account here, arriving with its confirmed address.

    They are asked first. Only an answer links the two, and the account keeps
    everything it had.
    """

    def setUp(self):
        super().setUp()
        self.veteran = User.objects.create_user('veteran', SAYS['email'], 'the-password-they-had')
        EmailAddress.objects.create(user=self.veteran, email=SAYS['email'], verified=True, primary=True)

    def offer(self, **posted):
        response = self.sign_in(**posted)
        self.assertEqual(response.status_code, 202, response.content)
        return response.json()

    def test_the_arrival_is_offered_the_link_and_nothing_is_written(self):
        offer = self.offer()

        self.assertEqual(offer['email'], SAYS['email'])
        self.assertTrue(offer['link_ticket'])
        self.assertNotIn('key', offer)
        self.assertFalse(SignInToken.objects.exists())
        self.assertFalse(SocialAccount.objects.exists())
        self.assertEqual(list(User.objects.values_list('username', flat=True)), ['veteran'])

    def accept(self, offer, wording=WORDING):
        return APIClient().post(
            LINK, {'link_ticket': offer['link_ticket'], 'wording': wording}, format='json',
        )

    def test_accepting_signs_in_to_the_account_that_already_existed(self):
        response = self.accept(self.offer())

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(SignInToken.objects.get(key=response.json()['key']).user, self.veteran)
        me = self.me(response.json()['key'])
        self.assertEqual(me['email'], SAYS['email'])
        self.assertEqual(me['ibercivis_account_id'], IBERCIVIS_ACCOUNT_ID)
        self.assertEqual(User.objects.count(), 1)

    def test_accepting_is_recorded_with_the_wording_shown(self):
        self.accept(self.offer())

        [account] = SocialAccount.objects.filter(user=self.veteran)
        self.assertEqual((account.provider, account.uid), ('ibercivis', IBERCIVIS_ACCOUNT_ID))
        self.assertEqual(account.link_acceptance.wording, WORDING)
        self.assertIsNotNone(account.link_acceptance.accepted_at)

    def test_the_next_sign_in_lands_on_the_account_without_asking_again(self):
        self.accept(self.offer())

        response = self.sign_in()

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(SignInToken.objects.get(key=response.json()['key']).user, self.veteran)

    def assert_refused(self, response):
        self.assertEqual(response.status_code, 400, response.content)
        self.assertNotIn('key', response.json())
        self.assertFalse(SignInToken.objects.exists())
        self.assertFalse(SocialAccount.objects.exists())

    def test_an_address_two_accounts_hold_in_different_letter_case_is_refused(self):
        User.objects.create_user('twin', SAYS['email'].upper(), 'another-password')

        response = self.sign_in()

        self.assert_refused(response)
        # Under `email`, as when linking is off: the clients already explain it.
        self.assertEqual(list(response.json()), ['email'])

    def test_an_address_another_account_holds_only_in_allauths_table_is_refused(self):
        twin = User.objects.create_user('twin', 'twin@openred.invalid', 'another-password')
        EmailAddress.objects.create(user=twin, email=SAYS['email'].upper(), verified=False)

        self.assert_refused(self.sign_in())

    def test_an_address_the_service_did_not_confirm_is_refused(self):
        self.assert_refused(self.sign_in(an_id_token(email_verified=False)))

    def test_an_address_the_service_said_nothing_about_is_refused(self):
        self.assert_refused(self.sign_in(an_id_token(email_verified=None)))

    def test_an_address_never_confirmed_here_is_refused(self):
        EmailAddress.objects.filter(user=self.veteran).update(verified=False)

        self.assert_refused(self.sign_in())

    def test_an_address_confirmed_only_on_another_row_is_refused(self):
        # `auth_user.email` says the address; allauth's table confirms a different one.
        EmailAddress.objects.filter(user=self.veteran).update(email='elsewhere@openred.invalid')

        self.assert_refused(self.sign_in())

    def test_an_inactive_account_is_refused(self):
        User.objects.filter(pk=self.veteran.pk).update(is_active=False)

        self.assert_refused(self.sign_in())

    def test_an_account_already_linked_to_another_ibercivis_account_is_refused(self):
        self.accept(self.offer())

        response = self.sign_in(an_id_token(sub='another-person@ibercivis.es'))

        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(SocialAccount.objects.get().uid, IBERCIVIS_ACCOUNT_ID)

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=False)
    def test_with_the_setting_off_the_arrival_is_refused_as_before(self):
        response = self.sign_in()

        self.assert_refused(response)
        self.assertEqual(list(response.json()), ['email'])

    def test_a_case_variant_of_the_address_is_offered_the_same_account(self):
        response = self.sign_in(an_id_token(email=SAYS['email'].upper()))

        self.assertEqual(response.status_code, 202, response.content)
        self.assertEqual(self.accept(response.json()).status_code, 200)
        self.assertEqual(SocialAccount.objects.get().user, self.veteran)


    def test_an_acceptance_of_other_wording_is_refused(self):
        response = self.accept(self.offer(), wording='an-older-wording')

        self.assert_refused(response)
        self.assertIn('wording', response.json())

    def test_an_altered_offer_is_refused(self):
        offer = self.offer()

        self.assert_refused(self.accept({'link_ticket': offer['link_ticket'][:-4] + 'AAAA'}))

    def test_an_offer_answered_too_late_is_refused(self):
        offer = self.offer()

        with mock.patch('time.time', return_value=time.time() + 301):
            response = self.accept(offer)

        self.assert_refused(response)

    def test_an_address_unconfirmed_while_the_step_was_open_is_refused(self):
        offer = self.offer()
        EmailAddress.objects.filter(user=self.veteran).update(verified=False)

        self.assert_refused(self.accept(offer))

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=False)
    def test_an_offer_answered_after_the_setting_was_switched_off_is_refused(self):
        with override_settings(IBERCIVIS_ACCOUNT_ONLY=True):
            offer = self.offer()

        self.assert_refused(self.accept(offer))

    def test_an_offer_links_once(self):
        offer = self.offer()

        self.assertEqual(self.accept(offer).status_code, 200)
        self.assertEqual(self.accept(offer).status_code, 400)
        self.assertEqual(SocialAccount.objects.count(), 1)
        self.assertEqual(SignInToken.objects.count(), 1)

    def test_an_ibercivis_account_links_one_account_only(self):
        other = User.objects.create_user('other', 'other@openred.invalid', 'another-password')
        EmailAddress.objects.create(user=other, email='other@openred.invalid', verified=True, primary=True)
        first = self.offer()
        second = self.offer(id_token=an_id_token(email='other@openred.invalid'))

        self.assertEqual(self.accept(first).status_code, 200)
        response = self.accept(second)

        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn('non_field_errors', response.json())
        self.assertEqual(SocialAccount.objects.get().user, self.veteran)

    def test_on_the_web_the_sign_out_is_kept_as_after_any_sign_in(self):
        key = self.accept(self.offer()).json()['key']

        sign_out = IbercivisAccountSignOut.objects.get(token_id=key)
        self.assertTrue(sign_out.url.startswith(END_SESSION_ENDPOINT))

    def test_from_the_mobile_app_no_sign_out_is_kept(self):
        response = self.accept(self.offer(redirect_uri=MOBILE_REDIRECT_URI))

        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(IbercivisAccountSignOut.objects.exists())

    def test_on_the_web_accepting_signs_in_with_a_browser_token(self):
        key = self.accept(self.offer(redirect_uri=REDIRECT_URI)).json()['key']

        self.assertEqual(SignInToken.objects.get(key=key).client, SignInToken.Client.BROWSER)

    def test_from_the_mobile_app_accepting_signs_in_with_a_phone_token(self):
        # The app posts only the ticket and the wording's version, with no callback, so the
        # ticket is what remembers where the sign-in began.
        key = self.accept(self.offer(redirect_uri=MOBILE_REDIRECT_URI)).json()['key']

        self.assertEqual(SignInToken.objects.get(key=key).client, SignInToken.Client.PHONE)

    def test_an_offer_made_before_tickets_recorded_the_client_keeps_the_web_sign_out(self):
        # A web offer in flight at the deploy: its ticket has no client, so the request decides.
        offer = self.offer(redirect_uri=REDIRECT_URI)
        pending = json.loads(_cipher('offer').decrypt(offer['link_ticket'].encode()))
        del pending['client']
        offer['link_ticket'] = _cipher('offer').encrypt(json.dumps(pending).encode()).decode()

        key = self.accept(offer).json()['key']

        self.assertEqual(SignInToken.objects.get(key=key).client, SignInToken.Client.BROWSER)
        sign_out = IbercivisAccountSignOut.objects.get(token_id=key)
        self.assertTrue(sign_out.url.startswith(END_SESSION_ENDPOINT))


class WhoAmI(SignInCase):
    """`/dj-rest-auth/user/` names the Ibercivis account a user signs in with, if any.

    The profile screen the React app already has is what reads it, so no
    endpoint was added for this.
    """

    def test_an_account_from_an_ibercivis_sign_in_shows_its_identifier(self):
        self.assertEqual(
            self.me(self.sign_in().json()['key'])['ibercivis_account_id'], IBERCIVIS_ACCOUNT_ID,
        )

    def test_an_account_with_only_a_password_shows_none(self):
        user = User.objects.create_user('veteran', 'veteran@openred.invalid', 'a-password')

        self.assertIsNone(self.me(SignInToken.objects.create(user=user).key)['ibercivis_account_id'])
