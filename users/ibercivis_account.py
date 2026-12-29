"""Signing in with an Ibercivis account: redeeming the code a client brings back.

LOCAL-DEV.md describes the service and the accounts this creates. The browser
starts the flow and comes back to the React app, or to the mobile app at its
own scheme, carrying an authorization code, which is redeemed here, against the
client secret this API holds -- so no token of the service's ever reaches a
browser or a phone.

allauth ships the OpenID Connect provider and dj-rest-auth ships the view that
redeems an authorization code, as it does for Google. What is here is the part
neither does on its own, and nothing more:

* dj-rest-auth builds the adapter as `adapter_class(request)`, while allauth's
  OpenID Connect adapter also needs the provider's id.
* the PKCE verifier. See `VerifierForwardingClient` below.
* allauth's OpenID Connect adapter, in the release pinned here, reads the
  account's details from a second request to `userinfo`, which is a plain JSON
  body with nothing signed about it. `complete_login` below reads them from the
  ID token instead and verifies it -- with allauth's own `verify_and_decode`,
  the function behind its Google and Apple providers, so the checking is the
  library's even though the decision is not.
* only the claims this API names are kept, so what is stored about a person does
  not depend on what the service decides to put in the token. In particular
  nothing is stored about *how* somebody signed in there. Two of them are
  required rather than merely kept: `REQUIRED_CLAIMS` says which, and why an
  arrival without them is refused instead of saved.
* dj-rest-auth takes the callback from the view. Two clients sign in here, the
  web app at a page of its own and the mobile app at a custom scheme, and the
  token request has to name the one the code was issued to. So the client says
  which, and `IBERCIVIS_ACCOUNT_REDIRECT_URIS` is the closed list it is held to.
* dj-rest-auth also accepts a bare `access_token` instead of a code. Here only a
  code is accepted, so every sign-in goes through the token request this API
  makes itself, with its own secret.
* signing out of the web app ends the session at the service as well, so the
  next Ibercivis sign-in in that browser asks for the password again. The
  service ends it without asking only when shown an ID token, and the browser
  never holds one. So the sign-in keeps the address to visit, ID token
  included, against the API token it answers with, and the sign-out with that
  token answers with the address. Each sign-in has an API token of its own, so
  each web sign-in keeps the address with its own ID token.
* an arrival at an address an account here already holds is either refused or,
  with `IBERCIVIS_ACCOUNT_ONLY` on, offered the link to that account. With it on,
  an arrival at any other address is asked before its account is made.
  dj-rest-auth refuses the first outright and makes the second's account without
  asking, so the decision is taken here, before allauth signs anybody in.
  `users/account_link.py` has the rest.
"""
import functools
import logging
from urllib.parse import urlencode, urlsplit

from allauth.socialaccount.internal.jwtkit import lookup_kid_jwk, verify_and_decode
from allauth.socialaccount.models import SocialAccount, SocialApp
from allauth.socialaccount.providers.oauth2.client import OAuth2Client, OAuth2Error
from allauth.socialaccount.providers.openid_connect.views import OpenIDConnectOAuth2Adapter
from dj_rest_auth.registration.serializers import SocialLoginSerializer
from dj_rest_auth.registration.views import SocialLoginView
from dj_rest_auth.views import LogoutView
from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from users.account_link import (
    ADDRESS_IN_USE, AcceptLinkSerializer, AcceptNewAccountSerializer, LinkOffered, NewAccountOffered,
    Offered, account_to_link,
)
from users.models import IbercivisAccountSignOut, SignInToken


# Every refusal below answers the same way whatever caused it, which leaves an
# operator nothing to read: a client secret the service no longer holds, a clock
# that has drifted, an issuer that is not the one configured and a JWKS that
# could not be fetched all look like one 400. The reason is logged instead.
# Never the code or the token, and not the address either, which is the one
# refusal that is somebody's own business rather than a fault of the deployment.
logger = logging.getLogger(__name__)


# The ID token claims kept on the SocialAccount. `sub` is its uid, `email` and
# `email_verified` make its address; `voperson_id` is the same identifier, under
# the name the federation gives it. Nothing else is stored, and in particular
# nothing that says how the person signed in at the service.
KEPT_CLAIMS = ('sub', 'voperson_id', 'email', 'email_verified')


# Without both of these the sign-in is refused, before anything is written.
#
# `sub` keys the account, and allauth reads it with `data["sub"]`, so a token
# without it is a server error rather than a refusal.
#
# `email` is what this application needs an account to have: ACCOUNT_EMAIL_REQUIRED
# is on, and the service can hold somebody who has no address at all. Arriving
# that way, allauth stops the signup -- and dj-rest-auth saves the account
# regardless of what allauth answered, so the sign-in succeeded and left an
# account whose address was the empty string, matched by nothing and reachable by
# nobody. Refusing is this application's own rule, not the service's.
REQUIRED_CLAIMS = ('sub', 'email')


class IbercivisAccountAdapter(OpenIDConnectOAuth2Adapter):
    def __init__(self, request):
        super().__init__(request, settings.IBERCIVIS_ACCOUNT_PROVIDER)

    def complete_login(self, request, app, token, **kwargs):
        # The token endpoint's own answer, which dj-rest-auth passes through:
        # the ID token is in it, and `parse_token` above drops it.
        id_token = (kwargs.get('response') or {}).get('id_token')
        if not id_token:
            # An answer with no ID token in it: the client is not registered for
            # the `openid` scope, or the service is not the one we think. Either
            # way it is a refusal rather than a server error.
            raise OAuth2Error('The token endpoint returned no ID token')
        claims = verify_and_decode(
            credential=id_token,
            keys_url=self.openid_config['jwks_uri'],
            issuer=self.openid_config['issuer'],
            audience=app.client_id,
            lookup_kid=lookup_kid_jwk,
        )
        missing = [claim for claim in REQUIRED_CLAIMS if not claims.get(claim)]
        if missing:
            raise OAuth2Error(f"The ID token carries no {', '.join(missing)}")
        return self.get_provider().sociallogin_from_response(
            request, {claim: claims[claim] for claim in KEPT_CLAIMS if claim in claims},
        )


def build_sign_out_url(end_session_endpoint, id_token):
    """The service's sign-out, which comes back to the web app's home page.

    `id_token_hint` is what spares the person a page asking whether they want to
    sign out. The address to come back to is the one the service holds for this
    web app, exactly: the origin of its callback, with no trailing slash.
    """
    web_app = urlsplit(settings.IBERCIVIS_ACCOUNT_REDIRECT_URI)
    return end_session_endpoint + '?' + urlencode({
        'id_token_hint': id_token,
        'post_logout_redirect_uri': f'{web_app.scheme}://{web_app.netloc}',
    })


class VerifierForwardingClient(OAuth2Client):
    """Carries the PKCE verifier into the token request.

    allauth's client sends a verifier when it is handed one, and the view above
    hands it the one the browser kept. Without it the service refuses the
    exchange: a code obtained in a browser is redeemed with the verifier for the
    challenge that obtained it.
    """

    def __init__(self, *args, code_verifier, **kwargs):
        super().__init__(*args, **kwargs)
        self.code_verifier = code_verifier

    def get_access_token(self, code, pkce_code_verifier=None):
        return super().get_access_token(code, pkce_code_verifier=self.code_verifier)


class IbercivisAccountLoginSerializer(SocialLoginSerializer):
    # Removed, so a token obtained anywhere else cannot be handed in instead of a code.
    access_token = None
    id_token = None
    code = serializers.CharField()
    code_verifier = serializers.CharField()
    # Which callback the code came back to; `IbercivisAccountLoginView.callback_url`
    # says what omitting it means. Untrimmed, so the string checked here is the
    # one the view reads back out of the request. Not a ChoiceField, whose
    # choices would be the settings as they were at import.
    redirect_uri = serializers.CharField(required=False, trim_whitespace=False)

    # Set while the code is redeemed, when the service's discovery document is already in hand,
    # so that signing out needs nothing from the service.
    sign_out_url = None

    def get_social_login(self, adapter, app, token, response):
        login = super().get_social_login(adapter, app, token, response)
        end_session_endpoint = adapter.openid_config.get('end_session_endpoint')
        if end_session_endpoint:
            # `complete_login` has refused an answer with no ID token in it.
            self.sign_out_url = build_sign_out_url(end_session_endpoint, response['id_token'])

        known = SocialAccount.objects.filter(
            provider=settings.IBERCIVIS_ACCOUNT_PROVIDER, uid=login.account.uid,
        ).exists()
        if not known:
            claims = login.account.extra_data
            user = account_to_link(claims)
            # The offer remembers which client this is, because the answer to it names no
            # callback. The sign-out is kept in it only for the web app, as
            # `IbercivisAccountLoginView.login` keeps it.
            client = self.context['view'].sign_in_client
            sign_out_url = self.sign_out_url if client == SignInToken.Client.BROWSER else None
            if user:
                raise LinkOffered(claims, sign_out_url, client, user=user.pk)
            if settings.IBERCIVIS_ACCOUNT_ONLY:
                raise NewAccountOffered(claims, sign_out_url, client)
        return login

    def validate_redirect_uri(self, redirect_uri):
        if redirect_uri not in settings.IBERCIVIS_ACCOUNT_REDIRECT_URIS:
            # Refused here rather than in the view, so a callback this deployment
            # does not serve is turned away before the code is redeemed against
            # it. The message every other refused field gets: which addresses are
            # allowed is not a caller's business.
            raise serializers.ValidationError(_('Incorrect value'))
        return redirect_uri

    def validate(self, attrs):
        try:
            return super().validate(attrs)
        except OAuth2Error as refused:
            # An ID token that fails its checks: signature, issuer, audience, expiry.
            # dj-rest-auth lets this one through as a server error.
            logger.warning('Ibercivis account sign-in refused: %s', refused)
            raise serializers.ValidationError(_('Incorrect value')) from refused
        except serializers.ValidationError as refused:
            # Somebody here already holds the address. dj-rest-auth refuses it in a
            # translated sentence; it is moved under `email` so the web app can tell
            # this refusal from the others whatever language it is in.
            if ADDRESS_IN_USE in [str(message) for message in refused.detail]:
                raise serializers.ValidationError({'email': [ADDRESS_IN_USE]}) from refused
            # Everything else dj-rest-auth refuses on its own, the token request
            # among it, where the message says nothing about which half failed.
            logger.warning('Ibercivis account sign-in refused: %s', refused.detail)
            raise


class IbercivisAccountLoginView(SocialLoginView):
    adapter_class = IbercivisAccountAdapter
    serializer_class = IbercivisAccountLoginSerializer

    @property
    def callback_url(self):
        # Read when the serializer redeems the code, after
        # `validate_redirect_uri` has held whatever was posted to the closed
        # list -- the same string, because that field does not trim. A sign-in
        # naming no callback is the web app's, which posts none.
        return self.request.data.get('redirect_uri') or settings.IBERCIVIS_ACCOUNT_REDIRECT_URI

    @property
    def sign_in_client(self):
        # Read by `create_sign_in_token`. The callback says which client this is, whatever the
        # request's headers say: the mobile app's callback is a phone's, any other a browser's.
        mobile = settings.IBERCIVIS_ACCOUNT_MOBILE_REDIRECT_URI
        if mobile and self.callback_url == mobile:
            return SignInToken.Client.PHONE
        return SignInToken.Client.BROWSER

    @property
    def client_class(self):
        # Read when the serializer redeems the code, after its fields have been validated.
        return functools.partial(
            VerifierForwardingClient, code_verifier=self.request.data['code_verifier'],
        )

    def login(self):
        super().login()
        # The web app's sign-in only: the mobile app does not sign out at the service. The token
        # says which client it went to, as `create_sign_in_token` decided it.
        if self.token.client == SignInToken.Client.BROWSER and self.serializer.sign_out_url:
            IbercivisAccountSignOut.objects.create(token=self.token, url=self.serializer.sign_out_url)

    def post(self, request, *args, **kwargs):
        try:
            return super().post(request, *args, **kwargs)
        except SocialApp.DoesNotExist as unconfigured:
            # No IBERCIVIS_ACCOUNT_ISSUER: the way in does not exist on this deployment.
            raise NotFound() from unconfigured
        except Offered as offered:
            # Nothing written and no token: the person has not answered yet.
            return Response(offered.offer, status=202, headers={'Cache-Control': 'no-store'})


class AcceptIbercivisAccountLinkView(IbercivisAccountLoginView):
    """The answer to the offer: links the two accounts and signs in, as a sign-in would.

    Posted with the offer's `link_ticket` and the `wording` the client showed.
    Answers with the same `{key}`.
    """
    serializer_class = AcceptLinkSerializer

    @property
    def sign_in_client(self):
        # The client the offer was made to, which the answer does not name.
        return self.serializer.client

    def post(self, request, *args, **kwargs):
        try:
            with transaction.atomic():
                return super().post(request, *args, **kwargs)
        except IntegrityError as refused:
            # Another sign-in took this Ibercivis account while the step was open.
            raise serializers.ValidationError({'non_field_errors': [ADDRESS_IN_USE]}) from refused


class AcceptNewIbercivisAccountView(AcceptIbercivisAccountLinkView):
    """The answer to the other offer: makes the account and signs in.

    Posted with the offer's `new_account_ticket` and the `wording` the client
    showed. Answers with the same `{key}`.
    """
    serializer_class = AcceptNewAccountSerializer


class IbercivisAccountLogoutView(LogoutView):
    """The sign-out, which deletes the token the request came with and no other,
    and also says where to end the Ibercivis session.

    dj-rest-auth's own sign-out deletes `request.user.auth_token`, DRF's one
    token per user, and passes over its absence without a word. So on its own
    it would delete no `SignInToken` at all, and this one deletes `request.auth`.

    When the token was the answer to a sign-in with an Ibercivis account, the
    answer carries `ibercivis_sign_out_url`. The token is deleted first, as it
    always was, and the address is only read back from what the sign-in kept:
    nothing here reaches the service, so a service that cannot be reached leaves
    no token valid. Any other token gets the answer it always got.
    """

    def logout(self, request):
        sign_out = IbercivisAccountSignOut.objects.filter(pk=getattr(request.auth, 'key', None)).first()
        response = super().logout(request)
        if isinstance(request.auth, SignInToken):
            request.auth.delete()
        if sign_out and response.status_code == 200:
            response.data['ibercivis_sign_out_url'] = sign_out.url
        return response
