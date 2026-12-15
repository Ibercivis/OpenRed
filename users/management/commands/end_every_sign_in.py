"""Ends every sign-in OpenRed issued itself, once IBERCIVIS_ACCOUNT_ONLY is on.

Deletes, in one transaction:

- every API token, which signs out every web and Flutter client. Signing in again
  takes an Ibercivis account.
- every session, which signs staff out of the admin.
- every stored address confirmation link. Confirming an address decides whether an
  account can be linked, so a link mailed before must not be confirmed after.

Password reset links are not stored, so there is nothing to delete; the setting
refuses every route that takes one. Passwords, accounts and their Google
connections are left as they are. So are devices' ingest tokens, which belong to
a machine and not a person.

Refused while the setting is off: everyone signed out would sign straight back in
with a password.
"""
from allauth.account.models import EmailConfirmation
from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from rest_framework.authtoken.models import Token


class Command(BaseCommand):
    help = 'Delete every API token, session and address confirmation link.'

    def handle(self, *args, **options):
        if not settings.IBERCIVIS_ACCOUNT_ONLY:
            raise CommandError(
                'IBERCIVIS_ACCOUNT_ONLY is off: everyone signed out could sign back in with a password.'
            )
        with transaction.atomic():
            # delete() counts what went with each row too, such as a token's
            # sign-out address, so each count is read for its own model.
            tokens = Token.objects.all().delete()[1].get(Token._meta.label, 0)
            sessions = Session.objects.all().delete()[1].get(Session._meta.label, 0)
            confirmations = EmailConfirmation.objects.all().delete()[1].get(
                EmailConfirmation._meta.label, 0,
            )
        self.stdout.write(
            f'Deleted {tokens} API tokens, {sessions} sessions and {confirmations} confirmation links.'
        )
