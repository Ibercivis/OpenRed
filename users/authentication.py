"""Sign-in tokens: one for each sign-in, which client each went to, and how
long it lasts.

A token in a browser ends `SIGN_IN_TOKEN_BROWSER_LIFETIME` after the sign-in,
used or not, because a browser may be a shared computer somebody walked away
from. A token on a phone ends after `SIGN_IN_TOKEN_PHONE_IDLE_LIFETIME` without
use, and every use renews it.

A token past its end is refused with DRF's own answer to a token it does not
know, and deleted as it is refused. The Flutter app already handles that
answer, as it does for a token deleted by signing out.
"""
from datetime import timedelta

from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from rest_framework import exceptions
from rest_framework.authentication import TokenAuthentication

from users.models import SignInToken

# Sent by the Flutter app on every request, naming itself and its version:
# `X-Citsci-App: openred/2.0.0+20`. Only its presence is read here.
MOBILE_APP_HEADER = 'X-Citsci-App'
# What Dart's HTTP client sends as `User-Agent` unless told otherwise, so every
# build of the Flutter app already installed sends it, the header or not.
FLUTTER_USER_AGENT_PREFIX = 'Dart/'

# A phone token's use is written at most this often, so a request costs no write.
LAST_USED_RESOLUTION = timedelta(days=1)


class SignInTokenAuthentication(TokenAuthentication):
    model = SignInToken

    def authenticate_credentials(self, key):
        user, token = super().authenticate_credentials(key)
        now = timezone.now()
        if has_expired(token, now):
            # Its `IbercivisAccountSignOut`, if any, goes with it.
            token.delete()
            raise exceptions.AuthenticationFailed(_('Invalid token.'))
        if token.client == SignInToken.Client.PHONE and now - token.last_used >= LAST_USED_RESOLUTION:
            # Held to the same condition in the database, so the requests a phone sends together
            # write once, and none moves `last_used` back.
            SignInToken.objects.filter(
                pk=token.pk, last_used__lte=now - LAST_USED_RESOLUTION,
            ).update(last_used=now)
        return user, token


def has_expired(token, now):
    if token.client == SignInToken.Client.PHONE:
        return token.last_used <= now - settings.SIGN_IN_TOKEN_PHONE_IDLE_LIFETIME
    return token.created <= now - settings.SIGN_IN_TOKEN_BROWSER_LIFETIME


def expired(now):
    """`has_expired`, as a filter."""
    return (
        Q(client=SignInToken.Client.PHONE, last_used__lte=now - settings.SIGN_IN_TOKEN_PHONE_IDLE_LIFETIME)
        | Q(client=SignInToken.Client.BROWSER, created__lte=now - settings.SIGN_IN_TOKEN_BROWSER_LIFETIME)
    )


def client_of(request):
    """Whether a sign-in request comes from the Flutter app or from a browser.

    Anything that is not recognisably the Flutter app is a browser. A forged
    header gains its sender nothing but a longer-lived token of their own.
    """
    if (request.headers.get(MOBILE_APP_HEADER)
            or request.headers.get('User-Agent', '').startswith(FLUTTER_USER_AGENT_PREFIX)):
        return SignInToken.Client.PHONE
    return SignInToken.Client.BROWSER


def create_sign_in_token(token_model, user, serializer):
    """dj-rest-auth's `TOKEN_CREATOR`: a new token on every sign-in, where its
    default hands back the one the user already has.

    A view that knows its client better than the request's headers do says so
    in `sign_in_client`, as the Ibercivis sign-in does from its callback.

    The account's expired tokens are deleted first. A token left in a browser
    nobody returns to is never presented again, so it would not be deleted as
    it is refused, and no periodic task deletes it either.
    """
    token_model.objects.filter(expired(timezone.now()), user=user).delete()
    view = serializer.context['view']
    client = getattr(view, 'sign_in_client', None) or client_of(serializer.context['request'])
    return token_model.objects.create(user=user, client=client)
