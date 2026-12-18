from datetime import timedelta

import django.utils.timezone
from django.db import migrations, models
from django.db.models import Q
from django.utils import timezone


def existing_tokens_are_phones(apps, schema_editor):
    """Nothing says which client holds a token issued before this migration.

    Taking them for a browser's would sign every phone out at the deploy. Taken
    for a phone's, a browser's lasts until 30 days without use, once.
    """
    apps.get_model('users', 'SignInToken').objects.update(client='phone')


def delete_expired_tokens(apps, schema_editor):
    """Delete the expired tokens when this migration is reversed.

    The code before this migration checks no lifetime. If the reversal stops at
    0003, that code accepts every `SignInToken`. If it also reverses 0003, that
    migration turns the newest token of each user into a DRF `Token`, and a DRF
    `Token` never expires. A token deleted here cannot work again.

    The two lifetimes are SIGN_IN_TOKEN_BROWSER_LIFETIME and
    SIGN_IN_TOKEN_PHONE_IDLE_LIFETIME on the date this migration was written.
    """
    now = timezone.now()
    apps.get_model('users', 'SignInToken').objects.filter(
        Q(client='phone', last_used__lte=now - timedelta(days=30))
        | Q(client='browser', created__lte=now - timedelta(hours=10))
    ).delete()
    # The deletes leave deferred foreign key checks pending, and PostgreSQL
    # refuses to remove the columns below until they have run.
    schema_editor.execute('SET CONSTRAINTS ALL IMMEDIATE')


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0003_sign_in_token'),
    ]

    operations = [
        migrations.AddField(
            model_name='signintoken',
            name='client',
            field=models.CharField(
                choices=[('browser', 'Browser'), ('phone', 'Phone')], default='browser',
                editable=False, max_length=7,
            ),
        ),
        # Every existing token gets the moment this runs.
        migrations.AddField(
            model_name='signintoken',
            name='last_used',
            field=models.DateTimeField(default=django.utils.timezone.now),
        ),
        migrations.RunPython(existing_tokens_are_phones, delete_expired_tokens),
    ]
