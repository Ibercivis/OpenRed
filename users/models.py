from django.db import models
from rest_framework.authtoken.models import Token


class IbercivisAccountSignOut(models.Model):
    """Where the web app sends somebody to end their Ibercivis account session.

    Kept for a sign-in with an Ibercivis account, against the token that sign-in
    was answered with, and deleted with it. `users/ibercivis_account.py` says why
    it is kept.
    """
    token = models.OneToOneField(
        Token, on_delete=models.CASCADE, primary_key=True, related_name='ibercivis_sign_out',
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
