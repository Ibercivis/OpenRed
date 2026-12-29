"""The API's own registration endpoint stays open while `IBERCIVIS_ACCOUNT_ONLY`
is off: the web app and the Flutter client create accounts with it."""
from django.test import TestCase
from rest_framework.test import APIClient


class RegistrationStaysOpen(TestCase):
    def test_the_endpoint_answers_rather_than_404(self):
        response = APIClient().post('/dj-rest-auth/registration/', {}, format='json')

        # 400 for an empty body: the route is there and the serializer refused it.
        self.assertEqual(response.status_code, 400, response.content)
