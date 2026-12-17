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

With the setting off, each of them works as it did.
"""
from django.conf import settings
from rest_framework.exceptions import PermissionDenied

from users.ibercivis_account_only import CODE

MESSAGE = (
    'El correo electrónico de tu cuenta de OpenRed se cambia en tu cuenta Ibercivis. '
    'OpenRed lo copia la próxima vez que inicias sesión.'
)


def refuse_a_change(user, email):
    """Refuses `email` for `user` while the setting is on, unless it is the present address.

    A client that sends the whole account back, address unchanged, is not
    refused. A change of letter case is a change.
    """
    if settings.IBERCIVIS_ACCOUNT_ONLY and user is not None and email != user.email:
        raise PermissionDenied({'detail': MESSAGE, 'code': CODE})
    return email
