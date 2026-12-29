"""A first Ibercivis sign-in at an address no account here holds, with
`IBERCIVIS_ACCOUNT_ONLY` on: the person is asked before an account is made."""
import time
from unittest import mock

from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount
from django.contrib.auth.models import User
from django.db import IntegrityError
from django.test import override_settings
from rest_framework.test import APIClient

from users.models import IbercivisAccountSignOut, SignInToken
from users.test_ibercivis_account_only import a_person
from users.test_ibercivis_account_sign_in import (
    END_SESSION_ENDPOINT, IBERCIVIS_ACCOUNT_ID, MOBILE_REDIRECT_URI, SAYS, SignInCase, an_id_token,
)

SIGN_OUT = '/dj-rest-auth/logout/'
NEW_ACCOUNT = '/dj-rest-auth/ibercivis/new-account/'

# Stands in for `IBERCIVIS_NEW_ACCOUNT_WORDING`, which these tests set.
WORDING = '2026-12-new-account-placeholder'


@override_settings(IBERCIVIS_ACCOUNT_ONLY=True, IBERCIVIS_NEW_ACCOUNT_WORDING=WORDING)
class NewAccountCase(SignInCase):
    def offer(self, **posted):
        response = self.sign_in(**posted)
        self.assertEqual(response.status_code, 202, response.content)
        return response.json()

    def accept(self, offer, wording=WORDING):
        return APIClient().post(
            NEW_ACCOUNT, {'new_account_ticket': offer['new_account_ticket'], 'wording': wording}, format='json',
        )


class AskingBeforeMakingTheAccount(NewAccountCase):
    def test_the_arrival_is_asked_and_nothing_is_written(self):
        offer = self.offer()

        # `link_ticket` would tell the clients an account here holds the address.
        self.assertEqual(sorted(offer), ['email', 'new_account_ticket'])
        self.assertEqual(offer['email'], SAYS['email'])
        self.assertFalse(User.objects.exists())
        self.assertFalse(SocialAccount.objects.exists())
        self.assertFalse(SignInToken.objects.exists())

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=False)
    def test_with_the_setting_off_the_account_is_made_without_asking(self):
        response = self.sign_in()

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.me(response.json()['key'])['email'], SAYS['email'])


class Accepting(NewAccountCase):
    def test_accepting_makes_the_account_and_signs_in(self):
        response = self.accept(self.offer())

        self.assertEqual(response.status_code, 200, response.content)
        me = self.me(response.json()['key'])
        self.assertEqual(me['email'], SAYS['email'])
        self.assertEqual(me['ibercivis_account_id'], IBERCIVIS_ACCOUNT_ID)

    def test_the_account_is_the_one_a_sign_in_makes_without_asking(self):
        """The same username, address and confirmation, so nothing later depends on who was asked."""
        def what_was_made():
            [user] = User.objects.all()
            [address] = EmailAddress.objects.all()
            [account] = SocialAccount.objects.all()
            return (
                user.username, user.email, user.has_usable_password(), address.user_id == user.pk,
                address.email, address.verified, address.primary, account.uid, account.extra_data,
            )
        with override_settings(IBERCIVIS_ACCOUNT_ONLY=False):
            self.sign_in()
        without_asking = what_was_made()
        User.objects.all().delete()

        self.accept(self.offer())

        self.assertEqual(what_was_made(), without_asking)

    def test_accepting_is_recorded_with_the_wording_shown(self):
        self.accept(self.offer())

        acceptance = SocialAccount.objects.get().link_acceptance
        self.assertEqual(acceptance.wording, WORDING)
        self.assertIsNotNone(acceptance.accepted_at)
        self.assertTrue(acceptance.made_the_account)

    def test_an_address_the_service_did_not_confirm_stays_unconfirmed(self):
        offer = self.offer(id_token=an_id_token(email_verified=False))

        self.assertEqual(self.accept(offer).status_code, 200)

        self.assertFalse(EmailAddress.objects.get().verified)

    def test_the_next_sign_in_does_not_ask_again(self):
        self.accept(self.offer())

        response = self.sign_in()

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(User.objects.count(), 1)


class RefusingAnAnswer(NewAccountCase):
    def assert_refused(self, response, under):
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(list(response.json()), [under])
        self.assertFalse(SocialAccount.objects.exists())
        self.assertFalse(SignInToken.objects.exists())

    def test_an_acceptance_of_other_wording_makes_no_account(self):
        self.assert_refused(self.accept(self.offer(), wording='an-older-wording'), under='wording')
        self.assertFalse(User.objects.exists())

    def test_an_answer_too_late_makes_no_account(self):
        offer = self.offer()

        with mock.patch('time.time', return_value=time.time() + 301):
            response = self.accept(offer)

        self.assert_refused(response, under='new_account_ticket')
        self.assertFalse(User.objects.exists())

    def test_an_altered_offer_makes_no_account(self):
        ticket = self.offer()['new_account_ticket'][:-4] + 'AAAA'

        self.assert_refused(self.accept({'new_account_ticket': ticket}), under='new_account_ticket')
        self.assertFalse(User.objects.exists())

    def test_an_account_that_took_the_address_meanwhile_stays_the_only_one(self):
        offer = self.offer()
        veteran = a_person(SAYS['email'].upper())

        self.assert_refused(self.accept(offer), under='non_field_errors')
        self.assertEqual(User.objects.get(), veteran)

    def test_an_offer_answered_after_the_setting_was_switched_off_makes_no_account(self):
        offer = self.offer()

        with override_settings(IBERCIVIS_ACCOUNT_ONLY=False):
            response = self.accept(offer)

        self.assert_refused(response, under='non_field_errors')
        self.assertFalse(User.objects.exists())

    def test_a_link_offer_is_no_answer_here(self):
        a_person(SAYS['email'])
        link_ticket = self.offer()['link_ticket']

        self.assert_refused(self.accept({'new_account_ticket': link_ticket}), under='new_account_ticket')

    def test_an_offer_makes_one_account(self):
        offer = self.offer()

        self.assertEqual(self.accept(offer).status_code, 200)
        self.assertEqual(self.accept(offer).status_code, 400)
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(SignInToken.objects.count(), 1)

    def test_a_write_the_database_refuses_leaves_no_account(self):
        offer = self.offer()

        # The last write of the sign-up, after the user and the Ibercivis account are saved.
        with mock.patch('allauth.socialaccount.models.setup_user_email', side_effect=IntegrityError):
            response = self.accept(offer)

        self.assert_refused(response, under='non_field_errors')
        self.assertFalse(User.objects.exists())

    def test_a_sign_up_allauth_stops_makes_no_account(self):
        offer = self.offer()

        with mock.patch('users.adapters.AutoConnectSocialAccountAdapter.is_open_for_signup', return_value=False):
            response = self.accept(offer)

        self.assert_refused(response, under='non_field_errors')
        self.assertFalse(User.objects.exists())


class SigningOutOfIt(NewAccountCase):
    def test_on_the_web_the_sign_out_ends_the_ibercivis_session(self):
        key = self.accept(self.offer()).json()['key']

        response = APIClient().post(SIGN_OUT, HTTP_AUTHORIZATION=f'Token {key}')

        self.assertTrue(response.json()['ibercivis_sign_out_url'].startswith(END_SESSION_ENDPOINT))

    def test_from_the_mobile_app_the_token_is_a_phone_s_and_keeps_no_sign_out(self):
        key = self.accept(self.offer(redirect_uri=MOBILE_REDIRECT_URI)).json()['key']

        self.assertEqual(SignInToken.objects.get(key=key).client, SignInToken.Client.PHONE)
        self.assertFalse(IbercivisAccountSignOut.objects.exists())
