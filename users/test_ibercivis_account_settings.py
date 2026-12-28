"""The Ibercivis account is declared by the environment, and only by it.

`openred/ibercivis_account_settings.py` holds that decision as a function, so
most of this calls it with a configuration and reads the answer. The last case
is the one that cannot be done that way: that `settings.py` really does call it,
and that a half-configured deployment therefore does not start. That is visible
only from outside the process, because settings are read once, at import.
"""
import os
import subprocess
import sys

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from openred.ibercivis_account_settings import (
    ibercivis_account_only,
    ibercivis_account_provider,
    ibercivis_account_redirect_uris,
)

ISSUER = 'http://ibercivis.test/realms/citsci'
REDIRECT_URI = 'http://openred.test/auth/ibercivis/callback'
MOBILE_REDIRECT_URI = 'es.ibercivis.openred.test:/oauth2redirect'

# All four, as a deployment that wants this way in has to set them.
CONFIGURED = {
    'IBERCIVIS_ACCOUNT_ISSUER': ISSUER,
    'IBERCIVIS_ACCOUNT_CLIENT_ID': 'openred',
    'IBERCIVIS_ACCOUNT_CLIENT_SECRET': 'not-a-secret',
    'IBERCIVIS_ACCOUNT_REDIRECT_URI': REDIRECT_URI,
}

UNSET = dict.fromkeys(CONFIGURED, '')


def provider_from(**configuration):
    return ibercivis_account_provider(
        {**CONFIGURED, **configuration}, provider_id='ibercivis',
    )


class DeclaringTheProvider(SimpleTestCase):
    def test_without_an_issuer_nothing_is_declared(self):
        self.assertIsNone(ibercivis_account_provider(UNSET, provider_id='ibercivis'))

    def test_with_an_issuer_it_is_declared_from_the_environment(self):
        provider = provider_from()

        [app] = provider['APPS']
        self.assertEqual(provider['SCOPE'], ['openid', 'email'])
        self.assertEqual(app['provider_id'], 'ibercivis')
        self.assertEqual(app['client_id'], 'openred')
        self.assertEqual(app['secret'], 'not-a-secret')
        self.assertEqual(app['settings']['server_url'], ISSUER)

    def test_no_role_or_entitlement_scope_is_asked_for(self):
        # Nothing the service sends can decide what somebody may do here.
        self.assertNotIn('roles', provider_from()['SCOPE'])

    def test_an_issuer_without_the_other_three_is_refused(self):
        with self.assertRaises(ImproperlyConfigured) as refused:
            ibercivis_account_provider(
                {**UNSET, 'IBERCIVIS_ACCOUNT_ISSUER': ISSUER}, provider_id='ibercivis',
            )

        said = str(refused.exception)
        self.assertIn('IBERCIVIS_ACCOUNT_CLIENT_ID', said)
        self.assertIn('IBERCIVIS_ACCOUNT_CLIENT_SECRET', said)
        self.assertIn('IBERCIVIS_ACCOUNT_REDIRECT_URI', said)

    def test_it_names_only_what_is_missing(self):
        with self.assertRaises(ImproperlyConfigured) as refused:
            provider_from(IBERCIVIS_ACCOUNT_REDIRECT_URI='')

        said = str(refused.exception)
        self.assertIn('IBERCIVIS_ACCOUNT_REDIRECT_URI', said)
        self.assertNotIn('IBERCIVIS_ACCOUNT_CLIENT_ID', said)


class TheCallbacksASignInMayHaveUsed(SimpleTestCase):
    def test_without_any_callback_none_is_allowed(self):
        self.assertEqual(ibercivis_account_redirect_uris('', ''), [])

    def test_the_web_app_s_callback_alone_when_there_is_no_mobile_app(self):
        self.assertEqual(ibercivis_account_redirect_uris(REDIRECT_URI, ''), [REDIRECT_URI])

    def test_the_mobile_callback_joins_the_list_when_it_is_set(self):
        self.assertEqual(
            ibercivis_account_redirect_uris(REDIRECT_URI, MOBILE_REDIRECT_URI),
            [REDIRECT_URI, MOBILE_REDIRECT_URI],
        )


class ClosingEveryOtherWayIn(SimpleTestCase):
    """With `IBERCIVIS_ACCOUNT_ONLY` on and no service to reach, nobody could
    sign in at all."""

    def test_it_is_refused_without_an_issuer(self):
        with self.assertRaises(ImproperlyConfigured) as refused:
            ibercivis_account_only(True, issuer='')

        self.assertIn('IBERCIVIS_ACCOUNT_ISSUER', str(refused.exception))

    def test_with_an_issuer_it_is_taken(self):
        self.assertIs(ibercivis_account_only(True, issuer=ISSUER), True)

    def test_off_it_needs_nothing(self):
        self.assertIs(ibercivis_account_only(False, issuer=''), False)


class WhatSettingsReads(SimpleTestCase):
    def test_the_list_of_callbacks_is_built_from_the_two_settings(self):
        self.assertEqual(
            settings.IBERCIVIS_ACCOUNT_REDIRECT_URIS,
            ibercivis_account_redirect_uris(
                settings.IBERCIVIS_ACCOUNT_REDIRECT_URI,
                settings.IBERCIVIS_ACCOUNT_MOBILE_REDIRECT_URI,
            ),
        )

    def test_the_provider_id_is_the_name_the_rest_of_the_code_reads(self):
        # users/serializers.py filters SocialAccounts by it, and
        # users/ibercivis_account.py builds the adapter with it.
        self.assertEqual(settings.IBERCIVIS_ACCOUNT_PROVIDER, 'ibercivis')

    def test_the_google_provider_is_declared_whatever_this_one_does(self):
        google = settings.SOCIALACCOUNT_PROVIDERS['google']

        self.assertEqual(google['SCOPE'], ['profile', 'email'])
        self.assertIs(google['VERIFIED_EMAIL'], True)

    def test_a_half_configured_deployment_does_not_start(self):
        # The refusal above only protects a deployment if settings.py asks for
        # it, and only `manage.py` can say whether it does: reaching the
        # sign-in half-configured cannot be diagnosed from the outside -- an
        # empty redirect URI answers 500, from an AttributeError inside
        # dj-rest-auth's fallback, and the other two are refused by the service
        # with nothing said here about why.
        environment = {
            name: value for name, value in os.environ.items()
            if not name.startswith('IBERCIVIS_ACCOUNT_')
        }
        environment['IBERCIVIS_ACCOUNT_ISSUER'] = ISSUER

        checked = subprocess.run(
            [sys.executable, 'manage.py', 'check'],
            cwd=settings.BASE_DIR, env=environment,
            capture_output=True, text=True, check=False,
        )

        self.assertNotEqual(checked.returncode, 0, checked.stdout)
        self.assertIn('ImproperlyConfigured', checked.stderr)
        self.assertIn('IBERCIVIS_ACCOUNT_CLIENT_ID', checked.stderr)

    def test_closing_every_other_way_in_without_an_issuer_does_not_start(self):
        environment = {
            name: value for name, value in os.environ.items()
            if not name.startswith('IBERCIVIS_ACCOUNT_')
        }
        environment['IBERCIVIS_ACCOUNT_ONLY'] = 'True'

        checked = subprocess.run(
            [sys.executable, 'manage.py', 'check'],
            cwd=settings.BASE_DIR, env=environment,
            capture_output=True, text=True, check=False,
        )

        self.assertNotEqual(checked.returncode, 0, checked.stdout)
        self.assertIn('IBERCIVIS_ACCOUNT_ONLY', checked.stderr)

    def test_the_flutter_app_s_two_variables_arrive(self):
        """The other tests set both with `override_settings`, which passes whatever
        name settings.py reads."""
        read = subprocess.run(
            [sys.executable, '-c', 'from openred import settings; '
             'print([settings.MINIMUM_APP_BUILD, settings.APP_DOWNLOAD_URL])'],
            cwd=settings.BASE_DIR, capture_output=True, text=True, check=False,
            env={
                **os.environ,
                'MINIMUM_APP_BUILD': '20', 'APP_DOWNLOAD_URL': 'https://openred.test/app/',
            },
        )

        self.assertEqual(read.stdout.strip(), "[20, 'https://openred.test/app/']", read.stderr)
