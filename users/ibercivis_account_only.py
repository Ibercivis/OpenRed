"""`IBERCIVIS_ACCOUNT_ONLY`: an Ibercivis account becomes the only way in.

With the setting on, every route in `CLOSED`, and every route under
`CLOSED_UNDER`, answers 403 with the code `ibercivis_account_only`. With it off,
each one works as it did. What that means for the people using OpenRed is in
LOCAL-DEV.md.

`CLOSED` names them by the URL names the libraries give them. The inventory in
`test_ibercivis_account_only.py` fails when a new route reachable without an
account is neither closed nor listed as harmless.

What stays open:

- `POST /dj-rest-auth/ibercivis/`, the way in that remains, and the two steps a
  first sign-in goes through, which are on whenever the setting is
  (`users/account_link.py`).
- Everything that needs a signed-in account already.
- The admin's single-use links, in `admin_sign_in_link.py`, which is how staff
  reach the admin.
- A device's ingest token, which is a machine's and not a person's.
  `manage.py end_every_sign_in` ends every ingest token already issued.

The React app and the Flutter app ask `GET /dj-rest-auth/sign-in-options/` which
of their forms to show.
"""
from django.conf import settings
from django.contrib import admin
from django.http import JsonResponse
from django.shortcuts import render
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from users.older_app_builds import is_an_older_app_build, update_notice

#: Every way in that the setting closes, by URL name.
CLOSED = frozenset({
    # Signing in with a password, on the web and in the Flutter client.
    'rest_login',
    # Registering, and the confirmation mail that completes it. Confirming an
    # address is closed too: it is what decides whether an existing account
    # can be linked, and that should not change while the setting is on. The
    # last two are dj-rest-auth's placeholders for the mail's link.
    'rest_register',
    'rest_verify_email',
    'rest_resend_email',
    'account_confirm_email',
    'account_email_verification_sent',
    # Resetting a password, which is signing in by another name: asking for the
    # mail, the React app's page posting its link, and Django's own form, which
    # takes the same kind of link with no client at all.
    'rest_password_reset',
    'rest_password_reset_confirm',
    'password_reset_confirm',
    # Changing a password needs a token and no old password, so an account with
    # none, such as one an Ibercivis account created, could set one that works
    # the moment the setting is turned off. No client calls it.
    'rest_password_change',
    # OpenRed's own Google sign-in, and allauth's page for the same.
    'google_login',
    # The admin's password form.
    'admin:login',
})

#: allauth's own pages: its sign-in, sign-up, password reset and provider
#: buttons. Unused by every client, yet each one signs somebody in.
CLOSED_UNDER = 'accounts/'

MESSAGE = (
    'OpenRed ya no admite contraseñas, registro ni Google propios. '
    'Inicia sesión con tu cuenta Ibercivis, con el correo electrónico de tu cuenta de OpenRed.'
)
CODE = 'ibercivis_account_only'


class IbercivisAccountOnlyMiddleware:
    """Answers every route the setting closes with a refusal while it is on."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        match = request.resolver_match
        if not settings.IBERCIVIS_ACCOUNT_ONLY or not (
            match.view_name in CLOSED or match.route.startswith(CLOSED_UNDER)
        ):
            return None
        if match.view_name == 'admin:login':
            return render(request, 'admin/ibercivis_account_only.html', {
                **admin.site.each_context(request),
                'title': 'Iniciar sesión',
            }, status=403)
        if is_an_older_app_build(request):
            notice = update_notice()
            # Its sign-up screen never prints `detail`. A list: it prints the first item.
            return JsonResponse(
                {'detail': notice, 'non_field_errors': [notice], 'code': CODE}, status=403,
            )
        return JsonResponse({'detail': MESSAGE, 'code': CODE}, status=403)


class SignInOptionsView(APIView):
    """
    GET /dj-rest-auth/sign-in-options/

    Response: `{"ibercivis_account_only": true, "ibercivis_account_url": ...,
    "app_sign_in": {"issuer": ..., "client_id": ...}}`.
    The first is true while the setting is on. The React app reads it to decide
    whether to show the password form, the password reset pages and the Google
    button. The second is the page of the Ibercivis account, where a person
    changes their email address while the setting is on, or null where no
    Ibercivis account is configured. The third is the service the Flutter app
    opens in the browser, or null where this API does not accept the app's
    callback. It is answered with the setting off too: the app then offers it
    only to the people who test the sign-in.
    """
    permission_classes = [AllowAny]
    # A client signed in before the tokens were revoked still sends its token,
    # and would be answered 401 instead of being told which forms to show.
    authentication_classes = []

    def get(self, request):
        return Response({
            'ibercivis_account_only': settings.IBERCIVIS_ACCOUNT_ONLY,
            'ibercivis_account_url': ibercivis_account_url(),
            'app_sign_in': app_sign_in(),
        })


def ibercivis_account_url():
    """The Ibercivis service's page for the account, or None without an issuer."""
    issuer = settings.IBERCIVIS_ACCOUNT_ISSUER
    return issuer.rstrip('/') + '/account' if issuer else None


def app_sign_in():
    """The service and this API's client there, or None if the app cannot use it."""
    if not (settings.IBERCIVIS_ACCOUNT_ISSUER and settings.IBERCIVIS_ACCOUNT_MOBILE_REDIRECT_URI):
        return None
    return {
        'issuer': settings.IBERCIVIS_ACCOUNT_ISSUER,
        'client_id': settings.IBERCIVIS_ACCOUNT_CLIENT_ID,
    }
