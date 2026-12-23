"""Staff sign a person out of one client, such as a lost phone, from that
person's page in the admin. No page puts a token's key in a URL, where a log
or a browser history would keep it.
"""
import re
from datetime import timedelta

from django.conf import settings
from django.contrib.admin.models import LogEntry
from django.contrib.admin.utils import display_for_value
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from users.models import SignInToken


class SignInTokensInTheAdmin(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser('staff', 'staff@openred.invalid', 'pass'))
        self.person = User.objects.create_user('ada', 'ada@openred.invalid', 'pass')
        self.phone = SignInToken.objects.create(user=self.person, client=SignInToken.Client.PHONE)
        self.browser = SignInToken.objects.create(user=self.person, client=SignInToken.Client.BROWSER)
        self.page = reverse('admin:auth_user_change', args=[self.person.pk])

    def save_page_deleting(self, page, token):
        """Posts the person's page back as a browser would, with `token`'s row ticked."""
        form = page.context['adminform'].form
        data = {name: value for name, value in form.initial.items() if value is not None}
        for name in ('last_login', 'groups', 'user_permissions'):
            data.pop(name, None)
        data.update(
            date_joined_0=self.person.date_joined.strftime('%Y-%m-%d'),
            date_joined_1=self.person.date_joined.strftime('%H:%M:%S'),
        )
        html = page.content.decode()
        for name, value in re.findall(r'<input type="hidden" name="(sign_in_tokens-[^"]+)" value="([^"]*)"', html):
            data[name] = value
        row = re.search(rf'name="sign_in_tokens-(\d+)-key" value="{token.key}"', html).group(1)
        data[f'sign_in_tokens-{row}-DELETE'] = 'on'
        response = self.client.post(self.page, data)
        self.assertEqual(response.status_code, 302, response.context and response.context['errors'])

    def test_the_person_s_page_lists_their_sign_ins_and_links_no_key(self):
        response = self.client.get(self.page)

        self.assertContains(response, 'Phone')
        self.assertContains(response, 'Browser')
        for token in (self.phone, self.browser):
            # Only in the row's hidden field, so that a delete names its token.
            self.assertContains(response, token.key, count=1)
            self.assertNotContains(response, f'/{token.key}')

    def test_only_a_phone_s_sign_in_shows_when_it_was_last_used(self):
        response = self.client.get(self.page)

        # Only a phone's use is recorded.
        last_uses = re.findall(r'<td class="field-last_use">\s*<p>(.*?)</p>', response.content.decode())
        self.assertCountEqual(last_uses, [display_for_value(self.phone.last_used, '-'), '-'])

    def test_an_expired_sign_in_is_not_listed(self):
        now = timezone.now()
        old_browser = SignInToken.objects.create(
            user=self.person, client=SignInToken.Client.BROWSER,
            created=now - settings.SIGN_IN_TOKEN_BROWSER_LIFETIME - timedelta(seconds=1),
        )
        idle_phone = SignInToken.objects.create(
            user=self.person, client=SignInToken.Client.PHONE,
            last_used=now - settings.SIGN_IN_TOKEN_PHONE_IDLE_LIFETIME - timedelta(seconds=1),
        )

        response = self.client.get(self.page)

        for token in (old_browser, idle_phone):
            self.assertNotContains(response, token.key)
        for token in (self.phone, self.browser):
            self.assertContains(response, token.key)

    def test_deleting_a_sign_in_there_signs_out_that_client_only(self):
        self.save_page_deleting(self.client.get(self.page), self.phone)

        self.assertEqual(list(SignInToken.objects.values_list('key', flat=True)), [self.browser.key])

    def test_a_sign_in_while_the_page_is_open_does_not_change_which_token_is_deleted(self):
        page = self.client.get(self.page)
        # Sorted first, it would take the phone's row if rows were matched by position.
        newer = SignInToken.objects.create(key='0' * 40, user=self.person, client=SignInToken.Client.BROWSER)

        self.save_page_deleting(page, self.phone)

        self.assertEqual(
            sorted(SignInToken.objects.values_list('key', flat=True)), sorted([self.browser.key, newer.key]),
        )

    def test_the_admin_log_does_not_keep_the_key(self):
        self.save_page_deleting(self.client.get(self.page), self.phone)

        entry = LogEntry.objects.get()
        self.assertNotIn(self.phone.key, entry.change_message)
        self.assertIn('Phone sign-in of ada', entry.get_change_message())

    def test_drf_s_empty_tokens_page_is_gone(self):
        response = self.client.get('/admin/authtoken/tokenproxy/')

        self.assertEqual(response.status_code, 404)
