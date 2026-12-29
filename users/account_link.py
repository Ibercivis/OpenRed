"""A first Ibercivis account sign-in: the person is asked before anything is written.

`POST /dj-rest-auth/ibercivis/` answers 202 with an offer instead of a token.
Which offer depends on whether an account here holds the address:

- One does: `link_ticket`. Only `POST /dj-rest-auth/ibercivis/link/`, carrying
  that ticket back, connects the Ibercivis account to the existing one and signs
  in. The account is not re-keyed: its devices, tracks and measurements stay
  where they are.
- None does: `new_account_ticket`. Only
  `POST /dj-rest-auth/ibercivis/new-account/`, carrying that ticket back, makes
  the account and signs in.

Off unless `IBERCIVIS_ACCOUNT_ONLY` is set: once an Ibercivis account is the
only way in, linking is the only way back to an account. Off, an arrival at an
address an account holds is refused as it always was, and any other gets its
account without being asked. LOCAL-DEV.md says when it is meant to be switched on.

What the offer carries between the two requests -- the claims the service
vouched for, where to sign out, which account to link -- travels inside it,
encrypted, rather than being kept here: a person who walks away leaves nothing
behind.
"""
import base64
import json

from allauth.account.models import EmailAddress
from allauth.socialaccount.adapter import get_adapter
from allauth.socialaccount.helpers import complete_social_login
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


def asking_is_on():
    return settings.IBERCIVIS_ACCOUNT_ONLY


def is_known(uid):
    """Whether this Ibercivis account already signs in to an account here."""
    return SocialAccount.objects.filter(provider=settings.IBERCIVIS_ACCOUNT_PROVIDER, uid=uid).exists()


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
    if (not asking_is_on()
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


def _cipher(purpose):
    # One key per question, so the answer to one is refused at the other.
    key = salted_hmac('users.account_link', purpose, algorithm='sha256').digest()
    return Fernet(base64.urlsafe_b64encode(key))


class Offered(Exception):
    """Raised before allauth signs anybody in or creates anything.

    `IbercivisAccountLoginView.post` answers with `offer`. The name of its
    ticket tells the client which question to show.
    """
    ticket_name = None
    purpose = None

    def __init__(self, claims, sign_out_url, client, **more):
        super().__init__()
        pending = {'claims': claims, 'sign_out_url': sign_out_url, 'client': client, **more}
        self.offer = {
            self.ticket_name: _cipher(self.purpose).encrypt(json.dumps(pending).encode()).decode(),
            'email': claims['email'],
        }


class LinkOffered(Offered):
    """An account here holds the address, and can be linked."""
    ticket_name = 'link_ticket'
    purpose = 'offer'


class NewAccountOffered(Offered):
    """No account here holds the address, so signing in would make one."""
    ticket_name = 'new_account_ticket'
    purpose = 'new account'


class AnswerSerializer(serializers.Serializer):
    """The answer to an offer: its ticket, and the version of the wording shown."""

    wording = serializers.CharField(write_only=True)

    #: The kind of offer this answers.
    offered = None

    # Read by `IbercivisAccountLoginView.login`, as on a sign-in.
    sign_out_url = None
    # Read by `AcceptIbercivisAccountLinkView.sign_in_client`.
    client = None

    def current_wording(self):
        raise NotImplementedError

    def open_ticket(self, attrs):
        """What the ticket kept, or the refusal."""
        if not asking_is_on():
            raise serializers.ValidationError(ADDRESS_IN_USE)
        if attrs['wording'] != self.current_wording():
            # The client showed wording this API no longer offers.
            raise serializers.ValidationError({'wording': [_('Incorrect value')]})
        ticket_name = self.offered.ticket_name
        try:
            pending = json.loads(
                _cipher(self.offered.purpose).decrypt(attrs[ticket_name].encode(), ttl=OFFER_LIFETIME),
            )
        except InvalidToken as refused:
            raise serializers.ValidationError({ticket_name: [_('Incorrect value')]}) from refused
        self.sign_out_url = pending['sign_out_url']
        # An offer made before tokens recorded their client has none, and the
        # request's headers decide instead.
        self.client = pending.get('client')
        return pending


class AcceptLinkSerializer(AnswerSerializer):
    link_ticket = serializers.CharField(write_only=True)
    offered = LinkOffered

    def current_wording(self):
        return settings.IBERCIVIS_ACCOUNT_LINK_WORDING

    def validate(self, attrs):
        pending = self.open_ticket(attrs)
        # Locked, then held to every condition again: the address may have
        # changed hands, or this Ibercivis account linked another account
        # through a second offer, while the step was open.
        claims = pending['claims']
        user = get_user_model().objects.select_for_update().filter(pk=pending['user']).first()
        if user is None or is_known(claims['sub']) or account_to_link(claims) != user:
            raise serializers.ValidationError(ADDRESS_IN_USE)

        account = SocialAccount.objects.create(
            user=user, provider=settings.IBERCIVIS_ACCOUNT_PROVIDER,
            uid=claims['sub'], extra_data=claims,
        )
        IbercivisAccountLink.objects.create(account=account, wording=attrs['wording'])
        return {'user': user}


class AcceptNewAccountSerializer(AnswerSerializer):
    new_account_ticket = serializers.CharField(write_only=True)
    offered = NewAccountOffered

    def current_wording(self):
        return settings.IBERCIVIS_NEW_ACCOUNT_WORDING

    def validate(self, attrs):
        claims = self.open_ticket(attrs)['claims']
        # Another account may have taken the address while the step was open.
        if is_known(claims['sub']) or account_to_link(claims) is not None:
            raise serializers.ValidationError(ADDRESS_IN_USE)

        # allauth makes the account, as on a sign-in that asks nothing.
        request = self.context['request']._request
        provider = get_adapter().get_provider(request, settings.IBERCIVIS_ACCOUNT_PROVIDER)
        login = provider.sociallogin_from_response(request, claims)
        complete_social_login(request, login)
        if not login.is_existing:
            raise serializers.ValidationError(_('Incorrect value'))
        IbercivisAccountLink.objects.create(
            account=login.account, wording=attrs['wording'], made_the_account=True,
        )
        return {'user': login.user}
