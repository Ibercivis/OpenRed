"""What the builds of the Flutter app that send no `X-Citsci-App` show: a notice to
update once `IBERCIVIS_ACCOUNT_ONLY` is on, in the fields they print, and a request
to sign in when their track list is refused.
"""
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from users.ibercivis_account_only import CODE, MESSAGE
from users.test_app_contract import FROM_THE_APP

AN_OLDER_BUILD = {'HTTP_USER_AGENT': 'Dart/3.5 (dart:io)'}
A_BROWSER = {'HTTP_USER_AGENT': 'Mozilla/5.0 (X11; Linux x86_64) Chrome/131.0.0.0 Safari/537.36'}

DOWNLOAD_PAGE = 'https://openred.test/app/'
UPLOAD = '/api/tracks/upload_json/'


def upload_a_track(authorization='Token deleted-long-ago', **headers):
    return APIClient().post(
        UPLOAD, {'name': 'A drive'}, format='json', HTTP_AUTHORIZATION=authorization, **headers,
    )


def list_tracks(path, **headers):
    return APIClient().get(path, HTTP_AUTHORIZATION='Token deleted-long-ago', **headers)


@override_settings(IBERCIVIS_ACCOUNT_ONLY=True, APP_DOWNLOAD_URL=DOWNLOAD_PAGE)
class ClosedWaysIn(TestCase):
    def test_password_google_and_sign_up_tell_an_older_build_to_update(self):
        for way_in in ('login', 'google', 'registration'):
            with self.subTest(way_in):
                response = APIClient().post(
                    f'/dj-rest-auth/{way_in}/', {}, format='json', **AN_OLDER_BUILD,
                )

                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.json()['code'], CODE)
                # A list, because the build prints its first item.
                [notice] = response.json()['non_field_errors']
                self.assertIn(DOWNLOAD_PAGE, notice)
                self.assertEqual(response.json()['detail'], notice)

    def test_the_web_app_and_the_new_app_get_the_refusal_they_always_got(self):
        for client in (A_BROWSER, FROM_THE_APP):
            with self.subTest(client):
                response = APIClient().post('/dj-rest-auth/login/', {}, format='json', **client)

                self.assertEqual(response.json(), {'detail': MESSAGE, 'code': CODE})


@override_settings(IBERCIVIS_ACCOUNT_ONLY=True, APP_DOWNLOAD_URL=DOWNLOAD_PAGE)
class UploadingATrackWithADeletedToken(TestCase):
    def test_an_older_build_is_told_to_update(self):
        response = upload_a_track(**AN_OLDER_BUILD)

        self.assertEqual(response.status_code, 401)
        self.assertIn(DOWNLOAD_PAGE, response.json()['detail'])

    def test_the_notice_holds_no_word_the_build_replaces_with_its_own_text(self):
        notice = upload_a_track(**AN_OLDER_BUILD).json()['detail'].lower()

        self.assertNotIn('unauthorized', notice)
        self.assertNotIn('not authenticated', notice)

    def test_the_new_app_gets_the_usual_answer(self):
        self.assertNotIn(DOWNLOAD_PAGE, upload_a_track(**FROM_THE_APP).json()['detail'])

    def test_the_notice_can_be_read_before_it_disappears(self):
        """The build shows it for about four seconds, in both languages."""
        notice = upload_a_track(**AN_OLDER_BUILD).json()['detail']

        self.assertLessEqual(len(notice.split()), 25)

    @override_settings(APP_DOWNLOAD_URL='')
    def test_without_a_download_page_the_notice_still_names_the_store(self):
        notice = upload_a_track(**AN_OLDER_BUILD).json()['detail']

        self.assertTrue(notice.endswith('App store'), notice)

    @override_settings(IBERCIVIS_ACCOUNT_ONLY=False)
    def test_with_the_setting_off_nobody_is_told_to_update(self):
        response = upload_a_track(**AN_OLDER_BUILD)

        self.assertEqual(response.status_code, 401)
        self.assertNotIn(DOWNLOAD_PAGE, response.json()['detail'])


class ListingTracksWithADeletedToken(TestCase):
    """The answer is the same with `IBERCIVIS_ACCOUNT_ONLY` on and off."""

    def test_an_older_build_gets_the_text_that_opens_the_sign_in(self):
        """The build looks for "invalid token" in it, and this API answers in Spanish."""
        for setting in (True, False):
            for track_list in ('/api/tracks/', '/api/tracks/my_tracks/'):
                with self.subTest(track_list, setting=setting), \
                        override_settings(IBERCIVIS_ACCOUNT_ONLY=setting):
                    response = list_tracks(track_list, **AN_OLDER_BUILD)

                    self.assertEqual(response.status_code, 401)
                    self.assertEqual(response.json()['detail'], 'Invalid token.')

    def test_everybody_else_gets_the_usual_answer(self):
        for setting in (True, False):
            for client in (A_BROWSER, FROM_THE_APP):
                with self.subTest(client, setting=setting), \
                        override_settings(IBERCIVIS_ACCOUNT_ONLY=setting):
                    response = list_tracks('/api/tracks/', **client)

                    self.assertEqual(response.status_code, 401)
                    self.assertEqual(response.json()['detail'], 'Token no válido.')
