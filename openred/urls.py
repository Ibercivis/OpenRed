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
from users.minimum_app_build import MinimumAppBuildView
from users.sign_in_options import SignInOptionsView
from users.views_social import GoogleLogin

urlpatterns = [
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
    
    # Which sign-in forms the Flutter app shows. See users/sign_in_options.py.
    path('dj-rest-auth/sign-in-options/', SignInOptionsView.as_view(), name='sign-in-options'),
    path('dj-rest-auth/', include('dj_rest_auth.urls')),
    path('dj-rest-auth/registration/', include('dj_rest_auth.registration.urls')),
    path('dj-rest-auth/google/', GoogleLogin.as_view(), name='google_login'),
    path('django-rq/', include('django_rq.urls')),  # RQ dashboard
]

# Custom error handlers
handler404 = 'openred.views.custom_404'
handler500 = 'openred.views.custom_500'

# Serve media files in development
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
