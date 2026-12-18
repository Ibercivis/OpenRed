from django.apps import AppConfig


class UsersConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'users'

    def ready(self):
        from allauth.socialaccount.signals import social_account_updated

        from users.ibercivis_account_email import copy_the_address

        social_account_updated.connect(copy_the_address)
