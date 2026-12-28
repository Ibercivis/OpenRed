"""The oldest build of the Flutter app this API accepts.

The app asks at every launch. A build with a lower number than
`MINIMUM_APP_BUILD` shows a message to update, with `APP_DOWNLOAD_URL`, and goes
no further. A launch that gets no answer starts as usual, because recording a
track needs no network.

It compares the build number and not the version. Every release must raise that
number on both platforms. Android does not install a lower number over a higher
one, but the App Store accepts a lower number in a new version.
"""
from django.conf import settings
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView


class MinimumAppBuildView(APIView):
    """
    GET /api/minimum-app-build/

    Response: `{"minimum_build": 0, "download_url": "https://..."}`.
    With 0, every build is accepted. Without a page to download the app from,
    `download_url` is an empty string.
    """
    permission_classes = [AllowAny]
    # The app may send a token that was deleted, and a 401 would hide the answer.
    authentication_classes = []

    def get(self, request):
        return Response({
            'minimum_build': settings.MINIMUM_APP_BUILD,
            'download_url': settings.APP_DOWNLOAD_URL,
        })
