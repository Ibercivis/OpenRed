"""Tests for `users/ibercivis_account_email.py` and the routes it lists."""
from unittest import mock

from allauth.account.models import EmailAddress
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from users.test_ibercivis_account_sign_in import SAYS, SignInCase, an_id_token

NEW_ADDRESS = 'somewhere-new@openred.invalid'


class AChangeOfAddressThroughTheAPI:
    """Each route that takes `UserSerializer`'s `email`. Subclasses name the route."""

    def setUp(self):
        self.person = User.objects.create_user('person', 'person@openred.invalid', 'a-password-1')
        self.client = APIClient()
        self.client.force_authenticate(self.person)

    def route(self):
        raise NotImplementedError

    def change(self, email):
        return self.client.patch(self.route(), {'email': email}, format='json')

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=True)
    def test_is_refused_with_the_setting_on(self):
        response = self.change(NEW_ADDRESS)

        self.assertEqual(response.status_code, 403, response.content)
        self.assertEqual(response.json()['code'], 'ibercivis_account_only')
        self.person.refresh_from_db()
        self.assertEqual(self.person.email, 'person@openred.invalid')

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=True)
    def test_sending_the_present_address_back_is_not_a_change(self):
        response = self.client.put(self.route(), {'email': 'person@openred.invalid'}, format='json')

        self.assertEqual(response.status_code, 200, response.content)

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=True)
    def test_a_change_of_letter_case_is_a_change_too(self):
        self.assertEqual(self.change('PERSON@openred.invalid').status_code, 403)

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=False)
    def test_works_as_before_with_the_setting_off(self):
        response = self.change(NEW_ADDRESS)

        self.assertEqual(response.status_code, 200, response.content)
        self.person.refresh_from_db()
        self.assertEqual(self.person.email, NEW_ADDRESS)


class TheSignedInAccount(AChangeOfAddressThroughTheAPI, TestCase):
    """dj-rest-auth's `/dj-rest-auth/user/`, which the web app reads its account from."""

    def route(self):
        return '/dj-rest-auth/user/'


class TheAccountByItsId(AChangeOfAddressThroughTheAPI, TestCase):
    """`/api/users/<id>/`, which lets each account reach only its own row."""

    def route(self):
        return f'/api/users/{self.person.pk}/'


class AllauthsPageForAddresses(TestCase):
    """`/accounts/email/`, where a signed-in session adds an address and makes it the primary one."""

    def setUp(self):
        self.person = User.objects.create_user('person', 'person@openred.invalid', 'a-password-1')
        EmailAddress.objects.create(user=self.person, email='person@openred.invalid', verified=True, primary=True)
        self.client.force_login(self.person)

    def add(self):
        return self.client.post('/accounts/email/', {'action_add': '', 'email': NEW_ADDRESS})

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=True)
    def test_is_refused_with_the_setting_on(self):
        self.assertEqual(self.client.get('/accounts/email/').status_code, 403)
        self.assertEqual(self.add().status_code, 403)
        self.assertFalse(EmailAddress.objects.filter(email=NEW_ADDRESS).exists())

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=False)
    def test_works_as_before_with_the_setting_off(self):
        self.assertEqual(self.client.get('/accounts/email/').status_code, 200)
        self.add()
        self.assertTrue(EmailAddress.objects.filter(user=self.person, email=NEW_ADDRESS).exists())


class TheAdmin(TestCase):
    """Staff at the Django admin."""

    def setUp(self):
        self.person = User.objects.create_user('person', 'person@openred.invalid', 'a-password-1')
        self.address = EmailAddress.objects.create(
            user=self.person, email='person@openred.invalid', verified=True, primary=True,
        )
        staff = User.objects.create_superuser('staff', 'staff@openred.invalid', 'a-password-2')
        # The admin's password form is closed with the setting on, so staff
        # arrive already signed in, as the admin's single-use link leaves them.
        self.client.force_login(staff)

    def save_the_user_form(self):
        return self.client.post(f'/admin/auth/user/{self.person.pk}/change/', {
            'username': 'person',
            'email': NEW_ADDRESS,
            'is_active': 'on',
            'date_joined_0': '2026-01-01',
            'date_joined_1': '00:00:00',
            # The form also has the person's sign-ins (users/admin.py). The
            # person has none, but the admin refuses a form without these fields.
            'sign_in_tokens-TOTAL_FORMS': '0',
            'sign_in_tokens-INITIAL_FORMS': '0',
        })

    def the_user_form(self):
        return self.client.get(f'/admin/auth/user/{self.person.pk}/change/')

    def the_address_form(self):
        return self.client.get(f'/admin/account/emailaddress/{self.address.pk}/change/')

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=True)
    def test_the_user_form_shows_the_address_and_does_not_change_it(self):
        form = self.the_user_form()
        self.assertContains(form, 'person@openred.invalid')
        self.assertNotContains(form, 'name="email"')

        self.assertEqual(self.save_the_user_form().status_code, 302)
        self.person.refresh_from_db()
        self.assertEqual(self.person.email, 'person@openred.invalid')

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=False)
    def test_the_user_form_changes_the_address_as_before_with_the_setting_off(self):
        self.assertContains(self.the_user_form(), 'name="email"')

        self.assertEqual(self.save_the_user_form().status_code, 302)
        self.person.refresh_from_db()
        self.assertEqual(self.person.email, NEW_ADDRESS)

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=True)
    def test_an_address_row_can_be_read_but_not_changed_or_added(self):
        form = self.the_address_form()
        self.assertEqual(form.status_code, 200)
        self.assertNotContains(form, 'name="email"')

        self.client.post(f'/admin/account/emailaddress/{self.address.pk}/change/', {
            'user': self.person.pk, 'email': NEW_ADDRESS, 'verified': 'on', 'primary': 'on',
        })
        self.address.refresh_from_db()
        self.assertEqual(self.address.email, 'person@openred.invalid')

        self.assertEqual(self.client.get('/admin/account/emailaddress/add/').status_code, 403)

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=True)
    def test_no_action_marks_an_address_confirmed(self):
        self.address.verified = False
        self.address.save()

        self.client.post('/admin/account/emailaddress/', {
            'action': 'make_verified', '_selected_action': [self.address.pk],
        })

        self.address.refresh_from_db()
        self.assertFalse(self.address.verified)

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=False)
    def test_an_address_row_can_be_changed_as_before_with_the_setting_off(self):
        self.assertContains(self.the_address_form(), 'name="email"')
        self.assertEqual(self.client.get('/admin/account/emailaddress/add/').status_code, 200)

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=True)
    def test_an_account_can_still_be_deleted(self):
        # Deleting an account deletes its address rows, which needs the right
        # to delete them.
        response = self.client.post(f'/admin/auth/user/{self.person.pk}/delete/', {'post': 'yes'})

        self.assertEqual(response.status_code, 302)
        self.assertFalse(User.objects.filter(pk=self.person.pk).exists())


@override_settings(IBERCIVIS_ACCOUNT_ONLY=True)
class TheAddressAtEachIbercivisSignIn(SignInCase):
    """An account that signs in with an Ibercivis account takes the address the ID token carries."""

    def setUp(self):
        super().setUp()
        with override_settings(IBERCIVIS_ACCOUNT_ONLY=False):
            self.assertEqual(self.sign_in().status_code, 200)
        self.person = User.objects.get(email=SAYS['email'])

    def sign_in_with(self, **claims):
        response = self.sign_in(an_id_token(**claims))
        self.assertEqual(response.status_code, 200, response.content)
        return self.me(response.json()['key'])

    def addresses(self):
        return list(EmailAddress.objects.filter(user=self.person).values_list('email', 'verified', 'primary'))

    def test_a_new_address_is_copied_onto_the_account(self):
        me = self.sign_in_with(email=NEW_ADDRESS)

        self.assertEqual(me['email'], NEW_ADDRESS)
        self.assertEqual(me['id'], self.person.pk)
        self.assertEqual(self.addresses(), [(NEW_ADDRESS, True, True)])

    def test_the_old_address_is_left_for_somebody_else(self):
        self.sign_in_with(email=NEW_ADDRESS)

        self.assertFalse(User.objects.filter(email__iexact=SAYS['email']).exists())
        self.assertFalse(EmailAddress.objects.filter(email__iexact=SAYS['email']).exists())

    def test_an_address_the_service_did_not_confirm_changes_nothing_and_is_logged(self):
        with self.assertLogs('users.ibercivis_account_email', 'WARNING') as logged:
            me = self.sign_in_with(email=NEW_ADDRESS, email_verified=False)

        self.assertEqual(me['email'], SAYS['email'])
        self.assertEqual(self.addresses(), [(SAYS['email'], True, True)])
        [line] = logged.output
        self.assertIn(str(self.person.pk), line)
        self.assertNotIn(NEW_ADDRESS.split('@')[0], line.lower())

    def test_the_same_address_in_other_letter_case_changes_nothing(self):
        me = self.sign_in_with(email=SAYS['email'].upper())

        self.assertEqual(me['email'], SAYS['email'])
        self.assertEqual(self.addresses(), [(SAYS['email'], True, True)])

    def test_the_same_address_gets_its_confirmed_row_back_after_staff_deleted_it(self):
        EmailAddress.objects.filter(user=self.person).delete()

        me = self.sign_in_with(email=SAYS['email'])

        self.assertEqual(me['email'], SAYS['email'])
        self.assertEqual(self.addresses(), [(SAYS['email'], True, True)])

    def test_an_address_another_account_holds_changes_nothing_and_is_logged(self):
        other = User.objects.create_user('other', NEW_ADDRESS.upper(), 'a-password-1')

        with self.assertLogs('users.ibercivis_account_email', 'WARNING') as logged:
            me = self.sign_in_with(email=NEW_ADDRESS)

        self.assertEqual(me['email'], SAYS['email'])
        self.assertEqual(self.addresses(), [(SAYS['email'], True, True)])
        [line] = logged.output
        self.assertIn(str(self.person.pk), line)
        self.assertIn(f'account {other.pk} ', line)
        # Neither address goes into the log.
        self.assertNotIn(NEW_ADDRESS.split('@')[0], line.lower())
        self.assertNotIn(SAYS['email'].split('@')[0], line)

    def test_an_address_another_sign_in_takes_at_the_same_moment_changes_nothing_and_is_logged(self):
        # Another account takes the address after the check and before the
        # write, so the database refuses the write. The rollback also removes
        # the other account's row, so nothing below looks for it.
        other = User.objects.create_user('other', 'other@openred.invalid', 'a-password-1')
        save = User.save

        def another_sign_in_takes_it_first(user, *args, **kwargs):
            if kwargs.get('update_fields') == ['email']:
                EmailAddress.objects.create(user=other, email=NEW_ADDRESS, verified=True)
            return save(user, *args, **kwargs)

        with mock.patch.object(User, 'save', autospec=True, side_effect=another_sign_in_takes_it_first), \
                self.assertLogs('users.ibercivis_account_email', 'WARNING') as logged:
            me = self.sign_in_with(email=NEW_ADDRESS)

        self.assertEqual(me['email'], SAYS['email'])
        self.assertEqual(self.addresses(), [(SAYS['email'], True, True)])
        [line] = logged.output
        self.assertIn(str(self.person.pk), line)
        self.assertNotIn(NEW_ADDRESS.split('@')[0], line.lower())

    def test_an_address_another_account_holds_only_in_allauths_table_changes_nothing(self):
        other = User.objects.create_user('other', 'other@openred.invalid', 'a-password-1')
        EmailAddress.objects.create(user=other, email=NEW_ADDRESS, verified=False)

        with self.assertLogs('users.ibercivis_account_email', 'WARNING'):
            me = self.sign_in_with(email=NEW_ADDRESS)

        self.assertEqual(me['email'], SAYS['email'])

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=False)
    def test_with_the_setting_off_the_address_stays_as_it_was(self):
        me = self.sign_in_with(email=NEW_ADDRESS)

        self.assertEqual(me['email'], SAYS['email'])
        self.assertEqual(self.addresses(), [(SAYS['email'], True, True)])


class TheClientsAskWhereTheAddressChanges(TestCase):
    """`GET /dj-rest-auth/sign-in-options/` names the page of the Ibercivis account,
    where the web app's profile page sends a person to change their address."""

    def options(self):
        return APIClient().get('/dj-rest-auth/sign-in-options/').json()

    @override_settings(IBERCIVIS_ACCOUNT_ISSUER='http://ibercivis.test/realms/citsci')
    def test_it_is_the_account_page_of_the_issuer(self):
        self.assertEqual(self.options()['ibercivis_account_url'], 'http://ibercivis.test/realms/citsci/account')

    @override_settings(IBERCIVIS_ACCOUNT_ISSUER='http://ibercivis.test/realms/citsci/')
    def test_a_trailing_slash_on_the_issuer_makes_no_double_slash(self):
        self.assertEqual(self.options()['ibercivis_account_url'], 'http://ibercivis.test/realms/citsci/account')

    @override_settings(IBERCIVIS_ACCOUNT_ISSUER='')
    def test_it_is_null_without_an_ibercivis_account_configured(self):
        self.assertIsNone(self.options()['ibercivis_account_url'])
