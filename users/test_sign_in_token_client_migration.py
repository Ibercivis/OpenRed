"""The migration that records which client a token went to signs no phone out:
every existing token becomes a phone's, last used when the migration ran. The
migration says why. When the migration is reversed, it deletes the expired
tokens. The code before this migration checks no lifetime, so an expired token
would work again, for ever.
"""
from datetime import timedelta

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone

BEFORE = [('users', '0003_sign_in_token')]
AFTER = [('users', '0004_sign_in_token_client')]


class MigratingTheTokens(TransactionTestCase):
    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def tearDown(self):
        self.migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def test_every_existing_token_becomes_a_phone_s_last_used_at_the_migration(self):
        apps = self.migrate(BEFORE)
        User = apps.get_model('auth', 'User')
        SignInToken = apps.get_model('users', 'SignInToken')
        long_ago = timezone.now() - timedelta(days=90)
        for name in ('volunteer', 'steward'):
            SignInToken.objects.create(
                key=name[0] * 40, user=User.objects.create(username=name), created=long_ago,
            )

        before = timezone.now()
        apps = self.migrate(AFTER)
        SignInToken = apps.get_model('users', 'SignInToken')

        self.assertEqual(
            sorted(SignInToken.objects.values_list('key', 'client')),
            [('s' * 40, 'phone'), ('v' * 40, 'phone')],
        )
        for token in SignInToken.objects.all():
            self.assertEqual(token.created, long_ago)
            self.assertGreaterEqual(token.last_used, before)

    def test_going_back_deletes_the_expired_tokens_and_keeps_the_live_ones(self):
        apps = self.migrate(AFTER)
        User = apps.get_model('auth', 'User')
        SignInToken = apps.get_model('users', 'SignInToken')
        IbercivisAccountSignOut = apps.get_model('users', 'IbercivisAccountSignOut')
        now = timezone.now()
        tokens = {
            'b': ('browser', now - timedelta(hours=10, seconds=1), now),
            'c': ('browser', now - timedelta(hours=9), now),
            'p': ('phone', now - timedelta(days=90), now - timedelta(days=30, seconds=1)),
            'q': ('phone', now - timedelta(days=90), now - timedelta(days=29)),
        }
        for key, (client, created, last_used) in tokens.items():
            token = SignInToken.objects.create(
                key=key * 40, user=User.objects.create(username=key), client=client,
                created=created, last_used=last_used,
            )
            IbercivisAccountSignOut.objects.create(token=token, url=f'https://sign-out.invalid/{key}')

        apps = self.migrate(BEFORE)
        SignInToken = apps.get_model('users', 'SignInToken')
        IbercivisAccountSignOut = apps.get_model('users', 'IbercivisAccountSignOut')

        self.assertEqual(sorted(SignInToken.objects.values_list('key', flat=True)), ['c' * 40, 'q' * 40])
        self.assertEqual(
            sorted(IbercivisAccountSignOut.objects.values_list('token_id', flat=True)), ['c' * 40, 'q' * 40],
        )
