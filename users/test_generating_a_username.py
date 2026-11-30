"""The username an account gets when the provider sends no name.

allauth hands `EmailUsernameAdapter.generate_unique_username` five candidates --
first name, last name, address, username, and 'user' last of all -- and it read
only the first. So every account from a provider that sends no given name was
named 'user', and the next one 'user_1'. The Ibercivis account sends none by
design, and a Google account need not have one.

Nothing here depends on the username: sign-in is by address, and it is served
only by `UserSerializer`, which answers for the account asking. This is about
the name being the address, as it is wherever this project picks one itself.
"""
from django.contrib.auth.models import User
from django.test import TestCase

from users.adapters import EmailUsernameAdapter

# In allauth's order, for somebody the service says nothing about but the address.
NO_NAME_AT_ALL = ('', '', 'arrival@openred.invalid', '', 'user')


class GeneratingAUsername(TestCase):
    def name_from(self, *candidates):
        return EmailUsernameAdapter().generate_unique_username(list(candidates))

    def test_the_first_candidate_carrying_something_is_used(self):
        self.assertEqual(self.name_from(*NO_NAME_AT_ALL), 'arrival')

    def test_a_name_is_preferred_to_the_address_behind_it(self):
        self.assertEqual(self.name_from('Ada', '', 'arrival@openred.invalid'), 'ada')

    def test_with_nothing_in_any_of_them_the_fallback_wins(self):
        self.assertEqual(self.name_from('', '', '', '', 'user'), 'user')
        self.assertEqual(self.name_from(), 'user')

    def test_a_name_already_taken_gets_a_number(self):
        User.objects.create_user('arrival', 'first@openred.invalid', 'a-password')

        self.assertEqual(self.name_from(*NO_NAME_AT_ALL), 'arrival_1')
