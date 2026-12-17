import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


def copy_tokens_across(apps, schema_editor):
    """Every token already issued keeps working, under its key and its date."""
    Token = apps.get_model('authtoken', 'Token')
    SignInToken = apps.get_model('users', 'SignInToken')
    SignInToken.objects.bulk_create(
        (SignInToken(key=token.key, user_id=token.user_id, created=token.created)
         for token in Token.objects.iterator()),
        batch_size=1000,
    )


def delete_old_tokens(apps, schema_editor):
    apps.get_model('authtoken', 'Token').objects.all().delete()


def move_tokens_back(apps, schema_editor):
    """DRF's `Token` holds one per user: the newest is kept, and the user's other
    devices are signed out. A sign-out address kept against another token goes
    with it, since there is no token left for it to point at.

    Each kept token gets the moment this runs as its `created`: DRF's `Token`
    sets it with `auto_now_add`, whatever is passed, and reads nothing from it.
    """
    Token = apps.get_model('authtoken', 'Token')
    SignInToken = apps.get_model('users', 'SignInToken')
    newest = {}
    for token in SignInToken.objects.order_by('created').iterator():
        newest[token.user_id] = token
    Token.objects.bulk_create(
        (Token(key=token.key, user_id=token.user_id) for token in newest.values()),
        batch_size=1000,
    )
    apps.get_model('users', 'IbercivisAccountSignOut').objects.exclude(
        token__in=[token.key for token in newest.values()],
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0002_ibercivis_account_link'),
        ('authtoken', '0004_alter_tokenproxy_options'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    # In this order: the old tokens are deleted only once the sign-out addresses
    # kept against them point at the copies, or the addresses would go with them.
    operations = [
        migrations.CreateModel(
            name='SignInToken',
            fields=[
                ('key', models.CharField(editable=False, max_length=40, primary_key=True, serialize=False)),
                ('created', models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='sign_in_tokens', to=settings.AUTH_USER_MODEL)),
            ],
        ),
        # Going back, `move_tokens_back` has already put the tokens back, and the table is dropped.
        migrations.RunPython(copy_tokens_across, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='ibercivisaccountsignout',
            name='token',
            field=models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, primary_key=True, related_name='ibercivis_sign_out', serialize=False, to='users.signintoken'),
        ),
        migrations.RunPython(delete_old_tokens, move_tokens_back),
    ]
