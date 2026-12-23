"""Prints a single-use link into the admin for one member of staff.

users/admin_sign_in_link.py says why staff need one while IBERCIVIS_ACCOUNT_ONLY is on.
"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from users.admin_sign_in_link import LIFETIME, link_path, staff_account


class Command(BaseCommand):
    help = 'Print a link that opens the admin once, for one active member of staff.'

    def add_arguments(self, parser):
        parser.add_argument('who', help="the staff member's email address or username")

    def handle(self, *args, who, **options):
        if not settings.IBERCIVIS_ACCOUNT_ONLY:
            raise CommandError(
                'IBERCIVIS_ACCOUNT_ONLY is off, so the admin takes a password and a link would not open it.'
            )
        user = staff_account(who)
        if user is None:
            raise CommandError(f'No single active staff account has {who!r} as its address or username.')
        self.stdout.write(
            f'{settings.API_PUBLIC_URL}{link_path(user)}\n'
            f'It opens the admin once, as {user.get_username()}, for {LIFETIME // 60} minutes.'
        )
