"""A Django session is signed out `SIGN_IN_TOKEN_BROWSER_LIFETIME` after signing
in, the same limit a browser's sign-in token has (`users/authentication.py`).

The API answers a sign-in with a token, but a session can open beside it.
allauth signs the account in to Django on a Google or Ibercivis sign-in,
whatever dj-rest-auth's `SESSION_LOGIN` says. Staff sign in to the admin with
a session. With `ENABLE_SESSION_AUTH` on, that session also authenticates the
API.

`SESSION_COOKIE_AGE` alone does not hold the limit. Django sets a session's
expiry again each time it saves the session, to `SESSION_COOKIE_AGE` from that
moment, so any request that writes to the session moves the end forward.

So the session keeps the moment it was first seen signed in, and a request
that arrives after the limit is signed out before the view runs. The request
that signs in is the first to see the session signed in, so that moment is the
sign-in, whichever way it came in, with no signal to connect. A session signed
in before this existed gets its moment at its next request instead.

Signing in again as the same account keeps the moment. Signing in as somebody
else empties the session, so the clock starts again.
"""
from django.conf import settings
from django.contrib.auth import SESSION_KEY, logout
from django.utils import timezone

SIGNED_IN_AT = 'signed_in_at'


class SessionLifetimeMiddleware:
    """Signs a session out `SIGN_IN_TOKEN_BROWSER_LIFETIME` after it was signed in.

    It comes after `AuthenticationMiddleware`: `logout()` replaces the
    `request.user` that one set.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Reading a session marks the response `Vary: Cookie`, so it is read only where it can
        # matter: on the way in, a request that brought a session cookie; on the way out, a
        # request whose view used the session, which signing in does.
        if (request.session.session_key is not None
                and self._is_signed_in(request) and self._has_expired(request.session)):
            logout(request)

        response = self.get_response(request)

        if (request.session.accessed
                and self._is_signed_in(request) and SIGNED_IN_AT not in request.session):
            request.session[SIGNED_IN_AT] = timezone.now().timestamp()
        return response

    @staticmethod
    def _is_signed_in(request):
        return SESSION_KEY in request.session

    @staticmethod
    def _has_expired(session):
        signed_in_at = session.get(SIGNED_IN_AT)
        cutoff = timezone.now() - settings.SIGN_IN_TOKEN_BROWSER_LIFETIME
        return signed_in_at is not None and signed_in_at <= cutoff.timestamp()
