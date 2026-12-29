"""`IBERCIVIS_ACCOUNT_ONLY`: every way into OpenRed but an Ibercivis account,
closed by one setting and reopened by the same one.

What it closes is in `users/ibercivis_account_only.py`. Each way in below is
tried once with the setting on and once with it off, so that reopening is shown
as plainly as closing.
"""
from datetime import datetime, timedelta
from io import StringIO
from unittest import mock
from urllib.parse import urlsplit

import responses
from allauth.account.forms import default_token_generator as allauth_token_generator
from allauth.account.models import EmailAddress, EmailConfirmation
from allauth.account.utils import user_pk_to_url_str
from django.contrib.auth import SESSION_KEY
from django.contrib.auth.models import User
from django.contrib.auth.tokens import default_token_generator as django_token_generator
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import URLResolver, get_resolver
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.test import APIClient

from devices.models import Device, DeviceModel
from measures.models import Station
from missions.models import Project
from users.ibercivis_account_only import CLOSED, CLOSED_UNDER, CODE
from users.models import SignInToken
from users.test_ibercivis_account_sign_in import (
    IBERCIVIS_ACCOUNT, SAYS, SIGN_IN, WHO_AM_I, SignInCase,
)

PASSWORD = 'their-own-password-1'
NEW_PASSWORD = 'a-new-and-long-enough-password'

GOOGLE_USERINFO = 'https://www.googleapis.com/oauth2/v2/userinfo'
WITH_GOOGLE = {
    **IBERCIVIS_ACCOUNT,
    'google': {
        'SCOPE': ['profile', 'email'],
        'VERIFIED_EMAIL': True,
        'APP': {'client_id': 'a-google-client', 'secret': 'not-a-secret'},
    },
}


def a_person(email='someone@openred.invalid', *, verified=True, **extra):
    person = User.objects.create_user(
        username=email.split('@')[0], email=email, password=PASSWORD, **extra,
    )
    EmailAddress.objects.create(user=person, email=email, verified=verified, primary=True)
    return person


def a_device_with_a_station(owner):
    """A device that uploads on its own, with the station its readings go to."""
    model = DeviceModel.objects.create(name='bGeigie', manufacturer='Safecast', max_radiation_range=1)
    device = Device.objects.create(device_model=model, serial_number='LOCAL-1', owner=owner)
    project = Project.objects.create(name='Radiation at home', project_type='radiation')
    Station.objects.create(
        device=device, user=owner, project=project, name='Roof', latitude=41.65, longitude=-0.88,
    )
    return device


def upload_a_reading(token):
    return APIClient().post(
        '/api/ingest/radiation/', {'capture_mode': 'static', 'cpm': 30, 'dose_rate': 0.1},
        format='json', HTTP_X_DEVICE_TOKEN=token,
    )


class AWayIn:
    """One way in. A subclass says how to try it, and what trying it does when
    it is open; the two cases are the same for every way in."""

    def attempt(self):
        raise NotImplementedError

    def assert_it_worked(self, response):
        raise NotImplementedError

    def assert_nothing_happened(self):
        raise NotImplementedError

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=True)
    def test_is_refused_with_the_setting_on(self):
        response = self.attempt()

        self.assertEqual(response.status_code, 403, response.content)
        self.assertEqual(response.json()['code'], CODE)
        self.assertIn('Ibercivis', response.json()['detail'])
        self.assert_nothing_happened()

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=False)
    def test_works_again_with_the_setting_off(self):
        self.assert_it_worked(self.attempt())


class SigningInWithAPassword(AWayIn, TestCase):
    """The React app's form and the Flutter client's."""

    def setUp(self):
        self.person = a_person()

    def attempt(self):
        return APIClient().post(
            '/dj-rest-auth/login/',
            {'email': 'someone@openred.invalid', 'password': PASSWORD}, format='json',
        )

    def assert_it_worked(self, response):
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(SignInToken.objects.get(key=response.json()['key']).user, self.person)

    def assert_nothing_happened(self):
        self.assertFalse(SignInToken.objects.exists())


class Registering(AWayIn, TestCase):
    """The Flutter client's registration."""

    def attempt(self):
        return APIClient().post(
            '/dj-rest-auth/registration/',
            {'email': 'newcomer@openred.invalid', 'password1': NEW_PASSWORD, 'password2': NEW_PASSWORD},
            format='json',
        )

    def assert_it_worked(self, response):
        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(User.objects.filter(email='newcomer@openred.invalid').exists())

    def assert_nothing_happened(self):
        self.assertFalse(User.objects.exists())
        self.assertEqual(mail.outbox, [])


class ConfirmingAnAddress(AWayIn, TestCase):
    """Not a sign-in, but it is the last step of registering, and a confirmed
    address is what linking asks for."""

    def setUp(self):
        self.person = a_person(verified=False)
        self.address = EmailAddress.objects.get(user=self.person)
        self.confirmation = EmailConfirmation.create(self.address)
        self.confirmation.sent = self.confirmation.created
        self.confirmation.save()

    def attempt(self):
        return APIClient().post(
            '/dj-rest-auth/registration/verify-email/', {'key': self.confirmation.key}, format='json',
        )

    def assert_it_worked(self, response):
        self.assertEqual(response.status_code, 200, response.content)
        self.address.refresh_from_db()
        self.assertTrue(self.address.verified)

    def assert_nothing_happened(self):
        self.address.refresh_from_db()
        self.assertFalse(self.address.verified)


class AskingForTheConfirmationMailAgain(AWayIn, TestCase):

    def setUp(self):
        # allauth limits how often this mail goes out, and counts in the cache,
        # which outlives the test database. LOCAL-DEV.md has the story.
        patcher = mock.patch('allauth.core.ratelimit.consume', return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        a_person(verified=False)

    def attempt(self):
        return APIClient().post(
            '/dj-rest-auth/registration/resend-email/', {'email': 'someone@openred.invalid'}, format='json',
        )

    def assert_it_worked(self, response):
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(len(mail.outbox), 1)

    def assert_nothing_happened(self):
        self.assertEqual(mail.outbox, [])


class AskingForAPasswordReset(AWayIn, TestCase):
    """The React app's "forgot your password" page."""

    def setUp(self):
        a_person()

    def attempt(self):
        return APIClient().post(
            '/dj-rest-auth/password/reset/', {'email': 'someone@openred.invalid'}, format='json',
        )

    def assert_it_worked(self, response):
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(len(mail.outbox), 1)

    def assert_nothing_happened(self):
        self.assertEqual(mail.outbox, [])


class FollowingAPasswordResetLink(AWayIn, TestCase):
    """The link the reset mail carries, posted by the React app's page. One
    mailed before the setting went on is refused, and the password it would
    have replaced is still the one stored."""

    def setUp(self):
        self.person = a_person()

    def attempt(self):
        return APIClient().post(
            '/dj-rest-auth/password/reset/confirm/',
            {'uid': user_pk_to_url_str(self.person),
             'token': allauth_token_generator.make_token(self.person),
             'new_password1': NEW_PASSWORD, 'new_password2': NEW_PASSWORD},
            format='json',
        )

    def assert_it_worked(self, response):
        self.assertEqual(response.status_code, 200, response.content)
        self.person.refresh_from_db()
        self.assertTrue(self.person.check_password(NEW_PASSWORD))

    def assert_nothing_happened(self):
        self.person.refresh_from_db()
        self.assertTrue(self.person.check_password(PASSWORD))


class ChangingAPassword(AWayIn, TestCase):
    """Signed in, an account with no password could give itself one, which
    would sign it in once the setting is off."""

    def setUp(self):
        self.person = a_person()
        self.person.set_unusable_password()
        self.person.save()
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {SignInToken.objects.create(user=self.person).key}')

    def attempt(self):
        return self.client.post(
            '/dj-rest-auth/password/change/',
            {'new_password1': NEW_PASSWORD, 'new_password2': NEW_PASSWORD}, format='json',
        )

    def assert_it_worked(self, response):
        self.assertEqual(response.status_code, 200, response.content)
        self.person.refresh_from_db()
        self.assertTrue(self.person.check_password(NEW_PASSWORD))

    def assert_nothing_happened(self):
        self.person.refresh_from_db()
        self.assertFalse(self.person.has_usable_password())


class TheAPIsOwnPasswordResetPage(TestCase):
    """`/password-reset-confirm/<uidb64>/<token>/`, Django's own form, which
    sets a password from a Django reset token without any client."""

    def setUp(self):
        self.person = a_person()
        uid = urlsafe_base64_encode(force_bytes(self.person.pk))
        self.link = f'/password-reset-confirm/{uid}/{django_token_generator.make_token(self.person)}/'

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=True)
    def test_is_refused_with_the_setting_on(self):
        response = self.client.get(self.link)

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()['code'], CODE)

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=False)
    def test_works_again_with_the_setting_off(self):
        form = self.client.get(self.link)
        self.assertEqual(form.status_code, 302)

        # The form sets the password, then looks for a page to send the person
        # to, `password_reset_complete`, which OpenRed never routed: a 500.
        self.client.raise_request_exception = False
        self.client.post(form.url, {'new_password1': NEW_PASSWORD, 'new_password2': NEW_PASSWORD})

        self.person.refresh_from_db()
        self.assertTrue(self.person.check_password(NEW_PASSWORD))


@override_settings(SOCIALACCOUNT_PROVIDERS=WITH_GOOGLE)
class SigningInWithGoogle(AWayIn, TestCase):
    """OpenRed's own Google sign-in, in the React app and the Flutter client.
    It connects to an existing account at the same address."""

    def setUp(self):
        self.person = a_person()
        self.google = responses.RequestsMock(assert_all_requests_are_fired=False)
        self.google.start()
        self.addCleanup(self.google.stop)
        self.addCleanup(self.google.reset)
        self.google.get(GOOGLE_USERINFO, json={
            'id': '1234567890', 'email': 'someone@openred.invalid', 'verified_email': True,
        })

    def attempt(self):
        return APIClient().post('/dj-rest-auth/google/', {'access_token': 'ya29.a-token'}, format='json')

    def assert_it_worked(self, response):
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(SignInToken.objects.get(key=response.json()['key']).user, self.person)

    def assert_nothing_happened(self):
        self.assertFalse(SignInToken.objects.exists())
        self.assertEqual(len(self.google.calls), 0)


class AllauthsOwnPages(TestCase):
    """Everything under `/accounts/`: allauth's own sign-in, sign-up, password
    reset and Google pages, which no client links to."""

    PAGES = [
        '/accounts/login/',
        '/accounts/signup/',
        '/accounts/password/reset/',
        '/accounts/google/login/',
        '/accounts/3rdparty/signup/',
    ]

    def setUp(self):
        self.person = a_person()

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=True)
    def test_every_page_is_refused_with_the_setting_on(self):
        for page in self.PAGES:
            with self.subTest(page):
                self.assertEqual(self.client.get(page).status_code, 403)

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=True)
    def test_its_password_form_signs_nobody_in(self):
        response = self.client.post(
            '/accounts/login/', {'login': 'someone@openred.invalid', 'password': PASSWORD},
        )

        self.assertEqual(response.status_code, 403)
        self.assertNotIn(SESSION_KEY, self.client.session)

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=False)
    def test_its_password_form_works_again_with_the_setting_off(self):
        self.client.post('/accounts/login/', {'login': 'someone@openred.invalid', 'password': PASSWORD})

        self.assertEqual(self.client.session[SESSION_KEY], str(self.person.pk))


class StaffAtTheAdmin(TestCase):
    """The admin takes a username, and the Ibercivis account sends none."""

    def setUp(self):
        self.staff = a_person('staff@openred.invalid', is_staff=True)

    def password_form(self):
        return self.client.post(
            '/admin/login/?next=/admin/',
            {'username': self.staff.username, 'password': PASSWORD, 'next': '/admin/'},
        )

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=True)
    def test_the_password_form_is_refused_and_says_how_staff_get_in(self):
        page = self.client.get('/admin/login/?next=/admin/')
        response = self.password_form()

        self.assertEqual(page.status_code, 403)
        self.assertContains(page, 'admin_sign_in_link', status_code=403)
        self.assertNotContains(page, 'type="password"', status_code=403)
        self.assertEqual(response.status_code, 403)
        self.assertNotIn(SESSION_KEY, self.client.session)

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=True)
    def test_the_job_dashboard_sends_staff_to_the_same_page(self):
        response = self.client.get('/django-rq/', follow=True)

        self.assertEqual(response.status_code, 403)
        self.assertContains(response, 'admin_sign_in_link', status_code=403)

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=False)
    def test_the_password_form_works_again_with_the_setting_off(self):
        response = self.password_form()

        self.assertRedirects(response, '/admin/', fetch_redirect_response=False)
        self.assertEqual(self.client.get('/admin/').status_code, 200)


class SettingAPasswordInTheAdmin(TestCase):
    """The admin's form that sets another account's password. It asks for no old
    password, so an account with none, such as one an Ibercivis account created,
    could get one that works the moment the setting is off."""

    def setUp(self):
        self.newcomer = User.objects.create_user('newcomer', 'newcomer@openred.invalid')
        self.client.force_login(User.objects.create_superuser('staff', 'staff@openred.invalid', PASSWORD))

    def set_a_password(self):
        return self.client.post(f'/admin/auth/user/{self.newcomer.pk}/password/', {
            'password1': NEW_PASSWORD, 'password2': NEW_PASSWORD,
        })

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=True)
    def test_with_the_setting_on_staff_set_no_password(self):
        self.assertEqual(self.set_a_password().status_code, 403)

        self.newcomer.refresh_from_db()
        self.assertFalse(self.newcomer.has_usable_password())

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=False)
    def test_with_the_setting_off_staff_set_one_as_before(self):
        self.assertEqual(self.set_a_password().status_code, 302)

        self.newcomer.refresh_from_db()
        self.assertTrue(self.newcomer.check_password(NEW_PASSWORD))


class AddingAnAccountInTheAdmin(TestCase):
    """The admin's form that creates an account sets its password too."""

    def setUp(self):
        self.client.force_login(User.objects.create_superuser('staff', 'staff@openred.invalid', PASSWORD))

    def add_an_account(self):
        return self.client.post('/admin/auth/user/add/', {
            'username': 'newcomer', 'password1': NEW_PASSWORD, 'password2': NEW_PASSWORD,
            # The form also has the new account's sign-ins, of which there are none.
            'sign_in_tokens-TOTAL_FORMS': '0', 'sign_in_tokens-INITIAL_FORMS': '0',
        })

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=True)
    def test_with_the_setting_on_staff_add_no_account(self):
        self.assertEqual(self.add_an_account().status_code, 403)

        self.assertFalse(User.objects.filter(username='newcomer').exists())

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=False)
    def test_with_the_setting_off_staff_add_one_as_before(self):
        self.assertEqual(self.add_an_account().status_code, 302)

        self.assertTrue(User.objects.get(username='newcomer').check_password(NEW_PASSWORD))


#: Routes that stay open with the setting on, each with the reason it is not
#: a way in.
OPEN_WITH_THE_SETTING_ON = {
    'ibercivis_account_login': 'the way in that remains',
    'ibercivis_account_link': 'the step that links an existing account to it',
    'ibercivis_new_account': 'the step that makes an account for it',
    'admin-sign-in-link': 'takes only a link printed by a shell on the server',
    'rest_logout': 'ends a sign-in',
    'sign-in-options': 'says whether this setting is on',
    'minimum-app-build': 'says which builds of the Flutter app are too old',
    'schema': 'the API description',
    'swagger-ui': 'the API description',
    'redoc': 'the API description',
    'rest_user_details': "the signed-in account's own profile, which sets no password",
}

#: OpenRed's own data. Read by anybody; writing needs an account, a device's
#: ingest token among them. Nothing in these apps signs anybody in.
ANONYMOUS_READING = ('devices.', 'measures.', 'missions.', 'rest_framework.routers')

#: Views that need an account without saying so in DRF's terms.
NEEDS_STAFF = ('admin:', 'rq_')

#: The sign-in libraries. A route of theirs can set a credential for an account
#: already signed in, as `rest_password_change` does, so each one is decided
#: even when it needs an account.
SIGN_IN_LIBRARIES = ('dj_rest_auth.', 'allauth.')


def every_route(resolver=None, prefix='', namespace=''):
    for pattern in (resolver or get_resolver()).url_patterns:
        if isinstance(pattern, URLResolver):
            inner = namespace + (f'{pattern.namespace}:' if pattern.namespace else '')
            yield from every_route(pattern, prefix + str(pattern.pattern), inner)
        else:
            route = prefix + str(pattern.pattern)
            name = namespace + (pattern.name or route)
            yield name, route, pattern.callback


def needs_an_account(name, callback):
    if name.startswith(NEEDS_STAFF):
        return name != 'admin:login'
    if callback.__module__.startswith(SIGN_IN_LIBRARIES):
        return False
    view = getattr(callback, 'cls', None)
    return view is not None and any(
        issubclass(permission, (IsAuthenticated, IsAdminUser))
        for permission in view.permission_classes
    )


def is_closed(name, route):
    return name in CLOSED or route.startswith(CLOSED_UNDER)


class TheInventory(TestCase):
    """Every route reachable without an account, and every route of the
    sign-in libraries, is either closed by the setting or listed above as no
    way in. A route added later that is neither
    fails here until somebody decides which it is."""

    def test_every_route_without_an_account_is_closed_or_named(self):
        undecided = sorted({
            name for name, route, callback in every_route()
            if not needs_an_account(name, callback)
            and not callback.__module__.startswith(ANONYMOUS_READING)
            and not is_closed(name, route)
            and name not in OPEN_WITH_THE_SETTING_ON
        })

        self.assertEqual(undecided, [])

    def test_everything_named_still_exists(self):
        """So that a route renamed by a library upgrade is noticed, rather
        than its old name sitting in the list protecting nothing."""
        names = {name for name, _route, _callback in every_route()}

        self.assertEqual(sorted(CLOSED - names), [])
        self.assertEqual(sorted(set(OPEN_WITH_THE_SETTING_ON) - names), [])


class EndingEverySignIn(SignInCase):
    """`manage.py end_every_sign_in`: every API token, session, pending
    confirmation link and device ingest token issued before it, refused after it."""

    def setUp(self):
        super().setUp()
        self.person = a_person()
        self.staff = a_person('staff@openred.invalid', is_staff=True)

    def signed_in_with_a_password(self):
        response = APIClient().post(
            '/dj-rest-auth/login/',
            {'email': 'someone@openred.invalid', 'password': PASSWORD}, format='json',
        )
        return response.json()['key']

    def end_every_sign_in(self):
        out = StringIO()
        call_command('end_every_sign_in', stdout=out)
        return out.getvalue()

    def test_an_api_token_issued_before_is_refused_after(self):
        key = self.signed_in_with_a_password()
        with override_settings(IBERCIVIS_ACCOUNT_ONLY=True):
            self.end_every_sign_in()

            response = APIClient().get(WHO_AM_I, HTTP_AUTHORIZATION=f'Token {key}')

        self.assertEqual(response.status_code, 401, response.content)

    def test_a_session_opened_before_is_refused_after(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get('/admin/').status_code, 200)
        with override_settings(IBERCIVIS_ACCOUNT_ONLY=True):
            self.end_every_sign_in()

            response = self.client.get('/admin/')

        self.assertEqual(response.status_code, 302)

    def test_a_confirmation_link_mailed_before_is_refused_after_even_with_the_setting_off(self):
        """allauth stores these, so they are deleted rather than left to expire."""
        unconfirmed = a_person('newcomer@openred.invalid', verified=False)
        address = EmailAddress.objects.get(user=unconfirmed)
        confirmation = EmailConfirmation.create(address)
        confirmation.sent = confirmation.created
        confirmation.save()
        with override_settings(IBERCIVIS_ACCOUNT_ONLY=True):
            self.end_every_sign_in()

        response = APIClient().post(
            '/dj-rest-auth/registration/verify-email/', {'key': confirmation.key}, format='json',
        )

        self.assertEqual(response.status_code, 404, response.content)
        address.refresh_from_db()
        self.assertFalse(address.verified)

    def test_an_ibercivis_sign_in_after_it_gets_a_token_that_works(self):
        with override_settings(IBERCIVIS_ACCOUNT_ONLY=False):
            self.sign_in()
        with override_settings(IBERCIVIS_ACCOUNT_ONLY=True):
            self.end_every_sign_in()
            response = self.sign_in()

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.me(response.json()['key'])['email'], SAYS['email'])

    def test_it_says_what_it_ended(self):
        self.signed_in_with_a_password()
        self.client.force_login(self.staff)
        with override_settings(IBERCIVIS_ACCOUNT_ONLY=True):
            out = self.end_every_sign_in()

        self.assertIn('1 API tokens', out)
        self.assertIn('1 sessions', out)

    def test_it_says_how_many_device_tokens_it_ended(self):
        device = a_device_with_a_station(self.person)
        device.issue_ingest_token()
        Device.objects.create(
            device_model=device.device_model, serial_number='LOCAL-2', owner=self.person,
        )
        with override_settings(IBERCIVIS_ACCOUNT_ONLY=True):
            out = self.end_every_sign_in()

        self.assertIn('1 device ingest tokens', out)

    def test_it_refuses_to_run_while_the_other_ways_in_are_open(self):
        """Ending every sign-in first would leave a moment in which somebody
        signs in with a password and keeps a token that survives."""
        key = self.signed_in_with_a_password()

        with self.assertRaises(CommandError):
            self.end_every_sign_in()

        self.assertTrue(SignInToken.objects.filter(key=key).exists())

    def test_no_password_is_touched(self):
        before = User.objects.get(pk=self.person.pk).password
        with override_settings(IBERCIVIS_ACCOUNT_ONLY=True):
            self.end_every_sign_in()

        self.assertEqual(User.objects.get(pk=self.person.pk).password, before)

    def test_a_device_token_issued_before_is_refused_after(self):
        token = a_device_with_a_station(self.person).issue_ingest_token()
        self.assertEqual(upload_a_reading(token).status_code, 201)
        with override_settings(IBERCIVIS_ACCOUNT_ONLY=True):
            self.end_every_sign_in()

            response = upload_a_reading(token)

        self.assertEqual(response.status_code, 403, response.content)
        self.assertEqual(response.json(), {'detail': 'Token de dispositivo inválido.'})

    def test_a_device_says_it_has_no_token_after(self):
        device = a_device_with_a_station(self.person)
        device.issue_ingest_token()
        with override_settings(IBERCIVIS_ACCOUNT_ONLY=True):
            self.end_every_sign_in()

            says = APIClient().get(f'/api/devices/{device.pk}/').json()

        self.assertEqual((says['has_ingest_token'], says['ingest_token_created_at']), (False, None))

    def test_a_device_uploads_again_with_the_new_token_its_owner_generates(self):
        self.sign_in()
        device = a_device_with_a_station(User.objects.get(email=SAYS['email']))
        device.issue_ingest_token()
        with override_settings(IBERCIVIS_ACCOUNT_ONLY=True):
            self.end_every_sign_in()
            owner = APIClient()
            owner.credentials(HTTP_AUTHORIZATION=f"Token {self.sign_in().json()['key']}")

            generated = owner.post(f'/api/devices/{device.pk}/regenerate_token/')
            self.assertEqual(generated.status_code, 200, generated.content)
            response = upload_a_reading(generated.json()['ingest_token'])

        self.assertEqual(response.status_code, 201, response.content)


@override_settings(IBERCIVIS_ACCOUNT_ONLY=True)
class AnAdminSignInLinkFromTheServer(TestCase):
    """`manage.py admin_sign_in_link`, how staff reach the admin with the
    setting on. It takes the address a staff member knows rather than a
    username."""

    def setUp(self):
        self.staff = a_person('staff@openred.invalid', is_staff=True)

    def link(self, who='staff@openred.invalid'):
        out = StringIO()
        call_command('admin_sign_in_link', who, stdout=out)
        url = next(word for word in out.getvalue().split() if word.startswith('http'))
        return urlsplit(url).path

    def follow(self, link):
        return self.client.post(link)

    def test_the_link_opens_the_admin_as_that_staff_member(self):
        response = self.follow(self.link())

        self.assertRedirects(response, '/admin/', fetch_redirect_response=False)
        admin = self.client.get('/admin/')
        self.assertEqual(admin.status_code, 200)
        self.assertEqual(admin.context['user'], self.staff)

    @override_settings(API_PUBLIC_URL='https://api.openred.invalid')
    def test_it_names_this_apis_address(self):
        out = StringIO()
        call_command('admin_sign_in_link', 'staff@openred.invalid', stdout=out)

        self.assertIn('https://api.openred.invalid/admin/sign-in/', out.getvalue())

    def test_opening_the_link_only_asks(self):
        """A mail client's or a chat's preview signs nobody in, and does not
        use the link up."""
        link = self.link()

        page = self.client.get(link)

        self.assertEqual(page.status_code, 200)
        self.assertContains(page, '<form method="post"')
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertEqual(self.follow(link).status_code, 302)

    def test_the_username_works_too(self):
        self.assertEqual(self.follow(self.link(self.staff.username)).status_code, 302)

    def test_it_works_once(self):
        link = self.link()
        self.follow(link)
        self.client.logout()

        again = self.follow(link)

        self.assertEqual(again.status_code, 403)
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_it_expires_after_ten_minutes(self):
        link = self.link()
        later = datetime.now() + timedelta(minutes=11)

        # Naive local time, which is what Django's token generator reads.
        with mock.patch('users.admin_sign_in_link.AdminSignInLinkGenerator._now', return_value=later):
            response = self.follow(link)

        self.assertEqual(response.status_code, 403)
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_a_password_reset_token_is_not_a_link(self):
        uid = self.link().split('/')[-3]
        reset_token = django_token_generator.make_token(self.staff)

        response = self.follow(f'/admin/sign-in/{uid}/{reset_token}/')

        self.assertEqual(response.status_code, 403)

    def test_it_is_not_made_for_an_account_that_is_not_staff(self):
        a_person('volunteer@openred.invalid')

        with self.assertRaises(CommandError):
            self.link('volunteer@openred.invalid')

    def test_it_is_not_made_when_two_staff_accounts_have_the_address(self):
        User.objects.create_user('staff-2', 'Staff@openred.invalid', PASSWORD, is_staff=True)

        with self.assertRaises(CommandError):
            self.link('staff@openred.invalid')

    def test_it_is_not_made_for_an_inactive_account(self):
        User.objects.filter(pk=self.staff.pk).update(is_active=False)

        with self.assertRaises(CommandError):
            self.link()

    def test_a_link_for_an_account_made_inactive_does_nothing(self):
        link = self.link()
        User.objects.filter(pk=self.staff.pk).update(is_active=False)

        self.assertEqual(self.follow(link).status_code, 403)
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_a_link_for_somebody_who_stopped_being_staff_does_nothing(self):
        link = self.link()
        User.objects.filter(pk=self.staff.pk).update(is_staff=False)

        self.assertEqual(self.follow(link).status_code, 403)
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_it_is_not_made_while_the_admin_takes_a_password(self):
        with override_settings(IBERCIVIS_ACCOUNT_ONLY=False), self.assertRaises(CommandError):
            self.link()

    def test_a_link_does_nothing_while_the_admin_takes_a_password(self):
        link = self.link()

        with override_settings(IBERCIVIS_ACCOUNT_ONLY=False):
            asked = self.client.get(link)
            followed = self.follow(link)

        self.assertEqual(asked.status_code, 404)
        self.assertEqual(followed.status_code, 404)
        self.assertNotIn(SESSION_KEY, self.client.session)


class TheClientsAskWhichFormsToShow(TestCase):
    """`GET /dj-rest-auth/sign-in-options/`, read by the React app before it
    shows a password form, the reset pages or the Google button."""

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=True)
    def test_it_says_so_when_only_an_ibercivis_account_signs_in(self):
        response = APIClient().get('/dj-rest-auth/sign-in-options/')

        self.assertEqual(response.status_code, 200)
        self.assertIs(response.json()['ibercivis_account_only'], True)

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=False)
    def test_and_when_not(self):
        response = APIClient().get('/dj-rest-auth/sign-in-options/')

        self.assertIs(response.json()['ibercivis_account_only'], False)

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=True)
    def test_a_token_that_no_longer_exists_does_not_stop_it_answering(self):
        """A client that was signed in before the revocation still sends its token."""
        response = APIClient().get(
            '/dj-rest-auth/sign-in-options/', HTTP_AUTHORIZATION='Token revoked-long-ago',
        )

        self.assertEqual(response.status_code, 200)
