"""Single-use links into the admin, made on the server, for staff.

With `IBERCIVIS_ACCOUNT_ONLY` on, the admin's password form is closed, and an
Ibercivis account cannot take its place: the admin asks for a username, and the
service sends none. Signing in on the web app opens no admin session either,
since it runs on another address and sends this API no cookie.

So a member of staff asks whoever runs the server:

    python manage.py admin_sign_in_link <their address or username>

and gets a link that opens the admin once, within `LIFETIME` seconds. Opening it
only shows a button; pressing the button signs in. Whatever fetches a link to
preview it -- a mail client, a chat -- uses nothing up.

The token is Django's password reset token under another salt, so neither can be
used as the other. It carries the time the account last signed in, which signing
in changes: that is what makes it single use. It carries `is_staff` too, so a
link stops working when its holder stops being staff.

While the setting is off, the admin takes a password, and every link answers 404.
"""
from django.conf import settings
from django.contrib import admin
from django.contrib.auth import get_user_model, login
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.db.models import Q
from django.http import Http404, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.encoding import force_bytes, force_str
from django.utils.http import base36_to_int, urlsafe_base64_decode, urlsafe_base64_encode
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

#: How long a link opens the admin for, in seconds.
LIFETIME = 600


class AdminSignInLinkGenerator(PasswordResetTokenGenerator):
    key_salt = 'users.admin_sign_in_link.AdminSignInLinkGenerator'

    def _make_hash_value(self, user, timestamp):
        return f'{super()._make_hash_value(user, timestamp)}{user.is_staff}{user.is_active}'

    def check_token(self, user, token):
        if not super().check_token(user, token):
            return False
        # The parent allows PASSWORD_RESET_TIMEOUT, which is longer.
        made = base36_to_int(token.split('-')[0])
        return self._num_seconds(self._now()) - made <= LIFETIME


links = AdminSignInLinkGenerator()


def staff_account(who):
    """The active staff account with `who` as its address or its username, None
    if there is not exactly one."""
    accounts = list(get_user_model().objects.filter(
        Q(email__iexact=who) | Q(username=who), is_staff=True, is_active=True,
    )[:2])
    return accounts[0] if len(accounts) == 1 else None


def link_path(user):
    uidb64 = urlsafe_base64_encode(force_bytes(user.pk))
    return reverse('admin-sign-in-link', args=[uidb64, links.make_token(user)])


def _holder(uidb64, token):
    try:
        pk = force_str(urlsafe_base64_decode(uidb64))
        user = get_user_model().objects.get(pk=pk)
    except (ValueError, OverflowError, get_user_model().DoesNotExist):
        return None
    if not (user.is_active and user.is_staff and links.check_token(user, token)):
        return None
    return user


# CSRF is the token in the address: nobody holds it but the staff member it was
# made for, and it signs in as them alone.
@csrf_exempt
@never_cache
@require_http_methods(['GET', 'POST'])
def admin_sign_in(request, uidb64, token):
    if not settings.IBERCIVIS_ACCOUNT_ONLY:
        raise Http404
    user = _holder(uidb64, token)
    if user is None:
        return HttpResponseForbidden(
            'Este enlace ya no abre la administración: se usó, caducó o no es válido. '
            'Pide otro a quien administra el servidor.',
            content_type='text/plain; charset=utf-8',
        )
    if request.method == 'GET':
        return render(request, 'admin/admin_sign_in_link.html', {
            **admin.site.each_context(request),
            'title': 'Entrar en la administración',
            'staff_member': user,
        })
    login(request, user, backend='django.contrib.auth.backends.ModelBackend')
    return redirect('admin:index')
