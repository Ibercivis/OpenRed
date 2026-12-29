"""openred URL Configuration

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/3.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.contrib.auth import views as auth_views
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView, SpectacularRedocView
from users.views_social import GoogleLogin
from users.ibercivis_account import (
    AcceptIbercivisAccountLinkView, AcceptNewIbercivisAccountView, IbercivisAccountLoginView,
    IbercivisAccountLogoutView,
)
from users.admin_sign_in_link import admin_sign_in
from users.ibercivis_account_only import SignInOptionsView
from users.minimum_app_build import MinimumAppBuildView
from users.views import RegisterView

urlpatterns = [
    # Ahead of the admin's own, which would take it for a page of its own.
    # See users/admin_sign_in_link.py.
    path('admin/sign-in/<str:uidb64>/<str:token>/', admin_sign_in, name='admin-sign-in-link'),
    path('admin/', admin.site.urls),
    
    # URL mínima necesaria para que dj-rest-auth no falle (no se usa directamente)
    path('password-reset-confirm/<uidb64>/<token>/', 
         auth_views.PasswordResetConfirmView.as_view(), 
         name='password_reset_confirm'),
    
    # Solo APIs - no vistas HTML de allauth
    path('accounts/', include('allauth.urls')),  # Necesario para social auth
    
    # Asked by the Flutter app at every launch. See users/minimum_app_build.py.
    path('api/minimum-app-build/', MinimumAppBuildView.as_view(), name='minimum-app-build'),
    path('api/', include('devices.urls')),
    path('api/', include('measures.urls')),
    path('api/', include('missions.urls')),
    path('api/', include('users.urls')),  # Include user URLs
    
    # API Documentation (drf-spectacular)
    path('api/schema/', SpectacularAPIView.as_view(), name='schema'),
    path('api/docs/', SpectacularSwaggerView.as_view(url_name='schema'), name='swagger-ui'),
    path('api/redoc/', SpectacularRedocView.as_view(url_name='schema'), name='redoc'),
    
    # Ahead of dj-rest-auth's own, which it extends. See users/ibercivis_account.py.
    path('dj-rest-auth/logout/', IbercivisAccountLogoutView.as_view(), name='rest_logout'),
    # Which sign-in forms a client shows. See users/ibercivis_account_only.py.
    path('dj-rest-auth/sign-in-options/', SignInOptionsView.as_view(), name='sign-in-options'),
    path('dj-rest-auth/', include('dj_rest_auth.urls')),
    # Ahead of dj-rest-auth's own, which it extends. See users/views.py.
    path('dj-rest-auth/registration/', RegisterView.as_view(), name='rest_register'),
    path('dj-rest-auth/registration/', include('dj_rest_auth.registration.urls')),
    path('dj-rest-auth/google/', GoogleLogin.as_view(), name='google_login'),
    # Signing in with an Ibercivis account: the web app posts the code its
    # callback page received, and this API redeems it. See users/ibercivis_account.py.
    path('dj-rest-auth/ibercivis/', IbercivisAccountLoginView.as_view(), name='ibercivis_account_login'),
    # The answer to the offer it makes when an account here already holds the
    # address. See users/account_link.py.
    path('dj-rest-auth/ibercivis/link/', AcceptIbercivisAccountLinkView.as_view(), name='ibercivis_account_link'),
    # And the answer to the offer it makes when none does.
    path(
        'dj-rest-auth/ibercivis/new-account/', AcceptNewIbercivisAccountView.as_view(),
        name='ibercivis_new_account',
    ),
    path('django-rq/', include('django_rq.urls')),  # RQ dashboard
]

# Custom error handlers
handler404 = 'openred.views.custom_404'
handler500 = 'openred.views.custom_500'

# Serve media files in development
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
