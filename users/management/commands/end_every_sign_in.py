"""Ends every sign-in OpenRed issued itself, once IBERCIVIS_ACCOUNT_ONLY is on.

Deletes, in one transaction:

- every API token, which signs out every web and Flutter client. Signing in again
  takes an Ibercivis account.
- every session, which signs staff out of the admin.
- every stored address confirmation link. Confirming an address decides whether an
  account can be linked, so a link mailed before must not be confirmed after.
- every device's ingest token. The device stops uploading until its owner signs in
  with an Ibercivis account, generates a new token and puts it on the device. Run
  this while nobody can edit a device: a save in progress can restore the old token.

Password reset links are not stored, so there is nothing to delete; while the
setting is on, no route accepts one. Passwords, accounts and their Google
connections are left as they are.

Refused while the setting is off: everyone signed out would sign straight back in
with a password.
"""
from allauth.account.models import EmailConfirmation
from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from devices.models import Device
from users.models import SignInToken


class Command(BaseCommand):
    help = 'Delete every API token, session, address confirmation link and device ingest token.'

    def handle(self, *args, **options):
        if not settings.IBERCIVIS_ACCOUNT_ONLY:
            raise CommandError(
                'IBERCIVIS_ACCOUNT_ONLY is off: everyone signed out could sign back in with a password.'
            )
        with transaction.atomic():
            # delete() counts what went with each row too, such as a token's
            # sign-out address, so each count is read for its own model.
            tokens = SignInToken.objects.all().delete()[1].get(SignInToken._meta.label, 0)
            sessions = Session.objects.all().delete()[1].get(Session._meta.label, 0)
            confirmations = EmailConfirmation.objects.all().delete()[1].get(
                EmailConfirmation._meta.label, 0,
            )
            device_tokens = Device.objects.filter(ingest_token_hash__isnull=False).update(
                ingest_token_hash=None, ingest_token_created_at=None,
            )
        self.stdout.write(
            f'Deleted {tokens} API tokens, {sessions} sessions, {confirmations} confirmation links '
            f'and {device_tokens} device ingest tokens.'
        )
