"""Sign-in tokens: one for each sign-in, where DRF's `Token` is one per user."""
from rest_framework.authentication import TokenAuthentication

from users.models import SignInToken


class SignInTokenAuthentication(TokenAuthentication):
    model = SignInToken


def create_sign_in_token(token_model, user, serializer):
    """dj-rest-auth's `TOKEN_CREATOR`: a new token on every sign-in, where its
    default hands back the one the user already has."""
    return token_model.objects.create(user=user)
