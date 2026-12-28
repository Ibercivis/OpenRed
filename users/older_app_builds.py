"""What the API answers to the older builds of the Flutter app.

Those builds know neither the Ibercivis sign-in nor the minimum build
(`minimum_app_build.py`), and they never delete a token that was refused. With
`IBERCIVIS_ACCOUNT_ONLY` on they cannot sign in or upload a track. They do print
the text of the API's refusals, so that text is the notice.

They are the ones that do not send the header `X-Citsci-App`.
"""
from django.conf import settings

from users.authentication import FLUTTER_USER_AGENT_PREFIX, MOBILE_APP_HEADER


def is_an_older_app_build(request):
    return (
        not request.headers.get(MOBILE_APP_HEADER)
        and request.headers.get('User-Agent', '').startswith(FLUTTER_USER_AGENT_PREFIX)
    )


#: What build 1.0.1+3 looks for in a refused track list before it asks the person
#: to sign in. In English, because it knows no other text: with the translated one
#: it says that the server is down. Build 1.0.0+1 says so whatever the text is.
#: Sent with `IBERCIVIS_ACCOUNT_ONLY` on or off, because a phone's token also ends
#: when nobody uses it.
REFUSED_TOKEN = 'Invalid token.'


def update_notice():
    """In both languages of the app, because these builds send no `Accept-Language`.

    Short, because they show it for about four seconds. It must not contain
    "unauthorized" or "not authenticated": they replace a text that does with
    their own.
    """
    where = ' / '.join(filter(None, [settings.APP_DOWNLOAD_URL, 'Tienda / App store']))
    return (
        'Actualiza OpenRed, no la desinstales: perderías recorridos.\n'
        'Update OpenRed, do not uninstall it: you would lose tracks.\n'
        f'{where}'
    )
