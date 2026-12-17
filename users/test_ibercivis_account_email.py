"""The email address of an account while `IBERCIVIS_ACCOUNT_ONLY` is on.

The address changes only in the Ibercivis account, and OpenRed copies it at each
Ibercivis sign-in. `users/ibercivis_account_email.py` says why.
"""
from allauth.account.models import EmailAddress
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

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
