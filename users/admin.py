from allauth.account.admin import EmailAddressAdmin
from allauth.account.models import EmailAddress
from django.conf import settings
from django.contrib import admin
from django.contrib.admin.utils import display_for_value
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from rest_framework.authtoken.admin import TokenProxy

from users.authentication import expired
from users.models import SignInToken

# DRF's tokens no longer sign anybody in, so its page would only ever be empty.
admin.site.unregister(TokenProxy)


class SignInTokenInline(admin.TabularInline):
    """A person's sign-ins, one per client, on that person's page.

    Deleting one ends the API token of that client, such as a lost phone. It does
    not end the Django session that a browser can also have. With that session,
    staff can still use this admin and, with `ENABLE_SESSION_AUTH` on, any person
    can still use the API as themselves: users/session_lifetime.py.

    A token's key is its primary key, so a page of its own would put the key in
    its URL, where the server's log and the browser's history keep it. Here the
    key is only in each row's hidden field, so that a delete names its token,
    not its row.
    """

    model = SignInToken
    fields = ('client', 'created', 'last_use')
    readonly_fields = fields
    extra = 0
    verbose_name = 'sign-in'
    verbose_name_plural = 'sign-ins'

    def get_queryset(self, request):
        return super().get_queryset(request).exclude(expired(timezone.now()))

    @admin.display(description='last used')
    def last_use(self, token):
        # A browser's use is not recorded: users/authentication.py.
        return display_for_value(token.last_used if token.client == SignInToken.Client.PHONE else None, '-')

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class UserAdminWithIbercivisAccountOnly(UserAdmin):
    """Django's own user admin, with each person's sign-ins. While
    IBERCIVIS_ACCOUNT_ONLY is on, the address is read-only:
    users/ibercivis_account_email.py says why. The two forms that set a password
    are closed: neither asks for an old one, so the password would sign in as
    soon as the setting is off."""

    inlines = [*UserAdmin.inlines, SignInTokenInline]

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        if settings.IBERCIVIS_ACCOUNT_ONLY:
            return (*fields, 'email')
        return fields

    def has_add_permission(self, request):
        return not settings.IBERCIVIS_ACCOUNT_ONLY and super().has_add_permission(request)

    def user_change_password(self, request, id, form_url=''):
        if settings.IBERCIVIS_ACCOUNT_ONLY:
            raise PermissionDenied
        return super().user_change_password(request, id, form_url)


class EmailAddressAdminWithIbercivisAccountOnly(EmailAddressAdmin):
    """allauth's admin for address rows, which staff can only read while
    IBERCIVIS_ACCOUNT_ONLY is on.

    Deleting stays open, because deleting an account deletes its rows. The
    action that marks an address confirmed is gone: whether an address is
    confirmed decides whether an account can be linked
    (users/account_link.py), so it stays as it is while the setting is on.
    """

    def has_add_permission(self, request):
        return not settings.IBERCIVIS_ACCOUNT_ONLY and super().has_add_permission(request)

    def has_change_permission(self, request, obj=None):
        return not settings.IBERCIVIS_ACCOUNT_ONLY and super().has_change_permission(request, obj)

    def get_actions(self, request):
        actions = super().get_actions(request)
        if settings.IBERCIVIS_ACCOUNT_ONLY:
            actions.pop('make_verified', None)
        return actions


admin.site.unregister(User)
admin.site.register(User, UserAdminWithIbercivisAccountOnly)
admin.site.unregister(EmailAddress)
admin.site.register(EmailAddress, EmailAddressAdminWithIbercivisAccountOnly)
