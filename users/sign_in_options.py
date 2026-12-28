"""Which ways to sign in this API accepts, for the clients that ask."""
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView


class SignInOptionsView(APIView):
    """
    GET /dj-rest-auth/sign-in-options/

    Response: `{"ibercivis_account_only": false}`: the password, Google and
    sign-up work. The Flutter app asks before it shows its sign-in screen. Always
    false here, because this version has no sign-in with an Ibercivis account.
    """
    permission_classes = [AllowAny]
    # For the same reason as in minimum_app_build.py.
    authentication_classes = []

    def get(self, request):
        return Response({'ibercivis_account_only': False})
