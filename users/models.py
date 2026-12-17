import secrets

from django.conf import settings
from django.db import models
from django.utils import timezone


class SignInToken(models.Model):
    """The API token a sign-in answers with, one per sign-in.

    DRF's own `Token` allows one per user, so the web app and the Flutter app
    shared it, and signing out of one signed out the other.
    """

    key = models.CharField(max_length=40, primary_key=True, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='sign_in_tokens',
    )
    created = models.DateTimeField(default=timezone.now, editable=False)

    def save(self, *args, **kwargs):
        if not self.key:
            self.key = secrets.token_hex(20)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.key


class IbercivisAccountSignOut(models.Model):
    """Where the web app sends somebody to end their Ibercivis account session.

    Kept for a sign-in with an Ibercivis account, against the token that sign-in
    was answered with, and deleted with it. `users/ibercivis_account.py` says why
    it is kept.
    """
    token = models.OneToOneField(
        SignInToken, on_delete=models.CASCADE, primary_key=True, related_name='ibercivis_sign_out',
    )
    url = models.TextField()


class IbercivisAccountLink(models.Model):
    """The acceptance that connected an Ibercivis account to an account that already existed.

    One row per account linked that way, never for an account the Ibercivis
    sign-in created. `wording` is the version of the text the person was shown,
    so what they agreed to can be read back after the text changes.
    `users/account_link.py` writes it.
    """
    account = models.OneToOneField(
        'socialaccount.SocialAccount', on_delete=models.CASCADE,
        primary_key=True, related_name='link_acceptance',
    )
    accepted_at = models.DateTimeField(auto_now_add=True)
    wording = models.CharField(max_length=64)
