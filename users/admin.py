from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import User
from rest_framework.authtoken.admin import TokenProxy

from users.models import SignInToken

# DRF's tokens no longer sign anybody in, so its page would only ever be empty.
admin.site.unregister(TokenProxy)


class SignInTokenInline(admin.TabularInline):
    """A person's sign-ins, one per client, on that person's page.

    Deleting one signs that client out, such as a lost phone. A token's key is
    its primary key, so a page of its own would put the key in its URL, where
    the server's log and the browser's history keep it. Here the key is only in
    each row's hidden field, so that a delete names its token, not its row.
    """

    model = SignInToken
    fields = ('client', 'created', 'last_used')
    readonly_fields = fields
    extra = 0
    verbose_name = 'sign-in'
    verbose_name_plural = 'sign-ins'

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


admin.site.unregister(User)


@admin.register(User)
class UserWithSignInsAdmin(UserAdmin):
    inlines = [*UserAdmin.inlines, SignInTokenInline]
