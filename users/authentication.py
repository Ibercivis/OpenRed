"""Sign-in tokens: one for each sign-in, and which client each went to."""
from rest_framework.authentication import TokenAuthentication

from users.models import SignInToken

# Sent by the Flutter app on every request, naming itself and its version:
# `X-Citsci-App: openred/2.0.0+20`. Only its presence is read here.
MOBILE_APP_HEADER = 'X-Citsci-App'
# What Dart's HTTP client sends as `User-Agent` unless told otherwise, so every
# build of the Flutter app already installed sends it, the header or not.
FLUTTER_USER_AGENT_PREFIX = 'Dart/'


class SignInTokenAuthentication(TokenAuthentication):
    model = SignInToken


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
    """
    view = serializer.context['view']
    client = getattr(view, 'sign_in_client', None) or client_of(serializer.context['request'])
    return token_model.objects.create(user=user, client=client)
