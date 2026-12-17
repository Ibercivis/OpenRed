"""The migration to a token per sign-in signs nobody out: every token issued
before it still authenticates after it, under the same key, and keeps the
Ibercivis sign-out address kept against it.
"""
from datetime import timedelta

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone

BEFORE = [('users', '0002_ibercivis_account_link')]
AFTER = [('users', '0003_sign_in_token')]


class MigratingTheTokens(TransactionTestCase):
    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def tearDown(self):
        self.migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def test_every_existing_token_moves_across_with_its_key_and_its_date(self):
        apps = self.migrate(BEFORE)
        User = apps.get_model('auth', 'User')
        Token = apps.get_model('authtoken', 'Token')
        # A historical model has no `save()` of its own, so nothing makes up a key.
        tokens = {
            Token.objects.create(key=name[0] * 40, user=User.objects.create(username=name)).key: name
            for name in ('volunteer', 'steward')
        }
        created = dict(Token.objects.values_list('key', 'created'))

        apps = self.migrate(AFTER)
        SignInToken = apps.get_model('users', 'SignInToken')

        self.assertEqual(
            {t.key: t.user.username for t in SignInToken.objects.select_related('user')}, tokens,
        )
        self.assertEqual(dict(SignInToken.objects.values_list('key', 'created')), created)
        self.assertFalse(apps.get_model('authtoken', 'Token').objects.exists())

    def test_a_kept_sign_out_address_moves_across_with_its_token(self):
        apps = self.migrate(BEFORE)
        token = apps.get_model('authtoken', 'Token').objects.create(
            key='v' * 40, user=apps.get_model('auth', 'User').objects.create(username='volunteer'),
        )
        apps.get_model('users', 'IbercivisAccountSignOut').objects.create(
            token=token, url='https://ibercivis.test/logout',
        )

        apps = self.migrate(AFTER)

        self.assertEqual(
            list(apps.get_model('users', 'IbercivisAccountSignOut').objects.values_list('token', 'url')),
            [('v' * 40, 'https://ibercivis.test/logout')],
        )

    def test_going_back_keeps_the_newest_token_of_each_user_and_its_sign_out_address(self):
        apps = self.migrate(AFTER)
        user = apps.get_model('auth', 'User').objects.create(username='volunteer')
        SignInToken = apps.get_model('users', 'SignInToken')
        SignOut = apps.get_model('users', 'IbercivisAccountSignOut')
        now = timezone.now()
        newest = SignInToken.objects.create(key='a' * 40, user=user, created=now)
        older = SignInToken.objects.create(key='b' * 40, user=user, created=now - timedelta(days=1))
        SignOut.objects.create(token=newest, url='https://ibercivis.test/newest')
        SignOut.objects.create(token=older, url='https://ibercivis.test/older')

        apps = self.migrate(BEFORE)

        self.assertEqual(
            list(apps.get_model('authtoken', 'Token').objects.values_list('key', flat=True)),
            [newest.key],
        )
        self.assertEqual(
            list(apps.get_model('users', 'IbercivisAccountSignOut').objects.values_list('token', 'url')),
            [(newest.key, 'https://ibercivis.test/newest')],
        )
