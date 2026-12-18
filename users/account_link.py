"""A first Ibercivis account sign-in at an address an account here already holds.

The person is asked before anything is written. `POST /dj-rest-auth/ibercivis/`
answers 202 with an offer instead of a token, and only
`POST /dj-rest-auth/ibercivis/link/`, carrying that offer back, connects the
Ibercivis account to the existing one and signs in. The account is not re-keyed:
its devices, tracks and measurements stay where they are.

Off unless `IBERCIVIS_ACCOUNT_ONLY` is set: once an Ibercivis account is the
only way in, linking is the only way back to an account. Off, such an arrival is
refused as it always was. LOCAL-DEV.md says when it is meant to be switched on.

What the offer carries between the two requests -- which account, the claims the
service vouched for, where to sign out -- travels inside it, encrypted, rather
than being kept here: a person who walks away leaves nothing behind.
"""
import base64
import json

from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils.crypto import salted_hmac
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from users.models import IbercivisAccountLink

# dj-rest-auth's own message, so it translates the same way. Every refusal here
# answers with it: an account here holds the address, and no second one is made.
ADDRESS_IN_USE = _('User is already registered with this e-mail address.')

# How long an offer can be answered, in seconds.
OFFER_LIFETIME = 300


def linking_is_on():
    return settings.IBERCIVIS_ACCOUNT_ONLY


def account_to_link(claims):
    """The one account that may be linked at the address in `claims`, None if no
    account holds it.

    Raises the refusal when an account holds it but cannot be linked: linking is
    off, the service did not say it confirmed the address, two accounts hold it
    in any letter case, it was never confirmed on that account, or that account
    already has an Ibercivis account. Both tables are read, Django's `auth_user`
    and allauth's `account_emailaddress`, because rows made outside allauth reach
    only `auth_user.email`.
    """
    email = claims['email']
    users = list(get_user_model().objects.filter(email__iexact=email)[:2])
    addresses = EmailAddress.objects.filter(email__iexact=email)
    if not users and not addresses.exists():
        return None
    if (not linking_is_on()
            or claims.get('email_verified') is not True
            or len(users) != 1):
        raise serializers.ValidationError(ADDRESS_IN_USE)
    [user] = users
    if (not user.is_active
            or not addresses.filter(user=user, verified=True).exists()
            or addresses.exclude(user=user).exists()
            or SocialAccount.objects.filter(
                user=user, provider=settings.IBERCIVIS_ACCOUNT_PROVIDER,
            ).exists()):
        raise serializers.ValidationError(ADDRESS_IN_USE)
    return user


def _cipher():
    key = salted_hmac('users.account_link', 'offer', algorithm='sha256').digest()
    return Fernet(base64.urlsafe_b64encode(key))


class LinkOffered(Exception):
    """Raised before allauth signs anybody in or creates anything.

    `IbercivisAccountLoginView.post` answers with `offer`.
    """

    def __init__(self, user, claims, sign_out_url, client):
        super().__init__()
        pending = {'user': user.pk, 'claims': claims, 'sign_out_url': sign_out_url, 'client': client}
        self.offer = {
            'link_ticket': _cipher().encrypt(json.dumps(pending).encode()).decode(),
            'email': claims['email'],
        }


class AcceptLinkSerializer(serializers.Serializer):
    """The answer to an offer: the ticket, and the version of the wording shown."""

    link_ticket = serializers.CharField(write_only=True)
    wording = serializers.CharField(write_only=True)

    # Read by `IbercivisAccountLoginView.login`, as on a sign-in.
    sign_out_url = None
    # Read by `AcceptIbercivisAccountLinkView.sign_in_client`.
    client = None

    def validate(self, attrs):
        if not linking_is_on():
            raise serializers.ValidationError(ADDRESS_IN_USE)
        if attrs['wording'] != settings.IBERCIVIS_ACCOUNT_LINK_WORDING:
            # The client showed wording this API no longer offers.
            raise serializers.ValidationError({'wording': [_('Incorrect value')]})
        try:
            pending = json.loads(
                _cipher().decrypt(attrs['link_ticket'].encode(), ttl=OFFER_LIFETIME),
            )
        except InvalidToken as refused:
            raise serializers.ValidationError({'link_ticket': [_('Incorrect value')]}) from refused

        # Locked, then held to every condition again: the address may have
        # changed hands, or this Ibercivis account linked another account
        # through a second offer, while the step was open.
        claims = pending['claims']
        user = get_user_model().objects.select_for_update().filter(pk=pending['user']).first()
        known = SocialAccount.objects.filter(
            provider=settings.IBERCIVIS_ACCOUNT_PROVIDER, uid=claims['sub'],
        ).exists()
        if user is None or known or account_to_link(claims) != user:
            raise serializers.ValidationError(ADDRESS_IN_USE)

        account = SocialAccount.objects.create(
            user=user, provider=settings.IBERCIVIS_ACCOUNT_PROVIDER,
            uid=claims['sub'], extra_data=claims,
        )
        IbercivisAccountLink.objects.create(account=account, wording=attrs['wording'])
        self.sign_out_url = pending['sign_out_url']
        # An offer made before tokens recorded their client has none, and the
        # request's headers decide instead.
        self.client = pending.get('client')
        return {'user': user}
