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
