"""
URL configuration for tea_larder project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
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
from django.db import router
from django.urls import include, path, re_path
from django.views.static import serve as static_serve


from django.conf import settings
from django.conf.urls.static import static

import Catalog.views as catalog_views
import Catalog.auth_api as auth_api
import Catalog.auth_pages as auth_pages
from rest_framework.routers import DefaultRouter
router = DefaultRouter()
router.register(r'teas', catalog_views.TeaViewSet ,basename='tea')
router.register(r'tea-images', catalog_views.TeaImageViewSet, basename='tea-image')

urlpatterns = [

    path('', catalog_views.index_view, name='index'),
    path('catalog/', catalog_views.types_view, name='types'),
    path('upload/', catalog_views.upload_view, name='upload'),
    path(
        'tea/<int:pk>/photo/thumb/',
        catalog_views.tea_photo_thumb_view,
        name='tea-photo-thumb',
    ),
    path('tea/<int:pk>/', catalog_views.detail_view, name='detail'),

    path('u/<str:public_id>/', catalog_views.public_index_view, name='public_index'),
    path('u/<str:public_id>/catalog/', catalog_views.public_types_view, name='public_types'),
    path('u/<str:public_id>/tea/<int:pk>/', catalog_views.public_detail_view, name='public_detail'),

    path('accounts/google/', auth_api.GoogleStartView.as_view(), name='google-start'),
    path('accounts/google/callback/', auth_api.GoogleCallbackView.as_view(), name='google-callback'),
    path('accounts/login/', auth_pages.login_view, name='login'),
    path('accounts/register/', auth_pages.register_view, name='register'),
    path('accounts/logout/', auth_pages.logout_view, name='logout'),
    path('accounts/verify/', auth_pages.verify_view, name='account-verify'),
    path('accounts/2fa/', auth_pages.two_factor_view, name='account-2fa'),
    path('accounts/password/', auth_pages.password_view, name='account-password'),
    path('accounts/', auth_pages.account_view, name='account'),

    path('admin/', admin.site.urls),
    path('api-auth/', include('rest_framework.urls')),
    path('api/', include('Catalog.auth_urls')),
    path('api/', include(router.urls)),

]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
elif getattr(settings, "SERVE_MEDIA", False):
    # static() возвращает [] при DEBUG=False, поэтому маршрут добавляем явно.
    urlpatterns += [
        re_path(
            r"^media/(?P<path>.*)$",
            static_serve,
            {"document_root": settings.MEDIA_ROOT},
        )
    ]