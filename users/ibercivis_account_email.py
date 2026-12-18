"""The email address of an account while `IBERCIVIS_ACCOUNT_ONLY` is on.

With the setting on, a person changes their address only in their Ibercivis
account, where the Ibercivis service confirms the new address by mail before it
changes anything. OpenRed then copies the address at that person's next
Ibercivis sign-in. So one place confirms the address, and every mail goes to
the same address. If OpenRed also changed it, OpenRed would mail one address
while the Ibercivis account kept another, and nobody would have confirmed the
new one.

What that closes, with the setting on:

- the API's user routes, `/dj-rest-auth/user/` and `/api/users/<id>/`, which
  write `email` through `UserSerializer`: `refuse_a_change` below.
- allauth's page for addresses, `/accounts/email/`: the switch closes every page
  under `accounts/` (`users/ibercivis_account_only.py`).
- the Django admin: the address on the user form, and allauth's address rows
  (`users/admin.py`).

What it adds: `copy_the_address`, at each Ibercivis sign-in.

With the setting off, each of them works as it did.
"""
import logging

from allauth.account.models import EmailAddress
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from rest_framework.exceptions import PermissionDenied

from users.ibercivis_account_only import CODE

logger = logging.getLogger(__name__)

MESSAGE = (
    'El correo electrónico de tu cuenta de OpenRed se cambia en tu cuenta Ibercivis. '
    'OpenRed lo copia la próxima vez que inicies sesión.'
)


def refuse_a_change(user, email):
    """Refuses `email` for `user` while the setting is on, unless it is the present address.

    A client that sends the whole account back, address unchanged, is not
    refused. A change of letter case is a change.
    """
    if settings.IBERCIVIS_ACCOUNT_ONLY and user is not None and email != user.email:
        raise PermissionDenied({'detail': MESSAGE, 'code': CODE})
    return email


def copy_the_address(sender, request, sociallogin, **kwargs):
    """Gives an account the address of its Ibercivis account, at each sign-in.

    allauth sends `social_account_updated` when a sign-in finds an Ibercivis
    account it already knows, after it has stored the claims of the new ID
    token. The sign-in that creates the account sets the address itself.

    Addresses are compared without regard to letter case, as everywhere in
    OpenRed. The same address in other letter case changes nothing, while its
    confirmed row is there. If staff deleted that row in the admin, the sign-in
    writes it again. If another account here holds the address, in `auth_user`
    or in allauth's `account_emailaddress`, nothing changes either. The log says which account
    kept its address, so somebody can decide which account the address belongs
    to. It names no address.

    An address that the ID token does not say is confirmed changes nothing, and
    the log says so. Otherwise a confirmed address would give way to one that
    nobody confirmed, and the link check reads that confirmation.

    If another account takes the address during the sign-in, the database
    refuses the write, nothing changes, and the log says so.

    The address row is replaced, so the old address is free for somebody else.
    """
    account = sociallogin.account
    if not settings.IBERCIVIS_ACCOUNT_ONLY or account.provider != settings.IBERCIVIS_ACCOUNT_PROVIDER:
        return
    user = account.user
    email = account.extra_data['email']
    if (email.lower() == user.email.lower()
            and EmailAddress.objects.filter(user=user, email__iexact=email, verified=True).exists()):
        return
    if account.extra_data.get('email_verified') is not True:
        logger.warning(
            'Ibercivis sign-in: the Ibercivis account does not say its address is confirmed, '
            'so account %s keeps its own address', user.pk,
        )
        return
    holder = (
        get_user_model().objects.filter(email__iexact=email).exclude(pk=user.pk)
        .values_list('pk', flat=True).first()
        or EmailAddress.objects.filter(email__iexact=email).exclude(user=user)
        .values_list('user_id', flat=True).first()
    )
    if holder:
        logger.warning(
            'Ibercivis sign-in: account %s already has the address of this Ibercivis account, '
            'so account %s keeps its own address', holder, user.pk,
        )
        return
    try:
        with transaction.atomic():
            user.email = email
            user.save(update_fields=['email'])
            EmailAddress.objects.filter(user=user).delete()
            EmailAddress.objects.create(user=user, email=email.lower(), primary=True, verified=True)
    except IntegrityError:
        # Another account took the address after the check above.
        user.refresh_from_db(fields=['email'])
        logger.warning(
            'Ibercivis sign-in: another account took the address of this Ibercivis account '
            'during the sign-in, so account %s keeps its own address', user.pk,
        )
