"""The notice to update, for the builds of the Flutter app published before 2027.

Those builds know neither the Ibercivis sign-in nor the minimum build
(`minimum_app_build.py`), and they never delete a token that was refused. With
`IBERCIVIS_ACCOUNT_ONLY` on they cannot sign in or upload a track. They do print
the text of the API's refusals, so that text is the notice.

They are recognised by what they do not send: the app's header.
"""
from django.conf import settings

from users.authentication import FLUTTER_USER_AGENT_PREFIX, MOBILE_APP_HEADER


def is_an_older_app_build(request):
    return (
        not request.headers.get(MOBILE_APP_HEADER)
        and request.headers.get('User-Agent', '').startswith(FLUTTER_USER_AGENT_PREFIX)
    )


def update_notice():
    """In both languages of the app, because these builds send no `Accept-Language`.

    It must not contain "unauthorized" or "not authenticated": these builds
    replace a text that does with their own.
    """
    page = settings.APP_DOWNLOAD_URL
    return (
        'Actualiza OpenRed para volver a entrar y sincronizar. '
        f'Hazlo en la tienda de aplicaciones o en {page}, según de dónde la instalaste. '
        'No la desinstales: perderías los recorridos sin sincronizar.\n\n'
        'Update OpenRed to sign in and sync again. '
        f'Use the app store or {page}, wherever you installed it from. '
        'Do not uninstall it: you would lose the tracks you have not synced.'
    )
